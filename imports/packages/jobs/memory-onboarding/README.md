# Memory Onboarding

Platform-level, **temporary** job that re-grounds an ecosystem's durable canon
facts into the *live* memory system, then retires. Companion to
`ontology-onboarding`.

## Package Info

| Field | Value |
|-------|-------|
| Slug | `memory-onboarding` |
| Type | job |
| Category | knowledge |
| Owner scope | system (platform-level) |
| Visibility | system |
| Assignability | any_agent (one steward per ecosystem) |
| Schedule | `memory_buildout_pass` — every 12h, **`max_runs: 5`** (self-retiring) |

## Why it exists

A tenant's static ecosystem `seed_memories` are written with
`entity_type=ecosystem` / `memory_type=ecosystem_knowledge` /
`is_institutional=false` — a combination **no runtime recall path queries**
(`recall_agent_memory` filters `entity_type=agent`; `recall_institutional`
filters `is_institutional=true`; `recall_about_entity` filters about-entity; the
cacheable `memory_stable` prompt section selects institutional + about-entity
facts). They are real, embedded rows, but **inert** — agents never retrieve them.
And `ecosystem_knowledge` skips the write classifier (dup/supersede/contradict).

This job fixes that by having the steward agent re-save the durable canon facts
through the **real** memory tools (`save_institutional_knowledge` /
`save_agent_memory`), so they:
- run the write classifier,
- get embeddings,
- are **recallable** (`recall_institutional`, `recall_about_entity`),
- and are **injected into the stable prompt section**.

## What it does

Each pass, the steward agent: recalls what's onboarded → reads the ecosystem's
Canon & Revival Brief + glossary → saves the durable ecosystem-level facts
(thesis, manifesto tenets, refusals, stance, voice, toolkit, lineage) as
**institutional** memories, plus short **about-entity** dossiers on each
specialist → saves a progress memory. After `max_runs` passes the schedule
retires; thereafter the conversation→memory extractor and the agents' own saves
maintain memory.

It does not delete the static `seed_memories` (they remain as a deterministic,
operator-inspectable record); it adds the live, recallable layer on top.

## Capabilities & tools

Requires `content.read/search`, `memory.persist/recall/list`. MCP: `memory`
(write), `content` (read), `ontology` (read, for `search_glossary`). Tools:
recall/list memory, `save_institutional_knowledge`, `save_agent_memory`, corpus
read, glossary. See `job.yaml`.

## Adding a tenant

1. Ensure the tenant has a seeded canon/corpus document to ground facts in.
2. Add the tenant slug to `seed_installs`.
3. Add a `seed_assignments` entry naming the tenant's **single** steward agent
   (typically the synthesis lead / primary agent).

Candidates: any corpus-rich tenant ecosystem with a seeded canon/corpus document.

## Notes

- Manifest is unsigned (no private key in-repo); the bundled-seed path loads it
  without signature verification.
- Pure seed data; effective on the next reset/seed. Provider-health-gated at
  execution like any LLM task.
