# Agent Coordination

## Multi-Agent Communication, Delegation, and Sub-Agent Execution

**Version**: 1.0.0
**Audience:** Operators + Admin Agent  
**Status:** Shipped reference  
**Last Updated:** June 2026


---

## Overview

The platform supports multiple agent coordination patterns: sub-agent spawning for complex tasks, explicit task delegation between agents, and orchestrated multi-agent conversations. Each pattern serves different use cases.

---

## Coordination Patterns

| Pattern | Use Case | Visibility |
|---------|----------|------------|
| **Sub-Agent Execution** | Parent agent spawns child for isolated task | Hidden from user |
| **Task Delegation** | Explicit work assignment with lifecycle tracking | Tracked and visible |
| **Multi-Agent Conversation** | Orchestrator manages group conversation | User participates |
| **Workflow Node Agents** | Agents as workflow execution nodes | Workflow context |

---

## Sub-Agent Execution

Agents can spawn specialized sub-agents to execute tasks in isolated contexts.

### Key Features

- **Context Isolation**: Sub-agent gets own conversation and context window
- **Tool Restrictions**: Allowlist/denylist controls sub-agent capabilities
- **Resume Capability**: Continue previous sub-agent work
- **Recursion Prevention**: `spawn_depth` tracking with configurable limit

### Spawning Sub-Agents

```python
from modules.conversations.sub_agent_executor import SubAgentExecutor

executor = SubAgentExecutor(db, ecosystem_id)

result = await executor.spawn_sub_agent(
    parent_context=SubAgentContext(
        ecosystem_id=3,
        parent_agent_id=42,
        parent_conversation_id=123,
        spawn_depth=0,
        max_spawn_depth=3,
    ),
    sub_agent_slug="researcher",
    task="Research the latest AI trends",
    tool_allowlist=["web_search", "rag_search_content"],
    max_iterations=5,
)

if result.success:
    print(f"Result: {result.result_summary}")
else:
    print(f"Error: {result.error_message}")
```

### SubAgentResult

| Field | Purpose |
|-------|---------|
| `success` | Whether execution completed |
| `execution_id` | Unique ID for tracking |
| `result_summary` | Brief summary for parent |
| `result_full` | Full response data |
| `iterations_used` | How many turns used |
| `tools_used` | Which tools were called |
| `duration_ms` | Execution time |
| `sub_conversation_id` | ID of created conversation |

### Exceptions

| Exception | Cause |
|-----------|-------|
| `SubAgentNotFoundError` | Agent doesn't exist in ecosystem |
| `SubAgentPermissionError` | Parent can't spawn this agent |
| `SubAgentRecursionError` | Exceeded `max_spawn_depth` |
| `SubAgentExecutionError` | Agent execution failed |

---

## Task Delegation

Explicit work assignment between agents with lifecycle tracking.

### Delegation Lifecycle

```
PENDING → ACCEPTED → IN_PROGRESS → COMPLETED
                ↓                       ↓
            DECLINED                 FAILED
                                       ↓
                                   CANCELLED
```

### Creating Delegations

```python
from modules.services.agent_delegation_service import AgentDelegationService

service = AgentDelegationService(db, ecosystem_id, actor_agent_id=manager_id)

delegation = service.create_delegation(
    delegator_agent_id=manager_id,
    assignee_agent_id=researcher_id,
    title="Research competitor pricing",
    description="Gather pricing data from top 5 competitors",
    task_type=DelegationTaskType.RESEARCH,
    priority=DelegationPriority.HIGH,
    due_in_hours=24,
    metadata={"competitors": ["a", "b", "c"]},
)
```

### Status Updates

```python
# Assignee accepts
service.accept_delegation(delegation.id)

# Assignee starts work
service.start_delegation(delegation.id)

# Provide progress update
service.add_progress_update(
    delegation.id,
    update_text="Completed 3 of 5 competitors",
    progress_percent=60,
)

# Complete with results
service.complete_delegation(
    delegation.id,
    results={"pricing_data": [...]},
    summary="Found pricing for all 5 competitors",
)
```

### Querying Delegations

```python
# What's assigned to me?
my_tasks = service.get_delegations_for_assignee(
    agent_id=researcher_id,
    status=[DelegationStatus.ACCEPTED, DelegationStatus.IN_PROGRESS],
)

# What have I delegated?
assigned_out = service.get_delegations_by_delegator(
    agent_id=manager_id,
    status=[DelegationStatus.PENDING],
)
```

### Delegation Priority

| Priority | Use Case |
|----------|----------|
| `LOW` | Nice to have, no deadline |
| `NORMAL` | Standard priority |
| `HIGH` | Time-sensitive |
| `CRITICAL` | Urgent, immediate attention |

### Delegation Task Types

| Type | Description |
|------|-------------|
| `GENERAL` | Unspecified task |
| `RESEARCH` | Information gathering |
| `CREATION` | Content/artifact creation |
| `ANALYSIS` | Data analysis |
| `REVIEW` | Review existing work |
| `COMMUNICATION` | Outreach/messaging |
| `MONITORING` | Ongoing monitoring task |

---

## Multi-Agent Conversations

Orchestrator-managed conversations with multiple agent participants.

### Conversation Types

| Type | Description |
|------|-------------|
| `user_agent` | Standard user-agent chat |
| `agent_agent` | Two agents conversing |
| `group` | Multiple agents + optional user |

### Orchestrator Role

Multi-agent conversations have a `supervisor_agent_id` that acts as orchestrator:

1. Reviews conversation state
2. Decides which agent speaks next
3. Routes to that agent
4. Collects and tracks responses

### Execution Flow

```python
from modules.conversations.multi_agent_executor import execute_multi_agent_turn

result = await execute_multi_agent_turn(conversation, db)
# Orchestrator decides next speaker and routes appropriately
```

### Conversation Settings

Multi-agent conversations track:

| Field | Purpose |
|-------|---------|
| `conversation_type` | agent_agent, group |
| `supervisor_agent_id` | Orchestrating agent |
| `turn_count` | Turns taken today |
| `daily_turn_limit` | Max turns per day |
| `auto_advance` | Whether to auto-continue |
| `max_turns` | Maximum total turns |

### Scheduled Execution

Multi-agent conversations can be advanced automatically:

```python
# Celery beat schedule (every 10 min)
'multi-agent-conversation-executor-every-10-minutes': {
    'task': 'modules.tasks.scheduled_tasks.execute_multi_agent_conversations',
    'schedule': crontab(minute='*/10'),
    'options': {'queue': 'low_priority'}
}
```

---

## Workflow Agent Nodes

Agents can be workflow execution nodes:

### Agent Node Types

| Node Type | Purpose |
|-----------|---------|
| `agent_call` | Single agent invocation |
| `multi_agent` | Multiple agents in sequence |
| `parallel_agents` | Multiple agents in parallel |

### Agent Node Configuration

```yaml
nodes:
  - id: research
    type: agent_call
    agent_slug: researcher
    prompt_template: "Research: {{topic}}"
    max_iterations: 5

  - id: summarize
    type: agent_call
    agent_slug: summarizer
    prompt_template: "Summarize: {{research.output}}"
```

---

## Coordination Database Models

### SubAgentExecution

Tracks sub-agent spawn and execution:

| Column | Purpose |
|--------|---------|
| `execution_id` | UUID for tracking |
| `parent_agent_id` | Who spawned |
| `sub_agent_id` | Who was spawned |
| `parent_conversation_id` | Original context |
| `sub_conversation_id` | New isolated context |
| `spawn_depth` | Nesting level |
| `status` | running, completed, failed |
| `result_summary` | Brief result |

### AgentDelegation

Tracks explicit task assignments:

| Column | Purpose |
|--------|---------|
| `delegator_agent_id` | Who assigned |
| `assignee_agent_id` | Who's responsible |
| `title` | Task name |
| `status` | Lifecycle state |
| `priority` | LOW → CRITICAL |
| `due_at` | Deadline |
| `input_data` | Task parameters |
| `results` | Completion output |

### AgentDelegationActivity

Audit trail for delegations:

| Column | Purpose |
|--------|---------|
| `delegation_id` | Which delegation |
| `activity_type` | created, accepted, etc. |
| `actor_agent_id` | Who acted |
| `details` | Activity metadata |

---

## Key Files

| File | Purpose |
|------|---------|
| `modules/conversations/sub_agent_executor.py` | Sub-agent spawning |
| `modules/services/agent_delegation_service.py` | Task delegation |
| `modules/conversations/multi_agent_executor.py` | Group chat execution |
| `modules/workflows/nodes/agents.py` | Workflow agent nodes |
| `modules/workflows/nodes/multi_agent.py` | Multi-agent workflow nodes |
| `modules/tasks/scheduled_tasks.py` | Multi-agent scheduler |

---

## Best Practices

1. **Use sub-agents for complex tasks** - Isolate context for focused work
2. **Track delegations explicitly** - Accountability and progress visibility
3. **Set spawn depth limits** - Prevent runaway recursion
4. **Use tool restrictions** - Limit sub-agent capabilities appropriately
5. **Set daily turn limits** - Prevent runaway multi-agent conversations
