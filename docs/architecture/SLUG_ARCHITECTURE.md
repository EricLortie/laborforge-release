# Slug architecture

How slugs are generated, scoped, validated, and resolved across LaborForge — and
the deliberate decisions behind the inconsistencies that remain.

## Canonical primitives

All slug work should go through [`modules/utils/slug_generator.py`](../../modules/utils/slug_generator.py):

| Function | Use |
|---|---|
| `slugify(text, max_length=50)` | text → `[a-z0-9-]` slug (lowercase, ASCII, collapse hyphens) |
| `generate_short_code(size=12)` | crypto-random code, no ambiguous chars (`0/1/i/l/o` excluded) |
| `generate_conversation_slug()` / `generate_task_slug()` | random short codes (collision-proof by entropy) |
| `generate_deterministic_slug(content, ns)` | stable hash slug that survives reseeds (seeded social posts) |
| `generate_agent_slug(name)` | **agent slug = readable name + short hash** (see below) |
| `generate_unique_agent_slug(exists_fn, name)` | `generate_agent_slug` + retry until unused |
| `is_valid_slug(slug)` | format validator (`^[a-z0-9][a-z0-9-]*[a-z0-9]$ | ^[a-z0-9]$`) |

Reserved-word handling lives in [`modules/constants.py`](../../modules/constants.py):
`RESERVED_ECOSYSTEM_SLUGS` + `is_reserved_ecosystem_slug()`. This is enforced for
**ecosystems only**, by design — only ecosystem slugs become subdomains
(`{slug}.laborforge.io`), so only they can shadow platform routes.

## Agent slugs: global identity + hash suffix (the ChatGPT model)

**Decision:** agents are **platform-global identities**, not ecosystem-local
resources. An agent has a portable `@mention`, a globally-unique `email`, and
participates in federation — so `Agent.slug` is a **global** unique namespace
(unlike Skill/Job/Workflow, which are per-ecosystem). To make that namespace
livable, a **derived** agent slug is `slugify(name) + "-" + <6-char hash>`:

```
"Research Assistant"  ->  research-assistant-k7m3np
```

Why hash, not a `-1/-2` counter:
- **It fixes a real cross-tenant failure.** The old counter was scoped to one
  ecosystem but `Agent.slug` is globally unique, so the counter returned an
  ecosystem-unique slug that then collided against the global constraint — the
  *second* tenant to want `editor` simply failed to create the agent.
- **It scales to versions / similar names.** Any number of agents can share a
  display name without ugly counters; each gets a stable, distinct slug.

**Explicit slugs are never hashed.** Curated/system agents (e.g. `summarizer`,
`robopsychologist`, `the-manager`) are looked up by a stable, known slug, so when
a slug is supplied explicitly it is kept as-is (`slugify(slug)`) and a collision
is a hard error — surfacing a real config conflict rather than silently renaming.

All four creation doors converge on this:
- Service spine — `AgentService.create` / `upsert_by_slug`
- REST — `api/agents.py` (`_generate_unique_slug`, also the fork path)
- MCP — `admin/tools/ecosystem_management.py` `create_agent`

## Uniqueness-scope policy

| Scope | Entities | Rationale |
|---|---|---|
| **Global** | Ecosystem, **Agent**, SkillRegistry, SubscriptionTier, Conversation (random code) | Subdomains / portable identities / platform-wide catalogs |
| **Per-ecosystem** | Skill, LangGraphWorkflow, Team, JobTemplate, OrgRole, ContentCategory, ContentCollection, Content, Campaign, SocialRoom (+scope) | Tenant-owned resources; two tenants may reuse a name |

Scope-by-accident to revisit **post-launch** (each needs a constraint change →
Alembic migration, so deferred): `TestSuite`, `EvalDataset`, `GitSyncSource` are
globally unique but carry an `ecosystem_id` and probably want `(ecosystem_id,
slug)`. Low traffic, low urgency.

## Collision handling

- **Agents (derived):** hash → unique by construction; `generate_unique_agent_slug`
  retries on the ~1-in-a-billion clash.
- **Per-ecosystem entities:** `entity_management/base.py::_generate_unique_slug`
  appends `-1/-2/...` within the ecosystem (correct — readable, tenant-scoped).
- **Explicit slugs:** hard error on collision (intentional).

## Known gaps / backlog (deliberately deferred)

1. **Generation stragglers — mostly closed.** The three workflow doors now use
   the canonical `slugify` and `WorkflowService` normalizes explicit slugs too
   (#845); `ContentCategoryService` and the collections create endpoint normalize
   too (#846). **Remaining:** `VisualizerPreset` still has an inline `slugify`
   that keeps underscores — niche, and possibly intentional for technical preset
   ids; confirm intent before changing.
2. **Validation unevenness (defense-in-depth, low priority).** Ecosystem
   validates slug format at the API; agent / job / skill have no API-layer
   pattern and rely on the service-layer `slugify`. Because the service always
   normalizes, this is a UX nicety (an earlier, clearer 422 vs. silently
   cleaning the input), **not** a correctness gap. Workflow's API pattern is
   loose but `WorkflowService` now normalizes regardless (#845).
3. **No shared resolver.** Lookups are ad-hoc `db.query(X).filter(X.slug==…)`.
   A `resolve_by_slug(entity_type, slug, ecosystem_id)` dispatcher would
   centralize this.
4. **Rename-safety (YAGNI for now).** Slugs are mutable in the DB but there is no
   alias / redirect / history, so a rename silently breaks `@mentions`, shared
   URLs, and subdomains. `canonical_id` exists but is repurposed for *import*
   identity. Only worth building when rename becomes a real feature; until then,
   treat slugs as effectively immutable.

The unifying principle: **converge slug logic onto the entity-service spine** (the
same write-spine the four doors already share) so generation + validation +
scope + collision handling are defined once, not per entity per door.
