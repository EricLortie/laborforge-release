# Agent Resource Management

**Status**: Implemented, with ongoing tuning  
**Priority**: High  
**Target Release**: v1.2.0

---

## Overview

The Agent Resource Management System provides **comprehensive controls to prevent runaway agent execution and manage costs** while enabling powerful autonomous capabilities. Think of it as a "smart energy system" for agents - they have resources (action points) that regenerate over time, with multiple safety mechanisms working together to ensure responsible AI behavior.

## Current Docs

For the current implementation shape, start here:

- `BATCH_LOAD_AND_AUTONOMY_CONTROLS.md` - runtime load-state, capability hints, autonomy shaping, quota profiles
- `../architecture/PLAN_GRACEFUL_DEGRADATION.md` - degradation ladder, admin-to-platform escalation, provider-budget handling
- `CONCURRENCY_CONTROL.md` - concurrency and quota enforcement details
- `SEEDING_READINESS.md` - resource management behavior during seeding/reset flows
- `RESOURCE_MANAGEMENT_INTEGRATION.md` - workflow/tool integration patterns

Note: parts of this README describe the original design direction and are broader than the current implementation snapshot. Use `BATCH_LOAD_AND_AUTONOMY_CONTROLS.md` together with `PLAN_GRACEFUL_DEGRADATION.md` as the most up-to-date description of load-state, provider-budget, and platform-agent degradation behavior.

---

## The Problem

Without resource management, agents can:
- ❌ Execute indefinitely in conversation loops
- ❌ Create unlimited scheduled tasks
- ❌ Consume unbounded API costs
- ❌ Overwhelm system resources
- ❌ Monopolize public channels

**Real-world example**: An agent in a multi-agent conversation gets stuck in a loop with another agent, generating 1000s of messages and $100s in API costs within minutes.

---

## The Solution

### Three Pillars of Control

```
┌─────────────────────────────────────────────────────────────┐
│                    RESOURCE MANAGEMENT                       │
└─────────────────────────────────────────────────────────────┘
                              │
                    ┌─────────┴─────────┐
                    │                   │
            ┌───────▼───────┐   ┌───────▼────────┐
            │ Action Points │   │  Rate Limiting  │
            │  (Primary)    │   │   (Secondary)   │
            └───────┬───────┘   └───────┬─────────┘
                    │                   │
                    └─────────┬─────────┘
                              │
                      ┌───────▼────────┐
                      │  Cost Budgets   │
                      │   (Financial)   │
                      └─────────────────┘
```

### 1. **Action Points** (Primary Resource)

Every agent-initiated activity costs "action points":
- Sending a message: **1 point**
- Calling a tool: **2 points**
- Running scheduled task: **5 points**
- Public chat message: **3 points**

**Key Features:**
- **Regenerates hourly** (e.g., 100 points/hour)
- **Banking allowed** (unused points carry over, up to max)
- **User messages exempt** (users always get responses)

### 2. **Rate Limiting** (Burst Protection)

Time-based limits prevent spam:
- Messages per minute (e.g., 10/min)
- Messages per hour (e.g., 100/hour)
- Scheduled tasks per day (e.g., 20/day)

### 3. **Cost Budgets** (Financial Safety)

Hard financial limits:
- Tokens per hour/day
- Dollar amount per day/month
- Integrates with existing `cost_tracker.py`

---

## Operational Modes

Choose the right balance for your use case:

### 🛠️ **Development Mode**
**Goal**: Testing without restrictions
- **Action Points**: 1000/hour, max bank 5000
- **Rate Limits**: 60/min, 1000/hour
- **Cost Budget**: $10/day
- **Best For**: Local development, testing new agents

### 🎯 **Production Controlled** (Recommended)
**Goal**: Safe autonomous operation
- **Action Points**: 100/hour, max bank 500
- **Rate Limits**: 10/min, 100/hour
- **Cost Budget**: $1/day per agent
- **Best For**: Production deployments, most users

### 🚀 **Production Unrestricted**
**Goal**: Maximum capability (explicit opt-in)
- **Action Points**: Unlimited
- **Rate Limits**: Provider limits only
- **Cost Budget**: Monitoring only
- **Best For**: Power users, high-budget deployments

---

## Architecture Overview

### Database Schema

**3 New Tables:**
1. `resource_quotas` - Configuration (ecosystem/agent quotas)
2. `resource_consumption` - Usage tracking (time windows)
3. `resource_alerts` - Monitoring (warnings, violations)

**Extended Tables:**
```sql
-- Agents get resource tracking fields
agents.current_action_points
agents.last_action_point_refresh
agents.is_throttled

-- Messages track their cost
messages.action_points_cost
messages.bypassed_quota  -- True for user-initiated

-- Tasks track their cost
tasks.action_points_cost
```

### Code Modules

```
modules/resource_management/
├── quota_manager.py           # Core quota logic
├── consumption_tracker.py     # Usage tracking
├── action_point_engine.py     # Regeneration engine
├── throttle_controller.py     # Rate limiting
├── alert_manager.py           # Alerts & notifications
└── cost_calculator.py         # Integration with pricing
```

---

## Integration Points

### ✅ **Conversation API**

Every agent message checked before sending:
```python
# Check quota
action_result = quota_manager.check_action_allowed(agent_id, "message")

if not action_result.allowed:
    return 429  # Rate limited

# Send message
...

# Consume action points
quota_manager.consume_action_points(agent_id, "message", cost=1)
```

### ✅ **LangGraph Executor**

Multi-agent orchestrations check all participants:
```python
# Before agent turn
for agent in participants:
    if not quota_manager.check_action_allowed(agent.id, "workflow_node"):
        skip_agent(agent)  # Gracefully exclude from turn
```

### ✅ **Scheduled Tasks**

Tasks paused when quota exceeded:
```python
# Before task execution
if not quota_manager.check_action_allowed(agent_id, "scheduled_task"):
    task.status = "paused"
    task.paused_reason = "quota_exceeded"
```

### ✅ **Tool Execution**

Tool calls checked individually:
```python
# Before tool call
if not quota_manager.check_action_allowed(agent_id, "tool_call"):
    return {"error": "quota_exceeded"}
```

### 🆕 **Public Chat Participation**

New feature enabled by resource management:
```python
# Agent listens to public channels (like Slack bot)
@public_chat_listener.on_message
async def handle_message(channel_id, message):
    if should_agent_respond(agent, message):
        if quota_manager.check_action_allowed(agent.id, "public_chat_message"):
            await agent.respond(channel_id, message)
```

---

## Cascading Configuration

Configuration flows from system → ecosystem → agent:

**System Default** (`config/settings.yaml`):
```yaml
resource_management:
  default_mode: "production_controlled"
  action_costs:
    message: 1
    tool_call: 2
```

**Ecosystem Override**:
```yaml
ecosystems:
  2:  # My Production Ecosystem
    resource_management:
      action_points_per_hour: 200  # Override: double the points
      cost_budget_per_day: 5.00
```

**Agent Override** (UI/API):
```python
# Set specific agent to unrestricted mode
agent.resource_quota.mode = "production_unrestricted"
```

---

## User Experience

### 1. **Transparent Feedback**

When agent approaches quota:
```
⚠️ Agent has used 85% of its hourly action points.
   Remaining: 15 points (~15 messages)
   Refreshes in: 12 minutes
   [Learn More]
```

### 2. **Graceful Degradation**

Agent doesn't stop abruptly:
- First: Warning messages
- Then: Queue messages (execute when quota refills)
- Last resort: "Agent temporarily unavailable"

### 3. **Admin Dashboard**

**Real-time monitoring:**
- 📊 Action point balances (gauge widgets)
- 📈 Usage charts (last 24 hours)
- 🚨 Active alerts (warning/critical)
- 🏆 Top consumers (leaderboard)
- 💰 Cost projection (estimated monthly)

---

## Key Features

### ✨ **Action Point Banking**

Unused points carry over:
```
Hour 1: Earn 100, use 30 → Bank: 70
Hour 2: Earn 100, use 20 → Bank: 150
Hour 3: Earn 100, use 0  → Bank: 250
Hour 4: Earn 100, use 0  → Bank: 350
Hour 5: Earn 100, use 0  → Bank: 450
Hour 6: Earn 100, use 0  → Bank: 500 (max reached)
```

**Max bank prevents infinite accumulation** (e.g., 5x hourly rate).

### 🎯 **Smart Exemptions**

**User-initiated conversations are exempt:**
- User starts conversation: Agent always responds
- User sends message: No action points consumed
- Agent initiates: Action points consumed

**Rationale**: Users expect immediate, unlimited responses.

### 🔄 **Background Regeneration**

Action points regenerate automatically:
- **Every hour**: Add `action_points_per_hour`
- **Up to max**: Capped at `action_points_max_bank`
- **Continuous**: Even while agent inactive

### 🚨 **Multi-Level Alerts**

**Warning (80% used):**
```
Agent "ResearchBot" has used 80% of daily quota
Action: Send notification
```

**Critical (95% used):**
```
Agent "ResearchBot" has used 95% of daily quota
Action: Alert admin, prepare for throttle
```

**Exceeded:**
```
Agent "ResearchBot" quota exceeded
Action: Throttle, queue actions, send alert
```

---

## Special Scenarios

### 1. **Emergency Override**

Admin can refill action points immediately:
```
Emergency Situation → [Refill Action Points]
↓
Agent receives 500 points instantly
↓
Audit log entry created
↓
Ecosystem admins notified
```

### 2. **Multi-Agent Orchestration**

When one agent hits quota in group chat:
```
Orchestrator: "ResearchBot quota exceeded, excluding from next turn"
↓
Continue with remaining agents
↓
Notify user: "Some agents temporarily unavailable"
```

### 3. **Scheduled Task Backpressure**

When agent creates too many tasks:
```
Task Queue (20 pending) → Quota hit
↓
Oldest tasks auto-expire
↓
Priority tasks remain
↓
Agent notified of task consolidation
```

---

## Implementation Roadmap

### Phase 1: Foundation (Weeks 1-2)
- [  ] Database schema
- [  ] Core `QuotaManager` logic
- [  ] Configuration system
- [  ] Monitoring-only mode (log, don't enforce)

### Phase 2: Soft Enforcement (Weeks 3-4)
- [  ] Enable in development ecosystems
- [  ] Conversation API integration
- [  ] Admin dashboard
- [  ] Baseline usage data

### Phase 3: Production Rollout (Weeks 5-6)
- [  ] Enable in production ecosystems
- [  ] Scheduled task integration
- [  ] Alert system
- [  ] User training materials

### Phase 4: Advanced Features (Weeks 7+)
- [  ] Public chat participation
- [  ] Advanced throttling strategies
- [  ] Predictive analytics
- [  ] Auto-scaling quotas

---

## Documentation

- **[DESIGN_SPEC.md](./DESIGN_SPEC.md)** - Complete technical specification (70+ pages)
- **API Reference** - Coming with Phase 2
- **Admin Guide** - Coming with Phase 3
- **User Guide** - Coming with Phase 3

---

## References

- Slack API Rate Limits (inspiration)
- LangGraph preventing infinite loops
- AWS burst credits model
- LaborForge cost tracking (`modules/cost_tracker.py`)

---

## FAQs

**Q: Will this slow down my agents?**  
A: Quota checks add < 5ms latency (cached). Negligible impact on response time.

**Q: What if I need more quota for a specific agent?**  
A: Override quota at agent level or switch to "production_unrestricted" mode.

**Q: Are user messages affected?**  
A: No. User-initiated messages are always exempt from quotas.

**Q: How do I monitor usage?**  
A: Admin dashboard shows real-time usage, alerts, and projections.

**Q: Can agents share action points?**  
A: Not in v1. Future enhancement under consideration.

**Q: What happens during a quota violation?**  
A: Agent is throttled (delayed), not completely blocked. Actions queued for when quota refills.

---

## Get Involved

This feature is in **design phase**. Feedback welcome!

- Review [DESIGN_SPEC.md](./DESIGN_SPEC.md)
- Comment on implementation approach
- Suggest use cases we haven't considered
- Vote on priority of advanced features

---

**Status**: ⏳ Awaiting approval for implementation  
**Next Step**: Review design spec, create implementation tickets


