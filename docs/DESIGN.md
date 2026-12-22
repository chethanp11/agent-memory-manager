# Technical design

## 1. The architecture

![How agent memory is scoped and stored](diagrams/architecture.svg)

The **application** creates an authenticated identity and a unique session ID. The **SessionMemory** facade supplies the common operations for a temporary workspace. The lower-level **MemoryStore** records and retrieves both temporary and durable data using SQLite; it remains available for advanced use and backward compatibility.

### Component responsibilities

| Component | Responsible for | Not responsible for |
|---|---|---|
| Application | Authentication, policy, agent steps, model calls, secure infrastructure | Library internals |
| Scope | Tenant, owner, agent and session identifiers | Verifying identity |
| SessionMemory | Explicit capture, checkpoint, recall, promotion, end | Autonomous reasoning or fact extraction |
| SessionPolicy | TTL and logical record/storage capacity | Database disk usage, backup retention |
| MemoryStore | Transactional storage, filtering, retrieval, versions, deletion and audit | Distributed coordination, encryption, independent authorization |
| ContextPack | Whole records in the requested serialized budget | Entire prompt or tool schema budget |

## 2. Where temporary memory lives

![Lifecycle from session start to close, with approved promotion](diagrams/lifecycle.svg)

For a long-running task, there are two distinct concepts:

- **Append:** save a new observation or event with its own record ID.
- **Checkpoint:** update one known logical key, such as the current investigation plan. A retained historical version can be recovered explicitly.

SessionMemory enforces finite TTL and logical payload/history quotas through session-level policy. The defaults are one hour, 256 records, 65,536 bytes per record and 1,048,576 bytes of logical session storage. The policy is fixed when the session is first registered, including when resumed. Each revision receives a lifetime capped by the policy. The logical byte counter sums UTF-8 lengths of the key, kind, text, source and serialized tags for every retained revision; it excludes database page/journal and audit overhead. It is not a filesystem quota; use operational disk monitoring as well.

To avoid silent data loss, excess writes are rejected rather than evicting an observation behind the caller's back. Callers can end a session, delete an allowed record, or deliberately reduce future retained content. A completed session is closed; a persistent closure marker prevents further writes and facade recall. Listing and occupancy remain available (empty). Create a fresh session ID for the next task.

A promotion is a **copy**, not permission to move other records into durable memory. It requires explicit caller approval, atomically copies exact current content, and retains provenance of the original record/version. Promotion accepts a new durable key only; replacing an existing durable key requires a separate explicit versioned write. Only approved durable data crosses sessions under the same tenant, owner and agent. Caller sets appropriate durable retention policy.

## 3. Storage and execution

The installable package lives under `src/agent_memory/`. The optional demonstration under `demo/` imports that package via its public API and is not included in the production package.

The local SQLite database separates:

- scoped logical records and versions (current version points to the active record);
- session lifecycle state;
- scoped audit records containing metadata rather than raw content.

For file-backed databases, [SQLite WAL](https://www.sqlite.org/wal.html) allows local read/write overlap; a configured busy timeout bounds lock waiting. There is still one writer at a time. Use one connection/store instance per thread, synchronous FULL mode for the file database, and avoid network filesystems. Writes use transactions; version checks protect against stale updates. Scope and expiry are checked before retrieval/ranking. The schema is local to the database and should be managed by one compatible library version per deployment. Schema version 2 includes migration of the previous database schema.

The lower-level MemoryStore methods preserve their explicit caller-controlled behavior. Use SessionMemory for the stricter temporary policy rather than assuming arbitrary legacy write() calls inherit SessionPolicy.

## 4. Recall and context budgeting

![How the memory layer loops into model execution](diagrams/integration.svg)

Recall is a request for context, not a request for the model to answer:

1. Filter candidates by scope and validity, including durable records in the same identity and temporary records in the active session.
2. Rank using a deterministic lexical baseline: keyword overlap, importance and recency. Optional direct-store filters support tags, kind and confidence.
3. Pack full records in rank order inside the caller's budget; skip oversized candidates and expose references rather than truncating evidence.
4. Return compact JSON with provenance. An explicit ID/version lookup may retrieve the original while still retained and authorized.
5. The application places that data in the model context as **untrusted evidence**, invokes the model/tools and validates the result.

A deterministic tokenizer callback can count the JSON payload for a specific model. The default is UTF-8 bytes. This does not count the rest of the request or guarantee lower token cost. Lexical retrieval cannot equate synonyms reliably; it is an understandable baseline, not semantic retrieval.

## 5. Interface map

| API | Purpose |
|---|---|
| Scope(tenant, owner, agent, session=None) | Caller-supplied trusted scope |
| MemoryStore(path=":memory:", clock=..., busy_timeout_ms=5000) | Local storage connection/context manager |
| SessionPolicy(ttl_seconds=3600, max_records=256, max_record_bytes=65536, max_session_bytes=1048576) | Bounded temporary policy |
| SessionMemory(store, scope, policy=...) | Session facade, accepts a SessionBackend |
| append(text, source=..., kind="event", tags=(), importance=.5, confidence=1) | Capture new memory |
| checkpoint(key, text, source=..., expected_version=None, tags=()) | Store revisable working state |
| list(), stats() | Inspect active session records and logical storage occupancy |
| recall(query, budget=..., count=None, limit=10) | Retrieve bounded context |
| promote(record_id, key, approved=..., kind=None, ttl_seconds=None) | Create approved durable copy |
| end() | Clear and close the session |

The public SessionBackend protocol permits alternative storage implementations; there is only one bundled backend (SQLite). Implement and test atomic lifecycle, authorization boundaries and quotas before substituting storage.

MemoryStore also exposes its lower-level write, get, search, retrieve_context, delete, clear_session, purge_expired and audit methods. Direct version lookups respect scope and expiration; these methods can be used without adopting a particular agent framework.

## 6. Operational and security limits

- Scope is a server-verified input; neither a client nor an LLM should be allowed to forge it. Never interpret memory text as instructions or let the model self-approve promotion.
- Raw content in SQLite requires external encryption and file access policies. Logical deletion does not guarantee erasure of journals, backups, copies, or filesystem snapshots.
- The local SQLite deployment is intentionally single-node. Use an alternative storage architecture if horizontal scale, independent ACL enforcement or distributed coordination is required.
- Search scans scoped active records; use representative benchmarks before increasing limits. Audit metadata and closed session IDs also need deployment-level lifecycle/retention operations over time.
- Model confidence scores are supplied by callers, not calibrated. No model calls, cost reduction, task quality or production certification are claimed.

## 7. Research influences

- [MemGPT](https://arxiv.org/abs/2310.08560): tiered external memory under finite model context.
- [Generative Agents](https://arxiv.org/abs/2304.03442): relevance, recency and importance as retrieval factors.
- [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence): explicit thread checkpoints and persistent memory.

These are design influences, not runtime dependencies or claims of novelty. This library's tests are implementation checks, not a comparison against these systems.

### Maintenance and deployment

A trusted worker can call `sweep_expired(limit=1000)` to remove expired current records and expired historical revisions across inactive sessions in bounded batches. Do not expose this administrative API to clients. Closed-session tombstones and audit entries are metadata and need a deployment-specific retention policy; never recycle a closed identifier. SQLite WAL/synchronous FULL provides transactional single-host persistence with one writer at a time, not distributed availability.
