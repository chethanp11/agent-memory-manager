# What the memory library must do

## 1. Problem and success criteria

AI agents often conduct tasks over multiple calls to a model and to tools. Each call may expose decisions, facts or data. Sending all previous content with every call can enlarge the context; discarding history can lose context and evidence. Keeping the entire transcript permanently creates additional privacy and retention risks.

We want a bounded, isolated working area for each task, with reliable recall and deliberate permanent retention. Applications should be able to plug the same API into different agent frameworks.

![Temporary memory lifecycle](diagrams/lifecycle.svg)

### What should get remembered?

| Example | Memory type | Lifetime |
|---|---|---|
| "Fetched January claims" | Event | Temporary |
| "Compare current and prior month first" | Procedure / checkpoint | Temporary |
| Exact query output with source reference | Evidence | Temporary unless approved |
| "Count each new claim once, even if it reopens." | Fact | Durable only after approval |
| "Text me about card updates" | Preference | Durable only after approval |

The application selects the memory contents, classification and source. The library doesn't automatically decide what is true or worth retaining.

## 2. Functional requirements

| ID | Requirement | Observable acceptance criteria |
|---|---|---|
| R1 | Session lifecycle | A caller can write, read, clear and close a named session. A closed ID must not be reused for new session writes. |
| R2 | Isolation | Every read, write, recall, promotion and deletion is scoped. Another tenant, owner, agent or session cannot read private temporary records. |
| R3 | Temporary working area | Capture append-only events or update a checkpoint by logical key; inspect current records and occupancy. |
| R4 | Retention by default | SessionMemory requires finite positive TTL. Expired records cannot be recalled; cleanup removes expired data logically. |
| R5 | Capacity control | Enforce bounded record size, logical payload/history storage and record counts. Reject excess rather than silently delete evidence. |
| R6 | Memory types and provenance | Record kind, source, version, timestamps, confidence, importance and tags. Preserve exact data for authorized version retrieval. |
| R7 | Deliberate persistence | A caller-approved promotion copies the chosen record to durable memory with original provenance. Clearing its source session does not clear the approved durable copy. |
| R8 | Context relevance | Rank scoped active records deterministically, including useful approved memories from prior sessions of the same identity. |
| R9 | Context budget | Include only whole records that fit the caller's count; expose included/omitted references. Default measure is UTF-8 bytes. |
| R10 | Update integrity | Keep version history while retained. Reject stale updates with an expected version. |
| R11 | Forgetting | Logical deletion, expiry and session closure remove retained record data and history in the requested logical scope. No claim of secure erasure of backups. |
| R12 | Visibility | Provide scoped metadata-only audit and session occupancy. Avoid placing raw memory content in application logs. |
| R13 | Integration | Standard Python interface, durable SQLite file option and no model provider dependencies. |
| R14 | Learn by doing | Local UI demonstrates capture, storage, retrieval, isolation, promotion and end-of-session behavior against the backend. |

## 3. Quality and deployment requirements

- Correctness matters more than silently losing a tool result.
- SQLite transactions must protect multi-step writes; stale writes and storage limit conflicts must be handled explicitly.
- Validated application identities are mandatory. Caller approval is a policy decision, not a model output.
- Implement a secure deployment around this library: file permissions, encryption, access governance, backup retention, independent telemetry and concurrency/load testing.
- Lexical search must be measured against task-specific retrieval goals. Avoid treating ranking as semantic correctness or a fact check.

### Outside the current component

No full identity service, field-level consent system, encryption/key management, distributed memory backend, cross-identity sharing authorization, autonomous fact extraction, embedding search, regulatory certification, or production-grade demo web server is supplied. These are integration or future extension concerns, not features to infer from the examples.
