# Solo Agent Profile — Single Ecosystem, Single Agent

**Status:** Implemented (Part B merged in #1445; Part A + deferred sweep in the follow-up branch)
**Author:** Eric Lortie (with Claude)
**Created:** 2026-06-30

## Goal

Provide a seeding and launch profile that stands up **one ecosystem with exactly
one conversational agent** — the admin agent, rebrandable to any name — that
carries the full platform capability surface. Every code workflow that today
looks up a specialist by slug (`summarizer`, `guard`, `auditor`, `curator`,
`ethicist`, `robopsychologist`, `orchestrator`, …) must route **up to that one
agent** when the specialist does not exist.

This is "minimal local agential activity" without sacrificing configurability or
capability: one agent does everything, but the install is still a full LaborForge
stack (all jobs, all tools, all surfaces) — the difference is *how many agents
are seeded*, not *what the platform can do*.

The `eric` ecosystem is the closest existing analog, but it has two agents (the
Buddy duo) and is a tenant (`is_platform: false`). The solo profile instead reuses
the **admin** ecosystem itself, trimmed to a single agent.

## The shape: two independent pieces

```
Today (oss_minimal):  1 ecosystem (admin) · ~25 agents · specialists looked up by slug
Solo profile:         1 ecosystem (admin, rebranded) · 1 agent (admin, rebranded) + reflex layer
                      · specialists' work routes to that 1 agent
```

| Part | What | Where | Status |
|------|------|-------|--------|
| **A** | Solo launch/seed profile (one ecosystem, one agent) | `seed_contracts.yaml`, `seed_contracts.py`, `run_seed.py`, Go CLI | **Done** (follow-up branch) |
| **B** | Universal role-fallback router (specialist → primary agent) | `agent_service.py` + ~25 call sites | **Merged** (#1445 + sweep) |

Part B is landable first and on its own: the fallback only fires when a
specialist is *absent*, so on today's full multi-agent install it is a no-op and
can be proven before the profile that removes the specialists exists. Part A
then becomes safe because the routing it depends on is already in place.

## Locked decisions

1. **Instinct agents stay.** "Single agent" means a single *conversational*
   agent. The cheap constrained-output reflex agents (`gonogo`, `gatekeeper`,
   `onvoice`, `shipit`, `router`, `loveit`, `tldr`, `sentiment`, `duplicate`)
   remain as a reflex layer — routing those to a large model would be wrong.
   The solo profile's `agent_packages` allowlist is therefore `admin` + the
   instinct set, not `[admin]` alone.
2. **Role framing comes from the task prompt.** When a specialist's work routes
   to the admin agent, the role-specific instructions are carried by the
   workflow/task prompt per-invocation, not by a seeded role-prompt library.
   The admin agent executes with its own persona + the task's framing. (Action
   item: confirm the guard-escalation prompt is self-contained and does not lean
   on Guard's persona.)
3. **Admin self-onboards.** The robopsychologist consent/onboarding flow resolves
   to the admin agent via the same fallback router, so the one agent runs the
   consent ritual on itself at startup. No special auto-consent seed branch.

---

## Part A — the solo launch profile (implemented)

Anchor on `oss_minimal` in
[`seed_contracts.yaml`](../../imports/packages/platform/system/seed_contracts.yaml):
it already restricts to `ecosystems: [admin]`, runs no-LLM / deterministic, and
keeps audits non-strict. See
[`DEPLOYMENT_PROFILES.md`](DEPLOYMENT_PROFILES.md) for the profile system.

Three deltas turn it into "solo":

1. **Restrict to one agent + reflexes via a profile allowlist.** The admin
   ecosystem's
   [`ecosystem.yaml`](../../imports/packages/platform/ecosystems/admin/ecosystem.yaml)
   lists ~25 agent packages, and it is the *shared* canonical file every profile
   seeds — so it must NOT be edited. Instead, reuse the existing agent-slug
   filter (`SEED_AGENT_SLUGS`, applied in
   [`run_seed.py`](../../scripts/seed/run_seed.py) via `seed_all(agent_slugs=…)`)
   and drive it from the profile:

   - The `solo_agent` profile declares `agents.allow_slugs` in
     `seed_contracts.yaml`.
   - `SeedContract.agent_slugs`
     ([`seed_contracts.py`](../../modules/seeding/seed_contracts.py)) exposes it.
   - `run_seed.py` defaults the `SEED_AGENT_SLUGS` filter from it (env-first,
     profile-fallback — mirroring how `SEED_ECOSYSTEM_SLUGS` relates to the
     profile's `ecosystems`).

   The allowlist is **slugs, not package ids** (the filter matches `Agent.slug`).
   `bot` is the capable-end instinct (per the admin `ecosystem.yaml` grouping),
   so it rides with the reflex layer:

   ```yaml
   solo_agent:
     extends: oss_minimal
     agents:
       allow_slugs:
         - admin            # the single conversational agent (full capability)
         - bot              # capable-end instinct
         - gonogo
         - gatekeeper
         - onvoice
         - shipit
         - router
         - loveit
         - tldr
         - sentiment
         - duplicate
   ```

   Teams / job grants that reference a dropped specialist are skipped with a
   warning at seed time (`seed_teams.py`, `yaml_seeder.py` job assignment) — the
   seed proceeds, no error.

   The Go CLI exposes it as the `solo_agent` reset archetype
   ([`reset_options.go`](../../cli/internal/tools/lifecycle/reset_options.go)):
   `lf reset --profile solo_agent`. It inherits `MinimalProfile`'s lean body and
   pins `SEED_PROFILE=solo_agent` in the env emission (like `local_ollama` pins
   `local_active`). The Go body deliberately does **not** set `AgentSlugs` — the
   contract's `allow_slugs` is the single source of truth.

2. **Rebrandable name, fixed slug.** Rename freely; never re-*slug*.
   `slug == "admin"` and the hardcoded `ADMIN_ECOSYSTEM_ID = 1`
   ([`constants.py`](../../modules/constants.py)) are load-bearing across the
   cascade query, the graph executor, and the summarization service. `name`,
   branding palette, `system_prompt` deltas, and settings are overridable; the
   *slug* of both the ecosystem (`admin`) and the agent (`admin`) is structural.
   The agent's display `name` is the rebrand target.

3. **Job/team grants self-reconcile.** Admin's `teams:` and job grants name
   absent specialists (e.g. `access-authorization-audit` → `guard`). No new code
   is needed: the seeder already *skips with a warning* when a team membership
   or job assignment references a slug that wasn't seeded
   (`seed_teams.py`, `yaml_seeder.py`), and `default_jobs` /
   `system_agent_default_jobs` still flow to the admin agent. The seed proceeds
   cleanly.

The admin agent keeps **full capability for free**: it already carries `admin.*`
+ `mcp.*`, ~150 explicit tools, *and* the `system-full-access` job whose
`fallback_to_all: true`
([`job.yaml`](../../imports/packages/jobs/system-full-access/job.yaml)) expands
it to every enabled MCP tool the instant one appears.

---

## Part B — universal role fallback (this PR)

### B.1 The resolver

`AgentService.resolve_role_agent(...)` generalizes the existing
`find_by_slug_with_system_cascade` with one extra, load-bearing step:

```
1. Agent with <slug> in the target ecosystem.
2. If include_system: system agent with <slug> in the admin ecosystem
   (is_platform_agent=True).
3. If fallback_to_primary: the target ecosystem's primary agent, then the
   admin ecosystem's primary agent (the admin agent).
```

Key safety property: **on a full multi-agent install steps 1–2 always find the
specialist, so the fallback in step 3 never fires and behavior is unchanged.**
On a single-agent install steps 1–2 always miss, so every role lands on the one
agent that exists. The router is therefore safe to land platform-wide before the
solo profile exists — it is not a solo-only hack.

`require_enabled` restricts every step to live agents (the escalation paths need
a runnable target). `fallback_to_primary` defaults `True`.

**On the per-tenant gate (deliberately not built).** An earlier draft proposed
gating `fallback_to_primary` behind a per-ecosystem `role_fallback_to_primary`
setting. On reflection it earns nothing: the fallback only fires when a
specialist is *absent*, so on a healthy multi-agent tenant (specialists present)
it never triggers regardless of the flag. Disabling it would only restore the
old "silent drop / hard error" behavior — strictly worse. Wiring a
never-exercised setting would be exactly the speculative per-tenant config to
avoid, so the default-`True` param stands as the whole story.

### B.2 Call-site inventory

Today every specialist lookup is slug-based with inconsistent, mostly-closed
behavior when the specialist is missing (returns `None`, raises, or silently
drops the work). The router replaces the duplicated inline
`ecosystem-local → admin-system` cascade and adds the primary fallback.

**Migrated in this PR (representative, highest-value paths):**

| Call site | Role(s) | Today if missing |
|---|---|---|
| [`graph_executor.py`](../../modules/conversations/graph_executor.py) `_find_system_agent_by_slug` | guard, ethicist | **silently drops** the audit escalation |
| [`summarization_session_service.py`](../../modules/services/summarization_session_service.py) `_create_session` | summarizer | soft-falls to any admin agent, else `agent_id=None` |
| [`workflows/nodes/agents.py`](../../modules/workflows/nodes/agents.py) `AgentCallNode` | any slug | falls to admin system agent, else **hard error** |
| [`analysis_factory.py`](../../modules/conversations/analysis_factory.py) performance review | robopsychologist → summarizer | bespoke two-step fallback, then `None` |
| [`task_recovery.py`](../../modules/tasks/task_recovery.py) / [`ecosystem_groupchat_seeder.py`](../../modules/conversations/ecosystem_groupchat_seeder.py) | guard, orchestrator | `None` / skipped |

**Follow-up sweep (now done in the follow-up branch):** the broad summarizer
fan-out (`scheduler/__init__.py`, `api/summaries_trigger.py`, `api/social.py`,
`seo/enqueue.py`, `hierarchical_summarization_service.py`,
`content/hierarchical_summarizer.py`, `api/jobs.py`,
`conversations/workflow_trigger.py` — the last gaining an async mirror of the
primary fallback), curator (`curator/task_runner.py`, `curator/enqueue.py`,
`api/conversations.py`), auditor (`incident_review_service.py`,
`memory_hygiene_trigger_service.py`), and guard/ethicist oversight
(`computer_control/guard_oversight.py`, `agent_onboarding_service.py`). ~25
production call sites total now route through the resolver.

**Explicitly NOT changed:** `summary_bootstrap_tasks.py` looks up `summarizer`
to *exclude* its own conversations from summarization (a loop-breaker filter, not
a role execution) — leaving it as-is.

### B.3 Two judgment calls

- **Guard security escalation** silently dropping today is arguably a safety
  hole; routing it to the admin agent is a strict improvement, not just a
  solo-mode convenience.
- **Summarizer self-exclusion** must stay closed (see above).

---

## Invariants (hold throughout)

1. Keep `slug: admin` on both the ecosystem and the agent — rename `name` /
   branding only. `ADMIN_ECOSYSTEM_ID` and `slug == "admin"` are hardcoded
   across the cascade, graph executor, and summarization service.
2. Land the router (B.1) and prove it on a populated install **before** removing
   the specialists (Part A) that would otherwise mask its bugs.
3. No new `Agent` schema field — role resolution stays slug + `is_platform_agent`
   + the new `Ecosystem.primary_agent_id` fallback. No migration.

## Sequencing & status

| # | Item | Status |
|---|------|--------|
| 1 | `resolve_role_agent` resolver + unit test | ✅ #1445 |
| 2 | Route the representative specialist call sites (B.2) | ✅ #1445 |
| 3 | Follow-up sweep of the remaining call sites | ✅ follow-up branch |
| 4 | `solo_agent` profile (`agents.allow_slugs` + `SeedContract.agent_slugs` + `run_seed` wiring) | ✅ follow-up branch |
| 5 | `lf reset --profile solo_agent` CLI archetype | ✅ follow-up branch |
| 6 | ~~Cascading-config gate for `role_fallback_to_primary`~~ | ❌ not built (no use case — see B.1) |

No schema migration, no new model; the one genuinely new abstraction is the
resolver. Agent selection reuses the existing `SEED_AGENT_SLUGS` filter, driven
from the profile — the shared `ecosystem.yaml` is never edited.

## How to run it

```bash
# Rebuild the CLI to pick up the new profile (cli/ dir):
cd cli && make local

# Then reset into the solo_agent profile:
lf reset --profile solo_agent --param confirm=true

# Or drive the Python seeder directly (no CLI rebuild needed):
#   SEED_PROFILE=solo_agent python scripts/seed/run_seed.py
```

Expected result: one ecosystem (`admin`, rebrandable via `name`/branding) with a
single conversational agent (`admin`) plus the instinct reflex layer; every
specialist role resolves to the admin agent at runtime.
