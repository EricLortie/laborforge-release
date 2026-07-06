# Launch Orchestration

Post-seed and per-ecosystem **launch convergence** sequences background LLM work so vectorization, onboarding, and summarization do not stampede the shared provider slot pool.

## Relationship to existing gates

This extends (does not replace):

| Mechanism | Doc |
|-----------|-----|
| Platform seeding gate + warmup | [`ACTIVITY_READINESS_GATE.md`](ACTIVITY_READINESS_GATE.md) |
| Per-eco provisioning | [`ACTIVITY_READINESS_GATE.md`](ACTIVITY_READINESS_GATE.md) |
| `LoadStateService` task_rules | Admin `autonomy.load_state.task_rules` |

**New:** `LoadState.status_metadata.convergence_phase` — `vectorize` → `onboard` → `summarize` → `active`.

## Scopes

- **Platform** (full reset): started at `run_seed` step 4.25 via `start_platform_launch_convergence()`.
- **Per-ecosystem** (API create, ZIP import, package apply): `start_ecosystem_launch_convergence()` — does **not** block other tenants.

## Chokepoint

`modules/launch/convergence_policy.py` → `evaluate_launch_convergence(work_kind, ecosystem_id=..., task_type=...)`

Work kinds: `infra`, `rag`, `onboard`, `summarize`, `autonomous`.

## Phase advancement

Celery beat `advance_launch_convergence` (every 5 min) reads content audit metrics and interview dispatch counts; fail-forwards on per-phase timeouts from `autonomy.load_state.convergence` config.

## Validation after reset

```bash
docker exec laborforge-dev-api-1 python scripts/debug/launch_convergence_reset_validation.py
```

Pass criteria:

- Platform phases advance in order
- Embedding failure rate &lt; 5% after `active`
- No summarize bootstrap while `vector_pending_docs` &gt; 0
- Interview tasks leave `scheduled` within 2 scheduler cycles after `onboard`

## Exempt paths

Interactive chat, operator `/api/summaries/trigger/*`, infra beats (email poll, MCP health, flip-ready, integrity).
