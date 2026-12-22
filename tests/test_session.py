import concurrent.futures
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from agent_memory import (CapacityError, ConflictError, MemoryStore, SessionBackend,
                          Scope, SessionClosedError, SessionMemory, SessionPolicy)


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.time = 1000.0
        self.store = MemoryStore(clock=lambda: self.time)
        self.scope = Scope("example", "owner", "agent", "one")
        self.policy = SessionPolicy(ttl_seconds=10,max_records=2,max_record_bytes=500,max_session_bytes=1000)
        self.session = SessionMemory(self.store,self.scope,policy=self.policy)

    def tearDown(self):
        self.store.close()

    def test_backend_protocol(self):
        self.assertIsInstance(self.store,SessionBackend)

    def test_append_and_inspection(self):
        m = self.session.append("report totals",source="tool",kind="evidence",tags=["report"])
        self.assertEqual(self.session.list(),[m])
        self.assertEqual(m.expires_at,1010)
        self.assertEqual(self.session.stats()["records"],1)
        self.assertGreater(self.session.stats()["bytes"],len(m.text))
        self.assertEqual(json.loads(self.session.recall("report",budget=1000).text)[0]["text"],m.text)

    def test_checkpoint_compare_and_set(self):
        a = self.session.checkpoint("plan","first",source="agent",expected_version=0)
        b = self.session.checkpoint("plan","second",source="agent",expected_version=1)
        self.assertEqual((a.id,b.version),(b.id,2))
        self.assertEqual(self.session.list(),[b])
        self.assertEqual(self.session.stats()["revisions"],2)
        with self.assertRaises(ConflictError):
            self.session.checkpoint("plan","stale",source="agent",expected_version=1)

    def test_policy_cannot_change(self):
        with self.assertRaises(ConflictError):
            SessionMemory(self.store,self.scope,policy=SessionPolicy())
        # Same policy resumes existing state.
        self.assertEqual(SessionMemory(self.store,self.scope,policy=self.policy).stats()["records"],0)

    def test_record_limit_and_rollback(self):
        self.session.append("one",source="demo")
        self.session.append("two",source="demo")
        with self.assertRaises(CapacityError):
            self.session.append("three",source="demo")
        self.assertEqual(self.session.stats()["records"],2)

    def test_max_bytes_unicode(self):
        with self.assertRaises(CapacityError):
            self.session.append("₹"*300,source="demo")
        self.assertEqual(self.session.stats()["records"],0)

    def test_revision_quota(self):
        policy = SessionPolicy(ttl_seconds=10,max_records=1,max_record_bytes=500,max_session_bytes=550)
        other = SessionMemory(self.store,Scope("example","owner","agent","two"),policy=policy)
        other.checkpoint("state","x"*260,source="demo")
        with self.assertRaises(CapacityError):
            other.checkpoint("state","y"*260,source="demo")
        self.assertEqual(other.stats()["revisions"],1)
        self.assertEqual(other.list()[0].text,"x"*260)

    def test_expiry_releases_capacity(self):
        old = self.session.append("expire me",source="demo")
        self.session.append("other",source="demo")
        self.time += 11
        self.assertEqual(self.session.list(),[])
        self.assertEqual(self.session.stats()["bytes"],0)
        self.assertIsNone(self.store.get(self.scope,old.id))
        self.session.append("fresh",source="demo")

    def test_bound_direct_write(self):
        m = self.store.write(self.scope,"direct","test",kind="event",source="demo",ttl_seconds=999)
        self.assertEqual(m.expires_at,1010)

    def test_explicit_promotion(self):
        m = self.session.append("Q1,1200",source="synthetic query",kind="evidence")
        with self.assertRaises(PermissionError):
            self.session.promote(m.id,"approved",approved=False)
        d = self.session.promote(m.id,"approved",approved=True)
        self.assertIsNone(d.session)
        self.assertEqual(d.text,m.text)
        self.assertIn(m.id+"@"+str(m.version),d.source)
        with self.assertRaises(ConflictError):
            self.session.promote(m.id,"approved",approved=True)
        self.assertEqual(self.session.end(),1)
        second = SessionMemory(self.store,Scope("example","owner","agent","two"))
        self.assertEqual(json.loads(second.recall("Q1",budget=1000).text)[0]["text"],m.text)
        with self.assertRaises(KeyError):
            second.promote(d.id,"duplicate",approved=True)

    def test_promotion_scoped_and_expiry(self):
        m = self.session.append("report",source="demo")
        other = SessionMemory(self.store,Scope("example","owner","agent","two"))
        with self.assertRaises(KeyError):
            other.promote(m.id,"x",approved=True)
        self.time += 11
        with self.assertRaises(KeyError):
            self.session.promote(m.id,"x",approved=True)

    def test_close_rejects_append_recall_and_legacy_write(self):
        self.session.checkpoint("plan","first",source="demo")
        self.session.checkpoint("plan","second",source="demo")
        self.assertEqual(self.session.end(),1)
        self.assertEqual(self.session.end(),0)
        self.assertEqual(self.session.stats(),{"records":0,"revisions":0,"bytes":0,"closed":True})
        self.assertEqual(self.session.list(),[])
        with self.assertRaises(SessionClosedError):
            self.session.append("new",source="demo")
        with self.assertRaises(SessionClosedError):
            self.session.recall("",budget=500)
        with self.assertRaises(SessionClosedError):
            self.store.write(self.scope,"direct","new",kind="event",source="demo")

    def test_new_session_does_not_see_temporary(self):
        self.session.append("report original",source="demo")
        for scope in (Scope("example","owner","agent","two"), Scope("example","other","agent","one"),
                      Scope("other","owner","agent","one"),Scope("example","owner","other","one")):
            o = SessionMemory(self.store,scope)
            self.assertEqual(o.list(),[])
            self.assertEqual(o.recall("report",budget=500).text,"[]")

    def test_housekeeping_across_inactive_sessions(self):
        m = self.session.append("expired",source="demo")
        b = SessionMemory(self.store,Scope("other","owner","agent","a"),policy=self.policy)
        n = b.append("expired",source="demo")
        self.time += 11
        self.assertEqual(self.store.sweep_expired(limit=1)["records"],1)
        self.assertEqual(self.store.sweep_expired(limit=5)["records"],1)
        self.assertIsNone(self.store.get(self.scope,m.id))
        self.assertIsNone(self.store.get(b.scope,n.id))


class PersistedSessionTests(unittest.TestCase):
    def test_wal_resume_closed_tombstone_and_concurrent_quota(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"m.db"
            scope=Scope("t","u","a","s")
            policy=SessionPolicy(max_records=4)
            with MemoryStore(path) as store:
                SessionMemory(store,scope,policy=policy).append("first",source="demo")
            def add(i):
                with MemoryStore(path) as store:
                    session=SessionMemory(store,scope,policy=policy)
                    try:
                        session.append(str(i),source="demo")
                        return True
                    except CapacityError:
                        return False
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
                accepted=list(executor.map(add,range(12)))
            self.assertEqual(sum(accepted),3)
            with MemoryStore(path) as store:
                session=SessionMemory(store,scope,policy=policy)
                self.assertEqual(session.stats()["records"],4)
                session.end()
            with sqlite3.connect(path) as raw:
                self.assertEqual(raw.execute("PRAGMA journal_mode").fetchone()[0],"wal")
                self.assertEqual(raw.execute("PRAGMA user_version").fetchone()[0],2)
            with MemoryStore(path) as store:
                self.assertTrue(SessionMemory(store,scope,policy=policy).stats()["closed"])

    def test_v1_database_upgrade(self):
        with MemoryStore() as old:
            scope=Scope("t","u","a","legacy")
            m=old.write(scope,"k","legacy text",kind="event",source="demo")
            with tempfile.TemporaryDirectory() as tmp:
                path=Path(tmp)/"legacy.db"
                conn=sqlite3.connect(path)
                old._db.backup(conn)
                conn.execute("DROP TABLE sessions");conn.execute("PRAGMA user_version=0");conn.commit();conn.close()
                with MemoryStore(path) as store:
                    self.assertEqual(store.get(scope,m.id).text,"legacy text")
                    session=SessionMemory(store,scope)
                    self.assertIsNotNone(session.list()[0].expires_at)

    def test_reject_unknown_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"future.db"
            with sqlite3.connect(path) as db:
                db.execute("PRAGMA user_version=99")
            with self.assertRaises(RuntimeError):
                MemoryStore(path)


if __name__ == "__main__":
    unittest.main()
