# Failure Threshold System Assessment

## Executive Summary

The LaborForge platform has a **foundational but incomplete** failure threshold and self-healing system. The architecture is sound, but critical gaps prevent it from being production-ready. This document maps the current state, identifies gaps, and provides a roadmap from deterministic code to agents-as-code self-healing.

---

## Current Architecture Overview

```
┌─────────────────────────────────────────────────────────────────────┐
│                         PLATFORM LEVEL                               │
│  ┌─────────────────┐  ┌─────────────────┐  ┌─────────────────┐     │
│  │ db_health       │  │ redis_health    │  │ celery_health   │     │
│  │ (NOT COLLECTED) │  │ (NOT COLLECTED) │  │ (NOT COLLECTED) │     │
│  └─────────────────┘  └─────────────────┘  └─────────────────┘     │
│                              ↓                                       │
│  ┌─────────────────────────────────────────────────────────────┐   │
│  │              ThresholdMonitorService                         │   │
│  │  - Runs every 5 min (IF SCHEDULED - currently NOT)          │   │
│  │  - Collects metrics via heuristic text parsing              │   │
│  │  - Evaluates against hardcoded thresholds                   │   │
│  └─────────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────────┘
                              ↓
┌─────────────────────────────────────────────────────────────────────┐
│                        ECOSYSTEM LEVEL                               │
│  Thresholds: agent_degradation_rate, overall_error_rate,            │
│              workflow_failure_rate, task_failure_rate,              │
│              llm_provider_health                                     │
│                                                                      │
│  ┌─────────────┐    ┌─────────────┐    ┌─────────────┐             │
│  │ laborforge  │    │  the-lofts  │    │    admin    │             │
│  │  DISABLED   │    │  DISABLED   │    │  DISABLED   │             │
│  │ (task_fail) │    │ (task_fail) │    │ (error_rate)│             │
│  └─────────────┘    └─────────────┘    └─────────────┘             │
└─────────────────────────────────────────────────────────────────────┘
                              ↓
┌─────────────────────────────────────────────────────────────────────┐
│                         AGENT LEVEL                                  │
│  Thresholds: error_rate, tool_failure_rate, llm_failure_rate,       │
│              consecutive_failures, response_timeout_rate            │
│                                                                      │
│  34 agents across ecosystems - cascade disabled when ecosystem      │
│  is disabled                                                         │
└─────────────────────────────────────────────────────────────────────┘
                              ↓
┌─────────────────────────────────────────────────────────────────────┐
│                     PROVIDER LEVEL (SEPARATE SYSTEM)                 │
│  ┌─────────────────────────────────────────────────────────────┐   │
│  │              ProviderHealthService                           │   │
│  │  - Circuit breaker pattern (CLOSED → OPEN → HALF_OPEN)      │   │
│  │  - Per-model tracking                                        │   │
│  │  - Provider-level escalation for auth/long-rate-limits      │   │
│  │  - 15-minute rolling window                                  │   │
│  └─────────────────────────────────────────────────────────────┘   │
│                                                                      │
│  ┌─────────────────────────────────────────────────────────────┐   │
│  │              ProviderRetryPolicy                             │   │
│  │  - Exponential backoff with jitter                          │   │
│  │  - Fallback candidate chains                                 │   │
│  │  - Error classification (rate_limit, auth, transient)       │   │
│  └─────────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────────┘
```

---

## Quality Assessment Matrix

### 1. Threshold Monitoring System

| Component | Implementation | Robustness | Self-Healing | Score |
|-----------|---------------|------------|--------------|-------|
| Threshold Configuration | ✅ Complete | ⚠️ Hardcoded | ❌ Static | 6/10 |
| Metric Collection | ⚠️ Partial | ❌ Heuristic | ❌ None | 3/10 |
| Evaluation Logic | ✅ Complete | ⚠️ No hysteresis | ⚠️ Auto-recovery | 6/10 |
| Action Execution | ✅ Complete | ✅ Cascading | ⚠️ Manual mostly | 7/10 |
| Scheduling | ❌ Not Active | N/A | N/A | 0/10 |
| **Overall** | | | | **4.4/10** |

### 2. Provider Health System

| Component | Implementation | Robustness | Self-Healing | Score |
|-----------|---------------|------------|--------------|-------|
| Circuit Breaker | ✅ Complete | ✅ 3-state | ✅ Auto-recovery | 9/10 |
| Retry Logic | ✅ Complete | ✅ Backoff | ✅ Fallback chains | 9/10 |
| Error Classification | ✅ Complete | ⚠️ Pattern-based | N/A | 7/10 |
| Provider Escalation | ⚠️ Partial | ⚠️ Auth/rate only | ⚠️ Auto-notices | 5/10 |
| Budget Enforcement | ❌ Not Active | N/A | N/A | 0/10 |
| Credit Tracking | ❌ Missing | N/A | N/A | 0/10 |
| **Overall** | | | | **5.0/10** |

### 3. UI Communication

| Component | Implementation | Robustness | Self-Healing | Score |
|-----------|---------------|------------|--------------|-------|
| Public Status Page | ✅ Complete | ✅ Cached | N/A | 8/10 |
| Admin Integrity | ✅ Complete | ✅ Detailed | N/A | 8/10 |
| LLM Health Panel | ✅ Complete | ✅ Real-time | ⚠️ Manual reset | 7/10 |
| Degradation Notices | ⚠️ Partial | ❌ Not integrated | ❌ None | 3/10 |
| User Notifications | ⚠️ Partial | ⚠️ Silent failures | ❌ None | 4/10 |
| **Overall** | | | | **6.0/10** |

---

## Critical Gaps Analysis

### Gap 1: Cascading Provider Failures Not Handled

**Problem:** When OpenRouter runs out of credits, ALL agents using that provider fail. The system detects individual agent failures but doesn't recognize the root cause.

**Current Behavior:**
```
OpenRouter credits exhausted
  → Agent A fails (error_rate increases)
  → Agent B fails (error_rate increases)
  → Agent C fails (error_rate increases)
  → Ecosystem hits threshold (overall_error_rate > 30%)
  → Ecosystem disabled
  → But OpenRouter is still configured as primary provider
  → When ecosystem re-enabled, same failures repeat
```

**Missing:**
- Provider-level credit/quota checking BEFORE calls
- Root cause attribution (provider vs agent issue)
- Automatic provider fallback at ecosystem level

### Gap 2: Threshold Monitoring Not Scheduled

**Problem:** The entire threshold evaluation system exists but never runs.

**Evidence:**
```python
# modules/celery_app.py - beat_schedule
# NO ENTRY for threshold evaluation

# modules/scheduler/__init__.py
# Task type "evaluate_degradation_thresholds" defined but no Task records created
```

**Impact:** Ecosystems were disabled by a one-time manual trigger at 02:14 UTC, not continuous monitoring.

### Gap 3: Heuristic Error Detection is Fragile

**Problem:** Error rates are computed by text pattern matching on message content.

```python
# modules/services/threshold_monitor_service.py
def _is_error_message(self, msg: Message) -> bool:
    patterns = ["error:", "exception:", "failed to", "i apologize",
                "unable to complete", "internal error"]
    return any(p in content.lower() for p in patterns)
```

**Issues:**
- False positives: "I apologize for any confusion" triggers error detection
- False negatives: Structured API errors not in message content missed
- Provider-specific errors not categorized

### Gap 4: Budget System Exists but Not Enforced

**Database Models Exist:**
- `AgentQuota` - action points, rate limits, cost budgets
- `EcosystemQuota` - default limits, validation settings

**But Never Checked:**
```python
# modules/conversations/graph_executor.py:516 (comment)
# TODO: Check quota before LLM call
# ProviderRestrictionService integration (commented out)
```

### Gap 5: No Correlation Between Failure Types

**Problem:** System treats each threshold independently, missing correlated failures.

**Example:**
- High `error_rate` + High `llm_failure_rate` + High `response_timeout_rate`
- All three point to the SAME root cause (provider issue)
- But system might disable agent for "error_rate" while the fix is provider fallback

### Gap 6: Recovery Oscillation Risk

**Problem:** No hysteresis in recovery logic.

```
Metric hovers around threshold:
  29% → recover
  31% → degrade
  29% → recover
  31% → degrade
  ...
```

**Missing:** Require sustained improvement (e.g., below recovery threshold for 5 minutes).

---

## Spectrum: Deterministic Code → Agents-as-Code

### Level 1: Deterministic Code (Current Foundation)

**What Exists:**
- Hardcoded threshold values in Python
- Pattern-matching error detection
- Rule-based circuit breakers
- Manual recovery triggers

**Characteristics:**
- Predictable but inflexible
- No learning or adaptation
- Requires code changes for tuning

### Level 2: Configuration-Driven (Partially Implemented)

**What Should Exist:**
- Thresholds in YAML/database (not hardcoded)
- Per-ecosystem threshold overrides
- Per-provider rate limit configuration
- Recovery mode settings per entity

**Current State:**
- Thresholds hardcoded in `degradation_thresholds.py`
- No ecosystem-level overrides
- Provider rate limits partially configurable via env vars

### Level 3: Self-Assessing (Gaps)

**What's Needed:**
- Historical baseline calculation (percentile-based thresholds)
- Anomaly detection vs absolute thresholds
- Root cause attribution (provider vs agent vs user input)
- Correlated failure detection

**Missing Entirely:**
- No baseline learning
- No anomaly detection
- No root cause analysis
- No correlation engine

### Level 4: Self-Healing (Partial)

**What Exists:**
- Auto-recovery when metrics improve (threshold system)
- Circuit breaker recovery probes (provider system)
- Fallback candidate chains (retry system)

**What's Missing:**
- Provider fallback at ecosystem level
- Automatic threshold adjustment
- Proactive degradation (predict failures)
- Self-tuning recovery timing

### Level 5: Agents-as-Code Self-Healing (Aspirational)

**Vision:**
- Admin Agent monitors degradation states
- Admin Agent can trigger recovery evaluations
- Admin Agent can adjust thresholds based on patterns
- Admin Agent can request provider changes
- Admin Agent reports to human admins with recommendations

**Current State:**
- Admin Agent has `run_threshold_evaluation` tool
- Admin Agent has `deactivate_notice` tool
- But no autonomous monitoring loop
- No threshold adjustment capability
- No provider management tools

---

## Roadmap: Current → Production-Ready Self-Healing

### Phase 1: Foundation Fixes (Immediate - 1-2 days)

**1.1 Enable Threshold Scheduling**
```python
# Add to modules/celery_app.py beat_schedule
"evaluate-degradation-thresholds": {
    "task": "modules.tasks.scheduled_tasks.run_threshold_evaluation",
    "schedule": crontab(minute="*/5"),
    "options": {"queue": "default"},
}
```

**1.2 Integrate Infrastructure Metrics**
- Connect `SystemIntegrityService` to threshold monitor
- Collect actual db_health, redis_health, celery_health

**1.3 Fix Scoping Bug in public.py**
- ✅ Already fixed (case import issue)

**1.4 Document Current Thresholds**
- Why 10% vs 15% vs 25%?
- Create operational runbook

### Phase 2: Provider Integration (1 week)

**2.1 Budget Enforcement**
- Activate quota checking before LLM calls
- Return clear error when budget exhausted
- Different error type for budget vs provider failure

**2.2 Provider-Level Failure Detection**
- Track failures by provider, not just agent
- Escalate to ecosystem when provider fails
- Automatic fallback provider selection

**2.3 Credit Awareness**
- Query provider credit balance (where API available)
- Proactive warning when credits low
- Automatic pause before exhaustion

### Phase 3: Intelligent Detection (2-3 weeks)

**3.1 Structured Error Tracking**
- Add error_type field to Message model
- Capture structured errors from LLM responses
- Remove heuristic text matching

**3.2 Root Cause Attribution**
```python
class FailureAttribution:
    root_cause: str  # "provider", "agent", "user_input", "infrastructure"
    confidence: float
    evidence: List[str]
    recommended_action: str
```

**3.3 Correlated Failure Detection**
- If 3+ agents fail with same error type → provider issue
- If all ecosystems degrade → platform issue
- If single agent fails → agent-specific issue

**3.4 Recovery Hysteresis**
- Require metric below threshold for N minutes
- Track recovery stability score
- Gradual re-enablement (start with reduced capacity)

### Phase 4: UI Integration (1-2 weeks)

**4.1 Degradation Banner System**
```typescript
// Show on all pages when degraded
<DegradationBanner
  scope="platform|ecosystem|agent"
  status="degraded|disabled|maintenance"
  message="Some agents are experiencing issues"
  eta="Recovery expected in ~5 minutes"
/>
```

**4.2 Public Status Integration**
- Add degradation states to /status endpoint
- Show which ecosystems/agents are affected
- Display recovery progress

**4.3 Admin Notifications**
- Real-time push notifications for CRITICAL events
- Email digest for WARNING events
- Webhook integration for external monitoring

### Phase 5: Agents-as-Code Self-Healing (2-4 weeks)

**5.1 Admin Agent Monitoring Loop**
```yaml
# New scheduled task for Admin Agent
- slug: health-monitor-loop
  agent: admin
  cadence:
    interval_minutes: 5
  prompt: |
    Check platform health and take appropriate actions:
    1. Run threshold evaluation
    2. Review any degraded entities
    3. Determine root cause
    4. Attempt recovery if safe
    5. Report findings
  tools:
    - run_threshold_evaluation
    - get_degradation_states
    - attempt_recovery
    - adjust_threshold
    - send_admin_notification
```

**5.2 New Admin Agent Tools**
```python
@mcp_tool()
async def get_degradation_states(scope: Optional[str] = None):
    """Get current degradation states for analysis."""

@mcp_tool()
async def attempt_recovery(scope: str, entity_id: int, reason: str):
    """Attempt to recover a degraded entity with explanation."""

@mcp_tool()
async def adjust_threshold(threshold_key: str, new_value: float, reason: str):
    """Temporarily adjust a threshold (requires approval for permanent)."""

@mcp_tool()
async def get_provider_health_summary():
    """Get provider health for root cause analysis."""

@mcp_tool()
async def switch_ecosystem_provider(ecosystem_id: int, new_provider: str):
    """Switch an ecosystem to a different LLM provider."""
```

**5.3 Cascading Config for Thresholds**
```yaml
# imports/system/degradation_thresholds.yaml
platform:
  db_health:
    warning: 1
    critical: 3
    recovery_mode: manual

ecosystems:
  default:
    task_failure_rate:
      warning: 0.15
      critical: 0.35
  laborforge:  # Override for specific ecosystem
    task_failure_rate:
      warning: 0.20  # More tolerant
      critical: 0.40
```

**5.4 Self-Tuning Thresholds**
- Track 7-day rolling percentiles
- Warning = 90th percentile
- Critical = 99th percentile
- Automatic adjustment with approval workflow

---

## Implementation Priority Matrix

| Item | Impact | Effort | Priority |
|------|--------|--------|----------|
| Enable threshold scheduling | HIGH | LOW | P0 |
| Fix infrastructure metrics | HIGH | MEDIUM | P0 |
| Budget enforcement | HIGH | MEDIUM | P1 |
| Provider failure detection | HIGH | MEDIUM | P1 |
| Structured error tracking | MEDIUM | HIGH | P2 |
| Root cause attribution | HIGH | HIGH | P2 |
| Degradation UI banners | MEDIUM | LOW | P2 |
| Recovery hysteresis | MEDIUM | LOW | P2 |
| Admin Agent monitoring | HIGH | HIGH | P3 |
| Self-tuning thresholds | MEDIUM | HIGH | P3 |

---

## Metrics for Success

**Phase 1 Complete When:**
- [ ] Threshold evaluation runs every 5 minutes
- [ ] Infrastructure metrics collected
- [ ] Operational runbook documented

**Phase 2 Complete When:**
- [ ] Budget exhaustion returns clear error (not generic failure)
- [ ] Provider failures attributed correctly
- [ ] Fallback providers activated automatically

**Phase 3 Complete When:**
- [ ] Error detection accuracy > 95%
- [ ] Root cause correctly identified > 90%
- [ ] No oscillating recovery (hysteresis working)

**Phase 4 Complete When:**
- [ ] Users see degradation status on affected pages
- [ ] Admins notified within 60 seconds of CRITICAL events
- [ ] External monitoring receives webhooks

**Phase 5 Complete When:**
- [ ] Admin Agent successfully recovers degraded entities
- [ ] Admin Agent correctly identifies root causes
- [ ] Human intervention only needed for MANUAL recovery mode
- [ ] Thresholds self-adjust based on historical patterns

---

## Appendix: Current Threshold Values

### Agent Thresholds
| Metric | Warning | Critical | Window |
|--------|---------|----------|--------|
| error_rate | 10% | 25% | 60 min |
| tool_failure_rate | 20% | 50% | 60 min |
| llm_failure_rate | 15% | 40% | 60 min |
| consecutive_failures | 3 | 5 | 30 min |
| response_timeout_rate | 10% | 30% | 60 min |

### Ecosystem Thresholds
| Metric | Warning | Critical | Window |
|--------|---------|----------|--------|
| agent_degradation_rate | 25% | 50% | 60 min |
| overall_error_rate | 15% | 30% | 60 min |
| workflow_failure_rate | 20% | 40% | 60 min |
| task_failure_rate | 15% | 35% | 60 min |
| llm_provider_health | 0.7 | 0.5 | 60 min |

### Platform Thresholds
| Metric | Warning | Critical | Window |
|--------|---------|----------|--------|
| db_health | 1 | 3 | 5 min |
| redis_health | 1 | 3 | 5 min |
| celery_health | 1 | 3 | 5 min |
| ecosystem_degradation_rate | 25% | 50% | 60 min |
| integrity_check_failures | 1 | 3 | 30 min |
| api_error_rate | 5% | 15% | 60 min |

---

## Conclusion

The LaborForge failure threshold system has a **solid architectural foundation** but is currently **non-functional in production** due to:

1. **Not scheduled** - threshold evaluation never runs
2. **Missing metrics** - infrastructure health not collected
3. **No provider integration** - credit exhaustion causes cascading failures
4. **Heuristic detection** - error rates unreliable

The path to a robust, self-healing system requires:

1. **Immediate**: Enable scheduling, integrate infrastructure metrics
2. **Short-term**: Provider-aware failure handling, budget enforcement
3. **Medium-term**: Intelligent detection, root cause analysis
4. **Long-term**: Agents-as-code autonomous monitoring and recovery

Current overall system score: **4.5/10**
Target production-ready score: **8.0/10**
