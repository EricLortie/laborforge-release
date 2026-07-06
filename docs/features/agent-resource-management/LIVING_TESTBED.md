# Living TestBed: Ecosystem Group Chat Integration

**Version**: 1.2.0  
**Date**: 2025-01-07  
**Status**: 🎯 Design Specification

---

## 🎯 Vision

**Make the Ecosystem Group Chat a living test bed for the honor system**, where every agent message automatically triggers the full assessment workflow, providing:

- ✅ **Real-world testing**: Organic testing through actual agent conversations
- ✅ **End-to-end validation**: Proves all components work together
- ✅ **Visible demonstration**: Users see the system working in real-time
- ✅ **Front-end configuration**: Fully manageable through UI
- ✅ **Seeded automatically**: Works immediately after database seeding

---

## 🔄 Seeding Flow (Enhanced)

```
┌──────────────────────────────────────────────────────┐
│ 1. Ecosystems/Providers/Agents Seeded               │
│    ✅ Already implemented                             │
└──────────────────────────────────────────────────────┘
                      ↓
┌──────────────────────────────────────────────────────┐
│ 2. Workflows Seeded                                  │
│    ✅ agent-self-assessment workflow                  │
│    ✅ Node types registered                           │
│    ✅ Trigger rules configured                        │
└──────────────────────────────────────────────────────┘
                      ↓
┌──────────────────────────────────────────────────────┐
│ 3. Ecosystem Group Chats Created                     │
│    ✅ All agents as participants                      │
│    ✅ Orchestrator from ecosystem 1                   │
│    🆕 Assessment workflow enabled in rules            │
└──────────────────────────────────────────────────────┘
                      ↓
┌──────────────────────────────────────────────────────┐
│ 4. Agents Start Conversing                           │
│    📨 Agent sends message                             │
│    ↓                                                  │
│    🔍 System detects: assess_agent_messages = true    │
│    ↓                                                  │
│    ⚡ Triggers agent-self-assessment workflow         │
│    ↓                                                  │
│    🤖 Agent self-assesses message cost                │
│    ↓                                                  │
│    ⚖️  Judge validates (if enabled)                   │
│    ↓                                                  │
│    📊 Pattern check runs                              │
│    ↓                                                  │
│    💾 Cost recorded & slot released                   │
│    ↓                                                  │
│    ✨ User sees assessment in UI                      │
└──────────────────────────────────────────────────────┘
```

---

## 🔧 Implementation Components

### 1. **Conversation Rules** (✅ Implemented)

```python
# In ecosystem_groupchat_seeder.py
conversation_rules={
    "seeded_conversation": True,
    "ecosystem_groupchat": True,
    "auto_created": True,
    "max_iterations": 50,
    "description": "Default group chat with all ecosystem agents",
    "orchestrator_prompt": "...",
    
    # 🆕 LIVING TEST BED CONFIGURATION
    "enable_cost_assessment": True,
    "assessment_workflow_slug": "agent-self-assessment",
    "assess_agent_messages": True,  # Trigger for each agent message
    "live_testing_mode": True  # Mark as test bed
}
```

**What Each Flag Does**:
- `enable_cost_assessment`: Master switch for assessment triggering
- `assessment_workflow_slug`: Which workflow to call (agent-self-assessment)
- `assess_agent_messages`: Trigger on agent messages (not user messages)
- `live_testing_mode`: Visual indicator in UI that this is a test bed

### 2. **ConversationGraphExecutor Extension** (⚠️ Needs Implementation)

Add assessment triggering logic:

```python
# modules/conversations/graph_executor.py

async def execute_turn(self, conversation, user_message, user, metadata=None):
    """Execute conversation turn with assessment triggering."""
    
    # ... existing execution logic ...
    
    async for chunk in graph.astream(input_state, config):
        processed_chunk = self._process_chunk(chunk, conversation)
        
        # 🆕 Check if this is an agent message and assessment is enabled
        if self._should_trigger_assessment(processed_chunk, conversation):
            await self._trigger_assessment_workflow(
                conversation=conversation,
                agent_message=processed_chunk,
                chunk_metadata=metadata
            )
        
        yield processed_chunk

def _should_trigger_assessment(
    self,
    chunk: Dict[str, Any],
    conversation: Conversation
) -> bool:
    """Check if assessment should be triggered for this message."""
    rules = conversation.conversation_rules or {}
    
    # Must be enabled globally
    if not rules.get("enable_cost_assessment", False):
        return False
    
    # Must be configured to assess agent messages
    if not rules.get("assess_agent_messages", False):
        return False
    
    # Must be an agent message (not user/system)
    if chunk.get("sender_type") != "agent":
        return False
    
    # Must have content (not empty message)
    if not chunk.get("content"):
        return False
    
    return True

async def _trigger_assessment_workflow(
    self,
    conversation: Conversation,
    agent_message: Dict[str, Any],
    chunk_metadata: Optional[Dict[str, Any]]
):
    """Trigger assessment workflow for agent message."""
    from modules.workflows.executor import WorkflowExecutor
    from modules.resource_management import QuotaManager
    
    agent_id = agent_message.get("sender_id")
    if not agent_id:
        return
    
    rules = conversation.conversation_rules or {}
    workflow_slug = rules.get("assessment_workflow_slug", "agent-self-assessment")
    
    try:
        # Create assessment record
        quota_manager = QuotaManager(self.db)
        assessment_record = quota_manager.create_assessment_record(
            agent_id=agent_id,
            ecosystem_id=conversation.ecosystem_id,
            action_type="message",  # 🆕 New action type for chat messages
            action_details={
                "conversation_id": conversation.id,
                "message_content": agent_message.get("content", "")[:500],
                "message_id": agent_message.get("message_id"),
                "conversation_type": conversation.conversation_type,
                "is_group_chat": True
            },
            duration_ms=0,  # Instant for messages
            success=True,
            conversation_id=conversation.id
        )
        
        # Get workflow
        from modules.models import LangGraphWorkflow
        workflow = self.db.query(LangGraphWorkflow).filter(
            LangGraphWorkflow.slug == workflow_slug,
            LangGraphWorkflow.is_active == True
        ).first()
        
        if not workflow:
            logger.warning(f"Assessment workflow '{workflow_slug}' not found")
            return
        
        # Execute assessment workflow (non-blocking)
        executor = WorkflowExecutor(self.db)
        await executor.execute_workflow(
            workflow_id=workflow.id,
            input_state={
                "agent_id": agent_id,
                "action_type": "message",
                "action_details": assessment_record["action_details"],
                "duration_ms": 0,
                "success": True,
                "conversation_id": conversation.id
            },
            triggered_by="system",
            background=True  # 🔑 Run in background, don't block conversation
        )
        
        logger.info(
            f"Triggered assessment workflow for agent {agent_id} "
            f"in conversation {conversation.id}"
        )
        
    except Exception as e:
        logger.error(f"Failed to trigger assessment workflow: {e}")
        # Don't fail the conversation if assessment fails
```

### 3. **Message Type Cost Estimation** (⚠️ Needs Update)

Update `CostEstimator` to handle message action type:

```python
# modules/resource_management/cost_estimator.py

DEFAULT_ESTIMATES = {
    'tool_call': 5,
    'mcp_call': 5,
    'message': 1,  # ✅ Already present!
    'scheduled_task': 10,
    'workflow_node': 2,
}
```

✅ Already configured!

### 4. **Frontend UI Enhancement** (Future Work)

Show assessment status in chat UI:

```typescript
// frontend/src/components/chat/MessageRenderer.tsx

<MessageCard>
  <MessageContent>{message.content}</MessageContent>
  
  {/* 🆕 Show cost assessment for agent messages */}
  {message.sender_type === 'agent' && message.cost_assessment && (
    <CostAssessmentBadge>
      <Chip 
        size="small" 
        label={`Cost: ${message.cost_assessment.final_cost} pts`}
        color={message.cost_assessment.flagged ? "warning" : "success"}
        icon={<AccountBalanceIcon />}
      />
      {message.cost_assessment.validated && (
        <Chip 
          size="small" 
          label="Validated" 
          color="primary"
          icon={<GavelIcon />}
        />
      )}
    </CostAssessmentBadge>
  )}
</MessageCard>
```

---

## 📊 What Gets Tested

### Every Agent Message Triggers:

1. **Pre-Check**: Concurrency and quota validation
2. **Assessment Record Creation**: Database insert
3. **Workflow Execution**: Full LangGraph workflow
4. **Agent Self-Assessment**: LLM call to assess cost
5. **Judge Validation** (if enabled): Second LLM call
6. **Pattern Detection**: Historical analysis
7. **Cost Recording**: Database update
8. **Quota Deduction**: Points subtracted
9. **Slot Release**: Concurrency counter decremented

### Visible in UI:

- Message appears in chat
- Cost badge shows on agent message
- Agent quota updates in real-time
- Assessment history in admin panel
- Pattern flags if detected

---

## 🎮 User Experience

### 1. After Seeding

User navigates to `/chat` and sees:

```
🏠 Ecosystem: LaborForge
💬 All Agents Group Chat (5 agents) [🧪 Live Test Bed]

Orchestrator: Welcome! I'm coordinating this team. Let's discuss...

Research Assistant: I can help with web research. What are we focusing on?
  [💰 Cost: 1 pt] [✅ Validated]

Data Analyst: I'll analyze any data you need. Ready when you are!
  [💰 Cost: 1 pt] [✅ Validated]

Content Writer: Happy to draft content based on research and analysis.
  [💰 Cost: 1 pt] [🔍 Pattern: Consistent]
```

### 2. Each Agent Message

- Message appears instantly
- Assessment runs in background (non-blocking)
- Cost badge appears after ~2-3 seconds
- If Judge validation enabled, shows "Validated" badge
- If pattern detected, shows warning

### 3. Configuration in UI

User can go to `/conversations/{id}/settings`:

```
⚙️ Conversation Settings

Assessment Configuration:
  [✓] Enable Cost Assessment
  [✓] Assess Agent Messages
  [ ] Assess User Messages
  [ ] Enable Judge Validation (adds 2-3s delay)
  
  Workflow: [agent-self-assessment ▼]
  
  [Save Settings]
```

---

## 🧪 Testing Scenarios

### Scenario 1: Normal Operation

```
User: "Can someone research AI trends for 2025?"
  [No assessment - user message]

Orchestrator: "Research Assistant, can you help with this?"
  [💰 Cost: 1 pt] [✅ OK]

Research Assistant: "I'll search for that now..." [uses web_search tool]
  [💰 Cost: 6 pts] [✅ Validated by Judge]
  (5 pts for web_search + 1 pt for message)

Research Assistant: "Here's what I found: ..." [returns results]
  [💰 Cost: 1 pt] [✅ OK]
```

### Scenario 2: Concurrency Blocking

```
Agent A: "I'm processing request 1..." [💰 Assessing... 🔄]
Agent A: "Also handling request 2..." [❌ BLOCKED - 1/1 in progress]

[After assessment 1 completes]
Agent A: "Also handling request 2..." [✅ OK - 0/1, now 1/1]
```

### Scenario 3: Pattern Detection

```
Agent B: "Done!" [💰 Cost: 0 pts]
Agent B: "Finished!" [💰 Cost: 0 pts]
Agent B: "Complete!" [💰 Cost: 0 pts]
...
Agent B: "All set!" [💰 Cost: 0 pts] [⚠️ FLAGGED - Excessive zero costs]
```

---

## 🔄 Seeding Integration

### Update Seeding Script

```python
# modules/yaml_seeder.py

# ... existing seeding steps ...

# 12. Seed ecosystem group chats (WITH ASSESSMENT ENABLED)
logger.info("Seeding ecosystem group chats with live assessment testing...")
try:
    from modules.conversations.ecosystem_groupchat_seeder import EcosystemGroupChatSeeder
    
    seeder = EcosystemGroupChatSeeder(self.db)
    groupchat_results = seeder.seed_all_ecosystem_groupchats()
    
    results["ecosystem_groupchats"] = groupchat_results
    logger.info(
        f"SUCCESS: Ecosystem group chats seeded as living test beds - "
        f"{groupchat_results.get('conversations_created', 0)} created, "
        f"each configured to trigger assessment workflows"
    )
except Exception as e:
    logger.warning(f"Ecosystem group chat seeding failed: {e}")
    results["ecosystem_groupchats"] = {"error": str(e)}
```

---

## ✅ Implementation Status

| Component | Status | Notes |
|-----------|--------|-------|
| Conversation Rules | ✅ Complete | Flags added to seeder |
| Assessment Record Creation | ✅ Complete | QuotaManager supports "message" type |
| Cost Estimation | ✅ Complete | CostEstimator has message default (1 pt) |
| Workflow Nodes | ✅ Complete | All 4 nodes implemented, method bugs fixed |
| Judge Agent | ✅ Complete | Enabled in ecosystem 1 |
| Graph Executor Extension | ✅ Complete | All 3 methods implemented |
| Agent Message Detection | ✅ Complete | Node-to-agent mapping working |
| Background Execution | ✅ Complete | Uses asyncio.create_task() |
| Frontend UI | 🔜 Future | Cost badges on messages |
| Configuration UI | 🔜 Future | Toggle assessment in conversation settings |

---

## 🚀 Next Steps

1. **Extend ConversationGraphExecutor** (priority: HIGH)
   - Add `_should_trigger_assessment()` method
   - Add `_trigger_assessment_workflow()` method
   - Test with ecosystem group chat

2. **Update CostEstimator** (priority: LOW)
   - ✅ Already has "message" default (1 pt)
   - Can be refined based on message length/complexity

3. **Frontend UI** (priority: MEDIUM)
   - Add cost badges to agent messages
   - Show validation status
   - Add conversation settings panel

4. **Documentation** (priority: HIGH)
   - ✅ This document
   - Update SEEDING_READINESS.md with living test bed info
   - Add testing guide

---

## 💡 Key Benefits

1. **Zero Manual Setup**: Works immediately after seeding
2. **Real Testing**: Actual agent conversations test the system
3. **Visible Results**: Users see costs in real-time
4. **Configurable**: Can enable/disable per conversation
5. **Non-Blocking**: Assessments run in background
6. **Production-Ready**: Same flow used for real actions

---

**Status**: Design complete, partial implementation (seeder updated), executor extension needed for full functionality.
