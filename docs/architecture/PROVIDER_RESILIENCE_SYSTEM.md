# Provider Resilience System

## Overview

A self-healing system that detects provider failures, automatically falls back to alternatives, and uses system agents to diagnose and remediate issues. When system agents can't fix problems (because they're also affected), the system escalates through restrictions.

## Design Principles

1. **Quantified Reliability**: Track success/failure rates per provider with thresholds
2. **Cascading Fallback**: Agent Model → Ecosystem Default → System Default → Restrict
3. **Agent-Driven Remediation**: System agents diagnose and fix provider issues
4. **Graceful Degradation**: Automatic restrictions when resilience fails

---

## Architecture

### Layer 1: Provider Health Tracking

**New Table: `provider_health_metrics`**
```
- id: int (PK)
- provider: str (openai, anthropic, etc.)
- model: str (nullable - for model-specific tracking)
- ecosystem_id: int (nullable - for ecosystem-specific issues)
- window_start: datetime
- window_minutes: int (default 15)
- total_calls: int
- successful_calls: int
- failed_calls: int
- rate_limited_calls: int
- avg_latency_ms: float
- p95_latency_ms: float
- total_tokens: int
- total_cost: decimal
- created_at: datetime
```

**New Table: `provider_circuit_breaker`**
```
- id: int (PK)
- provider: str
- model: str (nullable)
- ecosystem_id: int (nullable)
- state: enum (closed, open, half_open)
- failure_count: int
- failure_threshold: int (default 5)
- last_failure_at: datetime
- opened_at: datetime (nullable)
- recovery_probe_at: datetime (nullable)
- half_open_successes: int
- created_at: datetime
- updated_at: datetime
```

**Health Service** (`modules/services/provider_health_service.py`):
```python
class ProviderHealthService:
    def record_call(provider, model, ecosystem_id, success, latency_ms, tokens, cost, error_type=None)
    def get_health_score(provider, model=None, ecosystem_id=None) -> float  # 0.0-1.0
    def get_error_rate(provider, window_minutes=15) -> float
    def is_rate_limited(provider, model=None) -> tuple[bool, int]  # (limited, retry_after_s)
    def get_circuit_state(provider, model=None, ecosystem_id=None) -> CircuitState
    def trip_circuit(provider, model=None, ecosystem_id=None, reason=str)
    def probe_circuit(provider, model=None, ecosystem_id=None) -> bool  # Returns if probe succeeded
```

### Layer 2: Fallback Resolution

**Enhanced Model Resolver** - Extend existing `ModelResolver`:

```python
class ResilientModelResolver:
    """Returns prioritized list of models to try, not just one."""

    def resolve_with_fallbacks(
        agent: Agent,
        ecosystem_id: int,
        capability: str = "text_generation"
    ) -> list[ModelCandidate]:
        """
        Returns priority-ordered list:
        1. Agent's configured model (if healthy)
        2. Ecosystem default model for capability
        3. Admin ecosystem default model
        4. Provider's default model
        5. Alternative providers with same capability

        Filters out:
        - Providers with open circuit breakers
        - Providers currently rate limited
        - Providers with health score < threshold
        """
        candidates = []

        # Primary: Agent's model
        if agent.model and self._is_healthy(agent.provider, agent.model):
            candidates.append(ModelCandidate(
                provider=agent.provider,
                model=agent.model,
                priority=0,
                source="agent"
            ))

        # Fallback 1: Ecosystem default
        eco_default = self._get_ecosystem_default(ecosystem_id, capability)
        if eco_default and self._is_healthy(eco_default.provider, eco_default.model):
            candidates.append(ModelCandidate(
                provider=eco_default.provider,
                model=eco_default.model,
                priority=1,
                source="ecosystem_default"
            ))

        # Fallback 2: Admin ecosystem default
        admin_default = self._get_ecosystem_default(ADMIN_ECOSYSTEM_ID, capability)
        if admin_default and self._is_healthy(admin_default.provider, admin_default.model):
            candidates.append(ModelCandidate(
                provider=admin_default.provider,
                model=admin_default.model,
                priority=2,
                source="admin_default"
            ))

        # Fallback 3: Any healthy provider
        for provider in self._get_alternative_providers(capability):
            if self._is_healthy(provider.name, provider.default_model):
                candidates.append(ModelCandidate(
                    provider=provider.name,
                    model=provider.default_model,
                    priority=3,
                    source="alternative"
                ))

        return candidates
```

**Ecosystem Default Models** - Add to cascading config schema:

```yaml
# imports/system/default_config.yaml
model_defaults:
  text_generation:
    primary:
      provider: openrouter
      model: anthropic/claude-3.5-sonnet
    fallbacks:
      - provider: openai
        model: gpt-4o
      - provider: anthropic
        model: claude-3-haiku-20240307

  vision:
    primary:
      provider: openai
      model: gpt-4o
    fallbacks:
      - provider: anthropic
        model: claude-3.5-sonnet
```

### Layer 3: Retry with Exponential Backoff

**Retry Wrapper** (`modules/providers/retry.py`):

```python
class ProviderRetryPolicy:
    """Implements retry with exponential backoff and jitter."""

    def __init__(
        self,
        max_retries: int = 3,
        base_delay_s: float = 1.0,
        max_delay_s: float = 60.0,
        exponential_base: float = 2.0,
        jitter: float = 0.1
    ):
        pass

    async def execute_with_retry(
        self,
        func: Callable,
        provider: str,
        model: str,
        fallback_candidates: list[ModelCandidate]
    ) -> tuple[Any, ModelCandidate]:
        """
        1. Try primary with retries
        2. On persistent failure, try fallbacks in order
        3. Record metrics for each attempt
        4. Return result and which candidate succeeded
        """
        for candidate in [primary] + fallback_candidates:
            for attempt in range(self.max_retries):
                try:
                    result = await func(candidate.provider, candidate.model)
                    health_service.record_call(
                        provider=candidate.provider,
                        model=candidate.model,
                        success=True,
                        ...
                    )
                    return result, candidate

                except LLMRateLimitedError as e:
                    delay = e.retry_after_s or self._calculate_delay(attempt)
                    health_service.record_call(success=False, error_type="rate_limited")
                    await asyncio.sleep(delay)

                except LLMTransientError as e:
                    health_service.record_call(success=False, error_type="transient")
                    delay = self._calculate_delay(attempt)
                    await asyncio.sleep(delay)

                except LLMAuthenticationError:
                    # Non-retryable - skip to next candidate
                    health_service.record_call(success=False, error_type="auth")
                    health_service.trip_circuit(candidate.provider, reason="auth_failure")
                    break

        raise AllProvidersFailedError(attempted=candidates)
```

### Layer 4: System Agent Remediation

**Admin Agent Tools** - Add to MCP admin server:

```python
@mcp.tool()
async def diagnose_provider_health(provider: str = None) -> dict:
    """
    Diagnose provider health issues.
    Returns health scores, error rates, circuit states for all/specific providers.
    """

@mcp.tool()
async def get_provider_incidents(hours: int = 24) -> list:
    """
    Get recent provider incidents (circuit trips, rate limits, outages).
    """

@mcp.tool()
async def switch_ecosystem_provider(
    ecosystem_id: int,
    capability: str,
    new_provider: str,
    new_model: str,
    reason: str
) -> dict:
    """
    Switch an ecosystem's default provider for a capability.
    Used when system agents detect persistent provider issues.
    """

@mcp.tool()
async def disable_provider_temporarily(
    provider: str,
    duration_minutes: int,
    reason: str
) -> dict:
    """
    Temporarily disable a provider platform-wide.
    Forces all agents to use fallbacks.
    """

@mcp.tool()
async def probe_provider(provider: str, model: str = None) -> dict:
    """
    Send a test request to check if provider is responding.
    Used for recovery probing.
    """
```

**System Health Workflow** - Scheduled job:

```yaml
# imports/system/workflows/provider-health-check.yaml
name: Provider Health Monitor
trigger:
  type: schedule
  cron: "*/5 * * * *"  # Every 5 minutes

nodes:
  - id: check_health
    type: function_call
    config:
      function: provider_health_service.get_all_health_scores

  - id: detect_issues
    type: conditional
    config:
      condition: "{{check_health.any_unhealthy}}"

  - id: diagnose_with_admin
    type: agent_call
    config:
      agent_slug: admin-agent
      message: |
        Provider health issues detected:
        {{check_health.unhealthy_providers | json}}

        Please diagnose and take appropriate action:
        1. If rate limited, check if we're overusing
        2. If auth error, check credentials
        3. If transient, probe to see if recovered
        4. If persistent, switch affected ecosystems to fallback

  - id: escalate_if_system_affected
    type: conditional
    config:
      condition: "{{diagnose_with_admin.failed}}"
      # Admin agent couldn't complete - it's affected too

  - id: emergency_fallback
    type: function_call
    config:
      function: provider_health_service.emergency_fallback_all
      # Force all to use most reliable provider
```

### Layer 5: Automatic Restrictions

**Restriction Triggers** (`modules/services/provider_restriction_service.py`):

```python
class ProviderRestrictionService:
    """
    Automatic restrictions when resilience system can't self-heal.
    """

    THRESHOLDS = {
        "circuit_open_duration_minutes": 30,  # Circuit open > 30 min = restrict
        "consecutive_fallback_failures": 3,   # 3 fallback chains failed = restrict
        "system_agent_failures": 2,           # Admin agent failed twice = escalate
    }

    async def evaluate_restrictions(self):
        """Called by health monitor workflow."""

        # Check for prolonged circuit breaker states
        for circuit in self._get_open_circuits():
            if circuit.open_duration > self.THRESHOLDS["circuit_open_duration_minutes"]:
                await self._restrict_provider(circuit.provider)

        # Check for ecosystem-level failures
        for ecosystem in self._get_ecosystems_with_failures():
            if ecosystem.consecutive_fallback_failures >= self.THRESHOLDS["consecutive_fallback_failures"]:
                await self._restrict_ecosystem_agents(ecosystem.id)

        # Check for system-level failures
        if self._system_agents_failing():
            await self._escalate_to_human()

    async def _restrict_provider(self, provider: str):
        """Mark provider as restricted - excluded from all resolution."""
        # Create ProviderOutage record
        # Notify admins
        # Log to system logs

    async def _restrict_ecosystem_agents(self, ecosystem_id: int):
        """
        Pause autonomous agents in ecosystem when all providers failing.
        Uses existing Conversation.execution_paused functionality.
        """
        for conversation in self._get_active_conversations(ecosystem_id):
            conversation.execution_paused = True
            conversation.execution_paused_reason = "Provider resilience: all fallbacks exhausted"

    async def _escalate_to_human(self):
        """
        When system agents can't fix issues (they're affected too).
        - Send urgent notification
        - Create high-priority task
        - Log critical system event
        """
        # Email/Slack notification to admins
        # Create visible alert in dashboard
        # Log CRITICAL level entry
```

---

## Integration Points

### 1. Conversation Execution (`graph_executor.py`)

```python
# In execute_turn():
resolver = ResilientModelResolver(db, health_service)
candidates = resolver.resolve_with_fallbacks(agent, ecosystem_id)

retry_policy = ProviderRetryPolicy()
try:
    response, used_candidate = await retry_policy.execute_with_retry(
        func=self._call_llm,
        provider=agent.provider,
        model=agent.model,
        fallback_candidates=candidates
    )

    # Log if fallback was used
    if used_candidate.source != "agent":
        logger.info(f"Used fallback {used_candidate.source}: {used_candidate.provider}/{used_candidate.model}")

except AllProvidersFailedError:
    # All fallbacks exhausted
    conversation.consecutive_errors += 1
    if conversation.consecutive_errors >= 3:
        restriction_service.evaluate_restrictions()
    raise
```

### 2. Integrity Check Integration

Add to `system_integrity_service.py`:

```python
def _check_provider_health(self) -> List[CheckResult]:
    """Check provider health as part of integrity checks."""
    results = []

    health_service = ProviderHealthService(self.db)

    for provider in get_configured_providers():
        health = health_service.get_health_score(provider)
        circuit = health_service.get_circuit_state(provider)

        if circuit.state == "open":
            results.append(CheckResult(
                check_key=f"provider.{provider}.circuit",
                status="fail",
                message=f"Provider {provider} circuit breaker is OPEN",
                recommendations=["Check provider status page", "Review recent errors"]
            ))
        elif health < 0.9:
            results.append(CheckResult(
                check_key=f"provider.{provider}.health",
                status="warn",
                message=f"Provider {provider} health score: {health:.1%}",
                recommendations=["Monitor for degradation", "Consider fallback activation"]
            ))

    return results
```

### 3. Dashboard Integration

Add provider health panel to monitoring dashboard:
- Real-time health scores per provider
- Circuit breaker states with manual override
- Recent incidents timeline
- Fallback activation history

---

## Implementation Phases

### Phase 1: Health Tracking (Foundation)
1. Create `provider_health_metrics` table + migration
2. Create `provider_circuit_breaker` table + migration
3. Implement `ProviderHealthService`
4. Add call recording to existing provider calls
5. Add health checks to integrity service

### Phase 2: Fallback Resolution
1. Extend `ModelResolver` to `ResilientModelResolver`
2. Add ecosystem default model config schema
3. Seed default fallback configurations
4. Implement `ProviderRetryPolicy`

### Phase 3: Integration
1. Integrate retry policy into `graph_executor.py`
2. Add fallback logging and metrics
3. Update conversation error handling

### Phase 4: System Agent Tools
1. Add diagnostic tools to Admin MCP server
2. Create provider health monitor workflow
3. Implement automated remediation actions

### Phase 5: Restrictions & Escalation
1. Implement `ProviderRestrictionService`
2. Add escalation notifications
3. Dashboard alerts and manual overrides

---

## Configuration

```yaml
# config/provider_resilience.yaml
health_tracking:
  window_minutes: 15
  retention_days: 30

circuit_breaker:
  failure_threshold: 5
  recovery_timeout_minutes: 5
  half_open_max_calls: 3

retry:
  max_retries: 3
  base_delay_seconds: 1.0
  max_delay_seconds: 60.0
  exponential_base: 2.0
  jitter_factor: 0.1

thresholds:
  health_score_warning: 0.9
  health_score_critical: 0.7
  rate_limit_backoff_multiplier: 1.5

restrictions:
  circuit_open_duration_minutes: 30
  consecutive_fallback_failures: 3
  system_agent_failure_escalation: 2

notifications:
  provider_degraded: true
  circuit_opened: true
  all_fallbacks_failed: true
  system_escalation: true
```

---

## Metrics & Observability

**Key Metrics to Track:**
- `provider_health_score` (gauge, per provider)
- `provider_calls_total` (counter, by provider/model/status)
- `provider_latency_seconds` (histogram, by provider)
- `circuit_breaker_state` (gauge, per provider: 0=closed, 1=half-open, 2=open)
- `fallback_activations_total` (counter, by source)
- `restriction_events_total` (counter, by type)

**Alerts:**
- Provider health < 70% for > 5 minutes
- Circuit breaker open for > 15 minutes
- All fallbacks exhausted for any ecosystem
- System agent remediation failed

---

## Summary

This system creates a self-healing resilience layer:

1. **Detect** → Health metrics and circuit breakers quantify reliability
2. **Respond** → Automatic fallback to ecosystem/system defaults
3. **Remediate** → System agents diagnose and fix issues
4. **Escalate** → When agents can't fix (affected too), restrict and notify humans

The key insight is using **agents as code** for remediation - the Admin Agent has tools to switch providers, probe health, and take corrective action. Only when the agents themselves are affected (broader outage) does the system restrict functionality and escalate to humans.
