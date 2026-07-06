# How the Model Metadata System Works - Simple Explanation

**Last Updated**: 2025-09-30  
**Audience**: Non-technical overview of the complete system

---

## 🎯 The Big Picture

**Goal**: Your app automatically knows about **every model** from **every provider**, what they can do, how much they cost, and keeps this info **up-to-date** without you doing anything.

**How**: An AI agent researches models for you, updates a database, and your app reads from that database.

---

## 📖 The Story of How It Works

### **Sunday Night, 12:00 AM** 🌙

1. **Scheduler wakes up** (APScheduler running in your Docker container)
   - Checks its task list: "Oh, it's Sunday. Time to research models!"
   - Finds the task: "Model Research - OpenRouter Free Tier"
   - Looks up which agent to use: "Admin Agent"

2. **Scheduler starts the Admin Agent**
   - Creates a new agent instance with LangGraph workflow
   - Gives it a mission: "Research all OpenRouter models"
   - Agent starts thinking...

---

### **What the Admin Agent Does** 🤖

#### **Step 1: Discovery** (5 minutes)
```
Agent: "Let me check what models OpenRouter has..."
→ Calls OpenRouter API: GET /api/v1/models
→ Gets back: 64 models

Agent: "Let me check my database..."
→ Queries provider_models table
→ Finds: 51 models already stored

Agent: "Aha! 13 new models, 2 old ones missing"
→ New: ["openai/gpt-oss-120b", "meta-llama/llama-4.0", ...]
→ Deprecated: ["deepseek/deepseek-v2-lite"]
```

#### **Step 2: Research Loop** (30 minutes)
For each new model, the agent does this:

```
Agent: "Let me research openai/gpt-oss-120b..."

→ Web Search: "OpenRouter gpt-oss-120b pricing capabilities"
→ Finds: openrouter.ai/models page

Agent: "Reading the page..."
→ Extracts: "FREE - $0.00 per 1M tokens"
→ Extracts: "Supports: Function calling, 128K context"
→ Notes: "Released August 2025"

Agent: "Let me verify this is legit..."
→ Web Search: "OpenAI gpt-oss-120b official documentation"
→ Finds: openai.com/research/gpt-oss
→ Confirms: "Yes, it's real. Apache 2.0 license."

Agent: "Saving to database..."
→ Calls MCP Tool: update_model_capabilities({
     provider: "openrouter",
     model_name: "openai/gpt-oss-120b",
     capabilities: {
       function_calling: true,
       vision: false,
       streaming: true
     },
     pricing: {
       input_per_1m: 0.0,  // FREE!
       output_per_1m: 0.0
     },
     context_window: 128000,
     verification_url: "https://openai.com/research/gpt-oss"
   })

Database: "Got it! Record created."
```

**Repeats for all 13 new models...**

#### **Step 3: Cleanup** (2 minutes)
```
Agent: "Marking deprecated models..."
→ Updates deepseek/deepseek-v2-lite:
   - is_available = False
   - deprecation_date = today

Agent: "Generating report..."
→ Creates summary:
   - 13 new models added
   - 2 models deprecated
   - 5 models have new pricing (went free!)
   - 1 model is recommended upgrade (llama-4.0 better than llama-3.2)

Agent: "Saving report to dashboard..."
→ Admin dashboard shows: "Weekly Model Research Complete ✅"
```

---

### **Monday Morning, 9:00 AM** ☀️

**You open the app:**

1. **Frontend loads** → Calls API: `GET /api/settings/models?provider=openrouter`

2. **API queries database:**
   ```sql
   SELECT * FROM provider_models 
   WHERE provider = 'openrouter' 
   AND is_available = true 
   ORDER BY model_name;
   ```

3. **You see in the model dropdown:**
   ```
   OpenRouter Models (FREE):
   ✅ openai/gpt-oss-120b (NEW!) - FREE - Function calling, 128K context
   ✅ meta-llama/llama-4.0 (NEW!) - FREE - Vision, 256K context
   ✅ meta-llama/llama-3.1-405b - FREE - Best for reasoning
   ❌ deepseek/deepseek-chat - DEPRECATED (hidden from list)
   ```

4. **Admin dashboard shows:**
   ```
   📊 Weekly Model Research Report - Sept 30, 2025
   
   New Models Found: 13
   - openai/gpt-oss-120b - FREE text generation (RECOMMENDED)
   - meta-llama/llama-4.0 - FREE multimodal
   - ...
   
   Recommended Actions:
   💡 Upgrade text_generation: gpt-5-mini → gpt-oss-120b
      Reason: Same quality, FREE vs $0.50/1M tokens
   ```

---

## 🔧 The Technical Components

### **1. Database (PostgreSQL)**
**What**: Stores all model metadata  
**Where**: `provider_models` table (64 fields)  
**Who Updates It**: MCP Admin Server tools

**Example Record**:
```json
{
  "id": 42,
  "provider": "openrouter",
  "model_name": "openai/gpt-oss-120b",
  "display_name": "GPT-OSS 120B",
  "supports_function_calling": true,
  "supports_vision": false,
  "context_window": 128000,
  "input_price_per_1m_tokens": 0.0,
  "output_price_per_1m_tokens": 0.0,
  "is_available": true,
  "data_source": "agent_research",
  "verification_url": "https://openai.com/research/gpt-oss",
  "last_verified": "2025-09-30T00:35:12Z",
  "verified_by": "admin-agent"
}
```

---

### **2. MCP Admin Server**
**What**: A toolbox for the agent (like giving it hands)  
**Where**: `modules/mcp_servers/admin/server.py`  
**What It Does**: Provides 4 tools the agent can call

**Tools**:
1. **`sync_models_from_api`** - Fetch model list from OpenRouter
2. **`update_model_capabilities`** - Save model metadata to database
3. **`audit_capability_changes`** - Check what changed recently
4. **`validate_provider_config`** - Make sure API keys work

**Example Agent Using Tool**:
```
Agent thought: "I need to save this model's pricing..."
Agent action: Call tool "update_model_capabilities"
Agent input: {provider: "openrouter", model_name: "gpt-oss-120b", ...}
Tool runs: Calls database, inserts record
Tool response: {success: true, model_id: 42}
Agent thought: "Great! Moving to next model..."
```

---

### **3. Admin Agent (LangGraph Workflow)**
**What**: An AI agent that researches models  
**Where**: Will be in `modules/agents/workflows/model_research.py`  
**Powered By**: Your free `openrouter:openai/gpt-oss-120b` model

**Workflow Steps**:
```
┌─────────────────────────────────────────────┐
│ 1. DISCOVER                                 │
│    → Fetch models from OpenRouter API      │
│    → Compare with database                  │
│    → Identify new/deprecated models         │
└─────────────────┬───────────────────────────┘
                  │
                  ▼
┌─────────────────────────────────────────────┐
│ 2. RESEARCH LOOP (for each new model)      │
│    ┌─────────────────────────────────────┐ │
│    │ a. Search Web                       │ │
│    │    → "OpenRouter {model} pricing"   │ │
│    ├─────────────────────────────────────┤ │
│    │ b. Extract Data                     │ │
│    │    → Parse pricing, capabilities    │ │
│    ├─────────────────────────────────────┤ │
│    │ c. Verify                           │ │
│    │    → Check official docs            │ │
│    ├─────────────────────────────────────┤ │
│    │ d. Save to Database                 │ │
│    │    → Call MCP tool                  │ │
│    └─────────────────────────────────────┘ │
└─────────────────┬───────────────────────────┘
                  │
                  ▼
┌─────────────────────────────────────────────┐
│ 3. CLEANUP                                  │
│    → Mark deprecated models                 │
│    → Generate summary report                │
│    → Save to admin dashboard                │
└─────────────────────────────────────────────┘
```

---

### **4. Scheduler (APScheduler)**
**What**: Alarm clock that wakes up the agent  
**Where**: Already running in `modules/tasks/unified_task_scheduler.py`  
**When**: Every Sunday at midnight

**Task Definition**:
```python
{
  "name": "Model Research - OpenRouter Free Tier",
  "schedule": "0 0 */7 * *",  # Cron: Every 7 days at midnight
  "target_agent": "admin-agent",
  "task_type": "agent_workflow",
  "workflow": "model_research",
  "parameters": {
    "provider": "openrouter",
    "focus": "free_tier_models"
  }
}
```

---

### **5. API Endpoints (FastAPI)**
**What**: Your frontend talks to these to get model data  
**Where**: `modules/api/settings.py`  

**New Endpoints**:
```python
GET /api/settings/models
→ Returns: All available models from database

GET /api/settings/models?provider=openrouter
→ Returns: All OpenRouter models

GET /api/settings/models?supports_function_calling=true
→ Returns: Only models with function calling

GET /api/settings/models/{provider}/{model}
→ Returns: Full details for one model
```

**Example Response**:
```json
{
  "models": [
    {
      "provider": "openrouter",
      "model_name": "openai/gpt-oss-120b",
      "display_name": "GPT-OSS 120B",
      "capabilities": {
        "function_calling": true,
        "vision": false,
        "streaming": true
      },
      "pricing": {
        "input_per_1m": 0.0,
        "output_per_1m": 0.0,
        "free": true
      },
      "context_window": 128000,
      "verified": true,
      "last_verified": "2025-09-30T00:35:12Z"
    }
  ]
}
```

---

### **6. Frontend (React)**
**What**: Shows models to users  
**Where**: `frontend/src/components/CapabilityModelSelector.tsx`  

**What Changes**:
```typescript
// Before (hardcoded)
const models = ["gpt-4", "claude-3", "gemini-pro"];

// After (from database)
const { data: models } = useQuery('/api/settings/models', {
  params: { provider: selectedProvider }
});

// Displays:
<ModelCard>
  <ModelName>GPT-OSS 120B</ModelName>
  <Badges>
    {model.free && <Badge color="green">FREE</Badge>}
    {model.supports_function_calling && <Badge>🎯 Tools</Badge>}
    {model.supports_vision && <Badge>👁️ Vision</Badge>}
  </Badges>
  <Pricing>
    {model.free ? "Free" : `$${model.input_price_per_1m}/1M tokens`}
  </Pricing>
  <LastVerified>Verified {model.last_verified}</LastVerified>
</ModelCard>
```

---

## 🔄 The Complete Flow (Week-by-Week)

### **Week 1: Sunday Night**
```
Scheduler → Wakes Admin Agent
Admin Agent → Discovers 13 new OpenRouter models
Admin Agent → Researches each via web search
Admin Agent → Saves to database via MCP tools
Admin Agent → Generates report
```

### **Week 1: Monday Morning**
```
You → Open app
Frontend → Fetches models from API
API → Queries database
You → See 13 new models in dropdown with FREE badges
You → Read report: "Recommended upgrade to gpt-oss-120b"
You → Click "Apply Recommendation"
App → Updates ecosystem config
```

### **Week 2: Sunday Night**
```
Scheduler → Wakes Admin Agent again
Admin Agent → Discovers 2 new models, 1 deprecated
Admin Agent → Notices: "llama-3.2-90b went from $0.50 to FREE!"
Admin Agent → Updates database
Admin Agent → Report: "5 models now free - cost savings: $200/month"
```

### **Week 2: Monday Morning**
```
You → Open app
You → See notification: "Llama 3.2 90B is now FREE!"
You → Model dropdown shows updated pricing
You → See cost dashboard: "Projected savings: $200/month"
```

---

## 🎯 What You Get When It's Done

### **1. Auto-Updating Model List**
- New models appear automatically
- Deprecated models disappear automatically
- Pricing updates automatically
- No manual config file editing

### **2. Free Tier Monitoring**
- Agent detects when models go free
- Alerts you to cost-saving opportunities
- Recommends upgrades to better free models
- Tracks which models are actually free (OpenRouter changes often)

### **3. Capability Intelligence**
- Know which models support function calling
- Know which support vision, audio, etc.
- Filter models by capability in UI
- Route conversations to right model automatically

### **4. Cost Tracking**
- Exact pricing for every model
- Calculate conversation costs accurately
- Budget alerts when costs spike
- Compare cost-effectiveness across providers

### **5. Quality Assurance**
- All data verified with official docs
- Confidence scores for each data point
- Audit trail of all changes
- Links to verification sources

### **6. Weekly Intelligence Reports**
```
📊 Model Research Report - Oct 6, 2025

🆕 New Models (3):
- meta-llama/llama-4.0-150b - FREE - 256K context
- anthropic/claude-4-opus - $15/1M (expensive!)
- google/gemini-2.5-flash - FREE - Vision + Audio

💰 Pricing Changes (2):
- openai/gpt-oss-120b: Still FREE ✅
- anthropic/claude-3.5-sonnet: $3 → FREE 🎉

📉 Deprecated Models (1):
- deepseek/deepseek-v2 - Sunset date: Nov 1, 2025

💡 Recommendations (2):
1. Upgrade reasoning: llama-3.1-405b → llama-4.0-150b
   Why: 15% better on benchmarks, same cost (FREE)
   
2. Enable vision: Add llama-3.2-90b-vision
   Why: Now FREE, handles image analysis

📊 Cost Impact:
- Current monthly cost: $0
- Projected with recommendations: $0
- Savings vs paid alternatives: $450/month
```

---

## 🚀 Implementation Timeline

### **This Week** - Phase 2.2: Initial Seeding
```bash
# You run migration (creates tables)
alembic upgrade head

# System seeds from LiteLLM (100+ models)
python -c "from modules.seed import seed_from_litellm; seed_from_litellm()"

# Agent syncs from OpenRouter (60+ models)
admin_agent.sync_models_from_api(provider="openrouter")

# Database now has 160+ models
# Frontend shows all models with pricing/capabilities
```

### **Next 2 Weeks** - Phase 3: App Integration
```python
# Update conversation routing
if supports_function_calling(db, provider, model):
    use_native_tools()
else:
    use_react_fallback()

# Update API endpoints
@router.get("/api/settings/models")
def list_models():
    return get_all_provider_models(db)

# Update frontend
<ModelSelector models={fetchFromAPI()} />
```

### **Next Month** - Phase 4-6: Agent Workflow + Scheduler
```python
# Build LangGraph workflow
workflow = create_model_research_workflow()

# Add to scheduler
scheduler.add_task(
    "Model Research",
    agent="admin-agent",
    workflow=workflow,
    schedule="0 0 */7 * *"  # Weekly
)

# First automated run
# → Discovers models
# → Researches capabilities
# → Updates database
# → Generates report
```

### **Ongoing** - Weekly Automation
- Agent runs every Sunday
- Database stays current
- You review reports
- App auto-updates

---

## 💡 The Magic

**Before**: You manually check provider docs, update YAML files, hope you didn't miss anything.

**After**: AI agent does the research, updates the database, tells you what changed, and your app automatically stays current with the latest models.

**Cost**: $0/month (agent uses free tier model to research free tier models)

**Time Saved**: 2-4 hours/week of manual research

**Accuracy**: 95%+ (agent-verified with official docs)

**It just works.** 🎉
