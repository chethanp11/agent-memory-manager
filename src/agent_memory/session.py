"""First-class temporary memory: TTL, capacity, checkpoints, promotion and close."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import uuid
from typing import Callable, Iterable, Protocol, runtime_checkable

from .store import ContextPack, Memory, Scope


class SessionClosedError(RuntimeError):
    """A completed session ID cannot be reused."""


class CapacityError(RuntimeError):
    """A write would exceed the session's configured capacity."""


@dataclass(frozen=True)
class SessionPolicy:
    ttl_seconds: float = 3600
    max_records: int = 256
    max_record_bytes: int = 65536
    max_session_bytes: int = 1048576

    def __post_init__(self):
        import math
        if (type(self.ttl_seconds) not in (int, float) or
                not math.isfinite(self.ttl_seconds) or self.ttl_seconds <= 0):
            raise ValueError("ttl_seconds must be finite and positive")
        for field in ("max_records", "max_record_bytes", "max_session_bytes"):
            value = getattr(self, field)
            if type(value) is not int or value <= 0:
                raise ValueError(f"{field} must be a positive integer")
        if self.max_record_bytes > self.max_session_bytes:
            raise ValueError("max_record_bytes must not exceed max_session_bytes")


@runtime_checkable
class SessionBackend(Protocol):
    """Contract for a backend implementing atomic session lifecycle operations."""
    def register_session(self, scope: Scope, policy: dict) -> None: ...
    def write(self, scope: Scope, key: str, text: str, **kwargs) -> Memory: ...
    def session_records(self, scope: Scope) -> list[Memory]: ...
    def session_stats(self, scope: Scope) -> dict: ...
    def retrieve_context(self, scope: Scope, query: str, **kwargs) -> ContextPack: ...
    def promote_session(self, scope: Scope, record_id: str, key: str, **kwargs) -> Memory: ...
    def close_session(self, scope: Scope) -> int: ...


class SessionMemory:
    """Bounded temporary memory for one trusted session; no provider dependencies.

    Construct with a stable session ID to resume. Backend policy is fixed for that
    ID. Closing it removes all temporary content and rejects subsequent writes.
    """
    def __init__(self, store: SessionBackend, scope: Scope, *,
                 policy: SessionPolicy = SessionPolicy()):
        if not isinstance(scope, Scope) or not scope.session:
            raise ValueError("temporary memory requires a trusted session ID")
        if not isinstance(policy, SessionPolicy):
            raise TypeError("policy must be a SessionPolicy")
        self.store, self.scope, self.policy = store, scope, policy
        store.register_session(scope, asdict(policy))

    def append(self, text: str, *, source: str, kind: str = "event",
               tags: Iterable[str] = (), importance: float = 0.5,
               confidence: float = 1.0) -> Memory:
        """Save an independent observation, tool result or turn."""
        return self.store.write(self.scope, "event:" + uuid.uuid4().hex, text,
                                kind=kind, source=source, tags=tags,
                                importance=importance, confidence=confidence,
                                expected_version=0)

    def checkpoint(self, key: str, text: str, *, source: str,
                   expected_version: int | None = None,
                   tags: Iterable[str] = ()) -> Memory:
        """Store versioned working state under a stable key."""
        if not isinstance(key, str) or not key.strip():
            raise ValueError("checkpoint key must be nonempty")
        return self.store.write(self.scope, "checkpoint:" + key, text,
                                kind="summary", source=source, tags=tags,
                                importance=1.0, expected_version=expected_version)

    def list(self) -> list[Memory]:
        return self.store.session_records(self.scope)

    def stats(self) -> dict:
        return self.store.session_stats(self.scope)

    def recall(self, query: str, *, budget: int,
               count: Callable[[str], int] | None = None,
               limit: int = 10, **filters) -> ContextPack:
        """Pack permitted session and durable memories; closed sessions cannot recall."""
        return self.store.retrieve_context(self.scope, query, budget=budget,
                                           count=count, limit=limit,
                                           require_open_session=True, **filters)

    def promote(self, record_id: str, key: str, *, approved: bool,
                kind: str | None = None, ttl_seconds: float | None = None) -> Memory:
        """Explicitly copy active temporary evidence to durable memory."""
        return self.store.promote_session(self.scope, record_id, key, approved=approved,
                                          kind=kind, ttl_seconds=ttl_seconds)

    def end(self) -> int:
        """Close this session permanently and remove all its temporary revisions."""
        return self.store.close_session(self.scope)
