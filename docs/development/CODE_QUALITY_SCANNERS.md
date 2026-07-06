# Code Quality Scanners

This document describes the automated code quality scanning tools available in LaborForge for detecting common issues, ensuring consistency, and preparing for architectural improvements like GraphQL.

## Overview

The scanning tools are located in `modules/analysis/` and can be run via the launcher menu (Advanced Tools > AI Slop Detection) or programmatically.

## Scanner Categories

### 1. AI Slop Detector (Original)

**Purpose:** Detect patterns common in AI-generated code that indicate low-quality or duplicated work.

**Detects:**
- Duplicate function definitions across files
- Copy-paste code blocks
- Unused imports
- Dead functions (never called)
- Empty exception handlers (`except: pass`)
- Overly broad try/except blocks
- Redundant comments that restate obvious code
- Inconsistent naming conventions (camelCase vs snake_case)

**Usage:**
```python
from modules.analysis.slop_detector import SlopDetector

detector = SlopDetector(project_root)
report = detector.analyze_all()
print(report.to_markdown())
```

---

### 2. N+1 Query Detector

**Purpose:** Find database query patterns that would cause performance issues, especially critical for GraphQL implementations where nested resolvers can trigger cascading queries.

**Detects:**

#### Loop Queries
Database queries executed inside loops, causing N additional queries for N items:
```python
# BAD: N+1 pattern
for agent in agents:
    memories = db.query(Memory).filter(Memory.agent_id == agent.id).all()  # Query per agent!

# GOOD: Eager loading
agents = db.query(Agent).options(selectinload(Agent.memories)).all()
```

#### Missing Relationship Loading
ORM queries that access relationships without explicit loading, triggering lazy loads:
```python
# BAD: Lazy loading in loop
agents = db.query(Agent).all()
for agent in agents:
    print(agent.ecosystem.name)  # Lazy load per agent!

# GOOD: Eager load relationships
agents = db.query(Agent).options(joinedload(Agent.ecosystem)).all()
```

#### Sequential Related Queries
Multiple queries that could be combined or batched:
```python
# BAD: Sequential queries
agent = db.query(Agent).filter_by(id=agent_id).first()
memories = db.query(Memory).filter_by(agent_id=agent_id).all()
conversations = db.query(Conversation).filter_by(agent_id=agent_id).all()

# GOOD: Single query with joins or batch loading
```

**Severity Levels:**
- **Critical:** Query inside a loop body
- **High:** Relationship access without eager loading in endpoint
- **Medium:** Multiple sequential queries for same entity

**GraphQL Impact:** Each N+1 pattern becomes exponentially worse with nested GraphQL queries. A single query like `agents { memories { conversation { messages } } }` could trigger thousands of database queries without proper data loader patterns.

---

### 3. Multi-tenancy Leak Detector

**Purpose:** Find potential data isolation issues in a multi-tenant system where ecosystems must be strictly separated.

**Detects:**

#### Missing Ecosystem Filters
Database queries that don't filter by ecosystem_id when accessing tenant-scoped data:
```python
# BAD: No ecosystem filter - leaks data across tenants!
agents = db.query(Agent).filter_by(name=name).all()

# GOOD: Ecosystem-scoped query
agents = db.query(Agent).filter_by(name=name, ecosystem_id=ecosystem_id).all()
```

#### Hardcoded Ecosystem IDs
Magic numbers that bypass proper ecosystem resolution:
```python
# BAD: Hardcoded ecosystem (found in capabilities.py, file_storage.py)
async def get_current_ecosystem_id() -> int:
    return 1  # Always returns admin ecosystem!

# GOOD: Proper ecosystem resolution from request context
ecosystem_id = get_ecosystem_id_from_header(request)
```

#### Cross-Ecosystem Access Without Checks
Accessing resources from a different ecosystem without explicit authorization:
```python
# BAD: No cross-ecosystem check
other_agent = db.query(Agent).filter_by(id=other_agent_id).first()

# GOOD: Verify ecosystem access
other_agent = db.query(Agent).filter_by(id=other_agent_id).first()
if other_agent.ecosystem_id != current_ecosystem_id:
    raise HTTPException(403, "Cannot access resources from other ecosystems")
```

#### Admin Ecosystem Assumptions
Code that assumes ecosystem_id=1 has special privileges without explicit checks:
```python
# BAD: Implicit admin assumption
if ecosystem_id == 1:
    # Do admin things without proper RBAC

# GOOD: Explicit role/permission check
if user.is_superuser or has_permission(user, "admin:access"):
    # Do admin things
```

**Tenant-Scoped Models:**
The following models MUST always include ecosystem_id filters:
- Agent
- Conversation
- Memory/AgentMemory
- Content
- FileRecord
- MCPServerInstance (when ecosystem_id is not NULL)
- Task
- Summary
- RLHFSignal

**Exceptions:**
- System-wide models (User, Ecosystem, ProviderConfig)
- Explicit cross-ecosystem queries with proper authorization
- Admin ecosystem cascade patterns (documented system agents)

---

### 4. API Consistency Scanner

**Purpose:** Ensure API endpoints follow consistent patterns, making the codebase easier to maintain and migrate to GraphQL.

**Detects:**

#### Missing Response Models
Endpoints without explicit `response_model` declarations:
```python
# BAD: No response model - returns raw dict or ORM object
@router.get("/agents")
async def list_agents(db: Session = Depends(get_db)):
    return db.query(Agent).all()  # Returns ORM objects!

# GOOD: Explicit response model
@router.get("/agents", response_model=List[AgentResponse])
async def list_agents(db: Session = Depends(get_db)):
    return db.query(Agent).all()  # Pydantic validates/serializes
```

#### Missing Pagination
List endpoints that return unbounded results:
```python
# BAD: No pagination - could return millions of rows
@router.get("/memories", response_model=List[MemoryResponse])
async def list_memories():
    return db.query(Memory).all()

# GOOD: Paginated response
@router.get("/memories", response_model=PaginatedResponse[MemoryResponse])
async def list_memories(skip: int = 0, limit: int = Query(default=50, le=100)):
    return db.query(Memory).offset(skip).limit(limit).all()
```

#### Inconsistent Response Envelopes
Mixed patterns of response wrapping:
```python
# Inconsistent: Some endpoints wrap, some don't
return {"data": agents, "count": len(agents)}  # Wrapped
return agents  # Direct
return {"agents": agents}  # Different key
return {"items": agents, "total": count}  # Yet another pattern

# GOOD: Consistent envelope pattern
return {"data": agents, "meta": {"total": count, "page": page}}
```

#### ORM Objects in Responses
Returning SQLAlchemy models directly (serialization issues, data leakage):
```python
# BAD: Returns ORM object with all attributes including internal ones
return db.query(Agent).first()

# GOOD: Explicit DTO/Response model
agent = db.query(Agent).first()
return AgentResponse.from_orm(agent)
```

#### Inconsistent Error Formats
Different error response structures:
```python
# Inconsistent error formats
raise HTTPException(400, "Bad request")
raise HTTPException(400, {"error": "Bad request"})
raise HTTPException(400, {"message": "Bad request", "code": "INVALID"})

# GOOD: Consistent error format (use exception handlers)
raise AppError(code="INVALID_INPUT", message="Bad request", status_code=400)
```

**GraphQL Migration Notes:**
- Endpoints with response_model are easier to convert to GraphQL types
- Paginated endpoints map directly to Connection types
- Consistent envelopes simplify resolver patterns
- ORM-free responses prevent N+1 issues in resolvers

---

## Running Scanners

### Via Launcher

```bash
python installer/launcher.py
# Select: Advanced Tools > AI Slop Detection
# Choose scope: Quick (modules/api) / Backend (modules/) / Full
```

### Programmatically

```python
from modules.analysis.slop_detector import SlopDetector
from modules.analysis.query_analyzer import N1QueryDetector
from modules.analysis.tenancy_analyzer import MultiTenancyLeakDetector
from modules.analysis.api_analyzer import APIConsistencyScanner

# Run all scanners
detector = SlopDetector(project_root)
slop_report = detector.analyze_all()

n1_detector = N1QueryDetector(project_root)
n1_report = n1_detector.analyze()

tenancy_detector = MultiTenancyLeakDetector(project_root)
tenancy_report = tenancy_detector.analyze()

api_scanner = APIConsistencyScanner(project_root)
api_report = api_scanner.analyze()
```

### CI Integration

Add to pre-commit or CI pipeline:
```yaml
- name: Code Quality Scan
  run: |
    python -m modules.analysis.run_all_scanners --fail-on-critical
```

---

## Severity Levels

| Level | Description | CI Behavior |
|-------|-------------|-------------|
| Critical | Security issue or guaranteed runtime error | Fail build |
| High | Likely bug or significant performance issue | Fail build |
| Medium | Code smell or potential issue | Warning |
| Low | Style/consistency issue | Info only |

---

## Configuration

Scanners can be configured via `config/code_quality.yaml`:

```yaml
scanners:
  n1_query:
    enabled: true
    ignore_patterns:
      - "tests/*"
      - "alembic/*"
    max_loop_query_threshold: 0  # 0 = fail on any

  multi_tenancy:
    enabled: true
    tenant_scoped_models:
      - Agent
      - Conversation
      - Memory
      - Content
    ignore_files:
      - "modules/api/auth.py"  # Has intentional cross-ecosystem access

  api_consistency:
    enabled: true
    require_response_model: true
    require_pagination_over: 20  # Require pagination if >20 items typical
    allowed_envelope_patterns:
      - '{"data": ...}'
      - '{"items": ..., "total": ...}'
```

---

## Adding New Scanners

To add a new scanner:

1. Create a new analyzer in `modules/analysis/`
2. Define dataclasses for issues found
3. Implement the `analyze()` method returning a report
4. Add to `run_all_scanners.py`
5. Document in this file

Template:
```python
@dataclass
class MyIssue:
    file: str
    line: int
    description: str
    severity: str

@dataclass
class MyReport:
    issues: List[MyIssue]

    def to_markdown(self) -> str:
        ...

class MyScanner:
    def __init__(self, root_path: Path):
        self.root_path = root_path

    def analyze(self) -> MyReport:
        issues = []
        # ... detection logic
        return MyReport(issues=issues)
```
