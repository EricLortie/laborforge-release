# LaborForge Structured Output - Feature Hardening Roadmap

**Version**: 1.0  
**Date**: 2025-10-15  
**Status**: Planning  
**Based on**: Technical review feedback

---

## EXECUTIVE SUMMARY

**Current State**: Working MVP (v0.10.2) with basic structured output capability  
**Goal**: Production-grade system ready for scale, multi-provider support, and future artifact types  
**Timeline**: 4 phases over ~8-12 weeks  
**Priority**: Phase 1 (Critical) → Phase 2 (High) → Phase 3 (Medium) → Phase 4 (Low)

---

## STRENGTHS TO PRESERVE

✅ **Progressive Enhancement**: Opt-in flag, backward compatible  
✅ **Clear Data Flow**: Prompt → LangGraph → DB → React  
✅ **Frontend Patterns**: Single `ArtifactRenderer` with typed specializations  
✅ **Graceful Degradation**: Fallbacks at every layer  

---

## PHASE 1: CRITICAL FOUNDATION (Weeks 1-3)

**Goal**: Schema governance, provider robustness, database hardening  
**Risk Level**: HIGH - These issues block production readiness  
**Effort**: ~40 hours

### 1.1 Schema Versioning & Governance

**Problem**: Single schema shape without evolution strategy; stored messages will break on schema changes.

**Tasks**:

- [ ] **Add versioning fields to schemas** (4h)
  - `AgentResponse.schema_version: "1.0"`
  - `Artifact.version: "1.0"`
  - Update all Pydantic models in `modules/conversations/response_schemas.py`
  
- [ ] **Create artifact registry** (6h)
  - New file: `modules/conversations/artifact_registry.py`
  - Dict mapping `{display_type}:{version}` → Pydantic model
  - `load_artifact()` function with validation
  - `load_agent_response()` wrapper
  
- [ ] **Implement version migration system** (8h)
  - `ArtifactMigrator` class
  - Up-convert logic (e.g., `1.0 → 1.1`)
  - Frontend adapter layer for old messages
  - Unit tests for migration paths

**Acceptance Criteria**:
- ✅ All artifacts have `version` field
- ✅ Registry validates by `display_type:version` key
- ✅ Old v1.0 messages render correctly
- ✅ New v1.1 schema can be added without breaking existing data

**Files Modified**:
```
+ modules/conversations/artifact_registry.py
+ modules/conversations/artifact_migrations.py
~ modules/conversations/response_schemas.py
~ modules/conversations/message_converter.py
+ tests/unit/test_artifact_versioning.py
```

**Code Example**:
```python
# modules/conversations/artifact_registry.py
from typing import Dict, Type, Union
from pydantic import BaseModel, ValidationError

ARTIFACT_REGISTRY: Dict[str, Dict[str, Type[BaseModel]]] = {
    "table": {"1.0": TableArtifactV1},
    "code": {"1.0": CodeArtifactV1},
    # Future: "table": {"1.1": TableArtifactV1_1}
}

def load_artifact(payload: dict) -> BaseModel:
    """Load and validate artifact by type and version."""
    display_type = payload.get("display_type")
    version = payload.get("version", "1.0")
    
    try:
        model_class = ARTIFACT_REGISTRY[display_type][version]
    except KeyError:
        raise ValueError(f"ARTIFACT_UNSUPPORTED:{display_type}:{version}")
    
    return model_class.model_validate(payload)
```

---

### 1.2 Provider-Specific Structured Output

**Problem**: "JSON mode" varies wildly; Ollama/HF models often produce malformed JSON.

**Tasks**:

- [ ] **Implement provider capability detection** (4h)
  - Add `supports_function_calling` to provider configs
  - Check in `modules/providers/registry.py`
  
- [ ] **Create provider wrappers** (10h)
  - `ToolCallingWrapper` for OpenAI/Anthropic/Google
  - `JsonConstrainedWrapper` for Ollama/HF
  - JSON repair library integration (e.g., `json-repair`)
  
- [ ] **Add strict post-validator** (4h)
  - Validate parsed JSON against schema
  - Emit error codes: `STRUCTURE_INVALID`, `PROVIDER_PARSE_FAIL`
  - Trigger plain-text fallback on validation failure
  
- [ ] **Update `get_structured_llm()`** (3h)
  - Route to appropriate wrapper based on provider
  - Add logging for provider/method used

**Acceptance Criteria**:
- ✅ OpenAI uses function calling (not JSON mode)
- ✅ Anthropic uses function calling
- ✅ Ollama uses JSON mode with repair
- ✅ Parse success rate ≥ 95% across all providers
- ✅ Failures fall back to plain text gracefully

**Files Modified**:
```
+ modules/providers/structured_wrappers.py
~ modules/providers/structured_output.py
~ config/provider_configs.yaml (add supports_function_calling)
+ tests/unit/test_provider_structured_output.py
```

**Code Example**:
```python
# modules/providers/structured_wrappers.py
def with_structured_output(llm, schema, provider_name):
    """Wrap LLM with appropriate structured output method."""
    if supports_function_calling(provider_name):
        # Native function calling (best reliability)
        return ToolCallingWrapper(
            llm, 
            function="agent_response", 
            schema=schema
        )
    else:
        # JSON mode with repair (fallback)
        return JsonConstrainedWrapper(
            llm, 
            schema=schema, 
            repair=True,
            fallback_to_plain=True
        )
```

---

### 1.3 Database Hardening

**Problem**: No size limits, no GIN indexes, potential for bloat and slow queries.

**Tasks**:

- [ ] **Create migration for constraints** (2h)
  - Add `schema_version` column
  - Add `artifacts_bytes` computed column
  - Add CHECK constraint (4MB limit)
  
- [ ] **Add indexes** (2h)
  - GIN index on `artifacts` JSONB
  - Index on `response_type`
  - Index on `schema_version`
  
- [ ] **Add artifact_manifest table** (4h)
  - Table: `artifact_manifests` (message_id, artifact_id, display_type, title, priority)
  - Foreign key to `messages`
  - Index on `display_type` for analytics

**Acceptance Criteria**:
- ✅ Artifacts limited to 4MB per message
- ✅ GIN index improves JSONB query speed by 10x+
- ✅ Manifest table enables fast "show all tables" queries
- ✅ Migration runs successfully on existing data

**Files Modified**:
```
+ alembic/versions/XXXX_add_artifact_constraints.py
+ alembic/versions/YYYY_add_artifact_manifest_table.py
~ modules/models.py
+ tests/integration/test_artifact_constraints.py
```

**SQL Example**:
```sql
-- Migration: Add constraints and indexes
ALTER TABLE messages
  ADD COLUMN schema_version VARCHAR,
  ADD COLUMN artifacts_bytes INTEGER GENERATED ALWAYS AS
    (octet_length(coalesce(artifacts::text,''))) STORED;

-- Enforce 4MB limit
ALTER TABLE messages ADD CONSTRAINT chk_artifacts_size
  CHECK (artifacts_bytes <= 4*1024*1024);

-- Performance indexes
CREATE INDEX ix_messages_artifacts_gin ON messages USING GIN (artifacts);
CREATE INDEX ix_messages_schema_version ON messages(schema_version);

-- Manifest table for fast queries
CREATE TABLE artifact_manifests (
  id SERIAL PRIMARY KEY,
  message_id INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
  artifact_id VARCHAR NOT NULL,
  display_type VARCHAR NOT NULL,
  title VARCHAR,
  priority INTEGER DEFAULT 1,
  created_at TIMESTAMP DEFAULT NOW()
);
CREATE INDEX ix_artifact_manifests_display_type ON artifact_manifests(display_type);
CREATE INDEX ix_artifact_manifests_message_id ON artifact_manifests(message_id);
```

---

### 1.4 Error Taxonomy & Observability

**Problem**: Generic fallbacks without clear error tracking; can't debug production issues.

**Tasks**:

- [ ] **Define error taxonomy** (2h)
  - Enum: `StructuredOutputError`
  - Types: `STRUCTURE_INVALID`, `ARTIFACT_UNSUPPORTED`, `ARTIFACT_TOO_LARGE`, `SANITIZATION_REJECTED`, `PROVIDER_PARSE_FAIL`
  
- [ ] **Add structured logging** (4h)
  - Log schema validation failures with error code
  - Include: `conversation_id`, `agent_id`, `model`, `provider`, `token_usage`, `artifact_count`
  - Per-artifact: `artifact_id`, `display_type`, `size_bytes`
  
- [ ] **Create metrics endpoints** (4h)
  - `/api/metrics/structured-output` endpoint
  - Aggregate: parse success rate, avg artifact size, render time
  - Group by: provider, model, display_type

**Acceptance Criteria**:
- ✅ Every error has a specific error code
- ✅ All structured output attempts logged
- ✅ Metrics dashboard shows parse success rate per provider
- ✅ Can query "all PROVIDER_PARSE_FAIL errors" in last 24h

**Files Modified**:
```
+ modules/conversations/structured_errors.py
~ modules/conversations/message_converter.py (add error codes)
~ modules/providers/structured_output.py (add logging)
+ modules/api/metrics.py (new endpoint)
+ tests/unit/test_error_taxonomy.py
```

**Code Example**:
```python
# modules/conversations/structured_errors.py
from enum import Enum

class StructuredOutputError(Enum):
    STRUCTURE_INVALID = "structure_invalid"
    ARTIFACT_UNSUPPORTED = "artifact_unsupported"
    ARTIFACT_TOO_LARGE = "artifact_too_large"
    SANITIZATION_REJECTED = "sanitization_rejected"
    PROVIDER_PARSE_FAIL = "provider_parse_fail"

# Usage in message_converter.py
try:
    response = AgentResponse.model_validate(raw_json)
except ValidationError as e:
    logger.error(
        "Structured output validation failed",
        extra={
            "error_code": StructuredOutputError.STRUCTURE_INVALID.value,
            "conversation_id": conversation_id,
            "agent_id": agent.id,
            "provider": agent.provider,
            "model": agent.model,
            "validation_errors": e.errors()
        }
    )
    # Fallback to plain text
```

---

## PHASE 2: PERFORMANCE & SCALE (Weeks 4-6)

**Goal**: Handle large datasets, optimize prompts, prevent UI stalls  
**Risk Level**: MEDIUM - Affects UX but doesn't block launch  
**Effort**: ~35 hours

### 2.1 Prompt Budget Management

**Problem**: 8k token prompts blow context on small models; degrade quality.

**Tasks**:

- [ ] **Create prompt budget manager** (6h)
  - Class: `PromptBudgetManager`
  - Hard caps per section: system (1k), ecosystem (800), agent (1k), memory (500), tools (3k), format (1.5k)
  - Token counting per provider (tiktoken, etc.)
  
- [ ] **Implement tool summarization** (6h)
  - Collapse tool docs to relevant tools only
  - "N more tools hidden — ask to list all"
  - Semantic relevance scoring based on conversation
  
- [ ] **Add prompt caching** (4h)
  - Cache compiled sections by `(ecosystem_id, agent_id, toolset_hash)`
  - Rebuild only on change
  - Redis or in-memory LRU cache

**Acceptance Criteria**:
- ✅ Prompts never exceed model context window
- ✅ Average prompt size reduced by 30-40%
- ✅ Tool listing shows top 10, hides rest
- ✅ Cache hit rate > 80% for active agents

**Files Modified**:
```
+ modules/conversations/prompt_budget.py
~ modules/conversations/graph_factory.py (integrate budget manager)
+ modules/caching/prompt_cache.py
~ modules/conversations/prompt_templates.py (add summarization)
+ tests/unit/test_prompt_budget.py
```

---

### 2.2 Table Pagination & Virtualization

**Problem**: Large tables (1000+ rows) stall browser rendering.

**Tasks**:

- [ ] **Add pagination to TableArtifact schema** (3h)
  - Fields: `page`, `page_size`, `total_rows`, `has_more`
  - Backend: paginate rows before sending
  
- [ ] **Implement server-side pagination endpoint** (4h)
  - `/api/artifacts/{artifact_id}/page/{page_num}`
  - Return paginated rows
  
- [ ] **Add virtualization to TableArtifact component** (6h)
  - Install `react-window` or `react-virtual`
  - Render only visible rows
  - Infinite scroll for large datasets
  
- [ ] **Add row action framework** (4h)
  - Schema: `row_actions: [{label, action, icon}]`
  - Backend handler for authorized actions
  - Frontend: buttons per row

**Acceptance Criteria**:
- ✅ Tables with 200+ rows paginated automatically
- ✅ 10,000 row tables render in <500ms
- ✅ Row actions (view, edit, delete) functional
- ✅ Scrolling 1000 rows is smooth (60fps)

**Files Modified**:
```
~ modules/conversations/response_schemas.py (add pagination fields)
+ modules/api/artifacts.py (pagination endpoint)
~ frontend/src/components/artifacts/TableArtifact.tsx (virtualization)
+ frontend/package.json (add react-window)
```

---

### 2.3 Security Hardening

**Problem**: Artifacts can contain malicious links, HTML, or leaked secrets.

**Tasks**:

- [ ] **Implement render-time policies** (4h)
  - Sanitize all strings (DOMPurify already used)
  - Convert links to signed, tenancy-scoped URLs
  - Add URL validation (no data: URIs)
  
- [ ] **Add secret scrubbing for tool_output** (4h)
  - Regex patterns for API keys, passwords, tokens
  - Scrub stderr/stdout before storing
  - Mask common patterns (e.g., `sk-...`, `Bearer ...`)
  
- [ ] **Add content security policy** (2h)
  - CSP headers for artifact rendering
  - No inline scripts in artifacts
  - Sandbox iframes if needed

**Acceptance Criteria**:
- ✅ All URLs in artifacts are signed and validated
- ✅ Tool output never contains plaintext secrets
- ✅ XSS attempts in artifacts blocked
- ✅ Security scan passes on artifact renderer

**Files Modified**:
```
+ modules/security/artifact_sanitizer.py
~ modules/conversations/message_converter.py (scrub tool output)
~ frontend/src/components/artifacts/ArtifactRenderer.tsx (signed URLs)
+ tests/security/test_artifact_sanitization.py
```

---

## PHASE 3: ADVANCED FEATURES (Weeks 7-9)

**Goal**: Streaming artifacts, better UX, accessibility  
**Risk Level**: LOW - Nice-to-have enhancements  
**Effort**: ~30 hours

### 3.1 Streaming Artifacts (Progressive Render)

**Problem**: Users see spinner while waiting for complete JSON; poor UX for slow operations.

**Tasks**:

- [ ] **Design streaming protocol** (4h)
  - Message types: `artifact_shell`, `artifact_patch`, `artifact_ready`
  - Use JSON Patch (RFC 6902) for incremental updates
  
- [ ] **Implement backend streaming** (8h)
  - Stream markdown message first
  - Stream artifact shells with `status: "loading"`
  - Stream data patches as they arrive
  - Final `status: "ready"` message
  
- [ ] **Build frontend streaming handler** (8h)
  - Artifact store keyed by `artifact_id`
  - Apply JSON Patch operations incrementally
  - Optimistic rendering with skeletons
  - Progress indicators

**Acceptance Criteria**:
- ✅ Users see message text immediately
- ✅ Artifact shells render with loading skeletons
- ✅ Tables populate row-by-row (smooth UX)
- ✅ Works with WebSocket and SSE

**Files Modified**:
```
+ modules/streaming/artifact_streamer.py
~ modules/api/conversations.py (streaming endpoint)
+ frontend/src/services/artifactStreamingService.ts
~ frontend/src/components/artifacts/ArtifactRenderer.tsx (streaming mode)
```

**Protocol Example**:
```javascript
// Message 1: Text stream
{"type": "message_stream", "delta": "I found **42 tools**..."}

// Message 2: Artifact shell
{"type": "artifact_shell", "artifact": {
  "artifact_id": "tools-1",
  "display_type": "table",
  "title": "Available Tools",
  "status": "loading"
}}

// Message 3-N: Data patches
{"type": "artifact_patch", "artifact_id": "tools-1", 
 "op": "add", "path": "/data/rows/-", "value": ["get_weather", "API", "Fetch weather"]}

// Final: Ready
{"type": "artifact_ready", "artifact_id": "tools-1"}
```

---

### 3.2 Accessibility & i18n

**Problem**: Structured UI must be accessible; titles/descriptions need localization.

**Tasks**:

- [ ] **Add ARIA attributes** (4h)
  - Tables: `role="table"`, `aria-sort`, `aria-label`
  - Sortable headers: `aria-sort="ascending|descending"`
  - Filter inputs: `aria-label="Filter table"`
  
- [ ] **Implement keyboard navigation** (4h)
  - Tab through table rows
  - Enter to sort columns
  - Arrow keys for row navigation
  
- [ ] **Add i18n for artifact metadata** (3h)
  - Localize titles, descriptions, labels
  - Keep data language as-is (user content)
  - Use `react-i18next` for strings

**Acceptance Criteria**:
- ✅ Screen reader announces "sortable table with 42 rows"
- ✅ Can navigate entire table with keyboard
- ✅ Artifact titles localized to user language
- ✅ WCAG 2.1 AA compliance

**Files Modified**:
```
~ frontend/src/components/artifacts/TableArtifact.tsx (ARIA)
~ frontend/src/components/artifacts/ArtifactRenderer.tsx (i18n)
+ frontend/src/i18n/artifacts.json
+ tests/accessibility/test_artifact_a11y.spec.ts
```

---

### 3.3 Frontend Guardrails

**Problem**: No limits on artifacts per message; heavy components block render.

**Tasks**:

- [ ] **Enforce artifact limits** (2h)
  - Max 5 artifacts per message (backend + frontend)
  - Warning in logs if exceeded
  
- [ ] **Implement lazy loading** (3h)
  - Wrap heavy components in `React.lazy()`
  - Suspense boundaries with loading states
  
- [ ] **Add performance monitoring** (3h)
  - Measure artifact render time
  - Log slow renders (>1s) with artifact details
  - Frontend metrics endpoint

**Acceptance Criteria**:
- ✅ Messages with 6+ artifacts rejected
- ✅ Chart components lazy load on scroll
- ✅ Slow renders logged with artifact_id
- ✅ 90% of artifacts render in <100ms

**Files Modified**:
```
~ frontend/src/components/artifacts/ArtifactRenderer.tsx (limits, lazy)
+ frontend/src/utils/performanceMonitor.ts
~ backend/modules/conversations/message_converter.py (artifact count limit)
```

---

## PHASE 4: TESTING & POLISH (Weeks 10-12)

**Goal**: Comprehensive testing, cross-provider validation, documentation  
**Risk Level**: CRITICAL - Ensures reliability  
**Effort**: ~25 hours

### 4.1 Golden JSON Test Suite

**Tasks**:

- [ ] **Create golden JSON files** (6h)
  - One per artifact type with valid structure
  - Invalid variants (missing fields, wrong types)
  - Edge cases (empty tables, huge arrays)
  
- [ ] **Build validation test suite** (4h)
  - Load golden files
  - Assert schema validation passes/fails correctly
  - Test fallback paths

**Files Created**:
```
+ tests/fixtures/artifacts/table_valid.json
+ tests/fixtures/artifacts/table_invalid.json
+ tests/unit/test_artifact_golden_files.py
```

---

### 4.2 Cross-Provider Eval Matrix

**Tasks**:

- [ ] **Build eval harness** (6h)
  - Same prompt across OpenAI, Anthropic, Ollama, HF
  - Measure parse success rate
  - Record token usage, latency
  
- [ ] **Set SLO targets** (2h)
  - Parse success ≥ 99% for production providers
  - Latency p95 < 5s
  - Token efficiency variance < 20%
  
- [ ] **Run weekly evals** (ongoing)
  - CI job runs evals on PR merge
  - Alert if SLO breached

**Files Created**:
```
+ tests/evals/cross_provider_eval.py
+ tests/evals/fixtures/eval_prompts.yaml
+ .github/workflows/structured-output-evals.yml
```

---

### 4.3 Load Testing

**Tasks**:

- [ ] **Write load test scripts** (4h)
  - 1000 concurrent users
  - 100-row tables per message
  - Measure: DB write time, DB read time, frontend render
  
- [ ] **Identify bottlenecks** (3h)
  - Profile database queries
  - Check JSONB index usage
  - Frontend render profiling

**Acceptance Criteria**:
- ✅ 1000 messages/sec sustained throughput
- ✅ p95 latency < 500ms end-to-end
- ✅ No DB connection exhaustion
- ✅ Frontend remains responsive

**Files Created**:
```
+ tests/load/locustfile.py
+ tests/load/README.md
```

---

## ROLLOUT PLAN (PRAGMATIC)

### Stage 1: Foundation (Week 3 checkpoint)
- ✅ Schema versioning live
- ✅ Provider wrappers functional
- ✅ DB constraints deployed
- **Validate**: Run smoke tests across 2 providers

### Stage 2: Performance (Week 6 checkpoint)
- ✅ Prompt budgets enforced
- ✅ Table pagination working
- ✅ Security hardening complete
- **Validate**: Load test with 100 concurrent users

### Stage 3: Advanced (Week 9 checkpoint)
- ✅ Streaming artifacts beta
- ✅ Accessibility audit passed
- ✅ Frontend guardrails active
- **Validate**: User acceptance testing

### Stage 4: Production (Week 12 checkpoint)
- ✅ All tests passing
- ✅ Cross-provider evals green
- ✅ Documentation complete
- **Go-Live**: Enable for 10% of users, monitor, scale to 100%

---

## SUCCESS METRICS

### Reliability
- Parse success rate: ≥ 99% (target: 99.5%)
- Fallback rate: < 1%
- Zero data corruption incidents

### Performance
- Prompt assembly: < 50ms
- Artifact render: p95 < 100ms
- Page load impact: < 200ms added

### User Experience
- Time-to-first-artifact: < 2s
- Large table render: < 500ms
- Accessibility score: 100% WCAG AA

### Scalability
- 10,000 messages/day with artifacts
- 1,000 concurrent users
- 4MB artifact limit never breached

---

## RISK MITIGATION

| Risk | Mitigation | Owner |
|------|-----------|-------|
| Provider parse failures spike | Aggressive fallback + alerts; require 95% SLO | Backend |
| Artifact schema breaks old messages | Version migration + backward compat tests | Backend |
| Large tables crash browser | Hard limits + pagination + virtualization | Frontend |
| Prompt bloat breaks small models | Budget manager + tool summarization | Backend |
| Security vulnerabilities | Sanitization + CSP + security tests | Full-stack |

---

## DEPENDENCIES & PREREQUISITES

### External Libraries
- `json-repair` (Python) - JSON fixing for malformed responses
- `react-window` or `react-virtual` (JS) - Table virtualization
- `jsonpatch` (Python) - Streaming artifact patches
- `tiktoken` (Python) - Token counting for OpenAI models

### Infrastructure
- Redis or in-memory cache for prompt caching
- Metrics/logging pipeline (e.g., DataDog, Grafana)
- Load testing environment

### Team Skills
- Pydantic schema design
- LangChain streaming patterns
- React performance optimization
- Database indexing strategies

---

## OPEN QUESTIONS & DECISIONS NEEDED

1. **Streaming Protocol**: WebSocket or SSE for artifact streaming?
   - **Recommendation**: WebSocket (already used for voice, consistent pattern)

2. **Artifact Size Limit**: 4MB per message or per artifact?
   - **Recommendation**: 4MB per message, 1MB per artifact (prevents one huge artifact)

3. **Chart Library**: Chart.js, Recharts, or D3?
   - **Recommendation**: Recharts (React-native, simpler than D3)

4. **Token Counting**: Per-provider libraries or universal approximation?
   - **Recommendation**: Per-provider (tiktoken for OpenAI, accurate), fallback to char count / 4

5. **Caching Strategy**: Redis (distributed) or in-memory (simple)?
   - **Recommendation**: Start with in-memory LRU, migrate to Redis if multiple API instances

---

## CHANGELOG INTEGRATION

After each phase, update `CHANGELOG.md`:

```markdown
## [0.11.0] - Phase 1 Complete - Structured Output Foundation Hardening
### Added
- Schema versioning system with artifact registry
- Provider-specific structured output wrappers (function calling vs JSON mode)
- Database constraints (4MB limit, GIN indexes)
- Error taxonomy and structured logging

## [0.12.0] - Phase 2 Complete - Performance & Scale
### Added
- Prompt budget management system
- Table pagination and virtualization
- Security hardening (sanitization, secret scrubbing)

## [0.13.0] - Phase 3 Complete - Advanced Features
### Added
- Streaming artifacts with progressive rendering
- Accessibility (ARIA, keyboard nav)
- Frontend guardrails (limits, lazy loading)

## [0.14.0] - Phase 4 Complete - Production Ready
### Added
- Comprehensive test suite (golden files, cross-provider evals)
- Load testing and performance benchmarks
- Complete documentation
```

---

## GET IT WORKING NOW - Priority Checklist

**If you only have 1 week, do these in order:**

1. ✅ **Schema versioning** (Day 1)
   - Add `version` fields
   - Create basic registry
   - Test with one artifact type

2. ✅ **Provider wrappers** (Day 2-3)
   - Function calling for OpenAI/Anthropic
   - JSON mode with repair for Ollama
   - Test both paths

3. ✅ **Database constraints** (Day 3)
   - 4MB limit
   - GIN index
   - Deploy migration

4. ✅ **Error logging** (Day 4)
   - Error codes enum
   - Structured logs
   - Basic metrics

5. ✅ **Security** (Day 4-5)
   - DOMPurify for all strings
   - Basic secret scrubbing
   - URL validation

6. ✅ **Smoke tests** (Day 5)
   - OpenAI + Ollama
   - 2-3 artifact types
   - Validate parse rates

**After 1 week**: You have a solid foundation. Continue with Phase 2+ at comfortable pace.

---

## REFERENCES

- [Technical Specification](./TECHNICAL_SPECIFICATION.md)
- [Phase 1 Implementation Guide](./PHASE_1_IMPLEMENTATION_GUIDE.md)
- [Phase 2 Database Guide](./PHASE_2_DATABASE_GUIDE.md)
- [Pydantic Discriminated Unions](https://docs.pydantic.dev/latest/concepts/unions/#discriminated-unions)
- [LangChain Streaming](https://python.langchain.com/docs/expression_language/streaming)
- [React Window](https://github.com/bvaughn/react-window)
- [JSON Patch RFC 6902](https://datatracker.ietf.org/doc/html/rfc6902)

---

**END OF ROADMAP**

*Next Steps: Review with team → Estimate effort → Assign owners → Begin Phase 1*


