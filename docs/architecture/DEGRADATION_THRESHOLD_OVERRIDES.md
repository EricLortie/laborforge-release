# Per-Ecosystem Degradation Threshold Overrides

The platform's threshold monitor (`modules/services/threshold_monitor_service.py`)
evaluates rolling-window metrics against bounds defined in
`modules/services/degradation_thresholds.py`. Pre-resolver, those bounds
were module-level constants applied uniformly to every tenant — a
high-traffic paying customer and a quiet dev ecosystem got the same
60-minute task-failure window and the same 5-minute recovery
hysteresis. Tuning anything required a code change.

`modules/services/threshold_resolver.py` (`ThresholdResolver`) layers
**per-ecosystem cascading-config overrides** on top of the hardcoded
defaults. Tenants tune their own thresholds in `ecosystem.yaml`;
unspecified fields fall through to the platform defaults.

---

## Where overrides live

In any ecosystem's `settings:` block:

```yaml
settings:
  thresholds:
    # Platform-wide knobs (admin ecosystem only — tenant values for
    # these keys are ignored when the resolver is in `platform` scope).
    recovery_hysteresis_minutes: 5
    provider_recovery_health_threshold: 0.85

    # Per-threshold field overrides. Keyed by qualified threshold key
    # (`<scope>.<unqualified_key>`).
    overrides:
      "ecosystem.task_failure_rate":
        window_minutes: 30
        warning_threshold: 25.0
        critical_threshold: 50.0
        recovery_threshold: 10.0
      "agent.error_rate":
        window_minutes: 15
```

The resolver reads via `CascadingConfigManager.get_all_settings_for_ecosystem`,
so the standard cascade applies: **agent ← ecosystem ← admin ← hardcoded
defaults**. A tenant can shadow only the fields it cares about; the rest
fall through.

---

## Overridable fields

Only the JSON-friendly numeric fields on
[`ThresholdConfig`](../../modules/services/degradation_thresholds.py)
are tunable per-tenant:

| Field | Purpose |
|---|---|
| `window_minutes` | Rolling-window duration for metric evaluation |
| `warning_threshold` | Triggers `degraded` state |
| `critical_threshold` | Triggers `disabled` state |
| `recovery_threshold` | Required to start recovery hysteresis |
| `min_sample_size` | Minimum events in window before evaluating |

Behavioral fields (`inverted`, `recovery_mode`, `key`, `description`)
are **not** overridable — flipping `inverted` mid-flight or remapping
`recovery_mode: AUTO → MANUAL` is a code-level decision, not a tenant
knob. Setting them in the override map is silently ignored.

---

## Bounds and clamping

The resolver clamps to documented safe ranges to prevent footguns:

| Knob | Min | Max |
|---|---|---|
| `recovery_hysteresis_minutes` | 0 | 240 (4 h) |
| `window_minutes` (per-threshold) | 1 | 7 × 24 × 60 (7 days) |
| `provider_recovery_health_threshold` | 0.0 | 1.0 |

A tenant who tries `window_minutes: 99999999` gets the clamped
maximum, not silent unrecoverable misconfiguration.

---

## Failure modes

The resolver is fail-safe. Each of these falls back to the hardcoded
default with a `WARNING` log line:

- **Cascade read raises** (DB hiccup, RLS issue, etc.) → defaults.
- **Override value uncoercible** (`window_minutes: "soon"`) → that
  field reverts to its default; other fields in the same override
  block still apply.
- **Unknown threshold key** in the overrides map (typo like
  `"ecosystem.task_failures_rate"`) → ignored; warning logged
  **once** per `(scope, ecosystem, key)` per process so the operator
  notices but the beat tick isn't spammed.

A misconfigured `thresholds:` block can never take the threshold
system down. It can only revert that ecosystem to default behavior.

---

## Scope handling

| Scope | Cascade source |
|---|---|
| `agent.*` | The agent's home ecosystem |
| `ecosystem.*` | The ecosystem itself |
| `platform.*` | Always admin ecosystem (tenant values ignored) |

Platform-scope reads always come from admin so a tenant cannot rewrite
platform-wide knobs by setting them in their own ecosystem.yaml.

---

## Seeded profiles

The seed YAMLs ship five distinct profiles to exercise the override
surface in real configurations:

| Ecosystem | Profile | Hysteresis | Notable overrides |
|---|---|---|---|
| `admin` | Platform default + tightened infra | 5 min | `platform.db_health`/`redis_health`/`celery_health` window 3 min; `ecosystem.llm_provider_health` window 20 min |
| `brand` | Production-tight (customer surface) | 2 min | `task_failure_rate` window 30 min; `agent.error_rate` window 15 min, lower thresholds; `provider_recovery_health_threshold: 0.80` |
| `social` | Conversation-tolerant | 10 min | `agent.consecutive_failures` window 60 min; `agent.error_rate` window 90 min; `task_failure_rate` window 90 min |
| `hipster-energy-club` | Public-facing tenant | 3 min | `task_failure_rate` window 45 min; `cost_velocity_anomaly` tightened |
| `athenaeum` | Content-cadence | 5 min (default) | `workflow_failure_rate` window 240 min; `cost_velocity_anomaly` tightened |
| Other tenants (eric, polygone, public, sonder-uncertainly) | Pure defaults | 5 min | none |

That spread is intentional: it exercises every override depth (no
overrides, partial, full, with and without hysteresis override) so a
regression that breaks any path shows up in the live stack rather
than only in unit tests.

---

## Operator escape hatch

When ops have already fixed a root cause and don't want to wait
through the (per-tenant) hysteresis window, the
`platform_recovery_execute` MCP tool
(`modules/mcp_servers/platform_debug/server.py`) force-clears a
degradation state immediately. Gated: requires `confirm=true`,
`reason`, and `correlation_id`; denied to external agents on the
default allowlist.

---

## Where to look for what

| Concern | File |
|---|---|
| Hardcoded defaults | `modules/services/degradation_thresholds.py` |
| Resolver | `modules/services/threshold_resolver.py` |
| Monitor consumption | `modules/services/threshold_monitor_service.py` (uses `self.resolver` lazy property) |
| Resolver unit tests | `tests/unit/services/test_threshold_resolver.py` |
| End-to-end integration tests | `tests/unit/services/test_threshold_monitor_resolver_integration.py` |
| Seed examples | `imports/packages/platform/ecosystems/{admin,brand,social,hipster-energy-club,athenaeum}/ecosystem.yaml` (search for `thresholds:`) |
