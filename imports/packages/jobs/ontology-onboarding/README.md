# Ontology Onboarding

Platform-level, **temporary** job that builds out an ecosystem's knowledge graph
from its corpus, then retires. Critical onboarding for any tenant that imports an
expansive document corpus.

## Package Info

| Field | Value |
|-------|-------|
| Slug | `ontology-onboarding` |
| Type | job |
| Category | knowledge |
| Owner scope | system (platform-level) |
| Visibility | system |
| Assignability | any_agent (one owner per ecosystem) |
| Schedule | `ontology_buildout_pass` — every 12h, **`max_runs: 8`** (self-retiring) |

## Why it exists

Seeding the ontology **schema** is deterministic (an ecosystem declares
`custom_entity_types` / `custom_relationship_types` in its `ecosystem.yaml`). But
the **graph** (entities + relationships) is otherwise built only by the hourly
auto-extractor — which is provider-health-gated and slow to populate a large
corpus, so a corpus-rich ecosystem can sit as inert RAG text with an empty graph.

This job closes that gap by having the ecosystem's ontology-capable agent
**populate** the graph from the corpus — exercising the live system rather than
statically seeding entities. It is the tenant-applicable generalization of the
admin-only `seed_ontology_initialization_task` (which builds only ~6–13
structural entities and deliberately skips concepts).

## What it does

Each pass, the assigned agent: recalls progress → reads the curated schema →
picks one uncovered corpus slice (anchored on the ecosystem's canon/glossary) →
adds well-formed, de-duplicated entities/relationships/glossary terms using the
**curated** types (it does not invent schema) → saves a progress memory. After
`max_runs` passes the schedule retires (per-ecosystem) and the hourly extractor
takes over maintenance.

## Capabilities & tools

Requires `content.read/search/analyze`, `knowledge.entity_lookup/graph_traverse`,
`memory.persist/recall`. MCP: `ontology` (write), `content` (read), `search`,
`memory`. Tools cover ontology read/dedup/write, glossary, `extract_from_document`,
corpus reads, and memory. See `job.yaml`.

## Adding a tenant

It's seeded to ecosystems with an expansive corpus and curated ontology types.
To enable another tenant:

1. Ensure the tenant's `ecosystem.yaml` has `settings.ontology.enabled: true`
   plus `custom_entity_types` for its domain (so the agent files concepts
   correctly instead of as generic `Concept`s).
2. Add the tenant slug to `seed_installs` in `job.yaml`.
3. Add a `seed_assignments` entry naming the tenant's **single** ontology-capable
   agent (avoid multi-agent fan-out for a build-out task).

Candidates: any tenant ecosystem with a domain worth typed-entity modeling.

## Notes

- Manifest is unsigned (no private key in-repo); the bundled-seed path loads it
  without signature verification. An operator can sign it for the install path.
- `custom_entity_types` only take effect when the `OntologyVersion` is (re)built,
  i.e. on reset/reseed — so onboarding runs against the curated schema.
- Pure seed data; effective on the next reset/seed.
