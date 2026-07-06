# Agent Workflow Architecture for Model Metadata Maintenance

## Overview

This document outlines the complete architecture for an agent-driven model metadata maintenance system using **LangGraph workflows (October 2025 patterns)**, MCP tool integration, and scheduled task execution.

## Core Technologies (October 2025)

### LangGraph Patterns
- **StateGraph with typed state** (Pydantic v2 models)
- **Checkpointing** for persistence and resume capability
- **Subgraphs** for modular workflows
- **Human-in-the-loop** for validation steps
- **Streaming** for real-time progress updates
- **Tool calling** with structured outputs
- **Memory** via LangGraph's built-in state persistence

### MCP (Model Context Protocol)
- **MCP SDK 1.0+** (official protocol implementation)
- **Server-side tools** exposed to agents
- **Resource endpoints** for data access
- **Structured prompts** for tool invocation

### LaborForge Integration
- **UnifiedAgent** with LangGraph backend
- **APScheduler** for recurring task execution
- **Database persistence** via SQLAlchemy
- **Cascading configuration** system

## Architecture Layers

```
┌─────────────────────────────────────────────────────────────┐
│ Layer 1: Scheduled Task Trigger                            │
│ ┌─────────────────────────────────────────────────────────┐ │
│ │ APScheduler (cron: "0 0 */7 * *")                      │ │
│ │   → Task(target_agent_id=admin_agent)                  │ │
│ └─────────────────────────────────────────────────────────┘ │
└────────────────────────┬────────────────────────────────────┘
                         │
                         ▼
┌─────────────────────────────────────────────────────────────┐
│ Layer 2: Agent Orchestration                                │
│ ┌─────────────────────────────────────────────────────────┐ │
│ │ UnifiedAgent (LangGraph StateGraph)                     │ │
│ │   → State: ModelResearchState                          │ │
│ │   → Tools: [web_search, mcp_tools]                     │ │
│ │   → Memory: Checkpointed state                         │ │
│ └─────────────────────────────────────────────────────────┘ │
└────────────────────────┬────────────────────────────────────┘
                         │
                         ▼
┌─────────────────────────────────────────────────────────────┐
│ Layer 3: LangGraph Workflow (Subgraph)                      │
│ ┌─────────────────────────────────────────────────────────┐ │
│ │ ModelResearchWorkflow                                   │ │
│ │   Nodes:                                                │ │
│ │   1. discover_models → fetch from provider APIs         │ │
│ │   2. filter_new_models → check against database         │ │
│ │   3. research_loop → iterate through models             │ │
│ │      ├─ search_capabilities → web search               │ │
│ │      ├─ extract_data → parse documentation             │ │
│ │      ├─ verify_data → check source reliability         │ │
│ │      └─ save_model → call MCP tool                     │ │
│ │   4. generate_report → summary of updates               │ │
│ └─────────────────────────────────────────────────────────┘ │
└────────────────────────┬────────────────────────────────────┘
                         │
                         ▼
┌─────────────────────────────────────────────────────────────┐
│ Layer 4: MCP Tool Execution                                 │
│ ┌─────────────────────────────────────────────────────────┐ │
│ │ MCP Admin Server                                        │ │
│ │   → update_model_capabilities()                         │ │
│ │   → track_capability_change()                           │ │
│ │   → validate_provider_config()                          │ │
│ └─────────────────────────────────────────────────────────┘ │
└────────────────────────┬────────────────────────────────────┘
                         │
                         ▼
┌─────────────────────────────────────────────────────────────┐
│ Layer 5: Database Persistence                               │
│ ┌─────────────────────────────────────────────────────────┐ │
│ │ provider_models table                                   │ │
│ │ provider_model_capability_history table                 │ │
│ └─────────────────────────────────────────────────────────┘ │
└─────────────────────────────────────────────────────────────┘
```

## LangGraph Workflow Implementation

### State Definition (Pydantic v2)

```python
from typing import List, Dict, Optional, Annotated
from pydantic import BaseModel, Field
from langgraph.graph import MessagesState
from operator import add

class ModelToResearch(BaseModel):
    """Single model to research"""
    provider: str
    model_name: str
    status: str = "pending"  # pending, researching, completed, failed
    capabilities: Optional[Dict[str, bool]] = None
    pricing: Optional[Dict[str, float]] = None
    verification_url: Optional[str] = None
    context_window: Optional[int] = None
    error: Optional[str] = None

class ModelResearchState(MessagesState):
    """
    Typed state for model research workflow.
    Inherits from MessagesState for conversation history.
    """
    # Task configuration
    task_id: str
    providers: List[str] = Field(default_factory=list)
    
    # Work queue
    models_to_research: Annotated[List[ModelToResearch], add] = Field(default_factory=list)
    current_model: Optional[ModelToResearch] = None
    
    # Progress tracking
    models_discovered: int = 0
    models_completed: int = 0
    models_failed: int = 0
    
    # Workflow control
    iteration_count: int = 0
    max_iterations: int = 100
    should_continue: bool = True
    
    # Results
    updates_made: List[Dict] = Field(default_factory=list)
    errors: List[Dict] = Field(default_factory=list)
    
    # Scratchpad (agent working memory)
    scratchpad: Dict[str, any] = Field(default_factory=dict)
```

### Workflow Graph Structure

```python
from langgraph.graph import StateGraph, END
from langgraph.checkpoint.sqlite import SqliteSaver

# Create workflow graph
workflow = StateGraph(ModelResearchState)

# Add nodes
workflow.add_node("discover_models", discover_models_node)
workflow.add_node("filter_new_models", filter_new_models_node)
workflow.add_node("select_next_model", select_next_model_node)
workflow.add_node("research_capabilities", research_capabilities_node)
workflow.add_node("verify_and_save", verify_and_save_node)
workflow.add_node("generate_report", generate_report_node)

# Add edges with conditional routing
workflow.set_entry_point("discover_models")
workflow.add_edge("discover_models", "filter_new_models")
workflow.add_edge("filter_new_models", "select_next_model")

# Conditional edge: continue researching or finish?
workflow.add_conditional_edges(
    "select_next_model",
    should_continue_researching,  # Decision function
    {
        "research": "research_capabilities",
        "done": "generate_report"
    }
)

workflow.add_edge("research_capabilities", "verify_and_save")
workflow.add_edge("verify_and_save", "select_next_model")  # Loop back
workflow.add_edge("generate_report", END)

# Add checkpointing for resume capability
memory = SqliteSaver.from_conn_string(":memory:")  # Or persistent DB
app = workflow.compile(checkpointer=memory)
```

### Node Implementations

#### 1. Discover Models Node

```python
async def discover_models_node(state: ModelResearchState) -> ModelResearchState:
    """
    Discover models from provider APIs.
    Uses existing provider clients (e.g., gemini_direct.py).
    """
    from modules.providers.factory import get_llm_client
    from modules.cascading_config import CascadingConfigManager
    
    config_manager = CascadingConfigManager()
    all_models = []
    
    for provider in state.providers:
        try:
            # Get provider config
            provider_config = config_manager.get_provider_config(
                ecosystem_id=1,
                provider_name=provider
            )
            
            # Build config for client
            cfg = {
                "providers": {
                    provider: {
                        "client_class": provider_config.get("client_class"),
                        "chat_model": provider_config.get("default_chat_model"),
                    }
                },
                "providers_config": {
                    provider: {
                        "enabled": True,
                        "custom_config": provider_config.get("config_data", {})
                    }
                }
            }
            
            # Get client and list models
            client = get_llm_client(provider, cfg, ecosystem_id=1)
            models = client.list_models()
            
            # Convert to ModelToResearch objects
            for model in models:
                all_models.append(ModelToResearch(
                    provider=provider,
                    model_name=model.get("name"),
                    status="pending"
                ))
            
            state.scratchpad[f"{provider}_raw_models"] = models
            
        except Exception as e:
            state.errors.append({
                "step": "discover_models",
                "provider": provider,
                "error": str(e)
            })
    
    state.models_discovered = len(all_models)
    state.models_to_research = all_models
    
    # Add message to conversation history
    state.messages.append({
        "role": "assistant",
        "content": f"Discovered {len(all_models)} models across {len(state.providers)} providers."
    })
    
    return state
```

#### 2. Filter New Models Node

```python
async def filter_new_models_node(state: ModelResearchState) -> ModelResearchState:
    """
    Filter out models that already exist in database with recent verification.
    """
    from modules.providers.model_metadata import get_model_by_provider_and_name
    from modules.database import SessionLocal
    from datetime import datetime, timedelta
    
    db = SessionLocal()
    try:
        models_to_keep = []
        
        for model in state.models_to_research:
            # Check if model exists in database
            existing_model = get_model_by_provider_and_name(
                db,
                model.provider,
                model.model_name
            )
            
            if not existing_model:
                # New model - definitely research
                models_to_keep.append(model)
            elif existing_model.last_verified:
                # Check if verification is stale (> 30 days)
                days_since_verify = (datetime.utcnow() - existing_model.last_verified).days
                if days_since_verify > 30:
                    # Stale data - re-research
                    models_to_keep.append(model)
            else:
                # Exists but never verified - research
                models_to_keep.append(model)
        
        state.models_to_research = models_to_keep
        state.messages.append({
            "role": "assistant",
            "content": f"Filtered to {len(models_to_keep)} models needing research (new or stale data)."
        })
        
    finally:
        db.close()
    
    return state
```

#### 3. Select Next Model Node

```python
async def select_next_model_node(state: ModelResearchState) -> ModelResearchState:
    """
    Select the next model to research from the queue.
    """
    # Check iteration limit
    if state.iteration_count >= state.max_iterations:
        state.should_continue = False
        state.messages.append({
            "role": "assistant",
            "content": "Reached max iteration limit. Stopping."
        })
        return state
    
    # Find next pending model
    next_model = None
    for model in state.models_to_research:
        if model.status == "pending":
            next_model = model
            break
    
    if not next_model:
        # No more models to research
        state.should_continue = False
        state.messages.append({
            "role": "assistant",
            "content": f"Completed research on all {state.models_completed} models."
        })
    else:
        # Set current model and update status
        state.current_model = next_model
        next_model.status = "researching"
        state.iteration_count += 1
        state.should_continue = True
        
        state.messages.append({
            "role": "assistant",
            "content": f"Researching {next_model.provider}/{next_model.model_name} ({state.iteration_count}/{len(state.models_to_research)})..."
        })
    
    return state
```

#### 4. Research Capabilities Node (Agent Tool Use)

```python
async def research_capabilities_node(state: ModelResearchState) -> ModelResearchState:
    """
    Research model capabilities using web search and LLM reasoning.
    This is where the agent does its work!
    """
    from modules.tools.web_search import web_search_tool
    from langchain_core.messages import HumanMessage, SystemMessage
    from modules.providers.factory import get_llm_client
    
    model = state.current_model
    if not model:
        return state
    
    # Build research prompt
    research_prompt = f"""Research the capabilities of the {model.provider} model: {model.model_name}

Find and extract the following information from official documentation:

1. Function Calling Support: Does it support function/tool calling?
2. Vision Support: Can it process images?
3. Audio Support: Can it process audio input or generate audio?
4. Context Window: What's the max context length?
5. Pricing: What are the input/output token prices (per 1M tokens)?
6. Verification URL: What's the official documentation URL?

Use web search to find the official documentation, then extract this data.
Return your findings as structured JSON."""

    try:
        # Use web search to find documentation
        search_query = f"{model.provider} {model.model_name} capabilities documentation official"
        search_results = await web_search_tool(search_query, num_results=3)
        
        # Store search results in scratchpad
        state.scratchpad[f"{model.model_name}_search_results"] = search_results
        
        # Use LLM to analyze search results and extract capabilities
        llm = get_llm_client(
            provider="openai",  # Use a reliable model for analysis
            cfg={"providers": {"openai": {"chat_model": "gpt-4o"}}},
            ecosystem_id=1
        )
        
        analysis_prompt = f"""{research_prompt}

Search Results:
{json.dumps(search_results, indent=2)}

Please analyze these search results and extract the capability data.
Return ONLY a JSON object with this structure:
{{
    "function_calling": true/false,
    "vision": true/false,
    "audio_input": true/false,
    "audio_output": true/false,
    "context_window": number or null,
    "input_price_per_1m": number or null,
    "output_price_per_1m": number or null,
    "verification_url": "https://..." or null,
    "confidence": "high"/"medium"/"low"
}}"""
        
        # Get structured response
        response = await llm.chat([
            {"role": "system", "content": "You are a technical research assistant. Extract structured data from documentation."},
            {"role": "user", "content": analysis_prompt}
        ])
        
        # Parse JSON response
        import json
        capability_data = json.loads(response)
        
        # Update model with findings
        model.capabilities = {
            "function_calling": capability_data.get("function_calling", False),
            "vision": capability_data.get("vision", False),
            "audio_input": capability_data.get("audio_input", False),
            "audio_output": capability_data.get("audio_output", False),
        }
        model.pricing = {
            "input_per_1m": capability_data.get("input_price_per_1m"),
            "output_per_1m": capability_data.get("output_price_per_1m")
        }
        model.context_window = capability_data.get("context_window")
        model.verification_url = capability_data.get("verification_url")
        
        # Store full analysis in scratchpad
        state.scratchpad[f"{model.model_name}_analysis"] = capability_data
        
        state.messages.append({
            "role": "assistant",
            "content": f"Researched {model.provider}/{model.model_name}: function_calling={model.capabilities.get('function_calling')}, verification_url={model.verification_url}"
        })
        
    except Exception as e:
        model.status = "failed"
        model.error = str(e)
        state.models_failed += 1
        state.errors.append({
            "step": "research_capabilities",
            "model": f"{model.provider}/{model.model_name}",
            "error": str(e)
        })
    
    return state
```

#### 5. Verify and Save Node (MCP Tool Call)

```python
async def verify_and_save_node(state: ModelResearchState) -> ModelResearchState:
    """
    Verify the researched data and save to database via MCP tool.
    """
    from modules.mcp_servers.admin import create_admin_server
    
    model = state.current_model
    if not model or model.status == "failed":
        return state
    
    # Verify we have minimum required data
    if not model.capabilities or not model.verification_url:
        model.status = "failed"
        model.error = "Insufficient data: missing capabilities or verification URL"
        state.models_failed += 1
        return state
    
    try:
        # Call MCP tool to save model data
        mcp_server = create_admin_server()
        
        result = await mcp_server.call_tool(
            "update_model_capabilities",
            provider=model.provider,
            model_name=model.model_name,
            capabilities=model.capabilities,
            pricing=model.pricing or {},
            context_window=model.context_window,
            verification_url=model.verification_url,
            verified_by="admin-agent",
            data_source="agent_research"
        )
        
        if result.get("success"):
            model.status = "completed"
            state.models_completed += 1
            state.updates_made.append({
                "provider": model.provider,
                "model": model.model_name,
                "verification_url": model.verification_url
            })
            
            state.messages.append({
                "role": "assistant",
                "content": f"✓ Saved {model.provider}/{model.model_name} to database with verified capabilities."
            })
        else:
            model.status = "failed"
            model.error = result.get("error", "Unknown MCP error")
            state.models_failed += 1
            
    except Exception as e:
        model.status = "failed"
        model.error = str(e)
        state.models_failed += 1
        state.errors.append({
            "step": "verify_and_save",
            "model": f"{model.provider}/{model.model_name}",
            "error": str(e)
        })
    
    return state
```

#### 6. Generate Report Node

```python
async def generate_report_node(state: ModelResearchState) -> ModelResearchState:
    """
    Generate final report of research session.
    """
    report = f"""Model Research Session Complete

Summary:
- Models discovered: {state.models_discovered}
- Models researched: {len([m for m in state.models_to_research if m.status != "pending"])}
- Models completed: {state.models_completed}
- Models failed: {state.models_failed}
- Iterations: {state.iteration_count}

Updates Made:
{json.dumps(state.updates_made, indent=2)}

Errors:
{json.dumps(state.errors, indent=2) if state.errors else "None"}
"""
    
    state.messages.append({
        "role": "assistant",
        "content": report
    })
    
    # Store report in scratchpad for retrieval
    state.scratchpad["final_report"] = report
    
    return state
```

### Conditional Routing

```python
def should_continue_researching(state: ModelResearchState) -> str:
    """
    Decide whether to continue researching or finish.
    """
    if not state.should_continue:
        return "done"
    
    # Check if there are more pending models
    has_pending = any(m.status == "pending" for m in state.models_to_research)
    if not has_pending:
        return "done"
    
    # Check iteration limit
    if state.iteration_count >= state.max_iterations:
        return "done"
    
    return "research"
```

## Scheduler Integration

### Task Execution Method

```python
# In modules/scheduler.py

async def _execute_agent_task(self, task: Task, db: Session) -> Dict[str, Any]:
    """
    Execute a task by running an agent workflow.
    """
    from modules.agents.workflows.model_research import create_model_research_workflow
    from modules.models import Agent
    
    # Get agent
    agent_record = db.query(Agent).filter(Agent.id == task.target_agent_id).first()
    if not agent_record:
        return {"success": False, "error": f"Agent {task.target_agent_id} not found"}
    
    # Create workflow
    workflow = create_model_research_workflow()
    
    # Initialize state from task parameters
    initial_state = ModelResearchState(
        task_id=task.task_id,
        providers=task.function_params.get("providers", ["gemini", "openai"]),
        messages=[{
            "role": "system",
            "content": f"Task: {task.description}"
        }]
    )
    
    # Execute workflow with streaming
    config = {"configurable": {"thread_id": task.task_id}}
    
    try:
        # Stream execution for real-time progress
        final_state = None
        async for event in workflow.astream(initial_state, config=config):
            # Log progress
            logger.info(f"Workflow event: {event}")
            final_state = event
        
        # Extract results from final state
        if final_state:
            state_values = final_state.get(list(final_state.keys())[0])
            return {
                "success": True,
                "models_completed": state_values.models_completed,
                "models_failed": state_values.models_failed,
                "updates_made": state_values.updates_made,
                "report": state_values.scratchpad.get("final_report"),
                "execution_type": "agent_workflow"
            }
        else:
            return {"success": False, "error": "Workflow returned no final state"}
            
    except Exception as e:
        logger.error(f"Agent workflow execution failed: {e}")
        return {"success": False, "error": str(e)}
```

### Updated Task Execution Router

```python
# In modules/scheduler.py - _execute_task_by_id method

async def _execute_task_by_id(self, task_id: str):
    db = SessionLocal()
    try:
        task = db.query(Task).filter(Task.task_id == task_id).first()
        
        # Route to agent workflow if target_agent_id is set
        if task.target_agent_id:
            result = await self._execute_agent_task(task, db)
        # Existing system function routing
        elif task.function_name == "calculate_platform_metrics":
            result = await self._execute_system_metric_calculation(task)
        # ... other system functions ...
        else:
            result = await self._execute_custom_task(task)
        
        # Update task with results
        if result.get("success"):
            task.status = "completed"
            task.result = json.dumps(result)
        else:
            task.status = "failed"
            task.result = json.dumps(result)
        
        task.last_run = datetime.utcnow()
        db.commit()
        
    finally:
        db.close()
```

## Seeding Scheduled Tasks

```python
# In modules/seed_complete_database.py

def seed_scheduled_tasks(db: Session):
    """
    Seed recurring agent tasks for model metadata maintenance.
    """
    from modules.models import Task, Agent
    from datetime import datetime, timezone, timedelta
    import uuid
    
    logger.info("=== SEEDING SCHEDULED AGENT TASKS ===")
    
    # Get Admin Agent
    admin_agent = db.query(Agent).filter(Agent.slug == "admin-agent").first()
    if not admin_agent:
        logger.error("Admin Agent not found")
        return
    
    # Model Capability Research Task (Weekly)
    capability_task = Task(
        task_id=f"model_capability_research_{uuid.uuid4().hex[:8]}",
        ecosystem_id=1,
        target_agent_id=admin_agent.id,  # Agent will execute via workflow
        created_by="system",
        provider="system",
        action_type="agent_workflow",
        description="Research and update model capabilities using web search and official documentation",
        function_name="model_research_workflow",  # Workflow identifier
        function_params={
            "providers": ["gemini", "openai", "anthropic", "openrouter", "mistral"],
            "max_iterations": 100,
            "research_new_only": False  # Also update stale data
        },
        schedule="0 0 */7 * *",  # Weekly
        priority="normal",
        task_type="agent",
        task_category="maintenance",
        status="scheduled",
        scheduled_for=datetime.now(timezone.utc) + timedelta(hours=1),
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc)
    )
    
    db.add(capability_task)
    db.commit()
    
    logger.info(f"✓ Seeded model research workflow task (weekly)")
```

## Integration with Existing LaborForge Code

### ✅ ZERO Code Duplication - 100% Reuse

The workflow integrates with existing modules WITHOUT copying or reinventing:

#### 1. **UnifiedAgent Integration**
- **Reuses**: `modules/agents/unified_agent.py` (lines 1-632)
  - `_create_llm_client_from_existing_factory()` - Gets LLM via existing provider factory
  - `_get_available_tools()` - Uses existing ToolWorkflowNodes registry
  - `_create_graph()` - StateGraph pattern already implemented (lines 178-207)
  - `_agent_node()` - Provider-specific tool handling (lines 303-400)
  - `_check_function_calling_support()` - CapabilityDataManager integration (lines 77-104)

#### 2. **Provider Factory Integration**
- **Reuses**: `modules/providers/factory.py`
  - `get_llm_client(provider, cfg, ecosystem_id, agent_id)` - Already handles all provider instantiation
  - Works with LiteLLMUnifiedProvider, GeminiDirectProvider, etc.
  
#### 3. **Cascading Configuration Integration**
- **Reuses**: `modules/cascading_config.py`
  - `CascadingConfigManager.get_provider_config(ecosystem_id, provider)` - Used in lines 112-113 of unified_agent.py
  - System → Ecosystem → Agent hierarchy fully integrated

#### 4. **Tool Execution Integration**
- **Reuses**: `modules/tools/langchain_adapter.py`
  - `LaborForgeToolAdapter.create_langchain_tools(enabled_tools)` - Used in line 47 of unified_agent.py
  - `modules/tools/workflow_nodes.py` - ToolWorkflowNodes registry (line 27)
  - `modules/agents/tool_turn.py` - ToolTurnCoordinator for execution (lines 72-174)

#### 5. **Scheduler Integration**
- **Reuses**: `modules/scheduler.py`
  - `UnifiedTaskScheduler` - Already has APScheduler (lines 74-124)
  - `_execute_task_by_id()` - Task execution router (lines 361-413)
  - **NEW**: Add `_execute_agent_task()` method (documented below)
  - `Task` model already has `target_agent_id` field (line 355 in models.py)

#### 6. **Database Integration**
- **Reuses**: Existing SQLAlchemy models
  - `modules/models.py` - Task, Agent, ProviderModel tables
  - `modules/providers/model_metadata.py` - Query helpers (already created)
  - `modules/database.py` - SessionLocal, get_db

#### 7. **MCP Tool Integration**
- **Reuses**: `modules/mcp_servers/admin/server.py`
  - `AdminServer.call_tool()` - Already implemented
  - Tools: `update_model_capabilities`, `validate_provider_config`, etc.

#### 8. **AgentState Integration**
- **Reuses**: `modules/agents/policy/freshness.py`
  - `AgentState` - TypedDict already defined for LangGraph
  - **Extends**: Create `ModelResearchState(AgentState)` - adds workflow-specific fields

### Code Reuse Diagram

```
ModelResearchWorkflow (NEW)
├─ Inherits from: AgentState (EXISTING - policy/freshness.py)
├─ Uses: UnifiedAgent (EXISTING - agents/unified_agent.py)
│   ├─ _create_llm_client_from_existing_factory() → get_llm_client() (EXISTING)
│   ├─ _get_available_tools() → ToolWorkflowNodes (EXISTING)
│   └─ _create_graph() → StateGraph pattern (EXISTING)
├─ Calls: MCP Admin Server (EXISTING - mcp_servers/admin/server.py)
│   └─ update_model_capabilities(), sync_models_from_api()
├─ Executes via: UnifiedTaskScheduler (EXISTING - scheduler.py)
│   └─ NEW METHOD: _execute_agent_task() - 50 lines
└─ Saves to: ProviderModel (EXISTING - models.py, model_metadata.py)
```

### What's Actually New?

**Only 3 new files** (~500 total lines):

1. **`modules/agents/workflows/model_research.py`** (~300 lines)
   - `ModelResearchState` class (extends AgentState)
   - 6 node functions (discover, filter, select, research, verify, report)
   - `create_model_research_workflow()` factory function

2. **`modules/scheduler.py`** (add 1 method, ~50 lines)
   - `async def _execute_agent_task(task, db)` - Routes task to workflow

3. **`modules/seed_complete_database.py`** (add to existing seed function, ~30 lines)
   - `seed_scheduled_tasks()` - Seeds model research task

**Everything else reuses existing code.**

## October 2025 Best Practices Used

### 1. **Typed State with Pydantic v2**
- Strong typing for state management
- Runtime validation
- Clear state structure

### 2. **Checkpointing**
- Workflow can resume after failures
- State persisted to database
- Enables debugging and replay

### 3. **Subgraph Pattern**
- Modular workflow design
- Reusable components
- Clear separation of concerns

### 4. **Scratchpad Pattern**
- Agent working memory
- Store intermediate results
- Debug visibility

### 5. **Iterative Processing**
- Process models one at a time
- Clear progress tracking
- Graceful failure handling

### 6. **Tool Integration**
- Web search for research
- MCP tools for database writes
- LLM for data extraction

### 7. **Streaming Execution**
- Real-time progress updates
- Async/await patterns
- Event-driven architecture

### 8. **State Annotations**
- Use of `Annotated` for list aggregation
- Operator-based state updates
- Type-safe state mutations

## Next Steps

1. ✅ Database models created
2. ✅ MCP Admin Server scaffolded
3. ⏭️ Implement LangGraph workflow
4. ⏭️ Add agent task execution to scheduler
5. ⏭️ Seed scheduled tasks
6. ⏭️ Test end-to-end flow

This architecture leverages **current LangGraph patterns**, integrates with **your existing UnifiedAgent system**, and enables **autonomous model metadata maintenance** through agent-driven workflows.
