# Workflow Testing Strategy: Scheduled Workflow Tasks

## Overview

This document outlines a best-practice strategy for testing workflows by converting existing scheduled tasks to workflow-based implementations. This provides:

1. **System Setup Validation** - Workflows run on startup to verify system configuration
2. **Capability Testing** - Workflows test core capabilities (vector DB, file storage, agents)
3. **Continuous Monitoring** - Workflows run on schedules to monitor system health
4. **Unified Architecture** - All scheduled operations use the same workflow system

---

## Current State Analysis

### Existing Scheduled Tasks (Non-Workflow)

#### 1. Seeding Tasks (`modules/tasks/seeding_tasks.py`)
Run once after app launch:
- **Provider Seeding** (30s after launch) - Seed LLM/vector provider configs
- **Vector DB Seeding** (1min after launch) - Initialize vector DB providers/collections
- **Ecosystem Configuration** (2min after launch) - Apply ecosystem settings
- **Cascading Configuration** (3min after launch) - Apply system defaults to ecosystems
- **Verification** (4min after launch) - Verify all seeding completed

#### 2. System Scheduled Tasks (`modules/scheduler.py`)
Run on recurring schedules:
- **Health Check** (every 2 minutes) - System health monitoring
- **Cost Calculation** (every 6 hours) - Calculate platform costs
- **Analytics Collection** (every 4 hours) - Platform/ecosystem/agent analytics
- **Platform Metrics** (every 6 hours) - Calculate platform metrics
- **Data Cleanup** (daily at 2 AM) - Clean up old data
- **Pricing Data Fetch** (every 12 hours) - Fetch latest pricing data

#### 3. RAG Processing Tasks (`modules/services/rag_task_service.py`)
On-demand background processing:
- **Document Processing** - Vectorize documents with chunking
- **Content Vector Processing** - Process content for RAG capabilities

---

## Migration Strategy: Tasks → Workflows

### Phase 1: System Verification Workflows (Startup)
**Goal**: Replace seeding tasks with workflow-based verification

#### Workflow 1: System Health Verification
**Slug**: `system-health-verification`  
**Schedule**: Run once 30 seconds after startup  
**Purpose**: Verify all core systems are operational

**Nodes**:
1. `manual_trigger` - Accepts startup signal
2. `database_query` - Check database connectivity
3. `vector_search` - Test vector DB (search empty collection)
4. `file_read` - Test file storage (read system file)
5. `agent_call` - Test agent system (simple health check query)
6. `conditional` - Check if all tests passed
7. `log` - Log success/failure
8. `metrics` - Record health check metrics

**Output**: System health status, component availability

---

#### Workflow 2: Provider Configuration Verification
**Slug**: `provider-config-verification`  
**Schedule**: Run once 1 minute after startup  
**Purpose**: Verify all providers are configured correctly

**Nodes**:
1. `manual_trigger` - Accepts startup signal
2. `database_query` - Query provider configurations
3. `conditional` - Check if providers exist
4. `loop` - Iterate through each provider
5. `http_request` - Test provider API endpoint (if applicable)
6. `data_merge` - Aggregate test results
7. `log` - Log provider status
8. `metrics` - Record provider availability

**Output**: Provider status, API connectivity

---

#### Workflow 3: Ecosystem Setup Verification
**Slug**: `ecosystem-setup-verification`  
**Schedule**: Run once 2 minutes after startup  
**Purpose**: Verify ecosystem configurations are applied

**Nodes**:
1. `manual_trigger` - Accepts startup signal
2. `database_query` - Query ecosystem settings
3. `conditional` - Check if settings exist
4. `loop` - Iterate through ecosystems
5. `json_transform` - Validate settings structure
6. `data_merge` - Aggregate ecosystem status
7. `log` - Log ecosystem configuration
8. `metrics` - Record ecosystem readiness

**Output**: Ecosystem configuration status

---

### Phase 2: Monitoring Workflows (Recurring)

#### Workflow 4: System Health Monitor
**Slug**: `system-health-monitor`  
**Schedule**: `*/5 * * * *` (every 5 minutes)  
**Purpose**: Continuous system health monitoring

**Nodes**:
1. `schedule_trigger` - Cron-based trigger
2. `parallel` - Run checks in parallel:
   - Branch A: `database_query` → Check DB performance
   - Branch B: `vector_search` → Check vector DB latency
   - Branch C: `file_read` → Check file storage latency
   - Branch D: `http_request` → Check API endpoint health
3. `data_merge` - Combine parallel results
4. `conditional` - Check if any component failed
5. `log` - Log health status
6. `metrics` - Record health metrics
7. `notification` (conditional) - Alert if failure detected

**Output**: Component health, latency metrics, alerts

---

#### Workflow 5: Analytics Collection
**Slug**: `analytics-collection-workflow`  
**Schedule**: `0 */4 * * *` (every 4 hours)  
**Purpose**: Collect platform/ecosystem/agent analytics

**Nodes**:
1. `schedule_trigger` - Cron-based trigger
2. `database_query` - Query conversations, messages, costs
3. `json_transform` - Calculate analytics metrics
4. `loop` - Process each ecosystem
5. `database_query` - Save analytics to database
6. `log` - Log analytics collection
7. `metrics` - Record collection performance

**Output**: Analytics data, collection metrics

---

#### Workflow 6: Cost Calculation
**Slug**: `cost-calculation-workflow`  
**Schedule**: `0 */6 * * *` (every 6 hours)  
**Purpose**: Calculate platform and ecosystem costs

**Nodes**:
1. `schedule_trigger` - Cron-based trigger
2. `database_query` - Query message token usage
3. `http_request` - Fetch latest pricing data (if needed)
4. `json_transform` - Calculate costs per model/provider
5. `loop` - Process each ecosystem
6. `database_query` - Save cost data
7. `log` - Log cost calculation
8. `metrics` - Record calculation performance

**Output**: Cost data, pricing updates

---

### Phase 3: Document Processing Workflows (On-Demand)

#### Workflow 7: Document Vectorization
**Slug**: `document-vectorization-workflow`  
**Schedule**: On-demand (triggered by API)  
**Purpose**: Replace RAG document processing tasks

**Nodes**:
1. `manual_trigger` - Accepts content_id, chunking params
2. `database_query` - Fetch content record
3. `file_read` - Read document from storage
4. `document_process` - Chunk and embed document
5. `vector_upsert` - Store in vector DB
6. `database_query` - Update content status
7. `log` - Log processing result
8. `metrics` - Record processing metrics

**Output**: Vector document ID, chunk count, processing time

**Benefits**:
- ✅ Replaces `rag_document_processing` task type
- ✅ Uses existing `DocumentProcessNode` with auto-collection
- ✅ Provides better visibility and debugging
- ✅ Can be tested independently

---

#### Workflow 8: Batch Document Processing
**Slug**: `batch-document-processing`  
**Schedule**: `0 3 * * *` (daily at 3 AM)  
**Purpose**: Process any pending documents in imports directory

**Nodes**:
1. `schedule_trigger` - Cron-based trigger
2. `database_query` - Find unprocessed documents
3. `conditional` - Check if documents exist
4. `loop` - Iterate through documents
5. `file_read` - Read each document
6. `document_process` - Process with smart chunking
7. `vector_upsert` - Store in auto-generated collection
8. `data_merge` - Aggregate results
9. `log` - Log batch processing results
10. `metrics` - Record batch metrics

**Output**: Processed document count, success/failure stats

---

## Implementation Plan

### Step 1: Create Workflow YAML Definitions
**File**: `imports/system/workflows_testing.yaml`

Add 8 new workflow definitions for:
- System verification (3 workflows)
- Monitoring (3 workflows)
- Document processing (2 workflows)

### Step 2: Update Workflow Seeding
**File**: `modules/seed_workflows.py`

Modify to load both:
- `imports/system/workflows.yaml` (existing 7 workflows)
- `imports/system/workflows_testing.yaml` (new 8 workflows)

### Step 3: Create Workflow Execution Service
**File**: `modules/workflows/execution_service.py`

Implement:
```python
class WorkflowExecutionService:
    """Service for executing workflows on schedules or triggers"""
    
    def execute_workflow_by_slug(self, slug: str, input_data: Dict) -> Dict:
        """Execute a workflow by slug with input data"""
        
    def schedule_workflow(self, workflow_id: int, cron: str) -> str:
        """Schedule a workflow to run on a cron schedule"""
        
    def trigger_workflow(self, workflow_id: int, input_data: Dict) -> str:
        """Trigger a workflow execution immediately"""
```

### Step 4: Integrate with APScheduler
**File**: `modules/scheduler.py`

Add workflow-based task execution:
```python
async def _execute_workflow_task(self, task: Task, db: Session) -> Dict[str, Any]:
    """Execute a workflow-based task"""
    workflow_slug = task.input_data.get('workflow_slug')
    workflow_input = task.input_data.get('workflow_input', {})
    
    execution_service = WorkflowExecutionService(db, task.ecosystem_id)
    result = await execution_service.execute_workflow_by_slug(
        slug=workflow_slug,
        input_data=workflow_input
    )
    
    return result
```

### Step 5: Create Startup Hook
**File**: `modules/startup_hooks.py`

Add workflow-based startup verification:
```python
async def startup_workflow_verification():
    """Run verification workflows on startup"""
    workflows = [
        "system-health-verification",
        "provider-config-verification",
        "ecosystem-setup-verification"
    ]
    
    for slug in workflows:
        await trigger_workflow_by_slug(slug, {})
```

### Step 6: Update Seeding Process
**File**: `scripts/reset/seed_manager.py`

After seeding, trigger verification workflows:
```python
def seed_database(self, include_test_data: bool = False) -> bool:
    # ... existing seeding ...
    
    # Trigger verification workflows
    self.logger.info("Triggering verification workflows...")
    self._trigger_verification_workflows()
```

---

## Benefits of Workflow-Based Testing

### 1. **Unified Architecture**
- All scheduled operations use the same workflow system
- Consistent execution, logging, and error handling
- Single source of truth for system operations

### 2. **Better Visibility**
- Workflow executions visible in UI
- Node-level execution tracking
- Visual debugging of system operations

### 3. **Easier Testing**
- Workflows can be tested independently
- Manual trigger for any workflow
- Reproducible test scenarios

### 4. **Improved Monitoring**
- Workflow execution metrics
- Node-level performance tracking
- Failure detection and alerting

### 5. **Flexible Scheduling**
- Cron-based scheduling
- One-time or recurring execution
- Dynamic schedule updates

### 6. **Composability**
- Workflows can call other workflows
- Reusable node patterns
- Modular system operations

---

## Testing Workflow Readiness

### Verification Checklist

#### ✅ Core Nodes (Already Implemented)
- [x] `manual_trigger` - ManualTriggerNode
- [x] `schedule_trigger` - ScheduleTriggerNode
- [x] `database_query` - DatabaseQueryNode
- [x] `vector_search` - VectorSearchNode
- [x] `vector_upsert` - VectorUpsertNode
- [x] `document_process` - DocumentProcessNode
- [x] `file_read` - FileReadNode
- [x] `file_write` - FileWriteNode
- [x] `agent_call` - AgentCallNode
- [x] `http_request` - HTTPRequestNode
- [x] `conditional` - ConditionalNode
- [x] `loop` - LoopNode
- [x] `parallel` - ParallelNode
- [x] `log` - LogNode
- [x] `metrics` - MetricsNode
- [x] `json_transform` - JSONTransformNode
- [x] `data_merge` - DataMergeNode
- [x] `notification` - NotificationNode

#### 🔨 Missing Capabilities
None! All required nodes are implemented.

---

## Migration Timeline

### Week 1: Foundation
- [ ] Create `workflows_testing.yaml` with 8 workflow definitions
- [ ] Update `seed_workflows.py` to load testing workflows
- [ ] Create `WorkflowExecutionService`
- [ ] Test manual workflow execution

### Week 2: Integration
- [ ] Integrate with APScheduler
- [ ] Add workflow-based task execution
- [ ] Create startup hooks
- [ ] Test scheduled workflow execution

### Week 3: Migration
- [ ] Migrate seeding tasks to workflows
- [ ] Migrate monitoring tasks to workflows
- [ ] Migrate RAG tasks to workflows
- [ ] Update documentation

### Week 4: Validation
- [ ] Run full system reset with workflow-based testing
- [ ] Verify all workflows execute correctly
- [ ] Monitor workflow performance
- [ ] Deprecate old task system

---

## Example: System Health Verification Workflow

### YAML Definition
```yaml
system-health-verification:
  name: "System Health Verification"
  slug: "system-health-verification"
  description: "Verify all core systems are operational on startup"
  is_active: true
  is_public: true
  schedule_cron: null  # One-time execution
  timeout_seconds: 300
  max_retries: 3
  version: 1
  reactflow_definition:
    nodes:
      - id: "trigger_1"
        type: "manual_trigger"
        position: {x: 100, y: 200}
        data:
          label: "Startup Trigger"
          config:
            input_schema:
              startup_time: "string"
      
      - id: "db_check_1"
        type: "database_query"
        position: {x: 400, y: 100}
        data:
          label: "Check Database"
          config:
            query: "SELECT COUNT(*) as count FROM ecosystems"
            output_key: "db_status"
      
      - id: "vector_check_1"
        type: "vector_search"
        position: {x: 400, y: 200}
        data:
          label: "Check Vector DB"
          config:
            query_text: "test"
            collection_name: "system_health"
            top_k: 1
            output_key: "vector_status"
      
      - id: "file_check_1"
        type: "file_read"
        position: {x: 400, y: 300}
        data:
          label: "Check File Storage"
          config:
            file_path: "/app/README.md"
            output_key: "file_status"
      
      - id: "agent_check_1"
        type: "agent_call"
        position: {x: 400, y: 400}
        data:
          label: "Check Agent System"
          config:
            agent_id: 1
            message: "System health check"
            output_key: "agent_status"
      
      - id: "merge_1"
        type: "data_merge"
        position: {x: 700, y: 250}
        data:
          label: "Merge Results"
          config:
            keys_to_merge: ["db_status", "vector_status", "file_status", "agent_status"]
            output_key: "health_results"
      
      - id: "conditional_1"
        type: "conditional"
        position: {x: 1000, y: 250}
        data:
          label: "Check Status"
          config:
            condition: "{{state.health_results.all_passed}}"
            true_branch: "log_success_1"
            false_branch: "log_failure_1"
      
      - id: "log_success_1"
        type: "log"
        position: {x: 1300, y: 150}
        data:
          label: "Log Success"
          config:
            message: "System health verification passed"
            level: "info"
      
      - id: "log_failure_1"
        type: "log"
        position: {x: 1300, y: 350}
        data:
          label: "Log Failure"
          config:
            message: "System health verification failed"
            level: "error"
      
      - id: "metrics_1"
        type: "metrics"
        position: {x: 1600, y: 250}
        data:
          label: "Record Metrics"
          config:
            metric_type: "system_health"
            metric_data_key: "health_results"
    
    edges:
      - {id: "e1", source: "trigger_1", target: "db_check_1"}
      - {id: "e2", source: "trigger_1", target: "vector_check_1"}
      - {id: "e3", source: "trigger_1", target: "file_check_1"}
      - {id: "e4", source: "trigger_1", target: "agent_check_1"}
      - {id: "e5", source: "db_check_1", target: "merge_1"}
      - {id: "e6", source: "vector_check_1", target: "merge_1"}
      - {id: "e7", source: "file_check_1", target: "merge_1"}
      - {id: "e8", source: "agent_check_1", target: "merge_1"}
      - {id: "e9", source: "merge_1", target: "conditional_1"}
      - {id: "e10", source: "conditional_1", target: "log_success_1", condition: "true"}
      - {id: "e11", source: "conditional_1", target: "log_failure_1", condition: "false"}
      - {id: "e12", source: "log_success_1", target: "metrics_1"}
      - {id: "e13", source: "log_failure_1", target: "metrics_1"}
  
  langgraph_definition:
    entry_point: "trigger_1"
    nodes: ["trigger_1", "db_check_1", "vector_check_1", "file_check_1", "agent_check_1", "merge_1", "conditional_1", "log_success_1", "log_failure_1", "metrics_1"]
    edges:
      - ["trigger_1", "db_check_1"]
      - ["trigger_1", "vector_check_1"]
      - ["trigger_1", "file_check_1"]
      - ["trigger_1", "agent_check_1"]
      - ["db_check_1", "merge_1"]
      - ["vector_check_1", "merge_1"]
      - ["file_check_1", "merge_1"]
      - ["agent_check_1", "merge_1"]
      - ["merge_1", "conditional_1"]
      - ["conditional_1", "log_success_1"]
      - ["conditional_1", "log_failure_1"]
      - ["log_success_1", "metrics_1"]
      - ["log_failure_1", "metrics_1"]
```

---

## Conclusion

**Workflow-based testing provides a unified, visible, and maintainable approach to system operations.**

### Key Advantages:
1. ✅ All 37 nodes are ready for testing workflows
2. ✅ Existing seeding/monitoring tasks can be migrated
3. ✅ Workflows provide better visibility and debugging
4. ✅ Unified architecture for all scheduled operations
5. ✅ Easier to test, monitor, and maintain

### Recommended Next Steps:
1. **Start with Phase 1** - Create 3 verification workflows
2. **Test on startup** - Run workflows after database seeding
3. **Validate results** - Ensure all systems are verified
4. **Expand to Phase 2** - Add monitoring workflows
5. **Migrate RAG tasks** - Replace document processing tasks

**This approach transforms system operations from scattered task functions into a cohesive, visual, testable workflow system.** 🚀
