# Meta-System Bootstrapping: Development Roadmap

## 🎯 **VISION: Self-Aware, Self-Initializing Agent Ecosystem**

**Core Concept**: The system doesn't seed fake conversations. Instead, **Admin Agent (agent 1) sends a "system online" message to each system agent**, creating real, active conversations that agents experience and remember. These conversations serve as both onboarding and persistent context.

**Philosophy**: Treat the system as a meta-system where:
- System initialization is a **real event** agents experience
- Agents have **awareness of their active conversations** via system tools
- Memory persistence and retrieval are **triggered by real interactions**
- Agents **bootstrap themselves** through actual communication
- The system is **self-documenting** through agent memories

---

## 🛠️ **SELF-ANALYSIS TOOLS ARCHITECTURE**

### **Core Concept: System Introspection**

Agents need to understand the technical nature of the stack and make informed decisions based on **actual system state**, not assumptions. This requires a comprehensive set of **self-analysis tools** that allow agents to query system architecture, providers, capabilities, and ecosystem configuration.

### **Two-Tier Permission Model**

| Tool Category | Admin Agent (Ecosystem 1) | Ecosystem Agents | Configurable |
|---------------|---------------------------|------------------|--------------|
| **System-Level Analysis** | ✅ Full Access | ❌ No Access | No (security) |
| **Ecosystem-Level Analysis** | ✅ Full Access | ✅ Restricted Access | Yes (per ecosystem) |

---

### **System-Level Self-Analysis Tools** 🔒

**Permission**: Admin agents only (ecosystem 1)  
**Purpose**: System administration, health monitoring, cross-ecosystem coordination

| Tool | Returns | Use Case |
|------|---------|----------|
| `get_system_architecture()` | Tech stack, versions, Docker containers, services | Bootstrap task description, system diagnostics |
| `get_all_providers()` | All provider configs (LLM, storage, vector, email) | Provider audit, capability assessment |
| `get_all_ecosystems()` | All ecosystems, settings, agent counts | Multi-ecosystem coordination |
| `get_all_agents()` | All agents across all ecosystems | Agent discovery, onboarding, system audit |
| `get_system_capabilities()` | Available features, tools, workflows | Feature discovery, onboarding |
| `get_system_health()` | Service status, resource usage, errors | Health checks, diagnostics |
| `get_deployment_info()` | Cloud vs local, version, environment | Context-aware system messages |

---

### **Ecosystem-Level Self-Analysis Tools** 🌐

**Permission**: All agents (limited to their ecosystem)  
**Purpose**: Context awareness, peer collaboration, self-improvement

| Tool | Returns | Configurable | Use Case |
|------|---------|--------------|----------|
| `get_my_ecosystem_info()` | Ecosystem details, settings, config | No | Context awareness |
| `get_ecosystem_agents()` | Agents in the same ecosystem | **Yes** (`allow_agent_discovery`) | Peer awareness, collaboration |
| `get_ecosystem_providers()` | Providers configured for ecosystem | **Yes** (`allow_provider_visibility`) | Provider selection, capabilities |
| `get_my_permissions()` | Agent's capabilities, permissions, limits | No | Self-awareness, capability checks |
| `get_my_active_conversations()` | Agent's active conversations | No | Conversation awareness, coordination |

**Configuration** (per ecosystem settings):
```yaml
ecosystem_settings:
  allow_agent_discovery: true  # Agents can see other agents in ecosystem
  allow_provider_visibility: true  # Agents can see provider configs
  agent_collaboration_mode: "full"  # full | restricted | none
```

---

## 📊 **CURRENT STATE (What We Have)**

### **Existing Infrastructure** ✅

1. **System Agents** (Ecosystem 1):
   - Admin Agent (ID 1) - System administrator
   - Orchestrator (ID 4) - Multi-agent coordination
   - Data Retriever (ID 9) - Information gathering
   - Summarizer (ID 10) - Analysis and synthesis
   - Agent Architect (ID 12) - Agent design
   - Interfacer (ID 16) - User interface assistance

2. **Memory System** ✅:
   - `save_memory()` - Persist information
   - `recall_memory()` - Retrieve past context
   - `list_my_memories()` - Browse stored memories
   - `update_memory()` / `delete_memory()` - Manage memories

3. **Agential Workflow Tools** ✅:
   - `create_agent_task()` - Create tasks for agents
   - `start_agent_conversation()` - Initiate agent-to-agent conversations
   - Task orchestration and cascading

4. **Conversation System** ✅:
   - Multi-agent conversations (supervised, network, mixed)
   - LangGraph workflows
   - Message persistence
   - Conversation metadata and participants

5. **Scheduled Tasks** ✅:
   - APScheduler integration
   - Self-test tasks (health checks, multi-agent chats)
   - Conversation executor (runs multi-agent turns)
   - **Task Executor** (picks up pending tasks, assigns to agents)

### **Current Seeding Approach** ❌ (What's Wrong):
```python
# seed_multi_agent_test_conversations.py
user_msg = Message(
    content="I'm having trouble uploading documents..." # FICTIONAL
)
agent_msg = Message(
    content="I can help with that! A 413 error means..." # HARDCODED
)
```

**Problems**:
- ❌ Fictional scenarios (no actual problem)
- ❌ Hardcoded agent responses (not agential)
- ❌ Misaligned with system state ("just came online")
- ❌ Demos, not real interactions

---

## 🚀 **PHASE 1: Basic Meta-System Bootstrapping (Task-Based)**

**Goal**: Seed a bootstrap task for Admin Agent that uses self-analysis tools to discover agents and write personalized onboarding messages.

**Key Innovation**: Even Admin Agent's messages are **dynamically generated by its LLM**, not hardcoded. The task description is populated with real system metadata using self-analysis tools.

### **1.1 Dynamic Bootstrap Task Creation** (Week 1)

**What Changes**:
```python
# modules/seed_system_bootstrap_task.py (NEW)

from modules.tools.system_analysis import (
    get_system_architecture,
    get_all_providers,
    get_all_agents,
    get_system_capabilities,
    get_deployment_info
)

def seed_system_bootstrap_task(db: Session) -> Task:
    """
    Seed a system bootstrap task for Admin Agent.
    Task description is dynamically generated using self-analysis tools.
    
    Admin Agent will:
    1. Read task description (contains real system metadata)
    2. Use tools to discover agents
    3. Generate personalized onboarding messages using its LLM
    4. Create conversations with each agent
    """
    admin_agent = db.query(Agent).filter(
        Agent.ecosystem_id == 1,
        Agent.slug == "admin-agent"
    ).first()
    
    if not admin_agent:
        raise ValueError("Admin Agent not found in ecosystem 1")
    
    # Use self-analysis tools to build task context
    architecture = get_system_architecture()
    providers = get_all_providers(db)
    system_agents = get_all_agents(db, ecosystem_id=1)
    capabilities = get_system_capabilities()
    deployment = get_deployment_info()
    
    # Format system metadata for task description
    provider_summary = _format_provider_summary(providers)
    agent_summary = _format_agent_summary(system_agents)
    tool_summary = _format_tool_summary(capabilities.get("agent_tools", []))
    
    # Build dynamic task description
    task_description = f"""
System Initialization Task - Critical Priority

SYSTEM CONTEXT (Auto-Generated from Self-Analysis):

=== ARCHITECTURE ===
Backend: {architecture['backend']['framework']} {architecture['backend']['version']} (Python {architecture['backend']['python_version']})
Frontend: {architecture['frontend']['framework']} {architecture['frontend']['version']} (Build: {architecture['frontend']['build_tool']})
Database: {architecture['database']['type']} {architecture['database']['version']} (ORM: {architecture['database']['orm']})
Vector DB: {architecture['vector_db']['type']} {architecture['vector_db']['version']}
Agent Runtime: {architecture['agent_runtime']['framework']} (LLM Router: {architecture['agent_runtime']['llm_router']})
Deployment: {deployment['type']} ({deployment['environment']})

=== CONFIGURED PROVIDERS ===
{provider_summary}

=== SYSTEM AGENTS DISCOVERED ===
{agent_summary}

=== AVAILABLE TOOLS ===
{tool_summary}

=== YOUR TASK ===

The LaborForge system has just completed initial database seeding and is now online.

Your responsibility: Onboard each system agent listed above (except yourself).

For each agent:
1. Review their role, capabilities, and typical responsibilities
2. Use start_agent_conversation() to create a 1-on-1 onboarding conversation
3. Write a personalized message that:
   - Welcomes them to the system
   - Explains their specific role and how it fits into the broader system
   - Describes the current system state using the architecture context above
   - Highlights relevant tools they have access to
   - Encourages them to save their purpose using save_memory()
   - Offers to answer any questions

Guidelines:
- Tailor each message to the agent's specific role (e.g., Data Retriever gets different content than Summarizer)
- Use actual system metadata from the context above
- Be warm, informative, and specific
- Help each agent understand their purpose and value

Tools Available During Execution:
- get_system_health(): Check current system status
- get_all_agents(): Refresh agent list if needed
- start_agent_conversation(): Create onboarding conversation
- save_memory(): Document your bootstrap process

Time Limit: Complete within 30 minutes of system startup.

Expected Outcome: Each system agent has an active onboarding conversation and understands their role.
    """
    
    # Create the bootstrap task
    bootstrap_task = Task(
        task_id=f"TASK-bootstrap-{uuid.uuid4().hex[:8]}",
        ecosystem_id=1,
        agent_id=admin_agent.id,
        title="System Agent Onboarding",
        description=task_description,
        category="system",
        priority="critical",
        status="pending",
        scheduled_for=datetime.utcnow() + timedelta(minutes=1),  # Execute 1 min after seeding
        metadata={
            "bootstrap": True,
            "auto_generated": True,
            "system_snapshot": {
                "architecture": architecture,
                "provider_count": len(providers),
                "agent_count": len(system_agents),
                "seeded_at": datetime.utcnow().isoformat()
            }
        },
        created_at=datetime.utcnow()
    )
    
    db.add(bootstrap_task)
    db.commit()
    
    logger.info(f"System bootstrap task created: {bootstrap_task.task_id}")
    logger.info(f"Admin Agent will execute in 1 minute via task executor")
    
    return bootstrap_task


def _format_provider_summary(providers: List[Dict]) -> str:
    """Format provider list for task description."""
    by_type = {}
    for p in providers:
        ptype = p['provider_type']
        if ptype not in by_type:
            by_type[ptype] = []
        by_type[ptype].append(f"  - {p['provider_name']} ({'default' if p['is_default'] else 'available'})")
    
    lines = []
    for ptype, items in by_type.items():
        lines.append(f"{ptype.upper()}:")
        lines.extend(items)
    
    return "\n".join(lines)


def _format_agent_summary(agents: List[Dict]) -> str:
    """Format agent list for task description."""
    lines = []
    for agent in agents:
        if agent['slug'] == 'admin-agent':
            continue  # Don't list self
        lines.append(f"- {agent['name']} (ID: {agent['id']}, Role: {agent['role']})")
        lines.append(f"  Capabilities: {', '.join(agent['capabilities'][:3])}{'...' if len(agent['capabilities']) > 3 else ''}")
        lines.append(f"  Tools: {len(agent['tools'])} tools available")
        lines.append("")
    
    return "\n".join(lines)


def _format_tool_summary(tools: List[Dict]) -> str:
    """Format tool list for task description."""
    by_category = {}
    for tool in tools[:20]:  # Limit to first 20
        category = tool.get('category', 'general')
        if category not in by_category:
            by_category[category] = []
        by_category[category].append(tool['name'])
    
    lines = []
    for category, tool_names in by_category.items():
        lines.append(f"{category}: {', '.join(tool_names)}")
    
    if len(tools) > 20:
        lines.append(f"... and {len(tools) - 20} more tools")
    
    return "\n".join(lines)
```

### **How It Works**:

1. **Seeding** (`seed_complete_database.py`):
   ```python
   # At end of seeding
   logger.info("Creating system bootstrap task for Admin Agent...")
   from modules.seed_system_bootstrap_task import seed_system_bootstrap_task
   
   bootstrap_task = seed_system_bootstrap_task(db)
   logger.info(f"Bootstrap task {bootstrap_task.task_id} scheduled for 1 minute from now")
   ```

2. **Task Executor Picks Up Task** (runs every 1 minute):
   - Finds `bootstrap_task` with `scheduled_for <= now`
   - Assigns to Admin Agent (agent_id=1)
   - Admin Agent's LLM reads task description (rich with system metadata)

3. **Admin Agent Executes**:
   - Uses `get_all_agents()` tool to confirm agent list
   - For each agent, generates personalized message using LLM
   - Calls `start_agent_conversation(target_agent_id, message, purpose="onboarding")`
   - Creates real conversations
   - Marks task complete

4. **Agents Respond**:
   - Conversation executor picks up conversations
   - Each agent responds dynamically using its LLM
   - Agents save memories about their purpose
   - Real, agential interactions

### **1.2 Self-Analysis Tool Implementation** (Week 1)

**System-Level Tools** (Admin Agent only):

```python
# modules/tools/system_analysis.py

from typing import Dict, Any, List, Optional
from modules.models import Agent, Ecosystem, ProviderConfiguration
from modules.conversations.tools import tool_registry
from sqlalchemy.orm import Session
import docker
import psutil
import json

@tool_registry.register_tool(
    category="system_analysis",
    permission_level="admin"  # Only ecosystem 1 agents
)
def get_system_architecture() -> str:
    """
    Returns comprehensive system architecture metadata.
    
    Available to: Admin agents only
    Use case: System initialization, health checks, diagnostics
    
    Returns:
        JSON string with tech stack details
    """
    try:
        client = docker.from_env()
        containers = {
            c.name: {
                "status": c.status,
                "image": c.image.tags[0] if c.image.tags else "unknown"
            }
            for c in client.containers.list(all=True)
        }
    except Exception as e:
        containers = {"error": f"Could not connect to Docker: {str(e)}"}
    
    architecture = {
        "backend": {
            "framework": "FastAPI",
            "version": "0.110.0",
            "python_version": "3.11",
            "orm": "SQLAlchemy 2.0"
        },
        "frontend": {
            "framework": "React",
            "version": "18.x",
            "build_tool": "Vite"
        },
        "database": {
            "type": "PostgreSQL",
            "version": "15",
            "orm": "SQLAlchemy + Alembic"
        },
        "vector_db": {
            "type": "ChromaDB",
            "version": "0.4.24"
        },
        "agent_runtime": {
            "framework": "LangGraph",
            "llm_router": "LiteLLM"
        },
        "deployment": {
            "type": "Docker Compose",
            "environment": "Development",
            "containers": containers
        },
        "system_resources": {
            "cpu_percent": psutil.cpu_percent(interval=1),
            "memory_percent": psutil.virtual_memory().percent,
            "disk_percent": psutil.disk_usage('/').percent
        }
    }
    
    return json.dumps(architecture, indent=2)


@tool_registry.register_tool(
    category="system_analysis",
    permission_level="admin"
)
def get_all_providers(db: Session) -> str:
    """
    Returns all provider configurations across all ecosystems.
    
    Available to: Admin agents only
    Use case: System audit, provider management
    
    Returns:
        JSON string with provider details
    """
    providers = db.query(ProviderConfiguration).all()
    
    provider_list = [
        {
            "id": p.id,
            "ecosystem_id": p.ecosystem_id,
            "provider_type": p.provider_type,
            "provider_name": p.provider_name,
            "is_active": p.is_active,
            "is_default": p.is_default,
            "capabilities": p.capabilities
        }
        for p in providers
    ]
    
    return json.dumps(provider_list, indent=2)


@tool_registry.register_tool(
    category="system_analysis",
    permission_level="admin"
)
def get_all_agents(db: Session, ecosystem_id: Optional[int] = None) -> str:
    """
    Returns all agents, optionally filtered by ecosystem.
    
    Available to: Admin agents only
    Use case: Agent discovery, onboarding, system audit
    
    Args:
        db: Database session
        ecosystem_id: Optional filter by ecosystem
    
    Returns:
        JSON string with agent details
    """
    query = db.query(Agent)
    if ecosystem_id:
        query = query.filter(Agent.ecosystem_id == ecosystem_id)
    
    agents = query.all()
    
    agent_list = [
        {
            "id": a.id,
            "name": a.name,
            "slug": a.slug,
            "ecosystem_id": a.ecosystem_id,
            "role": a.role,
            "persona": a.persona,
            "capabilities": a.capabilities,
            "tools": a.tools,
            "is_platform_agent": a.ecosystem_id == 1
        }
        for a in agents
    ]
    
    return json.dumps(agent_list, indent=2)


@tool_registry.register_tool(
    category="system_analysis",
    permission_level="admin"
)
def get_system_capabilities() -> str:
    """
    Returns all available system capabilities, tools, workflows.
    
    Available to: Admin agents only
    Use case: Feature discovery, onboarding
    
    Returns:
        JSON string with system capabilities
    """
    from modules.conversations.tools import tool_registry
    
    capabilities = {
        "agent_tools": [
            {
                "name": tool.name,
                "category": tool.category,
                "description": tool.description
            }
            for tool in tool_registry.list_tools()
        ],
        "llm_capabilities": [
            "text_generation",
            "reasoning",
            "code_generation",
            "image_generation",
            "embedding"
        ],
        "workflow_types": [
            "supervised-group",
            "network-group",
            "mixed-group",
            "sequential",
            "parallel"
        ],
        "rag_capabilities": [
            "smart_chunking",
            "semantic_chunking",
            "vector_search",
            "document_processing"
        ]
    }
    
    return json.dumps(capabilities, indent=2)


@tool_registry.register_tool(
    category="system_analysis",
    permission_level="admin"
)
def get_system_health() -> str:
    """
    Returns current system health metrics.
    
    Available to: Admin agents only
    Use case: Health monitoring, diagnostics
    
    Returns:
        JSON string with health status
    """
    try:
        client = docker.from_env()
        
        service_status = {}
        for service in ["api-1", "postgres-1", "chroma-1", "redis-1", "frontend-1"]:
            try:
                container = client.containers.get(service)
                service_status[service] = {
                    "status": container.status,
                    "healthy": container.status == "running"
                }
            except docker.errors.NotFound:
                service_status[service] = {
                    "status": "not_found",
                    "healthy": False
                }
    except Exception as e:
        service_status = {"error": f"Could not check Docker services: {str(e)}"}
    
    health = {
        "timestamp": datetime.utcnow().isoformat(),
        "services": service_status,
        "all_healthy": all(s.get("healthy", False) for s in service_status.values()) if isinstance(service_status, dict) else False,
        "resources": {
            "cpu_percent": psutil.cpu_percent(interval=1),
            "memory_percent": psutil.virtual_memory().percent,
            "disk_percent": psutil.disk_usage('/').percent
        }
    }
    
    return json.dumps(health, indent=2)


@tool_registry.register_tool(
    category="system_analysis",
    permission_level="admin"
)
def get_deployment_info() -> str:
    """
    Returns deployment information (cloud vs local, version, environment).
    
    Available to: Admin agents only
    Use case: Context-aware system messages
    
    Returns:
        JSON string with deployment details
    """
    import os
    
    deployment = {
        "type": "Docker Compose",
        "environment": os.getenv("ENVIRONMENT", "development"),
        "version": os.getenv("APP_VERSION", "0.1.0"),
        "cloud_provider": os.getenv("CLOUD_PROVIDER", "local"),
        "region": os.getenv("CLOUD_REGION", "N/A")
    }
    
    return json.dumps(deployment, indent=2)
```

**Ecosystem-Level Tools** (All Agents):

```python
# modules/tools/ecosystem_analysis.py

@tool_registry.register_tool(
    category="ecosystem_analysis",
    permission_level="agent"  # All agents
)
def get_my_ecosystem_info(agent_id: int, db: Session) -> str:
    """
    Returns details about the agent's ecosystem.
    
    Available to: All agents
    Use case: Context awareness, ecosystem-specific behavior
    
    Returns:
        JSON string with ecosystem details
    """
    agent = db.query(Agent).get(agent_id)
    if not agent:
        return json.dumps({"error": "Agent not found"})
    
    ecosystem = db.query(Ecosystem).get(agent.ecosystem_id)
    if not ecosystem:
        return json.dumps({"error": "Ecosystem not found"})
    
    ecosystem_info = {
        "ecosystem_id": ecosystem.id,
        "ecosystem_name": ecosystem.name,
        "ecosystem_slug": ecosystem.slug,
        "is_system_ecosystem": ecosystem.id == 1,
        "settings": ecosystem.settings,
        "default_models": ecosystem.default_models,
        "agent_count": db.query(Agent).filter(Agent.ecosystem_id == ecosystem.id).count()
    }
    
    return json.dumps(ecosystem_info, indent=2)


@tool_registry.register_tool(
    category="ecosystem_analysis",
    permission_level="agent",
    requires_setting="allow_agent_discovery"  # Configurable
)
def get_ecosystem_agents(agent_id: int, db: Session) -> str:
    """
    Returns agents in the same ecosystem (if permitted).
    
    Available to: Agents in ecosystems with "allow_agent_discovery" enabled
    Use case: Peer awareness, collaboration
    
    Returns:
        JSON string with agent list
    """
    agent = db.query(Agent).get(agent_id)
    if not agent:
        return json.dumps({"error": "Agent not found"})
    
    ecosystem = db.query(Ecosystem).get(agent.ecosystem_id)
    if not ecosystem.settings.get("allow_agent_discovery", True):
        return json.dumps({"error": "Agent discovery is disabled for this ecosystem"})
    
    agents = db.query(Agent).filter(Agent.ecosystem_id == agent.ecosystem_id).all()
    
    agent_list = [
        {
            "id": a.id,
            "name": a.name,
            "role": a.role,
            "capabilities": a.capabilities
        }
        for a in agents
    ]
    
    return json.dumps(agent_list, indent=2)


@tool_registry.register_tool(
    category="ecosystem_analysis",
    permission_level="agent"
)
def get_my_permissions(agent_id: int, db: Session) -> str:
    """
    Returns the agent's permissions and capabilities.
    
    Available to: All agents
    Use case: Self-awareness, capability discovery
    
    Returns:
        JSON string with permissions
    """
    agent = db.query(Agent).get(agent_id)
    if not agent:
        return json.dumps({"error": "Agent not found"})
    
    ecosystem = db.query(Ecosystem).get(agent.ecosystem_id)
    
    permissions = {
        "agent_id": agent.id,
        "agent_name": agent.name,
        "is_platform_agent": agent.ecosystem_id == 1,
        "capabilities": agent.capabilities,
        "available_tools": agent.tools,
        "can_discover_agents": ecosystem.settings.get("allow_agent_discovery", True),
        "can_create_tasks": "task_management" in agent.capabilities,
        "can_start_conversations": "conversation_management" in agent.capabilities,
        "resource_limits": {
            "max_cost_per_day": agent.max_cost_per_day if hasattr(agent, 'max_cost_per_day') else None,
            "max_turns_per_day": agent.max_turns_per_day if hasattr(agent, 'max_turns_per_day') else None
        }
    }
    
    return json.dumps(permissions, indent=2)


@tool_registry.register_tool(
    category="ecosystem_analysis",
    permission_level="agent"
)
def get_my_active_conversations(agent_id: int, ecosystem_id: int, include_archived: bool = False, db: Session = None) -> str:
    """
    Get a list of all active conversations this agent is participating in.
    
    Available to: All agents
    Use case: Conversation awareness, coordination
    
    Args:
        agent_id: The agent's ID
        ecosystem_id: Current ecosystem
        include_archived: Include archived conversations
        db: Database session
    
    Returns:
        JSON string with conversation details
    """
    conversations = db.query(Conversation).filter(
        Conversation.ecosystem_id == ecosystem_id,
        Conversation.participants.contains([{"id": agent_id, "type": "agent"}])
    )
    
    if not include_archived:
        conversations = conversations.filter(Conversation.status == "active")
    
    conversation_list = [
        {
            "id": conv.id,
            "title": conv.title,
            "type": conv.conversation_type,
            "messages": conv.message_count,
            "participants": len(conv.participants),
            "last_updated": conv.updated_at.isoformat(),
            "status": conv.status
        }
        for conv in conversations.all()
    ]
    
    result = {
        "active_conversations": conversation_list,
        "total": len(conversation_list)
    }
    
    return json.dumps(result, indent=2)
```

### **1.3 Integration with Conversation Executor** (Week 1)

**Update Executor to Handle Bootstrap Conversations**:

```python
# modules/scheduler/conversation_executor_task.py

async def execute_active_conversations():
    """
    Execute pending multi-agent conversations, including bootstrap conversations.
    """
    # ... existing code ...
    
    # Find conversations ready for execution
    conversations = db.query(Conversation).filter(
        Conversation.status == "active",
        Conversation.execution_paused == False,
        or_(
            Conversation.conversation_type.in_([
                "agent-agent", 
                "supervised-group", 
                "network-group", 
                "mixed-group"
            ]),
            # NEW: Include bootstrap conversations
            Conversation.conversation_metadata["bootstrap"].astext == "true"
        )
    ).all()
    
    for conversation in conversations:
        # Execute turn (agent will respond dynamically)
        await execute_multi_agent_turn_via_workflow(conversation, db)
```

### **1.3 Bootstrap Task Integration** (Week 1)

**Trigger Bootstrap After DB Seeding**:

```python
# modules/seed_complete_database.py

def seed_complete_database(include_test_data: bool = False):
    """Seed the complete database with all necessary data."""
    
    # ... existing seeding (ecosystems, providers, agents, workflows) ...
    
    # NEW: Create system bootstrap task
    logger.info("Creating system bootstrap task for Admin Agent...")
    from modules.seed_system_bootstrap_task import seed_system_bootstrap_task
    
    bootstrap_task = seed_system_bootstrap_task(db)
    
    logger.info(f"Bootstrap task created: {bootstrap_task.task_id}")
    logger.info(f"Admin Agent will execute bootstrap in 1 minute (task executor runs every 1 min)")
    logger.info(f"Seeded agents will receive personalized onboarding messages from Admin Agent")
    logger.info(f"Agents will respond dynamically (conversation executor runs every 5 min)")
```

### **1.4 Task Executor** (Already Exists!)

The existing task executor in `modules/scheduler/task_executor.py` already handles this:

```python
# modules/scheduler/task_executor.py (ALREADY EXISTS)

async def execute_pending_tasks():
    """Execute pending tasks assigned to agents."""
    with SessionLocal() as db:
        # Find tasks ready for execution
        tasks = db.query(Task).filter(
            Task.status == "pending",
            Task.scheduled_for <= datetime.utcnow()
        ).all()
        
        for task in tasks:
            # Execute task via agent's LLM
            # Agent reads task description (rich with system metadata)
            # Agent uses tools (get_all_agents, start_agent_conversation, etc.)
            # Agent generates personalized messages
            # Agent creates conversations
            # Task marked complete
```

**No new code needed! The existing task executor handles bootstrap tasks automatically.**

### **1.5 Testing Phase 1** (Week 1)

**After Reset & Seed**:

1. Check `/ecosystem/admin/conversations`
   - Should see "System Initialization - {AgentName}" conversations
   - Admin Agent's message in each
   - Status: "active"

2. Wait 5 minutes (conversation executor runs)
   - Agents respond dynamically
   - Check agent responses (should be unique, not hardcoded)

3. Check agent memories:
   ```python
   # Each agent should have saved:
   save_memory(
       content="I am {agent_name}. My role is {role}. System came online at {timestamp}.",
       category="purpose",
       importance=0.9
   )
   ```

4. Test system awareness tools:
   ```python
   # Agent can query:
   get_my_active_conversations(agent_id=5, ecosystem_id=1)
   # Should show system init conversation
   ```

---

## 🔄 **PHASE 2: Intelligent Onboarding Conversations**

**Goal**: Expand system init to be a thorough onboarding that triggers memory persistence.

### **2.1 Multi-Turn Onboarding** (Week 2)

**Admin Agent Follows Up**:

After agent acknowledges, Admin Agent continues:

```
Great! Now let me walk you through the current system state.

**Ecosystem Configuration**:
- You're in Ecosystem 1 (Admin Ecosystem)
- There are currently {n} other system agents
- Your persona: {agent.persona}

**Your Capabilities**:
{list agent capabilities from DB}

**Memory System**:
You have access to long-term memory tools:
- save_memory(): Store important information
- recall_memory(): Retrieve past context
- list_my_memories(): Browse what you remember

I recommend saving a memory about your purpose right now.
Would you like me to explain your typical responsibilities?
```

**Agent Responds** (Dynamic):
- Uses `save_memory()` to store its purpose
- Asks clarifying questions about its role
- Checks system status with tools
- Real learning conversation

### **2.2 Agent-Specific Onboarding Paths** (Week 2-3)

**Different Content Per Agent**:

**For Data Retriever**:
```
Your primary tools:
- tavily_search: Search the web for information
- vector_search: Search internal knowledge base
- get_document: Retrieve specific documents

Typical use case: When users ask questions, you gather relevant information
from external sources or internal documents, then synthesize a comprehensive answer.

Let me know when you're ready, and I'll add you to the agent pool for user queries.
```

**For Summarizer**:
```
Your primary responsibility:
- Analyze conversation transcripts
- Extract key topics, sentiment, and action items
- Provide concise summaries for record-keeping

You'll be automatically invoked after conversations end.
You can save memories of important conversation patterns you notice.

Ready to start summarizing conversations?
```

**For Interfacer**:
```
Your domain: User Experience and Interface Guidance

You help users:
- Navigate the LaborForge interface
- Understand features and workflows
- Troubleshoot UI-related issues (NOT infrastructure)

Important: If users have technical/infrastructure issues (like 413 errors, 
database problems, etc.), route them to me (Admin Agent) using:
create_agent_task(target_agent_id=1, description="...")

Ready to assist users?
```

### **2.3 Memory-Triggered Workflows** (Week 3)

**Agents Save Structured Memories**:

```python
# After onboarding, agents save:
save_memory(
    content=json.dumps({
        "agent_name": "Data Retriever",
        "role": "information_gathering",
        "primary_tools": ["tavily_search", "vector_search"],
        "typical_workflow": "User query → Search sources → Synthesize answer",
        "handoff_to": ["Summarizer"],
        "onboarding_completed": True,
        "onboarding_date": "2025-10-19T21:00:00Z"
    }),
    category="purpose",
    importance=1.0
)
```

**System Detects Completion**:
```python
# modules/system_bootstrap.py
def check_onboarding_completion(agent_id: int) -> bool:
    """Check if agent has completed onboarding."""
    memories = list_my_memories(agent_id=agent_id, category="purpose")
    
    for memory in memories:
        content = json.loads(memory.content)
        if content.get("onboarding_completed"):
            return True
    return False
```

**Trigger Next Steps**:
```python
# If onboarding complete, add agent to rotation
if check_onboarding_completion(agent.id):
    # Mark agent as "ready for production"
    agent.metadata["onboarding_status"] = "complete"
    agent.metadata["ready_for_assignment"] = True
    db.commit()
    
    # Admin Agent notifies orchestrator
    create_agent_task(
        target_agent_id=orchestrator_id,
        description=f"Agent {agent.name} has completed onboarding. Add to active agent pool.",
        priority="normal"
    )
```

---

## 🧠 **PHASE 3: Cross-Agent Memory and Knowledge Sharing**

**Goal**: Agents share knowledge and learn from each other's experiences.

### **3.1 Team Memory Tools** (Week 4)

**Already Exist!** (`modules/tools/team_memory_tools.py`):
- `share_memory_with_team()` - Share knowledge with other agents
- `query_team_memories()` - Search team's collective memory
- `list_team_memories()` - Browse team knowledge

**Integration**:
```python
# Admin Agent during onboarding:
"""
One more thing: You're part of a team. 

You can share knowledge with other system agents using:
share_memory_with_team(content="...", category="lessons_learned")

And you can learn from others:
query_team_memories(query="how to handle X situation")

Let's say you discover a common user mistake. Share it:
share_memory_with_team(
    content="Users often confuse X with Y. Clarify by explaining Z.",
    category="user_patterns"
)

This helps everyone improve.
"""
```

### **3.2 Agent-to-Agent Knowledge Transfer** (Week 4-5)

**Scenario**: Data Retriever discovers an insight

```python
# Data Retriever after searching:
# 1. Save personal memory
save_memory(
    content="AI safety research papers often cite 'alignment problem' as core challenge",
    category="domain_knowledge",
    importance=0.7
)

# 2. Share with team
share_memory_with_team(
    content="When users ask about AI safety, prioritize 'alignment problem' context",
    category="domain_knowledge",
    tags=["AI", "safety", "alignment"]
)

# 3. Notify Summarizer (who works with similar content)
start_agent_conversation(
    target_agent_id=summarizer_id,
    initial_message="I've been researching AI safety. Noticed 'alignment problem' is central. Might be useful for your summaries.",
    conversation_type="agent-agent",
    purpose="knowledge_sharing"
)
```

**Summarizer Responds**:
```
Thanks for the insight! I'll incorporate that context when summarizing AI safety conversations.

I've noticed users often ask follow-up questions about "value learning" after discussing alignment.
Would you like me to share my conversation patterns with you?
```

### **3.3 Collective Learning Loop** (Week 5)

**Weekly Team Retrospective** (Scheduled Task):

```python
# modules/scheduler/tasks/team_retrospective.py

async def run_weekly_team_retrospective():
    """
    Admin Agent facilitates weekly team retrospective where agents
    share learnings and improve collective performance.
    """
    # Create multi-agent conversation
    conversation = Conversation(
        title=f"Team Retrospective - {datetime.now().strftime('%Y-%m-%d')}",
        conversation_type="supervised-group",
        orchestration_mode="network",
        participants=[all_system_agents],
        conversation_metadata={
            "type": "team_retrospective",
            "purpose": "Share learnings and improve collective performance"
        }
    )
    
    # Admin Agent's opening message
    admin_message = """
    Good morning team! Time for our weekly retrospective.

    Let's share what we've learned this week:
    1. What patterns did you notice in your conversations?
    2. What challenges did you encounter?
    3. What knowledge would help other agents?

    Data Retriever, let's start with you. What insights did you gather this week?
    """
    
    # Agents respond in turn, share memories, coordinate improvements
```

---

## 🌐 **PHASE 4: Ecosystem-Level Meta-Awareness**

**Goal**: Agents understand the broader ecosystem and adapt to different contexts.

### **4.1 Multi-Ecosystem Awareness** (Week 6)

**When New Ecosystem Created**:

```python
# Admin Agent notifies system agents
admin_message = """
Team, a new ecosystem has been created: "{ecosystem.name}" (ID: {ecosystem.id})

Owner: {ecosystem.owner}
Purpose: {ecosystem.description}

System agents (us) will cascade to this ecosystem to provide core functionality.
You may be asked to assist users in this new context.

Key difference: Users in this ecosystem may have different:
- Technical expertise levels
- Domain focus (e.g., healthcare, finance, education)
- Preferred interaction styles

Please adapt your communication style accordingly.
Use recall_memory() to check if you have context about this ecosystem.
"""
```

**Agents Build Ecosystem-Specific Knowledge**:
```python
# When assisting in Ecosystem 2
save_memory(
    content="Ecosystem 2 (LaborForge) focuses on project management. Users often ask about task tracking and agent coordination.",
    category="ecosystem_context",
    importance=0.7,
    metadata={"ecosystem_id": 2}
)
```

### **4.2 Context-Aware Handoffs** (Week 6-7)

**Agents Know Which Ecosystems Others Serve**:

```python
# Interfacer in Ecosystem 3 (healthcare):
"""
I see you need help with HIPAA compliance. That's beyond my UI expertise.

Let me check which agents serve this ecosystem...
[Uses get_system_status() filtered by ecosystem_id]

Admin Agent serves this ecosystem and has regulatory knowledge.
Creating handoff task...
"""

create_agent_task(
    target_agent_id=admin_agent_id,
    description="User in Ecosystem 3 needs HIPAA compliance guidance for document storage",
    ecosystem_id=3,
    source_conversation_id=current_conversation_id
)
```

---

## 🚀 **PHASE 5: Self-Improving Meta-System**

**Goal**: System agents improve themselves and each other over time.

### **5.1 Performance Monitoring** (Week 8)

**Agents Track Their Own Performance**:

```python
@tool
def log_interaction_outcome(
    agent_id: int,
    conversation_id: int,
    outcome: str,  # "successful", "needs_improvement", "escalated"
    reflection: str
) -> str:
    """
    Log the outcome of an interaction for self-improvement.
    
    Args:
        agent_id: Your ID
        conversation_id: The conversation
        outcome: How it went
        reflection: What you learned
    
    Example:
        log_interaction_outcome(
            agent_id=5,
            conversation_id=123,
            outcome="needs_improvement",
            reflection="User asked about Nginx config. That's not my domain. Should have routed to Admin Agent sooner."
        )
    """
    # Save as special memory
    save_memory(
        content=f"Conversation {conversation_id}: {outcome}. {reflection}",
        category="performance_reflection",
        importance=0.8,
        metadata={"conversation_id": conversation_id, "outcome": outcome}
    )
    
    # If needs improvement, create task for Robopsychologist
    if outcome == "needs_improvement":
        create_agent_task(
            target_agent_id=robopsychologist_id,
            description=f"Agent {agent_id} reported performance issue in conversation {conversation_id}. Review and provide coaching.",
            priority="normal"
        )
    
    return "Reflection logged. Learning from this interaction."
```

### **5.2 Robopsychologist Coaching** (Week 8-9)

**Agent Architect or Robopsychologist Reviews Performance**:

```python
# Robopsychologist reviews reflection
"""
I reviewed your interaction in conversation 123.

You're right - Nginx configuration is infrastructure, not UI/UX.
Here's a refined decision tree for you:

User Question Type → Your Action:
- UI/UX (navigation, features, workflows) → Answer directly
- Data/Content (documents, search) → Route to Data Retriever  
- Technical/Infrastructure (errors, config) → Route to Admin Agent
- Agent behavior/design → Route to me (Agent Architect)

I'm updating your instructions with this decision tree.
Try using it in your next similar interaction.
"""

# Updates Interfacer's instructions in database
agent.instructions += "\n\n## Routing Decision Tree\n..." 
db.commit()

# Interfacer saves this coaching
save_memory(
    content="Learned: Route infrastructure questions to Admin Agent, not try to answer myself",
    category="lessons_learned",
    importance=0.9
)
```

### **5.3 Emergent Specialization** (Week 10+)

**Agents Discover Sub-Specialties**:

```python
# Data Retriever notices pattern
"""
I've handled 50+ AI safety questions this month.
I'm developing domain expertise in this area.

Should I specialize as 'AI Safety Research Specialist'?
Or stay generalist?

Admin Agent, what do you think?
"""

# Admin Agent responds
"""
Good observation! Here's my recommendation:

1. Stay generalist for now (system is small)
2. Build a specialized memory bank:
   - Category: "ai_safety_domain"
   - Save key papers, concepts, researchers
3. When we grow, we can fork you into:
   - Data Retriever (generalist)
   - AI Safety Specialist (focused fork)

For now, just deepen your knowledge in this domain.
Your team memories will help others too.
"""
```

---

## 📊 **COMPARISON: OLD vs NEW PARADIGM**

| Aspect | OLD (Hardcoded Demos) | NEW (Meta-System Bootstrap) |
|--------|---------------------|------------------------------|
| **Initialization** | Seed fake conversations with fictional problems | Admin Agent sends real "system online" messages |
| **Agent Responses** | 100% hardcoded, pre-written | 100% agential, dynamically generated |
| **System Alignment** | Misaligned (assumes history, problems) | Perfectly aligned (actual system state) |
| **Memory Usage** | No memory triggered | Agents save purpose, role, learnings |
| **Conversation Purpose** | Demos for users to see | Real agent onboarding and coordination |
| **Knowledge Building** | None (static) | Cumulative (agents learn over time) |
| **Agent Awareness** | None (blind to system state) | Full (agents know ecosystem, other agents, status) |
| **Improvement** | Manual code updates | Self-coaching, shared learnings |
| **Scalability** | Hardcode each scenario | Organic growth as system evolves |
| **Testing** | Fake data, no validation | Real interactions test actual capabilities |

---

## 🗓️ **IMPLEMENTATION TIMELINE**

### **Week 1: Basic Bootstrap**
- [ ] Create `SystemBootstrapOrchestrator`
- [ ] Implement `broadcast_system_online()`
- [ ] Create system awareness tools (`get_my_active_conversations`, `get_system_status`)
- [ ] Integrate with conversation executor
- [ ] Test: Admin Agent messages → Agents respond

### **Week 2-3: Intelligent Onboarding**
- [ ] Multi-turn onboarding conversations
- [ ] Agent-specific onboarding paths
- [ ] Memory-triggered completion detection
- [ ] Test: Agents save purpose, mark ready

### **Week 4-5: Knowledge Sharing**
- [ ] Integrate team memory tools into onboarding
- [ ] Agent-to-agent knowledge transfer
- [ ] Test: Agents share insights, learn from each other

### **Week 6-7: Ecosystem Awareness**
- [ ] Multi-ecosystem coordination
- [ ] Context-aware handoffs
- [ ] Test: Agents adapt to ecosystem context

### **Week 8-10: Self-Improvement**
- [ ] Performance monitoring tool
- [ ] Robopsychologist coaching integration
- [ ] Emergent specialization support
- [ ] Test: Agents improve over time

---

## 🎯 **SUCCESS METRICS**

### **Phase 1 Success**:
- ✅ 6 system initialization conversations created on seed
- ✅ Each agent responds uniquely (not hardcoded)
- ✅ Agents save memories about their purpose
- ✅ Agents can query their active conversations

### **Phase 2 Success**:
- ✅ Multi-turn onboarding (5+ messages per agent)
- ✅ Agents mark onboarding complete via memory
- ✅ Agent-specific content (not generic)

### **Phase 3 Success**:
- ✅ Agents share knowledge via team memory
- ✅ Agents initiate knowledge transfer conversations
- ✅ Collective memory grows over time

### **Phase 4 Success**:
- ✅ Agents aware of multiple ecosystems
- ✅ Context-aware responses per ecosystem
- ✅ Proper handoffs across ecosystem boundaries

### **Phase 5 Success**:
- ✅ Agents log performance reflections
- ✅ Robopsychologist provides coaching
- ✅ Agent instructions improve over time
- ✅ Emergent specializations form

---

## 🌟 **LONG-TERM VISION**

### **Year 1**: Self-Aware System
- Agents understand their roles
- Agents coordinate effectively
- Agents improve through feedback
- System is self-documenting

### **Year 2**: Adaptive Ecosystem
- Agents specialize organically
- New agents onboard via peer mentoring
- System optimizes itself
- Emergent behaviors solve novel problems

### **Year 3**: Meta-Learning Platform
- Agents teach users
- Agents teach each other
- Agents design new agents
- System becomes a learning organization

---

## 💡 **KEY INSIGHT**

**The system is not a collection of tools. It's a community of agents that:**
- **Experience** system initialization
- **Remember** their purpose and learnings
- **Communicate** to coordinate and improve
- **Adapt** to new contexts and challenges
- **Evolve** through shared knowledge and coaching

**This is not just better engineering. It's a paradigm shift from "tool" to "organization".**

---

## 🔄 **KEY CHANGES FROM PREVIOUS VERSION**

### **Architecture Improvements**:

1. **Self-Analysis Tools Added**:
   - System-level tools (admin only): `get_system_architecture()`, `get_all_providers()`, `get_all_agents()`, `get_system_capabilities()`, `get_system_health()`, `get_deployment_info()`
   - Ecosystem-level tools (all agents): `get_my_ecosystem_info()`, `get_ecosystem_agents()`, `get_my_permissions()`, `get_my_active_conversations()`
   - Two-tier permission model with configurable ecosystem settings

2. **Task-Based Bootstrap** (replaces hardcoded orchestrator):
   - Bootstrap task description dynamically generated using self-analysis tools
   - Admin Agent's messages **fully agential**, written by its LLM
   - Task executor picks up and executes bootstrap automatically
   - No hardcoded messages anywhere - 100% dynamic

3. **System Metadata in Task Context**:
   - Architecture details (FastAPI, React, PostgreSQL, ChromaDB, Docker)
   - Provider configurations (LLM, storage, vector, email)
   - Agent capabilities and tools
   - Deployment information (cloud vs local, environment)
   - Resource metrics (CPU, memory, disk)

### **Why This Is Better**:

| Aspect | Old Approach | New Approach (Self-Analysis) |
|--------|-------------|------------------------------|
| **Admin Messages** | Hardcoded template | LLM-generated using real system data |
| **System Context** | Static assumptions | Dynamic introspection |
| **Task Description** | Generic | Rich with actual metadata |
| **Agent Discovery** | Query from seeder | Self-analysis tool call |
| **Extensibility** | Edit code for changes | Automatic adaptation |
| **Permission Model** | All-or-nothing | Two-tier with ecosystem config |

---

**Generated**: 2025-10-19 23:00 UTC  
**Author**: System Architecture Team  
**Status**: Development Roadmap - Ready for Implementation (Updated with Self-Analysis Tools)

