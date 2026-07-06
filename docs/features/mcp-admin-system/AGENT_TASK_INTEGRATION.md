# Agent-Driven MCP Task Integration Analysis

## Overview

This document analyzes how to integrate the MCP Admin Server with the existing task scheduling system so that agents automatically maintain model metadata through scheduled tasks.

## Current Task Scheduling Architecture

### Key Components

**1. Task Model** (`modules/models.py`)
```python
class Task(Base):
    task_id = Column(String, unique=True, nullable=False)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"))
    target_agent_id = Column(Integer, ForeignKey("agents.id"))  # Which agent executes this
    function_name = Column(String, nullable=True)  # What function to call
    function_params = Column(JSON, default={})     # Parameters for the function
    schedule = Column(String, nullable=True)        # Cron expression (e.g., "0 0 */7 * *")
    status = Column(String, default="scheduled")
    task_type = Column(String, default="business")  # "system", "agent", "ecosystem", etc.
    priority = Column(String, default="normal")
```

**2. UnifiedTaskScheduler** (`modules/scheduler.py`)
- Uses APScheduler for task execution
- Loads tasks from database on startup
- Executes tasks based on `function_name` field
- Has execution methods for specific functions:
  - `_execute_system_metric_calculation()`
  - `_execute_system_health_check()`
  - `_execute_rag_document_processing()`
  - `_execute_custom_task()` (fallback)

**3. Task Execution Flow**
```
Startup → Scheduler loads tasks from DB
       ↓
APScheduler triggers task based on schedule
       ↓
_execute_task_by_id(task_id)
       ↓
Looks up function_name
       ↓
Calls specific execution method
       ↓
Updates task status & result
```

### Issues with Current System

1. **No Agent Execution**: Tasks with `target_agent_id` are NOT currently executed by calling the agent
   - Scheduler calls system functions directly
   - Agent field is populated but **not used** for execution
   - This is likely **incomplete/dead code**

2. **No MCP Integration**: No mechanism to:
   - Give agents access to MCP tools
   - Have agents invoke MCP server methods
   - Pass tool responses back to agents

3. **Hardcoded Execution**: Every function needs a dedicated execution method
   - `_execute_system_metric_calculation()` - specific to metrics
   - `_execute_rag_document_processing()` - specific to RAG
   - No generic "execute agent with prompt" mechanism

## Proposed Integration Architecture

### Option 1: Agent-Driven Task Execution (Recommended)

**Concept**: Tasks with `target_agent_id` should invoke the agent with a prompt that describes what to do.

```python
# In modules/scheduler.py
async def _execute_task_by_id(self, task_id: str):
    """Execute a task, routing to agent if target_agent_id is set."""
    db = SessionLocal()
    try:
        task = db.query(Task).filter(Task.task_id == task_id).first()
        
        # NEW: If task has target_agent_id, execute via agent
        if task.target_agent_id:
            result = await self._execute_agent_task(task, db)
        # Existing: System function execution
        elif task.function_name == "calculate_platform_metrics":
            result = await self._execute_system_metric_calculation(task)
        # ... other system functions ...
        else:
            result = await self._execute_custom_task(task)
    finally:
        db.close()
```

**New Method**:
```python
async def _execute_agent_task(self, task: Task, db: Session) -> Dict[str, Any]:
    """
    Execute a task by invoking an agent with a prompt.
    The agent can use MCP tools to complete the task.
    """
    from modules.agents.unified_agent import UnifiedAgent
    from modules.models import Agent
    
    # Get the agent
    agent_record = db.query(Agent).filter(Agent.id == task.target_agent_id).first()
    if not agent_record:
        return {"success": False, "error": f"Agent {task.target_agent_id} not found"}
    
    # Build the prompt from task description + parameters
    prompt = f"""You are assigned a scheduled task:

Task: {task.description}

Function: {task.function_name}
Parameters: {json.dumps(task.function_params, indent=2)}

Please execute this task using the available MCP tools. Return the results in JSON format."""
    
    # Initialize the agent
    agent = UnifiedAgent(
        agent_id=agent_record.id,
        ecosystem_id=task.ecosystem_id,
        db=db
    )
    
    # Execute the agent
    try:
        response = await agent.invoke({"messages": [{"role": "user", "content": prompt}]})
        
        # Extract result from agent's response
        result = {
            "success": True,
            "agent_response": response.get("messages", [])[-1].get("content"),
            "execution_type": "agent"
        }
        
        return result
        
    except Exception as e:
        logger.error(f"Agent task execution failed: {e}")
        return {"success": False, "error": str(e), "execution_type": "agent"}
```

### Option 2: Direct MCP Tool Invocation (Simpler, More Limited)

**Concept**: Tasks call MCP tools directly without agent reasoning.

```python
async def _execute_mcp_tool_task(self, task: Task) -> Dict[str, Any]:
    """
    Execute an MCP tool directly.
    Assumes function_name maps to an MCP tool name.
    """
    from modules.mcp_servers.admin import create_admin_server
    
    # Create MCP server
    mcp_server = create_admin_server()
    
    # Call the tool
    try:
        result = await mcp_server.call_tool(
            task.function_name,
            **task.function_params
        )
        return {"success": True, "result": result, "execution_type": "mcp_direct"}
    
    except Exception as e:
        logger.error(f"MCP tool execution failed: {e}")
        return {"success": False, "error": str(e)}
```

## Seeding the Model Metadata Task

### Where to Seed

**File**: `modules/seed_complete_database.py` (or create `modules/seed_scheduled_tasks.py`)

**Function**: `seed_scheduled_tasks(db: Session)`

**Called from**: `seed_complete_database()` after agents are seeded

### Implementation

```python
def seed_scheduled_tasks(db: Session):
    """
    Seed recurring scheduled tasks for system maintenance.
    Called during database initialization.
    """
    from modules.models import Task, Agent
    from datetime import datetime, timezone, timedelta
    import uuid
    
    logger.info("=== SEEDING SCHEDULED TASKS ===")
    
    # Get the Admin Agent (must exist from agent seeding)
    admin_agent = db.query(Agent).filter(Agent.slug == "admin-agent").first()
    if not admin_agent:
        logger.error("Admin Agent not found - cannot create scheduled tasks")
        return
    
    # Task 1: Model Capability Research (Weekly)
    capability_research_task = Task(
        task_id=f"model_capability_research_{uuid.uuid4().hex[:8]}",
        ecosystem_id=1,  # System ecosystem
        target_agent_id=admin_agent.id,  # Assign to Admin Agent
        created_by="system",
        provider="system",
        action_type="mcp_tool",
        description="Research and update model capabilities from provider APIs and documentation",
        function_name="sync_models_from_api",  # MCP tool name
        function_params={
            "providers": ["gemini", "openai", "anthropic", "openrouter", "mistral"],
            "research_new_models": True,
            "update_existing": True
        },
        schedule="0 0 */7 * *",  # Every 7 days at midnight
        priority="normal",
        task_type="agent",  # Agent will execute this
        task_category="maintenance",
        status="scheduled",
        scheduled_for=datetime.now(timezone.utc) + timedelta(hours=1),  # First run in 1 hour
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc)
    )
    
    db.add(capability_research_task)
    logger.info(f"✓ Created task: Model Capability Research (every 7 days)")
    
    # Task 2: Provider Configuration Validation (Daily)
    provider_validation_task = Task(
        task_id=f"provider_validation_{uuid.uuid4().hex[:8]}",
        ecosystem_id=1,
        target_agent_id=admin_agent.id,
        created_by="system",
        provider="system",
        action_type="mcp_tool",
        description="Validate provider configurations and API connectivity",
        function_name="validate_provider_config",
        function_params={
            "providers": "all",
            "ecosystem_id": 1
        },
        schedule="0 2 * * *",  # Daily at 2 AM
        priority="normal",
        task_type="agent",
        task_category="maintenance",
        status="scheduled",
        scheduled_for=datetime.now(timezone.utc) + timedelta(hours=2),
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc)
    )
    
    db.add(provider_validation_task)
    logger.info(f"✓ Created task: Provider Validation (daily)")
    
    # Task 3: Model Pricing Update (Weekly, offset from capability research)
    pricing_update_task = Task(
        task_id=f"model_pricing_update_{uuid.uuid4().hex[:8]}",
        ecosystem_id=1,
        target_agent_id=admin_agent.id,
        created_by="system",
        provider="system",
        action_type="mcp_tool",
        description="Update model pricing data from provider APIs and billing endpoints",
        function_name="update_model_pricing",
        function_params={
            "providers": ["gemini", "openai", "anthropic"],
            "source": "billing_api"
        },
        schedule="0 12 */7 * *",  # Every 7 days at noon (offset from capability research)
        priority="low",
        task_type="agent",
        task_category="maintenance",
        status="scheduled",
        scheduled_for=datetime.now(timezone.utc) + timedelta(hours=12),
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc)
    )
    
    db.add(pricing_update_task)
    logger.info(f"✓ Created task: Model Pricing Update (every 7 days)")
    
    db.commit()
    logger.info("=== SCHEDULED TASKS SEEDED SUCCESSFULLY ===")
```

### Integration into Complete Seeding

**File**: `modules/seed_complete_database.py`

```python
def seed_complete_database():
    """Seed the complete database with all initial data."""
    db = SessionLocal()
    try:
        # ... existing seeding steps ...
        
        # Step 7: Seed agents (must come before scheduled tasks)
        logger.info("Step 7: Seeding agents...")
        agents_result = seed_agents(db)
        
        # NEW Step 8: Seed scheduled tasks (AFTER agents exist)
        logger.info("Step 8: Seeding scheduled tasks...")
        seed_scheduled_tasks(db)
        
        # ... rest of seeding ...
        
    finally:
        db.close()
```

## Agent Configuration for MCP Access

### Admin Agent Requirements

The Admin Agent must be configured with:

**1. MCP Server Access** (Future: MCP server registry)
```yaml
# In imports/system/agents.yaml
- slug: admin-agent
  name: Admin Agent
  ecosystem_id: 1
  system_prompt: |
    You are the Admin Agent responsible for maintaining the LaborForge platform.
    
    Your responsibilities include:
    - Researching new model capabilities by reading provider documentation
    - Validating provider configurations and API connectivity
    - Updating model pricing data from official sources
    - Maintaining accurate capability data for conversation routing
    
    You have access to MCP Admin Server tools:
    - update_model_capabilities: Update capability data for a model
    - sync_models_from_api: Fetch models from a provider API
    - validate_provider_config: Check provider configuration
    - audit_capability_changes: Review recent capability updates
    
    When assigned a task:
    1. Use the appropriate MCP tool to gather data
    2. If researching new models, use web search to find official documentation
    3. Verify all capability data with official source URLs
    4. Update the database using MCP tools
    5. Return a summary of what was updated
  
  tools_enabled:
    - web_search
    - mcp_admin_server  # NEW: MCP server access
  
  mcp_servers:  # NEW: MCP server configuration
    - server_id: admin-server
      server_path: modules.mcp_servers.admin.server:AdminServer
      enabled: true
```

**2. Tool Capability**
- Must support calling MCP tools (not just LangChain tools)
- Needs integration between LangGraph agent and MCP server

## Missing Pieces / Issues

### 1. **Agent MCP Integration Missing**
**Problem**: Agents cannot currently call MCP tools
**Status**: Not implemented
**Fix Needed**: 
- Add MCP tool wrapper to agent's tool registry
- Convert MCP tool schemas to LangChain tool format
- Handle MCP tool invocation from agent

### 2. **Task Agent Execution Missing**
**Problem**: Scheduler doesn't execute tasks via agents
**Status**: Incomplete/dead code (target_agent_id exists but unused)
**Fix Needed**:
- Implement `_execute_agent_task()` in scheduler
- Route tasks with target_agent_id to agent execution
- Pass task description as agent prompt

### 3. **Scheduled Task Seeding Missing**
**Problem**: No seeding of recurring tasks during installation
**Status**: Not implemented
**Fix Needed**:
- Create `seed_scheduled_tasks()` function
- Call from `seed_complete_database()`
- Add to installer/launcher reset flow

### 4. **MCP Server Registry Missing**
**Problem**: No way to register/configure MCP servers per agent
**Status**: Future work
**Current Workaround**: Hardcode MCP server access in agent initialization

## Recommended Implementation Path

### Phase 1: Direct MCP Tool Execution (Simpler, Gets It Working)
1. Create `_execute_mcp_tool_task()` in scheduler
2. Route tasks with `function_name` starting with "mcp:" to MCP execution
3. Seed tasks that call MCP tools directly (no agent reasoning)
4. Test with `sync_models_from_api` task

**Advantages**:
- Simple implementation
- Works immediately
- No agent integration needed

**Disadvantages**:
- No agent reasoning/research
- Can't use web search to find documentation
- Manual parameter configuration required

### Phase 2: Agent-Driven Execution (Fuller Vision)
1. Implement `_execute_agent_task()` in scheduler
2. Create MCP tool wrappers for agents
3. Configure Admin Agent with MCP access
4. Seed tasks that describe what to do (agent figures out how)
5. Agent uses web search + MCP tools to complete task

**Advantages**:
- Agent can research new models autonomously
- Can verify data from official sources
- More intelligent/adaptive

**Disadvantages**:
- More complex implementation
- Requires agent MCP integration
- Higher token costs

## Recommendation

**Start with Phase 1** (Direct MCP tool execution):
- Fastest path to working system
- Can seed the database without manual intervention
- Provides immediate value

**Then evolve to Phase 2** (Agent-driven):
- Once MCP tool integration is complete
- When agent MCP wrapper is implemented
- Enables true autonomous maintenance

## Action Items

### Immediate (Phase 1)
1. ✅ Create MCP Admin Server (done)
2. ✅ Add database models (done)
3. ⏭️ Implement `_execute_mcp_tool_task()` in scheduler
4. ⏭️ Create `seed_scheduled_tasks()` function
5. ⏭️ Add to `seed_complete_database()`
6. ⏭️ Test scheduled task execution

### Future (Phase 2)
1. Create MCP tool wrapper for agents
2. Implement agent MCP integration
3. Update `_execute_agent_task()` method
4. Update Admin Agent configuration
5. Update scheduled tasks to use agent execution

## Summary

The task scheduling infrastructure exists but needs:
1. **MCP tool execution method** in scheduler
2. **Scheduled task seeding** during installation
3. **Agent MCP integration** (future) for autonomous operation

The fastest path is **direct MCP tool invocation** from scheduled tasks, which can be upgraded later to **agent-driven execution** once agent MCP integration is complete.
