# Phase 0 — Comms Plumbing

**Status**: PARTIAL — infrastructure shipped 2026-04-25; existing-channel refactor deferred (see [Status note](#status-2026-04-25))
**Effort**: ~7 days
**Blocks**: All subsequent phases
**Owner**: TBD
**Parent**: [`EXTERNAL_COMMS_ROADMAP.md`](EXTERNAL_COMMS_ROADMAP.md)
**Architecture reference**: [`EXTERNAL_COMMS_ARCHITECTURE.md`](EXTERNAL_COMMS_ARCHITECTURE.md)

## Status (2026-04-25)

**Shipped:**
- `modules/comms/reliability/` — `DeadLetterQueue`, `ProviderCircuitBreaker`, `SendRateAnomalyDetector`. Redis-first with in-memory fallback (mirrors the LLM-guard pattern).
- `modules/comms/routing/` — `BaseProviderRouter` + `PrimaryFallbackRouter`, `PurposeRoutedRouter`, `FanOutRouter`, plus typed `TenantCommsPreferences` parser for `ecosystem.settings.comms_preferences`.
- `modules/comms/validation/` — `ProviderValidator` running the 4-step validation against a structural `ValidatableProvider` Protocol; `ProviderHealthStatus` dataclass.
- `modules/providers/provider_call_guardrails.py` — channel-aware shim atop `llm_guardrails.py`. `call_kind in {"messaging","voice_call","social_post","push","fax"}` plus per-channel hard message-size ceilings, per-channel rolling rate counters, and new typed exceptions (`MessageSizeExceeded`, `MessagingCostExceeded`, `VoiceCallCostExceeded`, `SocialPostRateExceeded`). Existing LLM call sites are unchanged — they keep using `check_llm_request`.
- `MonitoringEventType.COMMS_*` — nine new event types added to `modules/monitoring/event_bus.py`.
- ORM models — `CommsDeadLetter`, `CommsProviderInstance` in `modules/_models_core.py`, exported from `modules.models`.
- Alembic migration — `alembic/versions/c0mms1plumbing_add_comms_dlq_and_provider_instances.py`. **Reviewer: verify `down_revision` against `alembic heads` on dev before running upgrade.**
- `modules/tasks/comms_tasks.py` — `drain_comms_dlq` (5min) and `comms_health_check_all` (hourly), wired into `beat_schedule` and queue routing in `modules/celery_app.py`. Uses a per-channel handler registry (`register_retry_handler`, `register_health_check_handler`) so Phase 1+ providers plug in without editing the orchestrator.
- Tests:
  - `tests/unit/comms/test_circuit_breaker.py` — closed→open→half_open→closed transitions, window expiry, per-tenant/channel/provider isolation.
  - `tests/unit/comms/test_anomaly_detector.py` — baseline calculation, action ladder (allow/warn/block), per-channel/agent isolation.
  - `tests/unit/comms/test_routing.py` — config parser shape errors + each routing pattern + breaker filtering + override behavior.
  - `tests/unit/comms/test_validation.py` — all 4 steps, every failure path, degraded-but-not-down handling.
  - `tests/unit/comms/test_provider_call_guardrails.py` — message-size ceiling, per-call cost, rolling rate per-channel + cross-channel.
  - `tests/integration/comms/test_dead_letter.py` — Postgres-backed DLQ lifecycle (enqueue → claim → resolve / reschedule / exhaust).

**DoD #4 update (2026-04-25, post-initial-commit):**
- `modules/comms/instrumented_send.py` shipped — async + sync wrapper that adds breaker / DLQ / anomaly behavior around any send call without changing the underlying channel's routing.
- Email path (`modules/services/email_service.py:send_email` + `send_from_agent_binding`) wired through the wrapper.
- Chat path (`modules/services/communication_service.py:send_message`) wired through the sync wrapper, per-chunk idempotency keys.
- SMS path (`modules/api/internal_communication.py` `send-sms` endpoint) wired through the wrapper, idempotency key from `phone_msg.id`.
- Behavior preserved for all three channels — return shapes (`EmailResult`, `CommunicationSendResult`, `SendSmsResponse`) unchanged. Open breaker → non-success result with a clear "circuit breaker is open" message; transient/rate-limit failures → DLQ row created.

**Deferred (intentionally — needs a test run on `main`, not a worktree, per `feedback_worktree_testing.md`):**
- DoD #6: literal rename of `llm_guardrails.py` → `provider_call_guardrails.py`. Took the lower-risk path of adding `provider_call_guardrails.py` as a new module that wraps and extends `llm_guardrails.py`. Existing call sites (`litellm_unified.py`, `mcp_servers/diagnostics/server.py`, `tests/unit/providers/test_llm_guardrails.py`) keep working without changes; new comms code uses the generalized API. A future cleanup pass can do the rename when the LLM call sites are touched anyway.

**Production-hardening debt:** see [`EXTERNAL_COMMS_PRODUCTION_HARDENING.md`](EXTERNAL_COMMS_PRODUCTION_HARDENING.md) — the Phase 0 work optimized for shape correctness and end-to-end coverage over operational hardening. P0 items (compliance enforcement, event-bus emit reliability, multi-worker breaker drift) must be addressed before any external customer launch.

**Not yet wired (out of Phase 0 scope; lands when first channel uses the new infra):**
- Per-channel `register_retry_handler` calls — Phase 1 providers register theirs.
- `MonitoringEventType.COMMS_*` emit calls in router/breaker/anomaly — currently emitted only at the orchestration layer (DLQ permanent failure). Per-event emit during routing/send happens in Phase 1's call sites.



## TL;DR

Build the cross-cutting infrastructure every comms channel will use: dead-letter queue, circuit breakers, multi-provider routing, send-rate anomaly detection, and a provider validation framework. Don't build any new channels in this phase. Reuse existing systems wherever possible.

## Why first

Phases 1-5 each ship 2-5 new providers. If we don't build the reliability and routing infra first, every phase reinvents it badly per channel. Phase 0 buys leverage: each subsequent provider is shorter to ship and operates to a known safety bar.

## Goals

1. **Multi-provider routing**: a provider router per channel that supports primary+fallback, purpose-routed, and fan-out patterns. (See [Architecture §4](EXTERNAL_COMMS_ARCHITECTURE.md#4-multi-provider-routing-model).)
2. **Dead-letter queue**: failed sends across any channel land in a per-tenant DLQ table with retry semantics.
3. **Circuit breakers per provider**: trip on N failures in M minutes, route to fallback, reset after cooldown + health-check.
4. **Send-rate anomaly detection**: same shape as the LLM rolling-rate guard. Per-tenant per-channel rolling window.
5. **Provider validation framework**: every provider runs through a generic 4-step validator (secrets → auth → capability ping → webhook registration) before it goes `enabled: true`.
6. **Cost-guard generalization**: extend `modules/providers/llm_guardrails.py` to be channel-aware (`call_kind="messaging"` etc.), so per-tenant budgets cover all comms, not just LLM.

## Non-goals

- No new channels (Phase 1+).
- No protocol-level changes to existing channels (email/SMS/voice/calendar/Slack).
- No new monitoring system. Use `modules.monitoring.event_bus.MonitoringEventBus`.
- No new pricing system. Extend `modules.pricing_manager`.

## Definition of Done

| # | Item | How to verify |
|---|---|---|
| 1 | `modules/comms/reliability/` package exists with DLQ, circuit breaker, anomaly detection | `from modules.comms.reliability import DeadLetterQueue, ProviderCircuitBreaker, SendRateAnomalyDetector` works |
| 2 | `modules/comms/routing/` has a generic `ProviderRouter` with three patterns (primary+fallback, purpose-routed, fan-out) | Unit tests for each pattern, plus a mixed-pattern case |
| 3 | `modules/comms/validation/` has `ProviderValidator` running the 4-step validation | Unit tests for healthy/degraded/unreachable/misconfigured cases |
| 4 | Existing email + SMS + Slack providers refactored to use the new router (without behavior changes) | Existing smoke tests still pass; new DLQ table populated when an injected error is forced |
| 5 | `comms_dead_letter` table created via Alembic migration; migrated cleanly on existing dev DB | `alembic upgrade head` succeeds; table queries work |
| 6 | `provider_call_guardrails.py` (renamed from `llm_guardrails.py`) supports `call_kind="messaging" \| "voice_call" \| "social_post" \| "push" \| "fax"` in addition to `"llm"` | Existing `test_llm_guardrails.py` passes with the rename; new test file covers messaging-call shape |
| 7 | Cost guard emit `MonitoringEventType.QUOTA_EXCEEDED` event includes `data.call_kind` | Subscriber test verifies the event shape |
| 8 | Documentation in this file marked `Status: DONE` with a date and a one-line summary of what shipped | This doc updated |

A provider failure path test: force email Sendgrid send to fail → DLQ row created → retry job picks it up → sends via Postmark fallback → DLQ row marked resolved → success metric recorded → MonitoringEvent emitted. End-to-end, no hands.

## Deliverables

### 1. Reliability package — `modules/comms/reliability/`

```
modules/comms/reliability/
  __init__.py
  dead_letter.py
  circuit_breaker.py
  anomaly_detector.py
```

#### Dead Letter Queue

DB table:

```sql
CREATE TABLE comms_dead_letter (
    id BIGSERIAL PRIMARY KEY,
    ecosystem_id INTEGER NOT NULL REFERENCES ecosystems(id) ON DELETE CASCADE,
    channel VARCHAR(32) NOT NULL,                 -- 'email' | 'sms' | 'whatsapp' | etc.
    provider_name VARCHAR(64) NOT NULL,           -- 'sendgrid' | 'twilio_whatsapp' | etc.
    idempotency_key VARCHAR(128) NOT NULL,
    payload JSONB NOT NULL,                       -- the original send args
    last_error TEXT,
    error_kind VARCHAR(32),                       -- 'transient' | 'permanent' | 'rate_limit'
    retry_count INTEGER NOT NULL DEFAULT 0,
    max_retries INTEGER NOT NULL DEFAULT 5,
    next_retry_at TIMESTAMPTZ,
    state VARCHAR(16) NOT NULL DEFAULT 'pending', -- 'pending' | 'retrying' | 'permanently_failed' | 'resolved'
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_retry_at TIMESTAMPTZ,
    resolved_at TIMESTAMPTZ,
    UNIQUE (ecosystem_id, channel, provider_name, idempotency_key)
);

CREATE INDEX idx_comms_dlq_pending ON comms_dead_letter (next_retry_at) WHERE state = 'pending';
CREATE INDEX idx_comms_dlq_tenant ON comms_dead_letter (ecosystem_id, channel);
```

API:

```python
class DeadLetterQueue:
    def enqueue(
        self,
        *,
        ecosystem_id: int,
        channel: str,
        provider_name: str,
        idempotency_key: str,
        payload: dict,
        error: str,
        error_kind: Literal["transient", "permanent", "rate_limit"],
    ) -> None: ...

    def claim_due(self, limit: int = 50) -> List[DLQEntry]:
        """Pick up to N pending entries whose next_retry_at <= now."""

    def mark_retrying(self, entry_id: int) -> None: ...
    def mark_resolved(self, entry_id: int) -> None: ...
    def mark_permanently_failed(self, entry_id: int, reason: str) -> None: ...
```

Drain task: `modules/tasks/comms_tasks.py::drain_comms_dlq` runs every 5 minutes via Celery beat. For each due entry, attempts the send via the same provider; on retry exhaustion, marks `permanently_failed` and emits `COMMS_PERMANENT_FAILURE` MonitoringEvent.

#### Circuit Breaker

Reuses the existing `degradation_states` table. Don't make a new one.

```python
class ProviderCircuitBreaker:
    """Per (tenant, channel, provider) circuit breaker.

    States: closed | open | half_open
    Trip threshold: configurable per provider via YAML, default 10 failures / 5 min.
    Cooldown: configurable, default 5 min.
    Reset condition: half_open + 1 successful call.
    """

    def is_open(self, *, ecosystem_id: int, channel: str, provider_name: str) -> bool: ...
    def record_failure(self, *, ecosystem_id: int, channel: str, provider_name: str, error: str) -> None: ...
    def record_success(self, *, ecosystem_id: int, channel: str, provider_name: str) -> None: ...
```

When a breaker trips:
- For `pattern: primary_fallback` — router routes to fallback.
- For `pattern: purpose_routed` — fail the call (no fallback).
- For `pattern: fanout` — exclude this provider from this fan-out, log it, continue with others.

In all cases, emit `COMMS_PROVIDER_DEGRADED` MonitoringEvent.

#### Send-Rate Anomaly Detector

Mirror of `modules/providers/llm_guardrails._get_agent_recent_cost`. Per `(ecosystem_id, channel, agent_id)` rolling 1-hour window.

```python
class SendRateAnomalyDetector:
    def check_send(
        self,
        *,
        ecosystem_id: int,
        channel: str,
        agent_id: int,
        baseline_window_hours: int = 24,
        anomaly_multiplier: float = 5.0,
    ) -> AnomalyVerdict:
        """Returns AnomalyVerdict(is_anomalous, current_rate, baseline_rate, action)."""
```

`action` is one of:
- `allow` — under baseline × multiplier.
- `warn` — over multiplier; log + emit but allow.
- `block` — over multiplier × 2 (configurable); raise `SendRateAnomalyExceeded`.

Default mode is `warn`; block is opt-in per tenant.

### 2. Routing package — `modules/comms/routing/`

```
modules/comms/routing/
  __init__.py
  base.py                  # BaseProviderRouter
  patterns.py              # PrimaryFallbackRouter, PurposeRoutedRouter, FanOutRouter
  config.py                # TenantCommsPreferences parser
```

#### `BaseProviderRouter`

```python
class BaseProviderRouter:
    """Shared logic for resolving provider(s) for a send.

    Subclasses implement get_providers() per pattern.
    """

    channel: str  # set by subclass

    def __init__(self, ecosystem_id: int, breaker: ProviderCircuitBreaker, db):
        ...

    def get_providers(
        self,
        *,
        purpose: Optional[str] = None,
        provider_override: Optional[str] = None,
    ) -> List[BaseProvider]:
        """Resolve the provider list to attempt.

        - If provider_override is set, returns [<that provider>].
        - Else looks up tenant's comms_preferences for this channel, applies pattern.
        - Excludes any provider whose circuit breaker is open.
        - Raises NoProviderAvailable if the resolved list is empty.
        """
```

#### `TenantCommsPreferences` config schema

Already half-existing in `ecosystem.settings`. Generalize to:

```yaml
ecosystem.settings:
  comms_preferences:
    email:
      pattern: purpose_routed
      by_purpose:
        transactional: postmark
        bulk: mailgun
        marketing: sendgrid
      default: postmark
    sms:
      pattern: primary_fallback
      primary: twilio
      fallback: vonage
    voice_call_inbound:
      pattern: primary_fallback
      primary: livekit_twilio
    chat:
      pattern: purpose_routed
      by_purpose:
        slack: workspace-prod
        discord: server-default
    social_post:
      pattern: fanout
      providers: [fediverse_hipster, bluesky_main, mastodon_direct]
      options:
        truncation: per_provider
        fail_mode: best_effort
```

Validation rules:
- Every referenced provider must exist in `comms_provider_instances` and be `healthy` or `degraded`.
- If `pattern: primary_fallback`, both primary and fallback must be configured.
- If `pattern: fanout`, at least one provider configured.

### 3. Validation framework — `modules/comms/validation/`

```
modules/comms/validation/
  __init__.py
  validator.py
  health_status.py
```

The 4-step validator runs at provider-creation time and on a schedule (hourly health-check):

1. **Secrets present and format-valid.** Each `BaseProvider.required_secrets()` returns a list; validator checks all are set in `ecosystem.secrets`.
2. **Auth handshake.** Provider implements `validate_auth() -> bool`; calls a no-op endpoint.
3. **Capability ping.** Provider implements `validate_capabilities() -> Dict[str, bool]`; tries a non-mutating call per declared capability.
4. **Webhook signing key.** If provider declares `messaging.receive_webhook` capability, validator confirms the webhook signing key is exchanged + valid.

Result aggregation:

```python
@dataclass
class ProviderHealthStatus:
    state: Literal["healthy", "degraded", "unreachable", "misconfigured"]
    available_capabilities: Set[str]   # subset of declared
    declared_capabilities: Set[str]
    last_check: datetime
    last_error: Optional[str]
    latency_ms: Optional[float]
```

Persisted to a new table:

```sql
CREATE TABLE comms_provider_instances (
    id BIGSERIAL PRIMARY KEY,
    ecosystem_id INTEGER NOT NULL REFERENCES ecosystems(id) ON DELETE CASCADE,
    channel VARCHAR(32) NOT NULL,
    provider_name VARCHAR(64) NOT NULL,
    config JSONB NOT NULL,
    secrets_ref VARCHAR(128) NOT NULL,         -- pointer into the existing secrets store
    state VARCHAR(16) NOT NULL DEFAULT 'pending',
    available_capabilities JSONB NOT NULL DEFAULT '[]',
    declared_capabilities JSONB NOT NULL DEFAULT '[]',
    last_health_check TIMESTAMPTZ,
    last_error TEXT,
    enabled BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (ecosystem_id, channel, provider_name)
);
```

Hourly Celery task `comms_health_check_all` runs validation across all `enabled=true` provider instances and updates state.

### 4. Existing-channel refactor

Refactor email + SMS + Slack to use the new `ProviderRouter`. Behavior must not change. Test plan:

- Existing smoke tests pass.
- New tests:
  - Force a provider to return 503; verify DLQ row created.
  - Force same provider to fail 10 times; verify circuit-breaker opens.
  - Verify `pattern: primary_fallback` routes to fallback when primary's circuit is open.

### 5. Cost-guard generalization

Rename `modules/providers/llm_guardrails.py` → `modules/providers/provider_call_guardrails.py`. Add `call_kind` parameter to `check_provider_call(call_kind, ...)` and `record_provider_call_cost(call_kind, ...)`. Default `call_kind="llm"` for backward compat.

Keep all the existing exception types. Add new ones:
- `MessagingCostExceeded`
- `VoiceCallCostExceeded`
- `SocialPostRateExceeded`

The 5 guards (input-token / context-window / per-call-cost / per-conversation-cost / rolling-agent-rate) generalize as:

| LLM guard | Generalized equivalent | Notes |
|---|---|---|
| Hard input-token ceiling | Hard message-size ceiling | per channel; e.g. WhatsApp 4096 chars, SMS 1600 chars |
| Per-model context-window | N/A for non-LLM | skip for messaging/voice |
| Per-call dollar ceiling | Per-call dollar ceiling | unified across channels |
| Per-conversation cumulative | Per-conversation cumulative | applies to any conversation |
| Rolling per-agent rate | Rolling per-agent rate | applies per channel separately + cross-channel total |

Tenant config adds:

```yaml
comms_preferences:
  budgets:
    daily_usd: 50.00
    monthly_usd: 1000.00
    by_channel:
      sms: { daily_usd: 5.00 }
      voice_call: { daily_usd: 10.00 }
      whatsapp: { daily_usd: 8.00 }
```

### 6. MonitoringEventBus event types

Add to `modules/monitoring/event_bus.py:MonitoringEventType`:

```python
COMMS_SEND_SUCCEEDED = "comms_send_succeeded"
COMMS_SEND_FAILED = "comms_send_failed"
COMMS_SEND_DEFERRED_TO_DLQ = "comms_send_deferred_to_dlq"
COMMS_PERMANENT_FAILURE = "comms_permanent_failure"
COMMS_PROVIDER_DEGRADED = "comms_provider_degraded"
COMMS_PROVIDER_RECOVERED = "comms_provider_recovered"
COMMS_RATE_ANOMALY = "comms_rate_anomaly"
COMMS_BUDGET_WARNING = "comms_budget_warning"
COMMS_BUDGET_EXCEEDED = "comms_budget_exceeded"
```

Existing `QUOTA_EXCEEDED` enum stays — used by guardrail violations.

## Library / dependency choices

| Component | Library | Rationale |
|---|---|---|
| HTTP client across all providers | `httpx` (already a dep) | sync + async, retry hooks built in, no new deps |
| Retry / exponential backoff | `tenacity` (likely already a dep — verify) | Industry standard, integrates cleanly with httpx |
| Phone number validation | `phonenumbers` (already a dep) | E.164 formatting + carrier lookup |
| Background task scheduling | Celery (already in use) + Celery Beat | Existing infra, don't introduce new |
| Secrets storage | Existing `ecosystem.secrets` table | Don't roll a new vault |
| Migration tool | Alembic (already in use) | `--autogenerate` per the CLAUDE.md rule |

## Migration plan

```bash
docker exec laborforge-dev-api-1 alembic revision --autogenerate \
  -m "comms reliability + provider instance tables"
```

Migration creates:
- `comms_dead_letter` table
- `comms_provider_instances` table
- (Optional) Index changes on existing tables if needed by router queries.

## Test strategy

1. **Unit tests** for each component (`tests/unit/comms/`):
   - DLQ enqueue/claim/retry/resolve
   - Circuit breaker state transitions
   - Anomaly detector verdicts
   - Each routing pattern (primary+fallback, purpose-routed, fan-out)
   - Validation framework — healthy/degraded/unreachable/misconfigured cases

2. **Integration tests** (`tests/integration/comms/`):
   - End-to-end DLQ drain — fake provider fails → DLQ → retry succeeds
   - End-to-end circuit-breaker — N failures → trip → fallback → cooldown → reset
   - End-to-end rate anomaly — agent sends 100/hr when baseline is 5/hr → anomaly logged

3. **Smoke test** (`tests/smoke_test_comms_reliability.py`):
   - Reuses external-agent integration. Sends a real test email through the Sendgrid provider; verifies it lands in DLQ if Sendgrid is down (force by misconfiguring auth).

## Open questions

- **Per-tenant DLQ size cap**: should we bound the `comms_dead_letter` table per tenant to prevent runaway? Suggest yes; default 10,000 entries per tenant; oldest get pruned to `permanently_failed` on overflow.
- **DLQ visibility to agents**: should agents have an MCP tool to query their tenant's DLQ status? Useful for "did my email send?" debugging but creates a new tool surface. Suggest no, expose via admin UI only for now.
- **Cross-channel guard interaction**: if a tenant hits their `daily_usd: 50` total but is only at $2 on email, should email still be allowed? The right answer is per-channel limits inside the global limit — the global is ceiling, channel limits cap individual paths. Phase 0 spec assumes that; reconfirm at implementation time.

## Estimate breakdown

| Item | Effort |
|---|---|
| Reliability package (DLQ + breaker + anomaly) | 2 days |
| Routing package (3 patterns + tenant config parser) | 1.5 days |
| Validation framework | 1 day |
| Existing-channel refactor (email + SMS + Slack to new router) | 1.5 days |
| Cost-guard generalization (rename + call_kind + new exceptions) | 0.5 day |
| MonitoringEventBus types + emit calls | 0.5 day |
| Migration + tests | 1 day |
| **Total** | **~8 days** (call it 7-9 with slack) |

## What's NOT in Phase 0

- Any new comms channel.
- Per-channel anomaly tuning (Phase 1+ ships defaults; tune later).
- Admin UI for DLQ inspection (Phase 5+, low priority).
- Multi-region / failover routing (out of scope; tenant-DC failover is a separate platform concern).
