# LaborForge Memory System

_Last updated: 2026-04-16 (memory launch redesign, Phase 1–12)_

This document is the canonical reference for how agents in LaborForge remember
things. It covers the storage substrate, the retrieval pipeline, multi-tenant
isolation, the write-time classifier, lifecycle management, GDPR purges, and
the evaluation harness.

For the "why", see the audit report in the launch PR description. This doc is
the "how it works today".

---

## 1. Substrate

**Primary store: PostgreSQL.** The `agent_memories` table holds one row per
memory. The embedding column uses `pgvector` (1536 dims, cosine distance via
the HNSW index). Full-text search uses a generated `tsvector` column indexed
with GIN. A trigram index on `content` backstops fuzzy dedup lookups.

Key columns added in the Phase 1 launch migration (`7a1e9c0b2d4f_phase1_memory_launch_redesign`):

| Column | Purpose |
|---|---|
| `embedding vector(1536)` | pgvector column; replaces the old JSON-in-Text representation |
| `tsv TSVECTOR GENERATED` | weighted tsvector (content=A, category=B) |
| `valid_from`, `valid_to` | temporal fact validity; `valid_to IS NULL` = currently true |
| `superseded_by_memory_id` / `supersedes_memory_id` | supersession chain |
| `write_capability` | `personal` \| `institutional` \| `procedural` — gate at MCP layer |
| `contradicts_memory_ids` | JSONB array; set by the write classifier |
| `distilled_from_memory_ids` | JSONB array; set by distill-before-evict |

New tables added in the same migration:

- `purge_audit` — immutable GDPR/CCPA audit log (hashes + counts, never content)
- `retrieval_metrics` — one row per retrieval call; feeds the admin dashboard
- `memory_eval_runs` — one row per benchmark run (LongMemEval, LoCoMo, IMS, …)

**Row-Level Security** is enabled on the memory tables. The application sets
`SET LOCAL app.ecosystem_id = <id>` at transaction start via a SQLAlchemy
`after_begin` event listener (`modules/database_rls.py`). The listener is
installed by both the FastAPI middleware (`RLSMiddleware`) and the Celery
worker init. Tasks that deliberately cross tenants must run under a Postgres
role with `BYPASSRLS`.

---

## 2. Provider layers

All three of these are independent, cascading-configured, and swappable:

### 2.1 Memory provider — `modules/providers/memory/`

End-to-end memory store. Providers: `native` (Postgres, default), `mem0`, `zep`.
Factory: `get_memory_provider(db, ecosystem_id)`. Cascade: ecosystem → admin
→ platform default (`native`). Selection affects where memories physically
live.

### 2.2 Vector index — `modules/providers/memory/vector_index/`

Sub-component of the native provider. Defines how ANN search is executed.
Providers: `pgvector-hnsw` (default), `pgvector-ivfflat`, and stubs for
`qdrant`, `pinecone`, `weaviate`, `chroma`. Stubs raise on first use with a
clear "not implemented" message; register a real implementation and they just
work.

Config path: `ecosystem.settings.memory.vector_index = {"provider": "…", "config": {…}}`.
Search-quality knobs live in `config` (e.g. `search_ef` for HNSW, `probes` for
IVFFlat).

### 2.3 Reranker — `modules/providers/memory/reranker/`

Cross-encoder second stage in hybrid retrieval. Providers: `none` (default),
`cohere` (rerank-v3.5), `voyage` (rerank-2), `ollama-local`, `passthrough`
(auto-routes based on the ecosystem's embedding provider family).

Config path: `ecosystem.settings.memory.reranker = {"provider": "…", "model": "…", "config": {…}}`.
Per-agent override is honored at `memory_store.search(..., agent_override={…})`
— agents whose manifest specifies a rerank provider get it, the rest use the
ecosystem default. Reranker failures don't break retrieval; the pipeline falls
back to the pre-rerank ordering and emits a warning.

---

## 3. Retrieval pipeline — `modules/memory/retrieval.py`

`HybridRetriever.retrieve(query, filters, limit, as_of)` runs end-to-end:

1. **Embed the query** via the ecosystem's embedding model.
2. **Dense candidates** via the vector index (~50 hits, ANN).
3. **Lexical candidates** via `tsv @@ plainto_tsquery(...)` + `ts_rank_cd` (~50).
4. **RRF fusion** merges the two ranked lists into one (k=60, canonical).
5. **Load rows** for the top ~30 fused candidates. Apply importance weighting.
6. **Rerank** (optional) with the configured cross-encoder → top-K.
7. **Update access stats** on returned memories.
8. **Record a `retrieval_metrics` row** with hit flag, latency, uplift, mode.

Temporal filter: callers pass `as_of` to reconstruct "what was true at X":

```python
(valid_from IS NULL OR valid_from <= as_of)
AND (valid_to IS NULL OR valid_to > as_of)
```

Three legacy entry points on `LaborForgeMemoryStore` (which now delegate
entirely to `HybridRetriever`):

- `search(namespace, query, limit, cross_category, as_of, agent_override)` — primary
- `search_about_entity(ecosystem_id, about_entity_type, about_entity_id, ...)` — shared subject
- `search_institutional(ecosystem_id, ...)` — ecosystem-wide shared knowledge

`find_similar_memories(...)` uses SQL-native pgvector cosine directly (no
Python loop), for fast dedup checks on the write path.

---

## 4. Prompt integration

Memory appears in two canonical prompt sections (see
`modules/conversations/unified_prompt_builder.py`):

- **`memory_stable`** — _cacheable_. Top institutional facts + stable high-importance
  about-user / about-agent facts. Query-independent so the prompt prefix hash
  stays constant across turns; participates in Anthropic prompt caching. Budget
  1200 tokens by default.
- **`memory_context`** — _turn-dynamic_. Query-relevant retrieved memories from
  the hybrid pipeline. Budget 400 tokens.

Writes invalidate the Redis retrieval cache for any entity bindings the write
touches (both creator and about_entity). See `modules/memory/retrieval_cache.py`.

---

## 5. Write-time classifier — `modules/memory/write_classifier.py`

On every semantic_fact / semantic_relationship / semantic_preference write,
we run a micro-classifier against similar existing memories and choose one of:

- **duplicate** → increment `occurrence_count`, drop the new row.
- **supersedes** → mark the older memory `valid_to = NOW()`, link both ways
  via `superseded_by_memory_id` / `supersedes_memory_id`, add a `refines` link.
- **contradicts** → flag both `requires_verification = TRUE`, record in
  `contradicts_memory_ids`, add a `contradicts` link.
- **independent** → plain insert.

Mode is configurable per ecosystem via `memory.write_classifier_mode`:

- `inline` (default) — run every time.
- `threshold:N` — run only when importance ≥ N.
- `background` — caller enqueues a Celery task; insert is immediate.
- `disabled` — skip entirely.

Classifier failures are non-fatal. The memory still inserts as `independent`.

---

## 6. Capability gate — `modules/memory/capability_gate.py`

Enforced at the MCP layer. Three capabilities: `personal`, `institutional`,
`procedural`. Resolution order:

1. `agent.settings.memory.*` — per-agent override
2. `ecosystem.settings.memory.agent_capabilities[slug]`
3. Role heuristic (slugs `the-historian`, `the-strategist`, `admin`,
   `admin-agent`, `the-manager`, `chronicler` get `write_institutional=True`)
4. Platform default: `{write_personal: true, write_institutional: false, write_procedural: false}`

`enforce_write_capability(...)` raises `MemoryCapabilityError` on denial; the
MCP `save_agent_memory` tool surfaces this as a structured error response.

---

## 7. Lifecycle — Celery Beat tasks

All scheduled via `celery_app.conf.beat_schedule`.

| Task | Cadence | What it does |
|---|---|---|
| `memory-extraction-every-15-minutes` | every 15 min | LLM-powered extraction from conversations (existing) |
| `memory-consolidation-daily` | daily | Merge/deduplicate similar memories (existing) |
| `memory-decay-weekly` | weekly | Time + access decay on importance (existing) |
| `memory-expired-cleanup-hourly` | hourly | Delete `expires_at < NOW()` (existing) |
| `memory-verification-tasks-every-4-hours` | every 4h | Surface `requires_verification=True` memories (existing) |
| **`memory-distill-and-evict-weekly`** | weekly Sun 04:37 | **Phase 4:** distill low-importance old memories, save residual facts with provenance, delete originals |
| **`memory-prune-retrieval-metrics-daily`** | daily 05:22 | **Phase 4:** prune `retrieval_metrics` > 30 days |
| **`memory-vector-reindex-monthly`** | monthly day 3 06:17 | **Phase 4:** rebuild vector indexes; benign on HNSW, important on IVFFlat |

---

## 8. GDPR / right-to-be-forgotten

One service, `modules/services/memory_purge_service.py::purge_entity()`. Cascades
across `agent_memories`, `memory_links` (FK), `retrieval_metrics`, entity-scoped
log rows, Redis retrieval cache, and external providers (`mem0.delete_for_entity`
if available). Writes an immutable `purge_audit` row with hashes + counts.

**Exposed via:**
- Admin API: `POST /admin/memory/purge` (superuser only)
- Admin API: `GET /admin/memory/purge/audit` (list recent audits)

**Deliberately NOT exposed via MCP.** Agents cannot forget users.

**TODO (follow-up):** `lf memory purge` CLI command in `cli/internal/cli/cli.go`.

---

## 9. Observability

- `retrieval_metrics` table — per-call details. Pruned at 30 days.
- `GET /admin/memory/metrics/summary?ecosystem_id=&window_hours=` — aggregate
  hit rate, p50/p95 latency, rerank uplift, mode breakdown, cache-hit rate.
- Per-retrieval log line via `LoggingContext` with `category=memory`.

OTEL span instrumentation of embedding / rerank / retrieval stages is a
follow-up.

---

## 10. Evaluation harness

`tests/eval/memory/`.

- `harness.py` — generic benchmark runner. Ingests sessions through the real
  extractor; runs questions through the real pipeline; writes to `memory_eval_runs`.
- `longmemeval_adapter.py` — LongMemEval adapter. Gated on `LONGMEMEVAL_PATH`.
- `test_longmemeval_smoke.py` — pytest entry point for the smoke subset.

Scoring primitives (`score_recall_at_k`, `score_answer_accuracy`) are shared
across adapters.

To add an adapter:
1. Subclass `BenchmarkAdapter`.
2. Implement `load_sessions`, `load_questions`, `score`.
3. Add a pytest file gated on whatever env var identifies the dataset.

---

## 11. Deployment notes

- **RLS role separation is automatic.** The Postgres init script
  (`docker/initdb/01-rls-roles.sh`) creates `laborforge_app` (no BYPASSRLS)
  and `laborforge_admin` (BYPASSRLS) on first boot; both compose files inject
  `DATABASE_URL` (app) and `ADMIN_DATABASE_URL` (admin) into every service.
  A backstop Alembic migration (`a1c7r8e5f9d2`) repeats the creation
  idempotently for existing volumes. `lf doctor` verifies and
  `lf doctor --repair-rls-roles` repairs. No manual SQL.
- **Production passwords:** set `LABORFORGE_APP_PASSWORD` and
  `LABORFORGE_ADMIN_PASSWORD` before `docker compose up`. The prod compose
  fails fast if either is unset.
- **pgvector extension:** `CREATE EXTENSION IF NOT EXISTS vector` is in the
  migration; make sure your Postgres image has pgvector compiled in
  (the dev/prod compose files use `pgvector/pgvector:pg15`).
- **Redis DB numbering:** memory retrieval cache uses Redis DB 3
  (Celery broker=0/1/2). Override via `CELERY_BROKER_URL`.

---

## 12. Reset / launch

See [MEMORY_LAUNCH_CHECKLIST.md](./MEMORY_LAUNCH_CHECKLIST.md) for the operator
runbook to bring the stack up from empty through to a green LongMemEval smoke.

---

## Appendix A — File index

| Area | File |
|---|---|
| Schema model | [modules/_models_core.py](../../modules/_models_core.py) (AgentMemory, MemoryLink, PurgeAudit, RetrievalMetric, MemoryEvalRun) |
| Migration | [alembic/versions/7a1e9c0b2d4f_phase1_memory_launch_redesign.py](../../alembic/versions/7a1e9c0b2d4f_phase1_memory_launch_redesign.py) |
| RLS listener | [modules/database_rls.py](../../modules/database_rls.py) |
| RLS middleware | [modules/middleware.py](../../modules/middleware.py) (`RLSMiddleware`) |
| Hybrid retrieval | [modules/memory/retrieval.py](../../modules/memory/retrieval.py) |
| Retrieval cache | [modules/memory/retrieval_cache.py](../../modules/memory/retrieval_cache.py) |
| Write classifier | [modules/memory/write_classifier.py](../../modules/memory/write_classifier.py) |
| Capability gate | [modules/memory/capability_gate.py](../../modules/memory/capability_gate.py) |
| Memory store (domain logic) | [modules/conversations/memory_store.py](../../modules/conversations/memory_store.py) |
| Vector index factory | [modules/providers/memory/vector_index/](../../modules/providers/memory/vector_index/) |
| Reranker factory | [modules/providers/memory/reranker/](../../modules/providers/memory/reranker/) |
| Purge service | [modules/services/memory_purge_service.py](../../modules/services/memory_purge_service.py) |
| Lifecycle tasks | [modules/tasks/memory_tasks.py](../../modules/tasks/memory_tasks.py) |
| MCP memory server | [modules/mcp_servers/memory/server.py](../../modules/mcp_servers/memory/server.py) |
| Admin API | [modules/api/admin.py](../../modules/api/admin.py) (`/admin/memory/*`) |
| Prompt sections | [modules/conversations/unified_prompt_builder.py](../../modules/conversations/unified_prompt_builder.py) + [prompt_contract.py](../../modules/conversations/prompt_contract.py) + [prompt_budget.py](../../modules/conversations/prompt_budget.py) |
| Eval harness | [tests/eval/memory/](../../tests/eval/memory/) |
