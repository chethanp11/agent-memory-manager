# Requirements

## Purpose and boundaries

Provide agent applications with a small, provider-neutral persistence and retrieval layer. Keep short-lived task state separate from deliberately retained knowledge; retain original evidence rather than relying on lossy summaries. Return selected memories to the caller without making model calls. The library is an accelerator/reference implementation, not a production multi-tenant authorization service.

| ID | Requirement | Acceptance criteria |
|---|---|---|
| R1 | Session and durable memory | Separate session records and durable records; only durable records carry across sessions of the same identity. |
| R2 | Scoped retrieval | Filter by tenant, owner, agent and session before ranking. Direct ID lookups and mutations use the same boundary. |
| R3 | Memory taxonomy | Events, facts, preferences, procedures, evidence and summaries; source, confidence, importance, timestamps and tags required or explicitly defaulted. |
| R4 | Controlled retention | Caller must explicitly approve durable writes/deletes. Session records can be cleared without affecting others. |
| R5 | Updates | Scoped logical key maps to an incrementing version; optional compare-and-set rejects stale writes. Latest version is searched; explicit historical references recover originals while valid. |
| R6 | Retrieval | Deterministic lexical relevance, importance and recency ranking with kind, tag and confidence filters; no unrelated records for nonempty word queries. |
| R7 | Bounded context | Return valid compact JSON within caller-set budget. Default is UTF-8 bytes; optional caller tokenizer supplies exact payload count. Never silently clip evidence. |
| R8 | Forgetting | Expired records and versions are excluded from retrieval; purge and delete remove records and revisions; reusing an expired key does not expose old history. |
| R9 | Observability | Scoped metadata-only audit of writes, deletions and record expiry. |
| R10 | Integration | Standard-library SQLite backend and explicit evidence references; executable synthetic analytics example and offline tests. |

## Deferred features

Production identity/auth policy, field-level access/consent, encryption and managed storage, embedding/hybrid retrieval with measured recall, async memory extraction with validation, semantic conflict detection, shareable cross-agent namespaces with explicit grants, durable workflow checkpoint orchestration, distributed locks, audit export/retention, retention policies for historical backups, and benchmark datasets. Do not treat these as implemented.
