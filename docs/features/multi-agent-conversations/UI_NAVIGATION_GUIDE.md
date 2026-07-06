# Multi-Agent Conversations: Where to Find Things in the UI

## 🔍 **The Confusion: 3 Separate Systems**

### **1. `/conversations` - Conversation Records (✅ SEEDED CONVERSATIONS HERE)**
**What**: Database records of conversations (user-agent, agent-agent, multi-agent)  
**Model**: `Conversation` (in `modules/models.py`)  
**Where**: `http://localhost:3000/ecosystem/admin/conversations`

**What You'll See**:
- ✅ **AI Safety Research Project** (supervised-group)
- ✅ **Help: Document Upload Issue** (mixed-group)
- ✅ **Product Innovation Brainstorm** (network-group)

**Columns**:
- Title
- Type (supervised-group, network-group, etc.)
- Status (active, paused, completed)
- Agent (orchestrator)
- Messages count
- Last updated

**What Happens**:
1. After reset & seed: 3 conversations created with initial messages
2. Every 5 minutes: Executor adds new messages
3. Click "View" → See full conversation with live updates

---

### **2. `/scheduler` - APScheduler Jobs (✅ EXECUTOR IS HERE)**
**What**: Runtime scheduled jobs managed by APScheduler  
**Component**: `ScheduledTasksView`  
**Where**: `http://localhost:3000/ecosystem/admin/scheduler`

**What You'll See**:
- ✅ `conversation_executor` - Runs every 5 minutes
- ✅ `conversation_daily_reset` - Runs at midnight UTC
- ✅ `memory_extraction_task` - Every 15 minutes
- ✅ `inbound_email_polling` - Every 60 seconds
- ✅ Other APScheduler jobs

**Columns**:
- Job ID
- Schedule (cron/interval)
- Next run time
- Status (active/paused)
- Last run result

**What You Can Do**:
- View job details
- Trigger job manually
- Pause/resume job
- See execution history

**THIS IS WHERE THE EXECUTOR SHOWS UP** (not the conversations themselves)

---

### **3. `/tasks` - Task Records (❌ NOT RELATED)**
**What**: Database-defined business tasks with approval workflow  
**Model**: `Task` (in `modules/models.py`)  
**Component**: `TasksPage`  
**Where**: `http://localhost:3000/ecosystem/admin/tasks`

**What You'll See**:
- Business tasks requiring approval
- Task types: system, agent, ecosystem, business
- Task categories: maintenance, analytics, communication, workflow
- Approval workflow (pending → approved → running → completed)

**Examples**:
- "Agent chat task" (seeded task for testing)
- "Weekly sync task"
- "Health check task"
- Custom business tasks

**THIS IS SEPARATE** (different system entirely)

---

## 📊 **Where to Look After Reset & Seed**

### **Step 1: Check Conversations** (`/conversations`)
```
URL: http://localhost:3000/ecosystem/admin/conversations
```

**Expected**:
```
Title                          | Type              | Status | Messages | Last Updated
-------------------------------|-------------------|--------|----------|---------------
AI Safety Research Project     | supervised-group  | active | 2        | 2 hours ago
Help: Document Upload Issue    | mixed-group       | active | 2        | 1 hour ago
Product Innovation Brainstorm  | network-group     | active | 1        | 30 min ago
```

**Click "View"** on any conversation:
- See initial 1-2 messages
- Wait 5-10 seconds → New messages appear automatically
- No manual refresh needed (polling every 5 seconds)

---

### **Step 2: Check Scheduler** (`/scheduler`)
```
URL: http://localhost:3000/ecosystem/admin/scheduler
```

**Expected**:
```
Job ID                       | Schedule      | Next Run         | Status | Last Run
-----------------------------|---------------|------------------|--------|----------
conversation_executor        | Every 5 min   | In 2 minutes     | active | Success
conversation_daily_reset     | Daily 00:00   | In 8 hours       | active | N/A
memory_extraction_task       | Every 15 min  | In 10 minutes    | active | Success
inbound_email_polling        | Every 60 sec  | In 30 seconds    | active | Success
```

**Click "View"** on `conversation_executor`:
- See execution history
- See last run time
- See next run time
- Trigger manually (if you don't want to wait 5 minutes)

---

### **Step 3: Ignore `/tasks`** (Different System)
```
URL: http://localhost:3000/ecosystem/admin/tasks
```

**This is NOT where multi-agent conversations appear**

`/tasks` is for:
- Business workflow tasks with approval
- Different model (`Task` not `Conversation`)
- Not related to conversation execution

You might see some seeded test tasks here, but they're unrelated to multi-agent conversations.

---

## 🎯 **Full Testing Flow**

### **1. Reset & Seed**
```bash
python scripts/reset/reset_database.py --reset-optimized
```

### **2. Check Conversations**
```
1. Navigate to: http://localhost:3000/ecosystem/admin/conversations
2. See 3 conversations listed
3. Click "View" on "AI Safety Research Project"
4. See 2 initial messages
5. Wait 5-10 seconds
6. See new message appear (no refresh needed!)
```

### **3. Check Scheduler (Optional)**
```
1. Navigate to: http://localhost:3000/ecosystem/admin/scheduler
2. Find "conversation_executor" job
3. See "Next run: In 2 minutes"
4. (Optional) Click "Trigger" to run immediately
5. Go back to conversation view
6. See new message appear
```

### **4. Monitor Logs (Optional)**
```bash
docker logs -f api-1 | grep "conversation_executor"
```

**Expected**:
```
Starting conversation executor task
Found 3 active multi-agent conversations
Acquired execution slot for conversation 10
Executing conversation 10 turn 3
Successfully executed conversation 10 turn. Cost: $0.023
Released execution slot for conversation 10
Executed 3 conversations: 3 succeeded, 0 failed
```

---

## 🔧 **Troubleshooting**

### **Problem: Don't see conversations in `/conversations`**
**Solution**: 
```bash
# Re-run seeding
docker exec api-1 python -c "from modules.seed_multi_agent_test_conversations import seed_multi_agent_conversations; seed_multi_agent_conversations(1)"
```

---

### **Problem: Conversations not updating**
**Check**:
1. Is scheduler running?
   ```bash
   docker logs api-1 | grep "Scheduler started"
   ```

2. Is executor registered?
   ```bash
   docker logs api-1 | grep "Conversation executor tasks registered"
   ```

3. Are conversations paused?
   ```sql
   SELECT id, title, status, execution_paused 
   FROM conversations 
   WHERE conversation_type IN ('supervised-group', 'network-group', 'mixed-group');
   ```

4. Check `/scheduler` page:
   - Is `conversation_executor` job active?
   - When is next run?
   - Any errors in last run?

---

### **Problem: Conversations in `/scheduler` but not executing**
**Check Migration**:
```bash
docker exec api-1 alembic current
# Should show: 8d6f4e9b2c7a (add_workflow_id_to_conversations)

# If not, run migration:
docker exec api-1 alembic upgrade head
```

---

## 📋 **Quick Reference**

| What | Where | URL |
|------|-------|-----|
| **Seeded Conversations** | `/conversations` | `/ecosystem/admin/conversations` |
| **Live Updates** | Same page (auto-polling) | Click "View" on conversation |
| **Executor Job** | `/scheduler` | `/ecosystem/admin/scheduler` |
| **Trigger Manually** | Scheduler page | Click "Trigger" on `conversation_executor` |
| **Logs** | Docker | `docker logs -f api-1` |

**Ignore**: `/tasks` (different system, not related to multi-agent conversations)

---

## 🎉 **What Success Looks Like**

### **In `/conversations`**:
- 3 conversations listed
- Message count increases every 5 minutes
- Status shows "active"
- Last updated shows recent timestamp

### **In conversation detail view**:
- Initial 1-2 messages visible
- New messages appear every 5-10 seconds
- Orchestrator cards show routing decisions
- Agent responses appear in timeline
- No manual refresh needed

### **In `/scheduler`**:
- `conversation_executor` job listed
- Status: "active"
- Next run: Shows time
- Last run: "Success"

### **In logs**:
```
✅ "Found 3 active multi-agent conversations"
✅ "Successfully executed conversation X turn"
✅ "Executed 3 conversations: 3 succeeded, 0 failed"
```

**This confirms end-to-end functionality!** 🚀

