# LangGraph Workflows - Phased Development Plan

## Overview

This document outlines the tactical, step-by-step development phases for implementing the LangGraph Visual Workflow system. Each phase is designed to deliver incremental value while building toward the complete feature.

---

## Phase 1: Foundation (Week 1)

### Goal
Establish database and core models without breaking existing functionality.

### Tasks

#### 1.1 Database Migration
**Time**: 2 hours

```bash
# Create migration
docker-compose -f docker-compose.dev.yml exec backend alembic revision -m "add_langgraph_workflows"
```

**File**: `alembic/versions/XXXX_add_langgraph_workflows.py`

**What to Implement**:
- Create `langgraph_workflows` table
- Create `workflow_executions` table
- Create `workflow_node_executions` table
- Add indexes for performance
- Add foreign key constraints

**Testing**:
```bash
# Run migration up
docker-compose -f docker-compose.dev.yml exec backend alembic upgrade head

# Verify tables exist
docker-compose -f docker-compose.dev.yml exec db psql -U postgres -d laborforge -c "\dt langgraph*"

# Test rollback
docker-compose -f docker-compose.dev.yml exec backend alembic downgrade -1
docker-compose -f docker-compose.dev.yml exec backend alembic upgrade head
```

---

#### 1.2 SQLAlchemy Models
**Time**: 3 hours

**File**: `modules/database/models/workflow.py`

**What to Implement**:
```python
class LangGraphWorkflow(Base):
    """Workflow definition model"""
    # Fields, relationships, constraints
    
class WorkflowExecution(Base):
    """Execution tracking model"""
    # Fields, relationships, constraints
    
class WorkflowNodeExecution(Base):
    """Node-level execution tracking"""
    # Fields, relationships, constraints
```

**Testing**:
```python
# Test file: tests/unit/test_workflow_models.py

async def test_create_workflow():
    """Test workflow creation"""
    workflow = LangGraphWorkflow(
        ecosystem_id=1,
        name="Test Workflow",
        slug="test-workflow",
        reactflow_definition={"nodes": [], "edges": []},
        langgraph_definition={}
    )
    db.add(workflow)
    await db.commit()
    assert workflow.id is not None

async def test_workflow_execution_relationship():
    """Test workflow → execution relationship"""
    workflow = await create_test_workflow()
    execution = WorkflowExecution(
        workflow_id=workflow.id,
        status="running",
        trigger_type="manual",
        input_state={}
    )
    db.add(execution)
    await db.commit()
    
    await db.refresh(workflow)
    assert len(workflow.executions) == 1
```

---

#### 1.3 Workflow State Schema
**Time**: 2 hours

**File**: `modules/workflows/state.py`

**What to Implement**:
```python
from pydantic import BaseModel, Field
from typing import Dict, List, Any, Optional, Annotated
import operator

class WorkflowState(BaseModel):
    """Base state for all workflows"""
    workflow_id: int
    execution_id: int
    ecosystem_id: int
    
    # Dynamic state (nodes read/write)
    state: Annotated[Dict[str, Any], operator.or_] = Field(default_factory=dict)
    
    # Accumulated data
    logs: Annotated[List[str], operator.add] = Field(default_factory=list)
    errors: Annotated[List[Dict[str, Any]], operator.add] = Field(default_factory=list)
    
    # Node outputs
    node_outputs: Annotated[Dict[str, Any], operator.or_] = Field(default_factory=dict)
    
    # Control
    current_node: Optional[str] = None
    should_stop: bool = False
```

**Testing**:
```python
# Test file: tests/unit/test_workflow_state.py

def test_state_initialization():
    """Test state creation"""
    state = WorkflowState(
        workflow_id=1,
        execution_id=1,
        ecosystem_id=1
    )
    assert state.state == {}
    assert state.logs == []
    assert state.errors == []

def test_state_updates():
    """Test state merging with operators"""
    state = WorkflowState(workflow_id=1, execution_id=1, ecosystem_id=1)
    
    # Test dict merge (operator.or_)
    update1 = {"state": {"key1": "value1"}}
    # Apply update logic
    
    # Test list append (operator.add)
    update2 = {"logs": ["Log entry 1"]}
    # Apply update logic
```

---

### Phase 1 Deliverables
- ✅ Database tables created
- ✅ Models defined with relationships
- ✅ State schema implemented
- ✅ Unit tests passing
- ✅ Documentation updated

### Phase 1 Validation
```bash
# All tests pass
docker-compose -f docker-compose.dev.yml exec backend pytest tests/unit/test_workflow_models.py -v
docker-compose -f docker-compose.dev.yml exec backend pytest tests/unit/test_workflow_state.py -v

# Database seeding works (no workflows yet, just tables exist)
docker-compose -f docker-compose.dev.yml exec backend python scripts/reset/reset_orchestrator.py --mode reset-optimized
```

---

## Phase 2: Core Nodes (Week 2)

### Goal
Implement essential nodes needed for MVP workflows.

### Priority Nodes (5 nodes)

#### 2.1 Base Node Class
**Time**: 4 hours

**File**: `modules/workflows/nodes/base.py`

**What to Implement**:
```python
from abc import ABC, abstractmethod
from typing import Callable, Dict, Any
from modules.workflows.state import WorkflowState

class WorkflowNode(ABC):
    """Base class for all workflow nodes"""
    
    def __init__(self, node_id: str, config: Dict[str, Any]):
        self.node_id = node_id
        self.config = config
    
    @abstractmethod
    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        """Execute node logic, return state updates"""
        pass
    
    def to_langgraph_node(self) -> Callable:
        """Convert to LangGraph node function"""
        async def node_func(state: WorkflowState) -> Dict[str, Any]:
            try:
                updates = {"current_node": self.node_id}
                result = await self.execute(state)
                updates.update(result)
                updates["node_outputs"] = {
                    **state.node_outputs,
                    self.node_id: result
                }
                updates["logs"] = [f"✓ {self.node_id} completed"]
                return updates
            except Exception as e:
                return {
                    "errors": [{
                        "node_id": self.node_id,
                        "error": str(e),
                        "type": type(e).__name__
                    }],
                    "logs": [f"✗ {self.node_id} failed: {str(e)}"],
                    "should_stop": True
                }
        return node_func
    
    def _interpolate(self, template: str, state: WorkflowState) -> str:
        """Replace {{state.key}} with actual values"""
        import re
        def replace(match):
            key = match.group(1)
            return str(state.state.get(key, f"{{{{MISSING: {key}}}}}"))
        return re.sub(r'\{\{state\.(\w+)\}\}', replace, template)
```

**Testing**: Base class with mock node

---

#### 2.2 Schedule Trigger Node
**Time**: 2 hours

**File**: `modules/workflows/nodes/triggers.py`

**What to Implement**:
```python
class ScheduleTriggerNode(WorkflowNode):
    """Start workflow on schedule"""
    
    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        from datetime import datetime
        return {
            "state": {
                "triggered_at": datetime.utcnow().isoformat(),
                "trigger_type": "scheduled"
            }
        }
```

---

#### 2.3 Agent Call Node
**Time**: 4 hours

**File**: `modules/workflows/nodes/agents.py`

**What to Implement**:
```python
class AgentCallNode(WorkflowNode):
    """Call an agent with a message"""
    
    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        from modules.agents.service import AgentService
        
        agent_id = self.config["agent_id"]
        message = self._interpolate(self.config["message"], state)
        
        service = AgentService()
        response = await service.call_agent(
            agent_id=int(agent_id),
            ecosystem_id=state.ecosystem_id,
            message=message,
            temperature=self.config.get("temperature"),
            override_tools=self.config.get("tools")
        )
        
        output_key = self.config["output_key"]
        
        return {
            "state": {
                output_key: response["content"],
                "agent_metadata": {
                    "model_used": response.get("model"),
                    "tokens_used": response.get("tokens"),
                    "execution_time": response.get("duration_ms")
                }
            }
        }
```

---

#### 2.4 HTTP Request Node
**Time**: 3 hours

**File**: `modules/workflows/nodes/data_sources.py`

**What to Implement**:
```python
class HTTPRequestNode(WorkflowNode):
    """Make HTTP API call"""
    
    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        import aiohttp
        
        method = self.config["method"]
        url = self._interpolate(self.config["url"], state)
        headers = {
            k: self._interpolate(v, state)
            for k, v in self.config.get("headers", {}).items()
        }
        body = self.config.get("body")
        
        async with aiohttp.ClientSession() as session:
            async with session.request(
                method=method,
                url=url,
                headers=headers,
                json=body if isinstance(body, dict) else None,
                data=body if isinstance(body, str) else None,
                timeout=aiohttp.ClientTimeout(total=self.config.get("timeout", 30))
            ) as response:
                data = await response.json()
                output_key = self.config["output_key"]
                
                return {
                    "state": {
                        output_key: data,
                        "http_status": response.status,
                        "http_headers": dict(response.headers)
                    }
                }
```

---

#### 2.5 File Write Node
**Time**: 3 hours

**File**: `modules/workflows/nodes/io.py`

**What to Implement**:
```python
class FileWriteNode(WorkflowNode):
    """Write content to file storage"""
    
    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        from modules.services.file_storage_service import FileStorageService
        
        file_path = self.config["file_path"]
        content = self._interpolate(self.config["content"], state)
        mode = self.config.get("mode", "overwrite")
        
        service = FileStorageService()
        result = await service.write_file(
            ecosystem_id=state.ecosystem_id,
            file_path=file_path,
            content=content,
            mode=mode
        )
        
        if self.config.get("create_vectorization_task"):
            await service.create_vectorization_task(
                ecosystem_id=state.ecosystem_id,
                file_id=result["file_id"]
            )
        
        output_key = self.config["output_key"]
        
        return {
            "state": {
                output_key: {
                    "file_id": result["file_id"],
                    "file_path": file_path,
                    "size": len(content)
                }
            }
        }
```

---

#### 2.6 Transform Node
**Time**: 3 hours

**File**: `modules/workflows/nodes/transformations.py`

**What to Implement**:
```python
class TransformNode(WorkflowNode):
    """Execute Python script to transform data"""
    
    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        script = self.config["script"]
        input_keys = self.config["input_keys"]
        
        # Prepare context
        context = {
            key: state.state.get(key)
            for key in input_keys
        }
        context["state"] = context  # Allow script to access as state dict
        
        # Execute Python (use RestrictedPython for safety)
        local_vars = {}
        exec(script, {"__builtins__": __builtins__}, local_vars)
        result = local_vars.get("result")
        
        output_key = self.config["output_key"]
        
        return {
            "state": {
                output_key: result
            }
        }
```

---

#### 2.7 Node Registry
**Time**: 1 hour

**File**: `modules/workflows/nodes/__init__.py`

**What to Implement**:
```python
from modules.workflows.nodes.base import WorkflowNode
from modules.workflows.nodes.triggers import ScheduleTriggerNode
from modules.workflows.nodes.agents import AgentCallNode
from modules.workflows.nodes.data_sources import HTTPRequestNode
from modules.workflows.nodes.io import FileWriteNode
from modules.workflows.nodes.transformations import TransformNode

NODE_REGISTRY = {
    "schedule_trigger": ScheduleTriggerNode,
    "agent_call": AgentCallNode,
    "http_request": HTTPRequestNode,
    "file_write": FileWriteNode,
    "transform": TransformNode,
}

def get_node_class(node_type: str) -> type[WorkflowNode]:
    """Get node class by type"""
    if node_type not in NODE_REGISTRY:
        raise ValueError(f"Unknown node type: {node_type}")
    return NODE_REGISTRY[node_type]

def list_node_types() -> list[str]:
    """List all registered node types"""
    return list(NODE_REGISTRY.keys())
```

---

### Phase 2 Deliverables
- ✅ 5 core nodes implemented
- ✅ Node registry functional
- ✅ Unit tests for each node
- ✅ Integration tests with mock services

### Phase 2 Validation
```bash
# All node tests pass
docker-compose -f docker-compose.dev.yml exec backend pytest tests/unit/test_workflow_nodes.py -v

# Registry tests pass
docker-compose -f docker-compose.dev.yml exec backend pytest tests/unit/test_node_registry.py -v
```

---

## Phase 3: Workflow Engine (Week 3)

### Goal
Build compiler and executor to run workflows.

### Tasks

#### 3.1 ReactFlow → LangGraph Compiler
**Time**: 8 hours

**File**: `modules/workflows/compiler.py`

**What to Implement**:
```python
from langgraph.graph import StateGraph, START, END
from modules.workflows.nodes import get_node_class
from modules.workflows.state import WorkflowState

class WorkflowCompiler:
    """Compile ReactFlow to LangGraph StateGraph"""
    
    def __init__(self, reactflow_definition: dict):
        self.reactflow_def = reactflow_definition
        self.nodes = reactflow_definition["nodes"]
        self.edges = reactflow_definition["edges"]
    
    def compile(self) -> StateGraph:
        """Compile to StateGraph"""
        graph = StateGraph(WorkflowState)
        
        # Add nodes
        for node_data in self.nodes:
            node_id = node_data["id"]
            node_type = node_data["data"]["type"]
            node_config = node_data["data"]["config"]
            
            node_class = get_node_class(node_type)
            node = node_class(node_id, node_config)
            
            graph.add_node(node_id, node.to_langgraph_node())
        
        # Add edges
        for edge in self.edges:
            source = edge["source"]
            target = edge["target"]
            
            if source == "start":
                graph.add_edge(START, target)
            elif target == "end":
                graph.add_edge(source, END)
            else:
                graph.add_edge(source, target)
        
        return graph.compile()
    
    def validate(self) -> list[str]:
        """Validate workflow definition"""
        errors = []
        
        # Check for nodes
        if not self.nodes:
            errors.append("Workflow must have at least one node")
        
        # Check for edges
        if not self.edges:
            errors.append("Workflow must have at least one edge")
        
        # Check for start node
        start_edges = [e for e in self.edges if e["source"] == "start"]
        if not start_edges:
            errors.append("Workflow must have a start edge")
        
        # Check node types
        from modules.workflows.nodes import NODE_REGISTRY
        for node in self.nodes:
            node_type = node["data"].get("type")
            if node_type not in NODE_REGISTRY:
                errors.append(f"Unknown node type: {node_type}")
        
        return errors
```

**Testing**: Compile sample workflows, validate output

---

#### 3.2 Workflow Executor
**Time**: 10 hours

**File**: `modules/workflows/executor.py`

**What to Implement**:
```python
from typing import AsyncIterator, Dict, Any
from datetime import datetime
from sqlalchemy.ext.asyncio import AsyncSession
from modules.workflows.compiler import WorkflowCompiler
from modules.workflows.state import WorkflowState
from modules.database.models.workflow import (
    LangGraphWorkflow,
    WorkflowExecution,
    WorkflowNodeExecution
)

class WorkflowExecutor:
    """Execute LangGraph workflows"""
    
    def __init__(self, db: AsyncSession):
        self.db = db
    
    async def execute_workflow(
        self,
        workflow: LangGraphWorkflow,
        input_state: Dict[str, Any],
        trigger_type: str = "manual",
        triggered_by_user_id: int = None
    ) -> AsyncIterator[Dict[str, Any]]:
        """Execute workflow and stream progress"""
        
        # Create execution record
        execution = WorkflowExecution(
            workflow_id=workflow.id,
            status="running",
            trigger_type=trigger_type,
            triggered_by_user_id=triggered_by_user_id,
            input_state=input_state
        )
        self.db.add(execution)
        await self.db.commit()
        await self.db.refresh(execution)
        
        try:
            # Compile workflow
            compiler = WorkflowCompiler(workflow.reactflow_definition)
            graph = compiler.compile()
            
            # Prepare initial state
            initial_state = WorkflowState(
                workflow_id=workflow.id,
                execution_id=execution.id,
                ecosystem_id=workflow.ecosystem_id,
                state=input_state
            )
            
            # Execute with streaming
            execution_order = 0
            async for event in graph.astream(
                initial_state,
                stream_mode="updates"
            ):
                execution_order += 1
                node_id = event.get("current_node")
                
                # Yield progress
                yield {
                    "execution_id": execution.id,
                    "node_id": node_id,
                    "status": "running",
                    "event": event
                }
                
                if event.get("should_stop"):
                    break
            
            # Finalize
            execution.status = "completed"
            execution.completed_at = datetime.utcnow()
            execution.nodes_executed = execution_order
            await self.db.commit()
            
            yield {
                "execution_id": execution.id,
                "status": "completed",
                "completed": True
            }
            
        except Exception as e:
            execution.status = "failed"
            execution.error_message = str(e)
            execution.completed_at = datetime.utcnow()
            await self.db.commit()
            
            yield {
                "execution_id": execution.id,
                "status": "failed",
                "error": str(e),
                "completed": True
            }
```

**Testing**: Execute test workflows, verify streaming

---

### Phase 3 Deliverables
- ✅ Compiler working
- ✅ Executor working
- ✅ Streaming functional
- ✅ Error handling robust
- ✅ Integration tests passing

### Phase 3 Validation
```bash
# Execute test workflow
docker-compose -f docker-compose.dev.yml exec backend python -c "
from modules.workflows.executor import WorkflowExecutor
from modules.database.session import AsyncSessionLocal
# ... test execution
"
```

---

## Phase 4: MVP Workflow (Week 4)

### Goal
Create and test Model Metadata Analysis workflow.

### Tasks

#### 4.1 Create Workflow YAML
**Time**: 2 hours

**File**: `imports/ecosystems/admin/workflows/model-metadata-analysis.yaml`

Copy complete definition from `examples/model-metadata-analysis.md`

---

#### 4.2 Seeding Function
**Time**: 3 hours

**File**: `modules/seed_admin_ecosystem.py`

**What to Implement**:
```python
async def seed_admin_workflows(db: AsyncSession) -> None:
    """Seed admin workflows"""
    from pathlib import Path
    import yaml
    from modules.database.models.workflow import LangGraphWorkflow
    
    workflows_dir = Path("imports/ecosystems/admin/workflows")
    
    if not workflows_dir.exists():
        return
    
    for file_path in workflows_dir.glob("*.yaml"):
        with open(file_path, 'r') as f:
            data = yaml.safe_load(f)
        
        workflow = LangGraphWorkflow(
            ecosystem_id=1,
            name=data['name'],
            slug=data['slug'],
            description=data.get('description', ''),
            reactflow_definition=data['reactflow_definition'],
            langgraph_definition={},
            is_active=data.get('is_active', True),
            schedule_cron=data.get('schedule_cron'),
            timeout_seconds=data.get('timeout_seconds', 3600),
            max_retries=data.get('max_retries', 3)
        )
        
        db.add(workflow)
    
    await db.commit()
```

**Add to**: `modules/seed_complete_database.py`

---

#### 4.3 Manual Execution API
**Time**: 4 hours

**File**: `backend/routes/workflows.py`

**What to Implement**:
```python
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from modules.database.session import get_db
from modules.database.models.workflow import LangGraphWorkflow
from modules.workflows.executor import WorkflowExecutor

router = APIRouter(prefix="/api/workflows", tags=["workflows"])

@router.post("/{workflow_id}/execute")
async def execute_workflow(
    workflow_id: int,
    input_state: dict = {},
    db: AsyncSession = Depends(get_db)
):
    """Trigger workflow execution"""
    workflow = await db.get(LangGraphWorkflow, workflow_id)
    if not workflow:
        raise HTTPException(status_code=404, detail="Workflow not found")
    
    executor = WorkflowExecutor(db)
    
    # Start execution (non-blocking)
    execution_id = None
    async for progress in executor.execute_workflow(
        workflow, input_state, "manual"
    ):
        if "execution_id" in progress:
            execution_id = progress["execution_id"]
            return {"execution_id": execution_id, "status": "running"}
    
    return {"error": "Execution failed to start"}

@router.get("/executions/{execution_id}")
async def get_execution(
    execution_id: int,
    db: AsyncSession = Depends(get_db)
):
    """Get execution details"""
    from modules.database.models.workflow import WorkflowExecution
    execution = await db.get(WorkflowExecution, execution_id)
    if not execution:
        raise HTTPException(status_code=404, detail="Execution not found")
    
    return {
        "id": execution.id,
        "workflow_id": execution.workflow_id,
        "status": execution.status,
        "input_state": execution.input_state,
        "output_state": execution.output_state,
        "started_at": execution.started_at,
        "completed_at": execution.completed_at,
        "error_message": execution.error_message
    }
```

**Register in**: `backend/main.py`

---

#### 4.4 Model Metadata Manager
**Time**: 3 hours

**File**: `modules/providers/model_metadata.py`

**What to Implement**: Complete code from `examples/model-metadata-analysis.md`

---

### Phase 4 Deliverables
- ✅ Model Metadata workflow seeded
- ✅ Manual execution working
- ✅ Metadata manager implemented
- ✅ End-to-end test passing

### Phase 4 Validation
```bash
# Seed workflow
docker-compose -f docker-compose.dev.yml exec backend python scripts/reset/reset_orchestrator.py --mode reset-optimized

# Execute workflow via API
curl -X POST http://localhost:8000/api/workflows/1/execute

# Check execution status
curl http://localhost:8000/api/workflows/executions/1

# Verify YAML file created
docker-compose -f docker-compose.dev.yml exec backend cat /app/config/model_metadata.yaml
```

---

## MVP Complete! 🎉

At this point you have:
- ✅ Database tables
- ✅ 5 essential node types
- ✅ Workflow compiler & executor
- ✅ Model Metadata Analysis workflow working
- ✅ Manual execution API
- ✅ Metadata hot-reload

**This is production-ready for internal use!**

---

## Future Phases (Post-MVP)

### Phase 5: Additional Nodes (Week 5-6)
- Implement remaining 15+ node types
- Add conditional node (control flow)
- Add merge node (data transformation)
- Add database query node
- Add vector search node

### Phase 6: Frontend UI (Week 7-8)
- Extend ReactFlow component
- Add node palette
- Add execution trigger UI
- Add execution history viewer
- Add visual debugging

### Phase 7: Scheduled Execution (Week 9)
- Integrate with scheduler
- Add cron evaluation
- Add automatic triggers
- Add retry logic

### Phase 8: Advanced Features (Week 10+)
- Workflow templates
- Import/export
- Workflow permissions
- Performance analytics

---

## Development Guidelines

### Before Each Phase
1. Review phase goals and tasks
2. Create feature branch
3. Set up tests first (TDD)
4. Implement incrementally

### During Development
1. Commit frequently
2. Write tests alongside code
3. Update documentation
4. Run linters

### After Each Phase
1. Run all tests
2. Manual testing
3. Update changelog
4. Merge to main
5. Tag release

### Docker Development
```bash
# All work happens in Docker
docker-compose -f docker-compose.dev.yml up -d

# Run tests
docker-compose -f docker-compose.dev.yml exec backend pytest

# Run migrations
docker-compose -f docker-compose.dev.yml exec backend alembic upgrade head

# Reset/seed
docker-compose -f docker-compose.dev.yml exec backend python scripts/reset/reset_orchestrator.py --mode reset-optimized
```

---

## Success Metrics

### MVP Success
- ✅ Model Metadata workflow executes successfully
- ✅ YAML file is generated correctly
- ✅ Config hot-reloads in application
- ✅ Execution history is stored
- ✅ No breaking changes to existing features

### Post-MVP Success
- ✅ 3+ workflows in production
- ✅ Frontend UI is intuitive
- ✅ Users create custom workflows
- ✅ Scheduled workflows run reliably
- ✅ System load is manageable

---

## Risk Management

### Technical Risks
1. **LangGraph compatibility**: Test early, have fallback
2. **Performance**: Monitor execution times, add timeouts
3. **State size**: Implement pruning if needed

### Process Risks
1. **Scope creep**: Stick to phase deliverables
2. **Testing gaps**: Write tests first
3. **Documentation drift**: Update docs with code

---

## Getting Help

### Stuck?
1. Review architecture docs
2. Check Context7 LangGraph examples
3. Test with simpler workflow first
4. Ask for code review

### Questions?
1. Is this the right node type?
2. Should this be a new table?
3. How to handle this edge case?
4. Is this performance acceptable?

---

**Ready to start Phase 1!** 🚀

Create feature branch and begin with database migration.

