# External Comms — Production Hardening Backlog

**Status**: open backlog (curated 2026-04-25)
**Scope**: items needed before the comms surface goes to a paying tenant
**Parent**: [`EXTERNAL_COMMS_ROADMAP.md`](EXTERNAL_COMMS_ROADMAP.md)

This doc captures the gap between **"works, internally validated"** and
**"safe to ship to a customer book"** for the external-comms surface
that ships in Phases 0 and 1.

The Phase 0 + Phase 1 work intentionally optimized for shape correctness
and end-to-end coverage over operational hardening. That's the right
trade-off for the foundation but each item below is real debt that must
be paid before the surface scales beyond an internal pilot.

Severity legend:

- **P0 — block customer launch.** Correctness, compliance, or safety
  bugs that show up in production traffic.
- **P1 — block scale.** Works at low volume; degrades or breaks at
  multi-tenant scale or under sustained load.
- **P2 — quality.** Reduces operational ergonomics or maintainability.

## Items

### P0-1 — Compliance is declared, not enforced *(Status: SHIPPED 2026-04-26 — opt-out + TCPA + per-recipient + HIPAA BAA all in)*

**Shipped (2026-04-25):**
- `comms_opt_outs` table created via Alembic migration `c0mms2optouts`
  (ecosystem_id, channel, recipient_address with per-tenant uniqueness
  constraint + revoked_at for soft-restore).
- `modules/comms/compliance/opt_out.py` — `OptOutService` with
  `is_opted_out`, `record_opt_out`, `record_opt_in`, `process_inbound`.
  Keyword detector matches CTIA-standard STOP/UNSUBSCRIBE/CANCEL/QUIT/
  END/STOPALL (case-insensitive, exact-word match after stripping
  punctuation).
- `recipient` parameter wired through `instrumented_send` /
  `instrumented_send_sync`; pre-send check returns `failed_permanent`
  with no DLQ row when the recipient is opted out.
- All three Phase 0 channel call sites (email, SMS, send_message MCP
  tool) now pass `recipient`. Multi-recipient email checks the first
  address as a fail-safe approximation pending per-recipient filtering.
- Public webhook router `modules/api/messaging_webhooks.py` mounted at
  `/api/messaging/webhooks/{provider}/{ecosystem_id}`. Validates
  signature via `provider.validate_webhook_signature`, parses inbound
  via `parse_inbound_webhook`, runs opt-out detection, commits.
- Twilio WhatsApp + Telegram both implement `validate_webhook_signature`
  + `supports_signed_webhooks`. Twilio uses HMAC-SHA1 over canonical
  string; Telegram uses constant-time comparison against the
  `X-Telegram-Bot-Api-Secret-Token` header.

**TCPA time-window enforcement (SHIPPED 2026-04-26):**
- Added `phonenumbers` as a dep (architecture doc had claimed it
  already was; it wasn't).
- `modules/comms/compliance/tcpa.py` — recipient-timezone resolution
  via `phonenumbers.timezone.time_zones_for_number`, IANA-aware window
  check via stdlib `zoneinfo`. Default window 8am-9pm recipient-local
  (the strictest of common US/CA/UK regimes).
- Multi-timezone numbers (US toll-free, cross-border) handled by
  refusing if outside window in *any* candidate zone — errs on the
  side of compliance.
- `instrumented_send` / `instrumented_send_sync` now run the check
  before the breaker step for channels in `TCPA_CHANNELS = {sms, voice,
  voice_call_*, whatsapp, rcs, imessage}`. Outside-window sends are
  enqueued to DLQ with `next_retry_at` set to the next opening of the
  recipient's local window — preserves agent intent, message lands at
  8:01am recipient-local.
- `DeadLetterQueue.enqueue` extended with `next_retry_at` override so
  the TCPA path can specify the deferral time directly (the default
  exponential backoff doesn't know about local windows).
- Per-tenant config in `ecosystem.settings.comms_preferences.tcpa_windows`:
  ```yaml
  tcpa_windows:
    default: { start: "08:00", end: "21:00" }
    voice:   { start: "09:00", end: "20:00" }
  ```
  Per-channel keys override `default`.
- **Platform default seeded** (2026-04-26 follow-up): `imports/packages/platform/ecosystems/admin/ecosystem.yaml` now ships `comms_preferences.tcpa_windows.default = 8am-9pm`. The wrapper resolves windows via `CascadingConfigManager.get_setting(ecosystem_id, "comms_preferences.tcpa_windows")` which walks ecosystem → admin (id=1) → library default. Every tenant inherits the platform default automatically; tenants override per-channel by writing to their own `ecosystem.settings.comms_preferences.tcpa_windows`.
- **Failure mode is fail-open by design**: cascade lookup raising (DB closed mid-request, etc.) → falls back to library default rather than blowing up the send. TCPA enforcement degrading gracefully is fine for the rare degenerate case.
- Tests in `tests/unit/comms/test_tcpa.py` cover: channel-subject set,
  window parsing + validation, inside-window logic (incl. wrap-around),
  US/UK timezone resolution, garbage input handling, end-to-end
  inside/outside-window decisions with pinned UTC, channel-specific
  window override.
- Wrapper-integration tests in `test_instrumented_send.py` confirm
  TCPA defers to DLQ (provider not called), email/chat exempt, and
  opt-out runs *before* TCPA so an opted-out recipient never gets a
  DLQ row.

**Per-recipient opt-out filtering (SHIPPED 2026-04-26):**
- `modules/services/email_service.py` now per-recipient filters multi-
  recipient sends via the new `_split_opted_out` helper. Multi-recipient
  email no longer blocks the whole send when one address is opted out
  — opted-out addresses get filtered out (across `to` / `cc` / `bcc`)
  and the send proceeds to the survivors. The blocked set comes back
  in `EmailResult.rejected_recipients` so callers see partial-success
  faithfully.
- If every primary recipient (`to`) opted out, returns
  `EmailResult(success=False, ...)` with a clean refusal — cc/bcc-only
  sends aren't a thing for transactional email per RFC 5322.
- Tests in `tests/unit/comms/test_email_per_recipient_filter.py` cover
  partition logic, order preservation, empty / falsy handling, all-
  opted-out and no-opt-outs paths.

**HIPAA BAA enforcement (SHIPPED 2026-04-26):**
- New `modules/comms/compliance/baa.py`: helpers `is_healthcare_mode`,
  `is_baa_eligible`, `enforce_baa`. Healthcare mode resolved via the
  cascading config (`compliance.healthcare_mode`); provider BAA
  eligibility read from the YAML manifest's `compliance:` list (looking
  for `hipaa_baa_eligible`).
- Wired into `modules/messaging_providers/factory.py:get_messaging_provider`:
  a healthcare-mode tenant trying to instantiate a non-BAA provider
  (e.g. Telegram) raises `HIPAABAAViolation` with a clear message —
  the agent's tool call gets a typed error rather than a silent send
  failure.
- Admin ecosystem YAML now ships `compliance.healthcare_mode: false` as
  the platform default. Healthcare-vertical tenants flip it in their
  own `ecosystem.settings.compliance.healthcare_mode = true`.
- Twilio WhatsApp manifest already declares `hipaa_baa_eligible`;
  Telegram correctly doesn't (consumer Bot API). Future BAA-eligible
  providers (Sendgrid, AWS SES) will declare the same tag.
- Tests in `tests/unit/comms/test_baa.py` cover eligibility detection
  (multiple YAML shapes, case-insensitive, defensive defaults), mode
  resolution via cascading config, defensive fail-open when cascade
  unavailable, and end-to-end factory refusal/allow.

**Deferred (called out in `baa.py` docstring):**
- Legacy email + SMS factory gates. The legacy `EmailProvider` /
  `PhoneProvider` tables don't carry BAA eligibility today; wiring
  them needs a per-provider config bridge from the YAML manifest. A
  healthcare-mode tenant configured to use those legacy paths still
  sends today — only the Phase 1 messaging factory gates. Documented
  here so this isn't forgotten when those channels get refactored
  onto `CommsProviderInstance`.

### P0-2 — Event-bus emit is GC-fragile *(Status: SHIPPED 2026-04-26)*

**Was**: `loop.create_task(coro)` with no strong reference → GC could
collect the pending task before publish ran → silent observability loss.

**Fix**: `modules/comms/instrumented_send.py` now holds a module-level
`_pending_emit_tasks: set[asyncio.Task]` and registers
`task.add_done_callback(_pending_emit_tasks.discard)` so each task
removes itself when finished. Set never grows unbounded; tasks survive
GC until publish completes.

Sync-context path also tightened: switched from `asyncio.get_event_loop()`
(deprecated when no loop is running) to `asyncio.get_running_loop()` →
runs to completion via `asyncio.run` when no loop, schedules with held
reference when there is one.

Tests (`tests/unit/comms/test_emit_reliability.py`): fires 50 emits in
async context, forces `gc.collect()` mid-flight, drains pending — all
50 publishes must land. Sync-context test verifies the run-to-completion
path. Bus-exception test verifies `_emit` never bubbles failure.

**Future work** (not P0): full OpenTelemetry migration (P2-1 in this
doc) replaces the bus + emit pattern entirely with OTel spans. Until
then, the held-reference fix is the correctness baseline.

### P0-3 — Multi-worker breaker drift when Redis is unavailable *(Status: SHIPPED 2026-04-26)*

**Was**: `_get_redis()` in `circuit_breaker.py` (and `anomaly_detector.py`)
silently fell back to in-process state when Redis was down. In a
multi-worker deployment, breaker state would diverge per worker — a
provider tripped in worker A would still be sending in worker B.

**Fix**: Redis is treated as a platform invariant in
``LABORFORGE_ENV=prod``. The platform's existing canonical environment
helper (``modules.mcp_environment_profiles.get_current_environment``)
decides; there is **no operator-facing env knob** because an
agents-as-code platform shouldn't require operators to remember to flip
a safety switch at deploy time.

- Prod profile + Redis down → raises new `CommsRedisRequired` exception
  (subclass of `RuntimeError`). Worker dies → orchestrator restarts →
  retries on next boot. Standard fail-fast pattern; better than
  running in a degraded state nobody notices.
- Dev / local / minimal profiles → existing in-mem fallback with a
  warning log. Convenience for local development where Redis sometimes
  isn't running.

Same pattern applied to `modules/comms/reliability/anomaly_detector.py`
via shared `_redis_required()` helper + `CommsRedisRequired` import —
operators see one consistent failure signal across both primitives.

The `provider_call_guardrails.py` / `llm_guardrails.py` path was
deliberately not touched — those track LLM cost rather than per-provider
state, and the failure mode there is shared with the LLM subsystem
(separate risk model). They still fail-soft.

Tests (`tests/unit/comms/test_redis_required.py`): environment-driven
required-mode detection (prod / dev / local / staging-mapped variants /
unset default), defensive fail-soft when env helper is unimportable,
breaker fail-soft in dev + fail-hard in prod, anomaly detector follows
the same shape, Redis-up path unchanged regardless of profile.

**Operator action**: none. Setting `LABORFORGE_ENV=prod` (which the
platform requires anyway) auto-enables the hard-failure mode.

### P1-1 — DLQ claim is racey under concurrent drains *(Status: SHIPPED 2026-04-26)*

**Was**: `claim_due` used `SELECT ... LIMIT N` with no row-level lock.
Two workers calling it concurrently saw the same rows; the atomic
`mark_retrying` update narrowed the window, but both workers had already
done the work of pulling the snapshot + queuing for retry handler.

**Fix**: `claim_due` now uses `SELECT ... FOR UPDATE SKIP LOCKED LIMIT N`
(the canonical Postgres queue-from-table pattern, available since PG 9.5).
Inside the same transaction, claimed rows are flipped to `state='retrying'`
and the lock is released by committing — so two workers never see the
same row in pending state. Each worker's claim is atomic + disjoint.

API note: `claim_due` now commits internally to release the row locks
immediately. Other DLQ methods (mark_resolved / mark_permanently_failed
/ reschedule_after_failure) still respect the caller's transaction —
the docstring calls this out so future contributors don't trip on it.

`mark_retrying` still works for explicit (non-claim) transitions but is
now a no-op when called after `claim_due` (the row is already in
`retrying` state) — exactly the right behavior; no caller changes
needed.

**Acceptance** (deferred to integration suite when conftest infra is
unblocked): 5 concurrent drains against 100 ripe entries should claim
exactly 100 unique entries.

### P1-2 — Token-bucket rate limiter ahead of providers *(Status: SHIPPED 2026-04-26)*

**Was**: nothing in front of provider sends. The breaker would trip on
429s during legitimate burst load — making the breaker an unwilling
rate limiter and refusing real traffic during the cooldown.

**Fix** (in `modules/comms/reliability/rate_limiter.py`):

- Per-(ecosystem, channel, provider) token bucket. Refill rate + burst
  resolved from the provider YAML manifest's `rate_limits.per_second`
  via `resolve_rate_config(provider_rate_config=...)`. Library defaults
  (10/sec, burst=10) when the YAML doesn't declare its own.
- Standard token-bucket math: tokens refill continuously at the
  configured rate, capped at `burst`; one token consumed per acquire.
- Storage: Redis when reachable (uses the same `_get_redis()` import
  as the breaker, so `LABORFORGE_ENV=prod` fail-hard semantics carry
  through), in-process otherwise.
- When a send is blocked, the limiter returns `wait_seconds` until the
  next token. The wrapper enqueues to DLQ with
  `next_retry_at = now + wait_seconds` so the message lands naturally
  inside the provider's quota window — no inline blocking, no breaker
  trips, just a brief defer.

Wired into both `instrumented_send` and `instrumented_send_sync` ahead
of the breaker check (so a rate-limited send never even touches the
breaker counter). New `provider_rate_config` kwarg threads from caller
→ wrapper → `resolve_rate_config`.

Concurrency note: under high contention multiple workers can both see
"1 token available" before the writeback. Worst case: one extra send
slips through per contention event. Acceptable for our scale; Lua
script optimization is a future P2 if it measurably matters.

Tests in `tests/unit/comms/test_rate_limiter.py` cover: config parsing
(YAML shape, defaults, bad values), first-acquire success, burst
exhaustion + wait calculation, refill-over-time, per-tenant /
per-channel / per-provider isolation, zero-rate degenerate skip,
burst cap (no overflow on long idle).

**Follow-up**: have the email / SMS / `send_message` MCP call sites
read `CommsProviderInstance.config.rate_limits` and pass it through
as `provider_rate_config`. Until then, every channel uses the library
default of 10/sec — generous-but-not-absurd. Wiring lands when the
provider YAML loader gets a tenant-config bridge.

### P1-3 — Provider instances aren't cached

**Where**: `modules/messaging_providers/factory.py:get_messaging_provider`
instantiates a fresh provider per call. Each provider creates its own
`httpx.AsyncClient` per send (currently inside the `send_message`
method via `async with httpx.AsyncClient(...) as client`).

**Why this is P1**: per-call client creation is wasteful — TLS handshake
+ connection pool warm-up per send. At 100 messages/sec this becomes
significant CPU + latency.

**Recommended fix**: per-(tenant, provider_name) LRU cache of provider
instances with TTL (e.g. 5 min). Provider classes hold a long-lived
`httpx.AsyncClient` instance, configured once. On TTL expiry, close the
client and rebuild.

**Acceptance**: load test shows >2× send throughput at the same tenant
without changes to the provider implementations.

### P1-4 — DLQ payload + per-tenant caps *(Status: SHIPPED 2026-04-26)*

**Was**: `enqueue` wrote payloads as JSONB with no size or count limit.
A pathological agent could enqueue megabytes per row, or fill the DLQ
indefinitely if a provider was extended-down.

**Fix** (in `modules/comms/reliability/dead_letter.py`):

1. **Per-row payload cap (`MAX_PAYLOAD_BYTES = 64 KB`).** JSON-serialized
   payloads exceeding the cap are replaced with a truncated marker
   payload `{_truncated: True, _original_bytes: N, _max_bytes: 65536,
   _head_sample: <first 1KB>}` and the row is marked
   `permanently_failed` immediately. The send is unrecoverable (we
   threw away the data) but the audit trail is preserved and operators
   can see the recipient + channel from the head sample.

2. **Per-tenant pending cap (`MAX_PENDING_PER_TENANT = 10_000`).** When
   a tenant is at or above the cap, the oldest pending rows are pruned
   to `permanently_failed` (max 10 per insert to bound the per-call
   work) before the new row is inserted. Rows aren't deleted — the
   audit trail survives.

Permanent inserts skip the per-tenant cap check (they don't grow the
working set, so they shouldn't evict productive entries).

The hardening doc previously called for object-storage spillover for
oversized payloads. Deferred for now — the platform doesn't have
object storage wired into the DLQ path, and "fail loud, preserve
audit" is the right v1 posture. Spillover lands when a tenant
genuinely needs to retry MMS-with-attachments-style payloads.

Tests in `tests/unit/comms/test_dlq_caps.py` cover serialization size
helpers, truncated-payload metadata + head sample, oversized-payload
state transition, within-cap unchanged behavior, prune-on-overflow,
no-prune-when-under-cap, no-prune-for-permanent-inserts.

### P1-5 — DRY violation: `instrumented_send` and `instrumented_send_sync`

**Where**: `modules/comms/instrumented_send.py`. ~250 lines of
duplicated logic between the async and sync wrappers.

**Why this is P1**: not a bug, but every change to one needs to be
manually mirrored to the other. A bug fixed in async could persist in
sync indefinitely.

**Recommended fix**: extract the breaker check, anomaly check, error
classification, DLQ enqueue, and event emit into a `_BaseSendInstrument`
class. Async + sync wrappers become thin shells around it that just
call/await the inner send.

**Acceptance**: `instrumented_send_sync` shrinks to ~50 lines; same
test suite passes for both wrappers.

### P1-6 — `instrumented_send` is duck-typed on `.success` *(Status: SHIPPED 2026-04-26)*

**Was**: `_looks_successful` and `_classify_result_failure` did
`getattr(result, "success", ...)` chains. A future provider that
returned `.ok` instead would silently classify every send as failed.

**Fix** (in `modules/comms/send_result_protocol.py`):

- `SendResultLike`: `runtime_checkable` Protocol declaring the minimal
  contract every result type the wrapper consumes must satisfy
  (`success: bool`, `error_message: Optional[str]`). All four existing
  channel result types (EmailResult / OutboundProviderResult /
  CommunicationSendResult / SendResult) satisfy it.
- `SendResultWithErrorKind`: richer Protocol that adds `error_kind:
  Optional[str]`. Only the new messaging `SendResult` satisfies it
  today; legacy types fall back to text-classification.
- Wrapper helpers updated:
  - `_looks_successful` does `isinstance(result, SendResultLike)` first,
    falls back to legacy `hasattr` for transitional cases (mocks,
    ad-hoc callers).
  - `_classify_result_failure` checks `SendResultWithErrorKind` first
    and trusts the provider's explicit error_kind when present (the
    provider knows its own error semantics better than our text
    classifier).

Both `runtime_checkable` AND statically-typed: `mypy` / `pyright` will
flag a future result type that misses the contract; `isinstance` rejects
it at runtime so the wrapper takes the fallback path rather than
silently miscategorizing.

Tests in `tests/unit/comms/test_send_result_protocol.py`: all four
existing result types satisfy `SendResultLike`; only messaging
`SendResult` satisfies the richer Protocol; future-shape with `.ok`
or `.message` rejected; classifier prefers provider's error_kind over
text matching when present; legacy types fall through to text
classification (backwards compat preserved).

### P2-1 — No Prometheus metrics or OpenTelemetry traces

**Where**: nowhere. Observability is `MonitoringEventBus` events +
`logger.info/warn/error`.

**Why this is P2**: the event bus works for in-app reactivity (other
services subscribing to events). For ops dashboards, alerting, and SLO
tracking, we need metrics and traces in the standard formats. Today,
"how many WhatsApp sends failed in the last hour" requires log-grep.

**Recommended fix**: Prometheus counters on every transition
(`comms_sends_total{channel,provider,status}`,
`comms_dlq_size{channel,provider}`,
`comms_breaker_state{channel,provider}`). OpenTelemetry spans wrapping
each `instrumented_send` call so a slow send shows up as a span in the
trace tree.

**Acceptance**: `comms_sends_total` visible at `/metrics`; an end-to-end
test request shows comms spans in the trace.

### P2-2 — Graceful shutdown handling on DLQ drain *(Status: SHIPPED 2026-04-26)*

**Was**: rows stuck in `state='retrying'` from a Celery worker that
died mid-batch (deploy, pod eviction, OOM during a retry attempt) never
got the follow-up `mark_resolved`/`mark_permanently_failed` call.
Invisible to future drains; messages sat in limbo forever.

**Fix**: new `DeadLetterQueue.reclaim_orphaned_retrying(stale_after_minutes=30)`
helper + `reclaim_orphaned_dlq_retries` Celery task wired into beat
(`comms-dlq-orphan-sweep-hourly`, minute 23 off-cluster). Resets stuck
rows to `pending` with `next_retry_at=now` so they pick up immediately
on the next drain. Conservative 30-minute stale threshold — well past
any legitimate retry attempt (provider timeouts max out at a couple of
minutes), so we won't reset rows that are still actively being retried.

Returns `{reclaimed: N}` for telemetry; logs at WARNING when N > 0
since reset events indicate upstream churn that operators may want to
investigate (deploy frequency, pod stability).

Tests in `tests/unit/comms/test_dlq_orphan_sweeper.py`: stuck rows get
reset; nothing-to-reclaim returns 0 without spurious DB writes;
warning logged when resetting; custom stale_after_minutes parameter
flows through.

### P2-3 — No backpressure signal upstream

**Where**: nowhere. If the DLQ accumulates 10 K rows for a tenant, the
agents producing those sends keep producing. There's no signal back
that says "slow down".

**Why this is P2**: today, agents won't generate enough traffic to
matter. As tenants scale, an agent that loops forever sending broken
messages will fill the DLQ until the per-tenant cap (P1-4) kicks in.

**Recommended fix**: when a tenant's DLQ count crosses a soft threshold,
emit `COMMS_BUDGET_WARNING`; cross the hard threshold → return
`SendRateAnomalyExceeded` from the wrapper for new sends to that
(tenant, channel). Agents see this as a tool error and back off.

**Acceptance**: synthetic test fills DLQ to soft threshold → next send
emits warning event; fills to hard threshold → next send is refused.

## How to use this doc

**For each release**: review the P0 list. Anything still open is a
release blocker for any *external* customer launch. P1s are reviewed at
quarterly planning. P2s are picked up during quiet weeks.

**When picking up an item**: update its entry with `Status: in
progress (owner)`. When merged, link the PR and either delete the
section or add `Status: SHIPPED <date>` if there's lasting context worth
preserving.

**When you find a new item**: add it here with the same shape — Where /
Why / Recommended fix / Acceptance. Don't let production debt
accumulate as scattered TODOs.
