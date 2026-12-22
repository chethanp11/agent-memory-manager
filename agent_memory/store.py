from __future__ import annotations

import json
import math
import re
import sqlite3
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

KINDS = frozenset({"event", "fact", "preference", "procedure", "evidence", "summary"})
_TOKEN = re.compile(r"\w+", re.UNICODE)


class ConflictError(RuntimeError):
    """A concurrent writer changed the expected version."""


@dataclass(frozen=True)
class Scope:
    tenant: str
    owner: str
    agent: str
    session: str | None = None

    def __post_init__(self):
        for field in ("tenant", "owner", "agent"):
            v = getattr(self, field)
            if not isinstance(v, str) or not v.strip():
                raise ValueError(f"{field} must be a nonempty string")
        if self.session is not None and (
            not isinstance(self.session, str) or not self.session.strip()
        ):
            raise ValueError("session must be a nonempty string or None")


@dataclass(frozen=True)
class Memory:
    id: str
    version: int
    key: str
    kind: str
    text: str
    source: str
    session: str | None
    confidence: float
    importance: float
    created_at: float
    expires_at: float | None
    tags: tuple[str, ...]

    def as_context(self) -> dict:
        return {
            "id": self.id, "version": self.version, "kind": self.kind,
            "key": self.key, "text": self.text, "source": self.source,
            "scope": "session" if self.session else "durable",
            "confidence": self.confidence, "created_at": self.created_at,
            "expires_at": self.expires_at, "tags": list(self.tags),
        }


@dataclass(frozen=True)
class ContextPack:
    text: str
    units: int
    included: tuple[tuple[str, int], ...]
    omitted: tuple[tuple[str, int], ...]


_SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
 id TEXT PRIMARY KEY,
 tenant TEXT NOT NULL, owner TEXT NOT NULL, agent TEXT NOT NULL,
 session TEXT NOT NULL, logical_key TEXT NOT NULL, current_version INTEGER NOT NULL,
 UNIQUE(tenant,owner,agent,session,logical_key)
);
CREATE TABLE IF NOT EXISTS versions (
 record_id TEXT NOT NULL REFERENCES records(id) ON DELETE CASCADE,
 version INTEGER NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL,
 source TEXT NOT NULL, confidence REAL NOT NULL, importance REAL NOT NULL,
 created_at REAL NOT NULL, expires_at REAL, tags TEXT NOT NULL,
 PRIMARY KEY(record_id,version)
);
CREATE INDEX IF NOT EXISTS scope_idx ON records(tenant,owner,agent,session);
CREATE TABLE IF NOT EXISTS audit (
 id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, owner TEXT NOT NULL,
 agent TEXT NOT NULL, session TEXT NOT NULL, record_id TEXT NOT NULL,
 action TEXT NOT NULL, version INTEGER NOT NULL, timestamp REAL NOT NULL
);
"""


class MemoryStore:
    """Use server-verified Scope values; this library is not an auth service."""

    def __init__(self, path: str | Path = ":memory:", *, clock: Callable[[], float] = time.time):
        self._clock = clock
        self._db = sqlite3.connect(str(path), timeout=5)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.execute("PRAGMA secure_delete=ON")
        self._db.executescript(_SCHEMA)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self._db.close()

    @staticmethod
    def _identity(scope: Scope) -> tuple[str, str, str]:
        if not isinstance(scope, Scope):
            raise TypeError("scope must be a Scope")
        return scope.tenant, scope.owner, scope.agent

    @staticmethod
    def _number(value: float, name: str, lo: float, hi: float | None = None) -> float:
        if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value):
            raise ValueError(f"invalid {name}")
        v = float(value)
        if v < lo or (hi is not None and v > hi):
            raise ValueError(f"invalid {name}")
        return v

    @staticmethod
    def _nonempty(value: str, field: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} must be nonempty")
        return value

    def _audit(self, scope, session, record_id, action, version, now):
        self._db.execute(
            "INSERT INTO audit(tenant,owner,agent,session,record_id,action,version,timestamp) VALUES(?,?,?,?,?,?,?,?)",
            (*self._identity(scope), session, record_id, action, version, now),
        )

    def write(self, scope: Scope, key: str, text: str, *, kind: str, source: str,
              durable: bool = False, approved: bool = False,
              confidence: float = 1.0, importance: float = 0.5,
              ttl_seconds: float | None = None, tags: Iterable[str] = (),
              expected_version: int | None = None) -> Memory:
        """Upsert a scoped key. Durable writes require an explicit caller approval."""
        ident = self._identity(scope)
        for value, field in ((key,"key"),(text,"text"),(source,"source")):
            self._nonempty(value, field)
        if kind not in KINDS:
            raise ValueError("unknown memory kind")
        if durable and approved is not True:
            raise PermissionError("durable memory requires explicit approval")
        if not durable and not scope.session:
            raise ValueError("session memory requires session ID")
        if isinstance(tags, str):
            raise ValueError("tags must be an iterable of strings, not a string")
        tags = tuple(dict.fromkeys(self._nonempty(t, "tag") for t in tags))
        confidence = self._number(confidence, "confidence", 0, 1)
        importance = self._number(importance, "importance", 0, 1)
        ttl = None if ttl_seconds is None else self._number(ttl_seconds, "ttl_seconds", 0)
        if ttl == 0:
            raise ValueError("ttl_seconds must be positive")
        if expected_version is not None and (type(expected_version) is not int or expected_version < 0):
            raise ValueError("expected_version must be a nonnegative integer")
        session = "" if durable else scope.session
        now = float(self._clock())
        expires = None if ttl is None else now + ttl
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            row = self._db.execute(
                """SELECT r.id,r.current_version,v.expires_at FROM records r JOIN versions v
                    ON v.record_id=r.id AND v.version=r.current_version
                    WHERE r.tenant=? AND r.owner=? AND r.agent=? AND r.session=? AND r.logical_key=?""",
                (*ident, session, key),
            ).fetchone()
            if row and row["expires_at"] is not None and row["expires_at"] <= now:
                self._db.execute("DELETE FROM records WHERE id=?", (row["id"],))
                self._audit(scope, session, row["id"], "expire", row["current_version"], now)
                row = None
            current = row["current_version"] if row else 0
            if expected_version is not None and current != expected_version:
                raise ConflictError(f"expected version {expected_version}, got {current}")
            record_id = row["id"] if row else uuid.uuid4().hex
            version = current + 1
            if not row:
                self._db.execute("INSERT INTO records VALUES(?,?,?,?,?,?,?)",
                                 (record_id, *ident, session, key, version))
            else:
                self._db.execute("UPDATE records SET current_version=? WHERE id=?", (version, record_id))
            self._db.execute("INSERT INTO versions VALUES(?,?,?,?,?,?,?,?,?,?)",
                (record_id, version, kind, text, source, confidence, importance, now, expires, json.dumps(tags)))
            self._audit(scope, session, record_id, "write", version, now)
        return Memory(record_id, version, key, kind, text, source, session or None,
                      confidence, importance, now, expires, tags)

    @staticmethod
    def _memory(row) -> Memory:
        return Memory(row["id"], row["version"], row["logical_key"], row["kind"],
                      row["text"], row["source"], row["session"] or None,
                      row["confidence"], row["importance"], row["created_at"],
                      row["expires_at"], tuple(json.loads(row["tags"])))

    def _scope_sql(self, scope):
        return (*self._identity(scope), scope.session or "")

    def get(self, scope: Scope, record_id: str, *, version: int | None = None) -> Memory | None:
        """Recover an exact version if both it and the current record remain valid."""
        now = float(self._clock())
        row = self._db.execute("""
            SELECT r.id,r.session,r.logical_key,v.* FROM records r
            JOIN versions c ON c.record_id=r.id AND c.version=r.current_version
            JOIN versions v ON v.record_id=r.id AND v.version=COALESCE(?,r.current_version)
            WHERE r.tenant=? AND r.owner=? AND r.agent=? AND r.session IN ('',?)
              AND r.id=? AND (c.expires_at IS NULL OR c.expires_at>?)
              AND (v.expires_at IS NULL OR v.expires_at>?)
        """,(version,*self._scope_sql(scope),record_id,now,now)).fetchone()
        return self._memory(row) if row else None

    def search(self, scope: Scope, query: str, *, limit: int = 10,
               kinds: Iterable[str] | None = None, min_confidence: float = 0.0,
               required_tags: Iterable[str] = ()) -> list[Memory]:
        """Rank current, unexpired, scoped records by lexical match, importance, recency."""
        if type(limit) is not int or limit < 0:
            raise ValueError("limit must be nonnegative")
        if not isinstance(query, str):
            raise TypeError("query must be a string")
        floor = self._number(min_confidence, "min_confidence", 0, 1)
        allowed = KINDS if kinds is None else frozenset(kinds)
        if not allowed <= KINDS:
            raise ValueError("unknown memory kind")
        required = set(required_tags)
        now = float(self._clock())
        rows = self._db.execute("""
            SELECT r.id,r.session,r.logical_key,v.* FROM records r JOIN versions v
            ON v.record_id=r.id AND v.version=r.current_version
            WHERE r.tenant=? AND r.owner=? AND r.agent=? AND r.session IN ('',?)
              AND (v.expires_at IS NULL OR v.expires_at>?) AND v.confidence>=?
        """,(*self._scope_sql(scope),now,floor)).fetchall()
        terms = set(_TOKEN.findall(query.casefold()))
        ranked = []
        for row in rows:
            item = self._memory(row)
            if item.kind not in allowed or not required.issubset(item.tags):
                continue
            tokens = set(_TOKEN.findall(" ".join((item.key,item.text,*item.tags)).casefold()))
            overlap = len(terms & tokens)
            if terms and not overlap:
                continue
            relevance = overlap / len(terms) if terms else 0.0
            recency = 1/(1+max(0,now-item.created_at)/86400)
            score = 4*relevance + item.importance + 0.25*recency
            ranked.append((-score,-item.created_at,item.id,item))
        ranked.sort(key=lambda x:x[:3])
        return [r[3] for r in ranked[:limit]]

    def retrieve_context(self, scope: Scope, query: str, *, budget: int,
                         count: Callable[[str], int] | None = None,
                         **search_options) -> ContextPack:
        """Pack complete records, measuring the exact serialized JSON payload."""
        if type(budget) is not int or budget < 2:
            raise ValueError("budget must be an integer >= 2")
        measure = count or (lambda s: len(s.encode("utf-8")))
        def size(s):
            n = measure(s)
            if type(n) is not int or n < 0:
                raise ValueError("count must return a nonnegative integer")
            return n
        def dump(items):
            return json.dumps(items, ensure_ascii=False, separators=(",",":"), allow_nan=False)
        payload = dump([])
        if size(payload) > budget:
            raise ValueError("budget cannot fit an empty context")
        items, included, omitted = [], [], []
        for m in self.search(scope,query,**search_options):
            ref = (m.id,m.version)
            candidate = dump([*items,m.as_context()])
            if size(candidate) <= budget:
                items.append(m.as_context()); included.append(ref); payload = candidate
            else:
                omitted.append(ref)
        return ContextPack(payload,size(payload),tuple(included),tuple(omitted))

    def delete(self, scope: Scope, record_id: str, *, approved: bool = False) -> bool:
        """Remove a record and its revisions; require approval for durable deletion."""
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            row = self._db.execute("""
                SELECT id,session,current_version FROM records
                WHERE tenant=? AND owner=? AND agent=? AND session IN ('',?) AND id=?
            """,(*self._scope_sql(scope),record_id)).fetchone()
            if not row:
                return False
            if not row["session"] and approved is not True:
                raise PermissionError("durable deletion requires explicit approval")
            self._db.execute("DELETE FROM records WHERE id=?",(record_id,))
            self._audit(scope,row["session"],record_id,"delete",row["current_version"],float(self._clock()))
        return True

    def purge_expired(self, scope: Scope) -> int:
        """Remove expired scoped records, not merely suppress them at read time."""
        now = float(self._clock())
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            rows = self._db.execute("""
                SELECT r.id,r.session,r.current_version FROM records r JOIN versions v
                ON v.record_id=r.id AND v.version=r.current_version
                WHERE r.tenant=? AND r.owner=? AND r.agent=? AND r.session IN ('',?)
                  AND v.expires_at IS NOT NULL AND v.expires_at<=?
            """,(*self._scope_sql(scope),now)).fetchall()
            for row in rows:
                self._db.execute("DELETE FROM records WHERE id=?",(row["id"],))
                self._audit(scope,row["session"],row["id"],"expire",row["current_version"],now)
            self._db.execute("""
                DELETE FROM versions WHERE expires_at IS NOT NULL AND expires_at<=?
                AND EXISTS (SELECT 1 FROM records r WHERE r.id=versions.record_id
                  AND r.tenant=? AND r.owner=? AND r.agent=? AND r.session IN ('',?)
                  AND versions.version<>r.current_version)
            """,(now,*self._scope_sql(scope)))
        return len(rows)

    def clear_session(self, scope: Scope) -> int:
        """Forget the named session's records without deleting durable memory."""
        ident = self._identity(scope)
        if not scope.session:
            raise ValueError("clear_session requires a session ID")
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            rows = self._db.execute(
                "SELECT id,current_version FROM records WHERE tenant=? AND owner=? AND agent=? AND session=?",
                (*ident, scope.session),
            ).fetchall()
            for row in rows:
                self._db.execute("DELETE FROM records WHERE id=?", (row["id"],))
                self._audit(scope, scope.session, row["id"], "delete", row["current_version"], float(self._clock()))
        return len(rows)

    def audit(self, scope: Scope) -> list[dict]:
        """Return scoped write/delete/expiry metadata, never memory text."""
        return [dict(row) for row in self._db.execute("""
            SELECT record_id,action,version,timestamp,session FROM audit
            WHERE tenant=? AND owner=? AND agent=? AND session IN ('',?) ORDER BY id
        """,self._scope_sql(scope))]
