"""Local, synthetic-data demonstration of Agent Memory Manager.

Run python -m demo.server --port 8765 and open the printed URL.
Not a production HTTP service: loopback, isolated demo identity, temporary DB.
"""
from __future__ import annotations

import argparse
import json
import re
import secrets
import tempfile
import time
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from agent_memory import MemoryStore, Scope, SessionMemory, SessionPolicy

MAX_BODY = 128 * 1024
SESSION_ID = re.compile(r"[A-Za-z0-9_-]{1,80}\Z")
TENANT = "local-demo"


class DemoServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, db: str | Path, port: int = 8765, ttl: int = 300):
        self.db = db
        self.owner = "demo-" + secrets.token_hex(12)
        self.token = secrets.token_urlsafe(24)
        self.nonce = secrets.token_urlsafe(24)
        self.policy = SessionPolicy(
            ttl_seconds=ttl, max_records=24, max_record_bytes=32768,
            max_session_bytes=131072,
        )
        # Initialize before serving concurrent requests.
        with MemoryStore(db):
            pass
        super().__init__(("127.0.0.1", port), DemoHandler)

    @property
    def host(self) -> str:
        return f"127.0.0.1:{self.server_port}"

    @property
    def origin(self) -> str:
        return f"http://{self.host}"


def _text(data: dict, key: str, default: str | None = None, limit: int = 32768) -> str:
    value = data.get(key, default)
    if not isinstance(value, str) or len(value.encode("utf-8")) > limit:
        raise ValueError(f"Invalid {key}")
    return value


def _scope(server: DemoServer, data: dict) -> Scope:
    session = _text(data, "session", limit=80)
    if not SESSION_ID.fullmatch(session):
        raise ValueError("Invalid session ID")
    return Scope(TENANT, server.owner, "demo-agent", session)


def _pack(store: MemoryStore, session: SessionMemory, scope: Scope) -> dict:
    stats = session.stats()
    durable_scope = Scope(scope.tenant, scope.owner, scope.agent)
    durable = store.search(durable_scope, "", limit=100)
    return {
        "stats": stats,
        "temp": [m.as_context() for m in session.list()],
        "durable": [m.as_context() for m in durable],
        "policy": asdict(session.policy),
        "now": time.time(),
    }


class DemoHandler(BaseHTTPRequestHandler):
    server: DemoServer

    def log_message(self, *_):
        # Do not print request bodies, record data, or session identifiers.
        pass

    def _send(self, status: int, content: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header(
            "Content-Security-Policy",
            f"default-src 'none'; script-src 'nonce-{self.server.nonce}'; "
            "style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'",
        )
        self.end_headers()
        self.wfile.write(content)

    def _json(self, status: int, payload: dict) -> None:
        self._send(status, json.dumps(payload, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _host_valid(self) -> bool:
        return self.headers.get("Host") == self.server.host

    def do_GET(self):
        if not self._host_valid():
            return self._json(403, {"error": "Use the printed loopback address."})
        if self.path != "/":
            return self._json(404, {"error": "Not found."})
        page = Path(__file__).with_name("index.html").read_text(encoding="utf-8").replace("__NONCE__", self.server.nonce).replace("__TOKEN__", self.server.token)
        self._send(200, page.encode(), "text/html; charset=utf-8")

    def do_POST(self):
        if not self._host_valid() or self.headers.get("Origin") != self.server.origin:
            return self._json(403, {"error": "Only same-origin loopback requests are accepted."})
        if not secrets.compare_digest(self.headers.get("X-Demo-Token", ""), self.server.token):
            return self._json(403, {"error": "Invalid demo session token."})
        if self.path != "/api":
            return self._json(404, {"error": "Not found."})
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            return self._json(415, {"error": "JSON required."})
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if not 0 < n <= MAX_BODY or self.headers.get("Transfer-Encoding"):
                return self._json(413, {"error": "Request too large or missing size."})
            data = json.loads(self.rfile.read(n))
            if not isinstance(data, dict):
                raise ValueError("Expected an object.")
            result = self._dispatch(data)
            return self._json(200, result)
        except (ValueError, TypeError, KeyError, PermissionError, RuntimeError, LookupError) as e:
            return self._json(400, {"error": str(e)[:300]})
        except Exception:
            return self._json(500, {"error": "The memory backend could not complete the request."})

    def _dispatch(self, data: dict) -> dict:
        action = _text(data, "action", limit=30)
        scope = _scope(self.server, data)
        with MemoryStore(self.server.db) as store:
            session = SessionMemory(store, scope, policy=self.server.policy)
            result: dict[str, Any] = {}
            if action == "snapshot":
                pass
            elif action == "append":
                record = session.append(_text(data, "text"),
                                        source="synthetic:demo-input", kind=_text(data, "kind", "event", 30))
                result["record"] = record.as_context()
            elif action == "checkpoint":
                key = _text(data, "key", "working-state", 128)
                existing = next((m for m in session.list() if m.key == "checkpoint:" + key), None)
                record = session.checkpoint(key, _text(data, "text"), source="synthetic:demo-checkpoint",
                                            expected_version=existing.version if existing else 0)
                result["record"] = record.as_context()
            elif action == "recall":
                budget = data.get("budget", 2000)
                if type(budget) is not int or not 2 <= budget <= 16000:
                    raise ValueError("Budget must be an integer between 2 and 16000.")
                pack = session.recall(_text(data, "query", "", 1000), budget=budget, limit=24)
                result["context"] = asdict(pack)
                result["budget"] = budget
            elif action == "promote":
                if data.get("approved") is not True:
                    raise PermissionError("Explicit approval is required.")
                record = session.promote(_text(data, "id", limit=80),
                                         _text(data, "key", limit=128), approved=True, kind="fact")
                result["record"] = record.as_context()
            elif action == "end":
                if data.get("approved") is not True:
                    raise PermissionError("Confirm closing this demo session.")
                result["cleared"] = session.end()
            else:
                raise ValueError("Unknown action.")
            result.update(_pack(store, session, scope))
            return result


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--ttl", type=int, default=300, help="Demo record TTL in seconds (1–3600).")
    if not 1 <= (args := parser.parse_args(argv)).ttl <= 3600:
        parser.error("--ttl must be between 1 and 3600")
    with tempfile.TemporaryDirectory(prefix="agent-memory-demo-") as folder:
        with DemoServer(Path(folder) / "memory.sqlite", args.port, args.ttl) as server:
            print(f"Agent Memory Lab: {server.origin}\nSynthetic data only. Ctrl+C to stop.", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass



if __name__ == "__main__":
    main()
