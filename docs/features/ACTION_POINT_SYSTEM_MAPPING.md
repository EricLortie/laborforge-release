# Action Point System - Current State Mapping

**Date**: 2025-01-27  
**Status**: Analysis & Completion Roadmap  
**Purpose**: Map the current implementation state and identify completion path

---

## Executive Summary

The action point system is a **semi-implemented resource management system** designed to control agent resource consumption through an "honor system" where agents self-assess the cost of their actions. The system spans multiple layers:

1. **Database Schema** ✅ Complete
2. **Core QuotaManager** ✅ Mostly Complete (honor system implemented)
3. **Ecosystem Configuration** ⚠️ Partial (defaults exist, no YAML config)
4. **Agent-Level Integration** ⚠️ Partial (only in graph_factory.py)
5. **Tool Integration** ❌ Missing (no tool-level checks)
6. **Workflow Integration** ⚠️ Partial (assessment workflow exists, enforcement missing)
7. **Frontend UI** ❌ Missing (no quota display/management)

---

## 1. Database Schema (✅ Complete)

### Tables

#### `agent_quotas` (AgentQuota)
**Location**: `modules/models.py:3035`

**Fields**:
- **Action Points**: `action_points_enabled`, `current_action_points`, `max_action_points`, `regeneration_rate`, `last_regeneration`
- **Rate Limits**: `rate_limit_enabled`, `actions_per_minute`, `actions_per_hour`, `actions_per_day`
- **Usage Tracking**: `actions_last_minute`, `actions_last_hour`, `actions_today`, `last_action_timestamp`
- **Cost Budget**: `cost_budget_enabled`, `daily_cost_budget`, `monthly_cost_budget`, `cost_spent_today`, `cost_spent_this_month`
- **Status**: `quota_exhausted`, `quota_exhausted_reason`, `suspended`, `suspension_reason`
- **Concurrency**: `actions_in_progress`, `max_concurrent_actions`, `assessment_required`
- **Operational Mode**: `operational_mode` (default: 'production_controlled')

**Status**: ✅ Fully implemented, all fields present

#### `ecosystem_quotas` (EcosystemQuota)
**Location**: `modules/models.py:3095`

**Fields**:
- **Honor System**: `honor_system_enabled`, `validation_enabled`, `validation_threshold`, `validator_agent_id`
- **Default Limits**: `default_max_action_points`, `default_regeneration_rate`, `default_actions_per_minute`, `default_actions_per_hour`, `default_actions_per_day`, `default_max_concurrent_actions`
- **Ecosystem Totals**: `actions_today_total`, `cost_today_total`
- **Ecosystem Limits**: `ecosystem_daily_action_limit`, `ecosystem_daily_cost_limit`

**Status**: ✅ Fully implemented, provides defaults for new agents

#### `action_cost_assessments` (ActionCostAssessment)
**Location**: `modules/models.py:2917`

**Fields**:
- **Action Details**: `agent_id`, `ecosystem_id`, `conversation_id`, `action_type`, `action_details`
- **Self-Assessment**: `self_assessed_cost`, `assessment_reasoning`, `assessment_breakdown`
- **Status**: `assessment_status` (pending, assessing, complete, failed), `cost_reserved`
- **Validation**: `validation_enabled`, `validator_agent_id`, `validated_cost`, `validation_reasoning`, `validation_adjustment`
- **Final**: `final_cost`, `points_deducted`
- **Metadata**: `action_duration_ms`, `action_success`, `action_error`
- **Audit**: `flagged_as_suspicious`, `flagged_reason`, `human_reviewed`, `human_adjustment`

**Status**: ✅ Fully implemented, tracks honor system assessments

#### `mcp_server_instances` (MCPServerInstance)
**Location**: `modules/models.py:2514`

**Fields**:
- `base_action_point_cost` (default: 3) - Base cost for MCP tool calls

**Status**: ✅ Field exists, but not integrated into tool execution

---

## 2. Core QuotaManager (✅ Mostly Complete)

**Location**: `modules/resource_management/quota_manager.py`

### Implemented Methods

#### ✅ Pre-Action Checking
- `check_action_allowed(agent_id, action_type, context, estimated_cost)` - Checks quota before action
  - Validates suspension status
  - Regenerates action points if needed
  - Checks concurrency limits
  - Checks rate limits (per-minute, per-hour, per-day)
  - Checks action points availability
  - Emits monitoring events (quota_exceeded, quota_warning)

#### ✅ Assessment Record Management (Honor System)
- `create_assessment_record(agent_id, ecosystem_id, action_type, ...)` - Creates initial assessment
- `reserve_action_slot(agent_id, assessment_id, estimated_cost)` - Reserves concurrency slot + optimistic cost
- `release_action_slot(agent_id, assessment_id, final_cost, reserved_cost)` - Releases slot + adjusts cost
- `record_self_assessed_cost(...)` - Records final assessment and deducts points
  - Handles self-assessment vs validated cost
  - Deducts action points
  - Updates rate limit counters
  - Updates ecosystem totals
  - Auto-releases concurrency slot

#### ✅ Quota Management
- `_get_or_create_agent_quota(agent_id)` - Gets or creates quota with ecosystem defaults
- `_get_or_create_ecosystem_quota(ecosystem_id)` - Gets or creates ecosystem quota with system defaults
- `_regenerate_action_points(quota)` - Regenerates points hourly based on `regeneration_rate`

#### ✅ Rate Limiting
- `_check_rate_limits(quota)` - Validates per-minute/hour/day limits
- `_increment_rate_counters(quota)` - Updates rolling window counters

#### ✅ Pattern Detection
- `check_cost_patterns(agent_id, lookback_days)` - Detects suspicious assessment patterns
  - Consistently low costs
  - Zero-cost streaks
  - Frequent high costs

### Default Values

**Ecosystem Defaults** (when creating new ecosystem quota):
- `default_max_action_points`: 1000
- `default_regeneration_rate`: 100/hour
- `default_actions_per_minute`: 10
- `default_actions_per_hour`: 100
- `default_actions_per_day`: 1000
- `default_max_concurrent_actions`: 1

**Agent Defaults** (when creating new agent quota):
- Inherits from ecosystem quota
- `operational_mode`: 'production_controlled'
- `assessment_required`: True

### Missing/Incomplete

1. ❌ **No cost calculation helpers** - Tools must manually estimate costs
2. ❌ **No action type cost mapping** - No centralized cost table (message=1, tool_call=2, etc.)
3. ⚠️ **No ecosystem-level enforcement** - Ecosystem daily limits exist but not enforced
4. ⚠️ **No cost budget enforcement** - Cost budget fields exist but not checked

---

## 3. Ecosystem Configuration (⚠️ Partial)

### Database Configuration
**Status**: ✅ Defaults exist in `QuotaManager._get_or_create_ecosystem_quota()`

### Cascading Configuration System
**Status**: ❌ **NOT IMPLEMENTED**

**Design Requirement**: 
- **Ecosystem 1 (Admin)**: Sets system-wide defaults for all ecosystems
- **Other Ecosystems**: Can override specific settings, inherit from Ecosystem 1
- Uses `CascadingConfigManager` pattern (similar to tool configs, API keys)

**Implementation Pattern**:
```python
# modules/cascading_config.py
def get_resource_management_config(self, ecosystem_id: int) -> Dict[str, Any]:
    """Get resource management config with cascading fallback."""
    # 1. Check ecosystem-specific config (ecosystems.settings['resource_management'])
    # 2. Check Ecosystem 1 (admin) config
    # 3. Return hardcoded defaults
```

### YAML Configuration
**Status**: ❌ **NOT IMPLEMENTED**

**Expected Location**: `imports/ecosystems/{ecosystem}/ecosystem.yaml`

**What Should Exist** (based on DESIGN_SPEC.md):
```yaml
resource_management:
  enabled: true
  mode: "production_controlled"  # development, production_controlled, production_unrestricted
  
  # Action point defaults
  default_max_action_points: 1000
  default_regeneration_rate: 100  # per hour
  default_actions_per_minute: 10
  default_actions_per_hour: 100
  default_actions_per_day: 1000
  
  # Action costs (per action type)
  action_costs:
    message: 1
    tool_call: 2
    scheduled_task: 5
    workflow_node: 1
    mcp_call: 3
  
  # Cost budgets
  cost_budget_per_day: 1.00
  
  # Honor system
  honor_system_enabled: true
  validation_enabled: false
  validation_threshold: 10
```

**Cascading Behavior**:
- Ecosystem 1 YAML sets system defaults
- Other ecosystems inherit from Ecosystem 1
- Other ecosystems can override specific fields
- Settings API loads cascading config for UI

**Current State**: No YAML configuration exists. All defaults are hardcoded in `QuotaManager`.

---

## 4. Agent-Level Integration (⚠️ Partial)

### Graph Factory Integration
**Location**: `modules/conversations/graph_factory.py:1143`

**What's Implemented**:
- ✅ Pre-check quota before agent responds in supervised group conversations
- ✅ Blocks agent if quota exceeded
- ✅ Schedules deferred execution via APScheduler if blocked
- ✅ Returns acknowledgment message to user

**What's Missing**:
- ❌ No quota check in regular (non-supervised) conversations
- ❌ No quota check in agent-initiated conversations
- ❌ No quota check in scheduled task execution
- ❌ No quota check in workflow node execution

### Graph Executor Integration
**Location**: `modules/conversations/graph_executor.py:1488`

**What's Implemented**:
- ✅ Creates assessment record before action
- ⚠️ Assessment workflow exists but may not be fully integrated

**What's Missing**:
- ❌ No pre-check quota before creating assessment
- ❌ No enforcement if assessment workflow fails
- ❌ No integration with tool execution

---

## 5. Tool Integration (❌ Missing)

### Current State

**No tool-level quota checks exist.**

Tools execute without checking:
- ❌ `modules/tools/` - No quota checks
- ❌ MCP tools - No quota checks (despite `base_action_point_cost` field)
- ❌ LangChain tools - No quota checks
- ❌ Custom tools - No quota checks

### Expected Integration Points

**Tool Execution Flow** (should be):
1. Agent requests tool execution
2. **Pre-check**: `quota_manager.check_action_allowed(agent_id, "tool_call", context)`
3. If allowed: Create assessment record
4. Reserve action slot with estimated cost
5. Execute tool
6. Record self-assessed cost
7. Release slot

**Where to Add**:
- `modules/conversations/tools/` - Tool execution wrapper
- `modules/tools/langchain_adapter.py` - LangChain tool adapter
- MCP tool execution (wherever MCP tools are called)

### Tool Cost Mapping

**Current**: No centralized cost mapping exists.

**Expected** (from DESIGN_SPEC.md):
- `message`: 1 point
- `tool_call`: 2 points
- `mcp_call`: 3 points (from `base_action_point_cost`)
- `scheduled_task`: 5 points
- `workflow_node`: 1 point

**Missing**: No `action_point_costs.py` or similar configuration file.

---

## 6. Workflow Integration (⚠️ Partial)

### Assessment Workflow
**Location**: `imports/system/workflows/agent_self_assessment.yaml`

**What's Implemented**:
- ✅ Workflow exists for agent self-assessment
- ✅ Uses `create_assessment_record` node
- ✅ Agent assesses cost of action
- ✅ Records via `record_self_assessed_cost`

**What's Missing**:
- ❌ Workflow not automatically triggered for all actions
- ❌ No enforcement if workflow fails
- ❌ No validation workflow integration (validator_agent_id exists but not used)

### Workflow Node Execution
**Location**: `modules/workflows/validator.py:678`

**What's Implemented**:
- ⚠️ Quota check exists but may not be fully integrated

**What's Missing**:
- ❌ No assessment record creation
- ❌ No cost deduction after workflow execution

---

## 7. Scheduler Integration (⚠️ Partial)

**Location**: `modules/scheduler/__init__.py:1154`

**What's Implemented**:
- ✅ Quota check before scheduled task execution
- ✅ Blocks task if quota exceeded

**What's Missing**:
- ❌ No assessment record creation
- ❌ No cost deduction after task execution
- ❌ No integration with action point costs

---

## 8. Frontend UI (❌ Missing)

### What Should Exist

**Agent Details Page**:
- Current action points balance
- Regeneration rate and next refresh time
- Recent actions log
- Quota settings (if admin)
- Quick controls (pause, resume, emergency refill)

**Ecosystem Settings Page** (Cascading Configuration):
- **Ecosystem 1 (Admin)**: System-wide defaults for all ecosystems
- **Other Ecosystems**: Override specific settings, inherit from Ecosystem 1
- Default quota settings
- Action cost configuration
- Honor system settings
- Validation configuration
- Rate limit configuration
- Operational mode selection

**Monitoring Page Integration**:
- **Quota Status Widget**: Real-time action points remaining per agent
- **Quota Events**: Display `quota_warning` and `quota_exceeded` events in event stream
- **Cost Tracking**: Show action points consumed alongside cost events
- **Agent Quota Filter**: Filter monitoring events by agent quota status
- **Quota Consumption Chart**: Timeline showing action points used over time

**Dashboard Widgets**:
- Quota overview (gauges showing remaining points)
- Consumption timeline
- Alert feed (quota warnings)
- Top consumers leaderboard

**Current State**: ❌ None of this exists. No frontend integration at all.

---

## 9. API Endpoints (❌ Missing)

### Expected Endpoints

**Quota Management**:
- `GET /api/resource-management/quotas/{ecosystem_id}` - View ecosystem quotas
- `GET /api/resource-management/quotas/agent/{agent_id}` - View agent quota
- `PUT /api/resource-management/quotas/ecosystem/{ecosystem_id}` - Update ecosystem quota (cascading config)
- `PUT /api/resource-management/quotas/agent/{agent_id}` - Update agent quota
- `POST /api/resource-management/quotas/override` - Temporary override

**Consumption History**:
- `GET /api/resource-management/consumption/{agent_id}?window=hour|day|week`
- `GET /api/resource-management/consumption/ecosystem/{ecosystem_id}?window=hour|day|week`

**Alerts**:
- `GET /api/resource-management/alerts?ecosystem_id={id}&severity=warning|critical`

**Agent Controls**:
- `POST /api/resource-management/agents/{agent_id}/pause`
- `POST /api/resource-management/agents/{agent_id}/resume`
- `POST /api/resource-management/agents/{agent_id}/refill`

**Settings Integration**:
- `GET /api/settings/resource-management` - Get cascading quota config (ecosystem → ecosystem 1 → defaults)
- `PUT /api/settings/resource-management` - Update quota settings (respects cascading: ecosystem 1 sets defaults, others override)

**Current State**: ❌ None of these endpoints exist.

---

## 10. Action Type Cost Mapping (❌ Missing)

### Current State

**No centralized cost mapping exists.**

Costs are:
- Hardcoded in various places (e.g., `estimated_cost=1` in graph_factory.py)
- Stored per MCP instance (`base_action_point_cost=3`)
- Not configurable per ecosystem

### Expected Implementation

**Option 1: Database Table**
```sql
CREATE TABLE action_type_costs (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER REFERENCES ecosystems(id),
    action_type VARCHAR(50) NOT NULL,
    base_cost INTEGER NOT NULL,
    UNIQUE(ecosystem_id, action_type)
);
```

**Option 2: YAML Configuration**
```yaml
# imports/ecosystems/{ecosystem}/ecosystem.yaml
resource_management:
  action_costs:
    message: 1
    tool_call: 2
    mcp_call: 3
    scheduled_task: 5
    workflow_node: 1
```

**Option 3: Python Config File**
```python
# modules/resource_management/action_costs.py
DEFAULT_ACTION_COSTS = {
    "message": 1,
    "tool_call": 2,
    "mcp_call": 3,
    "scheduled_task": 5,
    "workflow_node": 1,
}
```

**Recommendation**: Use YAML configuration (Option 2) for ecosystem-level overrides, with Python defaults (Option 3) as fallback.

---

## 11. Integration Points Summary

### ✅ Implemented

1. **Database Schema** - All tables and fields exist
2. **QuotaManager Core** - Honor system, regeneration, rate limiting
3. **Graph Factory** - Quota check in supervised group conversations
4. **Assessment Workflow** - Self-assessment workflow exists
5. **Scheduler** - Quota check before scheduled tasks

### ⚠️ Partial

1. **Ecosystem Configuration** - Defaults exist, no YAML config
2. **Workflow Integration** - Assessment workflow exists but not auto-triggered
3. **Graph Executor** - Creates assessment records but no pre-checks

### ❌ Missing

1. **Tool Integration** - No quota checks in tool execution
2. **Regular Conversations** - No quota checks in non-supervised conversations
3. **Agent-Initiated Actions** - No quota checks for autonomous actions
4. **Frontend UI** - No quota display or management
5. **API Endpoints** - No quota management APIs
6. **Action Cost Mapping** - No centralized cost configuration
7. **Ecosystem-Level Enforcement** - Daily limits exist but not enforced
8. **Cost Budget Enforcement** - Cost budget fields exist but not checked
9. **Validation Workflow** - Validator agent exists but not integrated

---

## 12. Completion Roadmap

### Phase 1: Core Enforcement (Critical)

**Goal**: Ensure all agent actions check quota before execution.

1. **Tool Execution Integration**
   - Add quota check wrapper in `modules/conversations/tools/`
   - Integrate with LangChain tool adapter
   - Integrate with MCP tool execution
   - Create assessment records for tool calls

2. **Conversation Integration**
   - Add quota check in `modules/conversations/graph_executor.py` for all conversation types
   - Add quota check in `modules/api/conversations.py` before message handling
   - Ensure user-initiated messages are exempt (as per design spec)

3. **Action Cost Mapping**
   - Create `modules/resource_management/action_costs.py` with defaults
   - Add YAML configuration support in ecosystem seeder
   - Load costs from ecosystem config or use defaults

### Phase 2: Configuration & Management (Important)

**Goal**: Make quotas configurable and manageable with cascading configuration.

1. **Cascading Configuration System**
   - Extend `CascadingConfigManager` to support `resource_management` config
   - Store config in `ecosystems.settings['resource_management']` JSON field
   - Ecosystem 1 sets system defaults
   - Other ecosystems inherit from Ecosystem 1, can override
   - Load via `get_setting(ecosystem_id, 'resource_management')`

2. **YAML Configuration**
   - Add `resource_management` section to ecosystem YAML schema
   - Update ecosystem seeder to load quota configs
   - Support ecosystem-level overrides (cascading from Ecosystem 1)

3. **Settings API Integration**
   - Add `GET /api/settings/resource-management` - Returns cascading config
   - Add `PUT /api/settings/resource-management` - Updates config (respects cascading)
   - Integrate with existing settings API pattern

4. **API Endpoints**
   - Create `modules/api/resource_management.py`
   - Implement quota viewing endpoints
   - Implement quota update endpoints
   - Implement agent control endpoints (pause/resume/refill)

5. **Ecosystem-Level Enforcement**
   - Add checks for `ecosystem_daily_action_limit`
   - Add checks for `ecosystem_daily_cost_limit`
   - Update ecosystem totals on each action

### Phase 3: Frontend & UX (Critical for Monitoring)

**Goal**: Provide visibility and control in UI, integrate with monitoring.

1. **Monitoring Page Integration** (HIGH PRIORITY)
   - Add "Quota" filter button (shows `quota_warning`, `quota_exceeded` events)
   - Display quota events in event stream (already emitted by QuotaManager)
   - Add quota status widget showing:
     - Current action points per agent (when scope=agent)
     - Ecosystem-wide quota totals (when scope=ecosystem)
     - Platform-wide totals (when scope=platform, superuser)
   - Add quota consumption chart (timeline of action points used)
   - Filter events by quota status (exhausted, warning, normal)

2. **Settings Page Integration** (HIGH PRIORITY)
   - Add "Resource Management" tab to Settings sidebar
   - **Ecosystem 1 (Admin)**: Full configuration UI with "System Defaults" label
   - **Other Ecosystems**: Configuration UI with "Override" indicators, shows inherited values
   - Configuration sections:
     - Action Point Defaults (max points, regeneration rate)
     - Rate Limits (per minute/hour/day)
     - Action Costs (per action type)
     - Honor System (enabled, validation settings)
     - Operational Mode (development/production_controlled/production_unrestricted)
   - Use cascading config API (`/api/settings/resource-management`)
   - Show inheritance indicators (which values come from Ecosystem 1)

3. **Agent Details Page**
   - Display current quota status
   - Show regeneration timer
   - Display recent actions
   - Admin controls for quota management

4. **Dashboard Widgets**
   - Quota overview gauges
   - Consumption charts
   - Alert feed

### Phase 4: Advanced Features (Future)

**Goal**: Enhance system with validation and analytics.

1. **Validation Workflow**
   - Integrate validator agent for high-cost actions
   - Auto-trigger validation when `validation_threshold` exceeded
   - Handle validation adjustments

2. **Cost Budget Enforcement**
   - Check `daily_cost_budget` and `monthly_cost_budget`
   - Block actions when budget exceeded
   - Integrate with existing cost tracking

3. **Analytics & Reporting**
   - Quota consumption reports
   - Cost projection based on usage patterns
   - Anomaly detection alerts

---

## 13. Key Design Decisions Needed

### 1. User-Initiated Message Exemption

**Design Spec Says**: "Messages in user-initiated conversations do NOT consume action points."

**Current State**: Not implemented. Need to determine:
- How to detect user-initiated vs agent-initiated?
- Check `conversation.created_by_user_id`?
- Check message sender type?

### 2. Assessment Workflow Triggering

**Current State**: Assessment workflow exists but not auto-triggered.

**Decision Needed**:
- Should assessment workflow run for ALL actions?
- Or only for actions above a certain cost threshold?
- How to handle workflow failures?

### 3. Cost Estimation vs Actual Cost

**Current State**: `estimated_cost` parameter exists but not widely used.

**Decision Needed**:
- Should tools provide cost estimates before execution?
- Or always use honor system (agent assesses after)?
- How to handle cost overruns?

### 4. Ecosystem vs Agent Quota Priority

**Current State**: Agent quota inherits from ecosystem, but no ecosystem-level enforcement.

**Decision Needed**:
- Should ecosystem daily limits override agent quotas?
- Or are they separate (agent can have quota but ecosystem limit blocks)?
- How to handle conflicts?

### 5. Operational Modes

**Design Spec Defines**:
- `development`: 1000/hour, max 5000
- `production_controlled`: 100/hour, max 500
- `production_unrestricted`: Unlimited

**Current State**: `operational_mode` field exists but not enforced.

**Decision Needed**:
- Should operational mode change behavior?
- Or is it just metadata for reporting?

---

## 14. Files Requiring Changes

### High Priority

1. `modules/conversations/graph_executor.py` - Add quota checks for all conversation types
2. `modules/conversations/tools/` - Add quota wrapper for tool execution
3. `modules/api/conversations.py` - Add quota check before message handling
4. `modules/resource_management/action_costs.py` - **CREATE** - Centralized cost mapping
5. `modules/yaml_seeder.py` - Add resource_management section parsing
6. `modules/cascading_config.py` - Add `get_resource_management_config()` method
7. `modules/api/settings.py` - Add resource-management endpoints (GET/PUT)
8. `frontend/src/pages/MonitoringPage.tsx` - Add quota filter, quota status widget, quota events display
9. `frontend/src/components/settings/ResourceManagementTab.tsx` - **CREATE** - Settings UI with cascading config
10. `frontend/src/components/settings/SettingsSidebar.tsx` - ✅ **DONE** - Added Resource Management menu item to Ecosystem section
11. `frontend/src/pages/SettingsPage.tsx` - ⚠️ **PARTIAL** - Route placeholder added (uncomment when component created)

### Medium Priority

12. `modules/api/resource_management.py` - **CREATE** - Quota management API
13. `modules/scheduler/__init__.py` - Add assessment record creation for scheduled tasks
14. `modules/workflows/validator.py` - Complete workflow quota integration
15. `imports/ecosystems/{ecosystem}/ecosystem.yaml` - Add resource_management sections
16. `frontend/src/pages/AgentsPage.tsx` - Add quota display in agent cards
17. `frontend/src/pages/AgentViewPage.tsx` - Add quota status section

### Low Priority

18. `frontend/src/components/Dashboard.tsx` - Add quota widgets
19. `frontend/src/components/monitoring/QuotaStatusWidget.tsx` - **CREATE** - Reusable quota widget
20. `frontend/src/components/monitoring/QuotaConsumptionChart.tsx` - **CREATE** - Timeline chart

---

## 15. Testing Requirements

### Unit Tests Needed

1. `QuotaManager.check_action_allowed()` - All edge cases
2. `QuotaManager.record_self_assessed_cost()` - Cost deduction logic
3. `QuotaManager._regenerate_action_points()` - Regeneration timing
4. Action cost mapping - Default vs ecosystem override

### Integration Tests Needed

1. Tool execution with quota check
2. Conversation flow with quota enforcement
3. Scheduled task execution with quota
4. Ecosystem-level limit enforcement

### End-to-End Tests Needed

1. Agent exhausts quota → actions blocked
2. Quota regenerates → actions resume
3. Ecosystem limit reached → all agents blocked
4. Assessment workflow → cost deducted correctly

---

## 16. Documentation Gaps

### Missing Documentation

1. **User Guide**: How action points work for end users
2. **Admin Guide**: How to configure quotas per ecosystem
3. **Developer Guide**: How to integrate quota checks in new features
4. **API Reference**: Quota management endpoints (when created)

### Existing Documentation

1. ✅ `docs/features/agent-resource-management/DESIGN_SPEC.md` - Comprehensive design spec
2. ✅ `docs/features/agent-resource-management/IMPLEMENTATION_COMPLETE.md` - Implementation status
3. ⚠️ `docs/features/agent-resource-management/SEEDING_READINESS.md` - Seeding guide (may be outdated)

---

## 17. Conclusion

The action point system has a **solid foundation** with complete database schema and core QuotaManager implementation. However, **enforcement is incomplete** - quota checks exist only in supervised group conversations and scheduled tasks, but not in regular conversations, tool execution, or agent-initiated actions.

**Critical Path to Completion**:
1. Add quota checks to tool execution (highest priority)
2. Add quota checks to all conversation types
3. Create centralized action cost mapping
4. **Add cascading configuration system** (Ecosystem 1 → other ecosystems)
5. Add YAML configuration support
6. Create API endpoints for quota management
7. **Integrate with Monitoring page** (quota events, status widget, filters)
8. **Add Settings page UI** (cascading config with Ecosystem 1 defaults)
9. Add frontend UI for agent details

**Estimated Effort**:
- Phase 1 (Core Enforcement): 2-3 days
- Phase 2 (Configuration & Cascading): 2-3 days (includes cascading config system)
- Phase 3 (Frontend & Monitoring): 3-4 days (includes monitoring integration)
- Phase 4 (Advanced): 3-5 days

**Total**: ~10-15 days for complete implementation

---

## 18. Monitoring & Settings Integration Requirements

### Monitoring Page Integration

**Current State**: Monitoring page exists (`frontend/src/pages/MonitoringPage.tsx`) and already shows cost events (`cost_accrued`, `quota_warning`, `quota_exceeded`), but lacks quota-specific UI.

**Required Changes**:

1. **Quota Filter Button** (Already partially implemented)
   - ✅ Filter button exists for cost events
   - ⚠️ Need to ensure `quota_warning` and `quota_exceeded` events are properly displayed
   - ❌ Need to add quota-specific event details (action points remaining, needed, etc.)

2. **Quota Status Widget** (NEW)
   - Display current action points for selected agent (when scope=agent)
   - Display ecosystem-wide totals (when scope=ecosystem)
   - Display platform-wide totals (when scope=platform, superuser only)
   - Show regeneration rate and next refresh time
   - Visual indicator (gauge/progress bar) for quota usage

3. **Quota Consumption Chart** (NEW)
   - Timeline chart showing action points consumed over time
   - Per-agent view (when scope=agent)
   - Ecosystem aggregate view (when scope=ecosystem)
   - Platform aggregate view (when scope=platform)

4. **Event Stream Enhancement**
   - ✅ Quota events already emitted by QuotaManager (`quota_warning`, `quota_exceeded`)
   - ⚠️ Need to ensure events include action point details
   - ❌ Need to format quota events with action point information

**Implementation Files**:
- `frontend/src/pages/MonitoringPage.tsx` - Add quota widget and chart
- `frontend/src/components/monitoring/QuotaStatusWidget.tsx` - **CREATE** - Reusable widget
- `frontend/src/components/monitoring/QuotaConsumptionChart.tsx` - **CREATE** - Timeline chart
- `modules/monitoring/event_bus.py` - Ensure quota events include action point data

### Settings Page Integration

**Current State**: Settings page exists (`frontend/src/pages/SettingsPage.tsx`) with cascading config support for other settings, but no resource management tab.

**Required Changes**:

1. **New Settings Tab** (NEW)
   - Add "Resource Management" to Settings sidebar
   - Create `ResourceManagementTab.tsx` component
   - Follow existing settings tab pattern (like `EcosystemSettingsTab.tsx`)

2. **Cascading Configuration UI** (NEW)
   - **Ecosystem 1 (Admin)**:
     - Full configuration UI
     - Label: "System Defaults"
     - All fields editable
     - Changes affect all ecosystems (unless overridden)
   - **Other Ecosystems**:
     - Configuration UI with inheritance indicators
     - Show which values come from Ecosystem 1
     - Allow overriding specific fields
     - Visual indicators for inherited vs overridden values

3. **Configuration Sections**:
   - **Action Point Defaults**:
     - `default_max_action_points` (integer)
     - `default_regeneration_rate` (integer, points per hour)
   - **Rate Limits**:
     - `default_actions_per_minute` (integer)
     - `default_actions_per_hour` (integer)
     - `default_actions_per_day` (integer)
   - **Action Costs**:
     - `action_costs.message` (integer)
     - `action_costs.tool_call` (integer)
     - `action_costs.scheduled_task` (integer)
     - `action_costs.workflow_node` (integer)
     - `action_costs.mcp_call` (integer)
   - **Honor System**:
     - `honor_system_enabled` (boolean)
     - `validation_enabled` (boolean)
     - `validation_threshold` (integer)
   - **Operational Mode**:
     - `mode` (dropdown: development, production_controlled, production_unrestricted)

4. **API Integration**:
   - Use `GET /api/settings/resource-management` to load cascading config
   - Use `PUT /api/settings/resource-management` to save config
   - Handle cascading: Ecosystem 1 saves to `ecosystems.settings['resource_management']`
   - Other ecosystems save overrides, inherit rest from Ecosystem 1

**Implementation Files**:
- `frontend/src/components/settings/ResourceManagementTab.tsx` - **CREATE** - Main settings UI
- `frontend/src/components/settings/SettingsSidebar.tsx` - ✅ **DONE** - Added menu item to Ecosystem section
- `frontend/src/pages/SettingsPage.tsx` - ⚠️ **PARTIAL** - Route placeholder added (component needs to be created)
- `modules/api/settings.py` - Add resource-management endpoints
- `modules/cascading_config.py` - Add `get_resource_management_config()` method

### Cascading Configuration Backend

**Implementation Pattern** (follows existing `CascadingConfigManager`):

```python
# modules/cascading_config.py
def get_resource_management_config(self, ecosystem_id: int) -> Dict[str, Any]:
    """Get resource management config with cascading fallback."""
    # 1. Check ecosystem-specific config
    ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if ecosystem and ecosystem.settings:
        rm_config = ecosystem.settings.get('resource_management')
        if rm_config:
            return rm_config
    
    # 2. Check Ecosystem 1 (admin) for defaults
    if ecosystem_id != 1:
        system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == 1).first()
        if system_ecosystem and system_ecosystem.settings:
            rm_config = system_ecosystem.settings.get('resource_management')
            if rm_config:
                return rm_config
    
    # 3. Return hardcoded defaults
    return {
        'enabled': True,
        'mode': 'production_controlled',
        'default_max_action_points': 1000,
        'default_regeneration_rate': 100,
        # ... etc
    }
```

**Storage**: Config stored in `ecosystems.settings` JSON field (existing pattern)

**YAML Integration**: Ecosystem seeder loads `resource_management` section from YAML into `ecosystems.settings['resource_management']`

---

## Appendix: Code References

### Key Files

- **QuotaManager**: `modules/resource_management/quota_manager.py`
- **Models**: `modules/models.py` (lines 2917-3116)
- **Graph Factory**: `modules/conversations/graph_factory.py` (line 1143)
- **Graph Executor**: `modules/conversations/graph_executor.py` (line 1488)
- **Scheduler**: `modules/scheduler/__init__.py` (line 1154)
- **Monitoring Page**: `frontend/src/pages/MonitoringPage.tsx`
- **Settings Page**: `frontend/src/pages/SettingsPage.tsx`
- **Cascading Config**: `modules/cascading_config.py`
- **Design Spec**: `docs/features/agent-resource-management/DESIGN_SPEC.md`

### Key Classes

- `QuotaManager` - Core quota logic
- `AgentQuota` - Per-agent quota storage
- `EcosystemQuota` - Ecosystem defaults
- `ActionCostAssessment` - Honor system records
- `ActionResult` - Quota check result dataclass
- `CascadingConfigManager` - Configuration cascading system
