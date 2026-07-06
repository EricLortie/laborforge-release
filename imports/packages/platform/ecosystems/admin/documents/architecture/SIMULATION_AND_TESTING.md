# Simulation and Testing System

## Platform Testing, Simulations, and Quality Assurance

**Version**: 1.0.0
**Last Updated**: March 2026

---

## Overview

The simulation and testing system provides comprehensive validation of platform behavior across all subsystems. It includes both automated simulations for resilience testing and configurable test suites for functional validation.

**Key Principle**: Test at multiple levels - unit tests for code, simulations for system behavior, and prompt graphs for agent reasoning.

---

## Simulation Framework

### Architecture

Simulations validate platform behavior under various conditions:

```
SimulationRegistry
    ↓
SimulationRunner
    ↓
SimulationEngine (abstract)
    ↓ ↓ ↓ ↓ ...
[Category-specific engines]
```

### Simulation Categories

| Category | Purpose |
|----------|---------|
| `federation` | Cross-instance communication |
| `providers` | LLM/voice/storage provider behavior |
| `degradation` | Failure detection and recovery |
| `isolation` | Multi-tenant isolation boundaries |
| `mcp` | MCP server health and tools |
| `infrastructure` | Container, database, queue health |
| `workflow` | Workflow execution and state |
| `memory` | Agent memory operations |
| `conversation` | Conversation lifecycle |
| `security` | Security policy enforcement |
| `rag` | Vector search and retrieval |
| `social` | Social features and interactions |

### Simulation Status

| Status | Description |
|--------|-------------|
| `pending` | Queued for execution |
| `running` | Currently executing |
| `passed` | All assertions passed |
| `failed` | One or more assertions failed |
| `error` | Execution error (not assertion failure) |
| `skipped` | Intentionally not run |

### Severity Levels

| Severity | Meaning |
|----------|---------|
| `info` | Informational, no action needed |
| `warning` | Potential issue, monitor |
| `error` | Problem requiring attention |
| `critical` | Severe issue, immediate action |

---

## Simulation Engines

### Base Interface

All engines implement the `SimulationEngine` interface:

```python
class MySimulationEngine(SimulationEngine):
    @property
    def category(self) -> SimulationCategory:
        return SimulationCategory.MY_CATEGORY

    @property
    def name(self) -> str:
        return "my-engine"

    @property
    def description(self) -> str:
        return "Tests specific behavior"

    def get_scenarios(self) -> List[str]:
        return ["basic", "stress", "edge-cases"]

    def run_scenario(self, scenario: str) -> SimulationSummary:
        # Run tests and return results
        pass
```

### Available Engines

| Engine | Scenarios |
|--------|-----------|
| `FederationSimulationEngine` | Cross-instance messaging, identity federation |
| `ProviderSimulationEngine` | Provider health, failover, rate limits |
| `DegradationSimulationEngine` | Circuit breaker, recovery procedures |
| `IsolationSimulationEngine` | Tenant isolation, data leakage tests |
| `MCPSimulationEngine` | Tool availability, server health |
| `InfrastructureSimulationEngine` | Container health, database, redis, queue |
| `WorkflowSimulationEngine` | Workflow execution, node types |
| `MemorySimulationEngine` | Memory persistence, recall, cleanup |
| `ConversationSimulationEngine` | Conversation lifecycle, context |
| `SecuritySimulationEngine` | Auth, authorization, policy enforcement |
| `RAGSimulationEngine` | Vector search, chunk retrieval |
| `SocialSimulationEngine` | Posts, reactions, relationships |

### Running Simulations

```python
from modules.simulation.runner import SimulationRunner
from modules.simulation.base import SimulationCategory

runner = SimulationRunner(db, ecosystem_id)

# Run single category
results = await runner.run_category(
    category=SimulationCategory.PROVIDERS,
    scenarios=["basic", "failover"]
)

# Run all categories
all_results = await runner.run_all()

# Run with config
results = await runner.run_category(
    category=SimulationCategory.DEGRADATION,
    config={"skip_recovery": False, "force_failures": True}
)
```

---

## Test Suites

### Test Suite Model

Configurable test suite definitions:

| Field | Type | Description |
|-------|------|-------------|
| `name` | string | Human-readable name |
| `slug` | string | Unique identifier |
| `category` | enum | system, ecosystem, agent, integration |
| `test_type` | enum | functional, performance, security, integration |
| `execution_mode` | enum | manual, system_start, system_restart, scheduled |
| `schedule_cron` | string | Cron expression for scheduled runs |
| `test_config` | json | Test-specific configuration |
| `variables` | json | Test parameters |
| `prompts` | json | Test prompts/instructions |
| `timeout_seconds` | int | Maximum execution time |
| `max_retries` | int | Retry on failure |
| `parallel_execution` | boolean | Run tests in parallel |

### Execution Modes

| Mode | When It Runs |
|------|--------------|
| `manual` | User-triggered only |
| `system_start` | On platform startup |
| `system_restart` | On platform restart |
| `scheduled` | Per cron schedule |

### Test Execution

Track individual test runs:

| Field | Type | Description |
|-------|------|-------------|
| `execution_id` | string | Unique run identifier |
| `status` | enum | pending, running, completed, failed, cancelled |
| `triggered_by` | string | user, system, agent, scheduler |
| `success_count` | int | Passed tests |
| `failure_count` | int | Failed tests |
| `test_results` | json | Detailed per-test results |
| `logs` | json | Execution logs |
| `errors` | json | Error details |
| `duration_seconds` | float | Total execution time |
| `tokens_used` | int | LLM tokens consumed |
| `cost` | decimal | Execution cost |

### Batch Execution

Group multiple test runs:

```python
# Run multiple suites as a batch
batch = BatchExecution(
    batch_id=generate_uuid(),
    triggered_by="user",
    suite_ids=[suite1.id, suite2.id, suite3.id],
    parallel=True
)
```

---

## Prompt Graphs

### Visual Prompt Builder

Create and test prompt flows visually:

| Field | Type | Description |
|-------|------|-------------|
| `name` | string | Graph name |
| `graph_data` | json | ReactFlow nodes and edges |
| `graph_schema` | json | Validation schema |
| `execution_config` | json | LangGraph settings |
| `tool_mappings` | json | Tool ID to function mappings |
| `variable_definitions` | json | Graph variables and types |
| `is_template` | boolean | Reusable by others |
| `is_public` | boolean | Visible in ecosystem |

### Graph Structure

```json
{
  "nodes": [
    {"id": "start", "type": "input", "data": {"prompt": "User query"}},
    {"id": "process", "type": "llm", "data": {"model": "gpt-4"}},
    {"id": "tool", "type": "tool_call", "data": {"tool": "search"}},
    {"id": "end", "type": "output", "data": {}}
  ],
  "edges": [
    {"source": "start", "target": "process"},
    {"source": "process", "target": "tool"},
    {"source": "tool", "target": "end"}
  ]
}
```

### Graph Execution

Track prompt graph runs:

| Field | Type | Description |
|-------|------|-------------|
| `graph_id` | int | Source graph |
| `execution_id` | string | Run identifier |
| `status` | enum | running, completed, failed, cancelled |
| `input_data` | json | Graph input |
| `output_data` | json | Graph output |
| `execution_time_ms` | int | Duration |
| `tokens_used` | int | LLM tokens |
| `execution_logs` | json | Step-by-step log |
| `node_executions` | json | Per-node results |

---

## MCP Simulation Server

The `simulation` MCP server provides agent access to testing:

### Tools

| Tool | Capability | Description |
|------|------------|-------------|
| `run_simulation` | `testing.simulate` | Run simulation scenario |
| `get_simulation_results` | `testing.report` | Get recent results |
| `run_test_suite` | `testing.run` | Execute test suite |
| `list_test_suites` | `testing.run` | List available suites |
| `get_test_results` | `testing.analyze` | Get test results |

### Usage

```python
# Agent runs a simulation
result = await run_simulation(
    category="providers",
    scenario="failover",
    config={"provider": "openai"}
)

# Check results
summary = result["summary"]
if summary["failed_count"] > 0:
    # Handle failures
    pass
```

---

## Health Service Integration

### Simulation Health

Monitor simulation system health:

```python
from modules.services.simulation_health_service import SimulationHealthService

service = SimulationHealthService(db)

# Get health status
health = await service.get_health()
# {
#   "status": "healthy",
#   "last_run": "2024-03-15T10:00:00Z",
#   "categories_tested": 12,
#   "pass_rate": 98.5,
#   "critical_failures": []
# }
```

### Automated Health Checks

Simulations can run automatically:

1. On platform startup (warm-up validation)
2. On scheduled intervals (continuous monitoring)
3. After deployments (regression detection)
4. On-demand (troubleshooting)

---

## Integration with Diagnostics

### Diagnostics MCP Server

The `diagnostics` server integrates testing:

| Tool | Description |
|------|-------------|
| `run_integrity_checks` | Full system integrity validation |
| `get_test_results` | Recent test execution results |
| `analyze_test_failures` | Failure pattern analysis |

### Integrity Checks

Combine simulations with system inspection:

```python
# Integrity check runs:
# 1. Database connectivity
# 2. Redis connectivity
# 3. MCP server health
# 4. Provider availability
# 5. Simulation suite
# 6. Data consistency checks
```

---

## Configuration

### System Settings

```yaml
testing:
  # Simulation settings
  simulation:
    default_timeout_seconds: 300
    max_parallel_scenarios: 5
    auto_run_on_startup: true
    categories_to_skip: []

  # Test suite settings
  suites:
    default_timeout_seconds: 300
    max_retries: 2
    parallel_execution: true
```

### Per-Ecosystem Overrides

```yaml
settings:
  testing:
    disable_simulations: false
    custom_test_config:
      my_suite:
        variables:
          target_agent: "custom-agent"
```

---

## Key Services

| Service | Location | Purpose |
|---------|----------|---------|
| `SimulationRunner` | `simulation/runner.py` | Orchestrate simulation runs |
| `SimulationRegistry` | `simulation/base.py` | Engine registration |
| `SimulationHealthService` | `services/simulation_health_service.py` | Health monitoring |
| `TestSuiteService` | `services/test_suite_service.py` | Suite management |
| `PromptGraphService` | `services/prompt_graph_service.py` | Graph management |

---

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/testing/suites` | GET | List test suites |
| `/api/testing/suites/{id}` | GET | Get suite details |
| `/api/testing/suites/{id}/run` | POST | Execute suite |
| `/api/testing/executions` | GET | List executions |
| `/api/testing/executions/{id}` | GET | Get execution results |
| `/api/simulation/categories` | GET | List categories |
| `/api/simulation/run` | POST | Run simulation |
| `/api/simulation/results` | GET | Get results |
| `/api/prompt-graphs` | GET/POST | Manage graphs |
| `/api/prompt-graphs/{id}/execute` | POST | Execute graph |

---

## Best Practices

### Writing Simulations

1. **Isolate tests** - Each scenario should be independent
2. **Clean up** - Reset state after simulation
3. **Timeout handling** - Set appropriate timeouts
4. **Assertion clarity** - Clear pass/fail messages
5. **Idempotency** - Safe to run multiple times

### Test Suite Design

1. **Atomic tests** - One behavior per test
2. **Deterministic** - Same inputs = same outputs
3. **Fast feedback** - Quick tests for development
4. **Coverage** - Test edge cases and error paths
5. **Documentation** - Clear descriptions and tags

---

## See Also

- `DEBUGGING_GUIDE.md` - Systematic debugging
- `ERROR_PATTERNS.md` - Error classification
- `DEGRADATION_AND_RECOVERY.md` - Failure handling
- `MCP_SERVER_INTEGRATION.md` - MCP architecture

