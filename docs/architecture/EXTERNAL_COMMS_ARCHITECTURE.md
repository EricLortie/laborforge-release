# External Communications — Architecture & Principles

**Status**: DRAFT — informs the phased rollout in [`EXTERNAL_COMMS_ROADMAP.md`](EXTERNAL_COMMS_ROADMAP.md)
**Audience**: Anyone implementing a Phase 0–5 deliverable

This document is the long-form version of the architectural commitments in the roadmap. Read it before writing any provider code.

## 1. Functionality is generalized; providers are tenant-configurable pathways

LaborForge already has the right shape for this in `modules/email_providers/`, `modules/phone_providers/`, `modules/calendar_providers/`, and `modules/communication_providers/`. Each follows the same pattern:

```
modules/<channel>_providers/
  __init__.py
  base.py             ← Base<Channel>Provider abstract class
  factory.py          ← get_provider(ecosystem_id, purpose=...) routing
  health.py           ← optional canonical health_check / send_test_message
  <provider_a>.py     ← e.g. sendgrid, twilio, mastodon, bluesky
  <provider_b>.py
imports/packages/comms_providers/<provider>/provider.yaml
modules/mcp_servers/communication/server.py   ← agent-facing MCP tool
```

**The agent-facing MCP tool stays generalized.** Agents call `send_email(to, subject, body)`, `post_status_update(text, visibility)`, `send_chat_message(channel, body)`, `send_push_notification(user, title, body)`. The platform routes to whichever provider the tenant has configured for that purpose. Tools take an optional `provider` parameter for explicit override but never require it.

This is non-negotiable. Don't ship a `send_via_sendgrid` MCP tool — the abstraction is the whole point.

## 2. Provider plugin interface

Every new channel ships a `Base<Channel>Provider` abstract class in `modules/<channel>_providers/base.py`. The shape:

```python
class BaseMessagingProvider(ABC):
    """Universal-messaging provider (WhatsApp, Telegram, Signal, RCS, iMessage)."""

    name: str  # "twilio_whatsapp", "telegram", "signal_cli", etc.
    channel: str  # "whatsapp", "telegram", "signal", "rcs", "imessage"

    @abstractmethod
    async def send_message(
        self,
        to: str,
        body: str,
        *,
        media: Optional[List[MediaAttachment]] = None,
        template: Optional[TemplateSpec] = None,  # WhatsApp/RCS only
        in_reply_to: Optional[str] = None,
        idempotency_key: str,
    ) -> SendResult: ...

    @abstractmethod
    async def health_check(self) -> ProviderHealthStatus:
        """Returns ProviderHealthStatus(state, latency_ms, last_error).
        State is one of: healthy | degraded | unreachable | misconfigured.
        """

    @abstractmethod
    def required_secrets(self) -> List[str]:
        """Names of secret config keys this provider needs (e.g. ['api_key', 'phone_number_id'])."""

    @abstractmethod
    def supported_capabilities(self) -> Set[str]:
        """Capability strings this provider satisfies, e.g.
        {'messaging.send', 'messaging.template', 'messaging.media', 'messaging.receive_webhook'}.
        """

    # Webhook ingress — providers that support inbound implement this.
    async def parse_inbound_webhook(self, headers, body) -> Optional[InboundMessage]:
        return None
```

Each subclass MUST:

1. Implement every `@abstractmethod`.
2. Validate config in `__init__` and raise `ProviderMisconfiguredError` if anything's wrong.
3. Use `httpx.AsyncClient` (already a dependency) for HTTP calls — don't pull `requests` or `aiohttp` in.
4. Call into the existing `modules/providers/llm_guardrails.record_llm_cost` shape for cost tracking — same telemetry surface, different metric.
5. Use the existing `modules/services/degradation_states.py` shape for circuit-breaker state.

## 3. Provider YAML format

Every provider has a YAML manifest in `imports/packages/comms_providers/<provider_name>/provider.yaml`:

```yaml
name: twilio_whatsapp
channel: whatsapp
display_name: "WhatsApp via Twilio"
status: complete  # or 'incomplete' with missing: [...]

capabilities:
  - messaging.send
  - messaging.send_template
  - messaging.send_media
  - messaging.receive_webhook
  - messaging.delivery_receipts

required_secrets:
  - twilio_account_sid
  - twilio_auth_token
  - twilio_whatsapp_number  # E.164 with whatsapp: prefix

config_schema:
  webhook_url:
    type: string
    description: "Public URL Twilio posts inbound messages to."
  default_template_namespace:
    type: string
    optional: true

supported_purposes:
  - transactional
  - notifications
  - bulk  # subject to WhatsApp template approval

cost_model:
  unit: per_message
  estimated_cost_usd:
    template_marketing: 0.06   # Meta charges by category
    template_utility: 0.012
    template_authentication: 0.005
    freeform_24h_window: 0.005

rate_limits:
  per_second: 80   # Meta default for new senders
  per_day: 100_000

compliance:
  - tcpa  # outbound only
  - gdpr
  - whatsapp_template_approval_required

health_check:
  endpoint: /api/v1/Accounts/{sid}.json
  expected_status: 200
```

The YAML is the source of truth for what the provider claims to do. The seeder reads it, the validation framework checks it, the agent tool catalog lists it.

## 4. Multi-provider routing model

A tenant's `ecosystem.settings.comms_preferences` config picks one of three routing patterns per channel. The router lives in each `<channel>_providers/factory.py`.

### Pattern A — Primary + fallback

For reliability. One path normally; second on failure.

```yaml
comms_preferences:
  email:
    pattern: primary_fallback
    primary: sendgrid
    fallback: smtp
```

Used for: SMS (when only one provider, fallback to direct carrier), inbound voice (when LiveKit is unavailable, fall back to TwiML basic).

### Pattern B — Purpose-routed

Different providers for different jobs. Most common for email.

```yaml
comms_preferences:
  email:
    pattern: purpose_routed
    by_purpose:
      transactional: postmark
      bulk: mailgun
      marketing: sendgrid
      personal: smtp_self_hosted
```

The agent calls `send_email(to, subject, body, purpose="transactional")` and the router resolves Postmark.

Used for: email, calendar (per-user routing — some users on Google, some on Outlook), chat (Slack channel A, Discord server B).

### Pattern C — Fan-out

Send to ALL configured providers. The killer pattern for public social.

```yaml
comms_preferences:
  social_post:
    pattern: fanout
    providers:
      - fediverse_hipster   # ActivityPub on hipster.social
      - bluesky_main        # Bluesky handle
      - x_brand             # X / Twitter
      - mastodon_direct     # native Mastodon API for advanced features
    options:
      truncation: per_provider  # apply each provider's char limit
      fail_mode: best_effort     # don't abort the whole fan-out if one fails
```

The agent calls `post_status_update(text="...", visibility="public")` and the router fans out to all four. Per-provider character-limit truncation, per-provider hashtag rewriting, etc., live in each provider — not in the router.

Used for: public social posting, push notifications (APNs + FCM + Web Push for one user across devices), some announcement workflows.

### Combined patterns

A tenant can combine: purpose-routed at the top, then primary+fallback within each purpose; or fan-out within a purpose-routed lane. The router supports nesting.

## 5. Provider validation framework

Phase 0 builds a generic validation framework. Every provider, on credential setup, runs:

1. **Secret validation** — required secrets present, format-checked.
2. **Auth handshake** — token exchanged / API key validated against the provider's auth endpoint.
3. **Capability ping** — try a no-op-ish call (`me`, `whoami`, `accounts/{sid}`) to confirm credentials and the declared capabilities work.
4. **Webhook signing key registration** (if applicable) — exchange a public key or webhook secret with the provider.

Result is one of:

- `healthy` — all checks pass, provider goes live for agents.
- `degraded` — auth works but some capabilities aren't available (e.g., template approval pending). Provider goes live with `available_capabilities` ≠ declared, agents see only what works.
- `unreachable` — network failure, retry on schedule, don't go live until reachable.
- `misconfigured` — secrets bad / format wrong. Don't go live, log a clear error.

The seeder reads `provider.yaml`, runs the validation framework, and writes the result to `mcp_server_definitions` (or a new `comms_provider_instances` table). Agents calling the generic tool see only `healthy` and `degraded` providers in routing.

## 6. Reliability infra

Phase 0 ships these once for all channels. Don't re-invent per channel.

### Dead-letter queue

A failed send (provider returned 5xx, or network error after retries) gets enqueued to a per-tenant DLQ table:

```
comms_dead_letter
  id, tenant_id, channel, provider_name, idempotency_key,
  payload (jsonb), last_error, retry_count, created_at, last_retry_at
```

A scheduled task (Celery beat, every 5 minutes) drains the DLQ with exponential backoff. Items that exceed `max_retries: 5` get marked `permanently_failed` and an alert event is published to the existing `MonitoringEventBus` (`QUOTA_EXCEEDED` or new `COMMS_SEND_FAILED` enum).

### Circuit breaker

Reuses `degradation_states` table. Per `(tenant_id, channel, provider_name)`, track failure count over a rolling window. On threshold (e.g., 10 failures in 5 minutes), trip the breaker:

- `pattern: primary_fallback` — route to fallback.
- `pattern: purpose_routed` — fail the call (no fallback configured).
- `pattern: fanout` — exclude this provider from this fan-out, log it, continue.

Reset after a cooldown (default 5 minutes) and a successful health-check.

### Send-rate anomaly detection

Same shape as the LLM rolling-rate guard in `modules/providers/llm_guardrails.py`. Per `(tenant_id, channel, agent_id)`, count sends in a rolling 1-hour window. If the rate is more than 5× the agent's rolling-day baseline, raise a `SendRateAnomalyDetected` event. Optional auto-pause (configurable per tenant — default warn-only).

## 7. Cost tracking & guards

Every send increments a per-tenant cost counter. Budget guards (per-tenant daily / monthly) reuse the LLM-guard pattern.

The cost model is per-channel (see `cost_model:` in provider YAML). Budget violations emit `QUOTA_EXCEEDED` events the same way LLM-guard violations do.

## 8. MCP tool surface

Phase 0 + 1 deliver these MCP tools (final shape; phases beyond add to the catalog):

### Universal
- `call_webhook(url, method, body, auth, headers?)` — generic HTTP egress, Phase 2.

### Email (already exists)
- `send_email(to, subject, body, attachments?, in_reply_to?, purpose?)`
- `list_emails(folder, since?)`, `search_emails(query)`, `reply_to_email(...)`, `forward_email(...)`

### Messaging (Phase 1)
- `send_message(channel, to, body, *, media?, template?, in_reply_to?)`
  - `channel`: `"whatsapp" | "telegram" | "signal" | "rcs" | "imessage" | "sms"`
- `list_messages(channel, since?, contact?)`
- `reply_to_message(message_id, body)`
- `mark_read(message_id)`

### Voice (Phase 1 inbound, existing outbound)
- `make_phone_call(to, opening_text)` — outbound (already exists)
- `handle_inbound_call(call_id)` — Phase 1 — agent picks up, runs the conversation
- `transfer_call(call_id, to_number, mode="warm"|"cold")`
- `place_call_on_hold(call_id, hold_audio?)`
- `add_to_call(call_id, additional_number)` — conference
- `end_call(call_id, disposition, notes)`
- `get_live_transcript(call_id)`

### Calendar
- `create_calendar_event(...)`, `update_calendar_event(...)`, `delete_calendar_event(...)`
- `check_free_busy(...)`, `find_available_slots(...)` (already exist, Google only)

### Chat
- `send_chat_message(provider, channel_or_room, body, *, thread_id?)`
- `list_chat_channels(provider)`
- `react_to_chat_message(provider, message_id, emoji)`

### Social (Phase 4)
- `post_status_update(text, *, visibility="public", in_reply_to?, media?)`
- `reply_to_status(status_id, text)`
- `boost_or_repost(status_id)` — channel-specific
- `follow_actor(actor_id)` — Phase 2 for ActivityPub, Phase 4 for others

### Push (Phase 5)
- `send_push_notification(user_id, title, body, data?, deep_link?)`

### Fax (Phase 5)
- `send_fax(to, document_url)`

### File transfer (Phase 5)
- `share_file(content_id, recipient, *, expires_in?, channel?)` — generates signed URL via storage backend, sends via configured channel

## 9. Compliance

Each provider's YAML declares its compliance bindings (TCPA, GDPR, HIPAA, sector-specific). The platform applies them at routing time:

- **TCPA** — outbound voice/SMS to US numbers — enforce time-of-day windows by recipient timezone, scrub against the National Do Not Call list, honor STOP keywords for SMS (auto-update opt-out list). Phase 1 builds the framework; per-provider enforcement uses it.
- **GDPR** — EU recipient detection, opt-in storage, data-erasure on request. Phase 1 framework, Phase 4+ providers must respect.
- **WhatsApp template approval** — outbound to WhatsApp outside the 24-hour customer-service window MUST use a pre-approved template. The `messaging.send_template` capability exists per provider.
- **HIPAA** — for healthcare tenants. Each provider's YAML declares whether it's BAA-eligible. Tenants in healthcare mode can only use BAA-eligible providers.

## 10. Provider plurality and no-lock-in

These are not separate channels — they're platform-level commitments that thread through every provider choice. The platform is neutral about which provider a given tenant uses; the commitment is to ensure the choice exists.

- **First-class Signal** for privacy-required comms (journalism, healthcare, legal, etc.). Phase 1.
- **First-class ActivityPub** for federated social posting. Phase 2 agent tooling on existing infra. Lets tenants federate with the wider fediverse (Mastodon, Pixelfed, Lemmy, Misskey, GoToSocial) instead of being limited to centralized social SaaS.
- **First-class CalDAV** so agents can interop with NextCloud / EteSync / other CalDAV servers. Phase 3.
- **Self-hosted SMTP** as a peer with SaaS providers (already supported). Document this prominently.
- **No mandatory Big Tech dependencies** — every channel has at least one provider that doesn't require Google/Meta/Microsoft/Apple OAuth. The Big Tech providers ARE first-class options; they're just not the *only* option.

Why this matters operationally: tenants vary widely in regulatory regime, jurisdiction, sector (healthcare, journalism, legal, public-sector), and brand voice. Some tenants want SaaS-only; others have a mandate or brand commitment to federated/sovereign infrastructure. The platform stays useful to both by ensuring the choice belongs to the tenant, not the platform.

## 11. What lives where

| Concern | Lives in |
|---|---|
| Generalized agent-facing MCP tool | `modules/mcp_servers/communication/server.py` |
| Per-channel base + factory + providers | `modules/<channel>_providers/` (e.g. `messaging_providers/`, `social_providers/`, `push_providers/`) |
| Provider YAML manifests | `imports/packages/comms_providers/<provider>/provider.yaml` |
| Reliability infra (DLQ, circuit breaker, anomaly detection) | `modules/comms/reliability/` (new in Phase 0) |
| Cost guards | Reuse `modules/providers/llm_guardrails.py` shape; channel-specific subclasses if needed |
| Validation framework | `modules/comms/validation/` (new in Phase 0) |
| Per-tenant routing config | `ecosystem.settings.comms_preferences` (existing config column) |
| Inbound webhook router | `modules/api/communication_webhooks.py` (extend existing) |
| Per-channel SMS/voice/etc. inbound routing | `modules/<channel>_providers/<provider>.py:parse_inbound_webhook` |

## 12. Don't do this

- Don't add a generic `messaging_fabric/` package above the per-channel providers. The factory pattern is enough.
- Don't put Kafka or RabbitMQ in front of the providers for outbound. Celery + DLQ table is enough for the volumes we'll see.
- Don't ship a provider with `status: complete` in YAML if any of the 7 Definition-of-Done items aren't true. Use `status: incomplete` with `missing: [...]` instead.
- Don't roll a new pricing system for comms — extend `modules/pricing_manager.py`.
- Don't roll a new monitoring system — emit through `modules/monitoring/event_bus.py`.
- Don't add a per-channel cost-guard module — extend `llm_guardrails.py` to be `provider_call_guardrails.py` (or similar) with a `call_kind` parameter (`"llm"`, `"messaging"`, `"voice_call"`, etc.).
