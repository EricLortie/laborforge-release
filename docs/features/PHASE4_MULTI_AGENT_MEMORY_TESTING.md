# Phase 4: Multi-Agent Memory Testing Guide

## 🎯 Overview

This guide covers testing for Phase 4 of the memory system implementation:
- **Agent-specific memory** (agents remember their own learnings)
- **Shared team memory** (multi-agent conversations with shared context)
- **Memory handoffs** (context transfer between agents)
- **Multi-agent coordination** (agents collaborate with full context preservation)

---

## 📋 Prerequisites

Before testing Phase 4, ensure Phases 1-3 are working:
- ✅ User memories (Phase 1-2)
- ✅ Memory consolidation (Phase 3)
- ✅ Agents can save/recall memories

---

## 🧪 Test Suite

### **Test 1: Agent-Specific Memory (5 mins)**

**Purpose**: Verify agents can maintain their own personal knowledge base.

**Steps**:

1. **Have an agent save its own memory**:
   - Chat with an agent
   - Agent encounters a pattern or makes a decision
   - Agent should use `save_agent_memory` to remember it

2. **Verify agent can recall its own memories**:
   ```
   User: "What have you learned from helping users?"
   Agent: [should use recall_agent_memory to answer]
   ```

3. **Test cross-conversation persistence**:
   - Start a NEW conversation with the SAME agent
   - Ask it about what it learned before
   - Should recall memories from previous conversation

4. **Test agent isolation**:
   - Chat with a DIFFERENT agent
   - That agent should NOT have access to the first agent's memories
   - Each agent has its own knowledge base

**Expected Result**:
- ✅ Agents can save memories about their experiences
- ✅ Memories persist across conversations
- ✅ Agent memories are isolated (no cross-contamination)
- ✅ Agents can recall their own learnings

**Example Interaction**:
```
User: "I prefer TypeScript over JavaScript"
Agent: "Got it, I'll save that preference."
      [saves_agent_memory: "This user prefers TypeScript"]
      [Also saves to user memory for next conversations]

[Later, different user with same agent]
User: "What programming languages do users prefer?"
Agent: [recalls_agent_memory about language preferences]
      "In my experience, many users prefer TypeScript..."
```

---

### **Test 2: Shared Team Memory (10 mins)**

**Purpose**: Verify multi-agent conversations can share context via team memory.

**Prerequisites**: You need a multi-agent conversation setup (e.g., debate or collaboration).

**Steps**:

1. **Start a multi-agent conversation**:
   - Create a debate or collaboration conversation
   - Multiple agents should participate

2. **Have agents share information via team memory**:
   ```
   Research Agent: "I found 3 OAuth2 libraries suitable for FastAPI"
                   [saves_team_memory with findings]
   
   Coding Agent: [accesses same conversation]
                 [should see team memory from Research Agent]
                 "Based on what was researched, I'll use Authlib..."
   ```

3. **Verify memory visibility**:
   - All agents in the conversation should see team memories
   - Agents can use `recall_team_memory` to search shared context
   - `list_team_memories` shows all shared information

4. **Test namespace isolation**:
   - Start a DIFFERENT multi-agent conversation
   - Team memories should be isolated per conversation
   - Conversation A's team memory is NOT visible in conversation B

**Expected Result**:
- ✅ Agents can share context via `save_team_memory`
- ✅ All agents in conversation can access team memories
- ✅ Team memories are scoped to conversation
- ✅ Different conversations have isolated team memories

**Example Interaction**:
```
[Conversation 1: Research + Coding agents]
Research Agent: "User needs OAuth2. I've researched: Authlib, OAuthLib, httpx-oauth"
                [saves_team_memory: "OAuth2 research complete"]

Coding Agent: "Let me check what was researched..."
              [recalls_team_memory: "OAuth2"]
              "I see we have 3 options. I'll implement with Authlib."

[Conversation 2: Different agents]
Other Agent: [recalls_team_memory from Conversation 1]
             [returns: "No team memories found" - correct isolation]
```

---

### **Test 3: Memory Handoffs (15 mins)**

**Purpose**: Test context transfer when one agent hands off to another.

**Prerequisites**: Multi-agent conversation where agents can hand off.

**Steps**:

1. **Agent A gathers context**:
   ```
   Research Agent: "I've analyzed the user's requirements:
                    - Backend: FastAPI
                    - Auth: OAuth2
                    - Providers: Google, GitHub
                    Now handing off to coding agent..."
   ```

2. **Agent A transfers context**:
   ```python
   # Agent A uses:
   transfer_context_to_agent(
       target_agent_id=coding_agent.id,
       context_summary="User needs OAuth2 for FastAPI",
       key_points=[
           "Backend is FastAPI",
           "Need Google and GitHub providers",
           "User has JWT experience"
       ]
   )
   ```

3. **Agent B receives handoff**:
   ```
   Coding Agent: [automatically or manually calls receive_handoff_context]
                 "I received the context from Research Agent. 
                  Starting implementation based on:
                  - FastAPI backend
                  - OAuth2 with Google & GitHub..."
   ```

4. **Verify handoff persistence**:
   - Handoff context should be available throughout Agent B's work
   - Agent B can reference it multiple times
   - Context includes summary + key points

**Expected Result**:
- ✅ Agent A can transfer rich context to Agent B
- ✅ Agent B receives full context (summary + key points)
- ✅ Handoff is persisted and accessible
- ✅ Context is also visible in team memory for transparency

**Example Interaction**:
```
[Multi-agent conversation: Research → Coding → Testing]

Research Agent: "I've completed research on OAuth2 libraries.
                 Transferring to Coding Agent with findings..."
                [transfer_context_to_agent(
                    target=coding_agent,
                    summary="OAuth2 research complete",
                    key_points=["Authlib recommended", "Google+GitHub needed"]
                )]

Coding Agent: "Receiving handoff..."
              [receive_handoff_context()]
              "Got it! Research found: Authlib is best fit.
               I'll implement OAuth2 with Google and GitHub providers."
              [Starts coding based on handoff context]

Testing Agent: [Later receives handoff from Coding Agent]
               "Received implementation details, starting tests..."
```

---

### **Test 4: Cross-Namespace Memory Access (5 mins)**

**Purpose**: Verify proper memory isolation and scope.

**Steps**:

1. **Test agent memory isolation**:
   - Agent A saves agent memory
   - Agent B should NOT see Agent A's personal memories
   - Use `list_agent_memories` to verify

2. **Test team memory visibility**:
   - In multi-agent conversation, all agents should see team memories
   - Use `recall_team_memory` from different agents
   - All should return the same shared context

3. **Test user memory access**:
   - All agents should still see USER memories (Phase 1-2)
   - This is separate from agent/team memories
   - User preferences should be available to all agents

**Expected Memory Scopes**:
```
User Memories:
  Namespace: (ecosystem_id, "user", user_id, category)
  Visibility: ALL agents can see
  Purpose: User preferences, history, goals

Agent Memories:
  Namespace: (ecosystem_id, "agent", agent_id, category)
  Visibility: ONLY that agent
  Purpose: Agent's personal learnings and knowledge

Team Memories:
  Namespace: (ecosystem_id, "team", conversation_id, category)
  Visibility: ALL agents in THAT conversation
  Purpose: Shared context for collaboration

Handoff Memories:
  Namespace: (ecosystem_id, "handoff", from_agent, to_agent, conversation_id)
  Visibility: Source and target agents
  Purpose: Context transfer during handoffs
```

---

### **Test 5: Agent Learning Over Time (20 mins)**

**Purpose**: Test agents actually get smarter from experience.

**Steps**:

1. **Baseline: Ask agent about a topic**:
   ```
   User: "How do users typically handle authentication?"
   Agent: [gives generic answer - no specific learnings yet]
   ```

2. **Have multiple conversations with the agent**:
   - Conversation 1: User prefers OAuth2
   - Conversation 2: User likes Authlib library
   - Conversation 3: User avoids password storage
   
3. **Agent should save learnings**:
   ```
   [After each conversation, agent uses save_agent_memory:]
   - "Users prefer OAuth2 over password auth"
   - "Authlib is popular choice for FastAPI"
   - "Users want to avoid storing passwords"
   ```

4. **Test learned knowledge**:
   ```
   [New conversation, different user]
   User: "How should I implement authentication?"
   Agent: [recalls_agent_memory about auth patterns]
          "Based on what I've learned, I recommend OAuth2.
           Many users successfully use Authlib with FastAPI.
           This avoids storing passwords directly..."
   ```

**Expected Result**:
- ✅ Agent accumulates knowledge over time
- ✅ Agent applies learned patterns to new situations
- ✅ Agent becomes more helpful with experience
- ✅ Learning is persistent (survives restarts)

---

### **Test 6: Multi-Agent Collaboration Workflow (30 mins)**

**Purpose**: End-to-end test of multi-agent memory in a realistic scenario.

**Scenario**: User wants to implement OAuth2 authentication

**Agents**:
- **Research Agent**: Investigates options
- **Coding Agent**: Implements solution
- **Testing Agent**: Verifies implementation

**Full Workflow**:

1. **Research Phase**:
   ```
   User: "I need OAuth2 for my FastAPI app"
   
   Research Agent:
   - Researches OAuth2 libraries
   - Saves findings to TEAM memory
   - Transfers context to Coding Agent
   - [save_team_memory: "OAuth2 research findings"]
   - [transfer_context_to_agent: coding_agent]
   ```

2. **Coding Phase**:
   ```
   Coding Agent:
   - Receives handoff from Research Agent
   - [receive_handoff_context()]
   - Accesses team memory for details
   - [recall_team_memory: "OAuth2"]
   - Implements based on research
   - Saves implementation notes to TEAM memory
   - [save_team_memory: "OAuth2 implementation complete"]
   - Transfers to Testing Agent
   - [transfer_context_to_agent: testing_agent]
   ```

3. **Testing Phase**:
   ```
   Testing Agent:
   - Receives handoff from Coding Agent
   - [receive_handoff_context()]
   - Reviews team memory for requirements
   - [recall_team_memory: "OAuth2 requirements"]
   - Creates tests based on implementation notes
   - [recall_team_memory: "OAuth2 implementation"]
   - Reports results to team
   - [save_team_memory: "Testing complete - all passed"]
   ```

4. **All Agents Learn**:
   ```
   Each agent saves to AGENT memory:
   - Research Agent: "OAuth2 research methodology worked well"
   - Coding Agent: "Authlib integration pattern successful"
   - Testing Agent: "OAuth2 testing checklist effective"
   ```

**Expected Result**:
- ✅ Full context preserved throughout workflow
- ✅ No information loss at handoffs
- ✅ All agents have access to team history
- ✅ Each agent builds personal knowledge
- ✅ Team memory provides audit trail

---

## 🔍 Verification Checklist

### **Database Validation**:

```sql
-- Check agent memories
SELECT memory_id, entity_type, entity_id, content, category
FROM agent_memories
WHERE entity_type = 'agent'
ORDER BY created_at DESC;

-- Check team memories
SELECT memory_id, entity_type, entity_id, content
FROM agent_memories
WHERE entity_type = 'team'
ORDER BY created_at DESC;

-- Check handoffs
SELECT memory_id, entity_type, structured_data
FROM agent_memories
WHERE entity_type = 'handoff'
ORDER BY created_at DESC;

-- Verify namespace isolation
SELECT entity_type, entity_id, COUNT(*) as memory_count
FROM agent_memories
GROUP BY entity_type, entity_id;
```

### **Logs**:

```bash
# Check agent memory operations
docker-compose -f docker/docker-compose.dev.yml logs api | grep "Agent.*saved memory"

# Check team memory operations
docker-compose -f docker/docker-compose.dev.yml logs api | grep "team memory"

# Check handoffs
docker-compose -f docker/docker-compose.dev.yml logs api | grep "handoff"
```

---

## 📊 Success Criteria

Phase 4 is successful if:

1. ✅ **Agent Memory**: Agents maintain personal knowledge bases
2. ✅ **Team Memory**: Multi-agent conversations share context
3. ✅ **Handoffs**: Context transfers seamlessly between agents
4. ✅ **Isolation**: Proper namespace scoping (agent/team/user)
5. ✅ **Persistence**: All memories survive restarts
6. ✅ **Learning**: Agents demonstrably improve over time
7. ✅ **Collaboration**: Multi-agent workflows maintain full context

---

## 🐛 Common Issues & Solutions

### **Issue 1: Agent can't save memories**
**Symptom**: `save_agent_memory` returns "Agent ID not available"

**Solution**:
- Ensure `agent_id` is in graph state
- Check `graph_executor.py` includes `agent_id` in `input_state`
- Verify agent is using Phase 4 tools

### **Issue 2: Team memories not visible**
**Symptom**: `recall_team_memory` returns "No results"

**Solution**:
- Check `conversation_id` is in state
- Verify both agents are in SAME conversation
- Use `list_team_memories` to see what's actually stored

### **Issue 3: Handoff context missing**
**Symptom**: `receive_handoff_context` returns "No handoff found"

**Solution**:
```python
# Check handoffs in database
from modules.models import AgentMemory
handoffs = db.query(AgentMemory).filter(
    AgentMemory.entity_type == "handoff"
).all()
print(f"Found {len(handoffs)} handoffs")
```

### **Issue 4: Memory namespace confusion**
**Symptom**: Agent sees wrong memories or no memories

**Solution**:
- Check entity_type in database (should be 'agent', 'team', or 'handoff')
- Verify entity_id matches agent_id/conversation_id
- Review namespace tuples in code

---

## 🚀 Advanced Testing

### **Performance Test**: 
- Create 100 agent memories
- Search with `recall_agent_memory`
- Should return results in < 1 second

### **Concurrency Test**:
- Have 3 agents in a conversation
- All save team memories simultaneously
- All should be persisted correctly

### **Handoff Chain Test**:
- Agent A → Agent B → Agent C → Agent D
- Each handoff includes context from previous
- Agent D should have full context from A, B, C

---

## 🎉 Completion

Phase 4 is complete when:
- All 6 tests pass
- Database shows proper namespace isolation
- Multi-agent workflows maintain full context
- Agents demonstrably learn and improve

**Next steps**: Deploy to production and monitor real-world multi-agent collaboration!

