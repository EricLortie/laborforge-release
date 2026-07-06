# Embedding Architecture — Launch Readiness

**Status:** design doc — written before any schema or code changes.
**Author:** Claude (under Eric's direction)
**Date:** 2026-05-13
**Companion to:** [MEMORY.md](MEMORY.md), [MEMORY_LAUNCH_CHECKLIST.md](MEMORY_LAUNCH_CHECKLIST.md),
[TIERED_RAG_COLLECTIONS_PLAN.md](TIERED_RAG_COLLECTIONS_PLAN.md)

## Why this exists

The 2026-05 platform-functionality test surfaced what looked like a single
bug — "memory recall returns empty under local-mode" — and quickly broadened.
The real story is that the platform has **four distinct embedding-using
surfaces**, **two parallel abstractions** for managing them, and **zero
embeddings actually being computed** even under cloud-routed seed. The
architecture needs to be coherent before launch, and tenant requirements
will be diverse enough that "pgvector(1536) only" — the documented v1
position — won't carry us through.

This doc maps the current state, names the gaps, proposes a unified
launch architecture, and phases the work.

## Current state — what the platform actually has

### Four embedding-using surfaces

| Surface | Table | Storage | Dim policy | Index | Rows / with embeddings |
|---|---|---|---|---|---|
| Agent memory | `agent_memories.embedding` | `vector(1536)` (pgvector) | locked 1536 | HNSW | 87 / **0** |
| Document RAG | `ecosystem_document_chunks` + `ecosystem_vector_collections` | configurable per provider | **dim-aware** (`embedding_dimension` int column) | provider-managed | 0 / 0 |
| Ontology graph | `ontology_entities.embedding` | `text` (!), atttypmod 1536 | loosely typed | btree on id | 9 / **0** |
| MCP tool discovery | `mcp_discovered_tools.description_embedding` | `_float8` array, atttypmod 1536 | loosely typed | no vector index | 1363 / **0** |

Every surface has an embedding column or its equivalent. **Every surface
is currently empty.** The `ecosystem_vector_collections` registry that
fronts content RAG has 0 collections; `ecosystem_vector_providers` has 18
seeded rows (chroma + pgvector per ecosystem × 9 ecosystems) but every
single one has `embedding_model='disabled:none'`.

### Two parallel provider abstractions

1. **`modules/providers/memory/`** — designed for the memory subsystem.
   - `BaseMemoryProvider` ABC (full CRUD + search + capability flags).
   - `MemoryProviderFactory` knows `native`, `mem0`, `zep`.
   - Sub-layer `modules/providers/memory/vector_index/` for swappable
     vector indexes: real `pgvector_hnsw` + `pgvector_ivfflat`;
     stubs for `qdrant`/`pinecone`/`weaviate`/`chroma`.
   - Wired into `cascading_config.get_memory_provider_config(ecosystem_id)`.
   - **But: the active hot path (`LaborForgeMemoryStore`) bypasses the
     factory entirely** — it directly imports `pgvector_hnsw._format_vector`
     at line 1113 of `memory_store.py`, so seven call sites
     (`/api/memories`, MCP `memory` server, `graph_factory`, etc.) all
     reach pgvector without consulting the abstraction.

2. **`modules/providers/vector/`** — designed for content RAG.
   - `BaseVectorProvider` ABC.
   - `VectorProviderFactory` with **real implementations** for chroma,
     qdrant, pgvector, pinecone, weaviate, milvus.
   - Wired into `/api/vector_db`, `/api/internal_vector`, MCP `vector` server.
   - ChromaDB container is running but receiving only `/api/v1/version`
     heartbeats — nothing is reading or writing to it.

The two abstractions don't share code, don't share interfaces, don't
share configuration. They were built at different times for different
use cases. Their persistent state (`agent_memories.embedding` vs
`ecosystem_vector_collections`) is also schema-incompatible: memory's
column is locked to 1536; chunks' collections carry their dim per row.

### Why nothing has embeddings

The local-models overlay
([modules/local_models_overlay.py:95-103](../../modules/local_models_overlay.py))
explicitly drops `embedding` from the seeded capability list at seed time:

```python
DROPPED_CAPABILITIES: Tuple[str, ...] = (
    "image_generation", "image_analysis",
    "audio_generation", "audio_transcription",
    "video_generation", "video_analysis",
    "embedding",   # ← because no Ollama model produces 1536 dims
)
```

So at runtime, `UnifiedModelResolver(capability="embedding")` returns
`provider=disabled, model=disabled/none` for every ecosystem. **No code
path even attempts embedding generation.** That's why all four surfaces
are empty, not just memory.

Outside local mode (cloud-routed seed), the situation isn't much
better: the memory hot path doesn't run embedding generation during
`save_agent_memory` at all — there's a write classifier, a TTL
classifier, and a row insert, but no embedding step. The HNSW index
exists; it indexes NULLs across all 87 memories.

### Mem agent's dependency on this pipeline

The Mem system agent
([persona](../../imports/packages/platform/ecosystems/admin/agents/mem.yaml))
is the platform's memory steward. Its stewardship Celery tasks live
in [modules/tasks/mem_stewardship_tasks.py](../../modules/tasks/mem_stewardship_tasks.py):

- **`consolidate_memories`** — merges near-duplicates the write
  classifier missed. **Needs semantic similarity → needs embeddings.**
- **`tier_promote_memories`** — promotes heavily-recalled memories
  into hotter tiers. Reads access metrics; not embedding-dependent.
- **`audit_memories`** — samples retrieval metrics, classifier verdicts,
  recall histograms. **Reads embedding-derived metrics; degraded
  when embeddings are absent.**
- **`prune_decayed_memories`** + **`decay_agent_memories`** —
  importance-based. Not embedding-dependent.

Plus existing Celery beat tasks: `memory-prune-monthly`,
`memory-prune-retrieval-metrics-daily`. Some work without embeddings,
some don't.

**Mem can't audit what isn't being measured.** Its `audit_memories`
task currently fires daily and produces audits saying "0 embeddings,
classifier metrics empty, retrieval cache cold" — telling the truth
about a broken pipeline but not surfacing it as a fixable problem.

## Tenant requirements at launch

Per the strategic objective (donation to Canadian government) plus
the existing tenant roster:

- **Default tenants** — shared platform pgvector with OpenAI embeddings
  (1536). Cheapest, simplest, will cover ~90%.
- **Specialized embedding models** — some tenants want Voyage (1024
  dim, better for code/legal), Cohere multilingual (1024), domain-
  specific HuggingFace models (384-1024 typical). Same shared
  pgvector, different model.
- **Sovereign / regulated tenants** — gov't, healthcare, finance —
  need memories in their own infrastructure (their own Qdrant cluster,
  Canadian region, their backup story). Not shared infra.
- **Local-mode dev** — `bge-m3` via Ollama (1024 dim) is what's
  installed and works on a developer workstation.

The current schema (`vector(1536)` hardcoded on `agent_memories`)
supports exactly one of these four. The other three are blocked.

## Proposed architecture

### Layer 1: one embedding service

A single `EmbeddingService` at `modules/services/embedding_service.py`
that every embedding consumer routes through. Responsibilities:

- Resolve the embedding model for `(ecosystem_id, capability)` via
  cascading config.
- Call litellm with the resolved provider + credentials.
- Record cost in `unified_cost_records`.
- Return `EmbeddingResult { vector: List[float], dim: int, model: str,
  provider: str, cost_record_id: int | None }`.
- Health-check + degradation signaling: if the resolved model is
  `disabled:none`, return a structured "degraded" result rather than
  raising; consumers decide how to handle.

This is the single point where "do we have embeddings working" is
decided. Today that decision is implicit and scattered across
litellm wrappers and per-surface code.

### Layer 2: dim-aware storage per surface

Each consumer table gains:
- `embedding_<dim>` columns, one per dim the platform supports
  (e.g. `embedding_1536 vector(1536)`, `embedding_1024 vector(1024)`).
- `embedding_model VARCHAR(120) NULL` — what model produced it
  (provider:model format, e.g. `openai:text-embedding-3-small`).
- `embedding_dim INTEGER NULL` — which `embedding_<dim>` column is
  populated for this row. Redundant but cheap and lets the query
  planner pre-filter before vector ops.

**Why per-dim columns instead of a single dimensionless column?**
Verified empirically against pgvector 0.8.1: the `vector` type
supports dimensionless storage (you can `INSERT` vectors of
varying dim), but `CREATE INDEX ... USING hnsw` requires a
fixed-dim column — partial HNSW indexes filtered by dim **fail
with "column does not have dimensions"**. Same restriction on
`halfvec`. So at-scale retrieval (which needs HNSW) drives the
choice: one typed column per dim, each independently indexed.

Each row populates exactly one of the per-dim columns based on
the embedding model used at write time. Rows with different dims
coexist in the same table; queries only ever read the column
matching the caller's current model.

```sql
ALTER TABLE agent_memories
  ADD COLUMN embedding_1536 vector(1536),
  ADD COLUMN embedding_1024 vector(1024),
  ADD COLUMN embedding_dim INTEGER,
  ADD COLUMN embedding_model VARCHAR(120);

CREATE INDEX ix_agent_memories_emb_1536_hnsw
  ON agent_memories USING hnsw (embedding_1536 vector_cosine_ops)
  WITH (m='16', ef_construction='64');
CREATE INDEX ix_agent_memories_emb_1024_hnsw
  ON agent_memories USING hnsw (embedding_1024 vector_cosine_ops)
  WITH (m='16', ef_construction='64');
```

Retrieval picks the column matching the caller's model:
```sql
-- caller is using openai:text-embedding-3-small (1536-dim)
SELECT memory_id, content, 1 - (embedding_1536 <=> $1) AS score
FROM agent_memories
WHERE ecosystem_id = $2 AND embedding_dim = 1536 AND ...
ORDER BY embedding_1536 <=> $1
LIMIT $3;
```

Cost of the choice: one migration per supported dim (additive, no
existing-row movement needed). Today we commit to 1536 + 1024 —
the two most common — and add new dims as real tenants ask.

### Layer 3: per-ecosystem vector provider choice

`ecosystem_vector_providers` already exists — needs the seed to
populate it with real values (not `disabled:none`) and the runtime
to read from it instead of inferring.

For tier-3 (BYO Qdrant) tenants, the existing `BaseVectorProvider`
implementations are real — they just need to be reachable from the
memory path, not only the content-RAG path.

### Layer 4: consolidate the two abstractions

Long-term, the right shape is:
- `BaseEmbeddingProvider` — generates embeddings (just calls litellm,
  this is `EmbeddingService` above).
- `BaseVectorStore` — stores + searches vectors. Unifies what
  `providers/vector/` and `providers/memory/vector_index/` both try
  to do.
- `BaseMemoryProvider` — adds memory-specific semantics (categories,
  tiers, importance, dedup). Backed by a `BaseVectorStore`.

For launch we don't have to fully consolidate — but we can stop
deepening the duplication. New code adds to `BaseVectorStore`-shaped
patterns; `providers/memory/vector_index/_external_stubs.py` gets
deprecated rather than filled in.

## Phasing

### Phase 0 — make embeddings work end-to-end (this branch)

- `EmbeddingService` (new): single entry point for embedding
  generation. Reads cascading config for model resolution. Handles
  cost recording, degradation signaling.
- Migration: `agent_memories.embedding` becomes dimensionless,
  add `embedding_dim` + `embedding_model` columns. Partial HNSW
  indexes for 1536 + 1024.
- `LaborForgeMemoryStore.save_*` paths actually generate embeddings
  via `EmbeddingService` and write them.
- Local-mode overlay: stop dropping `embedding` capability. Seed
  `bge-m3` as the embedding model (already verified at 1024 dim,
  already installed on a dev workstation).
- `recall_*` and `rag_*` tools surface degradation explicitly when
  embedding generation fails — the bug-2-was-actually-this fix from
  the platform-functionality test.

Acceptance: after a reset with `lf reset --local-models`, saving a
memory writes a 1024-dim embedding, recall returns it, the Mem
agent's `audit_memories` task reports >0 embeddings with their
distribution.

### Phase 1 — extend dim-aware storage to the other surfaces

Same dimensionless-vector + dim-column + partial-index treatment for:
- `ontology_entities.embedding` (currently text — promote to `vector`).
- `mcp_discovered_tools.description_embedding` (currently `_float8`
  array — promote to `vector`).

Backfill task: walk existing rows under the new EmbeddingService;
fill in `embedding`, `embedding_dim`, `embedding_model` for each.

Acceptance: ontology lookup tools and MCP tool discovery use real
semantic search instead of returning hardcoded results / empty.

### Phase 2 — activate the memory provider abstraction

- `LaborForgeMemoryStore` delegates to `MemoryProviderFactory`. Keep
  the legacy class as a thin facade.
- `native.py` becomes the real default (it's already 362 lines and
  designed for this; just needs to be the hot path).
- Seed honors `ecosystem.settings.memory.*` properly.

This is the launch-blocker for any tenant that wants a memory
provider other than the default — but doesn't change behavior for
default tenants.

### Phase 3 — Qdrant for sovereign tenants

- Implement `modules/providers/memory/vector_index/qdrant.py` (drop
  the stub). Use the existing `providers/vector/qdrant.py` as the
  reference, adapt to the memory vector_index interface.
- Per-ecosystem collection naming (`tenant_xyz_memory_*`).
- Credential routing via `UnifiedCredentialService`.
- Backup/restore command pair (operator-facing).
- Integration test, skip when Qdrant unreachable.

### Phase 4 — migration machinery + sovereignty docs

- Migration state table + Celery task for re-embedding when an
  ecosystem switches model or provider.
- `docs/architecture/MEMORY_SOVEREIGNTY.md` — proves the tier-3 path
  is procurement-defensible (data residency, backup ownership,
  cross-tenant isolation guarantees).

### Phase 5 — consolidation (post-launch)

- Unify the two abstractions per Layer 4 above.
- Deprecate `_external_stubs.py` in favor of the real providers.

## Migration / model-swap state machine

When an ecosystem switches embedding model (e.g. cloud → local, or
1536 → 1024), existing embeddings are in the wrong vector space.

State machine (Phase 4):
1. Operator changes `ecosystem.settings.memory.embedding_model`.
2. Platform marks current memories `migration_status='pending'`.
3. Celery task re-embeds in batches via new model. Writes new rows
   with updated `embedding_dim` + `embedding_model`, sets
   `migration_status='done'`.
4. Reads dual-source during transition: new model preferred, fall
   back to old for unmigrated rows. Writes go to new only.
5. Operator confirms via Mem agent's audit; old rows purged.

For Phase 0 launch: this state machine doesn't ship. The acceptable
v1 behavior is "embedding_model change requires a re-seed" with
a clear warning at config-change time.

## Risks / open questions

1. **Dimensionless `vector` with partial HNSW indexes** — a less-
   trodden pgvector pattern. Worth a benchmark spike before
   committing in Phase 0 (couple hours).

2. **`mcp_discovered_tools.description_embedding` is `_float8` array,
   not pgvector.** Promoting it requires a real type change, and
   1363 rows already exist (with no embeddings, conveniently). The
   migration drops the column and re-adds as `vector`.

3. **`ontology_entities.embedding` is `text`.** Same story.

4. **Cost discipline for backfills.** Re-embedding 1363 MCP tool
   descriptions at ~200 chars each is ~$0.0001/call × 1363 = ~$0.14
   on text-embedding-3-small. Fine. But 87 memories + future scale
   means we need batched calls and cost budgeting.

5. **Mem agent's behavior during the transition.** When Phase 0
   first ships and embeddings start being computed, the audit task
   will go from "0 embeddings, classifier metrics empty" to "lots
   of new embeddings, classifier verifying for first time, possible
   spike in flagged duplicates." Mem should be expected to be loud
   in the first 24h — operator should know.

6. **Whether tier-3 (BYO Qdrant) is launch-blocking or post-launch.**
   The gov't use case implies launch. The first paid tenants may
   not need it. Decision point with Eric before Phase 3.

## What's not in this doc

- Detailed Qdrant integration spec — comes in Phase 3 design.
- Reranker abstraction — already exists at
  `modules/providers/memory/reranker/`, not in scope here.
- Vector DB UI/admin surfaces — already exist at `/api/vector_db`,
  not in scope here.
- Federation across embedding-divergent ecosystems — tier-3
  tenants are silent participants in platform-wide queries; this is
  by-design and needs a small doc explaining it (Phase 4).

## Acceptance criteria for "launch-ready"

- [ ] Saving a memory under default (cloud) seed writes an embedding;
      recall returns it.
- [ ] Saving a memory under `lf reset --local-models` writes a
      1024-dim embedding via bge-m3; recall returns it.
- [ ] Mem agent's `audit_memories` task reports >0 embeddings with
      a realistic distribution after a reset.
- [ ] `recall_agent_memory` and `rag_search_content` MCP tools return
      a structured degraded response when the embedding pipeline is
      offline (not a silent empty array).
- [ ] An ecosystem can be configured for `voyage:voyage-3` (1024)
      memories without schema changes.
- [ ] An ecosystem can be configured for BYO Qdrant; its memories
      land in its own cluster and are isolated from platform DB.
      (Phase 3.)
- [ ] All four embedding surfaces (memory, RAG, ontology, MCP tool
      discovery) use the same `EmbeddingService` and the same
      dim-aware storage pattern.
