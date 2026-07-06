# Multi-Agent Conversations & Scheduled Task Integration

## 🔍 **The Gap: What's NOT Connected**

### Current State
**The seeded multi-agent conversations (v0.24.0) are STATIC demonstration data** - they do NOT automatically execute or "start happening."

**What exists**:
- ✅ 3 seeded conversations with pre-written messages (demo data for UI)
- ✅ Backend infrastructure (LangGraph workflows, system agents, orchestrator)
- ✅ UI visualization (timeline, swim lanes, participant panel)
- ✅ Scheduled task system (6 tasks: model sync, health check, etc.)

**What's MISSING**:
- ❌ No scheduled task that executes multi-agent conversations
- ❌ No automatic trigger to run the seeded conversations
- ❌ No workflow executor scheduled task
- ❌ No protection mechanism for concurrent conversation execution

---

## 📊 **Current Seeded Conversations (Static Data)**

### 1. Research Collaboration
```
Status: Active (but not executing)
Type: supervised-group
Messages: 2 pre-written messages
Participants: Orchestrator, Researcher
Purpose: Demo for UI visualization
```

### 2. Customer Support
```
Status: Active (but not executing)
Type: mixed-group
Messages: 2 pre-written messages
Participants: User, Support Agent, Technical Agent
Purpose: Demo for UI visualization
```

### 3. Creative Brainstorming
```
Status: Active (but not executing)
Type: network-group
Messages: 1 pre-written message
Participants: Orchestrator, Creative Agent
Purpose: Demo for UI visualization
```

**Key Point**: These conversations have `status="active"` but **no execution mechanism**. They're read-only demonstrations.

---

## ❌ **What's NOT in Scheduled Tasks**

### Scheduled Tasks Inventory (6 Total)

| Task | Schedule | Purpose | Executes Conversations? |
|------|----------|---------|-------------------------|
| 1. Model Sync | Monday 2 AM | Sync provider models | ❌ NO |
| 2. Codebase Analysis | Sunday 3 AM | Analyze repo | ❌ NO |
| 3. Health Check | Daily 3 AM | Monitor system health | ❌ NO (single agent) |
| 4. AI Research | Daily 4 AM | Research AI ecosystem | ❌ NO (single agent) |
| 5. Memory Extraction | Every 15 min | Extract conversation memories | ❌ NO (background process) |
| 6. Weekly Agent Chat | Sunday 2 AM | Agent shares learnings | ❌ NO (single agent, not multi-agent) |

**Result**: ❌ **ZERO** scheduled tasks execute multi-agent conversations.

---

## 🔗 **How to Connect Them (What Needs to Be Built)**

### Option 1: Scheduled Multi-Agent Conversation Task

#### Create New Scheduled Task:
```python
# modules/seed_complete_database.py - add to seed_scheduled_tasks()

multi_agent_demo_task = Task(
    task_id=str(uuid.uuid4()),
    ecosystem_id=admin_agent.ecosystem_id,
    created_by="system",
    provider="system",
    action_type="workflow_execution",
    description="Weekly multi-agent demo: Execute seeded conversations",
    input_data={
        "workflow_type": "multi_agent_conversation",
        "conversation_ids": [
            "<research_collab_id>",
            "<customer_support_id>",
            "<creative_brainstorm_id>"
        ],
        "execution_mode": "sequential",  # Execute one at a time
        "max_concurrent": 1,  # Prevent overload
        "max_duration_per_conversation": 1800  # 30 minutes max
    },
    scheduled_for=datetime.now(timezone.utc),
    status="scheduled",
    requires_approval=False,
    schedule="0 5 * * 6",  # Every Saturday at 5 AM UTC
    priority="low",
    task_type="system",
    task_category="self_test",
    function_name="execute_multi_agent_conversations",
    function_params={
        "mode": "demo",
        "conversation_pattern": "all"
    },
    cron_expression="0 5 * * 6",
    timezone="UTC",
    max_retries=1,
    retry_delay=3600,
    execution_timeout=7200  # 2 hours for all conversations
)
```

#### What This Task Would Do:
1. Fetch seeded multi-agent conversations (`status="active"`, `metadata.demo=True`)
2. For each conversation:
   - Check if already completed (skip if done)
   - Execute next turn via `WorkflowExecutor`
   - Wait for orchestrator decision
   - Route to next agent
   - Repeat until `max_turns` reached or conversation complete
3. Save results back to conversation
4. Update conversation status

---

### Option 2: Continuous Conversation Executor (Background Service)

#### New Background Service:
```python
# modules/scheduler/conversation_executor_task.py

async def execute_active_conversations():
    """
    Background task that continuously executes active multi-agent conversations.
    
    Runs every 5 minutes, checks for conversations that need advancement.
    """
    db = SessionLocal()
    
    # Find active multi-agent conversations
    active_conversations = db.query(Conversation).filter(
        Conversation.status == "active",
        Conversation.conversation_type.in_([
            "supervised-group", "network-group", "mixed-group", "agent-agent"
        ]),
        Conversation.updated_at < datetime.now(timezone.utc) - timedelta(minutes=5)  # Not recently updated
    ).limit(5).all()  # Max 5 at a time
    
    for conversation in active_conversations:
        # Check if conversation is complete
        if conversation.message_count >= conversation.conversation_rules.get("max_turns", 20):
            conversation.status = "completed"
            db.commit()
            continue
        
        # Execute next turn
        try:
            await execute_conversation_turn(conversation)
        except Exception as e:
            logger.error(f"Failed to execute conversation {conversation.id}: {e}")
            # Continue to next conversation
    
    db.close()


# Register with APScheduler
def register_conversation_executor_task(scheduler):
    """Register conversation executor task with APScheduler."""
    scheduler.add_job(
        execute_active_conversations,
        trigger="interval",
        minutes=5,
        id="conversation_executor",
        replace_existing=True,
        misfire_grace_time=300,  # 5 minutes
        max_instances=1  # Only 1 instance at a time
    )
```

#### What This Does:
- Runs every 5 minutes
- Finds active multi-agent conversations
- Executes one turn per conversation (up to 5 conversations)
- Max 1 instance running at a time (prevents overload)
- Automatically completes conversations when max turns reached

---

## 🛡️ **Protection Mechanisms (What Needs to Be Added)**

### 1. Conversation Execution Concurrency Limiter

#### Problem:
Without limits, multiple conversations could execute simultaneously, overwhelming:
- LLM API (rate limits, costs)
- Database (too many writes)
- System resources (CPU, memory)

#### Solution: Conversation Executor Semaphore
```python
# modules/conversations/execution_limiter.py

class ConversationExecutionLimiter:
    """Limit concurrent multi-agent conversation executions."""
    
    def __init__(self, max_concurrent: int = 3):
        self.max_concurrent = max_concurrent
        self.semaphore = asyncio.Semaphore(max_concurrent)
        self.active_conversations = set()
    
    async def acquire(self, conversation_id: int) -> bool:
        """Acquire execution slot for conversation."""
        if conversation_id in self.active_conversations:
            return False  # Already executing
        
        acquired = await self.semaphore.acquire()
        if acquired:
            self.active_conversations.add(conversation_id)
        return acquired
    
    async def release(self, conversation_id: int):
        """Release execution slot."""
        if conversation_id in self.active_conversations:
            self.active_conversations.remove(conversation_id)
            self.semaphore.release()


# Global instance
conversation_limiter = ConversationExecutionLimiter(max_concurrent=3)
```

#### Usage:
```python
async def execute_conversation_turn(conversation: Conversation):
    """Execute one turn of a multi-agent conversation."""
    
    # Acquire execution slot
    if not await conversation_limiter.acquire(conversation.id):
        logger.info(f"Conversation {conversation.id} already executing or limit reached")
        return
    
    try:
        # Execute turn via WorkflowExecutor
        await workflow_executor.execute_turn(conversation)
    finally:
        # Always release
        await conversation_limiter.release(conversation.id)
```

**Protection**: Max 3 conversations execute concurrently, regardless of scheduled tasks or manual triggers.

---

### 2. Per-Conversation Rate Limiting

#### Problem:
A single conversation could spiral into infinite loops:
- Agent A calls tool → calls Agent B → calls Agent A → ...
- Orchestrator keeps routing back and forth
- Costs spiral, system slows down

#### Solution: Per-Conversation Turn Tracker
```python
# modules/models.py - Add to Conversation model

class Conversation(Base):
    # Existing fields...
    
    # NEW: Execution tracking
    turns_executed_today: int = Column(Integer, default=0)
    last_turn_at: datetime = Column(TIMESTAMP(timezone=True), nullable=True)
    max_turns_per_day: int = Column(Integer, default=50)
    execution_cost_today: float = Column(Float, default=0.0)
    max_cost_per_day: float = Column(Float, default=5.0)  # $5 max per day


# In conversation executor:
async def execute_conversation_turn(conversation: Conversation):
    """Execute one turn with rate limiting."""
    
    # Check daily turn limit
    if conversation.turns_executed_today >= conversation.max_turns_per_day:
        logger.warning(f"Conversation {conversation.id} hit daily turn limit ({conversation.max_turns_per_day})")
        conversation.status = "paused"
        db.commit()
        return
    
    # Check daily cost limit
    if conversation.execution_cost_today >= conversation.max_cost_per_day:
        logger.warning(f"Conversation {conversation.id} hit daily cost limit (${conversation.max_cost_per_day})")
        conversation.status = "paused"
        db.commit()
        return
    
    # Execute turn
    result = await workflow_executor.execute_turn(conversation)
    
    # Update tracking
    conversation.turns_executed_today += 1
    conversation.last_turn_at = datetime.now(timezone.utc)
    conversation.execution_cost_today += result.cost
    db.commit()
```

**Protection**: 
- Max 50 turns per conversation per day
- Max $5 cost per conversation per day
- Pauses conversation if limits hit

---

### 3. Scheduled Task Concurrency Protection (Already Exists)

#### Existing Protection:
```python
# modules/scheduler/config.py
max_concurrent_jobs: int = 10  # Already protects scheduled tasks
max_running_jobs_per_task: int = 1  # Only 1 instance of same task
```

#### If Conversation Executor Task Added:
```python
# Only 1 conversation executor task runs at a time
# Inside that task, max 3 conversations execute concurrently
# Each conversation limited to 50 turns/day and $5/day

# Net result:
# - Max 1 executor task (APScheduler limit)
# - Max 3 conversations in executor (semaphore limit)
# - Max 50 turns per conversation per day
# - Max $5 per conversation per day
# - Grand total: Max 3 concurrent, max $15/day if all 3 hit limits
```

**Protection**: Multi-layered limits prevent overload.

---

### 4. Workflow-Level Timeout Protection

#### Add to WorkflowExecutor:
```python
# modules/workflows/executor.py

class WorkflowExecutor:
    async def execute_turn(
        self,
        conversation: Conversation,
        timeout: int = 300  # 5 minutes per turn
    ):
        """Execute one turn with timeout."""
        
        try:
            # Execute with timeout
            result = await asyncio.wait_for(
                self._execute_turn_internal(conversation),
                timeout=timeout
            )
            return result
        
        except asyncio.TimeoutError:
            logger.error(f"Conversation {conversation.id} turn timed out after {timeout}s")
            # Mark conversation as failed
            conversation.status = "failed"
            conversation.conversation_metadata["failure_reason"] = "Turn execution timeout"
            db.commit()
            raise
```

**Protection**: Each turn limited to 5 minutes, prevents hanging conversations.

---

## 📈 **Recommended Implementation Plan**

### Phase 1: Add Conversation Executor Background Task (v0.26.0)
**Priority**: High  
**Effort**: 2-3 days

**Tasks**:
1. Create `modules/scheduler/conversation_executor_task.py`
2. Implement `execute_active_conversations()`
3. Register with APScheduler (every 5 minutes)
4. Add `ConversationExecutionLimiter` (max 3 concurrent)
5. Test with seeded conversations

**Result**: Seeded conversations automatically execute and complete.

---

### Phase 2: Add Per-Conversation Rate Limiting (v0.26.0)
**Priority**: High  
**Effort**: 1 day

**Tasks**:
1. Add fields to `Conversation` model:
   - `turns_executed_today`
   - `last_turn_at`
   - `execution_cost_today`
2. Create Alembic migration
3. Update conversation executor to check limits
4. Pause conversations that hit limits
5. Add daily reset job (midnight UTC)

**Result**: Conversations protected from infinite loops and cost overruns.

---

### Phase 3: Add Workflow-Level Timeouts (v0.26.1)
**Priority**: Medium  
**Effort**: 1 day

**Tasks**:
1. Add timeout to `WorkflowExecutor.execute_turn()`
2. Handle `asyncio.TimeoutError`
3. Mark conversations as failed if timeout
4. Add retry logic (optional)

**Result**: Hanging conversations automatically fail instead of blocking executor.

---

### Phase 4: Add Monitoring & Alerts (v0.27.0)
**Priority**: Medium  
**Effort**: 2 days

**Tasks**:
1. Track metrics:
   - Conversations executed per hour
   - Average execution time per turn
   - Conversations hitting rate limits
   - Total costs per day
2. Add alerts:
   - Executor failing repeatedly
   - Costs exceeding budget
   - Too many paused conversations
3. Add dashboard endpoint (`/api/conversations/executor/stats`)

**Result**: Visibility into conversation execution health.

---

## 🎯 **Summary: Current Gap vs What's Needed**

### What EXISTS Today:
- ✅ Scheduled task system (6 tasks, all protected)
- ✅ Seeded multi-agent conversations (3 demos, static data)
- ✅ LangGraph workflows (orchestrator, agents, tools)
- ✅ UI visualization (timeline, swim lanes, participant panel)
- ✅ Backend infrastructure (85% complete)

### What's MISSING:
- ❌ Conversation executor scheduled task
- ❌ Concurrency limiter for conversation execution
- ❌ Per-conversation rate limiting (turns/day, cost/day)
- ❌ Workflow timeout protection
- ❌ Automatic trigger to execute seeded conversations

### Why Seeded Conversations Don't "Start Happening":
**They're static demo data, not actively executing.**

To make them execute:
1. Add conversation executor background task (runs every 5 minutes)
2. Add concurrency limiter (max 3 conversations at once)
3. Add per-conversation limits (50 turns/day, $5/day)
4. Add workflow timeouts (5 minutes per turn)

### Protection Once Implemented:
```
APScheduler Global Limit: Max 10 concurrent jobs (all tasks)
  ↓
Conversation Executor Task: Max 1 instance at a time
  ↓
Concurrency Limiter: Max 3 conversations executing
  ↓
Per-Conversation Limit: Max 50 turns/day, $5/day per conversation
  ↓
Workflow Timeout: Max 5 minutes per turn
  ↓
Agent Quota System: Max actions per agent

= Multi-layered protection, impossible to overload
```

---

## 🚦 **Recommendation**

**For MVP (v0.25.0)**:
- ✅ **Ship as-is** (seeded conversations as static demo data)
- ✅ UI works perfectly for viewing demonstrations
- ✅ No execution = no risk, no costs

**For Production (v0.26.0)**:
- ⏳ Implement conversation executor task
- ⏳ Add concurrency + rate limiting
- ⏳ Add monitoring
- ⏳ Test with real LLM execution

**Estimated Work**: 4-5 days to fully integrate conversations with scheduler.

---

## 📝 **Code Checklist**

### Files to Create:
- [ ] `modules/scheduler/conversation_executor_task.py` (executor logic)
- [ ] `modules/conversations/execution_limiter.py` (concurrency limiter)
- [ ] `alembic/versions/XXXX_add_conversation_execution_tracking.py` (migration)

### Files to Modify:
- [ ] `modules/models.py` (add execution tracking fields to Conversation)
- [ ] `modules/workflows/executor.py` (add timeout handling)
- [ ] `runtime/api.py` (register conversation executor task at startup)
- [ ] `modules/seed_complete_database.py` (optional: add scheduled task)

### Configuration to Add:
```python
# modules/scheduler/config.py
conversation_executor_enabled: bool = True
conversation_executor_interval_minutes: int = 5
max_concurrent_conversations: int = 3
max_turns_per_conversation_per_day: int = 50
max_cost_per_conversation_per_day: float = 5.0
conversation_turn_timeout_seconds: int = 300
```

---

## ✅ **Final Answer**

**Q: How do seeded conversations integrate with scheduled tasks?**  
**A**: They DON'T (yet). They're static demo data.

**Q: Do they start happening automatically?**  
**A**: NO. They need a conversation executor task (not implemented).

**Q: How is the system protected against too many running at once?**  
**A**: It's NOT (yet). Protection needs to be added:
- Concurrency limiter (max 3)
- Per-conversation rate limits (50 turns/day, $5/day)
- Workflow timeouts (5 min/turn)
- APScheduler limits (max 10 jobs)

**Q: Should this be fixed for MVP?**  
**A**: NO. Static demos are sufficient for v0.25.0.

**Q: When should this be implemented?**  
**A**: v0.26.0 (after MVP launch, before production scaling).

**Estimated Work**: 4-5 days (all phases).

**Priority**: Medium (not blocking MVP, but needed for production).

