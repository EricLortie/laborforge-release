# Testing Guide: Agent Discovery Protocol & Error Handling

**Version**: 0.32.0  
**Date**: 2025-11-10  
**Phase**: Agent Discovery Protocol + Error Message Improvements

## Overview

This guide covers testing for:
1. **Agent Discovery Protocol (ADP)** - Agent lookup and collaboration tools
2. **@Mention System** - Tagging agents in conversations
3. **Agent Outreach Workflow** - Multi-agent communication pipeline
4. **Error Message Formatting** - User-friendly error display

---

## Prerequisites

**Containers Running**:
```bash
docker ps | findstr laborforge-dev
```

Should show: `api-1`, `frontend-1`, `postgres-1`, `chroma-1`, `redis-1`, etc.

**Fresh Database** (optional, for clean test):
```bash
python scripts/reset/reset_database.py --reset-optimized
```

---

## Test 1: Error Message Formatting ✅ (Ready to Test)

**What**: Verify LLM provider errors are displayed in user-friendly format, not raw JSON.

### Steps:

1. **Navigate to a conversation** (any existing conversation or create new)

2. **Send a message** that will trigger an error:
   - Use the current free tier model (already rate-limited)
   - Or send a very long message (context limit)
   - Or temporarily disconnect internet (connection error)

3. **Verify error display**:
   - ✅ Shows user-friendly message with emoji (⚠️ 🔐 ❌)
   - ✅ Provides actionable solutions (bullet points)
   - ✅ Rendered in a red/orange Alert box (Material-UI)
   - ✅ NO raw JSON or stack traces visible
   - ✅ Plain English descriptions

### Expected Output (Rate Limit Example):

```
⚠️ **Rate Limit Reached**

OpenRouter has temporarily rate-limited the free tier model. This happens when too many requests are made in a short time.

**Solutions:**
• Wait a few minutes and try again
• Switch to a paid model in Settings
• Add your own API key for higher limits
• Use a local model (Ollama) for unlimited requests
```

### Test Cases:

| Error Type | How to Trigger | Expected Message |
|------------|----------------|------------------|
| Rate Limit | Use free tier OpenRouter | ⚠️ Rate Limit Reached + Solutions |
| Auth Error | Invalid API key in Settings | 🔐 Authentication Error + Check credentials |
| Context Length | Send 100,000 char message | 📏 Context Length Exceeded + Use shorter prompt |
| Timeout | Use slow model + complex prompt | ⏱️ Request Timeout + Retry |
| Connection | Disconnect network | 🔌 Connection Error + Check internet |

---

## Test 2: @Mention Autocomplete ✅ (Already Tested & Fixed)

**Status**: Completed in previous session  
**What**: Tagging agents with `@agent-slug` in conversations

### Quick Verification:

1. Open any conversation
2. Type `@` in the chat input
3. Verify:
   - ✅ Popup shows list of agents
   - ✅ Dark/light theme colors work correctly
   - ✅ Clicking agent inserts `@admin-agent` (slug, not ID)
   - ✅ Tag displays as human-readable text

---

## Test 3: ADP Agent Discovery Tools ⏳ (Needs Database Reset)

**What**: Test that agents can discover and look up other agents using ADP tools.

### Prerequisites:

```bash
# Reset database to seed new tools
python scripts/reset/reset_database.py --reset-optimized
```

### Steps:

1. **Verify tools are registered**:
   ```bash
   docker exec laborforge-dev-api-1 python -c "
   from modules.database import SessionLocal
   from modules.models import ToolRegistry
   db = SessionLocal()
   tools = db.query(ToolRegistry).filter(
       ToolRegistry.function_name.like('%adp%')
   ).all()
   print(f'ADP Tools: {len(tools)}')
   for t in tools:
       print(f'  - {t.function_name}: {t.description[:80]}')
   db.close()
   "
   ```

   **Expected Output**: 3 tools
   - `search_agents_adp`
   - `get_agent_details_adp`
   - `list_ecosystem_agents_adp`

2. **Test tool execution** via Admin Agent:
   - Navigate to Admin Agent chat
   - Send: "Can you list all the agents in the platform?"
   - Verify:
     - ✅ Agent uses `list_ecosystem_agents_adp` tool
     - ✅ Returns list of system agents (Orchestrator, Judge, etc.)
     - ✅ No errors in execution

3. **Test search**:
   - Send: "Find agents that handle 'ethics' or 'compliance'"
   - Verify:
     - ✅ Uses `search_agents_adp` tool
     - ✅ Returns Ethicist agent
     - ✅ Explains agent's role

4. **Test details lookup**:
   - Send: "What are the capabilities of the Orchestrator agent?"
   - Verify:
     - ✅ Uses `get_agent_details_adp` tool
     - ✅ Returns capabilities, tools, model info

---

## Test 4: Agent Outreach Workflow ⏳ (Needs Implementation)

**What**: Admin Agent automatically reaches out to all agents on the platform.

**Status**: Workflow exists but needs to be triggered.

### Architecture:

```
agent-outreach-pipeline (Workflow)
├─ AgentDiscoveryNode → Fetches all agents via ADP
├─ TaskSpawnerNode → Creates individual outreach tasks (non-blocking)
└─ (Scheduler executes tasks asynchronously)
    └─ execute_agent_outreach() → Sends messages to each agent
```

### Steps:

1. **Verify workflow exists**:
   ```bash
   docker exec laborforge-dev-api-1 python -c "
   from modules.database import SessionLocal
   from modules.models import LangGraphWorkflow
   db = SessionLocal()
   workflow = db.query(LangGraphWorkflow).filter_by(
       slug='agent-outreach-pipeline'
   ).first()
   if workflow:
       print(f'✅ Workflow exists: {workflow.name}')
       print(f'   Nodes: {len(workflow.nodes)}')
   else:
       print('❌ Workflow not found')
   db.close()
   "
   ```

2. **Trigger workflow manually** (if workflow system supports it):
   - Navigate to Workflows page
   - Find "Agent Outreach Pipeline"
   - Click "Execute"
   - Monitor execution in real-time

   **OR** (if manual trigger not available):

   ```bash
   docker exec laborforge-dev-api-1 python -c "
   from modules.scheduler import UnifiedTaskScheduler
   from modules.database import SessionLocal
   from modules.models import Task
   from datetime import datetime, timezone
   import asyncio
   
   # Create a manual trigger task
   db = SessionLocal()
   task = Task(
       task_id='TEST-outreach-manual',
       description='Manual test: Agent outreach pipeline',
       function_name='execute_workflow',
       action_type='workflow_execution',
       status='pending',
       input_data={
           'workflow_slug': 'agent-outreach-pipeline',
           'ecosystem_id': 1,
           'user_id': 1
       }
   )
   db.add(task)
   db.commit()
   print(f'✅ Created task: {task.task_id}')
   db.close()
   
   # Scheduler will pick it up automatically
   print('⏳ Waiting for scheduler to execute...')
   "
   ```

3. **Verify execution**:
   - Check for new agent-agent conversations:
     ```bash
     docker exec laborforge-dev-api-1 python -c "
     from modules.database import SessionLocal
     from modules.models import Conversation
     db = SessionLocal()
     convs = db.query(Conversation).filter_by(
         conversation_type='agent-agent'
     ).all()
     print(f'Agent-Agent Conversations: {len(convs)}')
     for c in convs[:5]:
         print(f'  - {c.title} (ID: {c.id}, Messages: {c.message_count})')
     db.close()
     "
     ```

   - Expected: 10-20 new conversations (Admin Agent ↔ each system agent)

4. **View outreach messages**:
   - Navigate to Conversations list
   - Find conversations like "Admin Agent ↔ Orchestrator"
   - Open and verify:
     - ✅ First message from Admin Agent
     - ✅ Personalized greeting (`Hi @agent-slug!`)
     - ✅ Explains purpose (monthly sync)
     - ✅ Asks about work, challenges, collaboration

---

## Test 5: System Message Display ✅ (Fixed)

**What**: Verify system instructions are visible and styled correctly.

### Steps:

1. Navigate to Conversation #4 (System Agent Onboarding)
2. Verify:
   - ✅ System message is visible (not hidden)
   - ✅ Shows "System" as sender (not "Agent")
   - ✅ Has warning background color (yellow/orange)
   - ✅ BuildIcon displayed
   - ✅ Content is readable (not empty)

---

## Known Issues & Workarounds

### Issue 1: Conversation #5 is Empty

**Problem**: Conversation #5 was created but has no messages.  
**Cause**: User-created conversation that was never used.  
**Workaround**: Ignore or delete. Not a bug.

### Issue 2: Vite Hot-Reload Error (ExecutionPanel.tsx)

**Problem**: Console shows `ERR_FAILED` for `ExecutionPanel.tsx` import.  
**Cause**: Vite hot-reload cache issue.  
**Workaround**: Hard refresh (Ctrl+Shift+R) or restart frontend container.

### Issue 3: Rate Limit on Free Tier

**Problem**: OpenRouter free models are rate-limited.  
**Solution**: Use one of these alternatives:
1. **Wait 5-10 minutes** between requests
2. **Switch to paid model** in Settings → Models
3. **Use Ollama locally**:
   ```bash
   # Start Ollama (if installed)
   ollama serve
   ollama run llama2
   
   # In LaborForge Settings, add Ollama provider:
   # Base URL: http://host.docker.internal:11434
   # Model: llama2
   ```
4. **Add your own API key** in Settings → Providers

---

## Success Criteria

### ✅ Phase 1: Error Handling
- [x] Rate limit errors show user-friendly messages
- [x] Error messages rendered in Alert boxes
- [x] Solutions provided (actionable guidance)
- [x] No raw JSON in chat

### ✅ Phase 2: @Mentions
- [x] Autocomplete works with correct slugs
- [x] Theme-aware colors
- [x] Agent tags display properly

### ⏳ Phase 3: ADP Tools
- [ ] Tools registered in database
- [ ] Agents can list other agents
- [ ] Search returns relevant agents
- [ ] Details lookup works

### ⏳ Phase 4: Outreach Workflow
- [ ] Workflow can be triggered
- [ ] Creates agent-agent conversations
- [ ] Sends personalized messages
- [ ] Non-blocking execution

---

## Debugging Commands

### Check Logs:
```bash
# API logs
docker logs laborforge-dev-api-1 --tail=100 --follow

# Scheduler logs (for task execution)
docker logs laborforge-dev-api-1 | findstr "task_processor"

# Frontend logs
docker logs laborforge-dev-frontend-1 --tail=50
```

### Check Database:
```bash
# Conversations
docker exec laborforge-dev-api-1 python -c "
from modules.database import SessionLocal
from modules.models import Conversation, Message
db = SessionLocal()
convs = db.query(Conversation).order_by(Conversation.id.desc()).limit(5).all()
for c in convs:
    msgs = db.query(Message).filter_by(conversation_id=c.id).count()
    print(f'Conv {c.id}: {c.title} ({c.conversation_type}, {msgs} msgs)')
db.close()
"

# Tasks
docker exec laborforge-dev-api-1 python -c "
from modules.database import SessionLocal
from modules.models import Task
db = SessionLocal()
tasks = db.query(Task).order_by(Task.created_at.desc()).limit(5).all()
for t in tasks:
    print(f'Task {t.task_id}: {t.description[:60]} ({t.status})')
db.close()
"
```

---

## Next Steps

1. **Test Error Handling**: Send a message to trigger rate limit
2. **Optional**: Reset database and test ADP tools
3. **Optional**: Test agent outreach workflow
4. **Report Results**: Which tests passed/failed?

---

**Last Updated**: 2025-11-10  
**Testing Status**: Phase 1-2 ✅ | Phase 3-4 ⏳

