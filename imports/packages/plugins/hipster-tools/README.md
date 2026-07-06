# Hipster Energy Tools — Plugin

| Field | Value |
|-------|-------|
| Slug | `hipster-tools` |
| Type | `plugin` (tenant-authored runnable code) |
| Runtime | `python3.11` |
| Ecosystem | `hipster-energy` |
| Entry points | `biif` (deterministic) |
| Capabilities | `formulas.bdef` |
| Egress | none (default-deny) |

## What it is

The first tenant **plugin** — the entity that lets a tenant ship *runnable code*,
not just declarative skills/workflows. It implements the BDEF/ULM heuristic
formulas as **computed** functions so the hipster-energy formula skills stop
being LLM-approximated and start being real math.

Phase 1 ships one deterministic entry point, `biif` (Belief Impact & Influence,
`Σ(Aᵢ×Iᵢ)/N`). The caller supplies the subjective 0–10 component scores; the
plugin does the deterministic aggregation — pure, no egress, no host callback
(the `AUTO` oversight class). The rest of the family (BIIMA / BIMA / BIRA / ULM /
CRAM) lands in Phase 5.

## How it runs

- **Phase 1 (now):** ingested through the package audit/approval pipeline —
  `PluginPackageReader` validates the package, the analyzer code-layer risk-scores
  the source, and it lands as a versioned `TenantPlugin` row. **No execution.**
- **Phase 2:** `PluginRuntime` dispatches an entry point into the E2B/Firecracker
  sandbox with zero ambient authority and a schema-validated result envelope.
- **Phase 3:** bound to hooks — the `formula-bdef-biif` skill gains
  `backend: plugin:hipster-tools.biif`, etc.

See [docs/plans/TENANT_PLUGIN_SYSTEM.md](../../../../docs/plans/TENANT_PLUGIN_SYSTEM.md).
