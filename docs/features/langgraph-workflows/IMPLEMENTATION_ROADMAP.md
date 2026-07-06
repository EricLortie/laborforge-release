# LangGraph Workflows - Implementation Roadmap

## Overview

This document outlines the phased implementation approach for the LangGraph Visual Workflow system, including priorities, dependencies, and estimated effort.

## Current Status

**Version**: 0.6.0  
**Phase**: Design Complete  
**Date**: 2025-10-04

### Completed
- ✅ Comprehensive architecture design
- ✅ Database schema definition
- ✅ Node library specification (20+ node types)
- ✅ LangGraph integration design
- ✅ Seeding strategy
- ✅ Example workflow (Model Metadata Analysis)
- ✅ Complete documentation

### Next Steps
- 🔄 Phase 1: Core Infrastructure (Database & Models)
- 📋 Phase 2: Node Implementations
- 📋 Phase 3: Workflow Engine
- 📋 Phase 4: API Layer
- 📋 Phase 5: Frontend Extensions
- 📋 Phase 6: Example Workflows
- 📋 Phase 7: System Integration

---

## Phase 1: Core Infrastructure (Week 1)

### Goal
Establish database foundation and base models

### Tasks

#### 1.1 Database Migration
**File**: `alembic/versions/XXXX_add_langgraph_workflows.py`

```python
# Create 3 tables:
# - langgraph_workflows
# - workflow_executions
# - workflow_node_executions
```

**Dependencies**: None  
**Effort**: 2 hours  
**Testing**: Run migration, verify schema

---

#### 1.2 SQLAlchemy Models
**Files**:
- `modules/database/models/workflow.py` (new)

```python
# Implement:
# - LangGraphWorkflow model
# - WorkflowExecution model
# - WorkflowNodeExecution model
# - Relationships
```

**Dependencies**: 1.1  
**Effort**: 3 hours  
**Testing**: Unit tests for model relationships

---

#### 1.3 Workflow State Schema
**Files**:
- `modules/workflows/state.py` (new)

```python
# Implement:
# - WorkflowState Pydantic model
# - State reducers (operator.add, operator.or_)
# - Validation logic
```

**Dependencies**: None  
**Effort**: 2 hours  
**Testing**: Unit tests for state updates

---

**Phase 1 Total Effort**: 7 hours (1 day)

---

## Phase 2: Node Implementations (Week 2-3)

### Goal
Implement all 20+ node types from NODE_LIBRARY.md

### 2.1 Base Node Infrastructure

**Files**:
- `modules/workflows/nodes/base.py` (new)

```python
# Implement:
# - WorkflowNode abstract base class
# - to_langgraph_node() conversion
# - State interpolation ({{state.key}})
# - Environment variable interpolation ({{env.VAR}})
# - Error handling wrapper
```

**Dependencies**: Phase 1  
**Effort**: 4 hours  
**Testing**: Unit tests for base class

---

### 2.2 Node Categories

Implement nodes by category:

#### Category 1: Triggers (4 nodes)
**File**: `modules/workflows/nodes/triggers.py`
- ScheduleTriggerNode
- ManualTriggerNode
- WebhookTriggerNode
- EventTriggerNode

**Effort**: 6 hours  
**Testing**: Unit test for each node

---

#### Category 2: Data Sources (5 nodes)
**File**: `modules/workflows/nodes/data_sources.py`
- FileStorageReadNode
- VectorSearchNode
- HTTPRequestNode
- DatabaseQueryNode
- FileSystemScanNode

**Effort**: 10 hours (HTTPRequestNode most complex)  
**Testing**: Mock external dependencies

---

#### Category 3: Agent Actions (3 nodes)
**File**: `modules/workflows/nodes/agents.py`
- AgentCallNode
- ToolCallNode
- MultiAgentDebateNode

**Effort**: 8 hours (MultiAgentDebateNode most complex)  
**Testing**: Mock AgentService

---

#### Category 4: Transformations (4 nodes)
**File**: `modules/workflows/nodes/transformations.py`
- TransformNode
- MergeNode
- FilterNode
- MapNode

**Effort**: 6 hours  
**Testing**: Test various data types

---

#### Category 5: I/O Operations (4 nodes)
**File**: `modules/workflows/nodes/io.py`
- FileWriteNode
- EmailSendNode
- APIResponseNode
- LogEventNode

**Effort**: 6 hours  
**Testing**: Mock file system and email

---

#### Category 6: Control Flow (4 nodes)
**File**: `modules/workflows/nodes/control.py`
- ConditionalNode
- LoopNode
- ParallelNode (uses LangGraph Send API)
- WaitNode

**Effort**: 8 hours (ParallelNode most complex)  
**Testing**: Test branching logic

---

#### Category 7: System Operations (3 nodes)
**File**: `modules/workflows/nodes/system.py`
- SystemActionNode
- CacheOperationNode
- DatabaseTransactionNode

**Effort**: 6 hours  
**Testing**: Mock system actions

---

### 2.3 Node Registry

**File**: `modules/workflows/nodes/__init__.py`

```python
# Implement:
# - NODE_REGISTRY dictionary
# - get_node_class() helper
# - list_node_types() helper
```

**Effort**: 1 hour  
**Testing**: Registry lookup tests

---

**Phase 2 Total Effort**: 55 hours (7 days)

---

## Phase 3: Workflow Engine (Week 4)

### Goal
Build compilation and execution engine

### 3.1 ReactFlow → LangGraph Compiler

**File**: `modules/workflows/compiler.py`

```python
# Implement:
# - WorkflowCompiler class
# - compile() - ReactFlow JSON to StateGraph
# - _add_conditional_edge() - Handle conditional routing
# - _evaluate_condition() - Condition evaluation
# - validate() - Pre-execution validation
```

**Dependencies**: Phase 2  
**Effort**: 8 hours  
**Testing**: Test with example ReactFlow definitions

---

### 3.2 Workflow Executor

**File**: `modules/workflows/executor.py`

```python
# Implement:
# - WorkflowExecutor class
# - execute_workflow() - Main execution loop
# - Streaming progress updates
# - Error handling and retry logic
# - State persistence with checkpoints
# - Execution record creation
```

**Dependencies**: 3.1  
**Effort**: 10 hours  
**Testing**: End-to-end workflow tests

---

### 3.3 LangGraph Checkpointing

**File**: `modules/workflows/checkpoint.py`

```python
# Implement:
# - PostgresSaver integration
# - Checkpoint persistence
# - Resume from checkpoint
# - Checkpoint cleanup
```

**Dependencies**: 3.2  
**Effort**: 4 hours  
**Testing**: Test workflow pause/resume

---

**Phase 3 Total Effort**: 22 hours (3 days)

---

## Phase 4: API Layer (Week 5)

### Goal
Build REST API for workflow management and execution

### 4.1 Workflow CRUD Endpoints

**File**: `backend/routes/workflows.py` (new)

```python
# Implement:
# POST   /api/workflows                - Create workflow
# GET    /api/workflows                - List workflows
# GET    /api/workflows/{id}           - Get workflow
# PUT    /api/workflows/{id}           - Update workflow
# DELETE /api/workflows/{id}           - Delete workflow
# POST   /api/workflows/{id}/activate  - Activate/deactivate
```

**Dependencies**: Phase 1, 3  
**Effort**: 6 hours  
**Testing**: API tests for each endpoint

---

### 4.2 Execution Endpoints

**File**: `backend/routes/workflow_executions.py` (new)

```python
# Implement:
# POST   /api/workflows/{id}/execute        - Trigger execution
# GET    /api/workflows/executions          - List executions
# GET    /api/workflows/executions/{id}     - Get execution details
# GET    /api/workflows/executions/{id}/stream - SSE stream
# POST   /api/workflows/executions/{id}/cancel - Cancel execution
```

**Dependencies**: Phase 3  
**Effort**: 8 hours  
**Testing**: Test streaming and execution

---

### 4.3 Validation & Compilation Endpoint

**File**: `backend/routes/workflows.py`

```python
# Implement:
# POST /api/workflows/validate - Validate ReactFlow definition
# POST /api/workflows/compile  - Compile to LangGraph (dry-run)
```

**Dependencies**: Phase 3  
**Effort**: 3 hours  
**Testing**: Test with invalid workflows

---

**Phase 4 Total Effort**: 17 hours (2 days)

---

## Phase 5: Frontend Extensions (Week 6-7)

### Goal
Extend existing ReactFlow UI for workflow creation

### 5.1 Node Type Definitions

**File**: `frontend/src/components/prompt-builder/nodeTypes.ts`

```typescript
// Add node type definitions for all 20+ node types
// - Node UI components
// - Config forms
// - Validation rules
```

**Dependencies**: Phase 2  
**Effort**: 16 hours  
**Testing**: Visual testing of each node type

---

### 5.2 Workflow Storage Integration

**File**: `frontend/src/components/prompt-builder/LaborForgeGraphBuilder.tsx`

```typescript
// Extend existing component:
// - Save workflow to backend
// - Load workflow from backend
// - Workflow list/selector
// - Ecosystem-level storage
```

**Dependencies**: Phase 4  
**Effort**: 8 hours  
**Testing**: Test save/load flow

---

### 5.3 Execution UI

**File**: `frontend/src/components/workflows/WorkflowExecutionView.tsx` (new)

```typescript
// Implement:
// - Execution trigger button
// - Real-time progress visualization
// - Execution history list
// - Node-level execution details
// - Error display
```

**Dependencies**: Phase 4  
**Effort**: 12 hours  
**Testing**: Test with running workflows

---

### 5.4 Visual Debugging

**File**: `frontend/src/components/workflows/ExecutionTrace.tsx` (new)

```typescript
// Implement:
// - Highlight executing node
// - Show node outputs
// - Display timing information
// - Show state changes
```

**Dependencies**: 5.3  
**Effort**: 8 hours  
**Testing**: Visual testing with example workflows

---

**Phase 5 Total Effort**: 44 hours (5.5 days)

---

## Phase 6: Example Workflows (Week 8)

### Goal
Create and seed example workflows

### 6.1 Model Metadata Analysis

**File**: `imports/ecosystems/admin/workflows/model-metadata-analysis.yaml`

Create complete YAML definition (see `examples/model-metadata-analysis.md`)

**Effort**: 4 hours  
**Testing**: Execute workflow, verify YAML output

---

### 6.2 Document Processing Pipeline

**File**: `imports/ecosystems/admin/workflows/document-processing-pipeline.yaml`

```yaml
# Workflow:
# 1. Scan /imports for new documents
# 2. Extract content
# 3. Smart chunking
# 4. Generate embeddings
# 5. Store in vector DB
```

**Effort**: 4 hours  
**Testing**: Process test documents

---

### 6.3 Codebase Analysis

**File**: `imports/ecosystems/admin/workflows/codebase-analysis.yaml`

```yaml
# Workflow:
# 1. Create output file
# 2. Agent uses code analysis tools
# 3. Append results to file
# 4. Upload to file storage
# 5. Trigger vectorization
```

**Effort**: 4 hours  
**Testing**: Run analysis, verify output

---

### 6.4 Research Pipeline

**File**: `imports/ecosystems/admin/workflows/research-pipeline.yaml`

```yaml
# Workflow:
# 1. Web search (Tavily)
# 2. Extract sources
# 3. Agent research
# 4. Generate report
# 5. Email notification
```

**Effort**: 3 hours  
**Testing**: Research test topic

---

**Phase 6 Total Effort**: 15 hours (2 days)

---

## Phase 7: System Integration (Week 9)

### Goal
Integrate workflows with existing systems

### 7.1 Scheduled Workflow Runner

**File**: `modules/services/scheduled_task_service.py`

```python
# Add:
# - check_scheduled_workflows() method
# - Cron evaluation
# - Automatic execution trigger
# - Error handling and retry
```

**Dependencies**: Phase 3  
**Effort**: 4 hours  
**Testing**: Test scheduled execution

---

### 7.2 Seeding Integration

**File**: `modules/seed_admin_ecosystem.py`

```python
# Add:
# - seed_admin_workflows() function
# - Load YAML files
# - Validate and create workflows
# - Integration with reset/seed
```

**Dependencies**: Phase 6  
**Effort**: 3 hours  
**Testing**: Run reset/seed

---

### 7.3 Model Metadata Manager Integration

**File**: `modules/providers/model_metadata.py` (new)

```python
# Implement:
# - ModelMetadataManager class
# - Hot reload from YAML file
# - get_model_metadata() helper
# - Integration with UnifiedAgent
```

**Dependencies**: Phase 6.1  
**Effort**: 4 hours  
**Testing**: Test metadata reload

---

### 7.4 Documentation Updates

Update existing docs to reference workflows:
- Agent documentation
- Scheduled tasks documentation
- System configuration docs

**Effort**: 2 hours

---

**Phase 7 Total Effort**: 13 hours (1.5 days)

---

## Total Implementation Effort

| Phase | Description | Effort | Duration |
|-------|-------------|--------|----------|
| 1 | Core Infrastructure | 7 hours | 1 day |
| 2 | Node Implementations | 55 hours | 7 days |
| 3 | Workflow Engine | 22 hours | 3 days |
| 4 | API Layer | 17 hours | 2 days |
| 5 | Frontend Extensions | 44 hours | 5.5 days |
| 6 | Example Workflows | 15 hours | 2 days |
| 7 | System Integration | 13 hours | 1.5 days |
| **Total** | | **173 hours** | **~22 days** |

**Estimated Calendar Time**: 4-5 weeks (with testing, debugging, iteration)

---

## Dependencies & Risks

### External Dependencies
- ✅ LangGraph library (already in use)
- ✅ ReactFlow library (already in use)
- ✅ PostgreSQL (already in use)
- ⚠️ LangGraph PostgresSaver (needs testing)

### Technical Risks
1. **LangGraph Checkpointing**: May need custom implementation if PostgresSaver doesn't fit
   - **Mitigation**: Start with in-memory checkpointing, add persistence later

2. **ReactFlow Complexity**: Large workflows may have performance issues
   - **Mitigation**: Add pagination, lazy loading, simplified view mode

3. **Node Execution Timeouts**: Long-running nodes may exceed timeout
   - **Mitigation**: Implement checkpoint-based resume, allow timeout configuration

4. **State Size**: Large state objects may cause performance issues
   - **Mitigation**: Implement state pruning, store large data in file storage with references

### Process Risks
1. **Scope Creep**: 20+ node types is ambitious
   - **Mitigation**: Implement in order of priority, defer complex nodes

2. **Testing Effort**: Comprehensive testing takes time
   - **Mitigation**: Focus on critical path tests, add more coverage incrementally

3. **Frontend Complexity**: ReactFlow extensions may be tricky
   - **Mitigation**: Start with simple UI, iterate based on user feedback

---

## Priority Order

### High Priority (MVP)
Must have for initial release:
1. ✅ Design & Documentation (Complete)
2. 🔄 Core Infrastructure (Phase 1)
3. 🔄 Essential Nodes (Phase 2, subset):
   - ScheduleTriggerNode
   - AgentCallNode
   - HTTPRequestNode
   - FileWriteNode
   - ConditionalNode
4. 🔄 Workflow Engine (Phase 3)
5. 🔄 Basic API (Phase 4, subset):
   - Create/Execute workflows
   - Get execution status
6. 🔄 Minimal Frontend (Phase 5, subset):
   - Node palette with essential nodes
   - Basic execution trigger
7. 🔄 Model Metadata Workflow (Phase 6.1)

**MVP Effort**: ~80 hours (10 days)

### Medium Priority
Nice to have for v1.0:
- All remaining node types
- Full API coverage
- Complete execution UI
- Additional example workflows
- Scheduled execution

**Additional Effort**: ~70 hours (9 days)

### Low Priority
Future enhancements:
- Workflow marketplace
- A/B testing
- Real-time collaboration
- Advanced analytics
- Workflow versioning (Git-like)

---

## Success Criteria

### Phase Completion
Each phase is complete when:
1. All code is implemented
2. Unit tests pass
3. Integration tests pass
4. Documentation is updated
5. Code review is approved

### Feature Completion
The feature is ready when:
1. ✅ Model Metadata Analysis workflow runs successfully
2. ✅ Workflows can be created via UI
3. ✅ Workflows execute and stream progress
4. ✅ Execution history is viewable
5. ✅ Scheduled workflows run automatically
6. ✅ System integrations work correctly
7. ✅ Documentation is comprehensive

---

## Post-Implementation

### Monitoring
- Workflow execution success rate
- Average execution time per workflow type
- Node failure rates
- User engagement (workflow creation frequency)

### Optimization
- Identify slow nodes
- Optimize state size
- Add caching where appropriate
- Improve error messages

### Enhancement Ideas
- Template library (pre-built workflows)
- Workflow suggestions (AI-recommended workflows)
- Workflow analytics dashboard
- Integration with external workflow engines
- Import/export workflows (JSON/YAML)
- Workflow permissions (who can execute/modify)

---

## Getting Started

### For Implementation
1. Create feature branch: `git checkout -b feature/langgraph-workflows`
2. Start with Phase 1: Database migration
3. Follow phase order, commit incrementally
4. Write tests alongside implementation
5. Update documentation as you go

### For Review
1. Review architecture document first
2. Check database schema design
3. Validate node library completeness
4. Test example workflow logic
5. Provide feedback on documentation

---

## Questions & Discussion

### Open Questions
1. Should workflows be shareable across ecosystems?
   - **Decision**: No, keep ecosystem-isolated for security
2. Should we support workflow versioning?
   - **Decision**: Add `version` field, but defer Git-like versioning
3. How to handle long-running workflows (>1 hour)?
   - **Decision**: Use checkpoints, allow resume
4. Should users be able to create custom node types?
   - **Decision**: Defer to future, focus on built-in nodes

### Discussion Topics
- Node type priorities (which to implement first?)
- UI/UX for workflow creation
- Error handling strategy
- Performance optimization approaches

---

## Related Documentation

- [Architecture](./ARCHITECTURE.md) - Technical design
- [Node Library](./NODE_LIBRARY.md) - Node specifications
- [Seeding Guide](./SEEDING.md) - Workflow seeding
- [Model Metadata Example](./examples/model-metadata-analysis.md) - Detailed example
- [Changelog](../../project-management/version-control/CHANGELOG.md) - Version history

