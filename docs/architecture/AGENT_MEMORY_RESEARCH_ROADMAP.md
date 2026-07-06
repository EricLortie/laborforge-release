# Agent Memory System - Research-Driven Development Roadmap

## 📚 Research Summary

**Date**: 2025-10-08  
**Research Sources**:
- LangGraph Official Documentation (v0.6.0+)
- LangGraph Reflection Patterns
- LangGraph Multi-Agent Memory
- Production implementations (Telegram bot, Redis store)

---

## 🔬 Key Findings from Latest LangGraph Patterns

### 1. **BaseStore as Foundation** [[Source](https://github.com/langchain-ai/langgraph)]

**Discovery**: LangGraph 0.6.0+ uses `BaseStore` as the core abstraction for long-term memory.

**Pattern**:
```python
from langgraph.store.memory import InMemoryStore
from langgraph.store.base import BaseStore

# Production: Use DB-backed store (PostgreSQL, Redis)
store = InMemoryStore(
    index={
        "embed": embeddings,
        "dims": 1536,
        "fields": ["text", "emotional_context"]  # Multi-field indexing
    }
)

# Namespace structure: (entity_type, entity_id, category)
namespace = ("user_123", "memories")
store.put(namespace, key="mem_1", value={"text": "I love pizza"})
```

**What We're Doing Right**:
- ✅ Using BaseStore pattern (PostgreSQL-backed)
- ✅ Semantic search with embeddings
- ✅ Namespace scoping

**What We're Missing**:
- ❌ Multi-field indexing (only indexing `content`)
- ❌ Store injection into all graph types (only user-agent)
- ❌ Agent-to-agent shared memory

---

### 2. **Memory Injection via Prompt Function** [[Source](https://github.com/langchain-ai/langgraph/docs/how-tos/memory/semantic-search.ipynb)]

**Discovery**: Best practice is to inject memory via a `prompt` function in `create_react_agent`, not buried in graph nodes.

**Pattern**:
```python
def prepare_messages(state, *, store: BaseStore):
    # Search based on user's last message
    items = store.search(
        ("user_123", "memories"),
        query=state["messages"][-1].content,
        limit=2
    )
    memories = "\n".join(item.value["text"] for item in items)
    memories = f"## Memories of user\n{memories}" if memories else ""
    
    return [
        {"role": "system", "content": f"You are helpful.\n{memories}"}
    ] + state["messages"]

agent = create_react_agent(
    llm,
    tools=[upsert_memory, recall_memory],
    prompt=prepare_messages,  # ← Memory injection point
    store=store
)
```

**What We're Doing**: Manual injection in graph node (lines 145-146, 295-296 in graph_factory.py)

**What We Should Do**: Use `prompt` parameter in `create_react_agent` (cleaner, standard pattern)

---

### 3. **Explicit Memory Tools** [[Source](https://github.com/langchain-ai/langgraph)]

**Discovery**: Agents should have explicit memory tools, not just automatic injection.

**Pattern**:
```python
def upsert_memory(
    content: str,
    *,
    memory_id: Optional[uuid.UUID] = None,
    store: Annotated[BaseStore, InjectedStore],
):
    """Upsert a memory in the database."""
    mem_id = memory_id or uuid.uuid4()
    store.put(
        ("user_123", "memories"),
        key=str(mem_id),
        value={"text": content},
    )
    return f"Stored memory {mem_id}"
```

**What We Have**: `save_memory`, `recall_memory`, `update_memory`, `list_memories` tools ✅

**What We're Missing**: Tools not emphasized in system prompt, agents don't know to use them

---

### 4. **Reflection Pattern** [[Source](https://github.com/langchain-ai/langgraph-reflection)]

**Discovery**: LangGraph has a dedicated reflection library for self-critique and improvement.

**Pattern**:
```python
from langgraph_reflection import create_reflection_graph

# Main agent
assistant_graph = create_react_agent(...)

# Judge/critic agent
def judge_response(state, config):
    evaluator = create_llm_as_judge(prompt=critique_prompt)
    result = evaluator(outputs=state["messages"][-1].content)
    
    if result["score"]:
        return  # Approved
    else:
        return {"messages": [{"role": "user", "content": result["comment"]}]}

judge_graph = StateGraph(MessagesState).add_node(judge_response)...

# Reflection system
reflection_app = create_reflection_graph(assistant_graph, judge_graph)
```

**What We Have**: Nothing ❌

**What We Need**: Memory consolidation as reflection workflow

---

### 5. **Procedural Memory (Self-Modifying Instructions)** [[Source](https://github.com/langchain-ai/langgraph/concepts/memory.md)]

**Discovery**: Agents can self-reflect and update their own instructions.

**Pattern**:
```python
# Node that USES instructions
def call_model(state, store: BaseStore):
    namespace = ("agent_instructions",)
    instructions = store.get(namespace, key="agent_a")[0]
    prompt = f"{instructions.value['instructions']}\n\n{state['messages']}"
    ...

# Node that UPDATES instructions
def update_instructions(state, store: BaseStore):
    current = store.search(("instructions",))[0]
    prompt = f"Given: {current.value['instructions']}\nConversation: {state['messages']}\nImprove these instructions:"
    output = llm.invoke(prompt)
    store.put(("agent_instructions",), "agent_a", {"instructions": output['new_instructions']})
```

**What We Have**: Nothing ❌

**What We Need**: Agents that evolve their behavior based on experience

---

### 6. **Multi-Agent Memory** [[Source](https://github.com/langchain-ai/langgraph/docs/agents/multi-agent.md)]

**Discovery**: Each agent can have its own memory, plus shared memory.

**Pattern**:
```python
# Agent-specific memory
agent_a_namespace = ("agent", "agent_a", "memories")
agent_b_namespace = ("agent", "agent_b", "memories")

# Shared memory (team knowledge)
shared_namespace = ("team", "shared", "facts")

# Each agent searches both personal + shared
def agent_a_node(state, *, store: BaseStore):
    personal = store.search(agent_a_namespace, query=query)
    shared = store.search(shared_namespace, query=query)
    combined = personal + shared
    ...
```

**What We Have**: Only user-agent memory ❌

**What We Need**: Agent-to-agent, multi-agent collaborative memory

---

### 7. **Scheduled Extraction (Background Task)** [[Source](https://github.com/francescofano/langgraph-telegram-bot)]

**Discovery**: Production bots use scheduled extraction, not per-turn.

**Pattern**:
```python
# Telegram bot example
@scheduler.scheduled_job('interval', minutes=15)
async def extract_memories_batch():
    """Extract memories from recent conversations in batch."""
    # Find conversations with new messages
    recent = db.query(Conversation).filter(
        Conversation.last_message_at > last_extraction_time,
        Conversation.message_count >= 5
    ).all()
    
    for conv in recent:
        await extract_memories(conv)
        conv.last_memory_extraction = datetime.utcnow()
    
    db.commit()
```

**What We Have**: Per-turn extraction (inefficient) ❌

**What We Need**: Scheduled background task

---

## 🏗️ **Architecture Decision: Code Flow vs Agent Workflows**

### **Critical Distinction**

Based on LangGraph research and production patterns, memory operations split into two categories:

#### **Traditional Code Flow (Deterministic Operations)**

**Use For**:
- ✅ Memory injection (every turn)
- ✅ Background extraction (scheduled batch)
- ✅ Data validation
- ✅ Database operations

**Why**:
- Reliable and consistent
- Structured output required
- No reasoning needed
- Cost-effective (single LLM call)
- Deterministic prompts

**Pattern**:
```python
# Example: Background extraction
async def extract_memories(conversation, messages):
    text = format_messages(messages)
    
    # Direct LLM call with structured prompt
    llm = get_ecosystem_llm(ecosystem_id, "chat")
    response = llm.invoke(EXTRACTION_PROMPT.format(text=text))
    
    # Validate and save
    memories = parse_and_validate(response)
    for mem in memories:
        store.put(namespace, uuid4(), mem)
```

---

#### **Agent-Driven Workflows (Reasoning Operations)**

**Use For**:
- ✅ Memory consolidation (duplicate detection)
- ✅ Reflection (pattern recognition)
- ✅ Meta-cognition (self-improvement)
- ✅ Complex decision-making

**Why**:
- Requires judgment and reasoning
- Benefits from tool access
- Can query, reflect, plan
- Adaptive behavior
- Natural fit for agent capabilities

**Pattern**:
```python
# Example: Consolidation as agent workflow
from langgraph.prebuilt import create_react_agent

# Admin agent with full capabilities
admin_agent = create_react_agent(
    llm=get_ecosystem_llm(ecosystem_id, "reasoning"),
    tools=[search_memories, consolidate_tool, update_memory],
    prompt="""You are a memory consolidation expert.
    
    Review the user's memories and:
    1. Identify duplicates and related items
    2. Consolidate them into concise entries
    3. Update importance scores based on patterns
    4. Remove redundant information
    
    Use your tools to search, analyze, and update memories."""
)

# Invoke agent workflow
result = admin_agent.invoke({
    "messages": [{
        "role": "user", 
        "content": f"Consolidate memories for user {user_id}"
    }]
})
```

---

### **4-Level Memory Architecture**

```
┌─────────────────────────────────────────────────────────────┐
│ LEVEL 1: Automatic Injection (Code Flow)                    │
│ - Search relevant memories based on query                   │
│ - Inject into system prompt via `prompt` parameter          │
│ - NO LLM call needed (semantic search only)                 │
│ - Happens every turn                                        │
└─────────────────────────────────────────────────────────────┘
                            ↓
┌─────────────────────────────────────────────────────────────┐
│ LEVEL 2: Explicit Tools (Agent-Driven)                      │
│ - Agent has save_memory, recall_memory tools                │
│ - Agent decides when to save (context-aware)                │
│ - User can prompt: "Remember this!"                         │
│ - Flexible, adaptive to conversation                        │
└─────────────────────────────────────────────────────────────┘
                            ↓
┌─────────────────────────────────────────────────────────────┐
│ LEVEL 3: Background Extraction (Code Flow)                  │
│ - Every 15 minutes: analyze recent conversations            │
│ - Traditional code + single LLM call                        │
│ - Structured prompt, validated output                       │
│ - Catches things agent missed (backup mechanism)            │
└─────────────────────────────────────────────────────────────┘
                            ↓
┌─────────────────────────────────────────────────────────────┐
│ LEVEL 4: Consolidation/Reflection (Agent Workflow)          │
│ - Daily/on-demand: Admin agent reviews memories             │
│ - Agent reasoning with tool access                          │
│ - Consolidates duplicates, updates importance               │
│ - True meta-cognition and self-improvement                  │
└─────────────────────────────────────────────────────────────┘
```

---

### **Why This Hybrid Approach?**

| Operation | Method | Reasoning |
|-----------|--------|-----------|
| **Injection** | Code | Fast, free, reliable |
| **User saves** | Agent tool | Context-aware, user control |
| **Extraction** | Code + LLM | Reliable, structured, cost-effective |
| **Consolidation** | Agent workflow | Needs judgment, benefits from reasoning |
| **Reflection** | Agent workflow | Complex analysis, pattern recognition |

**Key Insight**: Use traditional code when you need reliability and structure. Use agent workflows when you need reasoning and judgment.

---

## 🎯 Development Roadmap

### **Phase 1: Fix Current Integration Gaps** (2-3 hours)

#### 1.1 Memory in All Graph Types
**Problem**: Memory only works in user-agent with scratchpad  
**Solution**: Add memory to multi-agent, agent-to-agent, basic user-agent

**Files**:
- `modules/conversations/graph_factory.py`

**Changes**:
```python
def _build_multi_agent_graph(self, conversation):
    # Add store parameter
    # Each agent node searches own + shared memory
    
def _build_agent_to_agent_graph(self, conversation):
    # Agents remember what they know about each other
```

#### 1.2 Use Prompt Function Pattern
**Problem**: Manual memory injection in graph nodes  
**Solution**: Use `prompt` parameter in `create_react_agent`

**Files**:
- `modules/conversations/graph_factory.py`

**Changes**:
```python
def build_memory_prompt(state, *, store: BaseStore, user_id, ecosystem_id):
    """Prepare prompt with memory context."""
    namespace = (ecosystem_id, "user", user_id, "general")
    items = store.search(namespace, query=state["messages"][-1].content, limit=3)
    memories = "\n".join(f"- {item.value['text']}" for item in items)
    
    system_prompt = f"""You are {agent.name}.

## What I Remember About You
{memories if memories else 'No memories yet'}

## Memory Tools Available
- save_memory(content, category, importance): Remember important facts
- recall_memory(query): Search my memories
- update_memory(memory_id, content): Update existing memory
- list_my_memories(category): See what I know

Use these tools to remember preferences and important information."""
    
    return [{"role": "system", "content": system_prompt}] + state["messages"]

# Then in create_react_agent:
agent = create_react_agent(
    llm,
    tools=tools + memory_tools,
    prompt=build_memory_prompt,  # ← Clean injection
    store=store
)
```

#### 1.3 Enhanced System Prompts
**Problem**: Agents don't know they have memory  
**Solution**: Memory-aware system prompts

**Files**:
- `modules/conversations/graph_factory.py`

---

### **Phase 2: Scheduled Extraction** (1-2 hours)

#### 2.1 Extraction Tracking Table
**Migration**:
```python
class MemoryExtractionLog(Base):
    __tablename__ = "memory_extraction_logs"
    
    id = Column(Integer, primary_key=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"))
    extracted_at = Column(DateTime, default=datetime.utcnow)
    message_count_at_extraction = Column(Integer)
    memories_extracted = Column(Integer)
    extraction_duration_ms = Column(Float)
    status = Column(String)  # 'success', 'failed', 'skipped'
```

#### 2.2 Remove Per-Turn Extraction
**File**: `modules/conversations/graph_executor.py`

**Remove**:
```python
# Lines 165-168
asyncio.create_task(
    self._extract_memories_from_conversation(conversation)
)
```

#### 2.3 Add Scheduled Task
**File**: `modules/scheduler.py` or `modules/tasks/memory_extraction.py`

**Add**:
```python
@scheduler.scheduled_job('interval', minutes=15)
async def extract_memories_batch():
    """
    Extract memories from conversations that:
    1. Have >= 5 new messages since last extraction
    2. Are user-agent type
    3. Haven't been extracted in last hour
    """
    from modules.conversations.memory_extractor import get_memory_extractor
    from modules.database import SessionLocal
    
    db = SessionLocal()
    try:
        # Find conversations needing extraction
        one_hour_ago = datetime.utcnow() - timedelta(hours=1)
        
        conversations = db.query(Conversation).join(
            Message, Message.conversation_id == Conversation.id
        ).outerjoin(
            MemoryExtractionLog,
            MemoryExtractionLog.conversation_id == Conversation.id
        ).group_by(Conversation.id).having(
            func.count(Message.id) >= 5,  # At least 5 messages
            func.max(Message.created_at) > one_hour_ago,  # Recent activity
            or_(
                MemoryExtractionLog.extracted_at.is_(None),  # Never extracted
                MemoryExtractionLog.extracted_at < one_hour_ago  # Not recently extracted
            )
        ).all()
        
        logger.info(f"Found {len(conversations)} conversations for memory extraction")
        
        extractor = get_memory_extractor(db)
        
        for conv in conversations:
            start_time = time.time()
            try:
                # Get recent messages
                messages = db.query(Message).filter(
                    Message.conversation_id == conv.id
                ).order_by(Message.created_at.desc()).limit(20).all()
                messages = list(reversed(messages))
                
                # Extract
                memory_ids = await extractor.extract_from_conversation(
                    conversation=conv,
                    messages=messages
                )
                
                # Log success
                log = MemoryExtractionLog(
                    conversation_id=conv.id,
                    message_count_at_extraction=len(messages),
                    memories_extracted=len(memory_ids),
                    extraction_duration_ms=(time.time() - start_time) * 1000,
                    status='success'
                )
                db.add(log)
                
                logger.info(
                    f"Extracted {len(memory_ids)} memories from conversation {conv.id}"
                )
                
            except Exception as e:
                logger.error(f"Failed to extract memories from conversation {conv.id}: {e}")
                log = MemoryExtractionLog(
                    conversation_id=conv.id,
                    message_count_at_extraction=0,
                    memories_extracted=0,
                    extraction_duration_ms=(time.time() - start_time) * 1000,
                    status='failed'
                )
                db.add(log)
        
        db.commit()
        
    finally:
        db.close()
```

---

### **Phase 3: Reflection & Consolidation** (3-4 hours)

#### 3.1 Memory Consolidation Workflow (AGENT-DRIVEN)
**File**: `modules/workflows/memory_consolidation_workflow.py`

**Architecture**: Use **Admin Agent** for consolidation (not traditional code flow)

**Why Agent-Driven**:
- Requires judgment and reasoning
- Benefits from tool access and context
- Can adapt to patterns and user style
- Natural meta-cognition capability

**Pattern**:
```python
"""
Memory Consolidation Workflow - AGENT-DRIVEN

Triggered: Daily or on-demand
Purpose: Review and consolidate user memories
Agent: Admin agent with reasoning capability

This is a LangGraph agent workflow, not traditional code flow.
The admin agent uses memory tools to review, analyze, and consolidate.
"""

from langgraph.graph import StateGraph, START, END, MessagesState
from langgraph.prebuilt import create_react_agent
from typing import TypedDict

class ConsolidationState(TypedDict):
    user_id: int
    ecosystem_id: int
    messages: list  # Agent conversation
    summary: str  # Final summary

# Create memory consolidation tools for admin agent
@tool
def list_user_memories(
    user_id: int,
    ecosystem_id: int,
    category: str = "general",
    store: Annotated[BaseStore, InjectedStore]
) -> str:
    """List all memories for a user."""
    namespace = (ecosystem_id, "user", user_id, category)
    memories = store.list(namespace)
    
    return "\n".join([
        f"ID: {m.key} | {m.value['text']} (importance: {m.value.get('importance', 0.5)})"
        for m in memories
    ])

@tool
def consolidate_memories(
    memory_ids: list[str],
    consolidated_text: str,
    importance: float,
    user_id: int,
    ecosystem_id: int,
    category: str,
    store: Annotated[BaseStore, InjectedStore]
) -> str:
    """Consolidate multiple memories into one."""
    namespace = (ecosystem_id, "user", user_id, category)
    
    # Create consolidated memory
    new_id = str(uuid.uuid4())
    store.put(
        namespace,
        new_id,
        {
            "text": consolidated_text,
            "importance": importance,
            "consolidated_from": memory_ids,
            "consolidated_at": datetime.utcnow().isoformat()
        }
    )
    
    # Delete old memories
    for mem_id in memory_ids:
        store.delete(namespace, mem_id)
    
    return f"Consolidated {len(memory_ids)} memories into {new_id}"

# Create admin agent with consolidation tools
def create_consolidation_agent(ecosystem_id: int):
    """Create admin agent for memory consolidation."""
    from modules.cascading_config import CascadingConfigManager
    
    config_manager = CascadingConfigManager()
    provider, model = config_manager.get_default_model(
        ecosystem_id=ecosystem_id,
        capability="reasoning"  # Use best model
    )
    
    llm_client = get_llm_client(provider, cfg, ecosystem_id)
    llm = llm_client.to_langchain_model(model=model, temperature=0.3)
    
    system_prompt = """You are a memory consolidation expert.

Your role is to review a user's memories and improve their organization.

Tasks:
1. List all user memories using list_user_memories
2. Identify duplicates and highly related memories
3. Consolidate related memories into concise, clear entries
4. Preserve important details while removing redundancy
5. Update importance scores based on patterns

Guidelines:
- Consolidate 2+ similar memories into one clear statement
- Keep critical information (allergies, requirements) at importance 1.0
- Remove vague or redundant entries
- Maintain user's voice and preferences
- Be thorough but efficient

Use your tools to search, analyze, and consolidate memories."""
    
    return create_react_agent(
        llm=llm,
        tools=[list_user_memories, consolidate_memories, search_memories, update_memory],
        prompt=system_prompt
    )

# Consolidation workflow (graph that invokes admin agent)
def run_consolidation(state):
    """Run consolidation using admin agent."""
    agent = create_consolidation_agent(state["ecosystem_id"])
    
    # Agent task
    result = agent.invoke({
        "messages": [{
            "role": "user",
            "content": f"Review and consolidate all memories for user ID {state['user_id']}. "
                      f"Look for duplicates and related items to consolidate."
        }]
    })
    
    # Extract summary from agent's final message
    summary = result["messages"][-1].content
    
    return {"messages": result["messages"], "summary": summary}

# Build simple workflow that invokes agent
builder = StateGraph(ConsolidationState)
builder.add_node("consolidate", run_consolidation)
builder.add_edge(START, "consolidate")
builder.add_edge("consolidate", END)

consolidation_workflow = builder.compile(store=store)

# Usage:
# result = consolidation_workflow.invoke({
#     "user_id": 123,
#     "ecosystem_id": 1,
#     "messages": []
# })
```

**Key Difference from Traditional Code**:
- ❌ **Not**: Fixed prompts → Parse JSON → Loop and save
- ✅ **Instead**: Admin agent with tools → Reasoning → Adaptive consolidation
- ✅ **Benefits**: Agent can ask questions, explore patterns, make judgment calls

#### 3.2 Reflection as Tool
**File**: `modules/tools/memory_tools.py`

**Add**:
```python
@tool
def reflect_on_memories(
    query: str,
    config: RunnableConfig
) -> str:
    """
    Reflect on memories and generate insights.
    
    Use this to understand patterns in what you remember about the user.
    """
    store = get_store()
    user_id = config["configurable"]["user_id"]
    ecosystem_id = config["configurable"]["ecosystem_id"]
    
    namespace = (ecosystem_id, "user", user_id, "general")
    memories = store.search(namespace, query=query, limit=10)
    
    # Use LLM to reflect
    llm = get_ecosystem_llm(ecosystem_id, capability="chat")
    prompt = f"""
    Reflect on these memories about the user:
    
    {format_memories(memories)}
    
    Question: {query}
    
    Provide insights and patterns you notice.
    """
    
    result = llm.invoke(prompt)
    return result.content
```

---

### **Phase 4: Multi-Agent Memory** (2-3 hours)

#### 4.1 Agent-Specific Memory
**Pattern**:
```python
# Each agent gets own namespace
agent_a_namespace = (ecosystem_id, "agent", agent_a.id, "knowledge")
agent_b_namespace = (ecosystem_id, "agent", agent_b.id, "knowledge")

# Agents can remember:
# - What they learned
# - Their specializations
# - Past successes/failures
```

#### 4.2 Shared Team Memory
**Pattern**:
```python
# Shared workspace
team_namespace = (ecosystem_id, "team", "shared", "facts")

# When one agent learns something broadly useful:
store.put(
    team_namespace,
    key="fact_123",
    value={"text": "User prefers Python over JavaScript", "learned_by": agent_a.id}
)

# Other agents can access:
shared_memories = store.search(team_namespace, query="programming preferences")
```

#### 4.3 Agent-to-Agent Memory
**Pattern**:
```python
# What Agent A knows about Agent B
relationship_namespace = (ecosystem_id, "relationship", f"{agent_a.id}_{agent_b.id}", "observations")

# Agent A observes Agent B's behavior
store.put(
    relationship_namespace,
    key="obs_1",
    value={"text": "Agent B is good at debugging", "confidence": 0.9}
)
```

---

## 📊 Implementation Priority Matrix

| Feature | Impact | Effort | Priority | Estimated Time |
|---------|--------|--------|----------|----------------|
| Memory in all graph types | **HIGH** | Low | P0 | 2h |
| Use prompt function pattern | **HIGH** | Low | P0 | 1h |
| Enhanced system prompts | **MEDIUM** | Low | P0 | 1h |
| Scheduled extraction | **HIGH** | Medium | P1 | 2h |
| Extraction tracking | **LOW** | Low | P1 | 1h |
| Memory consolidation workflow | **HIGH** | High | P2 | 3h |
| Reflection tools | **MEDIUM** | Medium | P2 | 2h |
| Agent-specific memory | **MEDIUM** | Medium | P3 | 2h |
| Shared team memory | **MEDIUM** | Low | P3 | 1h |
| Agent-to-agent memory | **LOW** | Medium | P3 | 2h |

**Total Estimated Time**: ~17 hours
**Phases**: 4
**Can be done incrementally**: Yes

---

## 🔍 Key Architectural Decisions

### 1. **BaseStore over Custom Implementation**
**Decision**: Continue using our PostgreSQL-backed BaseStore  
**Rationale**: Aligns with LangGraph patterns, production-ready

### 2. **Scheduled Extraction over Per-Turn**
**Decision**: Move to 15-minute scheduled task  
**Rationale**: More efficient, follows production patterns (Telegram bot reference)

### 3. **Prompt Function Injection**
**Decision**: Use `prompt` parameter in `create_react_agent`  
**Rationale**: Cleaner, standard LangGraph pattern

### 4. **Reflection as Workflow**
**Decision**: Consolidation as separate workflow, not inline  
**Rationale**: Can be triggered on-demand or scheduled, doesn't slow conversations

### 5. **Multi-Tenant Namespacing**
**Decision**: Continue (ecosystem_id, entity_type, entity_id, category) pattern  
**Rationale**: Supports all use cases (user, agent, team, relationship memories)

---

## 🎓 Lessons from Research

### 1. **LangGraph Evolution**
- v0.5.x: Simple memory
- v0.6.0+: BaseStore, semantic search, multi-field indexing
- **Our status**: Using v0.6.0 patterns ✅

### 2. **Production Patterns**
- Scheduled extraction (15-30 min intervals)
- DB-backed stores (PostgreSQL, Redis)
- Multi-field embedding (content + context)
- Reflection workflows for consolidation

### 3. **Agent Awareness**
- Agents MUST know they have memory
- Tools should be explicitly mentioned in prompts
- Reflection encourages better memory usage

### 4. **Multi-Agent Complexity**
- Each agent needs own memory
- Shared workspace for team knowledge
- Relationship graphs for agent-to-agent

---

## ✅ Implementation Checklist

### Phase 1: Integration Fixes
- [ ] Add memory to multi-agent graphs
- [ ] Add memory to agent-to-agent graphs
- [ ] Add memory to basic user-agent (without scratchpad)
- [ ] Refactor to use `prompt` function pattern
- [ ] Enhanced memory-aware system prompts
- [ ] Test all graph types with memory

### Phase 2: Scheduled Extraction
- [ ] Create `MemoryExtractionLog` table
- [ ] Remove per-turn extraction hook
- [ ] Add scheduled extraction task (15 min interval)
- [ ] Add extraction criteria (>= 5 messages, 1 hour since last)
- [ ] Add batch processing
- [ ] Add monitoring/logging

### Phase 3: Reflection
- [ ] Create memory consolidation workflow
- [ ] Add reflection tool
- [ ] Add scheduled consolidation (daily)
- [ ] Add on-demand consolidation endpoint
- [ ] Test consolidation quality

### Phase 4: Multi-Agent
- [ ] Agent-specific memory namespaces
- [ ] Shared team memory
- [ ] Agent-to-agent relationship memory
- [ ] Test multi-agent memory isolation
- [ ] Test shared memory updates

---

## 📝 Notes for Implementation

1. **Start with Phase 1**: Fixes current gaps, high impact, low effort
2. **Phase 2 is critical**: Scheduled extraction solves inefficiency
3. **Phase 3 is powerful**: Reflection/consolidation = agent evolution
4. **Phase 4 is advanced**: Only needed for complex multi-agent systems

5. **Testing Strategy**:
   - Unit tests for each memory function
   - Integration tests for graph + memory
   - End-to-end tests for extraction + consolidation
   - Performance tests for scheduled tasks

6. **Monitoring**:
   - Extraction success rate
   - Memory count per user
   - Consolidation effectiveness
   - Search performance

7. **Documentation**:
   - Update testing guide
   - Add reflection examples
   - Document multi-agent patterns
   - API reference for memory tools

---

**Ready to proceed with implementation?**

**Recommended order**: Phase 1 → Phase 2 → Phase 3 → Phase 4

Each phase is independently valuable and can be deployed separately.

