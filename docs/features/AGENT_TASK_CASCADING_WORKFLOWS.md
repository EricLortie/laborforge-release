# Agent Task Cascading Workflows

**Status**: ✅ Implemented  
**Version**: 1.0  
**Last Updated**: 2025-01-27

## Overview

LaborForge supports **cascading agent-to-agent workflows** where agents can create tasks for other agents using the `create_agent_task` tool. This enables autonomous multi-agent collaboration, quality assurance, and escalation patterns.

## Core Concept

```
User → Agent A → Analysis → Task Created → Agent B → Further Analysis → Task Created → Agent C
```

Agents can:
1. **Create tasks** for other agents using `create_agent_task()` tool
2. **Execute tasks** via the universal `_execute_agent_task()` executor
3. **Cascade workflows** by creating follow-up tasks based on analysis results

## Architecture

### Key Components

| Component | Purpose | Location |
|-----------|---------|----------|
| **create_agent_task** | Tool for creating agent tasks | `modules/tools/agent_tools.py` |
| **_execute_agent_task** | Universal task executor | `modules/scheduler/__init__.py` |
| **Analysis Factory** | Creates analysis tasks | `modules/conversations/analysis_factory.py` |
| **Task Scheduler** | Executes tasks | `modules/scheduler/__init__.py` |
| **Monitoring System** | Tracks task lifecycle | `modules/monitoring/event_bus.py` |

### Task Routing

Tasks with `function_name="conversation_analysis"` route to `_execute_agent_task()`:

```python
# modules/scheduler/__init__.py (lines 520-522, 618-620)
elif task.function_name == "conversation_analysis":
    # Route conversation analysis tasks to agent task executor (has monitoring events)
    result = await self._execute_agent_task(task, db)
```

## Workflow Patterns

### 1. Conversation Analysis Workflow

**Trigger**: User completes conversation with agent  
**Flow**: User → Agent → Summarizer → Admin Agent / Robopsychologist

```
┌─────────────┐
│ User chats  │
│ with Agent  │
└──────┬──────┘
       │
       ▼
┌─────────────────────────────────┐
│ should_trigger_analysis()       │
│ Checks:                         │
│ - Message count threshold       │
│ - Keywords present              │
│ - Long conversation             │
│ - Ecosystem config              │
└──────┬──────────────────────────┘
       │ trigger=True
       ▼
┌─────────────────────────────────┐
│ create_analysis_task()          │
│ Creates task for Summarizer     │
│ - function_name: conversation_  │
│   analysis                      │
│ - agent_id: summarizer.id       │
│ - conversation_type: convers    │
│   ation_analysis                │
└──────┬──────────────────────────┘
       │
       ▼
┌─────────────────────────────────┐
│ _execute_agent_task()           │
│ Executes Summarizer             │
│ - Checks quota                  │
│ - Creates conversation          │
│ - Invokes agent                 │
│ - Tracks cost                   │
└──────┬──────────────────────────┘
       │
       ▼
┌─────────────────────────────────┐
│ Summarizer analyzes             │
│ Returns ConversationAnalysis    │
│ Output with flags:              │
│ - needs_human_review            │
│ - agent_performance_issue       │
│ - escalation_required           │
│ - positive_interaction          │
└──────┬──────────────────────────┘
       │
       ├─────────────────────────────┐
       │                             │
       ▼                             ▼
┌──────────────────┐    ┌─────────────────────┐
│ IF performance   │    │ IF escalation       │
│ issue:           │    │ required:           │
│                  │    │                     │
│ create_perform   │    │ create_escalation   │
│ ance_review_     │    │ _task()             │
│ task()           │    │                     │
│                  │    │                     │
│ → Robopsychol    │    │ → Admin Agent       │
│   ogist          │    │                     │
└──────────────────┘    └─────────────────────┘
```

### 2. Performance Review Workflow

**Trigger**: `agent_performance_issue` flag set by Summarizer  
**Flow**: Summarizer → Robopsychologist → Coaching Task

```python
# Summarizer detects performance issue
analysis_result = {
    "flags": {
        "agent_performance_issue": True,
        "performance_issue_reason": "Agent failed to use search tool for real-time data"
    }
}

# Summarizer uses create_agent_task tool
create_agent_task(
    agent_slug="robopsychologist",
    task_description="Review Agent X performance in conversation 42",
    message="Agent failed to use search tool when user asked for current weather...",
    priority="high"
)
```

**Robopsychologist analyzes and creates coaching task**:
```python
# Robopsychologist's response
{
    "analysis": "Agent X needs training on when to use search tools",
    "recommendations": [
        "Add 'when to use search' examples to agent memory",
        "Update agent instructions to emphasize real-time data needs"
    ],
    "action": "create_agent_task for Admin Agent to update agent config"
}
```

### 3. Escalation Workflow

**Trigger**: `escalation_required` flag set by Summarizer  
**Flow**: Summarizer → Admin Agent → Human Notification

```python
# Summarizer detects escalation need
analysis_result = {
    "flags": {
        "escalation_required": True,
        "escalation_reason": "User reported critical system outage"
    }
}

# Summarizer uses create_agent_task tool
create_agent_task(
    agent_slug="admin-agent",
    task_description="URGENT: System outage reported by user",
    message="User in conversation 42 reported inability to access dashboard...",
    priority="urgent"
)
```

**Admin Agent responds**:
```python
# Admin Agent's actions
{
    "actions_taken": [
        "Verified system status - dashboard API is down",
        "Created incident ticket",
        "Notified on-call engineer"
    ],
    "user_response": "We've identified the issue and are working on it. ETA 15 minutes."
}
```

### 4. Positive Interaction Workflow

**Trigger**: `positive_interaction` flag set by Summarizer  
**Flow**: Summarizer → save_agent_memory()

```python
# Summarizer detects excellent interaction
analysis_result = {
    "flags": {
        "positive_interaction": True,
        "positive_reason": "Perfect tool usage, clear communication, user satisfaction"
    }
}

# Summarizer uses save_agent_memory tool
save_agent_memory(
    agent_id=agent.id,
    memory_type="example",
    content="Excellent weather query handling: User asked 'What's the weather in Halifax?', agent correctly used tavily_search_tool, provided clear formatted response.",
    importance=0.9
)
```

## The `create_agent_task` Tool

### Tool Definition

```python
# modules/tools/agent_tools.py
@tool
def create_agent_task(
    agent_slug: str,
    task_description: str,
    message: str,
    priority: str = "normal",
    requires_approval: bool = False,
    ecosystem_id: Optional[int] = None
) -> str:
    """
    Create a task for another agent to execute.
    
    Use this when you need another agent to:
    - Review something (Robopsychologist for performance issues)
    - Take action (Admin Agent for escalations)
    - Analyze something (Summarizer for deep analysis)
    
    Args:
        agent_slug: Target agent slug (e.g., 'admin-agent', 'robopsychologist')
        task_description: Brief description of the task
        message: Detailed message/prompt for the agent
        priority: 'low', 'normal', 'high', 'urgent'
        requires_approval: Whether task needs approval before execution
        ecosystem_id: Ecosystem ID (auto-detected if not provided)
    
    Returns:
        Task ID and status
    """
```

### Usage Examples

#### Example 1: Request Performance Review

```python
# Summarizer agent detects performance issue
create_agent_task(
    agent_slug="robopsychologist",
    task_description="Review Agent X tool usage in conversation 42",
    message="""
    Agent X failed to use the search tool when user asked for current weather.
    
    Conversation:
    User: "What's the weather in Halifax?"
    Agent: "I don't have access to current weather data."
    
    Issue: Agent has tavily_search_tool available but didn't use it.
    
    Please review and provide coaching recommendations.
    """,
    priority="high"
)
```

#### Example 2: Escalate to Admin

```python
# Summarizer agent detects critical issue
create_agent_task(
    agent_slug="admin-agent",
    task_description="URGENT: User reported system outage",
    message="""
    User in conversation 42 reported critical issue:
    - Cannot access dashboard
    - Getting 500 errors
    - Affecting production work
    
    User sentiment: Frustrated, urgent need
    
    Please investigate and respond to user.
    """,
    priority="urgent"
)
```

#### Example 3: Request Deep Analysis

```python
# Agent requests help from Summarizer
create_agent_task(
    agent_slug="summarizer",
    task_description="Analyze conversation patterns for Agent X",
    message="""
    Please perform a deep analysis of Agent X's last 10 conversations.
    
    Focus on:
    - Tool usage patterns
    - Response quality trends
    - Common user intents
    - Areas for improvement
    
    Provide recommendations for agent optimization.
    """,
    priority="normal"
)
```

## Task Execution Flow

### 1. Task Creation

```python
# Agent uses create_agent_task tool
task = create_agent_task(
    agent_slug="robopsychologist",
    task_description="Review performance",
    message="Agent X needs coaching on tool usage..."
)

# Task stored in database
Task(
    task_id="abc-123",
    function_name="conversation_analysis",  # Routes to _execute_agent_task
    input_data={
        "agent_id": robopsychologist.id,
        "message": "Agent X needs coaching...",
        "conversation_type": "agent-agent"
    }
)
```

### 2. Task Scheduling

```python
# Scheduler picks up task
scheduler = UnifiedTaskScheduler()
scheduler.add_task(task)

# Task scheduled for immediate execution
task.scheduled_for = datetime.now(timezone.utc)
task.status = TaskStatus.SCHEDULED
```

### 3. Task Execution

```python
# _execute_agent_task() handles execution
async def _execute_agent_task(task: Task, db: Session):
    # 1. Check quota
    quota_check = await quota_manager.check_action_allowed(agent_id, ...)
    
    # 2. Create conversation
    conversation = Conversation(
        agent_id=robopsychologist.id,
        conversation_type="agent-agent",  # Agent-to-agent workflow
        conversation_metadata={"task_id": task.task_id}
    )
    
    # 3. Create user message with task prompt
    user_message = Message(
        conversation_id=conversation.id,
        content="Agent X needs coaching on tool usage...",
        role="user"
    )
    
    # 4. Execute agent
    agent_response = await _generate_agent_response(
        conversation=conversation,
        agent=robopsychologist,
        user_message=user_message,
        db=db
    )
    
    # 5. Store result
    task.result = {
        "conversation_id": conversation.id,
        "agent_response": agent_response.content,
        "cost": conversation.execution_cost_today
    }
    
    # 6. Emit monitoring events
    await emit_task_event(TASK_COMPLETED, task_id=task.task_id)
```

### 4. Result Storage

```python
# Task result stored in database
task.result = {
    "success": True,
    "conversation_id": 123,
    "agent_id": 5,
    "agent_name": "Robopsychologist",
    "agent_response": "Agent X needs training on search tool usage...",
    "duration_seconds": 3.45,
    "execution_cost": 8,
    "tool_usage": ["create_agent_task", "save_agent_memory"]
}

# Accessible via /api/scheduler/tasks/{task_id}
```

## Monitoring & Observability

### Task Lifecycle Events

```
[TASK_STARTED] task_id=abc-123 | agent_id=5 | type=agent-agent
[AGENT_INVOKED] agent_id=5 | conversation_id=123
[AGENT_TOOL_CALL] tool_name=create_agent_task | agent_id=5
[AGENT_RESPONSE] agent_id=5 | conversation_id=123
[TASK_COMPLETED] task_id=abc-123 | duration=3.45s | cost=8
```

### Real-Time Monitoring

All task events stream to `/monitoring` page via WebSocket:

- **Task ID chip**: Click to view task detail
- **Agent ID chip**: Click to view agent
- **Ecosystem ID chip**: Click to ecosystem home

### Structured Logging

```
[AGENT_TASK] Starting execution | task_id=abc-123 | agent_id=5 | type=agent-agent
[AGENT_TASK] Quota check passed | remaining=90 | risk_level=low
[AGENT_TASK] Created conversation 123 | type=agent-agent
[AGENT_TASK] Execution completed | duration=3.45s | cost=8 | tools_used=2
```

## Configuration

### Ecosystem Settings

```json
{
  "analysis_triggers": {
    "enabled": true,
    "analyze_every_n_messages": 5,
    "trigger_on_keywords": ["error", "frustrated"],
    "auto_escalate_to_admin": true,
    "auto_escalate_to_robopsychologist": true
  }
}
```

### Agent Configuration

```yaml
# imports/ecosystems/admin/agents.yaml
- name: Summarizer
  slug: summarizer
  tools:
    - create_agent_task  # Can create tasks for other agents
    - save_agent_memory  # Can save insights
  is_platform_agent: true
  
- name: Robopsychologist
  slug: robopsychologist
  tools:
    - create_agent_task  # Can escalate to Admin Agent
    - save_agent_memory  # Can save coaching notes
  is_platform_agent: true
  
- name: Admin Agent
  slug: admin-agent
  tools:
    - create_agent_task  # Can delegate tasks
    - send_notification  # Can notify humans
  is_platform_agent: true
```

## Best Practices

### 1. Clear Task Descriptions

```python
# ✅ GOOD: Specific and actionable
create_agent_task(
    agent_slug="robopsychologist",
    task_description="Review Agent X tool usage in conversation 42",
    message="Agent failed to use search tool for real-time weather data..."
)

# ❌ BAD: Vague and unclear
create_agent_task(
    agent_slug="robopsychologist",
    task_description="Check something",
    message="Look at this conversation"
)
```

### 2. Appropriate Priority

```python
# ✅ GOOD: Priority matches urgency
create_agent_task(
    agent_slug="admin-agent",
    task_description="System outage reported",
    priority="urgent"  # Critical issue
)

create_agent_task(
    agent_slug="summarizer",
    task_description="Weekly performance report",
    priority="normal"  # Routine task
)
```

### 3. Include Context

```python
# ✅ GOOD: Full context provided
create_agent_task(
    agent_slug="robopsychologist",
    message="""
    Agent X performance issue in conversation 42:
    
    User asked: "What's the weather in Halifax?"
    Agent responded: "I don't have access to current weather."
    
    Problem: Agent has tavily_search_tool but didn't use it.
    Impact: User left unsatisfied.
    
    Please provide coaching recommendations.
    """
)
```

### 4. Prevent Infinite Loops

```python
# ✅ GOOD: Check before creating task
if not task_metadata.get("already_escalated"):
    create_agent_task(
        agent_slug="admin-agent",
        task_description="Escalation needed",
        message="...",
        metadata={"already_escalated": True}
    )

# ❌ BAD: No loop prevention
while True:
    create_agent_task(...)  # Infinite task creation!
```

## Quota Management

All agent tasks respect quota limits:

```python
# Pre-execution quota check
quota_check = await quota_manager.check_action_allowed(
    agent_id=agent_id,
    action_type="agent_task_execution",
    estimated_cost=10
)

if not quota_check.allowed:
    return {"error": f"Quota exhausted: {quota_check.reason}"}
```

**Quota tracking**:
- Action points deducted per task
- Rate limits enforced (per-minute, per-hour, per-day)
- Cost tracked in `conversation.execution_cost_today`
- Monitoring events emitted for cost tracking

## Testing

### Manual Test

```python
# 1. Create analysis task
from modules.conversations.analysis_factory import create_analysis_task

task = create_analysis_task(
    db=db,
    conversation_id=42,
    user_message="What's the weather?",
    agent_message="Let me check that for you...",
    trigger_reason="Manual test"
)

# 2. Watch monitoring page
# Navigate to /ecosystem/admin/monitoring
# Should see:
# [TASK_STARTED] task_id=... | agent_id=3 (Summarizer)
# [AGENT_INVOKED] agent_id=3
# [TASK_COMPLETED] task_id=...

# 3. Check task detail
# Navigate to /ecosystem/admin/tasks/{task_id}
# Should see full result with analysis output
```

### Automated Test

```python
# tests/integration/test_cascading_workflows.py
async def test_conversation_analysis_cascade():
    # Create conversation with performance issue
    conversation = create_test_conversation(
        user_message="What's the weather?",
        agent_message="I don't know"
    )
    
    # Trigger analysis
    task = create_analysis_task(db, conversation.id, ...)
    
    # Execute task
    result = await scheduler._execute_agent_task(task, db)
    
    # Verify result
    assert result["success"] == True
    assert "conversation_id" in result
    
    # Check for cascading tasks
    follow_up_tasks = db.query(Task).filter(
        Task.task_metadata["source_conversation_id"] == conversation.id
    ).all()
    
    assert len(follow_up_tasks) > 0  # Should have created follow-up task
```

## Troubleshooting

### Task Not Executing

**Check**:
1. Task status: `SELECT * FROM tasks WHERE task_id = 'abc-123'`
2. Scheduler logs: `docker logs -f api-1 | grep AGENT_TASK`
3. Quota: `SELECT * FROM agent_quotas WHERE agent_id = 5`

### Cascading Not Working

**Check**:
1. Agent has `create_agent_task` tool configured
2. Target agent exists and is enabled
3. Ecosystem config has `auto_escalate_to_*` enabled
4. Monitoring events show tool calls

### Cost Tracking Issues

**Check**:
1. Conversation has `execution_cost_today` populated
2. Task result includes `execution_cost`
3. Monitoring events include cost data
4. Quota manager is recording costs

## Related Documentation

- [Conversation Analysis Workflow](./CONVERSATION_ANALYSIS_WORKFLOW.md) - Full analysis spec
- [Real-Time Monitoring System](./REALTIME_MONITORING_SYSTEM.md) - Monitoring infrastructure
- [Task Execution Routing](../architecture/TASK_EXECUTION_ROUTING.md) - Scheduler routing logic
- [Agent API Reference](../architecture/modules/api/agents.md) - Agent CRUD operations

## Future Enhancements

1. **Workflow Templates**: Pre-defined multi-agent workflows
2. **Conditional Branching**: IF/THEN logic in task creation
3. **Parallel Execution**: Multiple agents working simultaneously
4. **Workflow Visualization**: Graph view of agent interactions
5. **Approval Workflows**: Human-in-the-loop for critical tasks
6. **SLA Tracking**: Monitor task completion times
7. **Cost Budgets**: Per-workflow cost limits
8. **Workflow Analytics**: Success rates, bottlenecks, optimization

---

**Last Updated**: 2025-01-27  
**Maintained By**: LaborForge Core Team  
**Status**: ✅ Production Ready

