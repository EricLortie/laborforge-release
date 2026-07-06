# Public Crawler-Legibility Plan (v2 — architecture-aligned)

**Status:** In progress
**Date:** 2026-06-20

The defect: substantive public content (document bodies, status signals) is
client-rendered only, so no-JS agents/crawlers see a thin metadata/summary
layer. The fix must ride existing platform machinery rather than bolt on static
parallel artifacts.

## Realignment principle

Every legibility surface is a *projection of runtime truth* through systems that
already exist — single-sourced, tenant-aware (fail-closed), integrity-gated —
and consistent across the three consumers: human HTML, no-JS crawler SSR, and
A2A agents.

Verified subsystems this plan rides:
1. **Agential generation** — `Summarizer` agent + polymorphic
   `Summary`/`SeoMetadata` + Celery bootstrap + provider-health/`DegradationState`
   gating + cascading-config prompt templates.
2. **Platform glossary tier** — `GlossaryTerm.ecosystem_id IS NULL`; public
   lookup fail-closes to platform terms.
3. **A2A interop spine** — signed `/.well-known/agent.json`, `/a2a/v1/skills/*`,
   `/api/public/instance`; agents already exposed as skills.
4. **Single-source metrics** — `compute_ecosystem_discovery_data` +
   `DashboardSnapshotService`.

## Cross-cutting constraints

- Fail-closed tenant isolation (RLS for any newly-public tenant-capable table).
- Integrity/degradation gating for any agential generation.
- Single source of truth (definitions co-located with computation/seed).
- Write-spine for managed-entity writes.
- A2A is canonical for agent consumers; HTML/SSR are projections of the same
  synthesis.
- `/discover` vs `/ecosystem/*` boundary holds.

## Plan items & status

- [x] **Glossary terms** — seeded `skill`, `tool`, `governance` platform terms
      (`governance` describes the real integrity→degradation→recovery machinery).
- [x] **P0-1 Content body SSR** — `body.py::_content_extra` now renders the
      summary lead, key points, the published document body (fetched async +
      visibility-checked by the caller, threaded into the sync builder), and
      explicit raw/JSON links.
- [x] **P0-2 Status SSR** — `_apex_extra` renders platform health (open
      `DegradationState`) + headline counts from the latest platform snapshot,
      linking `/api/public/status`.
- [~] **P0-3 Summary coverage** — *verify in big test:* confirm the named docs
      (`JOBS_GUIDE.md`, …) are `Content` rows with `Summary` rows; the existing
      `bootstrap_pending_document_summaries` beat task backfills any gap.
- [~] **P1-4 Public concepts** — DONE: `/api/public/concepts`,
      `/concepts/{term}`, `/concepts/metrics` (fail-closed glossary projection +
      metric registry). DEFERRED: `glossary_terms` RLS migration (needs
      in-container `alembic` head resolution) and `/concepts/{term}` **HTML SSR**
      pages + JSON-LD `DefinedTerm` + sitemap section.
- [x] **P1-5 Metric registry** — `modules/metrics` registry, surfaced at
      `/api/public/concepts/metrics` and in llms-full.
- [x] **P1-6 /llms-full.txt** — dynamic projection of glossary + metric registry
      + usage examples + A2A pointers + posture; nginx-routed; linked from
      `llms.txt` and the SSR footer.
- [~] **P2-7 Agent capability synthesis** — DONE: pure `build_capability_card`
      synthesizer (jobs + scheduled tasks + policy + authored content, with the
      privacy boundary stated) on the public agent detail payload, unit-tested.
      DEFERRED: adopting the same synthesizer in the A2A signed-card generator
      (needs per-agent job loading to avoid N+1 in that path).
- [x] **P2-8 API examples** — response examples, field descriptions, and an
      `x-usage-examples` block in `/.well-known/openapi.json`.
- [x] **P2-9 Hub semantic copy** — section-explainer copy + concept/guide
      pointers on every `/discover` hub SSR page.

## Deferred follow-ups (with rationale)

1. **`glossary_terms` RLS migration.** The public concepts endpoint is already
   fail-closed at the ORM layer (hard `ecosystem_id IS NULL` filter, no tenant
   context), so it is not insecure. RLS is defense-in-depth mirroring the memory
   system. It must be hand-written (autogenerate can't emit policies) and chained
   to the current Alembic head — which this sandbox can't resolve reliably
   (multiple apparent heads; no DB). Generate it in the dev container:
   `alembic heads` → write the policy migration (pattern:
   `7a1e9c0b2d4f` lines 315-329) → `alembic upgrade head`.
2. **`/concepts/{term}` HTML SSR pages.** The concept data is already legible via
   the JSON API and llms-full. Full HTML SSR needs new `concept` handling in
   `resolver.py` (including the effective-metadata fallback), `body.py`, a route,
   sitemap, and JSON-LD `DefinedTerm` — additive, lower urgency.
3. **A2A capability-card adoption.** The synthesizer is reusable; wiring it into
   the signed `/.well-known/agent.json` generator should batch-load jobs to avoid
   N+1 in that hot path.

## Decisions taken (per Eric's approval)

- Glossary concept definitions seeded now; agent-maintained later.
- Platform-level llms-full first; per-ecosystem subdomain variant deferred.
- Concepts ship fail-closed at the ORM layer now; RLS hardening follows in-container.
