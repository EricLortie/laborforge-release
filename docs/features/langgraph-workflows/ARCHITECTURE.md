# LangGraph Workflows - Technical Architecture

## Overview

This document details the technical implementation of LaborForge's visual LangGraph workflow system, including database schemas, node types, execution engine, and integration points.

## System Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                    Frontend (React + ReactFlow)                  │
├─────────────────────────────────────────────────────────────────┤
│  - LaborForgeGraphBuilder (existing)                            │
│  - Extended node palette (20+ new node types)                   │
│  - Workflow execution UI                                        │
│  - Execution history viewer                                     │
└─────────────────────┬───────────────────────────────────────────┘
                      │
                      │ REST API
                      ▼
┌─────────────────────────────────────────────────────────────────┐
│                    Backend (FastAPI)                             │
├─────────────────────────────────────────────────────────────────┤
│  ┌──────────────────────────────────────────────────────────┐   │
│  │  Workflow API                                            │   │
│  │  - CRUD endpoints for workflows                          │   │
│  │  - Execution trigger & monitoring                        │   │
│  │  - Validation & compilation                              │   │
│  └──────────────────────────────────────────────────────────┘   │
│                              │                                   │
│  ┌──────────────────────────▼───────────────────────────────┐   │
│  │  ReactFlow → LangGraph Translator                        │   │
│  │  - Parse ReactFlow JSON                                  │   │
│  │  - Validate node types & connections                     │   │
│  │  - Compile to LangGraph StateGraph                       │   │
│  └──────────────────────────────────────────────────────────┘   │
│                              │                                   │
│  ┌──────────────────────────▼───────────────────────────────┐   │
│  │  LangGraph Execution Engine                              │   │
│  │  - Node factory (creates LangGraph nodes)                │   │
│  │  - State management (Zod schemas)                        │   │
│  │  - Async execution with checkpointing                    │   │
│  │  - Streaming & progress updates                          │   │
│  └──────────────────────────────────────────────────────────┘   │
│                              │                                   │
│  ┌──────────────────────────▼───────────────────────────────┐   │
│  │  Integration Layer                                       │   │
│  │  - Agent service                                         │   │
│  │  - File storage service                                  │   │
│  │  - Vector database service                               │   │
│  │  - Tool registry                                         │   │
│  │  - System actions                                        │   │
│  └──────────────────────────────────────────────────────────┘   │
└─────────────────────┬───────────────────────────────────────────┘
                      │
                      ▼
┌─────────────────────────────────────────────────────────────────┐
│                    Data Layer (PostgreSQL)                       │
├─────────────────────────────────────────────────────────────────┤
│  - langgraph_workflows (workflow definitions)                   │
│  - workflow_executions (execution history)                      │
│  - workflow_state_checkpoints (state persistence)               │
└─────────────────────────────────────────────────────────────────┘
```

## Database Schema

### 1. `langgraph_workflows` Table

```sql
CREATE TABLE langgraph_workflows (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER NOT NULL REFERENCES ecosystems(id) ON DELETE CASCADE,
    name VARCHAR(255) NOT NULL,
    slug VARCHAR(255) NOT NULL,
    description TEXT,
    
    -- Workflow definitions
    reactflow_definition JSONB NOT NULL,     -- Visual editor state
    langgraph_definition JSONB NOT NULL,     -- Compiled LangGraph config
    
    -- Execution config
    is_active BOOLEAN DEFAULT true,
    schedule_cron VARCHAR(100),              -- Cron expression for scheduled runs
    timeout_seconds INTEGER DEFAULT 3600,    -- Max execution time
    max_retries INTEGER DEFAULT 3,           -- Retry failed workflows
    
    -- Metadata
    version INTEGER DEFAULT 1,               -- Workflow version number
    created_by_user_id INTEGER REFERENCES users(id),
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW(),
    last_executed_at TIMESTAMP,
    execution_count INTEGER DEFAULT 0,
    
    UNIQUE(ecosystem_id, slug),
    CHECK(timeout_seconds > 0 AND timeout_seconds <= 86400)
);

CREATE INDEX idx_workflows_ecosystem ON langgraph_workflows(ecosystem_id);
CREATE INDEX idx_workflows_active_schedule ON langgraph_workflows(is_active, schedule_cron) 
    WHERE is_active = true AND schedule_cron IS NOT NULL;
```

### 2. `workflow_executions` Table

```sql
CREATE TABLE workflow_executions (
    id SERIAL PRIMARY KEY,
    workflow_id INTEGER NOT NULL REFERENCES langgraph_workflows(id) ON DELETE CASCADE,
    
    -- Execution metadata
    status VARCHAR(50) NOT NULL,  -- pending, running, completed, failed, cancelled
    trigger_type VARCHAR(50) NOT NULL,  -- manual, scheduled, webhook, event
    triggered_by_user_id INTEGER REFERENCES users(id),
    
    -- State & results
    input_state JSONB NOT NULL,           -- Initial workflow input
    output_state JSONB,                   -- Final workflow output
    current_node VARCHAR(255),            -- Last executed node
    execution_trace JSONB,                -- Node-by-node execution log
    checkpoint_data JSONB,                -- LangGraph checkpoint for resume
    
    -- Error handling
    error_message TEXT,
    error_node VARCHAR(255),              -- Node that failed
    retry_count INTEGER DEFAULT 0,
    
    -- Performance metrics
    started_at TIMESTAMP DEFAULT NOW(),
    completed_at TIMESTAMP,
    duration_ms INTEGER,
    nodes_executed INTEGER DEFAULT 0,
    
    CHECK(status IN ('pending', 'running', 'completed', 'failed', 'cancelled'))
);

CREATE INDEX idx_executions_workflow ON workflow_executions(workflow_id);
CREATE INDEX idx_executions_status ON workflow_executions(status, started_at);
CREATE INDEX idx_executions_trigger ON workflow_executions(trigger_type, started_at);
```

### 3. `workflow_node_executions` Table

Detailed execution tracking for each node:

```sql
CREATE TABLE workflow_node_executions (
    id SERIAL PRIMARY KEY,
    execution_id INTEGER NOT NULL REFERENCES workflow_executions(id) ON DELETE CASCADE,
    
    node_id VARCHAR(255) NOT NULL,        -- Node ID from ReactFlow
    node_type VARCHAR(100) NOT NULL,      -- Node type (agent, http, etc.)
    node_label VARCHAR(255),              -- Display name
    
    -- Node execution
    status VARCHAR(50) NOT NULL,          -- pending, running, completed, failed, skipped
    input_state JSONB,                    -- State passed to node
    output_state JSONB,                   -- State returned by node
    error_message TEXT,
    
    -- Timing
    started_at TIMESTAMP DEFAULT NOW(),
    completed_at TIMESTAMP,
    duration_ms INTEGER,
    
    -- Sequence
    execution_order INTEGER,              -- Order in which nodes executed
    
    CHECK(status IN ('pending', 'running', 'completed', 'failed', 'skipped'))
);

CREATE INDEX idx_node_executions_execution ON workflow_node_executions(execution_id, execution_order);
```

### 4. SQLAlchemy Models

```python
# modules/database/models/workflow.py

from sqlalchemy import (
    Column, Integer, String, Text, Boolean, DateTime, JSON, 
    ForeignKey, CheckConstraint, UniqueConstraint
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from modules.database.base import Base


class LangGraphWorkflow(Base):
    """Visual workflow definition using LangGraph"""
    __tablename__ = "langgraph_workflows"
    
    id = Column(Integer, primary_key=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False)
    name = Column(String(255), nullable=False)
    slug = Column(String(255), nullable=False)
    description = Column(Text)
    
    # Workflow definitions
    reactflow_definition = Column(JSON, nullable=False)
    langgraph_definition = Column(JSON, nullable=False)
    
    # Execution config
    is_active = Column(Boolean, default=True)
    schedule_cron = Column(String(100))
    timeout_seconds = Column(Integer, default=3600)
    max_retries = Column(Integer, default=3)
    
    # Metadata
    version = Column(Integer, default=1)
    created_by_user_id = Column(Integer, ForeignKey("users.id"))
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
    last_executed_at = Column(DateTime(timezone=True))
    execution_count = Column(Integer, default=0)
    
    # Relationships
    ecosystem = relationship("Ecosystem", back_populates="workflows")
    created_by = relationship("User")
    executions = relationship("WorkflowExecution", back_populates="workflow", cascade="all, delete-orphan")
    
    # Constraints
    __table_args__ = (
        UniqueConstraint("ecosystem_id", "slug", name="uq_workflow_ecosystem_slug"),
        CheckConstraint("timeout_seconds > 0 AND timeout_seconds <= 86400", name="ck_workflow_timeout"),
    )


class WorkflowExecution(Base):
    """Record of a workflow execution"""
    __tablename__ = "workflow_executions"
    
    id = Column(Integer, primary_key=True)
    workflow_id = Column(Integer, ForeignKey("langgraph_workflows.id", ondelete="CASCADE"), nullable=False)
    
    # Execution metadata
    status = Column(String(50), nullable=False)
    trigger_type = Column(String(50), nullable=False)
    triggered_by_user_id = Column(Integer, ForeignKey("users.id"))
    
    # State & results
    input_state = Column(JSON, nullable=False)
    output_state = Column(JSON)
    current_node = Column(String(255))
    execution_trace = Column(JSON)
    checkpoint_data = Column(JSON)
    
    # Error handling
    error_message = Column(Text)
    error_node = Column(String(255))
    retry_count = Column(Integer, default=0)
    
    # Performance metrics
    started_at = Column(DateTime(timezone=True), server_default=func.now())
    completed_at = Column(DateTime(timezone=True))
    duration_ms = Column(Integer)
    nodes_executed = Column(Integer, default=0)
    
    # Relationships
    workflow = relationship("LangGraphWorkflow", back_populates="executions")
    triggered_by = relationship("User")
    node_executions = relationship("WorkflowNodeExecution", back_populates="execution", cascade="all, delete-orphan")
    
    # Constraints
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed', 'cancelled')",
            name="ck_execution_status"
        ),
    )


class WorkflowNodeExecution(Base):
    """Detailed tracking of individual node executions"""
    __tablename__ = "workflow_node_executions"
    
    id = Column(Integer, primary_key=True)
    execution_id = Column(Integer, ForeignKey("workflow_executions.id", ondelete="CASCADE"), nullable=False)
    
    node_id = Column(String(255), nullable=False)
    node_type = Column(String(100), nullable=False)
    node_label = Column(String(255))
    
    # Node execution
    status = Column(String(50), nullable=False)
    input_state = Column(JSON)
    output_state = Column(JSON)
    error_message = Column(Text)
    
    # Timing
    started_at = Column(DateTime(timezone=True), server_default=func.now())
    completed_at = Column(DateTime(timezone=True))
    duration_ms = Column(Integer)
    
    # Sequence
    execution_order = Column(Integer)
    
    # Relationships
    execution = relationship("WorkflowExecution", back_populates="node_executions")
    
    # Constraints
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed', 'skipped')",
            name="ck_node_execution_status"
        ),
    )
```

## LangGraph Integration

### State Schema Definition

All workflows use a common base state schema that can be extended:

```python
# modules/workflows/state.py

from typing import Any, Dict, List, Optional, Annotated
from pydantic import BaseModel, Field
import operator


class WorkflowState(BaseModel):
    """Base state for all LangGraph workflows"""
    
    # Execution metadata (read-only for nodes)
    workflow_id: int
    execution_id: int
    ecosystem_id: int
    
    # Dynamic state (nodes can read/write)
    state: Annotated[Dict[str, Any], operator.or_] = Field(default_factory=dict)
    
    # Accumulated data (nodes append)
    logs: Annotated[List[str], operator.add] = Field(default_factory=list)
    errors: Annotated[List[Dict[str, Any]], operator.add] = Field(default_factory=list)
    
    # Node outputs (keyed by node_id)
    node_outputs: Annotated[Dict[str, Any], operator.or_] = Field(default_factory=dict)
    
    # Control flow
    current_node: Optional[str] = None
    should_stop: bool = False
    
    class Config:
        arbitrary_types_allowed = True
```

### Node Factory Pattern

Each node type has a factory function that creates a LangGraph node:

```python
# modules/workflows/nodes/base.py

from typing import Callable, Dict, Any
from abc import ABC, abstractmethod
from modules.workflows.state import WorkflowState


class WorkflowNode(ABC):
    """Base class for all workflow node types"""
    
    def __init__(self, node_id: str, config: Dict[str, Any]):
        self.node_id = node_id
        self.config = config
    
    @abstractmethod
    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        """
        Execute the node logic.
        
        Returns:
            Dictionary of state updates to apply
        """
        pass
    
    def to_langgraph_node(self) -> Callable:
        """Convert to LangGraph node function"""
        async def node_func(state: WorkflowState) -> Dict[str, Any]:
            try:
                # Update current node
                updates = {"current_node": self.node_id}
                
                # Execute node logic
                result = await self.execute(state)
                updates.update(result)
                
                # Store node output
                updates["node_outputs"] = {
                    **state.node_outputs,
                    self.node_id: result
                }
                
                # Add success log
                updates["logs"] = [f"✓ Node {self.node_id} completed"]
                
                return updates
                
            except Exception as e:
                # Capture error
                error = {
                    "node_id": self.node_id,
                    "error": str(e),
                    "type": type(e).__name__
                }
                return {
                    "errors": [error],
                    "logs": [f"✗ Node {self.node_id} failed: {str(e)}"],
                    "should_stop": True  # Stop on error
                }
        
        return node_func


# Example node implementation
class AgentCallNode(WorkflowNode):
    """Calls an agent with a message"""
    
    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        from modules.agents.service import AgentService
        
        agent_id = self.config["agent_id"]
        message = self.config["message"]
        
        # Interpolate state variables in message
        message = self._interpolate(message, state)
        
        # Call agent
        agent_service = AgentService()
        response = await agent_service.call_agent(
            agent_id=agent_id,
            ecosystem_id=state.ecosystem_id,
            message=message
        )
        
        # Return state update
        return {
            "state": {
                f"agent_{self.node_id}_response": response["content"]
            }
        }
    
    def _interpolate(self, template: str, state: WorkflowState) -> str:
        """Replace {{state.key}} with actual values"""
        import re
        
        def replace(match):
            key = match.group(1)
            return str(state.state.get(key, f"{{{{MISSING: {key}}}}}"))
        
        return re.sub(r'\{\{state\.(\w+)\}\}', replace, template)
```

### Workflow Compilation

Translate ReactFlow JSON to LangGraph StateGraph:

```python
# modules/workflows/compiler.py

from langgraph.graph import StateGraph, START, END
from modules.workflows.nodes import NODE_REGISTRY
from modules.workflows.state import WorkflowState


class WorkflowCompiler:
    """Compiles ReactFlow definitions into LangGraph StateGraphs"""
    
    def __init__(self, reactflow_definition: dict):
        self.reactflow_def = reactflow_definition
        self.nodes = reactflow_definition["nodes"]
        self.edges = reactflow_definition["edges"]
    
    def compile(self) -> StateGraph:
        """Compile to LangGraph StateGraph"""
        
        # Create graph
        graph = StateGraph(WorkflowState)
        
        # Add nodes
        for node_data in self.nodes:
            node_id = node_data["id"]
            node_type = node_data["data"]["type"]
            node_config = node_data["data"]["config"]
            
            # Get node class from registry
            node_class = NODE_REGISTRY[node_type]
            node = node_class(node_id, node_config)
            
            # Add to graph
            graph.add_node(node_id, node.to_langgraph_node())
        
        # Add edges
        for edge in self.edges:
            source = edge["source"]
            target = edge["target"]
            
            # Handle special START/END nodes
            if source == "start":
                graph.add_edge(START, target)
            elif target == "end":
                graph.add_edge(source, END)
            else:
                graph.add_edge(source, target)
        
        # Add conditional edges
        for node_data in self.nodes:
            if node_data["data"].get("conditional"):
                self._add_conditional_edge(graph, node_data)
        
        return graph.compile()
    
    def _add_conditional_edge(self, graph: StateGraph, node_data: dict):
        """Add conditional routing based on node output"""
        node_id = node_data["id"]
        condition_config = node_data["data"]["conditional"]
        
        def route_func(state: WorkflowState) -> str:
            """Determine next node based on state"""
            condition_key = condition_config["key"]
            routes = condition_config["routes"]
            
            value = state.state.get(condition_key)
            
            for route in routes:
                if self._evaluate_condition(value, route["condition"]):
                    return route["target"]
            
            return condition_config.get("default", END)
        
        graph.add_conditional_edges(
            node_id,
            route_func
        )
    
    def _evaluate_condition(self, value: Any, condition: dict) -> bool:
        """Evaluate a condition expression"""
        operator = condition["operator"]
        compare_value = condition["value"]
        
        operators = {
            "==": lambda a, b: a == b,
            "!=": lambda a, b: a != b,
            ">": lambda a, b: a > b,
            "<": lambda a, b: a < b,
            ">=": lambda a, b: a >= b,
            "<=": lambda a, b: a <= b,
            "in": lambda a, b: a in b,
            "contains": lambda a, b: b in a,
        }
        
        return operators[operator](value, compare_value)
```

## Workflow Execution Engine

```python
# modules/workflows/executor.py

from typing import AsyncIterator, Dict, Any
from datetime import datetime
from sqlalchemy.ext.asyncio import AsyncSession
from langgraph.checkpoint.postgres import PostgresSaver
from modules.workflows.compiler import WorkflowCompiler
from modules.workflows.state import WorkflowState
from modules.database.models.workflow import (
    LangGraphWorkflow, 
    WorkflowExecution, 
    WorkflowNodeExecution
)


class WorkflowExecutor:
    """Executes LangGraph workflows with state persistence"""
    
    def __init__(self, db: AsyncSession):
        self.db = db
        self.checkpointer = PostgresSaver(db.connection())
    
    async def execute_workflow(
        self,
        workflow: LangGraphWorkflow,
        input_state: Dict[str, Any],
        trigger_type: str = "manual",
        triggered_by_user_id: int = None
    ) -> AsyncIterator[Dict[str, Any]]:
        """
        Execute a workflow and stream progress updates.
        
        Yields:
            Progress updates with node execution details
        """
        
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
                config={
                    "configurable": {
                        "thread_id": str(execution.id),
                        "checkpoint_ns": f"workflow_{workflow.id}"
                    }
                },
                stream_mode="updates"
            ):
                execution_order += 1
                
                # Extract node info
                node_id = event.get("current_node")
                node_output = event.get("node_outputs", {}).get(node_id, {})
                
                # Create node execution record
                if node_id:
                    node_exec = WorkflowNodeExecution(
                        execution_id=execution.id,
                        node_id=node_id,
                        node_type="unknown",  # TODO: Get from config
                        status="completed" if not event.get("errors") else "failed",
                        output_state=node_output,
                        execution_order=execution_order,
                        completed_at=datetime.utcnow()
                    )
                    self.db.add(node_exec)
                    await self.db.commit()
                
                # Yield progress
                yield {
                    "execution_id": execution.id,
                    "node_id": node_id,
                    "status": "running",
                    "event": event
                }
                
                # Check for stop condition
                if event.get("should_stop"):
                    break
            
            # Finalize execution
            execution.status = "completed" if not execution.errors else "failed"
            execution.completed_at = datetime.utcnow()
            execution.nodes_executed = execution_order
            await self.db.commit()
            
            yield {
                "execution_id": execution.id,
                "status": execution.status,
                "completed": True
            }
            
        except Exception as e:
            # Mark as failed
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

## Next Steps

1. **Implement Node Library** - See `NODE_LIBRARY.md`
2. **Create API Endpoints** - See `API_REFERENCE.md`
3. **Extend Frontend** - See `FRONTEND_INTEGRATION.md`
4. **Add Seeding** - See `SEEDING.md`
5. **Build Examples** - See `examples/` directory

## Related Documentation

- [Node Library Reference](./NODE_LIBRARY.md)
- [API Reference](./API_REFERENCE.md)
- [Frontend Integration](./FRONTEND_INTEGRATION.md)
- [Seeding Guide](./SEEDING.md)

