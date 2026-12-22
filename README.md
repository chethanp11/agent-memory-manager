# Agent Memory Manager

A small Python library for memory management in agentic systems. It stores session and durable memories, retrieves relevant records within a context budget, and preserves exact evidence references for recovery. It does not train models or manage model weights or KV caches.

## Quick start

Python 3.10+; no runtime dependencies.

```sh
python -m pip install .
python -m unittest discover -s tests -v
python examples/analytics_demo.py
```

```python
from agent_memory import MemoryStore, Scope

with MemoryStore("memory.sqlite") as memory:
    scope = Scope("demo", "user-1", "analyst", "run-1")
    record = memory.write(scope, "metric", "Revenue excludes returns.",
                          kind="fact", source="synthetic:definition",
                          durable=True, approved=True, expected_version=0)
    next_run = Scope("demo", "user-1", "analyst", "run-2")
    pack = memory.retrieve_context(next_run, "revenue", budget=800)
    print(pack.text)  # JSON with ID/version and provenance
    print(memory.get(next_run, record.id, version=record.version).text)
```

Use a caller-provided tokenizer for token budgets, e.g. `count=lambda text: len(tokenizer.encode(text))`. Without it, the budget is UTF-8 bytes, not tokens. Model framing and other prompt inputs are not counted. The caller controls selection, approval, expiry and model integration.

| Capability | Implemented |
|---|---|
| Working/session and cross-session memory | Scoped by tenant, owner, agent, session |
| Types | Events, facts, preferences, procedures, evidence, summaries |
| Version history, provenance, stale-write check | Yes |
| Search | Deterministic lexical ranking + tags/kind/confidence |
| Bounded context and evidence recovery | Yes |
| Forgetting | TTL, session clear, explicit delete, expiry purge |
| Storage | Local SQLite; restart persistence |
| Automatic extraction, vectors, distributed auth | Not included |

See [requirements](docs/REQUIREMENTS.md), [technical design and references](docs/DESIGN.md), and [tests](tests/test_store.py).

**Security boundary:** the caller authenticates and authorizes scopes, durable approvals and deletion. Never use model-provided identity or approval. Treat retrieved content as untrusted data and verify evidence before using it. Not production-ready without access controls, secure storage and retention for copies/backups. The library does not call a model or claim cost savings.
