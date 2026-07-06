# MCP Admin System Implementation Roadmap

## Current State (✅ Completed)

### Phase 1: Foundation
- ✅ Database schema designed (`ProviderModel`, `ProviderModelCapabilityHistory`)
- ✅ Alembic migration created (tables, indexes, constraints)
- ✅ Query helpers implemented (`modules/providers/model_metadata.py`)
- ✅ MCP SDK installed (`mcp>=1.0.0`)
- ✅ MCP Admin Server scaffolded (4 tools, 2 resources)
- ✅ Test script created and validated
- ✅ Architecture documentation complete
- ✅ Capability detection system implemented (`CapabilityDataManager`)
- ✅ Integration points identified and documented

## Roadmap: Current → Production

### Phase 2: Database Integration (NEXT - Starting Now)
**Goal**: Connect MCP tools to the database instead of YAML files

#### 2.1 Update MCP Admin Server Tools
- **File**: `modules/mcp_servers/admin/server.py`
- **Changes**:
  - Import `model_metadata` query helpers
  - Update `update_model_capabilities()` to call `upsert_model()`
  - Update `validate_provider_config()` to query database
  - Update `sync_models_from_api()` to write to database
  - Update `audit_capability_changes()` to query history table

#### 2.2 Seed Initial Model Data
- **File**: `modules/seed_complete_database.py`
- **Changes**:
  - Create `seed_provider_models()` function
  - Read from `canonical_capabilities.yaml`
  - Insert initial models using `upsert_model()`
  - Run during reset/seed flow

#### 2.3 Update Test Script
- **File**: `modules/mcp_servers/admin/test_server.py`
- **Changes**:
  - Test database writes (not just YAML)
  - Verify data appears in `provider_models` table
  - Test audit trail in `provider_model_capability_history`

**Deliverable**: MCP tools successfully read/write database
**Time**: 1-2 hours

---

### Phase 3: App Integration
**Goal**: Replace static YAML reads with database queries throughout the app

#### 3.1 Update Conversation Routing
- **File**: `modules/api/conversations.py`
- **Function**: `should_use_native_streaming()`
- **Changes**:
  - Replace `CapabilityDataManager` YAML read
  - Use `supports_function_calling(db, provider, model)` from `model_metadata.py`
  - Fall back to API detection if not in database

#### 3.2 Update Agent Initialization
- **File**: `modules/agents/unified_agent.py`
- **Method**: `_check_function_calling_support()`
- **Changes**:
  - Query database first via `model_metadata.py`
  - Fall back to `CapabilityDataManager` if not found
  - Cache results in agent instance

#### 3.3 Update Settings API
- **File**: `modules/api/settings.py`
- **Endpoints**: Provider/model listing and configuration
- **Changes**:
  - Add endpoint: `GET /api/settings/models` - List all models from database
  - Add endpoint: `GET /api/settings/models/{provider}/{model}` - Get model details
  - Enhance model listing with database metadata (pricing, capabilities)

#### 3.4 Update Frontend Model Selectors
- **Files**: 
  - `frontend/src/components/CapabilityModelSelector.tsx`
  - `frontend/src/components/StaticModelSelector.tsx`
- **Changes**:
  - Fetch model metadata from new database-backed endpoints
  - Display pricing, context window, capabilities
  - Show verification status and last verified date

**Deliverable**: App uses database for all model metadata
**Time**: 2-3 hours

---

### Phase 4: Agent Workflow Implementation
**Goal**: Create the autonomous model research workflow

#### 4.1 Create ModelResearchState
- **File**: `modules/agents/policy/freshness.py` (or new `modules/agents/workflows/states.py`)
- **Changes**:
  - Define `ModelResearchState` extending `AgentState`
  - Add Pydantic v2 typed fields
  - Add scratchpad, work queue, progress tracking

#### 4.2 Implement Workflow Nodes
- **File**: `modules/agents/workflows/model_research.py` (NEW)
- **Functions**:
  - `discover_models_node()` - Fetch from provider APIs
  - `filter_new_models_node()` - Check against database
  - `select_next_model_node()` - Queue management
  - `research_capabilities_node()` - Web search + LLM analysis
  - `verify_and_save_node()` - MCP tool call
  - `generate_report_node()` - Summary
  - `should_continue_researching()` - Conditional routing

#### 4.3 Create Workflow Factory
- **File**: `modules/agents/workflows/model_research.py`
- **Function**: `create_model_research_workflow()`
- **Returns**: Compiled LangGraph StateGraph with checkpointing

**Deliverable**: Standalone workflow can research and save models
**Time**: 3-4 hours

---

### Phase 5: Scheduler Integration
**Goal**: Enable scheduled tasks to execute agent workflows

#### 5.1 Add Agent Task Execution
- **File**: `modules/scheduler.py`
- **Method**: `async def _execute_agent_task(self, task: Task, db: Session)` (NEW)
- **Logic**:
  - Get agent by `task.target_agent_id`
  - Import and create workflow
  - Initialize state from `task.function_params`
  - Stream execution with progress logging
  - Return results

#### 5.2 Update Task Router
- **File**: `modules/scheduler.py`
- **Method**: `_execute_task_by_id()`
- **Changes**:
  - Add routing: `if task.target_agent_id: return await self._execute_agent_task(task, db)`
  - Place before existing function_name routing

#### 5.3 Seed Scheduled Tasks
- **File**: `modules/seed_complete_database.py`
- **Function**: `seed_scheduled_tasks()` (NEW or extend existing)
- **Changes**:
  - Create "Model Capability Research" task
  - Weekly schedule: `"0 0 */7 * *"`
  - Assign to Admin Agent
  - Function: `model_research_workflow`
  - Params: `{"providers": ["gemini", "openai", "anthropic", "openrouter"]}`

**Deliverable**: Scheduler can execute agent workflows on schedule
**Time**: 2-3 hours

---

### Phase 6: Admin Agent Configuration
**Goal**: Create and configure the Admin Agent

#### 6.1 Seed Admin Agent
- **File**: `modules/seed_complete_database.py`
- **Function**: `seed_agents()` (extend existing)
- **Changes**:
  - Create "Admin Agent" with slug `admin-agent`
  - Assign powerful model (e.g., GPT-4o, Claude Sonnet)
  - Enable web search tool
  - Enable MCP admin tools
  - Set system prompt for research tasks

#### 6.2 Configure MCP Tools as Agent Tools
- **File**: `modules/tools/workflow_nodes.py` or create `modules/tools/mcp_tools.py`
- **Changes**:
  - Register MCP tools in tool registry
  - Create LangChain wrappers for MCP tools
  - Enable for Admin Agent

#### 6.3 Web Search Tool Integration
- **File**: Verify `modules/tools/web_search.py` exists and is registered
- **Changes**: Ensure Admin Agent has access

**Deliverable**: Admin Agent can execute model research with web search + MCP tools
**Time**: 1-2 hours

---

### Phase 7: Testing & Validation
**Goal**: End-to-end testing of the complete system

#### 7.1 Manual Workflow Test
- Trigger workflow manually via API or script
- Verify it discovers models from Gemini API
- Verify web search finds documentation
- Verify LLM extracts capabilities
- Verify MCP tool writes to database
- Verify audit trail is created

#### 7.2 Scheduled Task Test
- Seed the scheduled task
- Trigger scheduler execution
- Verify task runs successfully
- Verify database is updated
- Verify task status and results logged

#### 7.3 Integration Test
- Reset and seed database
- Use app to chat with agent
- Verify model capabilities from database are used
- Test model testing tab with database metadata
- Verify pricing/capabilities displayed

#### 7.4 Error Handling Test
- Test with invalid provider
- Test with model that has no documentation
- Test with web search failure
- Verify graceful degradation
- Verify error logging and recovery

**Deliverable**: Fully functional, autonomous model metadata system
**Time**: 2-3 hours

---

### Phase 8: Documentation & Deployment
**Goal**: Document and prepare for production

#### 8.1 Update Changelog
- **File**: `docs/project-management/version-control/CHANGELOG.md`
- **Entry**: Major version bump (e.g., 0.6.0 → 0.7.0)
- **Details**: 
  - Database-backed model metadata
  - Agent-driven capability research
  - MCP Admin System
  - Scheduled autonomous updates

#### 8.2 Update README
- Document the model research workflow
- Explain scheduled tasks
- Document MCP Admin Server
- Add troubleshooting guide

#### 8.3 Commit and Deploy
- Commit all changes with comprehensive message
- Test in Docker environment
- Deploy to production

**Deliverable**: Production-ready autonomous model metadata system
**Time**: 1 hour

---

## Total Implementation Time

- **Phase 2**: Database Integration - 1-2 hours
- **Phase 3**: App Integration - 2-3 hours
- **Phase 4**: Agent Workflow - 3-4 hours
- **Phase 5**: Scheduler Integration - 2-3 hours
- **Phase 6**: Admin Agent Config - 1-2 hours
- **Phase 7**: Testing & Validation - 2-3 hours
- **Phase 8**: Documentation & Deployment - 1 hour

**Total: 12-18 hours** of focused implementation

---

## Success Criteria

### Immediate (After Phase 3)
- ✅ App uses database for model capabilities
- ✅ Conversation routing queries database
- ✅ Agent initialization queries database
- ✅ Frontend displays database metadata

### Short-term (After Phase 7)
- ✅ Admin Agent can research models autonomously
- ✅ Workflow discovers models from provider APIs
- ✅ Workflow uses web search to find documentation
- ✅ Workflow extracts and saves capabilities via MCP
- ✅ Scheduled task runs weekly without intervention

### Long-term (Production)
- ✅ Model metadata stays current automatically
- ✅ New models are discovered and researched
- ✅ Capability changes are tracked and audited
- ✅ App has comprehensive, verified model data
- ✅ System is self-maintaining and scalable

---

## Risk Mitigation

### Technical Risks
1. **Web search reliability**: Implement retry logic and fallback sources
2. **LLM extraction accuracy**: Use structured prompts and validation
3. **API rate limits**: Implement throttling and batching
4. **Workflow failures**: Checkpointing enables resume from failure

### Operational Risks
1. **Data quality**: Manual review of first few runs
2. **Performance**: Monitor execution time and optimize
3. **Cost**: Track LLM API usage and set budgets

---

## Current Status: Starting Phase 2

**Next Action**: Update MCP Admin Server tools to write to database

Let's begin implementation.
