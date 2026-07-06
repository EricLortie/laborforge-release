# Week 2 Operational Improvements

**Date**: 2026-02-16
**Status**: IN PROGRESS
**Predecessor**: Week 1 (credential rotation, rate limiting unification, budget analytics, tracing consolidation)

---

## Overview

Week 2 continues hardening the operational infrastructure established in Week 1. Focus areas are security enforcement, observability gaps, and budget controls.

---

## Category 1: Security & Credential Management

### 1.1 Credential Expiration Enforcement & Graceful Degradation
- **Status**: ✅ IMPLEMENTED
- **Description**: Week 1 added rotation alerts but no enforcement to block API calls using expired credentials
- **Solution**:
  - Added `CredentialExpiredError` exception class
  - Added `expires_at` and `is_expired` fields to `ProviderCredentials`
  - Added `_check_secret_expiration()` helper to detect expired vs missing credentials
  - Modified `get_provider_credentials()` to populate expiration fields
  - Added expiration checks in `factory.py` at all credential retrieval points
- **Files**:
  - `modules/services/credential_service.py` (lines 87-107, 286-310, 349-378)
  - `modules/providers/factory.py` (lines 17, 26-27, 53-54, 170, 177-178)
- **Acceptance**: Expired credentials return clear error, not silent failure ✓

### 1.2 Credential Rollback on Rotation Failure
- **Status**: ✅ IMPLEMENTED
- **Description**: Rotation can fail; need automatic rollback to previous version
- **Solution**:
  - Added `rollback_rotation()` method to restore backup key to main key
  - Added `has_backup_available()` to check if rollback is possible
  - Added `get_backup_info()` to retrieve backup metadata
  - Added `_send_rollback_notification()` for diagnostic alerts
  - Modified `rotate_credential()` with `auto_rollback_on_failure=True` parameter
  - Tracks `key_written` flag to detect mid-rotation failures
  - Auto-restores old key if error occurs after new key is written
  - Creates critical alert if both rotation and rollback fail
  - Added `rollback_credential` Celery task for async rollback execution
- **Files**:
  - `modules/services/credential_rotation_service.py` (lines 703-780, rotate_credential updated)
  - `modules/tasks/credential_rotation_tasks.py` (rollback_credential task)
- **Acceptance**: Failed rotation restores previous credential state ✓

### 1.3 OAuth Token Rotation Monitoring
- **Status**: ✅ IMPLEMENTED
- **Description**: OAuth tokens for external tools lack rotation/age monitoring
- **Solution**:
  - Enhanced `check_oauth_expiration` task with DiagnosticAlertService integration
  - Added token age tracking for tokens without refresh capability (warning at 30+ days)
  - Alerts now persisted to database (not just in-memory MCPAlert)
  - Added `GET /api/mcp/oauth/rotation-summary` endpoint for unified view
  - Returns same structure as credential rotation summary for consistency
  - Includes expiration estimation from token metadata or last_refresh fallback
- **Files**:
  - `modules/tasks/mcp_monitoring_tasks.py` (check_oauth_expiration enhanced)
  - `modules/api/mcp_oauth.py` (rotation-summary endpoint added)
- **Acceptance**: OAuth tokens tracked with expiration alerts like API keys ✓

---

## Category 2: Rate Limiting & Traffic Control

### 2.1 Adaptive Rate Limiting Based on Provider Health
- **Status**: ✅ IMPLEMENTED
- **Description**: Rate limits are static; should adjust when provider circuit breaker is open/degraded
- **Solution**:
  - Added `provider_health` and `effective_limit_multiplier` fields to `RateLimitResult`
  - Added `HEALTH_RATE_MULTIPLIERS` config: healthy=1.0, degraded=0.5, unhealthy=0.0
  - Added `_get_provider_health()` method to check circuit breaker state (5s cache TTL)
  - Modified `check_rate_limit()` to apply health-based limit adjustments
  - Modified `acquire_slot()` to block unhealthy providers and apply health multipliers
  - Updated `get_status()` to include health info and effective limits per provider
  - When provider is unhealthy (circuit open): blocks all requests
  - When provider is degraded (circuit half_open): reduces limits to 50%
- **Files**:
  - `modules/providers/llm_rate_limiter.py` (lines 166-176, 201-256, 655-777, 783-891, 945-985)
  - `tests/unit/providers/test_llm_rate_limiter.py` (TestHealthAwareRateLimiting class)
- **Acceptance**: Rate limits reduce when provider is unhealthy ✓

### 2.2 Per-Ecosystem Fair Queuing
- **Status**: ✅ IMPLEMENTED
- **Description**: No fairness when global limits hit; larger ecosystems can starve smaller ones
- **Solution**:
  - Added `FAIR_QUEUE_ENABLED`, `FAIR_QUEUE_MIN_SLOTS_PER_ECOSYSTEM`, `FAIR_QUEUE_MAX_ECOSYSTEM_SHARE` constants
  - Added `_get_ecosystem_concurrent_count()` to track per-ecosystem usage
  - Added `_get_active_ecosystems()` to find ecosystems with recent activity
  - Added `_calculate_ecosystem_fair_share()` for weighted fair share calculation
  - Added `_check_ecosystem_fair_share()` for enforcement check
  - Updated Lua script in `_atomic_acquire_concurrent_slot()` to include ecosystem tracking
  - Fair queuing activates when global concurrent > 50% capacity
  - Each ecosystem limited to max 50% of global slots (configurable)
  - Minimum 1 slot guaranteed per ecosystem even under pressure
  - Updated `acquire_slot()` and `release_slot()` with ecosystem_id parameter
- **Files**:
  - `modules/providers/llm_rate_limiter.py` (lines 77-87, 590-643, 644-760, 790-850)
- **Acceptance**: Fair distribution across ecosystems at global limit ✓

### 2.3 Consolidate Rate Limiters into Unified Interface
- **Status**: ⏸️ DEFERRED
- **Description**: LLMRateLimiter, ExternalServiceRateLimiter, auth RateLimiter have similar logic
- **Assessment**: Auth rate limiter is only 58 lines with simple sliding window logic.
  LLM rate limiter has complex features (health awareness, fair queuing, concurrent tracking).
  MCP rate limiter is purpose-specific. Consolidation would add complexity without significant
  benefit since each serves different use cases with different requirements.
- **Files**:
  - `modules/providers/llm_rate_limiter.py`
  - `modules/auth/rate_limiter.py`
- **Acceptance**: Single base class, reduced code duplication
- **Decision**: Defer - minimal duplication, high complexity cost

---

## Category 3: Observability, Metrics & Tracing

### 3.1 Celery Task Instrumentation for Distributed Tracing
- **Status**: ❌ FALSE POSITIVE
- **Description**: Background tasks not traced; visibility gap in monitoring
- **Resolution**: Already implemented in `modules/tasks/base.py` lines 126-142. `TracedTask.before_start()` calls `create_span()` which delegates to OpenTelemetry after Week 1 changes.
- **Files**:
  - `modules/telemetry/instrumentation.py` (line 119 TODO - stale comment)
  - `modules/tasks/base.py` (actual implementation)
- **Acceptance**: Celery tasks appear in Jaeger traces ✓

### 3.2 Per-Request Cost Attribution Metrics
- **Status**: ✅ IMPLEMENTED
- **Description**: Cost tracking is ecosystem-level; can't drill down by request/agent/user
- **Solution**:
  - Added `GET /api/cost-analytics/by-user` - Cost breakdown by user (derived through conversation)
  - Added `GET /api/cost-analytics/by-conversation` - Top conversations by cost with agent/user/min_cost filters
  - Added `GET /api/cost-analytics/conversation/{id}` - Detailed cost for specific conversation with model breakdown
  - Added DTOs: `UserCost`, `CostByUserResponse`, `ConversationCost`, `CostByConversationResponse`, `ConversationCostDetail`
  - Includes unified cost records attribution breakdown by modality
- **Files**:
  - `modules/api/cost_analytics.py` (lines 1014-1380)
- **Acceptance**: Cost breakdown by request, agent, user available ✓

### 3.3 Circuit Breaker State Change Events
- **Status**: ✅ IMPLEMENTED
- **Description**: Provider health state changes not emitted as metrics/events
- **Solution**:
  - Added `CIRCUIT_BREAKER_STATE` Gauge metric (0=closed, 1=half_open, 2=open)
  - Added `CIRCUIT_BREAKER_TRANSITIONS` Counter for state transitions
  - Added `CIRCUIT_BREAKER_TRIPS` Counter with normalized reason categories
  - Added `record_circuit_breaker_state()` helper function
  - Integrated metrics at all state transition points in provider_health_service.py
- **Files**:
  - `modules/observability/metrics.py` (lines 15-28, 150-193)
  - `modules/services/provider_health_service.py` (lines 47, 489-494, 573-578, 584-590, 755-761, 1268-1273, 1333-1339)
- **Acceptance**: State transitions visible in Prometheus/logs ✓

---

## Category 4: Cross-Tenant Isolation & Data Integrity

### 4.1 Quota Recovery for Degraded Ecosystems
- **Status**: ✅ IMPLEMENTED
- **Description**: Disabled ecosystems hold onto rate limit slots
- **Solution**:
  - Added `release_ecosystem_slots()` method to LLMRateLimiter
  - Added `is_ecosystem_disabled()` method with 30s cache to check ecosystem status
  - Updated `_disable_entity()` in DegradationActionService to call quota recovery
  - When ecosystem is disabled, all its rate limit slots are released atomically
  - `acquire_slot()` now checks if ecosystem is disabled and rejects requests
  - Uses Lua script for atomic slot release in Redis
  - Logs quota recovery actions for visibility
- **Files**:
  - `modules/providers/llm_rate_limiter.py` (release_ecosystem_slots, is_ecosystem_disabled, acquire_slot)
  - `modules/services/degradation_action_service.py` (_disable_entity)
- **Acceptance**: Degraded ecosystem resources released ✓

### 4.2 Foreign Key Constraints Validation
- **Status**: ⏸️ DEFERRED
- **Description**: Multi-tenant isolation is application-level only; no DB constraints
- **Assessment**: Adding DB-level constraints requires careful migration planning.
  Current application-level isolation is working. This should be done as a
  dedicated schema improvement sprint with proper testing for data integrity.
- **Files**:
  - `modules/models.py`
  - `alembic/versions/`
- **Acceptance**: DB-level constraints prevent cross-tenant data assignment
- **Decision**: Defer to dedicated schema improvement sprint

### 4.3 Audit Trail for Cross-Ecosystem Operations
- **Status**: ✅ IMPLEMENTED
- **Description**: No visibility into cascading config or credential propagation
- **Solution**:
  - Created `CrossEcosystemAuditService` for centralized audit logging
  - Added `log_config_cascade()` for tracking config inheritance
  - Added `log_credential_access()` for tracking cross-ecosystem credential use
  - Added `log_setting_propagation()` for tracking admin changes affecting multiple ecosystems
  - Uses existing `SettingsChangeLog` model for persistence
  - Integrated audit logging into `UnifiedCredentialService.get_provider_credentials()`
  - Added `GET /internal/admin/audit/cross-ecosystem` endpoint for retrieving audit log
  - Sensitive values automatically redacted in audit entries
- **Files**:
  - `modules/services/cross_ecosystem_audit_service.py` (new)
  - `modules/services/credential_service.py` (get_provider_credentials enhanced)
  - `modules/api/internal_admin.py` (audit endpoint added)
- **Acceptance**: Audit log for cross-ecosystem modifications ✓

---

## Category 5: Budget & Cost Enforcement

### 5.1 Predictive Budget Alerts (Spend Velocity)
- **Status**: ✅ IMPLEMENTED
- **Description**: Alerts are reactive (at 80%); should predict overages early
- **Solution**:
  - Added `BudgetForecast` dataclass for forecast data
  - Added `get_budget_forecast()` method to calculate spend velocity
  - Added `check_predictive_alerts()` for proactive warnings (4hr daily, 7day monthly)
  - Added `_send_predictive_alert()` for diagnostic alerts
  - Added `GET /api/budget-analytics/forecast` endpoint
  - Uses historical `EcosystemBudgetPeriod` data for confidence scoring
- **Files**:
  - `modules/services/budget_enforcement_service.py` (lines 70-96, 454-620)
  - `modules/api/budget_analytics.py` (lines 463-508)
- **Acceptance**: Forecast endpoint predicts daily/monthly overage ✓

### 5.2 Per-Agent Token Budget Enforcement
- **Status**: ✅ IMPLEMENTED
- **Description**: Budget enforcement is ecosystem-level only; no per-agent limits
- **Solution**:
  - Leveraged existing `AgentQuota.cost_budget_enabled/daily_cost_budget/monthly_cost_budget` fields
  - Added `check_agent_budget_allowed()` for pre-call validation
  - Added `record_agent_cost()` for cost tracking
  - Added `set_agent_budget_limits()` for configuration
  - Added `get_agent_budget_status()` for status retrieval
  - Integrated with `UnifiedCostService.record_usage()` to track agent costs
  - Added API endpoints: `GET/PUT /api/budget-analytics/agent/{id}/*`
- **Files**:
  - `modules/services/budget_enforcement_service.py` (lines 693-895)
  - `modules/services/unified_cost_service.py` (lines 181-200)
  - `modules/api/budget_analytics.py` (lines 480-520, 545-600)
- **Acceptance**: Agents can have individual budgets ✓

### 5.3 Cost-Weighted Request Prioritization
- **Status**: ⏸️ DEFERRED
- **Description**: Rate limiting is request-count based, not cost-aware
- **Assessment**: Implementing cost-weighted slots requires:
  1. Estimating cost before acquiring (without exact token counts)
  2. Modifying Lua scripts to increment/decrement by variable weights
  3. Tracking weights per request for proper release
  4. Having pricing data available at rate-limit time (performance concern)

  The existing budget enforcement system (5.1, 5.2) achieves similar goals at a higher
  level by blocking requests when budgets are exceeded. The health-aware rate limiting (2.1)
  and fair queuing (2.2) provide complementary protection against cost overruns.
- **Files**:
  - `modules/mcp/rate_limiter.py`
  - `modules/providers/llm_rate_limiter.py`
- **Acceptance**: Expensive requests consume more "slots"
- **Decision**: Defer - existing budget enforcement provides cost control at higher level

---

## Category 6: Testing & Compliance

### 6.1 Cascading Config Integration Tests
- **Status**: ✅ IMPLEMENTED
- **Description**: Cascading config lacks integration tests for multi-tenant scenarios
- **Solution**:
  - Created `tests/integration/test_cascading_config.py` with comprehensive tests
  - Tests ecosystem-specific settings override admin settings
  - Tests admin settings cascade to ecosystems without overrides
  - Tests multi-tenant isolation (one ecosystem's config doesn't affect another)
  - Tests hardcoded defaults used when nothing else is configured
  - Tests credential cascade auditing integration
- **Files**:
  - `tests/integration/test_cascading_config.py` (new)
  - `modules/cascading_config.py`
- **Acceptance**: Integration tests verify isolation guarantees ✓

### 6.2 Rate Limiter Fairness Load Tests
- **Status**: ✅ IMPLEMENTED
- **Description**: No load tests verifying fairness under concurrent pressure
- **Solution**:
  - Created `tests/performance/test_rate_limiter_fairness.py`
  - Tests fair share prevents starvation across ecosystems
  - Tests concurrent ecosystem fairness under load
  - Tests minimum slots guaranteed per ecosystem
  - Tests health-aware rate limiting behavior
  - Tests slot acquisition latency and throughput
  - Tests quota recovery when ecosystems are disabled
- **Files**:
  - `tests/performance/test_rate_limiter_fairness.py` (new)
- **Acceptance**: Load tests simulate multi-ecosystem contention ✓

### 6.3 Security Boundary Regression Suite
- **Status**: ✅ IMPLEMENTED
- **Description**: Need automated checks for missing ecosystem_id filters
- **Solution**:
  - Created `tests/security/test_multi_tenancy_isolation.py`
  - Static analysis tests scan API files for queries missing ecosystem_id filters
  - Tests verify ecosystem dependency injection patterns in routers
  - Runtime isolation tests verify cross-ecosystem data is not accessible
  - Tests API endpoint isolation with ecosystem header enforcement
  - Tests audit trail for cross-ecosystem operations
- **Files**:
  - `tests/security/test_multi_tenancy_isolation.py` (new)
- **Acceptance**: Pre-commit or CI catches multi-tenancy violations ✓

---

## Implementation Order (Priority)

1. **Celery task tracing** - Major visibility gap
2. **Credential expiration enforcement** - Prevents silent failures
3. **Predictive budget alerts** - Proactive cost control
4. **Circuit breaker metrics** - Quick win, low risk
5. **Per-agent budget enforcement** - Enables tiering
6. **Adaptive rate limiting** - Improves efficiency
7. **Testing items** - Ongoing

---

## Validation Checklist

Before implementing each item:
- [ ] Confirm gap exists (not already implemented elsewhere)
- [ ] Check for existing code that can be extended (avoid duplication)
- [ ] Identify integration points with Week 1 work
- [ ] Verify no conflicting implementations

---

## Completed Items

| Item | Date | Notes |
|------|------|-------|
| 3.1 Celery Task Tracing | 2026-02-16 | FALSE POSITIVE - already works via base.py |
| 1.1 Credential Expiration | 2026-02-16 | Added CredentialExpiredError, expiration tracking |
| 3.3 Circuit Breaker Metrics | 2026-02-16 | Added Prometheus metrics for state transitions |
| 5.1 Predictive Budget Alerts | 2026-02-16 | Added velocity-based forecast endpoint |
| 5.2 Per-Agent Budget | 2026-02-16 | Integrated AgentQuota cost tracking with budget service |
| 2.1 Adaptive Rate Limiting | 2026-02-16 | Health-aware limits with circuit breaker integration |
| 3.2 Per-Request Cost Attribution | 2026-02-16 | Added by-user, by-conversation, conversation detail endpoints |
| 1.2 Credential Rollback | 2026-02-16 | Auto-rollback on failure + rollback_credential Celery task |
| 1.3 OAuth Token Monitoring | 2026-02-16 | DiagnosticAlert integration + rotation-summary endpoint |
| 2.2 Per-Ecosystem Fair Queuing | 2026-02-16 | Ecosystem-aware fair share in LLM rate limiter |
| 4.1 Quota Recovery | 2026-02-16 | Slot release on ecosystem disable + disabled check in acquire |
| 4.3 Cross-Ecosystem Audit | 2026-02-16 | CrossEcosystemAuditService + credential access logging |
| 6.1 Cascading Config Tests | 2026-02-16 | Multi-tenant integration tests for config isolation |
| 6.2 Rate Limiter Load Tests | 2026-02-16 | Fairness and throughput tests for LLM rate limiter |
| 6.3 Security Regression Suite | 2026-02-16 | Static analysis + runtime tests for tenant isolation |
| 2.3 Rate Limiter Consolidation | 2026-02-16 | DEFERRED - minimal duplication, high complexity cost |
| 4.2 Foreign Key Constraints | 2026-02-16 | DEFERRED - requires dedicated schema improvement sprint |
| 5.3 Cost-Weighted Prioritization | 2026-02-16 | DEFERRED - existing budget enforcement provides cost control |

