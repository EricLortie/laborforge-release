# Pre-Launch Polish Roadmap

**Generated**: 2026-03-20  
**Last reviewed**: 2026-06-17  
**Based on**: Python Symbol Index Analysis (1,670 files, 803,700 LOC)

---

## Documentation launch gates

Before public launch, these docs must stay aligned with shipped behavior (canonical: [PROTOCOL_STACK.md](../architecture/PROTOCOL_STACK.md)):

| Gate | Doc(s) | Verify |
|------|--------|--------|
| Protocol stack | `docs/architecture/PROTOCOL_STACK.md`, seeded `admin/.../PROTOCOL_STACK.md` | MCP, A2A, ADP semantics, federation, External Tools API — no live `/api/adp/v1` claims |
| Federation ops | seeded `FEDERATION_SYSTEM.md`, `INSTANCE_CONTEXT.md` | Trust tiers, `instance_config.yaml`, A2A gateway diagram |
| External agents | `EXTERNAL_AGENT_INTEGRATION_ROADMAP.md`, `EXTERNAL_AGENT_LANDSCAPE_ANALYSIS.md` | No `modules/protocols/adp/` references; A2ACardGenerator + `/api/discovery` |
| Scheduling | `README.md`, `SYSTEM_ARCHITECTURE.md` | Celery Beat (not APScheduler) |
| ADP spec | `docs/features/AGENT_DISCOVERY_PROTOCOL.md` | Implementation status banner at top |
| Historical banners | `FEDERATION_ROADMAP.md`, `ADP_TESTING_GUIDE.md` | Point to PROTOCOL_STACK |

Re-seed admin documents after doc changes: `YAMLSeeder.seed_documents_only()` or full reset.

---

## Executive Summary

| Metric | Value |
|--------|-------|
| Files Indexed | 1,670 |
| Lines of Code | 803,700 |
| Functions | 16,203 |
| Classes | 3,472 |
| API Routes | 1,549 |
| Files with Issues | 1,116 (67%) |

### Issue Breakdown

| Severity | Count | Category |
|----------|-------|----------|
| **Critical** | 270 | All complexity (giant files/functions) |
| **High** | 1,645 | Complexity (long functions, deep nesting) |
| **Medium** | 882 | Complexity (467) + SQLAlchemy (415) |
| **Low** | 4,015 | Typing (2,753) + Documentation (1,262) |
| **Info** | 456 | SQLAlchemy patterns |

### Quality Metrics

| Metric | Coverage |
|--------|----------|
| Docstring coverage | 89.6% |
| Return type annotations | 56.3% |

---

## Phase 1: Critical Complexity (Ship Blockers)

**Goal**: Break down the 42 files over 2,000 lines and 30 functions over 200 lines.
**Impact**: Maintainability, testability, onboarding velocity.

### 1.1 Monster Files (>5,000 lines) - HIGH PRIORITY

| File | Lines | Action |
|------|-------|--------|
| `modules/models.py` | 19,463 | Split into domain packages: `models/agents.py`, `models/ecosystems.py`, etc. |
| `modules/mcp_servers/admin/server.py` | 13,601 | Extract tool groups into separate modules |
| `installer/launcher.py` | 12,091 | Already has `launcher_app/` - continue extraction |
| `modules/api/public.py` | 9,565 | Split by resource type (stats, diagnostics, discovery) |
| `modules/conversations/graph_executor.py` | 6,600 | Extract turn execution, message saving, error handling |
| `scripts/reset/seed_manager.py` | 5,558 | Modularize into seeding strategies |
| `modules/api/conversations.py` | 5,208 | Split CRUD vs streaming vs history |
| `modules/scheduler/__init__.py` | 5,195 | Extract task execution logic |
| `modules/yaml_seeder.py` | 5,175 | Split by entity type (agents, jobs, users) |

### 1.2 Giant Functions (>500 lines) - HIGH PRIORITY

| Function | Lines | File | Action |
|----------|-------|------|--------|
| `_execute_turn_impl` | 2,612 | graph_executor.py | Extract: tool execution, streaming, state management |
| `run_gcp_vm_manage_interactive` | 1,939 | gcp_vm_manage.py | Split by operation type |
| `_run_full_diagnostic_pack` | 1,605 | gcp_vm_manage.py | Chain smaller diagnostic functions |
| `get_public_platform_stats` | 1,244 | api/public.py | Extract metric collectors |
| `_get_agent_tools` | 1,229 | graph_factory.py | Split by tool category |
| `_execute_agent_task` | 1,220 | scheduler/__init__.py | Extract execution phases (legacy module; Celery is canonical) |
| `seed_scheduled_tasks` | 1,032 | seed_complete_database.py | Data-driven task definitions |
| `create_mcp_app` | 989 | _framework/fastapi_app.py | Extract middleware, routes, handlers |
| `seed_all` | 964 | yaml_seeder.py | Orchestration only, delegate to seeders |
| `execute_workflow` | 739 | workflows/executor.py | Extract node execution, state transitions |

### 1.3 Large Files (2,000-5,000 lines)

33 additional files need attention. Prioritize by change frequency and bug density.

**Top candidates based on issue density:**
- `modules/api/settings.py` (4,618 lines, 80 issues)
- `modules/api/admin.py` (3,678 lines, 94 issues)
- `modules/api/workflows.py` (3,358 lines, 61 issues)
- `modules/services/platform_integrity_service.py` (4,650 lines)
- `modules/cascading_config.py` (3,900 lines)

---

## Phase 2: High Complexity (Quality Gates)

**Goal**: Address 1,645 high-severity complexity issues.
**Impact**: Code review velocity, bug prevention.

### 2.1 Functions 100-200 Lines

~150 functions in this range. Target: reduce to <100 lines each.

**Strategy**:
1. Extract helper functions for repeated patterns
2. Use early returns to reduce nesting
3. Extract validation logic
4. Split setup/execution/cleanup phases

### 2.2 Deep Nesting (>6 levels)

Identified functions with excessive control flow nesting:
- Refactor with guard clauses
- Extract nested loops into generators
- Use pattern matching where applicable

### 2.3 High Argument Count (>10 args)

Functions with too many parameters indicate:
- Missing configuration objects
- God functions doing too much
- Need for builder patterns

---

## Phase 3: Medium Issues (Technical Debt)

### 3.1 SQLAlchemy Patterns (415 medium)

Common issues:
- N+1 query patterns
- Missing eager loading hints
- Unbounded queries without limits

**Action**: Add query optimization guidelines to CLAUDE.md, introduce SQLAlchemy query auditing.

### 3.2 Complexity Warnings (467 medium)

Functions 50-100 lines that should be simplified for readability.

---

## Phase 4: Low Priority Polish (Nice-to-Have)

### 4.1 Type Annotations (2,753 low)

Current state: 56.3% return type coverage.

**Top patterns needing types**:
- `main()` functions (122 instances)
- `close()` methods (34 instances)
- `to_dict()` methods (12 instances)

**Strategy**: Add type stubs for public APIs first, then internal functions.

### 4.2 Documentation (1,262 low)

Current state: 89.6% docstring coverage.

**Focus areas**:
- Public API endpoints
- Service class methods
- MCP tool functions

---

## Prioritized Roadmap

### Sprint 1: Critical Path (Week 1-2)

| Task | Files | Effort |
|------|-------|--------|
| Split `models.py` into domain packages | 1 | Large |
| Extract `_execute_turn_impl` phases | 1 | Large |
| Split `api/public.py` by resource | 1 | Medium |
| Refactor `get_public_platform_stats` | 1 | Medium |

**Deliverable**: 4 monster files tamed, primary agent execution path testable.

### Sprint 2: Core Services (Week 3-4)

| Task | Files | Effort |
|------|-------|--------|
| Modularize `mcp_servers/admin/server.py` | 1 | Large |
| Split `graph_factory.py` tool builders | 1 | Medium |
| Extract `yaml_seeder.py` entity seeders | 1 | Medium |
| Refactor `scheduler/__init__.py` | 1 | Medium |

**Deliverable**: MCP admin server modular, seeding infrastructure clean.

### Sprint 3: API Layer (Week 5-6)

| Task | Files | Effort |
|------|-------|--------|
| Split `api/conversations.py` | 1 | Medium |
| Split `api/settings.py` | 1 | Medium |
| Split `api/admin.py` | 1 | Medium |
| Add SQLAlchemy query optimizations | ~20 | Small each |

**Deliverable**: API layer maintainable, query performance improved.

### Sprint 4: Installer & Scripts (Week 7-8)

| Task | Files | Effort |
|------|-------|--------|
| Continue `launcher.py` extraction | 1 | Large |
| Modularize GCP operations | 3 | Medium |
| Clean up `seed_manager.py` | 1 | Medium |

**Deliverable**: Installer fully modular.

### Ongoing: Type & Doc Coverage

- Add return types to public APIs
- Ensure all MCP tools have docstrings
- Add type stubs for complex service methods

---

## Metrics & Tracking

### Success Criteria

| Metric | Current | Target |
|--------|---------|--------|
| Files >2000 lines | 42 | 0 |
| Functions >200 lines | 30 | 0 |
| Critical issues | 270 | 0 |
| High issues | 1,645 | <500 |
| Return type coverage | 56% | 80% |

### Re-scan Command

```bash
docker exec laborforge-dev-api-1 python scripts/maintenance/python_symbol_index.py \
  --root /app --out /app/exports/symbol_index/python.json
```

Compare with:
```bash
docker exec laborforge-dev-api-1 python scripts/maintenance/compare_symbol_index.py \
  --baseline /app/exports/symbol_index/python_baseline.json \
  --current /app/exports/symbol_index/python.json
```

---

## Architecture Recommendations

### 1. models.py Split Strategy

```
modules/models/
├── __init__.py          # Re-exports for backwards compatibility
├── base.py              # Base, mixins, common types
├── agents.py            # Agent, AgentVersion, AgentCapability
├── ecosystems.py        # Ecosystem, EcosystemSettings
├── conversations.py     # Conversation, Message, Turn
├── workflows.py         # Workflow, WorkflowExecution, Node
├── content.py           # FileRecord, Document, ContentBlock
├── users.py             # User, Session, Membership
├── federation.py        # FederatedPeer, A2ATask
├── tasks.py             # ScheduledTask, TaskExecution
├── integrity.py         # IntegrityCheck, DegradationState
└── mcp.py               # MCPServerDefinition, MCPInstance
```

### 2. Graph Executor Decomposition

```
modules/conversations/
├── graph_executor.py    # Orchestration only (~500 lines)
├── execution/
│   ├── turn_executor.py       # Single turn execution
│   ├── tool_executor.py       # Tool invocation handling
│   ├── streaming_handler.py   # SSE/WebSocket streaming
│   ├── state_manager.py       # Conversation state
│   └── message_saver.py       # Persistence logic
└── errors/
    ├── handlers.py            # Error recovery
    └── formatters.py          # Error message formatting
```

### 3. API Module Pattern

```
modules/api/public/
├── __init__.py          # Router aggregation
├── stats.py             # Platform statistics
├── diagnostics.py       # Health/diagnostic endpoints
├── discovery.py         # Public discovery endpoints
└── federation.py        # Public federation endpoints
```

---

## Appendix: Full Issue Distribution by Module

| Module | Critical | High | Medium | Low | Info | Total |
|--------|----------|------|--------|-----|------|-------|
| modules/api | 69 | 278 | 86 | 1,978 | 0 | 2,411 |
| modules/services | 30 | 232 | 98 | 164 | 0 | 524 |
| modules/mcp_servers | 26 | 217 | 55 | 25 | 0 | 323 |
| modules/providers | 8 | 92 | 35 | 210 | 0 | 345 |
| modules/conversations | 25 | 81 | 21 | 44 | 0 | 171 |
| modules/workflows | 12 | 69 | 18 | 85 | 0 | 184 |
| modules/tasks | 6 | 82 | 13 | 64 | 0 | 165 |
| modules/models | 1 | 1 | 415 | 112 | 456 | 985 |
| scripts | 23 | 108 | 15 | 523 | 0 | 669 |
| installer | 19 | 109 | 21 | 126 | 0 | 275 |

---

*This roadmap should be reviewed weekly and updated as issues are resolved.*
