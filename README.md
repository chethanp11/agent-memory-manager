# Agent Memory Manager

**Give an AI agent a working memory without sending its entire history to the model on every step.**

## The problem 

Imagine a reporting assistant asked to investigate an increase in returns. It looks up five sources, executes several queries, checks the calculation and prepares an answer. Each step creates more context. Without structured memory, the agent may forget a prior result, mix results from different requests, repeat work, or accumulate an ever-growing prompt.

The answer is not to remember everything forever. The assistant needs a temporary working area for the current task, a deliberate way to retain reusable facts and a means of recovering original evidence.

## The solution

![Architecture showing application, session memory, SQLite store, temporary and durable memories, and bounded model context](docs/diagrams/architecture.svg)

This provider-neutral Python library captures events, observations and checkpoints in a scoped session; selects relevant records inside an explicit payload budget; and recovers source evidence by record ID and version. When a task ends, its temporary memory can be cleared. Only explicitly approved information is promoted to persistent memory.

| Temporary memory | Durable memory |
|---|---|
| The current investigation, tool results and working decisions | Facts or preferences explicitly approved for reuse |
| Bound to one session; finite lifetime and storage quotas when using SessionMemory | Accessible in other sessions of the same tenant, owner and agent |
| Can be deleted at session end | Independently versioned and retained under caller policy |

This is **agent/application memory**, not model training, model weights or the model's KV cache.

## Try it

Python 3.10+; no required third-party runtime packages for the core library.

```sh
python -m pip install .
python -m unittest discover -s tests -v
python -m demo.server --port 8765
```

The interactive demonstration is separate from the installable library, in the top-level demo directory. Run it from a repository checkout after installing the library. It uses synthetic data and a real Python memory backend. Open the local address printed by the demo. It is for exploration on loopback, not a production web service.

## Use it in an agent

```python
from agent_memory import MemoryStore, Scope, SessionMemory, SessionPolicy

# In production: derive these identifiers from an authenticated principal.
scope = Scope("example-company", "analyst-42", "report-agent", "run-001")

with MemoryStore("memory.sqlite") as store:
    session = SessionMemory(store, scope, policy=SessionPolicy(ttl_seconds=3600))
    session.append("February returns: 120 units.", source="synthetic:query-1",
                   kind="evidence")
    session.checkpoint("plan", "Compare February and January.", source="synthetic:plan")
    packet = session.recall("February returns", budget=2048)
    print(packet.text)   # Compact JSON, including IDs, versions and provenance
    session.end()        # Close this task and clear its temporary records
```

For integration with a token budget, pass a deterministic tokenizer callback such as `count=lambda text: len(tokenizer.encode(text))` using your model's tokenizer. Otherwise size means UTF-8 bytes. Reserve the rest of the prompt, tool schemas, message framing and response tokens separately.

## What you get

| Feature | What it means in practice |
|---|---|
| Session-first API | Append, checkpoint, list, recall, inspect occupancy, promote, end |
| Scope checks | Filter by tenant, owner, agent and session |
| Retention and capacity controls | Session TTL, per-record size, record count and logical storage quota; reject excess writes explicitly |
| Reliable revisions | Optimistic version checks and retrieval of original evidence while valid |
| Relevant context | Deterministic keyword ranking, whole-record packing, budget and omission reporting |
| Storage | SQLite; file-backed WAL and bounded lock waiting, with a local process/service boundary; backend protocol available |
| Approval | Durable retention is explicitly approved by the caller |
| Observability | Metadata-only audit plus session occupancy inspection |

## Explore the design

- [Requirements: what the library must do](docs/REQUIREMENTS.md)
- [Technical design: storage, lifecycle and retrieval](docs/DESIGN.md)
- [Integration guide: adoption and production checklist](docs/INTEGRATION.md)
- **Repository layout:** `src/agent_memory/` contains the installable library; `demo/` contains the optional visual demonstration. They are separate.

## Maintenance

Use `store.sweep_expired(limit=1000)` from a trusted maintenance worker to delete expired records across idle sessions. This is a privileged administrative method, not an agent tool.

## Deployment boundary

The library is a reusable component designed for a **single-node SQLite deployment** (or development), not a certified, complete production platform. Your application must authenticate identities, authorize memory operations, defend against prompt injection, encrypt and protect storage, manage backups and retention, and handle operational faults. Scope checks are not independent authentication. Test throughput with representative workload before deploying; do not share a database across network filesystems or horizontally scaled hosts. See the [integration checklist](docs/INTEGRATION.md) for the work still required before a production rollout.
