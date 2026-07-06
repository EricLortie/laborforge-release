# LaborForge Diagnostic Procedures

This document provides the **gold standard** approach to diagnosing LaborForge installations, whether local development environments or remote production deployments.

## Quick Reference: Tiered Diagnostics

| Tier | Duration | Use Case | Primary Method |
|------|----------|----------|----------------|
| **Quick** | 10-30s | "Is it running?" | Launcher Menu #5 → Quick Health |
| **Medium** | 1-3 min | "What's broken?" | API `/api/integrity/run` or Launcher → Workflow Diagnostics |
| **Comprehensive** | 5-15 min | "Full audit" | API `/system/comprehensive-report` + Integrity + Exports |

---

## Tier 1: Quick Diagnostics (10-30 seconds)

Use when: System might be down, need fast status check.

### Option A: Launcher Quick Health Check

```bash
python installer/launcher.py
# Menu: 5 (Status & Health)
# Sub-menu: 1 (Quick Health Check) or 2 (Enhanced Health Check)
```

**What it checks:**
- Python environment availability
- Docker/Docker Compose availability
- Project directory structure
- Git repository presence
- LaborForge container status
- Installer module availability

### Option B: API Health Endpoint (Fastest)

```bash
# Simple health check (no auth required)
curl http://localhost:8000/health

# Expected response:
# {"status": "healthy", "service": "LaborForge API", "timestamp": "..."}
```

### Option C: Docker Container Status

```bash
docker ps --filter "name=laborforge" --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"
```

**Expected containers (dev environment):**
- `laborforge-dev-api-1` - Up (healthy)
- `laborforge-dev-frontend-1` - Up
- `laborforge-dev-postgres-1` - Up (healthy)
- `laborforge-dev-redis-1` - Up
- `laborforge-dev-nginx-1` - Up
- `laborforge-dev-celery_worker-1` - Up (optional)
- `laborforge-dev-mcp-runtime-1` - Up (optional)

---

## Tier 2: Medium Diagnostics (1-3 minutes)

Use when: Something is broken, need to identify what.

### Option A: System Integrity Report (Recommended)

**Via API (requires superuser auth):**
```bash
# Get auth token
TOKEN=$(curl -s -X POST http://localhost:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"admin@laborforge.io","password":"admin"}' | jq -r .access_token)

# Run integrity check
curl -X POST http://localhost:8000/api/integrity/run \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -H "X-Ecosystem-ID: 1" \
  -d '{"scope": "platform", "mode": "light"}'

# Get latest report
curl http://localhost:8000/api/integrity/latest?scope=platform \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Ecosystem-ID: 1"
```

**Via Docker exec:**
```bash
docker exec laborforge-dev-api-1 python -c "
from modules.database import SessionLocal
from modules.services.system_integrity_service import SystemIntegrityService
db = SessionLocal()
service = SystemIntegrityService(db)
report = service.run_and_persist(scope='platform', mode='light')
print(f'Status: {report.status}')
print(f'Pass: {report.summary[\"counts\"][\"pass\"]}')
print(f'Warn: {report.summary[\"counts\"][\"warn\"]}')
print(f'Fail: {report.summary[\"counts\"][\"fail\"]}')
db.close()
"
```

**Integrity Check Tiers:**

| Tier | Checks | Priority |
|------|--------|----------|
| **CRITICAL** | DB health, Redis health, Celery health, Tenant isolation | Immediate action |
| **IMPORTANT** | Stuck conversations, Periodic tasks, Zombie Celery, Provider config, MCP instances, Jobs health | Action within hours |
| **INFORMATIONAL** | System tasks, Check-ins, LLM reachability, MCP bindings, Schema freshness, Memory isolation | Review when convenient |

### Option B: Workflow Diagnostics (Launcher)

```bash
python installer/launcher.py
# Menu: 5 (Status & Health)
# Sub-menu: 3 (Workflow Diagnostics)
```

**Categories available:**
- `provider` - LLM provider configuration and connectivity
- `mcp` - MCP server health and tool discovery
- `graph` - LangGraph execution pipeline
- `memory` - Memory system health
- `execution` - End-to-end execution tests
- `all` - Run all categories

### Option C: System Diagnostics API

```bash
curl http://localhost:8000/system/diagnostics \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Ecosystem-ID: 1"
```

**What it returns:**
- Auth/session state
- Admin ecosystem presence
- Seed invariants (legacy users, bootstrap status)
- Database health (sanitized)
- Celery periodic task health

### Option D: Docker Log Analysis

```bash
# Recent errors from API
docker logs laborforge-dev-api-1 --since 30m 2>&1 | grep -iE "error|exception|failed|traceback"

# Recent errors from Celery
docker logs laborforge-dev-celery_worker-1 --since 30m 2>&1 | grep -iE "error|exception|failed"

# Database connection issues
docker logs laborforge-dev-postgres-1 --since 30m 2>&1 | grep -iE "error|fatal|refused"
```

---

## Tier 3: Comprehensive Diagnostics (5-15 minutes)

Use when: Full audit needed, debugging complex issues, post-reset validation.

### Option A: Comprehensive Report API

```bash
curl http://localhost:8000/system/comprehensive-report \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Ecosystem-ID: 1"
```

**What it includes:**
- System diagnostics
- Platform triage information
- Latest integrity report
- Dashboard snapshot data
- Cost tracking summary

### Option B: Full Diagnostic Export Package

**Step 1: Run integrity check with deep mode**
```bash
curl -X POST http://localhost:8000/api/integrity/run \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -H "X-Ecosystem-ID: 1" \
  -d '{"scope": "platform", "mode": "deep"}'
```

**Step 2: Export diagnostic data**
```bash
# Configuration audit
curl http://localhost:8000/api/integrity/config-audit/export \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Ecosystem-ID: 1" \
  -o config_audit.json

# MCP catalog
curl http://localhost:8000/api/integrity/mcp-catalog/export \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Ecosystem-ID: 1" \
  -o mcp_catalog.json

# Agent diagnostics
curl http://localhost:8000/api/integrity/agent-diagnostics/export \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Ecosystem-ID: 1" \
  -o agent_diagnostics.json
```

**Step 3: Generate AI diagnostics report (Launcher)**
```bash
python installer/launcher.py
# Menu: 8 (Advanced Tools)
# Sub-menu: Generate AI Diagnostics Report
```

This creates timestamped files in `logs/ai_diagnostics/`:
- `ai_diagnostics_YYYYMMDD_HHMMSS.md` - Human-readable markdown
- `ai_diagnostics_YYYYMMDD_HHMMSS.json` - Machine-readable JSON

### Option C: Run All Test Suites

```bash
python installer/launcher.py
# Menu: 6 (Tests)
# Sub-menu: Run All Test Suites
```

Or via API:
```bash
curl -X POST http://localhost:8000/api/test-suites/run-all \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Ecosystem-ID: 1"
```

Test results stored in `logs/test_results/YYYYMMDD_HHMMSS/`

---

## Remote Deployment Diagnostics

For production/staging servers deployed via GCP:

### Option A: Cloud Ops Client (Requires cloud_ops.yaml)

```bash
python installer/launcher.py
# Menu: 7 (Cloud Operations)
# Sub-menu options:
#   - Remote Status
#   - Remote Diagnostics
#   - Remote Logs
#   - Remote Triage
```

**Configuration:** `config/cloud_ops.yaml` with:
```yaml
remote_url: https://your-instance.laborforge.io
api_key: your-cloud-ops-key
```

### Option B: Direct SSH Access

```bash
# SSH to GCP VM
gcloud compute ssh laborforge-vm --zone=us-central1-a

# Run diagnostics inside container
docker exec laborforge-api-1 python -c "
from modules.database import SessionLocal
from modules.services.system_integrity_service import SystemIntegrityService
db = SessionLocal()
service = SystemIntegrityService(db)
report = service.run_and_persist(scope='platform', mode='light')
print(report.summary)
"
```

### Option C: VM Management Menu

```bash
python installer/launcher.py
# Menu: 7 (Cloud Operations)
# Sub-menu: GCP VM Manage
# Options: Status, Logs, Reset/Seed, SSO Diagnostics
```

---

## MCP Admin Tools (Agent-Accessible)

These tools are accessible to the Admin agent and can be triggered via conversation or workflow:

| Tool | Purpose | Usage |
|------|---------|-------|
| `get_system_stats` | Platform statistics | Counts of ecosystems, users, agents, conversations |
| `get_log_analysis` | Log analysis with filtering | Recent errors, warnings, by service |
| `list_scheduled_jobs` | Job template overview | Scheduled tasks, their states |
| `trigger_job` | Manually run a job | Force execution of scheduled task |
| `list_recent_conversations` | Conversation debugging | Last N conversations with metadata |
| `get_conversation_diagnostics` | Deep conversation analysis | Message history, tool calls, errors |
| `sync_models_from_provider` | Refresh model catalog | Pull latest models from LLM providers |

**Via API:**
```bash
curl -X POST http://localhost:8000/api/mcp/admin/get_system_stats \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -H "X-Ecosystem-ID: 1" \
  -d '{}'
```

---

## Diagnostics MCP Server (Chat-Based)

The **Diagnostics MCP Server** (`modules/mcp_servers/diagnostics/server.py`) consolidates all diagnostic tools into a single MCP interface, enabling chat-based diagnostics via agents or the new launcher.

### Available Tools

| Tool | Duration | Description |
|------|----------|-------------|
| `health_quick` | ~10s | Fast health check - database, Redis, Celery, MCP |
| `health_comprehensive` | ~60s | Full system audit - all services, providers, resources |
| `health_provider` | ~5s | LLM circuit breaker status and metrics |
| `integrity_run` | 30s-2min | Run platform integrity checks (light/deep modes) |
| `integrity_report` | ~1s | Get integrity report details |
| `system_triage` | ~10s | Quick triage snapshot - errors, activity, health |
| `system_resources` | ~5s | CPU, memory, disk, container stats |
| `system_benchmark` | ~30s | Performance benchmarks (database, Redis, API) |
| `diagnose_workflow` | ~30s | Agent workflow pipeline diagnostics (5 categories) |
| `diagnose_agent` | ~5s | Agent configuration and capability check |
| `diagnose_logs` | ~10s | Analyze logs for errors and patterns |
| `test_run` | varies | Execute pytest tests with filtering |
| `test_list` | ~5s | Discover available tests |
| `test_history` | ~1s | View test execution history |
| `export_diagnostics` | ~30s | Generate diagnostic report (JSON/Markdown) |

### Usage Examples

**Via Python (direct):**
```python
from modules.mcp_servers.diagnostics.server import DiagnosticsServer
import asyncio

async def quick_check():
    server = DiagnosticsServer()
    result = await server._health_quick()
    print(f"Status: {result['status']}")
    print(f"Summary: {result['summary']}")

asyncio.run(quick_check())
```

**Via Agent Conversation:**
An agent with access to the Diagnostics MCP Server can run:
- "Run a quick health check"
- "Check the LLM provider status"
- "Run unit tests for the scheduler module"
- "Analyze recent error logs"
- "Generate a diagnostic export"

### Diagnostic Flow

```
┌─────────────────────────────────────┐
│   Chat-Based Launcher / Agent       │
│         (MCP Client)                │
└─────────────────┬───────────────────┘
                  │ MCP Protocol
                  ▼
┌─────────────────────────────────────┐
│     Diagnostics MCP Server          │
│  ┌──────────┐ ┌──────────┐ ┌──────┐│
│  │ Health   │ │ Testing  │ │System││
│  │ Tools    │ │ Tools    │ │Tools ││
│  └──────────┘ └──────────┘ └──────┘│
└─────────────────┬───────────────────┘
                  │
    ┌─────────────┼─────────────┐
    ▼             ▼             ▼
┌─────────┐ ┌──────────┐ ┌──────────┐
│Services │ │ pytest   │ │ Database │
│(Health, │ │ Runner   │ │ Queries  │
│Integrity│ │          │ │          │
└─────────┘ └──────────┘ └──────────┘
```

---

## Developer Diagnostics (Dev-Only)

Available only when `ENVIRONMENT=development`, superuser, ecosystem_id=1:

### Migration Integrity Check

```bash
curl -X POST http://localhost:8000/api/integrity/dev-diagnostics/run \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -H "X-Ecosystem-ID: 1" \
  -d '{"kind": "migration_integrity"}'
```

Checks:
- Alembic head vs current revision
- Multiple heads detection
- Pending migrations

### Python Syntax Check

```bash
curl -X POST http://localhost:8000/api/integrity/dev-diagnostics/run \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -H "X-Ecosystem-ID: 1" \
  -d '{"kind": "python_syntax_integrity"}'
```

Scans all Python files for syntax errors.

### Symbol Index Export

```bash
curl -X POST http://localhost:8000/api/integrity/dev-diagnostics/run \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -H "X-Ecosystem-ID: 1" \
  -d '{"kind": "python_symbol_index"}'
```

Generates IDE-ready symbol index of the codebase.

---

## Troubleshooting Common Issues

### Issue: API returns 401 Unauthorized

**Quick check:**
```bash
# Verify API is running
curl http://localhost:8000/health

# Verify credentials
curl -X POST http://localhost:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"admin@laborforge.io","password":"admin"}'
```

### Issue: Database connection errors

**Quick check:**
```bash
# Check postgres container
docker logs laborforge-dev-postgres-1 --tail 20

# Verify connection
docker exec laborforge-dev-postgres-1 psql -U postgres -d app_db -c "SELECT 1"

# Check migration status
docker exec laborforge-dev-api-1 alembic current
```

### Issue: Celery tasks not running

**Quick check:**
```bash
# Check worker status
docker logs laborforge-dev-celery_worker-1 --tail 50

# Check Redis connectivity
docker exec laborforge-dev-redis-1 redis-cli ping

# List active workers
docker exec laborforge-dev-api-1 celery -A modules.celery_app inspect active
```

### Issue: MCP tools not working

**Quick check:**
```bash
# Check MCP runtime
docker logs laborforge-dev-mcp-runtime-1 --tail 20

# Verify MCP instances
docker exec laborforge-dev-api-1 python -c "
from modules.database import SessionLocal
from modules.models import MCPServerInstance
db = SessionLocal()
instances = db.query(MCPServerInstance).all()
for i in instances:
    print(f'{i.instance_name}: {i.status}')
"
```

### Issue: Tests failing after reset

**Quick check:**
```bash
# Run integrity check
docker exec laborforge-dev-api-1 python -c "
from modules.database import SessionLocal
from modules.services.system_integrity_service import SystemIntegrityService
db = SessionLocal()
service = SystemIntegrityService(db)
report = service.run_and_persist(scope='platform', mode='light')
for check in report.checks:
    if check['status'] != 'pass':
        print(f\"{check['check_key']}: {check['status']} - {check['message']}\")
"
```

---

## Diagnostic Data Locations

| Data | Location | Format |
|------|----------|--------|
| AI Diagnostics | `logs/ai_diagnostics/` | `.md`, `.json` |
| Test Results | `logs/test_results/YYYYMMDD_HHMMSS/` | `.json`, `.xml` |
| Reset Results | `logs/reset_results/YYYYMMDD_HHMMSS/` | `.json` |
| Container Logs | `docker logs <container>` | stdout/stderr |
| Integrity Reports | Database `system_integrity_reports` | JSON |
| Dashboard Snapshots | Database `dashboard_snapshots` | JSON |

---

## Quick Diagnostic Checklist

When investigating issues, work through this checklist:

### Level 1: Basic Infrastructure
- [ ] All containers running? (`docker ps`)
- [ ] API health endpoint responding? (`curl localhost:8000/health`)
- [ ] Database accessible? (`docker exec ... psql -c "SELECT 1"`)
- [ ] Redis accessible? (`docker exec redis redis-cli ping`)

### Level 2: Application Health
- [ ] Integrity report status? (Run `/api/integrity/run`)
- [ ] Any CRITICAL failures? (Check integrity report)
- [ ] Recent error logs? (`docker logs --since 30m`)
- [ ] Stuck conversations? (Check integrity IMPORTANT tier)

### Level 3: Feature-Specific
- [ ] Provider configuration valid? (Workflow diagnostics: `provider`)
- [ ] MCP servers responding? (Workflow diagnostics: `mcp`)
- [ ] Scheduled jobs running? (MCP tool: `list_scheduled_jobs`)
- [ ] Memory system healthy? (Workflow diagnostics: `memory`)

### Level 4: Comprehensive Audit
- [ ] Full test suite passing? (Launcher Menu 6)
- [ ] Configuration audit exported? (`/api/integrity/config-audit/export`)
- [ ] AI diagnostics generated? (Launcher Menu 8)
- [ ] Dashboard metrics current? (`/api/dashboard/latest`)

---

## Summary

The diagnostic system follows a tiered approach:

1. **Quick (Tier 1)**: Health endpoints, container status - answers "Is it running?"
2. **Medium (Tier 2)**: Integrity reports, workflow diagnostics - answers "What's broken?"
3. **Comprehensive (Tier 3)**: Full exports, test suites, AI reports - answers "What's the full picture?"

Always start with Tier 1 and escalate only if needed. The launcher (`python installer/launcher.py`) provides menu-driven access to all diagnostic tools, while the API endpoints enable automation and remote diagnostics.
