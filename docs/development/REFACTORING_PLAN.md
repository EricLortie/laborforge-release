# LaborForge Codebase Refactoring Plan

Generated from codebase health report (2026-01-11)

## Executive Summary

The analysis identified **3,989 issues** across the codebase:
- 143 critical (large files/functions requiring immediate splitting)
- 814 high (files >1000 lines, functions >100 lines)
- 321 medium (moderate complexity)
- 2,493 low (typing gaps)
- 218 info (documentation gaps)

Additionally, **171 potential circular import chains** were detected, primarily around the core `models → scheduler → database` dependency triangle.

---

## Phase 1: Break Circular Import Chains

**Priority: HIGHEST**
**Risk: LOW** (import restructuring is low-risk if done carefully)

Circular imports cause:
- Import-time failures in certain load orders
- Difficulty reasoning about module dependencies
- Barriers to future refactoring

### Root Cause Analysis

The primary cycles stem from three tightly-coupled modules:

```
modules.models ←→ modules.scheduler ←→ modules.database
       ↑                                      ↓
       └───── modules.cascading_config ───────┘
```

**Why this happens:**
- `models.py` defines SQLAlchemy models
- `scheduler/__init__.py` imports models to execute tasks on them
- `database.py` provides `get_db()` session factory
- `cascading_config.py` needs database sessions AND model references

### Resolution Strategy

#### 1.1 Create `modules/models/base.py` for Core Declarations

Move `Base`, `metadata`, and mixins to a separate file that has zero internal dependencies.

```python
# modules/models/base.py
from sqlalchemy.orm import declarative_base
from sqlalchemy import MetaData

metadata = MetaData()
Base = declarative_base(metadata=metadata)

class TimestampMixin:
    ...

class EcosystemScopedMixin:
    ...
```

**Files affected:** `modules/models.py` → split into package

#### 1.2 Lazy Import Pattern for Scheduler

The scheduler imports models to work with them, but doesn't need them at module load time.

```python
# Instead of:
from modules.models import Task, Agent

# Use:
def get_task_model():
    from modules.models import Task
    return Task
```

**Files affected:** `modules/scheduler/__init__.py`

#### 1.3 Separate Database Session from Config Loading

`cascading_config.py` currently imports from `database.py` which imports from `models.py`.

Create `modules/database/session.py` with only the session factory:

```python
# modules/database/session.py
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

def get_engine():
    ...

def get_session_factory():
    ...
```

**Files affected:** `modules/database.py` → split into package

#### 1.4 Dependency Injection for Config Manager

Instead of `CascadingConfigManager` importing models directly, accept model classes as parameters:

```python
# Before
class CascadingConfigManager:
    def get_agent_config(self, agent_id):
        from modules.models import Agent
        ...

# After
class CascadingConfigManager:
    def __init__(self, model_registry: dict):
        self._models = model_registry

    def get_agent_config(self, agent_id):
        Agent = self._models['Agent']
        ...
```

**Files affected:** `modules/cascading_config.py`

### Phase 1 Verification

After each change, run:
```bash
docker exec laborforge-dev-api-1 python -c "from modules.models import *; from modules.scheduler import *; from modules.database import *; from modules.cascading_config import *; print('OK')"
```

---

## Phase 2: Split Critical Files (>2000 lines)

**Priority: HIGH**
**Risk: MEDIUM** (requires careful import path management)

### Guiding Principles

1. **Domain cohesion** - Group by business domain, not technical layer
2. **Single responsibility** - Each module should have one clear purpose
3. **Preserve public API** - Use `__init__.py` re-exports for backwards compatibility
4. **Test coverage first** - Ensure adequate tests exist before refactoring

### 2.1 `installer/launcher.py` (9,750 lines → ~8 modules)

Current state: Monolithic menu system with all handlers inline.

**Proposed structure:**
```
installer/launcher.py                    # Main entry, menu loop only (~500 lines)
installer/launcher_app/
├── __init__.py                         # Re-exports for backwards compat
├── menu.py                             # Menu rendering, input handling
├── docker_ops.py                       # Docker start/stop/status
├── reset_ops.py                        # Reset handlers (dev, full)
├── seed_ops.py                         # Seeding handlers
├── test_ops.py                         # Test running, result parsing
├── health_ops.py                       # Status, health checks
├── advanced_ops.py                     # Migrations, exports, analysis
└── cloud/                              # Already exists, good structure
```

**Key functions to relocate:**
| Function | Lines | Target Module |
|----------|-------|---------------|
| `_parse_test_results` | 312 | `test_ops.py` |
| `handle_cloud_operations` | 274 | `cloud/__init__.py` |
| `_print_most_recent_test_results` | 217 | `test_ops.py` |
| `run_nginx_health_diagnostic` | 213 | `health_ops.py` |

### 2.2 `modules/scheduler/__init__.py` (4,507 lines → package)

Current state: Task scheduler with inline task implementations.

**Proposed structure:**
```
modules/scheduler/
├── __init__.py                         # Public API re-exports (~200 lines)
├── core.py                             # APScheduler setup, job management
├── executor.py                         # Task execution engine
├── tasks/
│   ├── __init__.py
│   ├── agent_tasks.py                  # _execute_agent_task (729 lines → 3-4 smaller)
│   ├── summarization_tasks.py          # Conversation summarization
│   ├── memory_tasks.py                 # Memory consolidation
│   ├── analytics_tasks.py              # Dashboard snapshots
│   └── maintenance_tasks.py            # Cleanup, archival
└── models.py                           # Task-related SQLAlchemy models (if any)
```

**Critical function:** `_execute_agent_task` at 729 lines needs decomposition:
1. Extract agent resolution logic (~100 lines)
2. Extract conversation setup logic (~150 lines)
3. Extract execution loop (~200 lines)
4. Extract result persistence (~150 lines)
5. Extract error handling (~100 lines)

### 2.3 `modules/conversations/graph_executor.py` (3,797 lines)

**CRITICAL:** Contains `_execute_turn_impl` at **1,306 lines** - the largest function in the codebase.

**Proposed structure:**
```
modules/conversations/
├── graph_executor.py                   # Coordinator, public API (~500 lines)
├── execution/
│   ├── __init__.py
│   ├── turn_executor.py                # Single turn execution
│   ├── tool_handler.py                 # Tool call processing
│   ├── streaming.py                    # SSE streaming logic
│   ├── checkpointing.py                # LangGraph checkpoint management
│   └── error_handler.py                # Error formatting, recovery
```

**`_execute_turn_impl` decomposition:**

The 1,306-line function likely handles:
1. Message preparation and context loading
2. LLM API call with tool definitions
3. Tool execution loop (potentially recursive)
4. Response streaming
5. Checkpoint saving
6. Error handling and retries

Each of these should be a separate method or module.

### 2.4 `modules/api/settings.py` (4,443 lines → domain split)

**Proposed structure:**
```
modules/api/settings/
├── __init__.py                         # Router aggregation
├── provider_settings.py                # LLM provider configuration
├── ecosystem_settings.py               # Ecosystem-level settings
├── user_settings.py                    # User preferences
├── feature_flags.py                    # Feature toggles
└── capability_models.py                # Model capability queries
```

**Key function:** `get_capability_provider_models` at 525 lines - should be decomposed by provider type.

### 2.5 `modules/api/public.py` (3,784 lines → domain split)

Public API endpoints for unauthenticated access.

**Proposed structure:**
```
modules/api/public/
├── __init__.py                         # Router aggregation
├── ecosystem_discovery.py              # Public ecosystem listing
├── agent_discovery.py                  # Public agent browsing
├── conversation_sharing.py             # Shared conversation access
├── embed_endpoints.py                  # Embeddable widget endpoints
└── adp.py                              # Agent Discovery Protocol
```

### 2.6 Remaining Files >2000 Lines

| File | Lines | Decomposition Strategy |
|------|-------|----------------------|
| `modules/api/conversations.py` | 3,614 | Split by operation: CRUD, messaging, export, participants |
| `modules/seed_complete_database.py` | 3,531 | Split by entity type: ecosystems, agents, tools, jobs |
| `mcp_server/social_server.py` | 3,340 | Split by feature: rooms, posts, reactions, discovery |
| `modules/conversations/graph_factory.py` | 3,097 | Split by graph type: single, multi-agent, workflow |
| `modules/yaml_seeder.py` | 3,058 | Split by entity type (mirrors seed_complete_database) |
| `modules/api/logging.py` | 2,681 | Split: log CRUD, export, analytics, alerts |
| `modules/mcp/client_manager.py` | 2,629 | Split: lifecycle, tool calling, caching, metrics |
| `modules/api/agents.py` | 2,433 | Split: CRUD, capabilities, tools, analytics |
| `mcp_server/admin_server.py` | 2,289 | Split by tool category: jobs, logs, models, system |
| `modules/services/system_integrity_service.py` | 2,279 | Split: health checks, diagnostics, export |
| `modules/cascading_config.py` | 2,153 | Already addressed in Phase 1 |

---

## Phase 3: Refactor Large Functions (>200 lines)

**Priority: HIGH**
**Risk: MEDIUM** (unit tests essential before changes)

### Functions Requiring Immediate Decomposition

| Function | File | Lines | Decomposition Strategy |
|----------|------|-------|----------------------|
| `_execute_turn_impl` | graph_executor.py | 1,306 | See 2.3 above |
| `_build_single_agent_graph` | graph_factory.py | 775 | Extract: node builders, edge definitions, tool setup |
| `_execute_agent_task` | scheduler/__init__.py | 729 | See 2.2 above |
| `complete_reset_optimized` | complete_reset_optimized.py | 651 | Extract: cleanup, rebuild, seed, verify phases |
| `_seed_agents` | seed_complete_database.py | 1,116 | Extract: validation, creation, capability setup |
| `_run_import_all_data` | seed_manager.py | 573 | Extract: file parsing, entity creation, verification |
| `get_capability_provider_models` | api/settings.py | 525 | Extract: per-provider handlers |
| `update_agent` | api/agents.py | 411 | Extract: validation, update, side effects |
| `run_gcp_vm_manage_interactive` | gcp_vm_manage.py | 1,275 | Extract: per-operation handlers |

### Decomposition Pattern

For each large function:

1. **Identify logical sections** via comments or blank line clusters
2. **Extract pure functions first** (no side effects, easy to test)
3. **Extract side-effect functions** with clear input/output contracts
4. **Keep coordinator function** that orchestrates the pieces

Example for a 400-line function:

```python
# Before
def big_function(arg1, arg2, arg3):
    # 50 lines of validation
    # 100 lines of data fetching
    # 150 lines of processing
    # 100 lines of persistence

# After
def big_function(arg1, arg2, arg3):
    validated = _validate_inputs(arg1, arg2, arg3)
    data = _fetch_required_data(validated)
    result = _process_data(data)
    return _persist_result(result)

def _validate_inputs(arg1, arg2, arg3) -> ValidatedInputs:
    ...

def _fetch_required_data(inputs: ValidatedInputs) -> RawData:
    ...

def _process_data(data: RawData) -> ProcessedResult:
    ...

def _persist_result(result: ProcessedResult) -> FinalOutput:
    ...
```

---

## Phase 4: Address `modules/models.py` (6,243 lines)

**Priority: MEDIUM**
**Risk: HIGH** (ORM models are referenced everywhere)

### Current State

- 133 SQLAlchemy model classes
- Single file with all models
- 144 medium-priority issues (JSON columns)
- 44 low-priority issues (missing indexes)
- 218 info issues (missing docstrings)

### Why Special Handling

Unlike other large files, `models.py` is:
1. Referenced by 415 other modules (highest in codebase)
2. The single source of truth for database schema
3. Tightly coupled to Alembic migrations

Splitting carelessly will break imports across the entire codebase.

### Recommended Approach

#### 4.1 Keep as Single File (Recommended for Now)

**Rationale:**
- Django's approach: single `models.py` is an established pattern
- Splitting adds import complexity without proportional benefit
- IDE navigation works well with single file
- Alembic autogenerate works seamlessly

**Instead, improve organization within the file:**

```python
# modules/models.py

# =============================================================================
# BASE CLASSES AND MIXINS
# =============================================================================

class TimestampMixin:
    ...

# =============================================================================
# CORE ENTITIES
# =============================================================================

class Ecosystem(Base, TimestampMixin):
    ...

class User(Base, TimestampMixin):
    ...

class Agent(Base, TimestampMixin):
    ...

# =============================================================================
# CONVERSATION SYSTEM
# =============================================================================

class Conversation(Base):
    ...

class Message(Base):
    ...

# =============================================================================
# MCP SYSTEM
# =============================================================================

class MCPServerDefinition(Base):
    ...

# ... etc grouped by domain
```

#### 4.2 If Splitting Is Required (Future)

Use the package pattern with re-exports:

```
modules/models/
├── __init__.py              # from .core import *; from .conversation import *; ...
├── base.py                  # Base, mixins, metadata
├── core.py                  # Ecosystem, User, Agent
├── conversation.py          # Conversation, Message, ConversationParticipant
├── mcp.py                   # MCP-related models
├── scheduling.py            # Task, ScheduledJob
├── social.py                # SocialPost, SocialRoom, reactions
├── analytics.py             # Analytics models
├── content.py               # Content, Document, Chunk
└── providers.py             # Provider configuration models
```

**Critical:** Update Alembic's `env.py` to import from the new locations.

---

## Phase 5: Database Schema Improvements

**Priority: MEDIUM**
**Risk: MEDIUM** (requires migrations)

### 5.1 Review JSON Columns (362 issues)

Many models use `JSON` or `JSONB` columns. For each, evaluate:

| Column | Model | Consider Normalizing If... |
|--------|-------|---------------------------|
| `capabilities` | Agent | Queried or filtered frequently |
| `settings` | Ecosystem | Contains stable, known keys |
| `tool_usage_analytics` | Agent | Needs aggregation queries |
| `permissions` | ConversationParticipant | Needs permission checks in queries |

**When JSON is appropriate:**
- Truly schemaless data (user preferences, external API responses)
- Rarely queried within SQL
- Volatile structure that changes frequently

**When to normalize:**
- Frequent WHERE clauses on JSON fields
- Need for foreign key relationships
- Performance issues with JSON parsing

### 5.2 Add Missing Indexes

Run analysis to find foreign key columns without indexes:

```sql
-- Find FK columns without indexes
SELECT
    tc.table_name,
    kcu.column_name,
    tc.constraint_name
FROM information_schema.table_constraints tc
JOIN information_schema.key_column_usage kcu
    ON tc.constraint_name = kcu.constraint_name
WHERE tc.constraint_type = 'FOREIGN KEY'
AND NOT EXISTS (
    SELECT 1 FROM pg_indexes
    WHERE tablename = tc.table_name
    AND indexdef LIKE '%' || kcu.column_name || '%'
);
```

Then generate migration:
```bash
docker exec laborforge-dev-api-1 alembic revision --autogenerate -m "add_missing_fk_indexes"
```

---

## Phase 6: Typing and Documentation

**Priority: LOW**
**Risk: NONE** (additive changes only)

### 6.1 Type Hint Coverage (1,741 issues)

Focus on:
1. Public API functions first (modules/api/*.py)
2. Core service interfaces second
3. Internal utilities last

**Incremental approach:**
- Add type hints when modifying a file for other reasons
- Don't create bulk type-hint-only PRs (hard to review)

### 6.2 Documentation Gaps (752 issues)

Focus on:
1. Public-facing classes and functions
2. Complex algorithms
3. Non-obvious business logic

**Skip docstrings for:**
- Internal helper functions with clear names
- Standard CRUD operations
- Test code

---

## Implementation Order

### Week-by-Week Execution (Adjust as Needed)

**Batch 1: Foundation (Circular Imports)**
- [ ] 1.1 Create `modules/models/base.py`
- [ ] 1.2 Apply lazy imports in scheduler
- [ ] 1.3 Split `modules/database.py` into package
- [ ] 1.4 Refactor CascadingConfigManager DI
- [ ] Verify all imports work

**Batch 2: Critical Executor Refactoring**
- [ ] 2.3 Split `graph_executor.py` (highest impact)
- [ ] Decompose `_execute_turn_impl` (1,306 lines)
- [ ] Add unit tests for each extracted component

**Batch 3: Launcher Cleanup**
- [ ] 2.1 Split `installer/launcher.py`
- [ ] Extract test result handling
- [ ] Extract health check handlers
- [ ] Preserve main menu loop as coordinator

**Batch 4: Scheduler Refactoring**
- [ ] 2.2 Split `modules/scheduler/__init__.py`
- [ ] Decompose `_execute_agent_task`
- [ ] Move task implementations to `tasks/` subpackage

**Batch 5: API Layer Splitting**
- [ ] 2.4 Split `modules/api/settings.py`
- [ ] 2.5 Split `modules/api/public.py`
- [ ] Split remaining API files as encountered

**Batch 6: Database Schema**
- [ ] 5.1 Audit JSON columns, normalize where beneficial
- [ ] 5.2 Add missing FK indexes
- [ ] Run performance benchmarks

**Ongoing:**
- Add type hints when touching files
- Add docstrings for complex logic
- Update tests for refactored code

---

## Success Metrics

After completing this plan:

| Metric | Current | Target |
|--------|---------|--------|
| Critical issues | 143 | 0 |
| High issues | 814 | <50 |
| Files >2000 lines | 17 | 0 |
| Functions >200 lines | 35+ | 0 |
| Circular import chains | 171 | 0 |
| Max file size | 9,750 | <1,500 |
| Max function size | 1,306 | <100 |

---

## Risk Mitigation

1. **Before any refactoring:** Ensure test coverage exists for the code being modified
2. **Small PRs:** Each batch should be a separate, reviewable PR
3. **Feature flags:** For risky changes, use feature flags to enable gradual rollout
4. **Database migrations:** Test on staging before production
5. **Import compatibility:** Use `__init__.py` re-exports to preserve existing import paths

---

## Appendix: File Priority Matrix

Files sorted by (critical_issues × 3) + (high_issues × 2) + lines/1000:

| Priority | File | Score | Critical | High | Lines |
|----------|------|-------|----------|------|-------|
| 1 | installer/launcher.py | 122.75 | 5 | 49 | 9,750 |
| 2 | modules/scheduler/__init__.py | 63.51 | 7 | 19 | 4,507 |
| 3 | modules/api/public.py | 48.78 | 3 | 18 | 3,784 |
| 4 | modules/conversations/graph_executor.py | 36.80 | 5 | 9 | 3,797 |
| 5 | modules/api/conversations.py | 42.61 | 3 | 15 | 3,614 |
| 6 | modules/api/settings.py | 35.44 | 5 | 8 | 4,443 |
| 7 | modules/yaml_seeder.py | 38.06 | 5 | 10 | 3,058 |
| 8 | scripts/reset/seed_manager.py | 39.29 | 5 | 10 | 4,285 |
| 9 | mcp_server/social_server.py | 33.34 | 2 | 12 | 3,340 |
| 10 | modules/mcp/client_manager.py | 34.63 | 3 | 11 | 2,629 |

---

*Document generated: 2026-01-11*
*Next review: After completing Batch 1*
