# MCP Admin System - Testing Guide

**Quick guide for testing the agent-driven model metadata management system**

---

## 🧪 **Test 1: Verify Seeding**

### **What**: Confirm database was seeded correctly

### **Steps**:
```bash
# 1. Run Reset/Seed from launcher
python launcher.py
# Select: Reset Database & Seed

# 2. Check database tables
docker-compose -f docker/docker-compose.dev.yml exec postgres psql -U postgres -d app_db

# Run these queries:
\dt  # Should see provider_models and provider_model_capability_history

SELECT COUNT(*) FROM provider_models;
-- Expected: ~210-225 models

SELECT COUNT(*) FROM provider_models WHERE input_price_per_1m_tokens = 0;
-- Expected: ~10 free models

SELECT provider, COUNT(*) FROM provider_models GROUP BY provider;
-- Expected: Multiple providers with model counts

SELECT * FROM tasks WHERE function_name = 'execute_agent_task';
-- Expected: 1 row (weekly sync task)
```

### **Expected Result**:
- ✅ `provider_models` table exists with ~210+ models
- ✅ Free-tier models present (gpt-oss-120b, llama-3.1-405b, etc.)
- ✅ Weekly sync task created and scheduled
- ✅ Admin Agent created with 6 MCP tools

---

## 🤖 **Test 2: MCP Tool Flow - System Stats**

### **What**: Verify Admin Agent can use MCP tools

### **Steps**:
1. Start the app (frontend + backend)
2. Navigate to `/chat`
3. Create new conversation with **Admin Agent**
4. Send message:
   ```
   Show me the system statistics
   ```

### **Expected Result**:
```
LABORFORGE SYSTEM STATISTICS
============================================================

DATABASE ENTITIES:
  Ecosystems:       4
  Agents:           [number]
  Users:            [number]
  Conversations:    [number]
  Messages:         [number]
  Documents:        [number]
  Tools Registered: [number]

PROVIDER MODELS (MCP MANAGED):
  Total Models:     ~210+
  Available:        ~210+
  Deprecated:       0
  Free Models:      ~10
  Verified:         [number]

MODELS BY PROVIDER:
  openrouter           [count]
  openai               [count]
  anthropic            [count]
  google               [count]
  ollama               [count]

SCHEDULED TASKS:
  Total Tasks:      [number]
  Scheduled:        1+
  Running:          0
  Completed:        0
  Failed:           0
  Agent Tasks:      1 (MCP-driven)

TODAY'S ACTIVITY:
  Conversations:    [number]
  Messages:         [number]

MCP ADMIN SYSTEM:
  Status:           OPERATIONAL
  Tools Available:  6 (sync, update, get, audit, validate, stats)
  Database:         provider_models table active
  Weekly Sync:      Scheduled

============================================================
Report Generated: [timestamp]
============================================================
```

### **What This Proves**:
- ✅ Admin Agent can see and use MCP tools
- ✅ Tool calls work through LangChain adapter
- ✅ Database queries execute successfully
- ✅ System is operational and healthy

---

## 🔍 **Test 3: Model Information Lookup**

### **What**: Test reading model data from database

### **Steps**:
Chat with Admin Agent:
```
What do you know about the model openrouter:openai/gpt-oss-120b?
```

### **Expected Result**:
Agent uses `get_model_info` tool and returns:
```
Model: openrouter/openai/gpt-oss-120b
Provider: openrouter
Display Name: OpenAI GPT-4o Mini
Context Window: 128000 tokens

Capabilities:
  Function Calling: Yes
  Streaming: Yes
  Vision: No
  Audio Input: No
  Audio Output: No

Pricing:
  Input: $0.00 per 1M tokens (FREE)
  Output: $0.00 per 1M tokens (FREE)

Status: Available
Data Source: hardcoded_free_tier
Last Verified: [timestamp]
```

### **What This Proves**:
- ✅ Database-first capability detection works
- ✅ Model metadata stored correctly
- ✅ Free-tier models identified
- ✅ Agent can query and interpret model data

---

## 🔄 **Test 4: Model Sync (Manual)**

### **What**: Test model discovery from provider API

### **Prerequisites**:
- OpenRouter API key configured in `config/api_keys.yaml`

### **Steps**:
Chat with Admin Agent:
```
Sync models from OpenRouter
```

### **Expected Result**:
1. Agent uses `validate_provider_config` first (optional)
2. Agent calls `sync_models_from_provider` with provider="openrouter"
3. Tool queries OpenRouter API
4. New models discovered and added to database
5. Agent reports:
   ```
   Successfully synced models from openrouter.
   Found [number] new models.
   Marked 0 as deprecated.
   New models: [list of model names]
   ```

### **Verify in Database**:
```sql
SELECT COUNT(*) FROM provider_models WHERE provider = 'openrouter';
-- Should increase if new models found

SELECT model_name, created_at FROM provider_models 
WHERE provider = 'openrouter' 
ORDER BY created_at DESC 
LIMIT 10;
-- Should see newly added models
```

### **What This Proves**:
- ✅ Provider API integration works
- ✅ Model discovery functional
- ✅ Database updates successfully
- ✅ Agent can execute multi-step workflows

---

## 📝 **Test 5: Model Capability Research**

### **What**: Test agent researching and updating model capabilities

### **Steps**:
Chat with Admin Agent:
```
Research the capabilities of anthropic:claude-3-5-sonnet-20241022. 
Find official documentation and update the database with verified capabilities.
```

### **Expected Flow**:
1. Agent uses `tavily_search_tool` or `browser_tool`
2. Searches for "claude-3.5-sonnet capabilities"
3. Finds official Anthropic documentation
4. Extracts capability data:
   - Function calling: Yes
   - Vision: Yes
   - Context window: 200k
   - Pricing: $X per 1M tokens
5. Agent calls `update_model_capabilities` with:
   - provider: "anthropic"
   - model_name: "claude-3-5-sonnet-20241022"
   - capabilities: {function_calling: true, vision: true, ...}
   - verification_url: "https://docs.anthropic.com/..."
   - pricing: {...}
   - context_window: 200000

### **Expected Result**:
```
Updated anthropic/claude-3-5-sonnet-20241022 capabilities in database (ID: [number])

I found that Claude 3.5 Sonnet supports:
- Function calling: Yes
- Vision: Yes
- Context window: 200,000 tokens
- Pricing: $X input / $Y output per 1M tokens

Source: https://docs.anthropic.com/...
```

### **Verify in Database**:
```sql
SELECT * FROM provider_models 
WHERE provider = 'anthropic' 
  AND model_name = 'claude-3-5-sonnet-20241022';
-- Should show updated capabilities

SELECT * FROM provider_model_capability_history 
WHERE model_id = (
  SELECT id FROM provider_models 
  WHERE provider = 'anthropic' 
    AND model_name = 'claude-3-5-sonnet-20241022'
)
ORDER BY changed_at DESC;
-- Should show audit trail of changes
```

### **What This Proves**:
- ✅ Agent can research models via web search
- ✅ Agent extracts structured data from docs
- ✅ Agent updates database with verified info
- ✅ Audit trail captures sources and changes
- ✅ End-to-end workflow complete

---

## 🔍 **Test 6: Audit Trail**

### **What**: Test tracking of capability changes

### **Steps**:
Chat with Admin Agent:
```
Show me capability changes from the last 7 days
```

### **Expected Result**:
```
Found [number] model changes in last 7 days:
- Model [id]: supports_function_calling changed from 'False' to 'True' by admin-agent
- Model [id]: context_window changed from 'None' to '200000' by admin-agent
- Model [id]: verification_url changed from 'None' to 'https://...' by admin-agent
... and [number] more changes
```

### **What This Proves**:
- ✅ Change tracking works
- ✅ Audit trail captures who/what/when
- ✅ Data provenance maintained
- ✅ System accountability

---

## ⏰ **Test 7: Scheduled Task (Manual Trigger)**

### **What**: Test weekly model sync task execution

### **Prerequisites**:
- App running with scheduler active
- API keys configured

### **Steps**:
```python
# In Python shell or script
from modules.database import SessionLocal
from modules.scheduler import UnifiedTaskScheduler
import asyncio

db = SessionLocal()

# Get the weekly sync task
from modules.models import Task
task = db.query(Task).filter(Task.function_name == "execute_agent_task").first()

# Manually execute it
scheduler = UnifiedTaskScheduler()
asyncio.run(scheduler._execute_task_by_id(task.task_id))
```

### **Expected Result**:
1. Task status changes to "running"
2. Conversation created with Admin Agent
3. Agent receives sync message
4. Agent calls `sync_models_from_provider` for each provider
5. Models synced from APIs
6. Task status changes to "completed"
7. Results logged in task.result

### **Verify**:
```sql
SELECT * FROM tasks WHERE function_name = 'execute_agent_task';
-- Check status and result

SELECT * FROM conversations ORDER BY created_at DESC LIMIT 1;
-- Should see conversation created by system user

SELECT COUNT(*) FROM provider_models;
-- May increase if new models found
```

### **What This Proves**:
- ✅ Scheduled task execution works
- ✅ Agent conversations via scheduler
- ✅ MCP tools callable from tasks
- ✅ Complete automation loop functional

---

## 📊 **Test 8: Database-First Capability Detection**

### **What**: Verify app uses agent-researched data

### **Steps**:
1. Use Admin Agent to research a model (Test 5)
2. Update its `supports_function_calling` to `True`
3. Start new conversation with that model
4. Enable tools in conversation settings
5. Check backend logs

### **Expected Logs**:
```
Function calling support check for [provider]/[model]: True (source: provider_models database)
```

### **What This Proves**:
- ✅ Conversation routing queries database first
- ✅ Agent initialization uses database data
- ✅ Agent-researched capabilities take precedence
- ✅ No YAML editing needed for new models

---

## 🎯 **Success Criteria**

### **All Tests Pass When**:
- ✅ Database seeded with 210+ models
- ✅ Admin Agent can use all 6 MCP tools
- ✅ System stats display correctly
- ✅ Model info lookup works
- ✅ Manual sync discovers new models
- ✅ Agent can research and update capabilities
- ✅ Audit trail tracks all changes
- ✅ Scheduled tasks execute (manual trigger)
- ✅ App uses database-first capability detection

---

## 🚨 **Common Issues**

### **Issue: No models in database**
**Cause**: Seeding failed or LiteLLM import error  
**Fix**: Check seeding logs, ensure LiteLLM installed  
**Workaround**: Use hardcoded free-tier models (still ~10 models)

### **Issue: Agent can't see MCP tools**
**Cause**: Tool registration failed or agent not configured  
**Fix**: Check tool registry logs, verify `imports/ecosystems/admin/agents.yaml`  
**Workaround**: Re-run seeding

### **Issue: Model sync fails**
**Cause**: Missing API key or invalid provider  
**Fix**: Add API key to `config/api_keys.yaml`, restart app  
**Workaround**: Use providers with free access (OpenRouter)

### **Issue: Database-first detection not working**
**Cause**: Model not in database or query failing  
**Fix**: Verify model exists in `provider_models` table  
**Fallback**: System falls back to YAML gracefully

---

## 📈 **Expected Metrics After Full Testing**

- **Provider Models**: 210-250+ in database
- **Free Models**: 10+ identified
- **Verified Models**: 5-10 (agent-researched)
- **Audit History**: 10-20 changes logged
- **Scheduled Tasks**: 1 weekly sync task
- **Conversations**: 5-10 test conversations with Admin Agent
- **Tool Calls**: 15-30 successful MCP tool executions

---

## ✅ **Final Verification Checklist**

Before declaring the system production-ready:

- [ ] All 8 tests pass
- [ ] Database schema correct (64 fields in provider_models)
- [ ] Admin Agent has 6 MCP tools configured
- [ ] Weekly sync task created during seeding
- [ ] Free-tier models set as defaults
- [ ] Database-first detection works
- [ ] Audit trail captures all changes
- [ ] No errors in seeding logs
- [ ] No errors in tool execution logs
- [ ] System stats show healthy state

---

**Status**: Ready for testing  
**Estimated Testing Time**: 30-60 minutes  
**Difficulty**: Beginner-friendly (mostly UI interactions)

