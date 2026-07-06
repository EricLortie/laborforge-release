# Belief Dynamics — Tenant Instinct (plugin scorer)

| Field | Value |
|-------|-------|
| Slug | `belief-dynamics` |
| Class | Instinct (reflex) |
| Kind | `metric` |
| Scorer | `plugin:hipster-tools.bima` |
| Ecosystem | `hipster-energy` (tenant, not platform) |
| Tools | none |
| Output | `metric` contract (`{score, components, interpretation}`) |

## What it is

The first **plugin-scored instinct**: a reflex whose number is **computed
deterministically by a tenant plugin** instead of an LLM. Given a belief's
component scores, it returns BIMA (Belief Intensity & Manifestation) via the
`hipster-tools` plugin's `bima` entry point — zero LLM tokens, zero cost.

## How it runs

`InstinctService.invoke_instinct(db, "belief-dynamics", {"components": {...}})`
sees `settings.instinct.scorer = "plugin:hipster-tools.bima"` and delegates to
`PluginRuntime` (sandboxed compute) rather than prompting an LLM. The plugin's
`*_score` is mapped to the `metric` contract's `score` and validated. The
`prompt_template`/`instructions` are only a degraded fallback.

This closes the arc: a **tenant instinct backed by tenant code** — the
generalization of the platform `metric` contract to deterministic scoring.
See [docs/architecture/INSTINCTS.md](../../../../docs/architecture/INSTINCTS.md)
and [docs/plans/TENANT_PLUGIN_SYSTEM.md](../../../../docs/plans/TENANT_PLUGIN_SYSTEM.md).
