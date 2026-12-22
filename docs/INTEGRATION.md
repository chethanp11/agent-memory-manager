# Integrate with an existing agent application

## 1. Start with the task lifecycle

![Model and memory integration loop](diagrams/integration.svg)

Imagine you already have an agent that answers a question by iterating through planning, tool calls and model calls. Add memory at the boundaries of those steps instead of embedding memory logic in every prompt.

| Existing application step | Add this operation |
|---|---|
| Request arrives | Authenticate and construct a new Scope |
| A tool completes | append the observation with its source |
| Plan changes | checkpoint the named state, using the known version |
| Before the next model call | recall context within the remaining budget |
| Approved facts are identified | promote only specifically authorized records |
| Task completes or is abandoned | end, or run retention cleanup according to policy |

## 2. Minimal example

```python
from agent_memory import MemoryStore, Scope, SessionMemory, SessionPolicy

# Derive identity fields on the trusted side of your application.
scope = Scope("tenant-a", "owner-a", "analytics-agent", "investigation-17")
policy = SessionPolicy(ttl_seconds=900, max_records=100,
                       max_record_bytes=16384, max_session_bytes=262144)

with MemoryStore("memory.sqlite", busy_timeout_ms=5000) as store:
    session = SessionMemory(store, scope, policy=policy)

    item = session.append(
        "Jan: 100 units; Feb: 120 units.",
        source="synthetic:query-result-17", kind="evidence"
    )
    plan = session.checkpoint("plan", "Compare February with January.",
                              source="synthetic:planner")

    # Use the current question and the remaining context allocation.
    context = session.recall("February units", budget=2048)
    print(context.text)

    # A later tool or validator can recover exact evidence while valid.
    print(store.get(scope, item.id, version=item.version))

    # This Boolean must come from a trusted, actual authorization decision.
    # In production a model is never allowed to grant its own approval.
    # session.promote(item.id, "verified-result", approved=True)

    session.end()
```

Only call end() once no future action relies on temporary evidence. If a workflow must pause across process restarts, keep the same verified session ID and use a file-backed database, with a suitable fixed policy: the same session must resume with precisely the same policy. If the workflow is complete, use a new ID next time.

The package doesn't require an LLM SDK. Send context.text to your own model adapter (as data, not higher-priority instructions) and reserve separate budget for user messages, system instructions, tools, and output. Version references can also support independent evidence verification.

## 3. Handling operational outcomes

| Situation | Recommended action |
|---|---|
| Memory budget does not fit a record | Use omitted references; if needed, explicitly load authorized evidence rather than silently clipping it |
| A write raises CapacityError | Stop and choose deliberate cleanup or a new, appropriately scoped task; never suppress the missing observation |
| ConflictError (version conflict) | Reload the current checkpoint, reconcile the changes and retry only if appropriate |
| Record expired or SessionClosedError | Treat the old state as unavailable; start a fresh session or recompute evidence |
| SQLite lock/fault | Fail the agent step explicitly; retry only appropriate idempotent operations under bounded backoff |
| Durable promotion not approved | Do not promote |

## 4. Local visual demonstration

The core Python package is installed from `src/agent_memory/`; the demo is a separate top-level `demo/` directory, excluded from installation. From a repository checkout run the following. Alternatively, run `PYTHONPATH=src python -m demo.server --port 8765` without installing the package.

```sh
python -m pip install .
python -m demo.server --port 8765
```

Open the local address displayed by the command. The demo illustrates temporary records and memory retrieval through the actual library, using synthetic data. Keep it local; it is not a network service or authentication mechanism.

## 5. Deployment readiness checklist

The library supplies the component; application/platform owners must complete the following before making production traffic depend on it:

- [ ] **Identity:** Authenticate requests, enforce authorized tenant/owner/agent/session IDs and prevent a model or client from forging them.
- [ ] **Persistence:** Choose file-backed SQLite on a local, secured volume ([WAL details](https://www.sqlite.org/wal.html); one writer at a time). Use one store connection per thread, bounded concurrency and a compatible schema version across all local processes; validate locking behavior.
- [ ] **Privacy:** Avoid storing unnecessary personal data, passwords or access tokens. Encrypt storage/backups and manage key access, permissions, expiry, audit retention and deletion of external copies.
- [ ] **Limits:** Tune memory quotas and TTLs against workload; monitor storage, rejected writes, lock waits and retrieval latency. Schedule a trusted maintenance worker to call `store.sweep_expired(limit=1000)` until the bounded batches are exhausted. Keep the global sweep outside any model/client-accessible tool interface.
- [ ] **Security:** Treat memory data as untrusted; test injection, unauthorized ID access and promotion authorization at the application boundary.
- [ ] **Quality:** Evaluate evidence recovery, relevance and answer quality on representative tasks; measure actual context size and cost, not assumed savings.
- [ ] **Operations:** Test crash recovery, backup/restore, schema upgrades, rollback, and storage/throughput failure conditions. Assign owners for alerting and maintenance.
- [ ] **Scale:** Prefer single-node local SQLite where the workload fits. For horizontal deployment or centrally governed multi-user memory, select an appropriate service/backend and implement independent authorization.

The browser demonstration is not a deployment template; the reusable API is the integration surface.

## 6. Migration from 0.1

Upgrade with a backup and a maintenance window. The first open of an older database adds the sessions table and sets schema version 2. A newly registered legacy session receives the policy TTL cap on its existing records; previously retained data may exceed the new quota, in which case later writes are rejected until space is freed. The old direct MemoryStore API remains available. Use SessionMemory for bounded temporary state. A closed session retains a metadata-only tombstone to prevent accidental ID reuse; establish an operational tombstone retention policy before deploying at scale.
