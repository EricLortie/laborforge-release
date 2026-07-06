# LangGraph Integration - Model Research Workflow

**Last Updated**: 2025-09-30  
**Purpose**: Show how model research workflow uses existing UnifiedAgent patterns

---

## ✅ Yes - Uses Current LangGraph Best Practices

The model research workflow **reuses exactly the same patterns** as your existing `UnifiedAgent` implementation. Zero new patterns, zero reinventing the wheel.

---

## 🏗️ Your Existing Architecture (What's Already There)

### **1. UnifiedAgent Class** (`modules/agents/unified_agent.py`)

**Current Pattern**:
```python
class UnifiedAgent:
    def __init__(self, agent_config: Dict[str, Any]):
        # Use existing provider factory
        self.llm_client = self._create_llm_client_from_existing_factory()
        
        # Use existing tool adapter
        self.tool_adapter = LaborForgeToolAdapter(self.ecosystem_id)
        
        # Use existing tool registry
        self.workflow_nodes = ToolWorkflowNodes(self.ecosystem_id)
        
        # Create LangGraph
        self.graph = self._create_graph()
        self.compiled_graph = self.graph.compile()
```

**What It Does**:
- ✅ Uses `CascadingConfigManager` for provider config
- ✅ Uses `get_llm_client()` from provider factory
- ✅ Uses `LaborForgeToolAdapter` for tool execution
- ✅ Creates `StateGraph` with typed state (`AgentState`)
- ✅ Compiles graph for execution

---

### **2. AgentState** (`modules/agents/policy/freshness.py`)

**Current Pattern**:
```python
from typing import TypedDict, List
from langchain_core.messages import AnyMessage

class AgentState(TypedDict):
    """Typed state for LangGraph - October 2025 best practice"""
    messages: List[AnyMessage]
    ecosystem_id: int
    iteration_count: int
    max_iterations: int
```

**Best Practices Used**:
- ✅ `TypedDict` for type safety
- ✅ `messages` field for conversation history
- ✅ Iteration tracking for recursion limits
- ✅ Clean, minimal state structure

---

### **3. Graph Creation** (`modules/agents/unified_agent.py`)

**Current Pattern**:
```python
def _create_graph(self):
    from langgraph.graph import StateGraph, END
    
    graph = StateGraph(AgentState)
    
    # Add nodes
    graph.add_node("agent", self._agent_node)
    graph.add_node("tools", tools_node)
    
    # Add conditional edges
    graph.add_conditional_edges(
        "agent",
        self._should_continue,
        {"continue": "tools", "end": END}
    )
    graph.add_edge("tools", "agent")
    
    # Set entry point
    graph.set_entry_point("agent")
    
    return graph
```

**Best Practices Used**:
- ✅ `StateGraph` with typed state
- ✅ Conditional routing (`_should_continue`)
- ✅ Agent → Tools → Agent loop
- ✅ Clear entry/exit points

---

### **4. Tool Integration** (`modules/agents/unified_agent.py`)

**Current Pattern**:
```python
# Check function calling support
model_supports_function_calling = self._check_function_calling_support(provider, model)

# Bind tools if supported
if model_supports_function_calling:
    self.llm_with_tools = self.llm.bind_tools(self.langchain_tools)
else:
    self.llm_with_tools = self.llm  # No tool binding

# Custom tool node using existing coordinator
def tools_node(state: AgentState) -> AgentState:
    last_message = state["messages"][-1]
    
    if hasattr(last_message, 'tool_calls') and last_message.tool_calls:
        # Use existing tool coordinator
        tool_messages = self.tool_coordinator.run_tools_for_ai_message(
            last_message, 
            self.ecosystem_id,
            allowed_tools=self.enabled_tools
        )
        state["messages"].extend(tool_messages)
    
    return state
```

**Best Practices Used**:
- ✅ Dynamic capability checking
- ✅ Conditional tool binding
- ✅ Clean tool execution via coordinator
- ✅ Proper `ToolMessage` handling

---

## 🆕 Model Research Workflow (New, But Same Patterns)

### **1. Extended State for Research**

```python
# modules/agents/workflows/model_research.py
from modules.agents.policy.freshness import AgentState  # REUSE existing base
from typing import TypedDict, List, Dict, Optional
from pydantic import BaseModel

# Additional research-specific fields (extends AgentState)
class ModelToResearch(BaseModel):
    """Pydantic model for type safety (October 2025 pattern)"""
    provider: str
    model_name: str
    model_id: str
    priority: int = 0

class ModelResearchState(AgentState):  # EXTENDS existing state
    """Research workflow state - adds fields to base AgentState"""
    # Inherits: messages, ecosystem_id, iteration_count, max_iterations
    
    # Research-specific additions:
    provider: str
    models_to_research: List[ModelToResearch]
    current_model: Optional[str]
    search_results: List[Dict]
    extracted_capabilities: Dict
    verified_data: Dict
    models_updated: int
    errors: List[str]
```

**Why This Works**:
- ✅ Extends existing `AgentState` (no duplication)
- ✅ Uses Pydantic for nested objects (Oct 2025 best practice)
- ✅ Keeps same `messages` field for LangGraph compatibility
- ✅ Adds only research-specific fields

---

### **2. Research Workflow Graph**

```python
def create_model_research_workflow(
    agent_config: Dict[str, Any],
    mcp_server: MCPAdminServer
) -> StateGraph:
    """
    Creates research workflow using EXACT SAME pattern as UnifiedAgent.
    Zero new patterns - just different nodes.
    """
    
    # Step 1: Create LLM client (SAME as UnifiedAgent)
    ecosystem_id = agent_config.get("ecosystem_id", 1)
    provider = agent_config.get("provider")
    model = agent_config.get("model")
    
    config_manager = CascadingConfigManager()
    provider_config = config_manager.get_provider_config(ecosystem_id, provider)
    
    llm_client = get_llm_client(provider, config, ecosystem_id, agent_config.get("agent_id"))
    llm = llm_client.to_langchain_model()
    
    # Step 2: Set up tools (SAME pattern as UnifiedAgent)
    tool_adapter = LaborForgeToolAdapter(ecosystem_id)
    
    # Available tools for research
    research_tools = [
        "tavily_search_tool",      # Web search (already exists)
        "browser_tool",             # Page reading (already exists)
        "mcp_admin_tools"           # MCP tools (NEW - but same adapter pattern)
    ]
    
    langchain_tools = tool_adapter.create_langchain_tools(research_tools)
    llm_with_tools = llm.bind_tools(langchain_tools)
    
    # Step 3: Create graph (SAME pattern as UnifiedAgent)
    graph = StateGraph(ModelResearchState)
    
    # Add nodes (different logic, same structure)
    graph.add_node("discover_models", discover_models_node)
    graph.add_node("filter_new", filter_new_models_node)
    graph.add_node("research_loop", research_model_node)
    graph.add_node("save_to_db", save_model_node)
    graph.add_node("generate_report", generate_report_node)
    graph.add_node("tools", tools_node)  # SAME tool node pattern
    
    # Add edges (different flow, same pattern)
    graph.set_entry_point("discover_models")
    graph.add_edge("discover_models", "filter_new")
    
    graph.add_conditional_edges(
        "filter_new",
        should_research_more,
        {"research": "research_loop", "done": "generate_report"}
    )
    
    graph.add_conditional_edges(
        "research_loop",
        should_use_tools,
        {"tools": "tools", "save": "save_to_db"}
    )
    
    graph.add_edge("tools", "research_loop")
    graph.add_edge("save_to_db", "filter_new")
    graph.add_edge("generate_report", END)
    
    return graph
```

**Same Patterns**:
- ✅ `CascadingConfigManager` for config
- ✅ `get_llm_client()` for LLM
- ✅ `LaborForgeToolAdapter` for tools
- ✅ `StateGraph` with typed state
- ✅ Conditional routing
- ✅ Tool node integration

---

### **3. Node Implementations**

#### **Discover Models Node**
```python
def discover_models_node(state: ModelResearchState) -> ModelResearchState:
    """
    Calls MCP tool to fetch models from provider API.
    Uses SAME tool execution pattern as existing tool_node.
    """
    provider = state["provider"]
    
    # Call MCP tool (via tool coordinator - SAME pattern)
    result = mcp_server.call_tool(
        "sync_models_from_api",
        provider=provider
    )
    
    # Parse results
    new_models = [
        ModelToResearch(
            provider=provider,
            model_name=m["name"],
            model_id=m["id"],
            priority=1
        )
        for m in result.get("new_models", [])
    ]
    
    # Update state
    state["models_to_research"] = new_models
    state["models_updated"] = 0
    
    # Add system message (SAME pattern as UnifiedAgent)
    state["messages"].append(
        AIMessage(content=f"Discovered {len(new_models)} new models to research")
    )
    
    return state
```

**Same Patterns**:
- ✅ Tool execution via coordinator
- ✅ State mutation and return
- ✅ Messages append for conversation history

---

#### **Research Loop Node**
```python
def research_model_node(state: ModelResearchState) -> ModelResearchState:
    """
    Agent researches one model using web search.
    Uses SAME LLM invocation pattern as existing _agent_node.
    """
    # Get next model to research
    models = state["models_to_research"]
    if not models:
        return state
    
    current = models[0]
    state["current_model"] = current.model_name
    
    # Create research prompt
    prompt = f"""Research the model: {current.provider}/{current.model_name}

Find and extract:
1. Pricing (input/output per 1M tokens)
2. Capabilities (function calling, vision, audio, etc.)
3. Context window
4. Official documentation URL

Use web search to find this information."""
    
    # Call LLM with tools (SAME pattern as UnifiedAgent._agent_node)
    state["messages"].append(HumanMessage(content=prompt))
    
    response = llm_with_tools.invoke(state["messages"])
    state["messages"].append(response)
    
    # Increment iteration count (SAME recursion pattern)
    state["iteration_count"] = state.get("iteration_count", 0) + 1
    
    return state
```

**Same Patterns**:
- ✅ Message-based prompting
- ✅ LLM invocation with tools
- ✅ Response appending to messages
- ✅ Iteration counting for limits

---

#### **Tools Node** (EXACTLY THE SAME)
```python
def tools_node(state: ModelResearchState) -> ModelResearchState:
    """
    IDENTICAL to UnifiedAgent.tools_node - no changes needed.
    Executes tools called by the LLM.
    """
    messages = state["messages"]
    last_message = messages[-1]
    
    if hasattr(last_message, 'tool_calls') and last_message.tool_calls:
        # Use existing tool coordinator (SAME CODE)
        tool_messages = tool_coordinator.run_tools_for_ai_message(
            last_message,
            state["ecosystem_id"],
            allowed_tools=research_tools
        )
        state["messages"].extend(tool_messages)
    
    return state
```

**Same Patterns**:
- ✅ LITERALLY the same code as UnifiedAgent
- ✅ Uses existing `tool_coordinator`
- ✅ Same error handling
- ✅ Same message structure

---

#### **Save to Database Node**
```python
def save_model_node(state: ModelResearchState) -> ModelResearchState:
    """
    Extracts data from conversation and saves via MCP tool.
    Uses SAME tool execution pattern.
    """
    # Extract data from conversation history
    conversation = "\n".join([
        msg.content for msg in state["messages"]
        if hasattr(msg, 'content') and msg.content
    ])
    
    # Parse extracted data (LLM did the web search, we parse results)
    capabilities = extract_capabilities_from_conversation(conversation)
    pricing = extract_pricing_from_conversation(conversation)
    verification_url = extract_url_from_conversation(conversation)
    
    # Save via MCP tool (SAME pattern as other tool calls)
    result = mcp_server.call_tool(
        "update_model_capabilities",
        provider=state["provider"],
        model_name=state["current_model"],
        capabilities=capabilities,
        pricing=pricing,
        verification_url=verification_url,
        verified_by="admin-agent",
        data_source="agent_research"
    )
    
    # Update state
    state["models_updated"] += 1
    state["models_to_research"] = state["models_to_research"][1:]  # Remove processed
    
    # Add confirmation message
    state["messages"].append(
        AIMessage(content=f"Saved {state['current_model']} to database")
    )
    
    return state
```

**Same Patterns**:
- ✅ Tool execution via MCP server
- ✅ State mutation
- ✅ Message-based logging

---

### **4. Conditional Routing**

```python
def should_research_more(state: ModelResearchState) -> str:
    """
    Router function - SAME pattern as UnifiedAgent._should_continue.
    """
    # Check iteration limit (SAME pattern)
    if state.get("iteration_count", 0) >= state.get("max_iterations", 50):
        return "done"
    
    # Check if more models to research
    if not state["models_to_research"]:
        return "done"
    
    return "research"

def should_use_tools(state: ModelResearchState) -> str:
    """
    Check if LLM wants to use tools - SAME pattern as _should_continue.
    """
    last_message = state["messages"][-1]
    
    # Check for tool calls (SAME pattern)
    if hasattr(last_message, 'tool_calls') and last_message.tool_calls:
        return "tools"
    
    return "save"
```

**Same Patterns**:
- ✅ Iteration limit checking
- ✅ Tool call detection
- ✅ State-based routing decisions

---

## 🔧 Integration with Existing Code

### **Uses Existing Modules**:

| Module | Purpose | How Research Uses It |
|--------|---------|---------------------|
| `CascadingConfigManager` | Get provider config | Get Admin Agent config |
| `get_llm_client()` | Create LLM | Use free tier GPT-OSS |
| `LaborForgeToolAdapter` | Execute tools | Run web search, MCP tools |
| `ToolWorkflowNodes` | Tool registry | Get available tools |
| `AgentState` | Base state type | Extend with research fields |
| `StateGraph` | LangGraph | Create research workflow |

---

### **Adds Zero New Patterns**:

| What | Status | Notes |
|------|--------|-------|
| New LLM client creation | ❌ No | Uses existing `get_llm_client()` |
| New config system | ❌ No | Uses `CascadingConfigManager` |
| New tool execution | ❌ No | Uses `LaborForgeToolAdapter` |
| New state structure | ❌ No | Extends existing `AgentState` |
| New graph patterns | ❌ No | Same `StateGraph` + conditional edges |
| New message handling | ❌ No | Same `messages` field |
| New tool node logic | ❌ No | IDENTICAL `tools_node` code |

---

## 📊 Code Reuse Diagram

```
┌─────────────────────────────────────────────────────────────┐
│ EXISTING CODE (What's already there)                       │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  CascadingConfigManager ────────┐                          │
│  get_llm_client() ──────────────┼──────┐                   │
│  LaborForgeToolAdapter ─────────┼──────┼──┐                │
│  ToolWorkflowNodes ─────────────┼──────┼──┼──┐             │
│  AgentState ────────────────────┼──────┼──┼──┼──┐          │
│  StateGraph patterns ───────────┼──────┼──┼──┼──┼──┐       │
│                                 │      │  │  │  │  │       │
│                                 ▼      ▼  ▼  ▼  ▼  ▼       │
├─────────────────────────────────────────────────────────────┤
│ UNIFIED AGENT                   │      │  │  │  │  │       │
│ (Current implementation)        │      │  │  │  │  │       │
│                                 │      │  │  │  │  │       │
│  - Chat conversations ──────────┘      │  │  │  │  │       │
│  - Tool calling ────────────────────────┘  │  │  │  │       │
│  - Streaming responses ─────────────────────┘  │  │  │       │
│  - Multi-turn dialogue ─────────────────────────┘  │  │       │
│                                                    │  │       │
├─────────────────────────────────────────────────────┤  │       │
│ MODEL RESEARCH WORKFLOW (NEW)                      │  │       │
│                                                    │  │       │
│  - Discovers models ────────────────────────────────┘  │       │
│  - Web search for capabilities ─────────────────────────┘       │
│  - Saves to database                                          │
│  - Weekly automated runs                                      │
│                                                               │
│  ALL USING SAME FOUNDATION CODE ↑                            │
└─────────────────────────────────────────────────────────────┘
```

---

## 🎯 October 2025 Best Practices

### ✅ **What You're Already Using**:

1. **Typed State with TypedDict**
   ```python
   class AgentState(TypedDict):
       messages: List[AnyMessage]
       ecosystem_id: int
   ```

2. **Pydantic Models for Validation**
   ```python
   class ModelToResearch(BaseModel):
       provider: str
       model_name: str
   ```

3. **Conditional Routing**
   ```python
   graph.add_conditional_edges("agent", should_continue, {...})
   ```

4. **Tool Binding**
   ```python
   llm_with_tools = llm.bind_tools(langchain_tools)
   ```

5. **Message-based State**
   ```python
   state["messages"].append(AIMessage(content="..."))
   ```

6. **Recursion Limits**
   ```python
   if state["iteration_count"] >= state["max_iterations"]:
       return "end"
   ```

---

### ❌ **What You're NOT Using** (Intentionally):

1. **LangGraph Checkpointing** - Not needed for stateless research
2. **Human-in-the-loop** - Fully automated (reports go to dashboard)
3. **Subgraphs** - Simple enough for single graph
4. **Streaming** - Research runs in background, no streaming needed

---

## 🚀 Implementation Plan

### **Step 1: Create Research State** (5 minutes)
```python
# modules/agents/workflows/model_research.py
from modules.agents.policy.freshness import AgentState

class ModelResearchState(AgentState):
    # Add research-specific fields
    provider: str
    models_to_research: List[ModelToResearch]
    # ... etc
```

### **Step 2: Create Workflow Factory** (30 minutes)
```python
def create_model_research_workflow(agent_config, mcp_server):
    # Use existing patterns (copy from UnifiedAgent.__init__)
    llm_client = get_llm_client(...)
    tool_adapter = LaborForgeToolAdapter(...)
    
    # Create graph
    graph = StateGraph(ModelResearchState)
    # ... add nodes, edges
    
    return graph
```

### **Step 3: Implement Nodes** (2-3 hours)
```python
def discover_models_node(state): ...
def research_model_node(state): ...
def save_model_node(state): ...
# All using existing tool execution patterns
```

### **Step 4: Add to Scheduler** (30 minutes)
```python
# modules/tasks/unified_task_scheduler.py
def _execute_agent_task(self, task, db):
    if task.workflow_type == "model_research":
        workflow = create_model_research_workflow(...)
        compiled = workflow.compile()
        result = compiled.invoke(initial_state)
```

---

## Summary

**Yes, 100% uses existing LangGraph patterns**:
- ✅ Same `StateGraph` structure
- ✅ Same `AgentState` base
- ✅ Same tool execution via `LaborForgeToolAdapter`
- ✅ Same LLM creation via `get_llm_client()`
- ✅ Same config via `CascadingConfigManager`
- ✅ Same message-based state management
- ✅ Same conditional routing patterns
- ✅ Same iteration limits
- ✅ IDENTICAL `tools_node` code

**What's new**:
- Different nodes (research-specific logic)
- Different state fields (research tracking)
- Different routing flow (discover → research → save)

**What's NOT new**:
- Everything else 🎉

**It's literally just a different LangGraph workflow using all your existing infrastructure.** No new patterns to learn, no reinventing wheels, just different nodes doing model research instead of chat. 🚀
