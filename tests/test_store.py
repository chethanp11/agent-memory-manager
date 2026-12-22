import json
import tempfile
import unittest
from pathlib import Path

from agent_memory import ConflictError, MemoryStore, Scope


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.t = 1000.0
        self.s = Scope("tenant-a", "owner-a", "agent-a", "s1")
        self.db = MemoryStore(clock=lambda: self.t)

    def tearDown(self):
        self.db.close()

    def put(self, key="k", text="quarterly revenue grew", scope=None, **kw):
        opts = {"kind": "fact", "source": "synthetic:test"}
        opts.update(kw)
        return self.db.write(scope or self.s,key,text,**opts)

    def test_session_read(self):
        m = self.put()
        self.assertEqual(self.db.get(self.s,m.id),m)

    def test_scope_isolation(self):
        m = self.put()
        for scope in (Scope("other","owner-a","agent-a","s1"),
                      Scope("tenant-a","other","agent-a","s1"),
                      Scope("tenant-a","owner-a","other","s1"),
                      Scope("tenant-a","owner-a","agent-a","s2"),
                      Scope("tenant-a","owner-a","agent-a")):
            self.assertIsNone(self.db.get(scope,m.id))
            self.assertEqual(self.db.search(scope,"revenue"),[])
            self.assertFalse(self.db.delete(scope,m.id))
            self.assertEqual(self.db.audit(scope),[])

    def test_durable_requires_approval(self):
        with self.assertRaises(PermissionError):
            self.put(durable=True)
        self.assertEqual(self.db.search(self.s,""),[])

    def test_durable_across_sessions_not_agents(self):
        m = self.put(durable=True,approved=True)
        for session in ("s2",None):
            self.assertEqual(self.db.get(Scope("tenant-a","owner-a","agent-a",session),m.id),m)
        self.assertIsNone(self.db.get(Scope("tenant-a","owner-a","other","s1"),m.id))

    def test_no_session_for_ephemeral_write(self):
        with self.assertRaises(ValueError):
            self.put(scope=Scope("tenant-a","owner-a","agent-a"))

    def test_distinct_tiers(self):
        x = self.put()
        y = self.put(durable=True,approved=True)
        self.assertNotEqual(x.id,y.id)
        self.assertEqual(len(self.db.search(self.s,"revenue")),2)

    def test_version_and_history(self):
        m = self.put()
        n = self.put(text="quarterly revenue declined",expected_version=1)
        self.assertEqual((m.id,n.version),(n.id,2))
        self.assertEqual(self.db.get(self.s,m.id),n)
        self.assertEqual(self.db.get(self.s,m.id,version=1),m)
        self.assertEqual(self.db.search(self.s,"grew"),[])

    def test_conflict_rolls_back(self):
        m = self.put(expected_version=0)
        with self.assertRaises(ConflictError):
            self.put(text="different",expected_version=0)
        self.assertEqual(self.db.get(self.s,m.id),m)
        self.assertEqual(len(self.db.audit(self.s)),1)

    def test_expiry_read_and_purge(self):
        m = self.put(ttl_seconds=10)
        self.t += 10
        self.assertIsNone(self.db.get(self.s,m.id))
        self.assertEqual(self.db.search(self.s,""),[])
        self.assertEqual(self.db.purge_expired(self.s),1)
        self.assertEqual(self.db.audit(self.s)[-1]["action"],"expire")

    def test_expired_historical_version(self):
        m = self.put(ttl_seconds=10)
        n = self.put(text="updated")
        self.t += 11
        self.assertEqual(self.db.get(self.s,m.id),n)
        self.assertIsNone(self.db.get(self.s,m.id,version=1))
        self.assertEqual(self.db.purge_expired(self.s),0)

    def test_current_expiry_hides_history(self):
        m = self.put()
        self.put(ttl_seconds=1)
        self.t += 2
        self.assertIsNone(self.db.get(self.s,m.id,version=1))

    def test_delete_removes_versions(self):
        m = self.put()
        self.put(text="update")
        self.assertTrue(self.db.delete(self.s,m.id))
        self.assertIsNone(self.db.get(self.s,m.id,version=1))
        self.assertFalse(self.db.delete(self.s,m.id))

    def test_durable_delete_gate(self):
        m = self.put(durable=True,approved=True)
        with self.assertRaises(PermissionError):
            self.db.delete(self.s,m.id)
        self.assertEqual(self.db.get(self.s,m.id),m)
        self.assertTrue(self.db.delete(self.s,m.id,approved=True))

    def test_ranking_filters(self):
        a = self.put("a","revenue quarterly",importance=.4)
        b = self.put("b","quarterly",importance=.2,tags=["approved"],confidence=.9)
        self.put("c","revenue",confidence=.1)
        self.put("d","unrelated")
        self.assertEqual(self.db.search(self.s,"quarterly revenue",limit=1),[a])
        self.assertEqual(self.db.search(self.s,"quarterly",required_tags=["approved"],min_confidence=.8),[b])
        self.assertEqual(self.db.search(self.s,"quarterly",kinds=["event"]),[])

    def test_context_budget_unicode(self):
        a = self.put("a","revenue "+ "₹"*1000,importance=1)
        b = self.put("b","revenue ₹100",importance=.1)
        pack = self.db.retrieve_context(self.s,"revenue",budget=500)
        self.assertEqual(pack.units,len(pack.text.encode()))
        self.assertLessEqual(pack.units,500)
        self.assertEqual(pack.included,((b.id,1),))
        self.assertEqual(pack.omitted,((a.id,1),))
        self.assertEqual(json.loads(pack.text)[0]["source"],"synthetic:test")

    def test_custom_counter(self):
        self.put(text="你好")
        p = self.db.retrieve_context(self.s,"",budget=500,count=len)
        self.assertEqual(p.units,len(p.text))
        with self.assertRaises(ValueError):
            self.db.retrieve_context(self.s,"",budget=20,count=lambda s:-1)

    def test_empty_and_small_context(self):
        self.assertEqual(self.db.retrieve_context(self.s,"missing",budget=2).text,"[]")
        self.put()
        self.assertEqual(self.db.retrieve_context(self.s,"",budget=2).text,"[]")
        with self.assertRaises(ValueError):
            self.db.retrieve_context(self.s,"",budget=1)

    def test_evidence_exact_recovery(self):
        t = "date,amount\n2026-01-01,123.45\n"
        m = self.put(text=t,kind="evidence")
        self.assertEqual(self.db.get(self.s,m.id,version=m.version).text,t)

    def test_expired_key_does_not_revive_history(self):
        old = self.put()
        self.put(ttl_seconds=1)
        self.t += 2
        new = self.put(text="fresh",expected_version=0)
        self.assertNotEqual(old.id,new.id)
        self.assertEqual(new.version,1)
        self.assertIsNone(self.db.get(self.s,old.id,version=1))

    def test_clear_session_keeps_durable_and_other_sessions(self):
        a = self.put()
        b = self.put(durable=True,approved=True)
        other = Scope("tenant-a","owner-a","agent-a","s2")
        c = self.put(scope=other)
        self.assertEqual(self.db.clear_session(self.s),1)
        self.assertIsNone(self.db.get(self.s,a.id))
        self.assertEqual(self.db.get(self.s,b.id),b)
        self.assertEqual(self.db.get(other,c.id),c)

    def test_audit_has_no_content(self):
        m = self.put(text="confidential sample")
        self.db.delete(self.s,m.id)
        a = self.db.audit(self.s)
        self.assertEqual([x["action"] for x in a],["write","delete"])
        self.assertNotIn("confidential sample",json.dumps(a))

    def test_invalid_inputs(self):
        for kw in ({"confidence":float("nan")},{"importance":1.1},{"ttl_seconds":0},
                   {"source":""},{"kind":"unsupported"},{"tags":"bad"},
                   {"expected_version":True}):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                self.put(**kw)
        with self.assertRaises(ValueError):
            Scope("","owner","agent")

    def test_persistence_two_connections(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"sample.sqlite"
            with MemoryStore(path) as one, MemoryStore(path) as two:
                m=one.write(self.s,"k","first",kind="fact",source="demo",expected_version=0)
                n=two.write(self.s,"k","second",kind="fact",source="demo",expected_version=1)
                with self.assertRaises(ConflictError):
                    one.write(self.s,"k","stale",kind="fact",source="demo",expected_version=1)
                self.assertEqual(one.get(self.s,m.id),n)
            with MemoryStore(path) as three:
                self.assertEqual(three.get(self.s,m.id),n)


if __name__ == "__main__":
    unittest.main()
