# Ontology + Memory Surfaces — Audit (June 2026)

Status: **discovery snapshot**. Captures where ontology and memory data
are exposed in the platform and where the gaps are. The followup
work to close the gaps lives in subsequent commits on this branch
and (for the unified knowledge report) a separate PR.

## The question that prompted this

> "Is there a report that displays ontology and memory info from
> tenants and platforms? Is that info I can view in app? Is there
> an MCP tool for it? Is it included in other reports that cover
> agents and ecosystems more comprehensively?"

Short answer: **fragmented**. Both subjects have rich per-tenant
surfaces in the REST + MCP layers, but the frontend exposes only a
slice, and there is no single cross-tenant aggregator anywhere in
the platform.

## REST surfaces today

### Ontology

| Route | Returns | Scope | Auth |
|---|---|---|---|
| `GET /ontology/schema` | entity_types, relationship_types, terminology, business_rules | Per-tenant | member/super |
| `GET /ontology/entity-types`, `/relationship-types`, `/terminology` | Type catalogue | Per-tenant | member/super |
| `GET /ontology/entities`, `/{id}`, `/{id}/relationships` | Entity rows + their edges | Per-tenant | member/super |
| `GET /ontology/graph/{id}` | BFS subgraph (max 5 hops) | Per-tenant | member/super |
| `GET /ontology/stats` | Counts | Per-tenant | member/super |
| **`GET /ontology/admin/all-stats`** | **Per-ecosystem stats + platform totals** | **Cross-tenant** | **superuser** |

### Glossary

| Route | Returns | Scope | Auth |
|---|---|---|---|
| `GET /glossary/lookup`, `/define` | Term with platform→tenant cascade | Per-tenant + platform | member/super |
| `GET /glossary/terms`, `/{id}`, `/{id}/hierarchy` | Term browser + lineage | Per-tenant + platform | member/super |
| `GET /glossary/domains` | Distinct domains | Per-tenant | member/super |
| `GET /glossary/stats` | Per-ecosystem counts | Per-tenant | member/super |
| **`GET /glossary/admin/platform-stats`** | **Platform totals + ecosystems_with_terms + domains** | **Platform-wide** | **superuser** |

### Memory

| Route | Returns | Scope | Auth |
|---|---|---|---|
| `GET /api/memories` | Paginated rows (full content, filterable) | Per-tenant | member |
| `GET /api/memories/stats` | total/by_category/avg_importance/etc. | Per-tenant | member |
| `POST /api/memories/search` | Semantic vector search | Per-tenant | member |
| `GET /api/memories/agent/{id}/count`, `/recent` | Per-agent | Per-tenant | member |
| `GET /api/memories/agents/counts` | Batched per-agent counts | Per-tenant | member |
| `POST /api/memories/prune` | Prune result | Per-tenant | admin/super |

**Gap**: there is no `/api/memories/admin/all-stats` cross-tenant
aggregator analogous to the ontology and glossary ones. Closed in
this PR (commit "feat(api): cross-tenant memory aggregator").

## MCP tools today

### Ontology server (`modules/mcp_servers/ontology/server.py`)

Read tools: `get_ontology_schema`, `get_ontology_stats`,
`search_entities`, `get_entity`, `find_similar_entities`,
`traverse_graph`, `lookup_glossary_term`, `search_glossary`,
`get_glossary_stats`, plus several relationship + extraction-history
helpers.

**All single-ecosystem.** No cross-tenant variant.

### Memory server (`modules/mcp_servers/memory/server.py`)

Read tools: `recall_agent_memory` (self), `recall_about_entity`,
`recall_institutional`, `list_agent_memories`,
`search_agent_memories` (cross-agent within one ecosystem, designed
for "knowledge auditing and governance").

**All single-ecosystem.** No cross-tenant variant.

**Gap**: no cross-tenant MCP tool for either subject. Closed in
this PR by adding wrappers on the admin server.

## Existing reports that mention either subject

`PlatformIntegrityService` is the only place where ontology and
memory counts appear **together, cross-tenant**, in the same
payload:

- Checks: `memory_health`, `memory_extraction`,
  `memory_permission_prompt_alignment`, `memory_isolation`,
  `memory_type_system`, `ontology_schema`, `ontology_extraction`,
  `ontology_data_quality`.
- **`launch.proof_matrix`** — per-ecosystem row with `memories` +
  `ontology_entities` counts.
- **`launch.critical_seed_data`** — per-ecosystem row with
  `agent_memories` count.

But it's framed as health signals (counts, not row content), and
the `/api/integrity/exports/save` endpoint supports export types
`logs, config_audit, mcp_catalog, agent_diagnostics, integrity` —
**no `ontology` or `memory` export type**, despite the symmetry
making sense.

**Gap**: closed in this PR (commit "feat(integrity): ontology +
memory export types").

`activity_report_tools.get_activity_summary` (admin MCP) supports
`platform_scope=True` for cross-tenant memory count over a time
window. No ontology coverage.

## Frontend reachability

| Subject | In-app surface | Note |
|---|---|---|
| Memory (per-tenant) | `/ecosystem/<slug>/memory` (full list w/ filters), `/ecosystem/<slug>/memory-metrics` (retrieval telemetry, admin), agent profile inline section | Rich coverage |
| Memory (platform-wide) | `/dashboard`, `/status` | Counts only |
| Ontology (per-tenant) | **None** — only `/settings/jobs-taxonomy`, `/settings/categories`, `/settings/knowledge-vault` config tabs | **No entity / type / relationship browser** |
| Ontology (platform) | `/dashboard`, `/status` tiles | Counts only |
| Glossary | **None** | No frontend page despite ~460 platform terms in the seed YAML |

**Gaps closed in this PR**:
- Frontend glossary browser at `/ecosystem/<slug>/glossary` (+
  platform terms cascade automatically).
- Frontend ontology entity + relationship browser at
  `/ecosystem/<slug>/ontology`.

**Gap left for the followup PR**:
- A unified "tenant knowledge inventory" report that pairs ontology
  coverage with memory volumes (e.g. "this tenant has 12 entity
  types but only 3 memories tagged to them"). This is medium-effort:
  it needs a new aggregation service that stitches stats across
  three subjects per tenant + a frontend report viewer.

## What this PR ships

1. **Cross-tenant memory admin aggregator** — `GET /api/memories/admin/all-stats` (superuser; returns per-ecosystem stats + platform totals, same shape family as the ontology/glossary equivalents).

2. **Integrity export types** — `ontology` + `memory` plug into the existing `/api/integrity/exports/save` pipeline so superusers can pull both as downloadable bundles.

3. **Admin MCP cross-tenant tools** — `get_platform_ontology_stats`, `get_platform_memory_stats`, `get_platform_glossary_stats` wrap the admin endpoints so Guard-style scheduled check-ins can read them.

4. **Frontend glossary browser** — `/ecosystem/<slug>/glossary` lists tenant + platform terms with search/domain filter.

5. **Frontend ontology browser** — `/ecosystem/<slug>/ontology` lists entity types, relationship types, entities, with optional graph view for one entity's neighbourhood.

## What is intentionally NOT in this PR

The unified "knowledge inventory" report (one report that combines
ontology + memory + glossary stats per tenant into a single coherent
view, suitable for "how well is each tenant building distinct
knowledge?"). That ships separately because it requires a new
aggregation service and a more opinionated UI layout than the
per-subject browsers introduced here.
