# Summary Tools MCP Migration - Structured Development Plan

**Status**: Planning  
**Created**: 2025-01-16  
**Complexity**: High (5/8)  
**Estimated Duration**: 3-5 days

---

## Overview

Migrate summary tools from Python-based tools to MCP tools served through the Admin MCP Server. This plan breaks down the work into structured phases with clear dependencies, testing checkpoints, and risk mitigation.

---

## Development Phases

### Phase 1: Foundation - Internal API Endpoints
**Duration**: 1-1.5 days  
**Complexity**: High (5/8)  
**Dependencies**: None  
**Risk Level**: Medium-High

#### Objectives
- Create JWT-authenticated internal API endpoints
- Implement all 4 summary operations (create, get, list, feedback)
- Establish testing infrastructure

#### Tasks

**1.1 Create Internal API Module** (2-3 hours)
- [ ] Create `modules/api/internal_summaries.py`
- [ ] Set up FastAPI router with prefix `/api/internal/summaries`
- [ ] Import dependencies:
  - `verify_internal_jwt` from `modules.api.internal_auth`
  - `SessionLocal` from `modules.database`
  - `Summary` model from `modules.models`
  - Standard FastAPI, SQLAlchemy, logging imports

**1.2 Implement Create Summary Endpoint** (2-3 hours)
- [ ] Create `POST /api/internal/summaries/create` endpoint
- [ ] Extract `ecosystem_id` from JWT claims (fallback to header)
- [ ] Extract `agent_id` from JWT claims (optional)
- [ ] Implement request validation (Pydantic model or manual)
- [ ] Implement JSON parsing for:
  - `key_points` (string/list/JSON array)
  - `tags` (string/list/JSON array)
  - `extended_data` (string/dict/JSON object)
- [ ] Implement create/update logic (check existing, version increment)
- [ ] Add comprehensive error handling
- [ ] Add audit logging (issuer, subject, ecosystem_id)
- [ ] Return consistent JSON response format

**1.3 Implement Get Summary Endpoint** (1 hour)
- [ ] Create `GET /api/internal/summaries/by-subject/{subject_type}/{subject_id}` endpoint
- [ ] Extract `ecosystem_id` from JWT claims
- [ ] Query database for summary
- [ ] Increment view count
- [ ] Return summary data or `{"found": false}`
- [ ] Add error handling

**1.4 Implement List Summaries Endpoint** (1.5-2 hours)
- [ ] Create `GET /api/internal/summaries/list` endpoint
- [ ] Extract `ecosystem_id` from JWT claims
- [ ] Implement query parameter parsing (subject_type, status, category, sentiment, only_stale, limit, offset)
- [ ] Implement stale summary detection logic
- [ ] Implement pagination
- [ ] Return paginated results with metadata
- [ ] Add error handling

**1.5 Implement Feedback Endpoint** (1 hour)
- [ ] Create `POST /api/internal/summaries/{summary_id}/feedback` endpoint
- [ ] Extract `ecosystem_id` from JWT claims
- [ ] Validate feedback value ("helpful" or "unhelpful")
- [ ] Update feedback counts
- [ ] Return updated counts
- [ ] Add error handling

**1.6 Register Router** (15 minutes)
- [ ] Add import to `runtime/api.py`: `from modules.api.internal_summaries import router as internal_summaries_router`
- [ ] Add registration: `app.include_router(internal_summaries_router)`
- [ ] Verify router registration (check startup logs)

**1.7 Unit Tests - Internal API** (2-3 hours)
- [ ] Create test file: `tests/integration/test_internal_summaries.py`
- [ ] Test JWT authentication (valid token)
- [ ] Test JWT authentication (invalid token)
- [ ] Test JWT authentication (expired token)
- [ ] Test ecosystem_id extraction (JWT claims)
- [ ] Test ecosystem_id extraction (header fallback)
- [ ] Test agent_id extraction (optional)
- [ ] Test create endpoint (new summary)
- [ ] Test create endpoint (update existing)
- [ ] Test create endpoint (JSON parsing - key_points)
- [ ] Test create endpoint (JSON parsing - tags)
- [ ] Test create endpoint (JSON parsing - extended_data)
- [ ] Test create endpoint (validation errors)
- [ ] Test get endpoint (found)
- [ ] Test get endpoint (not found)
- [ ] Test get endpoint (view count increment)
- [ ] Test list endpoint (no filters)
- [ ] Test list endpoint (with filters)
- [ ] Test list endpoint (stale detection)
- [ ] Test list endpoint (pagination)
- [ ] Test feedback endpoint (helpful)
- [ ] Test feedback endpoint (unhelpful)
- [ ] Test feedback endpoint (invalid value)
- [ ] Test error handling (database errors)
- [ ] Test error handling (validation errors)

**Phase 1 Checkpoint**
- [ ] All 4 endpoints implemented
- [ ] Router registered and accessible
- [ ] Unit tests passing (aim for 80%+ coverage)
- [ ] Manual API testing with JWT tokens
- [ ] Code review completed

---

### Phase 2: MCP Tools Implementation
**Duration**: 1 day  
**Complexity**: Medium-High (4/8)  
**Dependencies**: Phase 1 complete  
**Risk Level**: Medium

#### Objectives
- Add 4 MCP tools to Admin MCP Server
- Implement JWT extraction from context
- Wire up HTTP client calls to internal API

#### Tasks

**2.1 Study Existing Pattern** (30 minutes)
- [ ] Review `get_system_stats` implementation in `mcp_server/admin_server.py`
- [ ] Document JWT extraction pattern
- [ ] Document HTTP client setup pattern
- [ ] Document error handling pattern

**2.2 Implement Create Summary MCP Tool** (1-1.5 hours)
- [ ] Add `@mcp.tool()` decorated function `create_summary`
- [ ] Define function signature (all parameters from Python tool)
- [ ] Implement JWT extraction from context (copy pattern from `get_system_stats`)
- [ ] Set up `httpx.AsyncClient` with 30s timeout
- [ ] Map function parameters to API request body
- [ ] Make POST request to `/api/internal/summaries/create`
- [ ] Handle HTTP errors (raise_for_status)
- [ ] Return JSON response
- [ ] Add error handling with `ctx.error()`
- [ ] Add info logging

**2.3 Implement Get Summary MCP Tool** (45 minutes)
- [ ] Add `@mcp.tool()` decorated function `get_summary`
- [ ] Define function signature (subject_type, subject_id)
- [ ] Implement JWT extraction
- [ ] Set up HTTP client with 10s timeout
- [ ] Make GET request to `/api/internal/summaries/by-subject/{subject_type}/{subject_id}`
- [ ] Handle errors
- [ ] Return response

**2.4 Implement List Summaries MCP Tool** (1 hour)
- [ ] Add `@mcp.tool()` decorated function `list_summaries`
- [ ] Define function signature (all filter parameters)
- [ ] Implement JWT extraction
- [ ] Set up HTTP client with 10s timeout
- [ ] Map function parameters to query string
- [ ] Make GET request to `/api/internal/summaries/list`
- [ ] Handle errors
- [ ] Return response

**2.5 Implement Feedback MCP Tool** (45 minutes)
- [ ] Add `@mcp.tool()` decorated function `update_summary_feedback`
- [ ] Define function signature (summary_id, feedback)
- [ ] Implement JWT extraction
- [ ] Set up HTTP client with 10s timeout
- [ ] Make POST request to `/api/internal/summaries/{summary_id}/feedback`
- [ ] Handle errors
- [ ] Return response

**2.6 MCP Tool Testing** (2-3 hours)
- [ ] Test tool discovery (tools appear in MCP server)
- [ ] Test JWT extraction from context (valid context)
- [ ] Test JWT extraction from context (missing context)
- [ ] Test HTTP client calls (success case)
- [ ] Test HTTP client calls (timeout)
- [ ] Test HTTP client calls (API error)
- [ ] Test parameter mapping (all 4 tools)
- [ ] Test error handling (all error paths)
- [ ] Test end-to-end (MCP tool → API → database)

**Phase 2 Checkpoint**
- [ ] All 4 MCP tools implemented
- [ ] Tools discoverable via MCP protocol
- [ ] JWT extraction working correctly
- [ ] HTTP client calls successful
- [ ] Error handling comprehensive
- [ ] Integration tests passing

---

### Phase 3: Integration and Compatibility
**Duration**: 0.5-1 day  
**Complexity**: High (6/8)  
**Dependencies**: Phase 1 and 2 complete  
**Risk Level**: High

#### Objectives
- Verify MCP tools work with agents
- Verify workflow compatibility
- Ensure backward compatibility

#### Tasks

**3.1 Agent Integration Testing** (2-3 hours)
- [ ] Test Summarizer agent can discover MCP tools
- [ ] Test Summarizer agent can call `mcp_1_create_summary`
- [ ] Test tool call execution (agent → MCP → API → database)
- [ ] Verify summary created in database
- [ ] Test all 4 tools with Summarizer agent
- [ ] Verify tool results returned to agent correctly

**3.2 Workflow Integration Testing** (2-3 hours)
- [ ] Test document summarization workflow
  - [ ] Verify workflow calls Summarizer agent
  - [ ] Verify agent calls `mcp_1_create_summary`
  - [ ] Verify `extract_summary_data()` parses tool call correctly
  - [ ] Verify summary_id extracted correctly
  - [ ] Verify workflow completes successfully
- [ ] Test conversation summarization workflow
  - [ ] Verify workflow calls Summarizer agent
  - [ ] Verify agent calls `mcp_1_create_summary`
  - [ ] Verify `extract_summary_data()` works
  - [ ] Verify workflow completes successfully

**3.3 Backward Compatibility Testing** (1-2 hours)
- [ ] Verify legacy Python tools still work
- [ ] Test agent can call legacy `create_summary` tool
- [ ] Test `langchain_adapter.py` fallback still works
- [ ] Verify no breaking changes to existing workflows
- [ ] Test both MCP and legacy tools available simultaneously

**3.4 Tool Name Verification** (30 minutes)
- [ ] Verify MCP tools named correctly (`mcp_1_create_summary`, etc.)
- [ ] Verify `extract_summary_data()` looks for `create_summary` (not `mcp_1_create_summary`)
- [ ] Document tool name mapping
- [ ] Test tool name matching in workflows

**Phase 3 Checkpoint**
- [ ] Agents can use MCP tools successfully
- [ ] Workflows work with MCP tools
- [ ] Legacy tools still functional
- [ ] No breaking changes
- [ ] Integration tests passing

---

### Phase 4: Documentation and Deprecation
**Duration**: 0.5 day  
**Complexity**: Low-Medium (3/8)  
**Dependencies**: Phase 3 complete  
**Risk Level**: Low

#### Objectives
- Document deprecation of legacy tools
- Update documentation with MCP migration info
- Provide migration guidance

#### Tasks

**4.1 Add Deprecation Notices** (1 hour)
- [ ] Update module docstring in `modules/tools/summary_tools.py`
  - [ ] Add deprecation warning
  - [ ] Note migration target (MCP)
  - [ ] Note expected removal timeline
- [ ] Update function docstrings (4 functions)
  - [ ] Add deprecation notice at top
  - [ ] Reference MCP tool names
  - [ ] Keep existing documentation
- [ ] Update `register_summary_tools()` function
  - [ ] Add deprecation warning in docstring
  - [ ] Add `logger.warning()` call on registration
  - [ ] Note migration path

**4.2 Update Feature Documentation** (1-2 hours)
- [ ] Update `docs/features/SUMMARY_SYSTEM_IMPLEMENTATION.md` (if exists)
  - [ ] Add "MCP Migration" section
  - [ ] Document new MCP tool names
  - [ ] Note deprecation timeline
  - [ ] Provide migration examples
- [ ] Update `docs/features/mcp-admin-system/` docs
  - [ ] Add summary tools to available tools list
  - [ ] Document tool signatures
  - [ ] Add usage examples
  - [ ] Document JWT requirements

**4.3 Create Migration Guide** (1 hour)
- [ ] Create `docs/development/SUMMARY_TOOLS_MCP_MIGRATION.md`
  - [ ] Document migration rationale
  - [ ] Document tool name mapping (legacy → MCP)
  - [ ] Provide code examples
  - [ ] Document breaking changes (none expected)
  - [ ] Document timeline

**Phase 4 Checkpoint**
- [ ] Deprecation notices in place
- [ ] Documentation updated
- [ ] Migration guide created
- [ ] Code review completed

---

### Phase 5: Validation and Cleanup
**Duration**: 0.5 day  
**Complexity**: Medium (4/8)  
**Dependencies**: All phases complete  
**Risk Level**: Low

#### Objectives
- Comprehensive end-to-end testing
- Performance validation
- Code cleanup and optimization

#### Tasks

**5.1 End-to-End Testing** (2-3 hours)
- [ ] Full workflow test (document upload → RAG → summarization)
- [ ] Full workflow test (conversation → summarization)
- [ ] Test with multiple ecosystems
- [ ] Test with multiple agents
- [ ] Test error scenarios (API down, invalid JWT, etc.)
- [ ] Test concurrent requests
- [ ] Test large payloads (long summaries, many key_points)

**5.2 Performance Testing** (1 hour)
- [ ] Measure API endpoint response times
- [ ] Measure MCP tool execution times
- [ ] Compare with legacy tool performance
- [ ] Identify bottlenecks
- [ ] Optimize if needed

**5.3 Code Review and Cleanup** (1-2 hours)
- [ ] Code review all new files
- [ ] Remove debug logging
- [ ] Optimize database queries
- [ ] Add missing error handling
- [ ] Verify logging consistency
- [ ] Check for code duplication
- [ ] Verify error messages are clear

**5.4 Documentation Review** (30 minutes)
- [ ] Review all documentation for accuracy
- [ ] Verify code examples work
- [ ] Check for broken links
- [ ] Verify migration guide completeness

**Phase 5 Checkpoint**
- [ ] All end-to-end tests passing
- [ ] Performance acceptable
- [ ] Code reviewed and cleaned
- [ ] Documentation complete
- [ ] Ready for merge

---

## Risk Mitigation Strategies

### High-Risk Areas

**1. JWT Authentication Integration**
- **Risk**: JWT extraction must match existing pattern exactly
- **Mitigation**: 
  - Copy exact pattern from `get_system_stats`
  - Unit test JWT extraction separately
  - Integration test with real MCP server

**2. Ecosystem ID Extraction**
- **Risk**: JWT vs header fallback logic could fail
- **Mitigation**:
  - Test both paths (JWT claims and header)
  - Log which path was used
  - Fallback order: JWT claims → header → error

**3. JSON Parsing Edge Cases**
- **Risk**: Complex field types (key_points, tags, extended_data) could fail
- **Mitigation**:
  - Comprehensive unit tests for all input formats
  - Graceful degradation (empty list/dict on parse failure)
  - Clear error messages

**4. Workflow Compatibility**
- **Risk**: `extract_summary_data()` might not work with MCP tools
- **Mitigation**:
  - Test early in Phase 3
  - Verify tool name matching
  - Test with real workflow execution

### Medium-Risk Areas

**1. MCP Tool Parameter Mapping**
- **Risk**: Parameter types might not match
- **Mitigation**: Type checking, validation, clear error messages

**2. HTTP Client Error Handling**
- **Risk**: Timeouts, connection errors
- **Mitigation**: Appropriate timeouts, retry logic, clear error messages

**3. Database Transaction Management**
- **Risk**: Transaction errors, rollback issues
- **Mitigation**: Proper try/except, rollback on error, transaction isolation

---

## Testing Strategy

### Unit Tests
- **Target**: 80%+ code coverage
- **Focus**: Individual functions, edge cases, error handling
- **Location**: `tests/integration/test_internal_summaries.py`

### Integration Tests
- **Target**: All MCP tools, API endpoints, database operations
- **Focus**: End-to-end flows, JWT authentication, error scenarios
- **Location**: `tests/integration/test_mcp_summary_tools.py`

### Manual Testing
- **Target**: Real agent interactions, workflow execution
- **Focus**: User experience, performance, edge cases
- **Method**: Docker environment, real MCP server, real agents

---

## Success Criteria

### Functional Requirements
- [x] All 4 summary tools available as MCP tools
- [x] Internal API endpoints functional with JWT auth
- [x] MCP tools discoverable and callable by agents
- [x] Workflows work with MCP tools
- [x] Legacy tools still functional (backward compatible)
- [x] No breaking changes to existing functionality

### Quality Requirements
- [x] 80%+ test coverage
- [x] All tests passing
- [x] Code reviewed
- [x] Documentation complete
- [x] Performance acceptable (< 2s for API calls)

### Documentation Requirements
- [x] Deprecation notices in place
- [x] Migration guide created
- [x] API documentation updated
- [x] MCP tool documentation complete

---

## Rollback Plan

If issues are discovered:

1. **Immediate**: Disable MCP tools (comment out in `admin_server.py`)
2. **Legacy tools**: Continue working (no changes made)
3. **API endpoints**: Can remain (not breaking anything)
4. **Documentation**: Can be reverted

**No data loss risk** - all operations are idempotent or read-only.

---

## Timeline Estimate

- **Phase 1**: 1-1.5 days
- **Phase 2**: 1 day
- **Phase 3**: 0.5-1 day
- **Phase 4**: 0.5 day
- **Phase 5**: 0.5 day

**Total**: 3.5-4.5 days

**Buffer**: Add 1 day for unexpected issues

**Recommended**: 5 days total

---

## Dependencies

### External Dependencies
- FastAPI (existing)
- MCP SDK (existing)
- JWT library (existing)
- SQLAlchemy (existing)
- httpx (existing)

### Internal Dependencies
- `modules/api/internal_auth` (JWT verification)
- `modules/database` (SessionLocal)
- `modules/models` (Summary model)
- `mcp_server/admin_server.py` (MCP server)
- `mcp_server/middleware.py` (JWT context injection)

### No Blocking Dependencies
- All required systems already exist
- No new infrastructure needed
- No database migrations needed

---

## Notes

- Legacy tools remain functional during and after migration
- MCP tools will be named `mcp_1_create_summary`, `mcp_1_get_summary`, etc.
- JWT authentication follows exact pattern from `get_system_stats`
- Ecosystem ID extraction supports both JWT claims and header fallback
- Agent ID extraction from JWT claims for audit trail (optional)
- All operations are backward compatible
- No breaking changes expected

