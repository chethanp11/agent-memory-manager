# Agent Memory Manager

**Give an AI agent a working memory without sending its entire history to the model on every step.**

[Interactive memory walkthrough](https://chethan-space.vercel.app/projects/agent-memory-manager) · [The customer perspective](https://chethan-space.vercel.app/insights/what-should-an-agent-remember) · [Python example](examples/delivery.py)

## Which facts should carry over?

A fictional banking assistant handles a replacement card. The customer wants branch pickup for C42, the dispatch estimate changes and the customer separately opts into text updates. A transcript can mix the three facts. I keep each with its own source and lifetime.

![Branch pickup belongs to C42, the temporary estimate expires and the approved preference can carry into a new session.](docs/diagrams/delivery.svg)

## The solution

![Architecture showing application, session memory, SQLite store, temporary and durable memories, and bounded model context](docs/diagrams/architecture.svg)

This provider-neutral Python library captures events, observations and checkpoints in a scoped session, selects relevant records inside an explicit payload budget and recovers source evidence by record ID and version. When a task ends, its temporary memory can be cleared. Only explicitly approved information is promoted to persistent memory.

| Temporary memory | Durable memory |
|---|---|
| The current investigation, tool results and working decisions | Facts or preferences explicitly approved for reuse |
| Bound to one session; finite lifetime and storage quotas when using SessionMemory | Accessible in other sessions of the same tenant, owner and agent |
| Can be deleted at session end | Independently versioned and retained under caller policy |

This is **agent/application memory**, not model training, model weights or the model's KV cache.

## Try it

The core library uses Python 3.10+ and the standard library.

```sh
python -m pip install .
python -m unittest discover -s tests -v
python examples/delivery.py
python -m demo.server --port 8765
```

The interactive demonstration is separate from the installable library, in the top-level demo directory. Run it from a repository checkout after installing the library. It uses synthetic data and a real Python memory backend. Open the local address printed by the demo. It is for exploration on loopback, not a production web service.

## Follow one task across sessions

The [delivery example](examples/delivery.py) uses a controlled clock, in-memory SQLite and fictional identities. No API key or model call is required.

1. Append the branch pickup note and write an arrival checkpoint for 8 am. Update the same key to 9 am using the previous version. Version 1 stays available until expiry or closure.
2. Append a separate text preference. Recall the three current records using the word “card”. The previous checkpoint is available by ID and version but is not a fourth candidate.
3. After checking the customer’s separate opt-in, promote only the preference with an illustrative 30-day lifetime. End Monday’s task.
4. Advance the clock three days. Check that the same owner can recall the preference, a different owner receives an empty packet and the old session records are gone.

![A budget of 512 bytes admits two records and omits the pickup instruction.](docs/diagrams/packing.svg)

| Budget in bytes | Serialized bytes | Included | Omitted |
| ---: | ---: | ---: | ---: |
| 2 | 2 | 0 | 3 |
| 256 | 241 | 1 | 2 |
| 512 | 512 | 2 | 1 |
| 1,024 | 789 | 3 | 0 |

At 512 bytes the assistant has the latest arrival time and text preference. It still needs the pickup instruction before answering a question about location. Inspect `packet.omitted` for references to ranked records that did not fit. A query that misses a record will not list it as omitted.

## Use it in an agent

```python
from agent_memory import MemoryStore, Scope, SessionMemory

# A live application derives identity from an authenticated principal.
scope = Scope("bank", "client-7", "card", "mon")
with MemoryStore() as store:
    task = SessionMemory(store, scope)
    first = task.checkpoint("eta", "Card due at 8 am.",
                            source="dispatch:1", expected_version=0)
    task.checkpoint("eta", "Card due at 9 am.",
                    source="dispatch:2", expected_version=first.version)
    packet = task.recall("card", budget=512)
    print(packet.text)
    print(store.get(scope, first.id, version=1).text)
    task.end()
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
