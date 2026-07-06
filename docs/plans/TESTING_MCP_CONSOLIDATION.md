# Testing & Diagnostics MCP Consolidation Plan

## Executive Summary

The current testing infrastructure is fragmented across 6 layers with significant redundancy:
- **~56 standalone scripts** in `scripts/test_*.py` (90% abandoned, 5+ months stale)
- **17 launcher menu options** (60-70% redundant with API/MCP)
- **30+ API endpoints** for diagnostics
- **65+ MCP tools** across servers (Admin server has most diagnostic capability)
- **~186 pytest test files** (the actual valuable test suite)
- **4 health service classes** in `modules/services/`

**Recommendation:** Consolidate into a single **Diagnostics MCP Server** that the new chat-based launcher can use, deprecate redundant code, and keep pytest as the authoritative test runner.

---

## Current State Assessment

### What's Valuable

| Component | Value | Keep? |
|-----------|-------|-------|
| pytest tests (`tests/`) | High - proper test suite | Yes |
| Admin MCP diagnostic tools | High - already MCP-native | Extend |
| `/health` endpoint | High - Docker health checks | Yes |
| `/api/integrity/*` endpoints | High - programmatic checks | Expose via MCP |
| `ProviderHealthService` | High - circuit breakers | Already used |
| `SystemIntegrityService` | High - 30+ checks | Expose via MCP |
| Workflow diagnostics script | Medium - useful checks | Move to MCP |

### What's Redundant/Low Value

| Component | Issue | Action |
|-----------|-------|--------|
| `scripts/test_*.py` (56 files) | 90% abandoned since Sep 2025 | Deprecate/delete |
| Launcher health_ops.py | 90% redundant with API | Remove |
| Launcher diagnostics.py | 60% redundant | Keep Windows memory only |
| Launcher workflow_testing.py | Wrapper around script | Replace with MCP |
| Multiple health API endpoints | Scattered across 10 files | Consolidate |

---

## Proposed Architecture

### New: Diagnostics MCP Server

Create `modules/mcp_servers/diagnostics/server.py` as the single source of truth for all testing and diagnostic operations.

```
┌─────────────────────────────────────────────────────────────┐
│                  Chat-Based Launcher                         │
│                    (MCP Client)                              │
└─────────────────────┬───────────────────────────────────────┘
                      │ MCP Protocol
                      ▼
┌─────────────────────────────────────────────────────────────┐
│              Diagnostics MCP Server                          │
│  ┌─────────────┐ ┌─────────────┐ ┌─────────────────────────┐│
│  │ Health      │ │ Testing     │ │ System                  ││
│  │ Tools       │ │ Tools       │ │ Tools                   ││
│  └─────────────┘ └─────────────┘ └─────────────────────────┘│
└─────────────────────┬───────────────────────────────────────┘
                      │
        ┌─────────────┼─────────────┐
        ▼             ▼             ▼
┌───────────┐  ┌───────────┐  ┌───────────┐
│ Services  │  │ pytest    │  │ Database  │
│ (Health,  │  │ Runner    │  │ Queries   │
│ Integrity)│  │           │  │           │
└───────────┘  └───────────┘  └───────────┘
```

---

## MCP Tools Specification

### Category 1: Health Tools

#### `health_quick`
Quick health check (~10s) for pre-flight validation.

```yaml
name: health_quick
description: Fast system health check - Docker, database, API, critical services
parameters: {}
returns:
  status: "healthy" | "degraded" | "unhealthy"
  checks:
    - name: string
      status: "pass" | "fail" | "warn"
      message: string
      latency_ms: number
  summary: string
```

**Consolidates:**
- Launcher Quick Health Check (Menu 6, Option 1)
- `GET /health` logic
- `GET /api/status` quick checks

---

#### `health_comprehensive`
Full system health audit (~60s).

```yaml
name: health_comprehensive
description: Comprehensive health audit - all services, providers, resources
parameters:
  include_providers: boolean (default: true)
  include_resources: boolean (default: true)
  include_network: boolean (default: false)
returns:
  status: "healthy" | "degraded" | "unhealthy"
  sections:
    database: {...}
    providers: {...}
    mcp_servers: {...}
    celery: {...}
    storage: {...}
    resources: {...}
  recommendations: string[]
```

**Consolidates:**
- Launcher Enhanced Health Check (Option 2)
- `GET /platform/diagnostics`
- `GET /llm-health`
- `GET /api/mcp-servers/health`

---

#### `health_provider`
LLM provider health with circuit breaker status.

```yaml
name: health_provider
description: Check LLM provider health, circuit breakers, and recent incidents
parameters:
  provider: string (optional - all if not specified)
returns:
  providers:
    - name: string
      status: "healthy" | "degraded" | "open"
      circuit_state: "closed" | "open" | "half_open"
      failure_count: number
      last_success: datetime
      recent_errors: string[]
```

**Consolidates:**
- `GET /llm-health`
- `ProviderHealthService.get_circuit_state()`

---

### Category 2: Testing Tools

#### `test_run`
Execute pytest tests with filtering.

```yaml
name: test_run
description: Run pytest tests with optional filtering by category, marker, or path
parameters:
  category: "unit" | "integration" | "performance" | "e2e" | "all"
  marker: string (optional - e.g., "not slow")
  path: string (optional - specific test file or directory)
  verbose: boolean (default: false)
  max_failures: number (default: 5)
returns:
  status: "passed" | "failed" | "error"
  summary:
    total: number
    passed: number
    failed: number
    skipped: number
    duration_s: number
  failures:
    - test: string
      error: string
      traceback: string
  output_file: string (path to full results)
```

**Consolidates:**
- Launcher Run All Tests (Option 8)
- Launcher Run by Category (Option 9)
- Launcher Run Specific Suite (Option 10)

---

#### `test_list`
Discover available tests.

```yaml
name: test_list
description: List available tests with counts and estimated duration
parameters:
  category: string (optional)
returns:
  total_tests: number
  total_functions: number
  estimated_duration_s: number
  categories:
    - name: string
      test_count: number
      subcategories: string[]
```

**Consolidates:**
- Launcher List Test Suites (Option 11)
- `TestDiscoveryEngine` from `modules/test_discovery.py`

---

#### `test_history`
View recent test execution history.

```yaml
name: test_history
description: View recent test executions and their results
parameters:
  limit: number (default: 10)
  status: "all" | "passed" | "failed" (default: "all")
returns:
  executions:
    - id: string
      timestamp: datetime
      category: string
      status: string
      passed: number
      failed: number
      duration_s: number
```

**Consolidates:**
- Launcher View Test History (Option 12)
- Launcher View Detailed Results (Option 13)

---

### Category 3: Integrity Tools

#### `integrity_run`
Run platform integrity checks.

```yaml
name: integrity_run
description: Run integrity checks on platform or specific ecosystem
parameters:
  scope: "platform" | "ecosystem"
  ecosystem_id: number (required if scope is ecosystem)
  mode: "light" | "deep" (default: "light")
returns:
  report_id: string
  status: "pass" | "warn" | "fail" | "critical"
  checks:
    - key: string
      status: string
      message: string
      details: object
  summary:
    total: number
    passed: number
    warnings: number
    failures: number
```

**Consolidates:**
- `POST /api/integrity/run`
- `SystemIntegrityService.run_and_persist()`

---

#### `integrity_report`
Get integrity report details.

```yaml
name: integrity_report
description: Get details of a specific integrity report or the latest
parameters:
  report_id: string (optional - latest if not specified)
  scope: "platform" | "ecosystem" (default: "platform")
returns:
  report: {...}  # Full integrity report
```

**Consolidates:**
- `GET /api/integrity/latest`
- `GET /api/integrity/{report_id}`

---

### Category 4: Diagnostic Tools

#### `diagnose_workflow`
Diagnose agent workflow components.

```yaml
name: diagnose_workflow
description: Diagnose agent execution pipeline - providers, MCP, graph, memory
parameters:
  ecosystem_id: number
  agent_id: number (optional)
  category: "provider" | "mcp" | "graph" | "memory" | "execution" | "all"
returns:
  category: string
  checks:
    - name: string
      status: "pass" | "fail" | "warn" | "skip"
      message: string
      details: object
  summary:
    total: number
    passed: number
    failed: number
  issues: string[]
```

**Consolidates:**
- Launcher Workflow Testing (Option 16)
- `scripts/workflow_diagnostics.py`

---

#### `diagnose_agent`
Diagnose specific agent configuration and capability.

```yaml
name: diagnose_agent
description: Diagnose agent configuration, model resolution, and tool access
parameters:
  agent_id: number
returns:
  agent:
    id: number
    slug: string
    ecosystem: string
  configuration:
    model_resolved: boolean
    model_name: string
    provider: string
    provider_healthy: boolean
  capabilities:
    tools_available: number
    tools_accessible: number
    mcp_servers: string[]
  issues: string[]
  recommendations: string[]
```

**Consolidates:**
- `GET /api/diagnostics/agents`
- Parts of workflow diagnostics

---

#### `diagnose_logs`
Analyze recent logs for issues.

```yaml
name: diagnose_logs
description: Analyze recent logs for errors, patterns, and anomalies
parameters:
  hours: number (default: 2)
  severity: "error" | "warning" | "all" (default: "error")
  component: string (optional - filter by component)
returns:
  summary:
    total_entries: number
    errors: number
    warnings: number
  patterns:
    - pattern: string
      count: number
      severity: string
      example: string
  recommendations: string[]
```

**Consolidates:**
- Admin MCP `get_log_analysis`
- `GET /api/mcp-servers/health/errors`

---

### Category 5: System Tools

#### `system_resources`
Get system resource usage.

```yaml
name: system_resources
description: Get CPU, memory, disk, and container resource usage
parameters:
  include_processes: boolean (default: false)
returns:
  cpu:
    usage_percent: number
    cores: number
  memory:
    used_gb: number
    total_gb: number
    percent: number
  disk:
    used_gb: number
    total_gb: number
    percent: number
  containers:
    - name: string
      status: string
      memory_mb: number
      cpu_percent: number
```

**Consolidates:**
- Launcher System Diagnostic (Option 5)
- Parts of `diagnostics.py`

---

#### `system_triage`
Quick triage snapshot for issue investigation.

```yaml
name: system_triage
description: Get triage snapshot - recent errors, activity, health status
parameters:
  hours: number (default: 24)
returns:
  status: "healthy" | "degraded" | "unhealthy"
  recent_errors:
    - timestamp: datetime
      component: string
      message: string
  activity:
    conversations: number
    messages: number
    tool_calls: number
  health:
    api: boolean
    database: boolean
    celery: boolean
    mcp: boolean
  integrity_status: string
```

**Consolidates:**
- Admin MCP `get_triage_snapshot`
- `GET /platform/triage`

---

#### `system_benchmark`
Run performance benchmarks.

```yaml
name: system_benchmark
description: Run performance benchmarks on database, API, and LLM providers
parameters:
  components: string[] (default: ["database", "api"])
returns:
  results:
    - component: string
      metric: string
      value: number
      unit: string
      status: "good" | "acceptable" | "slow"
  summary: string
```

**Consolidates:**
- Launcher System Benchmark (Option 4)
- Launcher System Stress Test (Option 3)

---

### Category 6: Export Tools

#### `export_diagnostics`
Export comprehensive diagnostic report.

```yaml
name: export_diagnostics
description: Generate and export comprehensive diagnostic report
parameters:
  format: "json" | "markdown" (default: "json")
  include_logs: boolean (default: true)
  include_config: boolean (default: false)
returns:
  export_id: string
  file_path: string
  size_bytes: number
  sections_included: string[]
```

**Consolidates:**
- Launcher AI Diagnostics Report
- `POST /api/integrity/exports/save`
- `diagnostics.py` export functionality

---

## Implementation Plan

### Phase 1: Create Diagnostics MCP Server (Week 1)

1. **Create server structure**
   ```
   modules/mcp_servers/diagnostics/
   ├── __init__.py
   ├── server.py           # Main MCP server
   ├── health_tools.py     # Health check implementations
   ├── testing_tools.py    # Test runner implementations
   ├── integrity_tools.py  # Integrity check implementations
   ├── diagnostic_tools.py # Diagnostic implementations
   └── system_tools.py     # System resource implementations
   ```

2. **Implement core tools**
   - `health_quick` - Wrap existing health checks
   - `health_comprehensive` - Aggregate multiple checks
   - `integrity_run` - Wrap `SystemIntegrityService`
   - `system_triage` - Wrap existing triage logic

3. **Register server**
   - Add to `imports/system/mcp_server_definitions.yaml`
   - Add to Admin agent's available servers

### Phase 2: Implement Testing Tools (Week 2)

1. **Create pytest runner wrapper**
   - Async test execution with streaming output
   - Result parsing and structured response
   - History tracking in database

2. **Implement test tools**
   - `test_run` - Execute tests with filtering
   - `test_list` - Discover available tests
   - `test_history` - Query execution history

3. **Add workflow diagnostics**
   - Move `scripts/workflow_diagnostics.py` logic into `diagnostic_tools.py`
   - `diagnose_workflow` - Full pipeline check
   - `diagnose_agent` - Agent-specific diagnostics

### Phase 3: Deprecate Redundant Code (Week 3)

1. **Deprecate scripts/test_*.py**
   - Add deprecation notice to each file
   - Move any valuable tests to `tests/` directory
   - Create migration guide

2. **Slim down launcher**
   - Remove redundant health checks (keep only pre-flight Docker check)
   - Remove test menu options (replaced by MCP)
   - Keep only essential orchestration logic

3. **Consolidate API endpoints**
   - Mark redundant endpoints as deprecated
   - Point to MCP tools in documentation
   - Keep `/health` for Docker health checks

### Phase 4: Documentation & Cleanup (Week 4)

1. **Update documentation**
   - Document all MCP diagnostic tools
   - Create troubleshooting guide using MCP tools
   - Update CLAUDE.md with new patterns

2. **Remove deprecated code**
   - Delete `scripts/test_*.py` files marked for removal
   - Remove deprecated launcher methods
   - Clean up unused API endpoints

3. **Add tests**
   - Unit tests for MCP diagnostic tools
   - Integration tests for tool execution
   - Verify tool responses match schema

---

## Files to Create

| File | Purpose |
|------|---------|
| `modules/mcp_servers/diagnostics/__init__.py` | Package init |
| `modules/mcp_servers/diagnostics/server.py` | MCP server definition |
| `modules/mcp_servers/diagnostics/health_tools.py` | Health check tools |
| `modules/mcp_servers/diagnostics/testing_tools.py` | Test execution tools |
| `modules/mcp_servers/diagnostics/integrity_tools.py` | Integrity tools |
| `modules/mcp_servers/diagnostics/diagnostic_tools.py` | Diagnostic tools |
| `modules/mcp_servers/diagnostics/system_tools.py` | System resource tools |
| `tests/unit/mcp_servers/test_diagnostics_server.py` | Unit tests |

## Files to Modify

| File | Changes |
|------|---------|
| `imports/system/mcp_server_definitions.yaml` | Add diagnostics server |
| `imports/ecosystems/admin/agents/orchestrator.yaml` | Grant diagnostics access |
| `docs/architecture/DIAGNOSTIC_PROCEDURES.md` | Update with MCP tools |
| `CLAUDE.md` | Add diagnostics MCP reference |

## Files to Deprecate/Delete

| File | Action | Reason |
|------|--------|--------|
| `scripts/test_*.py` (36 files) | Delete | Abandoned since Sep 2025 |
| `scripts/test_export.py` | Move to tests/ | Still valuable |
| `scripts/test_file_storage_api.py` | Move to tests/ | Still valuable |
| `scripts/workflow_diagnostics.py` | Delete | Logic moved to MCP |
| `installer/launcher_app/health_ops.py` | Slim down | Keep Docker pre-flight only |
| `installer/launcher_app/workflow_testing.py` | Delete | Replaced by MCP |

---

## Success Criteria

1. **All diagnostic functionality accessible via MCP tools**
   - Chat-based launcher can run all diagnostics
   - Agents can self-diagnose issues

2. **Reduced code footprint**
   - Remove ~40 abandoned scripts
   - Remove ~500 lines of redundant launcher code
   - Single source of truth for diagnostics

3. **Improved developer experience**
   - One place to find diagnostic tools (MCP)
   - Consistent response schemas
   - Better documentation

4. **Maintained pytest capability**
   - Tests still runnable via pytest directly
   - MCP provides convenient wrapper
   - CI/CD continues to work

---

## Appendix: Tool Count Summary

### Current State
- Launcher menu options: 17
- API diagnostic endpoints: 30+
- Admin MCP tools: 65+
- Standalone scripts: 56
- **Total: ~170 overlapping mechanisms**

### After Consolidation
- Diagnostics MCP tools: 15
- Kept API endpoints: 5 (health, public status)
- pytest (unchanged): 186 test files
- **Total: 20 diagnostic entry points (88% reduction in surface area)**
