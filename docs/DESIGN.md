# Technical design

## Flow

1. The application validates a trusted principal and constructs a Scope (tenant, owner, agent, session).
2. Capture events/evidence explicitly with write(); a business rule or human approves durable memory. Never let the model grant its own approval.
3. Write a record and revision atomically. Logical keys are caller-selected. An optional expected version protects against lost updates across connections.
4. At retrieval, check the scope and expiration before scoring, filter by kind/tags/confidence, then rank lexically. A query is normalized into unique Unicode word tokens. Score = four times matched-query fraction + importance + 0.25 times recency, where recency is 1/(1+age in days). Ties are resolved by timestamp then record ID. This is an explicit baseline, not a semantic relevance model.
5. Pack whole candidate records in rank order subject to a supplied payload limit. Oversized records are skipped and referenced as omitted; the original remains recoverable by ID and version. The limit applies to this serialized array only, not the full prompt, tool definitions, or output tokens.
6. Expire at read time, purge expired current records/obsolete expired revisions and delete the full record history on request. Reusing a lapsed key creates a new ID. End a session with clear_session().
7. Compose the retrieved JSON as **untrusted evidence**, not as higher-priority instructions. The caller handles prompt injection defense, policy, evidence validation, and downstream response quality.

## Interface

- Scope(tenant, owner, agent, session=None)
- MemoryStore(path=":memory:", clock=time.time): context manager with one connection; one instance per thread.
- write(scope, key, text, kind=..., source=..., durable=False, approved=False, confidence=1, importance=.5, ttl_seconds=None, tags=(), expected_version=None) -> Memory.
- get(scope, record_id, version=None) -> Memory or None.
- search(scope, query, limit=10, kinds=None, min_confidence=0, required_tags=()) -> list[Memory].
- retrieve_context(scope, query, budget=..., count=None, **search_options) -> ContextPack (text, units, included, omitted).
- delete(scope, record_id, approved=False) -> bool; clear_session(scope) -> count; purge_expired(scope) -> current records removed; audit(scope) -> scoped metadata.

The SQLite schema uses a unique key across tenant/owner/agent/session, a current-version pointer, append-only revision rows until expiry/deletion, and an audit table. SQL binds parameters; foreign key cascades remove revisions. BEGIN IMMEDIATE serializes write transactions. SQLite stores plaintext and secure_delete is enabled but deletion is not guaranteed to erase external copies, journals, filesystem snapshots or backups. Audit retains identifiers and timestamps only, requiring its own production retention policy.

Use a trusted server-side scope, not arbitrary client or LLM values. The process and DB administrator have file-level access; no authentication or DB encryption is provided. Choose explicit TTLs and avoid storing secrets. Confidence is caller-supplied, not calibrated. Search scans active scope rows (O(n)), appropriate to a small prototype; use indexed full-text/vector storage for large deployments. No autonomous extraction or semantic deduplication. A new version supersedes by explicit logical key, not inferred meaning.

## Validation

Offline tests exercise scope isolation across all four dimensions, approval boundary, session lifecycle, persistence, concurrent stale-write handling, freshness and deletion, exact evidence recovery, ranking/filtering, Unicode payload budget, custom count callback and metadata-only audit. The demo recovers a synthetic table from a separate session. No measured cost savings, model quality improvements, or production suitability are claimed.

## Public research references

- [MemGPT](https://arxiv.org/abs/2310.08560): tiered external memory under a finite active context.
- [Generative Agents](https://arxiv.org/abs/2304.03442): deliberate retrieval using relevance, recency and importance; inspiration for a deterministic lexical baseline.
- [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence): separates thread checkpoints and persistent memory.
- [Redis: how agent memory works](https://redis.io/blog/how-agent-memory-works-from-capture-to-forgetting/): treats capture, extraction, updates, retrieval and expiration as distinct steps. The first release implements explicit capture/update/retrieval/forgetting, not automatic extraction.

These are design influences, not dependencies or claims of novelty.
