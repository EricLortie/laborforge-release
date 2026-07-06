# Phase 1 — Universal Messaging + Inbound-Voice AI Call Center

**Status**: PARTIAL — messaging-track foundation shipped 2026-04-25 (see [Status note](#status-2026-04-25)); voice track not yet started
**Effort**: ~14-18 days
**Depends on**: Phase 0 (plumbing) must land first
**Parallelizable**: Messaging track and Voice track can run in parallel
**Owner**: TBD
**Parent**: [`EXTERNAL_COMMS_ROADMAP.md`](EXTERNAL_COMMS_ROADMAP.md)
**Architecture reference**: [`EXTERNAL_COMMS_ARCHITECTURE.md`](EXTERNAL_COMMS_ARCHITECTURE.md)

## Status (2026-04-25)

**Messaging track — shipped:**
- `modules/messaging_providers/base.py` — `BaseMessagingProvider` abstract class + canonical dataclasses (`MediaAttachment`, `TemplateSpec`, `SendResult`, `InboundMessage`) + `MessageChannel` enum.
- `modules/messaging_providers/factory.py` — `MessagingProviderFactory` registry + `get_messaging_provider(name, ecosystem_id, db)` that resolves through `CommsProviderInstance` and refuses misconfigured/unreachable instances.
- **Twilio WhatsApp** (`twilio_whatsapp.py`) — full send + inbound-webhook parse + 4-step validator support. Direct `httpx.AsyncClient` (no Twilio SDK in the hot path so we don't block the event loop). Permanent-vs-transient classification covers Twilio's documented permanent error codes (21211, 63016, 63018, …). YAML manifest at `imports/packages/comms_providers/twilio_whatsapp/provider.yaml` with `status: incomplete` + `missing:` list.
- **Telegram Bot API** (`telegram.py`) — full send (text + single media + media group) + inbound-webhook parse + `validate_webhook_registration` that confirms `getWebhookInfo` matches the configured URL. YAML manifest at `imports/packages/comms_providers/telegram/provider.yaml`.
- **Agent-facing MCP tool** `send_message` in `modules/mcp_servers/communication/server.py`. Resolves provider via the Phase 0 router (so primary+fallback / fan-out / purpose-routed all work), instantiates via the Phase 1 factory, and runs through the Phase 0 `instrumented_send` wrapper for breaker / DLQ / anomaly. Walks the candidate list — fan-out sends to all, primary+fallback stops on first success.
- **DLQ + health-check handlers registered** (`dlq_handlers.py`) for whatsapp / telegram / signal / rcs / imessage. The Phase 0 drain task picks them up uniformly. Importing `modules.messaging_providers` is a side-effecting registration of these handlers.
- **Tests** — unit suites for the wrapper (`tests/unit/comms/test_instrumented_send.py`), Twilio WhatsApp (`tests/unit/messaging/test_twilio_whatsapp.py`), Telegram (`tests/unit/messaging/test_telegram.py`), and the factory (`tests/unit/messaging/test_factory.py`). HTTP fully mocked at the `httpx.AsyncClient` level so no network hits.

**Messaging track — second batch (2026-04-25):**
- **Inbound webhook router** shipped at `modules/api/messaging_webhooks.py`, mounted in `runtime/api.py`. Single endpoint at `/api/messaging/webhooks/{provider_name}/{ecosystem_id}` handles every provider that returns `supports_signed_webhooks() == True`. Refuses unsigned providers at this public surface.
- **Signature validation** implemented per provider:
  - Twilio WhatsApp — HMAC-SHA1 over (URL + sorted-key-then-value-concat) with auth token.
  - Telegram — constant-time comparison against `X-Telegram-Bot-Api-Secret-Token` header (configured via `webhook_secret_token`).
- **Opt-out enforcement framework** (`modules/comms/compliance/opt_out.py`) — closes hardening backlog item P0-1's first half. New `comms_opt_outs` table; CTIA-standard keyword detection (STOP/UNSUBSCRIBE/CANCEL/QUIT/END/STOPALL → opt-out, START/UNSTOP/YES → opt-in revoke). Pre-send check wired into `instrumented_send` / `instrumented_send_sync`; opted-out recipients get `failed_permanent` with no DLQ row. All three Phase 0 channel call sites (email, SMS, send_message MCP tool) pass `recipient` through.
- **Recipient normalization** ensures the same logical address under different formats (`whatsapp:+1 (555) 123-4567` vs `+15551234567`) hits the same opt-out row.

**Messaging track — third batch (2026-04-25): inbound dispatcher → conversation pipeline.**
- **`AgentMessagingBinding`** model + Alembic migration `c0mms3binding`. Binds an agent to a `CommsProviderInstance` with optional `channel_address` for the multi-number-per-tenant case. Lookup precedence: exact address match → NULL (any-address) catch-all → `is_primary` tiebreak. Permissions: `can_read`, `can_post`, `can_reply`. Mirrors the `AgentCommunicationBinding` shape but references the new Phase 0 `CommsProviderInstance` source of truth.
- **`InboundMessagingService`** (`modules/services/inbound_messaging_service.py`) mirrors `InboundCommunicationService`. Per inbound: find binding → find/create `Conversation` keyed on `(agent_id, msg_channel, msg_remote_address)` with 30-day recency window → append `Message(sender='user', sender_type='external_messaging')` with provider metadata under the `msg_*` prefix → `ConversationGraphExecutor.execute_turn` with `LLMPriority.BACKGROUND` and `activity_category='inbound_messaging'` → stream response chunks → send reply via the same provider through `instrumented_send` (so reply respects opt-out / breaker / DLQ uniformly).
- **Webhook router updated** — opt-out keywords short-circuit before dispatch (the keyword IS the message, no agent needed). Otherwise hands off to the dispatcher; failures stay non-2xx to upstream so providers don't retry on internal bugs.
- **Reply persistence** — agent reply is recorded as a `Message(sender='agent')` regardless of send outcome, with `send_status` / `send_dlq_enqueued` / `send_error` in metadata so the UI can surface "we tried but it didn't go through" cases.
- **Conversation continuity** — same remote contact within 30 days continues the existing conversation (agent has running memory of the relationship); after 30 days a new conversation spawns rather than reviving stale context.
- **Tests** — `tests/unit/messaging/test_inbound_dispatcher.py` covers binding lookup, disabled-agent / can_read=False / can_reply=False refusals, conversation upsert, and end-to-end dispatch with stubbed graph executor + mocked provider.

**Messaging track — fourth batch (2026-04-26): RCS provider.**
- **Twilio RCS** (`modules/messaging_providers/twilio_rcs.py`) — third real messaging provider, completing the Phase 1 trio. Routes through Twilio's `MessagingServiceSid` (RCS's analog to a "from address" — Twilio binds it to the registered RCS sender). Same auth model as Twilio WhatsApp; tenants who already have Twilio configured for SMS/WhatsApp enable RCS by registering an RCS-capable sender outside the platform and putting the Messaging Service Sid in `CommsProviderInstance.config.twilio_messaging_service_sid`.
- Capabilities: `messaging.send`, `messaging.send_media` (URL-based), `messaging.receive_webhook`, `messaging.delivery_receipts`. Templates explicitly NOT in v1 (rich-card carousels + suggested-reply chips deferred — same template-approval workflow gap as WhatsApp).
- Health check is a two-step probe: account credentials + Messaging Service Sid existence. Catches the common config-drift case where a tenant rotates senders without updating `CommsProviderInstance.config`.
- Permanent-vs-transient classification covers Twilio's documented permanent error codes plus RCS-specific ones (63003 channel not supported by recipient, 63007 sender not registered, 63031 rich content rejected by device).
- YAML manifest `imports/packages/comms_providers/twilio_rcs/provider.yaml` ships with `status: incomplete` + clear `missing:` list for v2 work.
- Tests in `tests/unit/messaging/test_twilio_rcs.py` mirror the WhatsApp test shape.

**Messaging track — still deferred:**
- **Signal via signal-cli** — needs sidecar container + persistent-volume deploy pattern; out of scope without infra changes.
- **iMessage for Business** — blocked on Apple BCSP partner approval (4-8 weeks). YAML manifest can be drafted any time; provider can't go live without partner credentials.
- **WhatsApp + RCS template approval workflow** — admin UI + DB tracking for Meta/carrier-approved templates. Per-tenant template registry. Same shape would apply to both WhatsApp and RCS providers; ship together.

**Voice track — Phase 1 of voice started 2026-04-26 (this PR): agent-to-agent voice in a single LiveKit room as a test/demo for the inbound stack.**

The reasoning: agent-to-agent in-room voice exercises ~70% of the
inbound call-center pipeline (LiveKit room + STT + LangGraph executor +
TTS + VAD-driven turn-taking) without needing telephony provisioning.
It also doubles as a public-facing launch demo (two agents have a real
voice conversation, a human listens in via browser).

**What this slice ships:**

- `modules/livekit/agent_worker.py` — entrypoint now supports two
  dispatch modes:
  - **Auto-dispatch** (existing): room name parsed
    `{eco}:{agent}:{session}`, one agent per room. 1:1 user-agent voice
    is unchanged.
  - **Explicit dispatch** (new): when the LiveKit Agent Dispatch API
    sends a job with JSON metadata containing `agent_slug` (and
    optionally `is_initiator` + `opening_prompt`), the entrypoint reads
    that instead of parsing the room name. Lets multiple agents share
    a single room as distinct framework-managed participants.
  - New helper `resolve_dispatch_context(ctx)` encapsulates the
    precedence (metadata wins over room-name).
  - Multi-agent room marker: rooms named
    `{eco}:agent-conversation:{session}`. The string `agent-conversation`
    in the second segment signals "metadata-driven dispatch expected here."
  - Initiator agent speaks `opening_prompt` at start to seed the
    conversation; the other waits for incoming audio.

- `modules/livekit/room_manager.py` — new
  `LiveKitRoomManager.create_agent_conversation_session(...)` method:
  - One shared LiveKit room.
  - One shared `Conversation` row tagged
    `metadata.kind="agent_conversation"` so downstream code can recognize
    multi-agent voice conversations.
  - Two `VoiceSession` rows (one per agent), both linked to the shared
    `Conversation`.
  - Two explicit-dispatch jobs sent through the LiveKit Agent Dispatch
    API, each carrying the right per-agent metadata.
  - One read-only listener token (`can_publish=False`) for browser
    spectating.
  - Best-effort dispatch — if the LiveKit Agent Dispatch API fails, the
    DB rows are still created and the listener token issued so the
    caller can retry the dispatch separately. The error is surfaced in
    the response.

- `modules/api/voice_livekit.py` — new endpoint
  `POST /api/voice/livekit/agent-conversation`:
  - Body: `{agent_a_id, agent_b_id, opening_prompt, metadata?}`.
  - Auth: requires JWT + `X-Ecosystem-ID` header + ecosystem membership.
  - Returns the listener token, room name, conversation id, both
    session ids, and the dispatch status flag.
  - Both agents must belong to the same ecosystem and have
    `voice_enabled=True`.

- Tests at `tests/unit/livekit/test_agent_to_agent_voice.py`:
  - Worker entrypoint helpers: `parse_room_name`, `is_multi_agent_room`,
    `resolve_dispatch_context` (metadata vs room-name precedence; bad
    metadata falls back gracefully; missing metadata fields fill from
    room name).
  - Room-manager method: shared room created, distinct sessions per
    agent, listener token is read-only, dispatch metadata carries
    correct initiator flag, refusal cases (same-agent-twice, inactive
    ecosystem, missing agent, voice-disabled agent), best-effort
    dispatch failure path leaves rows in place and surfaces the error.

**What's intentionally NOT in this slice (follow-ups in priority order):**

1. **Frontend listener UI.** Backend ships first so the dispatch flow
   can be exercised via curl + verified live. Browser-side composition
   reuses existing `frontend/src/components/voice/livekit/*` and the
   game-chat dual-channel visualizer; that's a separate PR.
2. **Sophisticated turn-taking.** Today: VAD-driven via livekit-agents
   defaults. Both agents may occasionally try to speak at the same time.
   A small coordinator pattern (yield-on-speech-detected) would tighten
   this; deferred until we observe the actual behavior live.
3. **Attribution refinement.** Both agents share one `Conversation`
   row; each writes its own turns as itself, but the LangGraph
   context for each agent treats the other agent's TTS-then-STT'd
   audio as a "user" message. The transcript will show
   user/agent/user/agent alternating, which is muddled. Cleanest fix
   is a typed sender role for "peer agent" inside the conversation
   — overlaps with the multi-agent authoring initiative's
   `RoutingDecision` work and should be coordinated with that.
4. **Twilio webhook → LiveKit bridge.** The actual telephony glue. The
   agent-to-agent path validates the LangGraph + STT + TTS + LiveKit
   pipeline without telephony. The Twilio bridge is the next chunk
   after this validates.
5. **Production deployment hardening.** The current `livekit-agents`
   container runs one worker process. For sustained agent-to-agent
   workloads, that process must accept explicit dispatches (verified
   working in dev) and the container may need to scale to multiple
   replicas under heavier load. Operational tuning is post-launch.

**Operator notes:**
- Requires `LIVEKIT_API_KEY` + `LIVEKIT_API_SECRET` set in the API
  container's environment for the dispatch flow to work.
- Both agents must have `voice_enabled=True` and a configured
  `voice_id` (or ecosystem-level default) for TTS to function.
- The `livekit-agents` container must be running and connected to the
  LiveKit server.
- For verification: `curl -X POST .../api/voice/livekit/agent-conversation`
  with two agent ids in the same ecosystem; check the response
  `dispatched=true`; confirm two participants appear in LiveKit's room
  view; connect a browser to the listener token and listen.



## TL;DR

Two whole categories that LaborForge is missing today:

1. **Universal messaging** — WhatsApp Business API, Telegram, Signal, RCS, iMessage for Business. WhatsApp alone is 2B+ users; in most non-US markets it IS the comms layer. All shipped through one generalized `send_message(channel, ...)` MCP tool, multiple providers per tenant supported via the Phase 0 routing layer.
2. **Inbound voice / AI call center** — agents that answer calls, hold real conversations, transfer/escalate, post-call summarize. The voice infra (LiveKit + ElevenLabs ConvAI + OpenAI Realtime + Deepgram) is already half-wired; Phase 1 builds the agent-facing tooling, the call-state machine, and the compliance framework.

## Why this is Phase 1

Both categories are 2026 table-stakes for an agent platform. AI call centers are one of the largest commercial deployments of agent tech right now; messaging platforms are universal. Earlier rollout planning lazily deferred both. Don't repeat that mistake.

## Goals

### Messaging track

- Build `BaseMessagingProvider` and ship 5 concrete providers (WhatsApp, Telegram, Signal, RCS, iMessage).
- Single agent-facing MCP tool `send_message(channel, to, body, ...)` with optional `provider` override.
- Webhook ingress for inbound on every provider.
- Template approval workflow for WhatsApp / RCS.
- TCPA / GDPR / opt-out enforcement framework.

### Voice track

- Build agent-facing MCP tools for inbound call handling, transfer, hold, conferencing, recording.
- Full conversational IVR replacement: agent answers, has a real conversation in the caller's language, books actions, escalates when appropriate.
- Real-time transcript + sentiment streaming during the call.
- Post-call disposition codes + LLM-generated summary.
- TCPA-compliant outbound campaign primitives (time-of-day windows, DNC scrubbing, opt-out keyword handling).

## Non-goals (Phase 1)

- No call queues / ACD beyond simple round-robin escalation. (Phase 5+ if demand.)
- No CRM integration during call beyond what existing MCP tools provide. (Tenants wire CRM via existing patterns.)
- No outbound *campaign* automation (cold-call lists, retry trees, voicemail detection). The primitives ship; the orchestrator is a separate workflow project.
- No fraud detection / Pindrop integration. (Phase 5+ if demand.)
- No video calls (Twilio Video, LiveKit video tracks). Audio only.

## Definition of Done

### Messaging providers (each, applied per provider)

| # | Item | How to verify |
|---|---|---|
| 1 | `BaseMessagingProvider` subclass implements all abstract methods | mypy / type-check passes |
| 2 | Provider YAML in `imports/packages/comms_providers/<name>/provider.yaml` declares capabilities, secrets, supported_purposes, cost_model, rate_limits, compliance | YAML schema validation passes; seeder reads it |
| 3 | Webhook ingress works end-to-end | Real test message sent to provider's number lands in a Conversation in the DB |
| 4 | Template approval workflow (WhatsApp/RCS only) | Admin can submit a template; approval status tracked; approved templates show in the agent's send-template flow |
| 5 | Per-tenant rate limits + cost guard wired via Phase 0 framework | Forced-rate test trips the rolling-rate guard |
| 6 | Smoke test in `tests/smoke_test_messaging_<provider>.py` | Sends a real test message via sandbox cred + inbound webhook simulated |
| 7 | Compliance bindings declared and enforced (TCPA opt-out keywords, etc.) | Send to a STOP'd number → declined; verify per-jurisdiction TCPA window |

### Inbound voice (overall)

| # | Item | How to verify |
|---|---|---|
| 1 | `handle_inbound_call`, `transfer_call`, `place_call_on_hold`, `add_to_call`, `end_call`, `get_live_transcript` MCP tools shipped | Each callable from the agent runtime |
| 2 | Inbound test number routes to the test ecosystem's agent, agent picks up, conversation runs, ends with disposition + summary | End-to-end test |
| 3 | Real-time transcript persisted to `messages` table during the call | Transcript visible in conversation UI mid-call |
| 4 | Warm-transfer to a human number works | Test call → "transfer me" → caller is on hold → callee answers → 3-way bridge → agent leaves |
| 5 | Cold-transfer works | Same, no agent-on-line, just hand-off |
| 6 | TCPA / DNC framework wired and enforced for outbound campaigns | Forced-DNC test → call refused with TCPA reason in event log |
| 7 | Recording (with consent) ships transcribed + linked to conversation | Audio retrievable; transcript + audio aligned by timestamp |
| 8 | Smoke test in `tests/smoke_test_voice_inbound.py` | Inbound call handled end-to-end |

## Deliverables — Messaging track

### `BaseMessagingProvider`

```python
# modules/messaging_providers/base.py
class BaseMessagingProvider(ABC):
    name: str           # 'twilio_whatsapp', 'telegram', 'signal_cli', etc.
    channel: str        # 'whatsapp' | 'telegram' | 'signal' | 'rcs' | 'imessage' | 'sms'

    @abstractmethod
    async def send_message(
        self,
        to: str,
        body: str,
        *,
        media: Optional[List[MediaAttachment]] = None,
        template: Optional[TemplateSpec] = None,
        in_reply_to: Optional[str] = None,
        idempotency_key: str,
    ) -> SendResult: ...

    @abstractmethod
    async def health_check(self) -> ProviderHealthStatus: ...

    @abstractmethod
    def required_secrets(self) -> List[str]: ...

    @abstractmethod
    def supported_capabilities(self) -> Set[str]: ...

    async def parse_inbound_webhook(self, headers, body) -> Optional[InboundMessage]:
        return None
```

`MediaAttachment` supports image, video, audio, document with size limits per provider. `TemplateSpec` carries a template name + variable bindings — used by WhatsApp and RCS only.

### Provider 1 — WhatsApp via Twilio Conversations

**Effort**: 3-4 days

**Why Twilio first**: existing Twilio creds, fastest to ship, lets us validate the abstraction. Switch to Meta WA Cloud API (3-5× cheaper at scale) is a Phase 4+ optimization.

**Library**: `twilio` Python SDK (likely already a dep).

**Capabilities**:
- `messaging.send` (freeform within 24-hour customer-service window)
- `messaging.send_template` (outside window, requires Meta-approved template)
- `messaging.send_media` (images, videos, documents up to 100MB per Twilio)
- `messaging.receive_webhook` (Twilio inbound webhook)
- `messaging.delivery_receipts` (sent/delivered/read receipts)

**Compliance**:
- Templates must be pre-approved by Meta. Track approval status in DB.
- Honor STOP / opt-out keywords automatically.
- BAA available (HIPAA-eligible) — declare in YAML.

**File layout**:

```
modules/messaging_providers/
  __init__.py
  base.py                           # BaseMessagingProvider
  factory.py                        # get_messaging_provider(ecosystem_id, channel, purpose=...)
  twilio_whatsapp.py                # this provider
  template_approval_service.py      # cross-cuts WhatsApp + RCS

imports/packages/comms_providers/twilio_whatsapp/provider.yaml
```

**YAML**:

```yaml
name: twilio_whatsapp
channel: whatsapp
display_name: "WhatsApp via Twilio"
status: incomplete
missing:
  - meta_template_approval_workflow_ui
  - inbound_media_download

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
  webhook_url: { type: string, description: "Public URL Twilio posts inbound to" }
  default_template_namespace: { type: string, optional: true }

supported_purposes: [transactional, notifications, bulk]

cost_model:
  unit: per_message
  estimated_cost_usd:
    template_marketing: 0.06
    template_utility: 0.012
    template_authentication: 0.005
    freeform_24h_window: 0.005

rate_limits:
  per_second: 80
  per_day: 100_000

compliance:
  - tcpa
  - gdpr
  - whatsapp_template_approval_required
  - hipaa_baa_eligible
```

### Provider 2 — Telegram Bot API

**Effort**: 1-2 days

**Library**: `python-telegram-bot` (mature, async).

**Capabilities**:
- `messaging.send`
- `messaging.send_media`
- `messaging.receive_webhook`
- `messaging.inline_keyboard` (Telegram-specific; declare as optional capability)
- `messaging.send_voice_note` (Telegram-specific)

**Auth**: Bot token from @BotFather, per tenant.

**Compliance**: GDPR. No template approval needed (no equivalent of WhatsApp 24-hour window).

### Provider 3 — Signal via signal-cli

**Effort**: 2-3 days

**Why this exists**: Privacy-required channel for tenants whose use cases need end-to-end encryption — journalism, healthcare, legal, public-sector, NGO. Self-hosted via `signal-cli` (no SaaS dependency), so tenants in jurisdictions or sectors that can't accept third-party message-handling can still use it.

**Library**: `signal-cli-rest-api` running in a sidecar container. We deploy `signal-cli` ourselves; no SaaS dependency.

**Capabilities**:
- `messaging.send`
- `messaging.send_media`
- `messaging.receive_webhook` (via long-poll loop, not push)
- `messaging.disappearing_messages` (Signal-specific)

**Auth**: Phone number registered as a Signal account, per tenant. Registration flow includes SMS verification — capture in setup UI.

**Compliance**: HIPAA BAA-eligible (because we self-host). GDPR. Strong privacy positioning.

**Operational note**: signal-cli sidecar needs persistent volume for the local Signal account state. Document the deploy pattern.

### Provider 4 — RCS via Twilio (or Google RCS Business Messaging)

**Effort**: 2-3 days

**Library**: Twilio's RCS API, or Google's RCS Business Messaging directly.

**Capabilities**:
- `messaging.send`
- `messaging.send_template` (RCS rich cards, suggested replies, suggested actions)
- `messaging.send_media`
- `messaging.receive_webhook`

**Compliance**: TCPA, GDPR.

**Why this matters**: RCS is becoming the default on Android (Google has shipped it; carrier rollout near-complete in US). For Android-heavy audiences, RCS replaces SMS for richness without the 24-hour-window constraint of WhatsApp.

### Provider 5 — iMessage for Business

**Effort**: 1-2 days code, **4-8 weeks Apple BCSP partner approval**

**Library**: Sunshine Conversations (Zendesk-owned) or Sendbird as the BCSP partner.

**Capabilities**:
- `messaging.send`
- `messaging.send_media`
- `messaging.send_template` (Apple's "interactive messages")
- `messaging.receive_webhook`

**Compliance**: Apple Business Communication policy. GDPR. CCPA.

**Critical**: Apple BCSP partner approval is a multi-week process. **Start the paperwork during Phase 0**, not when Phase 1 engineering starts.

### Agent-facing MCP tool

```python
# modules/mcp_servers/communication/server.py

@mcp_tool(
    name="send_message",
    description=(
        "Send a message via any configured messaging channel. "
        "The channel parameter selects WhatsApp/Telegram/Signal/RCS/iMessage/SMS. "
        "Provider routing is per-tenant; use 'provider' to override."
    ),
)
async def send_message(
    self,
    *,
    channel: Literal["whatsapp", "telegram", "signal", "rcs", "imessage", "sms"],
    to: str,
    body: str,
    media_urls: Optional[List[str]] = None,
    template_name: Optional[str] = None,
    template_variables: Optional[Dict[str, str]] = None,
    in_reply_to: Optional[str] = None,
    purpose: Optional[str] = None,           # routes via tenant comms_preferences
    provider: Optional[str] = None,          # explicit provider override
    agent_id: Optional[int] = None,
    ecosystem_id: Optional[int] = None,
) -> Dict[str, Any]: ...
```

`list_messages`, `reply_to_message`, `mark_read` follow the same shape.

### Compliance framework (TCPA / GDPR / opt-out)

New module `modules/comms/compliance/`:

```
modules/comms/compliance/
  __init__.py
  tcpa.py                 # time-of-day windows, DNC list, STOP keyword auto-handling
  gdpr.py                 # opt-in tracking, erasure-on-request
  opt_out_registry.py     # per-tenant opt-out list, queryable from any provider
```

Every provider's `send_message` calls the compliance framework before dispatch. If the recipient is on the opt-out list, declined. If TCPA window is violated, declined with `tcpa_window_violation` event.

DB:

```sql
CREATE TABLE comms_opt_out (
    id BIGSERIAL PRIMARY KEY,
    ecosystem_id INTEGER NOT NULL REFERENCES ecosystems(id) ON DELETE CASCADE,
    contact VARCHAR(256) NOT NULL,        -- E.164 phone, email, telegram username, etc.
    channel VARCHAR(32),                  -- nullable; null = all channels
    reason VARCHAR(64),                   -- 'stop_keyword' | 'gdpr_request' | 'tcpa_dnc' | 'manual'
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (ecosystem_id, contact, channel)
);
```

## Deliverables — Inbound voice track

### Architecture

The existing `modules/voice/` has TraditionalVoiceMode and RealtimeVoiceMode. Inbound voice extends these with a call-state machine.

```
modules/voice/
  inbound/
    __init__.py
    call_handler.py       # PhoneCallHandler — orchestrates the call lifecycle
    state_machine.py      # CallState enum + transitions
    transcript_stream.py  # real-time transcript persistence
    transfer_service.py   # warm/cold transfer + conferencing
  outbound/                # existing
  voice_mode.py            # existing
```

### Call state machine

```
incoming → answering → in_conversation
                         → on_hold
                         → conferencing
                         → transferring (warm | cold)
                         → ended
                              → disposition_recorded → summarized
```

Persisted to `phone_sessions` (existing table extended).

### MCP tools (agent-facing)

All take `call_id` as the primary key (the active phone session ID).

```python
async def handle_inbound_call(call_id: str, *, opening_text: Optional[str] = None) -> Dict
async def transfer_call(call_id: str, to_number: str, mode: Literal["warm", "cold"]) -> Dict
async def place_call_on_hold(call_id: str, hold_audio_url: Optional[str] = None) -> Dict
async def add_to_call(call_id: str, additional_number: str) -> Dict     # conference
async def end_call(call_id: str, disposition: str, notes: Optional[str] = None) -> Dict
async def get_live_transcript(call_id: str, since_offset_ms: Optional[int] = None) -> Dict
```

`disposition` is one of a tenant-configurable list; defaults: `resolved`, `escalated_to_human`, `callback_requested`, `caller_disconnected`, `agent_unable`, `voicemail_left`, `do_not_call_added`.

### Real-time transcript

While the call is in progress, Deepgram streaming STT emits partial + final transcripts. Each final transcript line is persisted to `messages` immediately, so the agent reasoning loop has full mid-call context. Speaker diarization (caller vs agent) supported.

### Post-call summary + disposition

On `end_call`, an LLM call generates:
- 2-3 sentence summary
- Action items extracted (if any)
- Sentiment trajectory (start → end)
- Suggested next steps

Stored in `phone_sessions.post_call_summary` JSONB column.

### Outbound campaign compliance primitives

(Not the campaign orchestrator — just the safety primitives.)

```
modules/voice/compliance/
  __init__.py
  tcpa_calling_hours.py    # per-recipient timezone, default 8am-9pm local
  dnc_check.py              # National DNC + tenant-internal DNC list
  consent_capture.py        # opt-in tracking for outbound campaigns
```

`make_phone_call` (existing outbound MCP tool) extended to call these checks. Refusals emit `TCPA_VIOLATION_BLOCKED` event with reason.

### Library choices

| Component | Library | Rationale |
|---|---|---|
| Telephony provider | Twilio (existing) + Bandwidth (Phase 1.5 alternate) | Twilio wired; Bandwidth is the cheaper-at-scale alternative |
| Real-time STT | Deepgram (existing) | Best WER + lowest latency for streaming |
| TTS | ElevenLabs (existing) | Voice quality + custom voices |
| Realtime mode | OpenAI Realtime + ElevenLabs ConvAI (existing) | Both wired; per-tenant choice |
| Conferencing | Twilio Conference + LiveKit Rooms | Twilio for PSTN-side; LiveKit for browser-side |
| TCPA DNC | Direct API to National DNC + per-tenant Redis cache | No third-party vendor |

### Cost model for voice

| Component | Cost |
|---|---|
| Twilio inbound minute | ~$0.0085/min |
| Twilio outbound minute (US) | ~$0.013/min |
| Deepgram streaming | ~$0.0043/min (Nova-2 model) |
| ElevenLabs TTS | ~$0.10/1k chars (Flash v2) |
| OpenAI Realtime | ~$0.06/min input, ~$0.24/min output |
| ElevenLabs ConvAI | ~$0.18/min combined |

A typical 5-minute customer-service call: ~$0.50-1.50 depending on Realtime vs Traditional mode. Per-minute cost guard via Phase 0 framework.

## Compliance — full list per provider

| Provider | TCPA | GDPR | HIPAA BAA | Other |
|---|---|---|---|---|
| Twilio WhatsApp | ✓ | ✓ | ✓ | WhatsApp template approval |
| Telegram | — | ✓ | — | None |
| Signal (self-hosted) | — | ✓ | ✓ | None |
| RCS | ✓ | ✓ | TBD | Carrier rules vary |
| iMessage for Business | — | ✓ | — | Apple BCSP rules |
| Voice (Twilio) | ✓ | ✓ | ✓ | Per-state recording consent |

## Test strategy

1. **Unit tests** per provider for `send_message`, `health_check`, webhook parsing. Stubbed HTTP.
2. **Integration tests** with sandbox credentials (Twilio sandbox WA, Telegram bot in test channel, Signal local install, etc.). One real-message round-trip per provider.
3. **Compliance tests**:
   - Send to opted-out contact → declined.
   - Send during TCPA prohibited hours → declined.
   - STOP keyword from inbound message → contact added to opt-out list automatically.
4. **End-to-end smoke**: `tests/smoke_test_messaging_<provider>.py` per provider; runs the round-trip via `ClaudeCodePlatformClient`.
5. **Voice end-to-end**: `tests/smoke_test_voice_inbound.py` places a real test call through Twilio test credentials, asserts agent answers, conversation runs, disposition recorded.

## Lead-time items (start during Phase 0)

| Item | Lead time |
|---|---|
| WhatsApp Business API approval (via Twilio or Meta direct) | 1-2 weeks |
| iMessage for Business / Apple BCSP partner approval | 4-8 weeks |
| Phone number procurement (per market) | 1 day to 2 weeks |
| Signal phone-number registration | 1 day |
| Twilio RCS sender registration | 1-2 weeks |
| TCPA / DNC list access | 1 day |

## Estimate breakdown

### Messaging track

| Item | Effort |
|---|---|
| `BaseMessagingProvider` + factory + routing integration | 1 day |
| Twilio WhatsApp provider | 3-4 days |
| Telegram provider | 1-2 days |
| Signal provider (incl. signal-cli sidecar setup) | 2-3 days |
| RCS provider | 2-3 days |
| iMessage for Business provider | 1-2 days code (gated on BCSP approval) |
| `send_message` MCP tool + receive-webhook routing | 1 day |
| Template approval workflow (WA + RCS) | 1 day |
| Compliance framework (TCPA / GDPR / opt-out registry) | 1-2 days |
| Tests (unit + integration + smoke per provider) | 2 days |
| **Subtotal** | **~14-19 days** |

### Inbound voice track

| Item | Effort |
|---|---|
| Call state machine + `PhoneCallHandler` | 2 days |
| `handle_inbound_call`, `end_call`, `get_live_transcript` MCP tools | 1 day |
| Transfer service (warm + cold) | 1 day |
| Hold + conferencing | 1 day |
| Real-time transcript streaming + persistence | 1 day |
| Post-call summary + disposition | 0.5 day |
| TCPA / DNC / consent compliance primitives for outbound | 1-2 days |
| Recording + transcript pipeline (with consent capture) | 1 day |
| Smoke test (real test call round-trip) | 0.5 day |
| **Subtotal** | **~9-11 days** |

### Combined

If parallelized: max(messaging, voice) = ~14-19 days
If serialized: ~23-30 days

Recommended: parallelize. Two contributors, one per track.

## What ships incomplete (clearly marked)

If any provider can't reach all 7 Definition-of-Done items by the end of Phase 1, it ships with `status: incomplete` in YAML and a `missing: [...]` list. Examples of likely-incomplete-on-day-1 items:

- iMessage for Business — Apple BCSP approval may not be granted in time. Provider lands in code with `status: incomplete; missing: [bcsp_partner_approval]`. Seeder logs and skips.
- WhatsApp template-approval UI — backend works, admin UI may be deferred. `missing: [template_approval_admin_ui]`.

The discipline holds: agents see only `status: complete` providers in routing.

## Open questions

- **Telegram bot vs user-bot**: Telegram has both bot accounts and user accounts (via TDLib). Bots are 95% of cases; flagging that user-bots exist for niche scenarios but are out of scope.
- **WhatsApp Business vs Cloud API**: BSP-managed (Twilio) vs direct Cloud API. Phase 1 ships BSP; Phase 4+ optimization considers direct Cloud API for ~70% cost reduction at scale.
- **Signal account-per-agent vs account-per-tenant**: For privacy isolation, agents COULD have their own Signal phone numbers. Operationally expensive (each needs SMS verification). Default: one Signal number per tenant; agents share it.
- **RCS fallback to SMS**: When recipient doesn't have RCS, fall back to SMS automatically? Twilio supports this. Default: yes, with cost-model awareness (RCS messages cost differently than SMS).
- **Voice recording consent**: Per-state law varies (one-party vs all-party consent states). Default: announce recording at call start in all-party states; tenant can override per their legal review.

## What to do BEFORE starting code

1. **Start the lead-time items today.** WhatsApp + iMessage paperwork.
2. **Pick the anchor tenant** — who's the first customer using these capabilities? Their use case shapes which provider per channel ships first.
3. **Confirm signal-cli operational pattern** with infra — do we have a place to run a sidecar with persistent volume?
4. **Confirm Twilio account is on the right plan** for RCS + Conversations + Media Streams.
5. **Get TCPA / DNC list access** — register for the National DNC API.
