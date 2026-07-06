# Pricing Workflow Next Steps (Post-Search Improvement)

**Date**: 2025-10-12  
**Context**: Search provider system now unified with Tavily, Jina Reader, Jina Search, SearXNG, Firecrawl MCP  
**Current Version**: 0.9.58  
**Status**: Search infrastructure ready → Pricing workflow can now leverage agent-based research

---

## TL;DR - What's Left

With the **Unified Search Provider Architecture** (0.9.58) now complete, the pricing workflow can move from brittle web scraping to **agent-based pricing research**:

### **🔴 Critical - Immediate Needs**
1. ✅ **Unified search system** (DONE - 0.9.58)
2. ⚠️ **Scheduled pricing sync task** (MISSING - never implemented)
3. ⚠️ **Seed pricing data** (NO pricing data exists for most models)

### **🟡 High Priority - Short Term**
4. **Agent-based pricing research** (leverage new search system)
5. **Deprecate/modernize web scraper** (replace with agent workflow)
6. **Clean up duplicate pricing systems** (5 parallel systems exist)

### **🟢 Medium Priority - Long Term**
7. **Pricing change alerts** (notify on price changes)
8. **Cost forecasting** (predict future costs)
9. **Pricing analytics dashboard** (visualize pricing trends)

---

## Part 1: What Changed With Search Improvements

### **Before (0.9.57 and earlier)**

**Search System**:
- 🔴 Hardcoded Tavily references
- 🔴 No provider abstraction
- 🔴 No content extraction capabilities
- 🔴 No cost tracking for search

**Pricing Research Options**:
1. **Web Scraping** (`modules/pricing.py::PricingScraper`):
   - ❌ Brittle HTML parsing
   - ❌ Breaks when providers change layouts
   - ❌ No JavaScript support
   - ❌ No extraction intelligence
   - ❌ Deprecated but still in codebase

2. **Provider APIs** (`modules/providers/model_metadata.py`):
   - ✅ Works for OpenRouter, Gemini
   - ❌ OpenAI/Anthropic have no pricing API
   - ❌ Most providers don't expose pricing

3. **Manual Seeding**:
   - ❌ Time-consuming
   - ❌ No automation
   - ❌ Quickly becomes outdated

**Result**: Most models have **NO PRICING DATA** 💸💸💸

---

### **After (0.9.58 - Now)**

**Search System** ✅:
- ✅ **Unified provider registry** (Tavily, Jina Search, Jina Reader, SearXNG, Firecrawl MCP)
- ✅ **Provider abstraction** (seamless switching)
- ✅ **Content extraction** (Jina Reader, Firecrawl for complex pages)
- ✅ **Cost tracking** (SearchCost table for analytics)
- ✅ **Automatic fallback** (Tavily → Jina → SearXNG)

**New Pricing Research Options** ✅:
1. **Agent-Based Research** (NEW - leverages unified search):
   - ✅ Agent searches for "OpenAI GPT-4 pricing 2025"
   - ✅ Jina Reader extracts clean content from pricing pages
   - ✅ Agent parses pricing tables
   - ✅ Agent calls `update_model_capabilities` to store data
   - ✅ Audit trail in `ProviderModelCapabilityHistory`
   - ✅ Full context and reasoning

2. **Provider APIs** (existing):
   - ✅ Works for OpenRouter, Gemini
   - ✅ Admin Agent can call `sync_models_from_provider`

3. **Manual Seeding** (fallback):
   - Still available but less needed

**Result**: Pricing research can now be **intelligent, automated, and maintainable** 🎉

---

## Part 2: The Pricing Workflow Gap

### **What Exists** ✅

**1. Admin Agent Tools** (`modules/tools/mcp_admin_tools.py`):
```python
# Admin Agent has these tools:
sync_models_from_provider(provider, ecosystem_id)  # For providers with APIs
update_model_capabilities(model_id, updates)       # Manual updates after research
get_model_info(model_id)                           # Query current data
audit_capability_changes(model_id)                 # View pricing history
```

**2. Search Capabilities** (NEW - 0.9.58):
```python
# Admin Agent can now:
search_web("OpenAI GPT-4 pricing")           # Via unified search
extract_content("https://openai.com/pricing") # Via Jina Reader or Firecrawl
```

**3. Database Schema** (`modules/models.py`):
```python
ProviderModel:
    # Stores pricing for all modalities
    input_price_per_1k_tokens   # LLM input
    output_price_per_1k_tokens  # LLM output
    image_input_price_per_image # Vision
    image_output_price_per_image # Image gen
    audio_input_price_per_minute # STT
    audio_output_price_per_minute # TTS
    video_output_price_per_minute # Video gen

ProviderModelCapabilityHistory:
    # Full audit trail of pricing changes
    changed_fields  # What changed
    old_values      # Before
    new_values      # After
    percentage_change # Delta
    verification_url # Source
```

**4. Cost Tracking** (0.9.57):
```python
CostTracker:
    calculate_message_cost()  # ✅ Works (needs pricing data)
    log_cost()                # ✅ Tracks all costs
```

---

### **What's Missing** 🔴

**1. Scheduled Pricing Sync Task** 🔴 CRITICAL

**Problem**: No automatic pricing updates exist. Pricing must be manually triggered.

**Should Exist**:
```python
# modules/scheduler/pricing_sync_task.py (DOES NOT EXIST)

def register_pricing_sync_tasks():
    """Register scheduled pricing sync tasks."""
    scheduler = get_unified_task_scheduler()
    
    # OpenRouter: Daily at 2am (API-based)
    scheduler.add_job(
        func=lambda: sync_via_api("openrouter"),
        trigger=CronTrigger(hour=2, minute=0),
        id="sync_openrouter"
    )
    
    # OpenAI: Weekly on Monday at 3am (Agent research)
    scheduler.add_job(
        func=lambda: sync_via_agent_research("openai"),
        trigger=CronTrigger(day_of_week='mon', hour=3, minute=0),
        id="sync_openai"
    )

async def sync_via_agent_research(provider: str):
    """
    Trigger Admin Agent to research pricing for providers without APIs.
    
    Workflow:
    1. Admin Agent searches for "{provider} pricing 2025"
    2. Agent extracts pricing page content
    3. Agent parses pricing tables
    4. Agent calls update_model_capabilities() for each model
    5. Agent logs summary to conversation
    """
    # Call Admin Agent with research task
    # Store result in ProviderModel
    # Send alert if research fails
```

**Impact**: **Pricing data becomes stale immediately after seeding**

**Status**: 🔴 **MISSING** - Must be implemented

---

**2. Agent-Based Research Workflow** 🔴 CRITICAL

**Problem**: No workflow exists for agent-based pricing research, despite all infrastructure being ready.

**Should Exist**:
```python
# modules/workflows/pricing_research.py (DOES NOT EXIST)

async def research_provider_pricing(
    provider: str,
    agent_id: int = 1,  # Admin Agent
    ecosystem_id: int = 1
) -> Dict[str, Any]:
    """
    Agent-based pricing research workflow.
    
    Uses unified search system to research pricing for providers
    without pricing APIs (OpenAI, Anthropic, most others).
    
    Workflow:
    1. Search: "OpenAI pricing 2025" (via Tavily)
    2. Extract: https://openai.com/pricing (via Jina Reader)
    3. Parse: Extract pricing table data
    4. Validate: Check against existing data
    5. Update: Call update_model_capabilities()
    6. Log: Record changes to ProviderModelCapabilityHistory
    7. Alert: Notify if major price changes detected
    
    Returns:
        {
            "success": True,
            "provider": "openai",
            "models_updated": 15,
            "pricing_changes": [
                {
                    "model": "gpt-4",
                    "old_input": 0.03,
                    "new_input": 0.025,
                    "change_pct": -16.67
                }
            ],
            "verification_url": "https://openai.com/pricing",
            "researched_at": "2025-10-12T14:30:00Z"
        }
    """
```

**Key Advantage Over Web Scraping**:
- ✅ **Intelligent**: Agent understands context
- ✅ **Resilient**: Can handle layout changes
- ✅ **Auditable**: Full reasoning trail
- ✅ **Maintainable**: Natural language instructions
- ✅ **Extensible**: Works for any provider

**Status**: 🔴 **MISSING** - Must be implemented

---

**3. Seed Pricing Data** ⚠️ IMMEDIATE NEED

**Problem**: `ProviderModel` table has almost NO pricing data. Cost tracking returns $0.00 for most models.

**Should Exist**:
```sql
-- imports/system/model_pricing_seed.sql (DOES NOT EXIST)

-- OpenAI Models (as of 2025-10-12, source: https://openai.com/pricing)
INSERT INTO provider_models (provider, model_id, input_price_per_1k_tokens, output_price_per_1k_tokens, ...)
VALUES 
  ('openai', 'gpt-4-turbo', 0.010, 0.030, ...),
  ('openai', 'gpt-4', 0.030, 0.060, ...),
  ('openai', 'gpt-3.5-turbo', 0.0005, 0.0015, ...);

-- Anthropic Models (as of 2025-10-12, source: https://anthropic.com/pricing)
INSERT INTO provider_models (provider, model_id, input_price_per_1k_tokens, output_price_per_1k_tokens, ...)
VALUES
  ('anthropic', 'claude-3-5-sonnet-20241022', 0.003, 0.015, ...),
  ('anthropic', 'claude-3-opus-20240229', 0.015, 0.075, ...);

-- Google Gemini Models (as of 2025-10-12, source: https://ai.google.dev/pricing)
INSERT INTO provider_models (provider, model_id, input_price_per_1k_tokens, output_price_per_1k_tokens, ...)
VALUES
  ('gemini', 'gemini-1.5-pro', 0.00125, 0.00375, ...),
  ('gemini', 'gemini-1.5-flash', 0.000075, 0.0003, ...);
```

**Immediate Action Required**:
1. Research top 20 models (OpenAI, Anthropic, Gemini, OpenRouter)
2. Create seed SQL file with pricing
3. Document sources and dates
4. Run seed on next reset

**Impact**: Without this, **cost tracking is meaningless** ($0.00 for everything)

**Status**: ⚠️ **MISSING** - Can seed manually or use agent research

---

## Part 3: Implementation Roadmap

### **Phase 1: Immediate Fixes (This Week)** 🔴

**Goal**: Get basic pricing data populated and cost tracking functional

**Tasks**:
1. ✅ **Complete search provider implementation** (DONE - 0.9.58)
2. **Seed pricing data manually**:
   - Research top 20 models
   - Create `imports/system/model_pricing_seed.sql`
   - Document sources (OpenAI pricing page, Oct 12 2025)
   - Run seed on next reset

3. **Test cost tracking**:
   - Send test messages with each provider
   - Query `/api/analytics/costs/platform`
   - Verify costs > $0.00 for LLM usage

**Deliverables**:
- ✅ Search system working (DONE)
- SQL seed file with top 20 models
- Cost tracking returning real costs

**Time**: 4-6 hours

---

### **Phase 2: Agent Research Workflow (Next Week)** 🔴

**Goal**: Create agent-based pricing research workflow

**Tasks**:
1. **Create research workflow module**:
   - File: `modules/workflows/pricing_research.py`
   - Function: `research_provider_pricing(provider, agent_id, ecosystem_id)`
   - Uses: Unified search + Jina Reader for extraction
   - Returns: Structured pricing data

2. **Update Admin Agent instructions**:
   - Add pricing research capability to system prompt
   - Example: "When asked to research pricing, use web search to find pricing pages, extract content, parse tables, and update model capabilities."

3. **Create LangChain tool**:
   - Tool name: `research_provider_pricing`
   - Description: "Research pricing for a provider by searching the web and extracting pricing data from official pages"
   - Parameters: `provider` (string)
   - Implementation: Calls `research_provider_pricing()`

4. **Test with OpenAI**:
   - Admin Agent researches OpenAI pricing
   - Extracts data from pricing page
   - Updates ProviderModel table
   - Logs changes to audit trail

**Deliverables**:
- `modules/workflows/pricing_research.py`
- `research_provider_pricing` tool in tool registry
- Admin Agent can research pricing on demand
- Full audit trail in database

**Time**: 8-12 hours

---

### **Phase 3: Scheduled Sync Task (Week 3)** 🔴

**Goal**: Automate pricing updates

**Tasks**:
1. **Create scheduled task module**:
   - File: `modules/scheduler/pricing_sync_task.py`
   - Function: `register_pricing_sync_tasks()`
   - Schedule:
     - **API providers** (OpenRouter, Gemini): Daily at 2am
     - **Research providers** (OpenAI, Anthropic): Weekly on Monday at 3am

2. **Integrate with startup**:
   - Update `runtime/api.py::on_startup()`
   - Call `register_pricing_sync_tasks()`
   - Log registration

3. **Add error handling**:
   - Retry logic (3 attempts)
   - Alert on failure (send to Admin Agent conversation)
   - Log all sync attempts

4. **Test scheduled execution**:
   - Manually trigger sync
   - Verify database updates
   - Check alert system

**Deliverables**:
- `modules/scheduler/pricing_sync_task.py`
- Automatic pricing updates (daily/weekly)
- Error alerts to Admin Agent
- Pricing stays up-to-date

**Time**: 6-8 hours

---

### **Phase 4: Deprecate Web Scraper (Week 4)** 🟡

**Goal**: Remove brittle web scraping code

**Tasks**:
1. **Verify agent research replaces web scraper**:
   - Test agent research for OpenAI, Anthropic
   - Compare accuracy vs web scraper
   - Ensure agent handles layout changes

2. **Deprecate PricingScraper**:
   - Rename to `LegacyWebScraper`
   - Add deprecation warnings
   - Update docstrings: "DEPRECATED: Use agent research instead"
   - Keep code for reference only

3. **Update PricingDataFetcher**:
   - Remove web scraping path
   - Use only API + agent research
   - Update tests

4. **Clean up references**:
   - Remove imports of `PricingScraper`
   - Update documentation
   - Mark files for future deletion

**Deliverables**:
- `LegacyWebScraper` (deprecated, not called)
- `PricingDataFetcher` uses API + agent research only
- Documentation updated
- Code cleanup plan

**Time**: 4-6 hours

---

### **Phase 5: Clean Up Duplicate Systems (Week 5-6)** 🟡

**Goal**: Remove 4 deprecated pricing systems

**Tasks**:
1. **Migrate ModelPricingData → ProviderModel**:
   - Create migration script
   - Move any existing data
   - Update PricingManager to query only ProviderModel
   - Drop ModelPricingData table

2. **Remove PricingDataFetcher class**:
   - All functionality now in `model_metadata.py`
   - Delete `modules/pricing.py::PricingDataFetcher`
   - Update imports

3. **Remove DynamicPricingManager** (optional):
   - Functionality duplicated in `model_metadata.py`
   - Consider merging or deprecating
   - Update references

4. **Update tests**:
   - Remove tests for deprecated classes
   - Add tests for agent research workflow
   - Add tests for scheduled sync

**Deliverables**:
- 1 unified pricing system (ProviderModel + agent research)
- 4 deprecated systems removed
- All tests passing
- Documentation updated

**Time**: 8-12 hours

---

### **Phase 6: Advanced Features (Long Term)** 🟢

**Goal**: Add intelligence and analytics

**Tasks**:
1. **Pricing Change Alerts**:
   - Detect >10% price changes
   - Send alerts to ecosystem admins
   - Show in dashboard

2. **Cost Forecasting**:
   - Predict future costs based on usage trends
   - Alert when approaching budget limits
   - Recommend cheaper alternatives

3. **Pricing Analytics Dashboard**:
   - Visualize pricing trends over time
   - Compare provider costs
   - Show cost breakdown by model/agent/conversation

4. **Smart Provider Switching**:
   - Automatically switch to cheaper providers
   - Based on task complexity and budget
   - User-configurable preferences

**Deliverables**:
- Pricing change alerts
- Cost forecasting engine
- Analytics dashboard
- Smart provider switching

**Time**: 2-4 weeks

---

## Part 4: Key Advantages of Agent Research

### **vs. Web Scraping**

| Aspect | Web Scraping | Agent Research |
|--------|--------------|----------------|
| **Resilience** | 🔴 Breaks on layout changes | ✅ Adapts to changes |
| **Intelligence** | 🔴 Dumb parsing | ✅ Understands context |
| **Maintainability** | 🔴 Brittle CSS selectors | ✅ Natural language instructions |
| **Auditability** | 🔴 No reasoning trail | ✅ Full conversation log |
| **Extensibility** | 🔴 Hardcoded for each provider | ✅ Works for any provider |
| **Error Handling** | 🔴 Fails silently | ✅ Agent explains failures |

### **Example: Pricing Page Changed**

**Web Scraper**:
```python
# Breaks immediately when HTML changes
price = soup.find('div', class_='pricing-table')['data-price']
# ❌ AttributeError: 'NoneType' object has no attribute 'data-price'
# ❌ No recovery
# ❌ Returns stale data or fails
```

**Agent Research**:
```python
# Admin Agent:
# 1. Searches "OpenAI pricing 2025"
# 2. Navigates to pricing page
# 3. Sees layout changed: "I notice the pricing table is now organized by model family"
# 4. Adapts: Extracts pricing from new structure
# 5. Validates: Compares with previous data
# 6. Updates: Calls update_model_capabilities()
# ✅ Successful despite layout change
# ✅ Explains reasoning in conversation log
```

---

## Part 5: What You Can Do Right Now

### **Option 1: Manual Seed (Fastest)** ⚡

**Time**: 2-3 hours  
**Impact**: Cost tracking works immediately

**Steps**:
1. Research top 20 models (OpenAI, Anthropic, Gemini, OpenRouter)
2. Create `imports/system/model_pricing_seed.sql`
3. Run seed on next reset
4. Test cost tracking

**Deliverable**: Real cost data for common models

---

### **Option 2: Agent Research (Best Long-Term)** 🤖

**Time**: 8-12 hours  
**Impact**: Automated, maintainable pricing updates

**Steps**:
1. Create `modules/workflows/pricing_research.py`
2. Add `research_provider_pricing` tool
3. Update Admin Agent instructions
4. Trigger research: "Hey Admin Agent, research OpenAI pricing and update the database"
5. Agent searches web → extracts content → parses data → updates database

**Deliverable**: Intelligent, automated pricing research

---

### **Option 3: Hybrid (Recommended)** ✅

**Time**: 4-6 hours now + 8-12 hours next week  
**Impact**: Immediate functionality + long-term automation

**Steps**:
1. **Now**: Manually seed top 20 models (Option 1)
2. **Next week**: Implement agent research workflow (Option 2)
3. **Week 3**: Add scheduled sync task
4. **Week 4**: Deprecate web scraper

**Deliverable**: Best of both worlds

---

## Summary

### **With Search Improvements (0.9.58)**:
✅ Unified search provider registry  
✅ Content extraction capabilities (Jina Reader, Firecrawl)  
✅ Cost tracking for search operations  
✅ Automatic fallback chain  

### **What's Now Possible**:
✅ **Agent-based pricing research** (intelligent, maintainable)  
✅ **Automated pricing updates** (scheduled tasks)  
✅ **Resilient to provider changes** (adapts vs breaks)  
✅ **Full audit trail** (who, what, when, why)  

### **What's Still Missing**:
🔴 **Scheduled pricing sync task** (must be implemented)  
🔴 **Agent research workflow** (must be implemented)  
⚠️ **Seed pricing data** (manual or via agent research)  

### **Next Actions**:
1. ✅ **Search system** (DONE - 0.9.58)
2. ⚠️ **Seed pricing data** (IMMEDIATE)
3. 🔴 **Agent research workflow** (THIS WEEK)
4. 🔴 **Scheduled sync task** (NEXT WEEK)
5. 🟡 **Deprecate web scraper** (WEEK 4)
6. 🟡 **Clean up duplicates** (WEEK 5-6)

**Bottom Line**: With the unified search system complete, the pricing workflow can now move from **brittle web scraping** to **intelligent agent-based research** 🎉



