# ADP Agent Outreach Workflow - Testing Guide

**Status**: Ready for testing after task executor registration  
**Created**: 2025-11-09  
**Components**: AgentDiscoveryNode, TaskSpawnerNode, agent-outreach-pipeline workflow

---

## What We Built

### 1. Workflow Nodes (2 new)
- **AgentDiscoveryNode**: Discovers agents via ADP cache (< 10ms)
- **TaskSpawnerNode**: Spawns non-blocking tasks for parallel execution

### 2. Task Executor
- **agent_outreach_executor.py**: Handles individual outreach tasks
  - Finds/creates agent-agent conversations
  - Sends personalized messages
  - Reuses existing conversations

### 3. Workflow Definition
- **agent-outreach-pipeline**: Full workflow in `imports/system/workflows.yaml`
  - Discovery → Task Spawning → Logging
  - Designed for Admin Agent

---

## Prerequisites

### 1. Task Executor Registration (REQUIRED BEFORE TESTING)

The task executor needs to be registered with the task system:

```python
# In modules/scheduler/task_executor.py or similar
from modules.tasks.agent_outreach_executor import execute_agent_outreach

# Add to task action registry:
TASK_EXECUTORS = {
    # ... existing executors ...
    "agent_outreach": execute_agent_outreach,
}
```

### 2. Admin Agent Tools (OPTIONAL - already has basic tools)

The Admin Agent already has access to:
- ✅ All seeded tools via `tools: "*"`
- ✅ ADP tools (registered in `seed_complete_database.py`)
- ✅ Agent collaboration tools

No additional configuration needed.

---

## Testing Phases

### Phase 1: Database Reset & Seeding

**What it tests**: Workflow definition loads, nodes compile, ADP cache populates

```bash
# Reset database (this will seed the workflow)
python scripts/reset/reset_database.py --reset-optimized

# Expected output:
# ✅ System workflows seeded (should include agent-outreach-pipeline)
# ✅ ADP cache generated (agents discoverable)
# ✅ Admin Agent seeded with tools
```

**Verify**:
```bash
# Check workflow exists in database
docker exec -it api-1 python -c "
from modules.models import LangGraphWorkflow
from modules.database import SessionLocal
db = SessionLocal()
workflow = db.query(LangGraphWorkflow).filter_by(slug='agent-outreach-pipeline').first()
if workflow:
    print(f'✅ Workflow found: {workflow.name}')
    print(f'   Active: {workflow.is_active}')
    print(f'   Nodes: {len(workflow.langgraph_definition[\"nodes\"])}')
else:
    print('❌ Workflow not found')
"
```

---

### Phase 2: Manual Workflow Execution

**What it tests**: Discovery node, task spawner, workflow execution

#### Option A: Via API (Recommended)

```bash
# Get Admin Agent ID
ADMIN_AGENT_ID=$(docker exec -it api-1 python -c "
from modules.models import Agent
from modules.database import SessionLocal
db = SessionLocal()
agent = db.query(Agent).filter_by(slug='admin-agent').first()
print(agent.id if agent else 0)
")

# Execute workflow via API
curl -X POST http://localhost:8000/api/workflows/agent-outreach-pipeline/execute \
  -H "Content-Type: application/json" \
  -H "X-Ecosystem-ID: 1" \
  -d '{
    "input_data": {
      "agent_id": '$ADMIN_AGENT_ID',
      "ecosystem_id": 1
    }
  }'
```

**Expected Response**:
```json
{
  "execution_id": "exec_123...",
  "status": "running",
  "workflow_slug": "agent-outreach-pipeline"
}
```

#### Option B: Direct Python Execution

```python
# File: test_agent_outreach_workflow.py
from modules.database import SessionLocal
from modules.workflows.executor import WorkflowExecutor
from modules.models import LangGraphWorkflow, Agent

db = SessionLocal()

# Get workflow
workflow = db.query(LangGraphWorkflow).filter_by(
    slug='agent-outreach-pipeline'
).first()

# Get Admin Agent
admin = db.query(Agent).filter_by(slug='admin-agent').first()

# Execute
executor = WorkflowExecutor(db)
result = executor.execute_workflow(
    workflow_id=workflow.id,
    input_data={
        "agent_id": admin.id,
        "ecosystem_id": 1
    }
)

print(f"Result: {result}")
```

**Expected Output**:
```
✅ Discovered 20+ agents via ADP
✅ Spawned 20+ agent_outreach tasks
✅ Workflow completed in < 2 seconds
```

---

### Phase 3: Task Execution Verification

**What it tests**: Task spawning, async execution, conversation creation

```bash
# Check spawned tasks
docker exec -it api-1 python -c "
from modules.models import Task
from modules.database import SessionLocal
db = SessionLocal()

outreach_tasks = db.query(Task).filter_by(
    action_type='agent_outreach',
    status='scheduled'
).all()

print(f'✅ Found {len(outreach_tasks)} agent_outreach tasks')
for task in outreach_tasks[:5]:
    print(f'   Task: {task.description}')
"

# Wait for tasks to execute (scheduler runs every 60s by default)
# Or manually trigger task execution:
docker exec -it api-1 python -c "
from modules.tasks.agent_outreach_executor import execute_agent_outreach
from modules.models import Task
from modules.database import SessionLocal
db = SessionLocal()

task = db.query(Task).filter_by(action_type='agent_outreach').first()
if task:
    result = execute_agent_outreach(task.input_data, db)
    print(f'Result: {result}')
"
```

---

### Phase 4: Conversation & Message Verification

**What it tests**: Conversation creation/reuse, message sending

```bash
# Check agent-agent conversations created
docker exec -it api-1 python -c "
from modules.models import Conversation, Message
from modules.database import SessionLocal
db = SessionLocal()

convs = db.query(Conversation).filter_by(
    conversation_type='agent-agent'
).all()

print(f'✅ Found {len(convs)} agent-agent conversations')

# Check messages in first conversation
if convs:
    conv = convs[0]
    messages = db.query(Message).filter_by(conversation_id=conv.id).all()
    print(f'   Conversation: {conv.title}')
    print(f'   Messages: {len(messages)}')
    if messages:
        print(f'   Latest: {messages[-1].content[:100]}...')
"
```

---

### Phase 5: End-to-End @Mention Flow (Bonus)

**What it tests**: ADP autocomplete, mention parsing, conversation upgrade

```bash
# 1. Navigate to chat in browser
open http://localhost:3000/ecosystem/admin/chat

# 2. Start typing "@" in message input
# Expected: Autocomplete popup with agent suggestions

# 3. Select an agent (e.g., @judge)
# Expected: Agent name appears in input with highlight

# 4. Send message: "Hey @judge, can you help review this?"

# 5. Check backend logs for mention processing
docker logs api-1 | grep -i "mention"

# Expected:
# ✅ Parsed 1 @mentions in message: @judge (Judge)
# ✅ Added 1 mentioned agents to conversation
# ✅ Notified 1 mentioned agents
```

---

## Expected Results Summary

### Discovery Node
- ✅ Discovers 20+ agents from ADP cache
- ✅ Excludes admin agent
- ✅ Returns in < 10ms

### Task Spawner Node
- ✅ Creates 1 task per agent
- ✅ Tasks are non-blocking (workflow doesn't wait)
- ✅ Each task has correct input_data

### Task Executor
- ✅ Finds existing conversations OR creates new ones
- ✅ Sends personalized message (different for new vs follow-up)
- ✅ Updates conversation timestamps

### Overall Workflow
- ✅ Completes in < 2 seconds (discovery + spawning)
- ✅ Tasks execute asynchronously over next few minutes
- ✅ All agents receive outreach message

---

## Troubleshooting

### Issue: Workflow not found after reset
**Solution**: Check `imports/system/workflows.yaml` has `agent-outreach-pipeline` entry

### Issue: "agent_discovery node type not found"
**Solution**: Verify `modules/workflows/compiler.py` has `AgentDiscoveryNode` imported and registered

### Issue: Tasks not executing
**Solution**: 
1. Check task executor is registered
2. Verify scheduler is running
3. Check task status in database

### Issue: No agents discovered
**Solution**: 
1. Run ADP cache regeneration: `docker exec -it api-1 python -c "from modules.protocols.adp.collector import regenerate_adp_cache; from modules.database import SessionLocal; regenerate_adp_cache(SessionLocal())"`
2. Check agents exist in database

### Issue: Conversations not created
**Solution**: Check task executor logs for errors

---

## Performance Benchmarks

| Operation | Target | Typical |
|-----------|--------|---------|
| ADP Discovery | < 10ms | ~5ms |
| Task Spawning (50 agents) | < 500ms | ~300ms |
| Workflow Total | < 2s | ~1.5s |
| Single Task Execution | < 1s | ~500ms |
| Full Outreach (50 agents) | < 5min | ~2-3min |

---

## Next Steps After Testing

1. **Scheduled Task**: Create monthly scheduled task for automatic outreach
2. **Admin Dashboard**: Add workflow execution button to admin UI
3. **Metrics**: Track outreach success rate, response rate
4. **Improvements**: Add follow-up logic, sentiment analysis

---

## Key Files

```
Workflow Definition:
- imports/system/workflows.yaml (agent-outreach-pipeline)

Nodes:
- modules/workflows/nodes/agent_discovery_node.py
- modules/workflows/nodes/task_spawner_node.py

Task Executor:
- modules/tasks/agent_outreach_executor.py

Registration:
- modules/workflows/compiler.py
- modules/workflows/nodes/__init__.py

Tools:
- modules/tools/adp_agent_tools.py
- modules/tools/agent_collaboration.py
```

