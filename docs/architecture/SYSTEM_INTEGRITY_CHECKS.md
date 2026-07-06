# System Integrity Checks

The integrity check system validates that the platform is functioning correctly and detects issues before they impact users. Checks run periodically and results are stored in `platform_integrity_reports` for historical analysis.

## When to Use Integrity Checks

Integrity checks are for **runtime invariants** - conditions that should always be true when the system is healthy. They are NOT for:

- **Build-time validation** (use CI/CD tests)
- **One-time migrations** (use Alembic migrations)
- **Configuration validation** (use startup checks)
- **Performance monitoring** (use metrics/APM)

Good integrity check examples:
- "Scheduled tasks should produce agent responses within 10 minutes"
- "Celery workers should be reachable"
- "Tasks should not be assigned to agents in different ecosystems"
- "Launch seed invariants are still present after reset/seed"
- "No-credit graceful-failure paths still return paused/retryable responses"

Bad integrity check examples:
- "Cache keys should have prefixes" (one-time cleanup, not recurring)
- "Python imports should work" (fails at startup, not runtime)
- "Agents should not be idle" (vague, unclear action)

## Check Tiers

### Tier 1: Critical
Failures indicate the platform cannot function. Immediate action required.

| Check Key | What It Detects |
|-----------|-----------------|
| `db.health` | Database unreachable or migrations pending |
| `redis.health` | Redis unreachable (Celery cannot function) |
| `celery.health` | Celery workers unreachable |
| `tenants.isolation` | Cross-tenant data leakage (security) |

### Tier 2: Important
Failures indicate features are broken. Action required within hours.

| Check Key | What It Detects |
|-----------|-----------------|
| `tasks.stuck_conversations` | Scheduled tasks created conversations but agents never responded |
| `celery.periodic_tasks` | Critical periodic tasks haven't run on schedule |
| `celery.zombie_tasks` | Tasks stuck in "running" state beyond timeout |
| `provider.config` | LLM providers missing API keys |
| `mcp.instances` | Required MCP server instances missing or unhealthy |
| `sdk.livekit_agents.*` | Installed livekit-agents SDK surface drifted from what `modules/livekit/agent_worker.py` was migrated against. The worker container publishes a JSON snapshot of its installed SDK (signatures, model fields, attribute presence) to Redis on startup; this check reads it and warns per drifted surface. Drift is non-fatal — the worker may still run — but the check is the signal that a `TODO(1.5-verify)` marker in `agent_worker.py` needs follow-up. |

### Tier 3: Informational
Warnings about suboptimal conditions. Review when convenient.

| Check Key | What It Detects |
|-----------|-----------------|
| `tasks.system_tasks` | System tasks (dashboard snapshot, integrity) not seeded |
| `tasks.checkins` | Agent check-in tasks not created |
| `llm.reachability` | LLM provider API not responding |
| `mcp.bindings` | Agent MCP permissions pointing to deleted instances |
| `mcp.schema_freshness` | MCP tool schemas not synced in 7+ days |
| `memory.isolation` | Memory extraction records with ecosystem mismatches |

## Integrity Ownership Boundary

Platform integrity owns the deterministic parts of platform auditing that are:

- runtime-relevant
- bounded and low-noise
- objectively measurable
- actionable by operators or automation

Runtime integrity now includes audit-derived checks for:

- seed/reset invariants
- public/API contract invariants
- MCP/job/provider contract invariants
- graceful-failure contract invariants

These should stay outside runtime integrity and remain CI/manual audit concerns:

- visual UX scoring and polish
- qualitative responsive review
- semantic agent communicability review
- release-style performance/security/i18n/browser signoff

## Adding New Checks

### 1. Determine if it belongs here

Ask yourself:
- Is this a **runtime** issue that can occur after successful deployment?
- Is the failure **actionable** with a clear remediation?
- Does it detect a **recurring** problem (not one-time cleanup)?
- Is the **threshold** objective and measurable?

If any answer is "no", consider alternatives:
- Startup validation → `runtime/api.py` lifespan events
- Build validation → pytest tests
- Configuration → environment variable checks
- Performance → Prometheus metrics

### 2. Choose the right tier

- **Critical**: Platform unusable without this
- **Important**: Features broken, users impacted
- **Informational**: Suboptimal but functional

### 3. Implement the check

```python
def _check_your_thing(self, *, scope: IntegrityScope, ecosystem_id: Optional[int]) -> List[CheckResult]:
    """
    One-line description of what this validates.

    Detects: What specific failure mode does this catch?
    Action: What should the operator do when this fails?
    """
    results: List[CheckResult] = []

    # Skip if not applicable to this scope
    if scope != "platform":  # or "ecosystem"
        return results

    try:
        # Query for the bad condition
        issues = self.db.query(...).filter(...).all()

        if issues:
            results.append(CheckResult(
                check_key="category.specific_check",  # e.g., "celery.zombie_tasks"
                status="fail",  # or "warn" for informational
                message=f"Found {len(issues)} problem(s)",  # Human-readable summary
                details={
                    # Structured data for debugging
                    "count": len(issues),
                    "examples": [{"id": i.id} for i in issues[:5]],
                },
                recommendations=[
                    # Specific, actionable steps
                    "Run X command to fix",
                    "Check Y logs for details",
                ],
            ))
        else:
            results.append(CheckResult(
                check_key="category.specific_check",
                status="pass",
                message="No issues detected",
            ))

    except Exception as e:
        results.append(CheckResult(
            check_key="category.specific_check",
            status="warn",
            message=f"Could not verify: {str(e)[:100]}",
            details={"error": str(e)},
        ))

    return results
```

### 4. Register in run_checks()

Add your check to the appropriate tier section in `run_checks()`:

```python
def run_checks(self, ...):
    checks: List[CheckResult] = []

    # === TIER 1: CRITICAL ===
    checks.extend(self._check_db_health(...))
    # ...

    # === TIER 2: IMPORTANT ===
    checks.extend(self._check_your_thing(...))  # Add here
    # ...
```

### 5. Test the check

```python
def test_check_your_thing_detects_issue(db_session):
    # Create the bad condition
    ...

    service = SystemIntegrityService(db_session)
    results = service._check_your_thing(scope="platform", ecosystem_id=None)

    assert len(results) == 1
    assert results[0].status == "fail"
    assert "expected text" in results[0].message
```

## Running Checks

### Scheduled (automatic)
Integrity checks are scheduled through the seeded system task `system_integrity_generation`, and comprehensive audits are also run via Celery diagnostics tasks. The common recurring platform integrity generation path currently runs on an hourly schedule in the seeded task configuration.

### Manual (debugging)
```python
from modules.services.system_integrity_service import SystemIntegrityService
from modules.database import SessionLocal

db = SessionLocal()
service = SystemIntegrityService(db)

# Run and persist
report = service.run_and_persist(scope="platform", mode="light")
print(f"Status: {report.status}")
for check in report.checks:
    if check["status"] != "pass":
        print(f"  {check['check_key']}: {check['message']}")

db.close()
```

### Via API
```bash
# Public diagnostics (no auth)
curl https://laborforge.io/api/public/diagnostics

# With integrity failures detail
curl https://laborforge.io/api/public/diagnostics | jq '.checks.integrity_failures'
```

## Viewing Results

### Database
```sql
SELECT id, scope, status, created_at,
       summary->>'counts' as counts
FROM platform_integrity_reports
ORDER BY created_at DESC
LIMIT 10;
```

### Failed checks detail
```sql
SELECT created_at,
       jsonb_array_elements(checks) as check_detail
FROM platform_integrity_reports
WHERE status = 'fail'
ORDER BY created_at DESC
LIMIT 1;
```

## Architecture

```
SystemIntegrityService
├── run_and_persist()     # Main entry point, stores report
├── run_checks()          # Orchestrates all checks by tier
│
├── TIER 1: CRITICAL
│   ├── _check_db_health()
│   ├── _check_redis_health()
│   ├── _check_celery_health()
│   └── _check_tenant_isolation()
│
├── TIER 2: IMPORTANT
│   ├── _check_stuck_conversations()
│   ├── _check_periodic_task_execution()
│   ├── _check_zombie_celery_tasks()
│   ├── _check_provider_config()
│   └── _check_mcp_instances()
│
└── TIER 3: INFORMATIONAL
    ├── _check_system_tasks()
    ├── _check_checkins()
    ├── _check_llm_reachability()
    ├── _check_mcp_bindings()
    ├── _check_mcp_schema_freshness()
    └── _check_memory_isolation()
```

## Audit-Derived Check Families

Recent launch-hardening work adds deterministic audit coverage in the integrity layer for:

- `seed.core_entities`
- `seed.org_structure`
- `dashboard.platform_snapshot`
- `providers.model_catalog`
- `automation.tool_call_logging`
- `public.stats_consistency`
- `graceful_failure.ecosystem_pause_contract`
- `graceful_failure.credit_pause_paths`

These checks are intended to catch the kinds of regressions that previously required manual smoke audits, while keeping subjective review work out of the recurring runtime loop.

## Common Issues

### "Integrity check shows fail but everything seems fine"
Check the specific `check_key` in the report. Some checks have thresholds that may need tuning for your deployment.

### "Checks are slow"
The default "light" mode is read-only and should complete in <5 seconds. "deep" mode includes network calls to external services and may take longer.

### "Too many warnings cluttering the report"
Warnings are informational. Focus on failures first. Consider adjusting thresholds or removing checks that don't provide value for your deployment.
