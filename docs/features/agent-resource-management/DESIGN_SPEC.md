# Agent Resource Management System - Design Specification

**Version**: 1.0.0  
**Date**: 2025-10-07  
**Status**: Design Phase  
**Author**: System Architecture Team

---

## Executive Summary

This document specifies a comprehensive resource management system for LaborForge agents to prevent runaway execution, control costs, and enable responsible autonomous behavior. The system provides multiple **configurable rate-limiting strategies** that cascade from admin → ecosystem → agent levels, balancing capability enablement with cost protection.

### Design Philosophy

1. **Protection by Default, Capabilities by Choice**: Safe defaults with explicit opt-in for unrestricted behavior
2. **Flexible Control Points**: Multiple strategies working together (action points, time windows, cost budgets)
3. **Cascading Configuration**: Admin sets system-wide limits, ecosystems override with their budgets, agents inherit
4. **Transparent Monitoring**: Full visibility into resource consumption with alerts and graceful degradation
5. **Production-Ready**: Designed for Slack-bot-like autonomous agents with scheduled tasks and public chat participation

---

## Problem Statement

### Current State

Agents in LaborForge can potentially:
- Execute indefinitely in conversation loops
- Create unlimited scheduled tasks for themselves
- Participate in public chats without restriction
- Consume unbounded API costs through tool usage
- Run LangGraph orchestrations with hundreds of iterations

### Risks

1. **Financial**: Runaway LLM API costs from infinite loops or excessive tool calls
2. **Performance**: Database/system load from uncontrolled agent activity
3. **User Experience**: Agents monopolizing conversations or creating spam
4. **Resource Exhaustion**: Memory/compute limits reached

### Inspiration: Slack Bot Controls

Modern Slack bots use multi-layered controls:
- **API Rate Limits**: 1 message/second, bursts allowed, 30k events/hour/workspace
- **App Management**: Admins can pause/restrict bot behavior
- **Scoped Permissions**: Bots only act in channels they're invited to
- **Human-in-the-Loop**: Approval required for sensitive actions
- **Monitoring**: Real-time metrics on bot activity

---

## Core Concepts

### 1. **Action Points** (Primary Resource)

An "action" is any agent-initiated activity that consumes LLM resources:

**What Counts as an Action:**
- ✅ Sending a message in a conversation (user or public chat)
- ✅ Executing a tool/function call
- ✅ Running a scheduled task
- ✅ Participating in multi-agent orchestration (each agent turn)
- ✅ Processing a workflow node
- ✅ Generating content proactively

**What Doesn NOT Count:**
- ❌ Responding to direct user messages (user-initiated conversations)
- ❌ Passive monitoring/listening
- ❌ Database queries for internal logic
- ❌ Human-approved actions

**Action Point Philosophy:**
- Like "energy" or "stamina" in a game
- Regenerates over time (per hour/day)
- Can be "banked" up to a maximum
- Different actions cost different amounts

---

### 2. **Time-Based Rate Limiting**

Complementary to action points:

**Message Rate Limits:**
- Messages per minute (prevent spam bursts)
- Messages per hour (sustained activity limit)
- Messages per day (total daily cap)

**Execution Windows:**
- Agents can have "active hours" (e.g., 9am-5pm weekdays)
- Scheduled tasks respect quiet hours
- Emergency override for critical tasks

---

### 3. **Cost Budgets**

Financial guardrails:

**Token Budgets:**
- Tokens per conversation
- Tokens per hour/day/month
- Tokens per ecosystem

**Dollar Budgets:**
- Cost per action
- Cost per hour/day/month
- Cost per ecosystem

---

### 4. **Operational Modes**

Three deployment modes with different defaults:

#### **Mode 1: Development** (Default)
- **Goal**: Enable testing without restrictions
- **Action Points**: 1000/hour, max bank 5000
- **Message Rate**: 60/minute, 1000/hour
- **Cost Budget**: $10/day
- **Scheduled Tasks**: Unlimited
- **Public Chat**: Allowed in test channels

#### **Mode 2: Production - Controlled** (Recommended)
- **Goal**: Safe autonomous operation
- **Action Points**: 100/hour, max bank 500
- **Message Rate**: 10/minute, 100/hour
- **Cost Budget**: $1/day per agent
- **Scheduled Tasks**: 5 active per agent
- **Public Chat**: Restricted to designated channels

#### **Mode 3: Production - Unrestricted** (Explicit Opt-In)
- **Goal**: Maximum capability for power users
- **Action Points**: Unlimited
- **Message Rate**: Subject only to provider limits
- **Cost Budget**: Monitoring only, no hard caps
- **Scheduled Tasks**: Unlimited
- **Public Chat**: Allowed everywhere (with admin approval)

---

## System Architecture

### Database Schema

```sql
-- New tables

CREATE TABLE resource_quotas (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER REFERENCES ecosystems(id),
    agent_id INTEGER REFERENCES agents(id) NULL, -- NULL = ecosystem default
    
    -- Operational mode
    mode VARCHAR(50) DEFAULT 'production_controlled', -- development, production_controlled, production_unrestricted
    enabled BOOLEAN DEFAULT true,
    
    -- Action points
    action_points_per_hour INTEGER DEFAULT 100,
    action_points_max_bank INTEGER DEFAULT 500,
    action_point_costs JSONB DEFAULT '{"message": 1, "tool_call": 2, "scheduled_task": 5, "workflow_node": 1}',
    
    -- Time-based limits
    messages_per_minute INTEGER DEFAULT 10,
    messages_per_hour INTEGER DEFAULT 100,
    messages_per_day INTEGER DEFAULT 1000,
    
    -- Cost budgets
    token_budget_per_hour INTEGER DEFAULT 50000,
    token_budget_per_day INTEGER DEFAULT 500000,
    cost_budget_per_day DECIMAL(10, 2) DEFAULT 1.00,
    
    -- Execution windows
    active_hours_start TIME DEFAULT '00:00:00',
    active_hours_end TIME DEFAULT '23:59:59',
    active_days INTEGER[] DEFAULT ARRAY[1,2,3,4,5,6,7], -- 1=Monday
    
    -- Scheduled task limits
    max_active_scheduled_tasks INTEGER DEFAULT 5,
    max_scheduled_tasks_per_day INTEGER DEFAULT 20,
    
    -- Public chat participation
    public_chat_enabled BOOLEAN DEFAULT false,
    public_chat_channels TEXT[] DEFAULT '{}', -- Whitelist of channel IDs
    
    -- Metadata
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW(),
    created_by_user_id INTEGER REFERENCES users(id),
    
    -- Constraints
    UNIQUE(ecosystem_id, agent_id),
    CHECK (action_points_max_bank >= action_points_per_hour)
);

CREATE TABLE resource_consumption (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER REFERENCES ecosystems(id) NOT NULL,
    agent_id INTEGER REFERENCES agents(id) NULL,
    user_id INTEGER REFERENCES users(id) NULL,
    
    -- Time window
    window_start TIMESTAMP NOT NULL,
    window_end TIMESTAMP NOT NULL,
    window_type VARCHAR(20) NOT NULL, -- 'minute', 'hour', 'day'
    
    -- Consumption metrics
    action_points_used INTEGER DEFAULT 0,
    action_points_remaining INTEGER DEFAULT 0,
    messages_sent INTEGER DEFAULT 0,
    tool_calls_made INTEGER DEFAULT 0,
    scheduled_tasks_run INTEGER DEFAULT 0,
    
    -- Cost metrics
    tokens_consumed INTEGER DEFAULT 0,
    cost_incurred DECIMAL(10, 4) DEFAULT 0.0,
    
    -- Action breakdown
    action_details JSONB DEFAULT '{}', -- Detailed log of what actions occurred
    
    created_at TIMESTAMP DEFAULT NOW(),
    
    -- Indexes
    INDEX idx_consumption_agent_window (agent_id, window_start, window_type),
    INDEX idx_consumption_ecosystem_window (ecosystem_id, window_start, window_type)
);

CREATE TABLE resource_alerts (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER REFERENCES ecosystems(id) NOT NULL,
    agent_id INTEGER REFERENCES agents(id) NULL,
    
    alert_type VARCHAR(50) NOT NULL, -- 'quota_exceeded', 'budget_warning', 'rate_limit_hit', 'mode_violation'
    severity VARCHAR(20) NOT NULL, -- 'info', 'warning', 'critical'
    message TEXT NOT NULL,
    details JSONB DEFAULT '{}',
    
    action_taken VARCHAR(50) NULL, -- 'throttled', 'paused', 'notification_sent', 'none'
    resolved BOOLEAN DEFAULT false,
    
    created_at TIMESTAMP DEFAULT NOW(),
    resolved_at TIMESTAMP NULL
);

-- Extend existing tables

ALTER TABLE agents ADD COLUMN resource_quota_id INTEGER REFERENCES resource_quotas(id);
ALTER TABLE agents ADD COLUMN current_action_points INTEGER DEFAULT 0;
ALTER TABLE agents ADD COLUMN last_action_point_refresh TIMESTAMP;
ALTER TABLE agents ADD COLUMN is_throttled BOOLEAN DEFAULT false;
ALTER TABLE agents ADD COLUMN throttled_until TIMESTAMP NULL;

ALTER TABLE ecosystems ADD COLUMN default_resource_quota_id INTEGER REFERENCES resource_quotas(id);
ALTER TABLE ecosystems ADD COLUMN resource_management_enabled BOOLEAN DEFAULT true;

ALTER TABLE messages ADD COLUMN action_points_cost INTEGER DEFAULT 1;
ALTER TABLE messages ADD COLUMN bypassed_quota BOOLEAN DEFAULT false; -- For user-initiated messages

ALTER TABLE tasks ADD COLUMN action_points_cost INTEGER DEFAULT 5;
ALTER TABLE tasks ADD COLUMN quota_checked BOOLEAN DEFAULT false;
```

---

### Configuration Structure (Cascading)

```yaml
# config/settings.yaml - System defaults

resource_management:
  enabled: true
  default_mode: "production_controlled"
  
  # System-wide maximums (cannot be exceeded even by admin override)
  absolute_limits:
    action_points_per_hour: 1000
    messages_per_minute: 60
    cost_per_day: 100.00
    scheduled_tasks_per_agent: 20
  
  # Mode presets
  modes:
    development:
      action_points_per_hour: 1000
      action_points_max_bank: 5000
      messages_per_minute: 60
      messages_per_hour: 1000
      cost_budget_per_day: 10.00
      max_active_scheduled_tasks: 50
      public_chat_enabled: true
      
    production_controlled:
      action_points_per_hour: 100
      action_points_max_bank: 500
      messages_per_minute: 10
      messages_per_hour: 100
      cost_budget_per_day: 1.00
      max_active_scheduled_tasks: 5
      public_chat_enabled: false
      
    production_unrestricted:
      action_points_per_hour: null  # null = unlimited
      action_points_max_bank: null
      messages_per_minute: 60  # Still respect provider limits
      messages_per_hour: null
      cost_budget_per_day: null  # Monitoring only
      max_active_scheduled_tasks: null
      public_chat_enabled: true
  
  # Action point costs (can be overridden per ecosystem)
  action_costs:
    message: 1
    tool_call: 2
    scheduled_task: 5
    workflow_node: 1
    public_chat_message: 3
    proactive_content_generation: 10
  
  # Refresh/regeneration settings
  refresh:
    action_points_refresh_interval: 3600  # seconds (1 hour)
    action_points_refresh_amount: null  # null = use quota's per_hour value
    unused_points_carryover: true
    carryover_max_multiplier: 5  # Can bank up to 5x hourly allocation
  
  # Alert thresholds
  alerts:
    warning_threshold: 0.80  # Alert at 80% consumption
    critical_threshold: 0.95  # Alert at 95% consumption
    alert_channels: ["#alerts", "#admin"]
    
  # Throttling behavior
  throttling:
    mode: "exponential_backoff"  # exponential_backoff, fixed_delay, queue
    initial_delay: 60  # seconds
    max_delay: 3600
    queue_max_size: 100  # For queue mode

# Ecosystem-specific overrides
ecosystems:
  1:  # LaborForge ecosystem
    resource_management:
      mode: "development"  # Override for testing
      
  2:  # Production ecosystem
    resource_management:
      mode: "production_controlled"
      action_costs:
        message: 2  # Increase cost for this ecosystem
      cost_budget_per_day: 5.00  # Higher budget
```

---

### Code Architecture

```
modules/resource_management/
├── __init__.py
├── quota_manager.py           # Core quota checking and enforcement
├── consumption_tracker.py     # Track resource usage
├── action_point_engine.py     # Action point regeneration and banking
├── throttle_controller.py     # Handle throttling/rate limiting
├── alert_manager.py           # Generate and send alerts
├── cost_calculator.py         # Integrate with existing cost tracking
└── admin_dashboard.py         # API endpoints for monitoring

modules/conversations/
├── graph_executor.py          # MODIFIED: Add quota checks before execution
└── ...

modules/scheduler.py            # MODIFIED: Check quotas before task execution

modules/api/
├── conversations.py           # MODIFIED: Check quotas, handle throttling
├── tasks.py                   # MODIFIED: Enforce scheduled task limits
└── resource_management.py     # NEW: Admin API for quotas/monitoring
```

---

## Key Components

### 1. **QuotaManager** (Core Logic)

**Responsibilities:**
- Load cascading quotas (system → ecosystem → agent)
- Check if an action is allowed
- Deduct action points
- Handle quota exceeded scenarios

**API:**
```python
class QuotaManager:
    async def check_action_allowed(
        self,
        agent_id: int,
        action_type: str,  # "message", "tool_call", "scheduled_task", etc.
        context: Dict[str, Any]  # conversation_id, user_initiated, etc.
    ) -> ActionResult:
        """
        Check if action is allowed, return result with:
        - allowed: bool
        - reason: str (if not allowed)
        - cost: int (action points)
        - remaining: int (action points left)
        - throttled_until: datetime (if throttled)
        """
        
    async def consume_action_points(
        self,
        agent_id: int,
        action_type: str,
        cost: int,
        metadata: Dict[str, Any]
    ) -> bool:
        """Deduct action points and log consumption"""
        
    async def refresh_action_points(
        self,
        agent_id: int
    ) -> int:
        """Regenerate action points based on time elapsed"""
        
    async def get_quota_status(
        self,
        agent_id: int,
        ecosystem_id: int
    ) -> QuotaStatus:
        """Get current quota status for monitoring"""
```

---

### 2. **ConsumptionTracker**

**Responsibilities:**
- Track resource usage in time windows
- Aggregate statistics
- Provide historical data for analytics

**Key Functions:**
- Track per-minute, per-hour, per-day windows
- Rolling window calculations
- Persist to `resource_consumption` table

---

### 3. **ActionPointEngine**

**Responsibilities:**
- Regenerate action points on schedule
- Handle banking/carryover logic
- Enforce maximum bank limits

**Behavior:**
```python
# Hourly refresh (background task)
current_points = agent.current_action_points
quota = get_agent_quota(agent_id)

regeneration = quota.action_points_per_hour
max_bank = quota.action_points_max_bank

new_total = min(current_points + regeneration, max_bank)
agent.current_action_points = new_total
agent.last_action_point_refresh = now()
```

---

### 4. **ThrottleController**

**Responsibilities:**
- Implement throttling strategies
- Queue actions when quota exceeded
- Handle exponential backoff

**Strategies:**
1. **Exponential Backoff**: Progressively increase delay (60s, 120s, 240s...)
2. **Fixed Delay**: Wait fixed time before retry (e.g., 5 minutes)
3. **Queue**: Buffer actions, execute when quota refills

---

### 5. **AlertManager**

**Responsibilities:**
- Monitor quota consumption
- Send alerts at thresholds
- Notify admins of violations

**Alert Types:**
- `quota_warning`: Agent at 80% of quota
- `quota_critical`: Agent at 95% of quota
- `quota_exceeded`: Agent tried action without quota
- `budget_warning`: Ecosystem approaching cost limit
- `mode_violation`: Agent tried action not allowed in current mode

**Delivery Channels:**
- Database alerts table
- Email notifications
- Slack/webhook integrations
- In-app notifications

---

## Integration Points

### 1. **Conversation API** (`modules/api/conversations.py`)

**Before** message send:
```python
@router.post("/{conversation_id}/messages/stream")
async def add_message_stream(...):
    from modules.resource_management.quota_manager import quota_manager
    
    # Check if this is user-initiated (exempt from quotas)
    user_initiated = True  # User is sending the message
    
    if not user_initiated:
        # Check agent quota
        agent_id = conversation.agent_id
        action_result = await quota_manager.check_action_allowed(
            agent_id=agent_id,
            action_type="message",
            context={
                "conversation_id": conversation_id,
                "user_initiated": user_initiated,
                "conversation_type": conversation.conversation_type
            }
        )
        
        if not action_result.allowed:
            # Return throttled response
            return JSONResponse(
                status_code=429,
                content={
                    "error": "rate_limit_exceeded",
                    "message": action_result.reason,
                    "retry_after": action_result.throttled_until,
                    "remaining_quota": action_result.remaining
                }
            )
    
    # ... proceed with message handling
    
    # After successful message, consume action points
    if not user_initiated:
        await quota_manager.consume_action_points(
            agent_id=agent_id,
            action_type="message",
            cost=action_result.cost,
            metadata={
                "conversation_id": conversation_id,
                "message_id": message.id
            }
        )
```

---

### 2. **Graph Executor** (`modules/conversations/graph_executor.py`)

**Before** LangGraph execution:
```python
async def execute_turn(...):
    # Multi-agent conversations: check quota for each participant
    if conversation.conversation_type in ["supervised-group", "network-group"]:
        participants = conversation.participants
        for participant in participants:
            if participant["type"] == "agent":
                agent_id = participant["id"]
                action_result = await quota_manager.check_action_allowed(
                    agent_id=agent_id,
                    action_type="workflow_node",
                    context={"conversation_id": conversation.id}
                )
                
                if not action_result.allowed:
                    # Skip this agent, notify orchestrator
                    yield {
                        "type": "quota_exceeded",
                        "agent_id": agent_id,
                        "message": f"Agent {agent_id} quota exceeded"
                    }
                    continue
    
    # ... proceed with graph execution
    
    # After each agent turn, consume action points
    # (integrated into chunk processing)
```

---

### 3. **Scheduled Tasks** (`modules/scheduler.py`)

**Before** task execution:
```python
async def _execute_task_by_id(task_id: str):
    task = get_task(task_id)
    
    # Check if task was created by an agent
    if task.created_by_agent_id:
        agent_id = task.created_by_agent_id
        
        # Check quota
        action_result = await quota_manager.check_action_allowed(
            agent_id=agent_id,
            action_type="scheduled_task",
            context={
                "task_id": task_id,
                "task_type": task.action_type
            }
        )
        
        if not action_result.allowed:
            # Postpone task
            task.status = TaskStatus.PAUSED.value
            task.paused_reason = action_result.reason
            logger.warning(f"Task {task_id} paused due to quota: {action_result.reason}")
            return
        
        # Consume action points
        await quota_manager.consume_action_points(
            agent_id=agent_id,
            action_type="scheduled_task",
            cost=action_result.cost,
            metadata={"task_id": task_id}
        )
    
    # ... execute task
```

---

### 4. **Tool Execution**

**During** tool calls:
```python
# In modules/tools/langchain_adapter.py or wherever tools are executed

async def execute_tool(tool_name: str, tool_input: Dict, agent_id: int):
    # Check quota for tool call
    action_result = await quota_manager.check_action_allowed(
        agent_id=agent_id,
        action_type="tool_call",
        context={
            "tool_name": tool_name,
            "tool_input": tool_input
        }
    )
    
    if not action_result.allowed:
        # Return tool error
        return {
            "error": "quota_exceeded",
            "message": action_result.reason
        }
    
    # Execute tool
    result = await actual_tool_execution(tool_name, tool_input)
    
    # Consume action points
    await quota_manager.consume_action_points(
        agent_id=agent_id,
        action_type="tool_call",
        cost=action_result.cost,
        metadata={
            "tool_name": tool_name,
            "result_size": len(str(result))
        }
    )
    
    return result
```

---

### 5. **Public Chat Participation**

**New Feature**: Agents can listen to and participate in public channels (like Slack bots)

**Architecture:**
```python
# New module: modules/public_chat/listener.py

class PublicChatListener:
    """
    Listens to public channels and triggers agents when appropriate.
    Similar to Slack bot event listeners.
    """
    
    async def on_message(self, channel_id: str, message: str, user_id: int):
        # Check if any agents are monitoring this channel
        agents = get_agents_monitoring_channel(channel_id)
        
        for agent in agents:
            # Check if agent mentioned or keywords matched
            if should_agent_respond(agent, message):
                # Check quota
                action_result = await quota_manager.check_action_allowed(
                    agent_id=agent.id,
                    action_type="public_chat_message",
                    context={
                        "channel_id": channel_id,
                        "public": True
                    }
                )
                
                if action_result.allowed:
                    # Generate and send response
                    await send_agent_response(agent, channel_id, message)
                    
                    # Consume action points
                    await quota_manager.consume_action_points(
                        agent_id=agent.id,
                        action_type="public_chat_message",
                        cost=action_result.cost,
                        metadata={"channel_id": channel_id}
                    )
                else:
                    logger.info(f"Agent {agent.id} quota exceeded for public chat")
```

**Configuration:**
```yaml
# Per-agent public chat settings
agent:
  id: 123
  public_chat:
    enabled: true
    channels: ["#general", "#help"]
    triggers:
      - "@AgentName"
      - "keywords:help,question,issue"
    response_strategy: "always" | "on_mention" | "on_keyword"
    cooldown_seconds: 300  # Don't respond to same channel within 5 min
```

---

## Admin Dashboard & Monitoring

### API Endpoints (`modules/api/resource_management.py`)

```python
# View quota status
GET /api/resource-management/quotas/{ecosystem_id}
GET /api/resource-management/quotas/agent/{agent_id}

# View consumption history
GET /api/resource-management/consumption/{agent_id}?window=hour|day|week

# View alerts
GET /api/resource-management/alerts?ecosystem_id={id}&severity=warning|critical

# Modify quotas
PUT /api/resource-management/quotas/{quota_id}
POST /api/resource-management/quotas/override  # Temporary override

# Throttle control
POST /api/resource-management/agents/{agent_id}/pause
POST /api/resource-management/agents/{agent_id}/resume
POST /api/resource-management/agents/{agent_id}/refill  # Emergency refill

# Analytics
GET /api/resource-management/analytics/top-consumers
GET /api/resource-management/analytics/cost-projection
```

### UI Components

**Dashboard Widgets:**
1. **Quota Overview**: Visual gauges showing action points remaining
2. **Consumption Timeline**: Chart of resource usage over time
3. **Alert Feed**: Real-time alerts with severity indicators
4. **Top Consumers**: Leaderboard of most active agents
5. **Cost Projection**: Estimated monthly cost based on current usage

**Agent Details Page:**
- Current action points balance
- Refill countdown timer
- Recent actions log
- Quota settings
- Quick controls (pause, resume, refill)

---

## Edge Cases & Special Scenarios

### 1. **User-Initiated Conversations**

**Rule**: Messages in user-initiated conversations do NOT consume action points.

**Rationale**: Users expect immediate, unlimited responses when they start a conversation.

**Implementation**: Check `conversation.created_by_user_id` and message sender to determine if user-initiated.

---

### 2. **Emergency Override**

**Scenario**: Critical task needs to run despite quota.

**Solution**: 
- Admin dashboard "Emergency Refill" button
- Adds action points temporarily
- Logs override in audit trail
- Sends notification to ecosystem admins

---

### 3. **Scheduled Task Backpressure**

**Scenario**: Agent creates many scheduled tasks, hits quota, tasks pile up.

**Solution**:
- Task queue with priority levels
- Automatic task consolidation (merge similar tasks)
- Task expiration (old tasks auto-cancel)
- Agent receives notification about task backlog

---

### 4. **Multi-Agent Orchestration**

**Scenario**: Supervised group chat with 10 agents, one hits quota.

**Solution**:
- Orchestrator receives quota status for all participants
- Dynamically adjusts participant list
- Notifies user that some agents are unavailable
- Continues with remaining agents

---

### 5. **Action Point Banking**

**Scenario**: Agent unused for days, should have massive action points?

**Solution**:
- Maximum bank limit prevents infinite accumulation
- Example: 100/hour, max bank 500 = max 5 hours of inactivity benefit
- After 5 hours, regeneration stops until points used

---

### 6. **Cost Budget vs Action Points**

**Scenario**: Agent has action points but exceeds cost budget.

**Solution**:
- Both limits enforced independently
- Agent must satisfy BOTH conditions
- Cost budget checked using `modules/cost_tracker.py` integration
- If cost budget exceeded, action blocked even with points available

---

## Migration & Rollout Strategy

### Phase 1: Foundation (Week 1-2)
1. Create database schema
2. Implement `QuotaManager` core logic
3. Add configuration system
4. Deploy in "monitoring only" mode (log but don't enforce)

### Phase 2: Soft Enforcement (Week 3-4)
1. Enable enforcement in development ecosystems
2. Integrate with conversation API
3. Add admin dashboard
4. Collect baseline usage data

### Phase 3: Production Rollout (Week 5-6)
1. Enable in production ecosystems (start with `production_controlled`)
2. Monitor alerts and adjust thresholds
3. Add scheduled task integration
4. Train users on quota system

### Phase 4: Advanced Features (Week 7+)
1. Public chat participation
2. Advanced throttling strategies
3. Predictive analytics
4. Auto-scaling quotas based on usage patterns

---

## Monitoring & Observability

### Metrics to Track

1. **Per Agent:**
   - Action points used/remaining
   - Actions per hour/day
   - Cost per action
   - Throttle events count
   - Quota exceeded count

2. **Per Ecosystem:**
   - Total action points consumed
   - Number of throttled agents
   - Total cost
   - Alert count by severity

3. **System-Wide:**
   - Resource management overhead (latency added)
   - Quota check cache hit rate
   - Alert response time

### Logging Strategy

```python
# Structured logging for resource management events

logger.info(
    "quota_check",
    extra={
        "agent_id": 123,
        "action_type": "message",
        "allowed": True,
        "cost": 1,
        "remaining": 95,
        "latency_ms": 5
    }
)

logger.warning(
    "quota_exceeded",
    extra={
        "agent_id": 123,
        "action_type": "scheduled_task",
        "reason": "action_points_depleted",
        "throttled_until": "2025-10-07T15:00:00Z"
    }
)
```

---

## User Experience Considerations

### 1. **Transparent Feedback**

When agent hits quota:
```json
{
  "type": "quota_info",
  "message": "Agent has used 95% of its hourly action points. Responses may be delayed.",
  "remaining_quota": 5,
  "refresh_in": "15 minutes",
  "learn_more_url": "/docs/quotas"
}
```

### 2. **Graceful Degradation**

- Agent doesn't just "stop working"
- Queue messages with estimated wait time
- Suggest alternative actions (switch to different agent, reduce tool usage)

### 3. **Educational Onboarding**

- First-time setup wizard for quota configuration
- Tooltips explaining action point concepts
- Usage reports with recommendations

---

## Security Considerations

### 1. **Privilege Escalation**

**Risk**: Agent creates tasks to grant itself more quota.

**Mitigation**:
- Quota modifications require human approval
- Audit trail of all quota changes
- Admins get alerts for suspicious patterns

### 2. **Quota Gaming**

**Risk**: Agent optimizes to avoid quota by splitting work across multiple agents.

**Mitigation**:
- Ecosystem-level quotas (total across all agents)
- Pattern detection for coordinated quota evasion
- Human review of high-usage patterns

### 3. **DOS via Quotas**

**Risk**: Malicious user repeatedly triggers agent to deplete quota.

**Mitigation**:
- User rate limiting (separate from agent quotas)
- Exponential backoff for repeated requests
- IP-based throttling for API access

---

## Performance Considerations

### 1. **Quota Check Latency**

**Target**: < 5ms per quota check

**Optimization Strategies:**
- In-memory caching of quota configurations
- Redis cache for current action point balances
- Batch quota checks where possible
- Async/non-blocking quota operations

### 2. **Database Load**

**Concern**: Every action writes to `resource_consumption` table.

**Mitigation:**
- Buffer writes in memory, flush every 10s
- Use time-series optimized storage for consumption data
- Partition tables by time window
- Archive old consumption data (>30 days) to cold storage

### 3. **Refresh Background Job**

**Strategy:**
- Single scheduled job runs every minute
- Processes all agents needing refresh in batch
- Uses database cursor for pagination
- Distributed across workers if needed

---

## Testing Strategy

### Unit Tests

```python
def test_quota_check_allows_action_when_points_available():
    agent = create_test_agent(action_points=50)
    result = quota_manager.check_action_allowed(agent.id, "message")
    assert result.allowed == True
    assert result.cost == 1
    assert result.remaining == 49

def test_quota_check_denies_action_when_points_depleted():
    agent = create_test_agent(action_points=0)
    result = quota_manager.check_action_allowed(agent.id, "message")
    assert result.allowed == False
    assert result.reason == "action_points_depleted"

def test_action_point_refresh_respects_max_bank():
    agent = create_test_agent(action_points=450, quota={"per_hour": 100, "max_bank": 500})
    refreshed = action_point_engine.refresh(agent.id)
    assert agent.current_action_points == 500  # Capped at max_bank
```

### Integration Tests

```python
@pytest.mark.asyncio
async def test_conversation_respects_quota():
    agent = create_test_agent(action_points=2)
    conversation = create_test_conversation(agent_id=agent.id)
    
    # First message succeeds
    response1 = await send_message(conversation.id, "Hello 1")
    assert response1.status_code == 200
    
    # Second message succeeds
    response2 = await send_message(conversation.id, "Hello 2")
    assert response2.status_code == 200
    
    # Third message fails (quota exceeded)
    response3 = await send_message(conversation.id, "Hello 3")
    assert response3.status_code == 429
    assert "quota" in response3.json()["message"].lower()
```

### Load Tests

- Simulate 100 agents hitting quotas simultaneously
- Verify quota checks don't create database bottleneck
- Ensure alerts fire correctly under load

---

## Documentation Requirements

### User-Facing Docs

1. **Introduction to Action Points**
   - What they are, why they exist
   - How to check your quota
   - How to request increases

2. **Quota Configuration Guide**
   - How to set ecosystem quotas
   - How to override for specific agents
   - Mode selection recommendations

3. **Troubleshooting Guide**
   - "Why is my agent not responding?"
   - "How do I increase my quota?"
   - "What counts as an action?"

### Developer Docs

1. **API Reference** for `modules/resource_management`
2. **Integration Guide** for adding quota checks to new features
3. **Performance Tuning** for high-volume deployments

---

## Success Criteria

### Functional Requirements ✅

- [  ] Action points deducted correctly for all action types
- [  ] Quotas cascade properly (system → ecosystem → agent)
- [  ] User-initiated messages exempt from quotas
- [  ] Throttling activates when quota exceeded
- [  ] Alerts generated at warning/critical thresholds
- [  ] Admin dashboard shows real-time quota status

### Performance Requirements ✅

- [  ] Quota check latency < 5ms (p95)
- [  ] System handles 1000 quota checks/second
- [  ] Action point refresh completes within 1 minute
- [  ] No database deadlocks under load

### Business Requirements ✅

- [  ] Prevents runaway costs (95% reduction in uncontrolled spend)
- [  ] Maintains user experience (< 1% of legitimate actions blocked)
- [  ] Enables autonomous agent capabilities (scheduled tasks, public chat)
- [  ] Provides visibility into resource consumption

---

## Open Questions

1. **Should action points be transferable between agents in an ecosystem?**
   - Pro: Enables load balancing, resource sharing
   - Con: Complicates accounting, enables gaming

2. **How to handle multi-tenant scenarios where one ecosystem's agents affect another?**
   - Current: Each ecosystem isolated
   - Alternative: System-wide total quota pool

3. **Should we implement "burst credits" like AWS?**
   - Allow temporary exceeding of quota for bursty workloads
   - Requires more complex tracking

4. **Integration with billing system?**
   - Tie quotas to subscription tiers
   - Auto-upgrade prompts when quota hit frequently

---

## Conclusion

This design provides a **comprehensive, flexible, production-ready system** for managing agent resource consumption in LaborForge. Key strengths:

✅ **Multiple Control Mechanisms**: Action points, rate limits, cost budgets work together  
✅ **Cascading Configuration**: Flexibility at all levels (system, ecosystem, agent)  
✅ **Slack-Bot Inspired**: Proven patterns from production autonomous systems  
✅ **Graceful Degradation**: Throttling instead of hard failures  
✅ **Observable & Manageable**: Rich monitoring and admin controls  
✅ **Extensible**: Easy to add new action types or limit strategies  

**Recommended Next Steps:**
1. Review and approve this design spec
2. Create detailed implementation tickets
3. Start with Phase 1 (Foundation) implementation
4. Gather feedback from pilot ecosystems before full rollout

---

## Appendix: References

- **Slack API Rate Limits**: https://api.slack.com/docs/rate-limits
- **LangGraph Resource Management**: https://langchain-ai.github.io/langgraph/concepts/agentic_concepts/#preventing-infinite-loops
- **AWS Burst Credits**: https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/burstable-credits-baseline-concepts.html
- **LaborForge Cost Tracking**: `modules/cost_tracker.py`, `modules/pricing_manager.py`
- **LaborForge Scheduler**: `modules/scheduler.py`

---

**Document Version History:**
- v1.0.0 (2025-10-07): Initial design specification


