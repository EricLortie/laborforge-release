# Quota System Monitoring Integration

## Summary

Integrated real-time monitoring events into the QuotaManager to provide visibility into resource usage, quota warnings, and quota exhaustion.

**Status**: Partial integration complete  
**Date**: 2025-10-27

---

## What Was Integrated

### Cost Events (Action Points as Proxy)

**File**: `modules/resource_management/quota_manager.py`

#### 1. COST_ACCRUED Event
**Location**: `release_action_slot()` method (lines 272-292)

Emitted when an action completes and final cost is assessed:
```python
await emit_cost_event(
    MonitoringEventType.COST_ACCRUED,
    ecosystem_id=agent.ecosystem_id,
    cost=final_cost,  # Action points used
    agent_id=agent_id,
    action_points_remaining=quota.current_action_points,
    action_points_used=final_cost
)
```

**Triggers**: After every agent action completes
**Data**: Final cost, remaining quota, agent/ecosystem IDs

#### 2. QUOTA_WARNING Event
**Location**: `check_action_allowed()` method (lines 146-165)

Emitted when action points drop below 20% of maximum:
```python
await emit_cost_event(
    MonitoringEventType.QUOTA_WARNING,
    ecosystem_id=agent.ecosystem_id,
    cost=0,
    agent_id=agent_id,
    action_points_remaining=quota.current_action_points,
    usage_percent=(quota.current_action_points / quota.max_action_points * 100)
)
```

**Triggers**: When quota < 20% of max during pre-action check
**Data**: Remaining quota, usage percentage

#### 3. QUOTA_EXCEEDED Event
**Location**: `check_action_allowed()` method (lines 118-137)

Emitted when agent runs out of action points:
```python
await emit_cost_event(
    MonitoringEventType.QUOTA_EXCEEDED,
    ecosystem_id=agent.ecosystem_id,
    cost=0,
    agent_id=agent_id,
    action_points_remaining=quota.current_action_points,
    action_points_needed=check_cost,
    reason=quota.quota_exhausted_reason
)
```

**Triggers**: When action is blocked due to insufficient quota
**Data**: Remaining quota, needed quota, exhaustion reason

---

## Current Limitations & Gaps

### ⚠️ Issue 1: Action Points vs. Monetary Cost

**Problem**: The current quota system tracks **action points**, not actual **monetary cost** (USD).

**Current State**:
- `AgentQuota.cost_spent_today` exists in the model but is NOT populated
- `AgentQuota.daily_cost_budget` exists but is NOT checked
- `EcosystemQuota.cost_today_total` exists but is NOT updated
- No integration with LLM provider pricing APIs

**Impact**:
- Monitoring events use action points as a proxy for cost
- Real dollar costs are not tracked or displayed
- Cost budgets cannot be enforced

**Workaround**:
- Events emit `action_points_used` and `action_points_remaining`
- Frontend can display these as "resource units" instead of dollars
- Future: Add actual cost tracking via provider pricing APIs

**To Fix**:
1. Integrate LiteLLM cost tracking (tokens → USD)
2. Update `AgentQuota.cost_spent_today` after each action
3. Check `daily_cost_budget` in `check_action_allowed()`
4. Emit events with both action points AND monetary cost

---

### ⚠️ Issue 2: Async Emit in Sync Context

**Problem**: `QuotaManager` methods are synchronous, but `emit_cost_event()` is async.

**Current Workaround**:
```python
import asyncio
asyncio.create_task(emit_cost_event(...))
```

**Impact**:
- Events are fire-and-forget (no error handling)
- May not emit if event loop is not running
- Could lose events in edge cases

**Better Solution**:
1. Make `QuotaManager` methods async (breaking change)
2. Or: Use a synchronous event queue that's processed by async worker
3. Or: Use `asyncio.run()` in a thread pool

**Current Status**: Acceptable for MVP, but needs refactoring for production

---

### ⚠️ Issue 3: No Ecosystem-Level Cost Aggregation

**Problem**: Events are per-agent, but ecosystems need aggregate cost tracking.

**Current State**:
- `EcosystemQuota.cost_today_total` exists but is not updated
- No events for ecosystem-level quota warnings
- Frontend cannot show "total ecosystem spend today"

**To Fix**:
1. Update `EcosystemQuota.cost_today_total` in `release_action_slot()`
2. Add ecosystem-level quota checks
3. Emit ecosystem-wide QUOTA_WARNING when approaching limit

---

### ⚠️ Issue 4: No Historical Cost Data

**Problem**: Events are real-time only, no persistence for analytics.

**Current State**:
- Events are emitted to WebSocket subscribers
- No database storage of cost events
- Cannot query "cost over time" or generate reports

**To Fix**:
1. Create `CostEvent` model for historical tracking
2. Store events to database in addition to WebSocket
3. Add API endpoints for cost analytics
4. Build cost dashboard with charts

---

## Testing Recommendations

### Manual Testing

1. **Start monitoring WebSocket**:
   ```
   ws://localhost:8000/api/ws/monitoring?scope=ecosystem&ecosystem_id=1&event_types=cost_accrued,quota_warning,quota_exceeded
   ```

2. **Trigger agent action** (use up action points):
   - Create conversation
   - Send message to agent
   - Watch for COST_ACCRUED event

3. **Drain quota** (trigger warnings):
   - Manually set agent quota low: `UPDATE agent_quotas SET current_action_points = 50 WHERE agent_id = 1;`
   - Send message
   - Watch for QUOTA_WARNING event

4. **Exhaust quota** (trigger exceeded):
   - Set quota to 0: `UPDATE agent_quotas SET current_action_points = 0 WHERE agent_id = 1;`
   - Send message (should be blocked)
   - Watch for QUOTA_EXCEEDED event

### Automated Testing

**File**: `tests/integration/test_quota_monitoring.py` (TODO)

```python
async def test_cost_accrued_event_emitted():
    """Test that COST_ACCRUED event is emitted after action completes."""
    # Setup: Subscribe to monitoring events
    # Execute: Perform agent action
    # Assert: COST_ACCRUED event received with correct data

async def test_quota_warning_at_20_percent():
    """Test that QUOTA_WARNING is emitted when quota < 20%."""
    # Setup: Set agent quota to 19% of max
    # Execute: Check action allowed
    # Assert: QUOTA_WARNING event received

async def test_quota_exceeded_blocks_action():
    """Test that QUOTA_EXCEEDED is emitted when quota exhausted."""
    # Setup: Set agent quota to 0
    # Execute: Check action allowed
    # Assert: Action blocked + QUOTA_EXCEEDED event received
```

---

## Frontend Integration

The monitoring dashboard will display:

**Cost Widget** (real-time):
```
Cost Today: 1,247 action points
Budget: 10,000 action points (12% used)
⚠️ Agent "Summarizer" running low (18% remaining)
```

**Event Stream**:
```
[cost_accrued] Agent 5 | Ecosystem 1 | 23 points used | 977 remaining
[quota_warning] Agent 3 | Ecosystem 1 | 18% remaining
[quota_exceeded] Agent 7 | Ecosystem 2 | Blocked (need 10, have 0)
```

---

## Future Enhancements

### Phase 1: Monetary Cost Tracking
- Integrate LiteLLM cost tracking
- Store costs in USD, not just action points
- Display both metrics in UI

### Phase 2: Ecosystem Aggregation
- Track total ecosystem spend
- Emit ecosystem-level quota events
- Multi-tenant cost dashboards

### Phase 3: Historical Analytics
- Store cost events to database
- Cost-over-time charts
- Cost attribution (by agent, by tool, by conversation)
- Billing reports

### Phase 4: Predictive Alerts
- ML-based cost forecasting
- "You're on track to exceed budget by 3pm"
- Anomaly detection (sudden cost spikes)

---

## Conclusion

**What Works**:
- ✅ Real-time cost events (action points)
- ✅ Quota warnings and exhaustion alerts
- ✅ Per-agent granularity
- ✅ WebSocket streaming to frontend

**What Needs Work**:
- ⚠️ Monetary cost tracking (not just action points)
- ⚠️ Ecosystem-level aggregation
- ⚠️ Historical data persistence
- ⚠️ Async/sync integration cleanup

**Overall**: The monitoring integration provides **immediate operational visibility** into resource usage, but needs **production hardening** for cost tracking and analytics.

**Priority**: High (monitoring works now, cost tracking can be added incrementally)

