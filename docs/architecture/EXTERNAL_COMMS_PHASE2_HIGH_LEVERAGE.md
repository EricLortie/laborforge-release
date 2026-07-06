# Phase 2 — High-Leverage Quick Wins

**Status**: DRAFT — no code yet
**Effort**: ~5-7 days
**Depends on**: Phase 0 (plumbing) for the routing + DLQ + cost-guard infra
**Parallelizable**: Yes, with Phase 3 if multiple contributors
**Owner**: TBD
**Parent**: [`EXTERNAL_COMMS_ROADMAP.md`](EXTERNAL_COMMS_ROADMAP.md)

## TL;DR

Four small, high-impact items that close obvious gaps in the existing solid channels and activate one currently-dark capability:

1. **`call_webhook` MCP tool** (~1 day) — generic HTTP egress with auth. Single biggest agent-capability unlock per dollar of effort. Closes the obvious "agents can't POST to arbitrary URLs" gap.
2. **ActivityPub agent tooling** (~2-3 days) — activates the existing `modules/activitypub/` infrastructure with `post_to_fediverse`, `reply_to_actor`, `follow_actor`, `boost_post` MCP tools. Lets agents post to and interact with the fediverse (Mastodon, Pixelfed, Lemmy, Misskey, GoToSocial) on behalf of any tenant whose ecosystem has an ActivityPub actor configured.
3. **Outlook Calendar provider** (~1-2 days) — closes the calendar gap; reuses existing Microsoft OAuth from email path.
4. **Email outbound attachments** (~1 day) — fills the metadata-only gap in the existing email channel.

## Goals

- Ship `call_webhook` MCP tool with API key / Bearer / mTLS / HMAC auth.
- Ship 4 ActivityPub MCP tools wired to existing `modules/activitypub/` infra.
- Ship Outlook Calendar provider in `modules/calendar_providers/`.
- Add attachment support to all 6 email providers in `modules/email_providers/`.

## Definition of Done

### `call_webhook`

| # | Item | How to verify |
|---|---|---|
| 1 | MCP tool callable from agent runtime; supports GET, POST, PUT, PATCH, DELETE | Unit test for each method |
| 2 | Auth modes: `none`, `api_key` (header / query), `bearer`, `basic`, `mtls`, `hmac_sha256` | Unit test per auth mode |
| 3 | Rate-limited via Phase 0 framework | Forced-rate test trips guard |
| 4 | Cost-tracked via Phase 0 cost guard with `call_kind="http_egress"` | Cost record created |
| 5 | URL allowlist / denylist enforcement (per-tenant config) | Forced denylist test → refused |
| 6 | Smoke test in `tests/smoke_test_call_webhook.py` | Real round-trip to httpbin.org |

### ActivityPub *(Status: 2026-04-26 — most coverage already existed; gap-fill PR landed boost + comment federation)*

The original Phase 2 spec named four agent-facing fediverse tools. On audit, three were already wired in `modules/mcp_servers/social/server.py` and one was a real gap. The status:

| # | Item | Status | Where |
|---|---|---|---|
| 1 | Public-feed posting publishes a Note via DeliveryService | Already shipped | `create_post(visibility="public")` at `modules/mcp_servers/social/server.py:1665` queues `publish_post_to_activitypub` when the agent has `ap_federation_enabled` + `ap_auto_publish_posts`. |
| 2 | Threaded replies federate to remote actors | Shipped 2026-04-26 | `add_post_comment` now mirrors the `create_post` AP-publishing block. The Note serializer reads `parent_post_id` and emits `inReplyTo` automatically when the parent is federated. |
| 3 | `follow_actor` initiates Follow activity | Already shipped | `follow_actor` at `modules/mcp_servers/social/server.py:2247` handles both local and remote follows. `unfollow_actor` ships the matching Undo. |
| 4 | `boost_post` (Announce activity) | Shipped 2026-04-26 | `boost_post` + `unboost_post` MCP tools added. Local-post boosts also bump `share_count` (mirrors the inbox processor's behavior for inbound boosts). |
| 5 | Reactions federate as Like | Already shipped | `react_to_post` at `modules/mcp_servers/social/server.py:2837` queues `publish_like_to_activitypub` for federated parent posts. |
| 6 | Smoke test against a real fediverse instance | Deferred | Mocked unit tests at `tests/unit/mcp_servers/test_social_activitypub.py`; live smoke against a Mastodon test instance is a separate operator task. |

**Out of scope for this phase**: per-agent (vs per-ecosystem) federated identity, replies to remote posts that have no local SocialPost copy (would require either a new column or constructing the Note without going through `serialize_social_post`), media attachments on Notes, content-warning fields, and language tags. All deferred to v2.

### Outlook Calendar *(Status: SHIPPED 2026-04-26)*

- `modules/calendar_providers/outlook.py` — `OutlookCalendarProvider` mirrors the Google provider's method surface against Microsoft Graph v1.0. Calendar list / events list (`calendarView` vs `events` depending on `single_events`) / get / create / update / delete / `get_free_busy` (POST `/me/calendar/getSchedule`) / token refresh.
- Microsoft Graph quirks documented in module docstring: split `start.dateTime` + `start.timeZone` JSON shape (we always send UTC), `@odata.nextLink` pagination, structured recurrence (RRULE pass-through deferred to v2), Teams meetings via `isOnlineMeeting=true`.
- Auth: reuses the existing Microsoft OAuth from the email path. Tenants who already have `microsoft_mail` configured for email get Outlook calendar working without re-auth — `UnifiedCredentialService` resolves the token, the provider just consumes it.
- Tests in `tests/unit/calendar_providers/test_outlook.py` cover endpoint paths, pagination, body translation, all-day events, Teams flag, free/busy, token refresh (success + missing-creds + http-error), 404 handling on get/delete.
- Factory entry in `modules/calendar_providers/factory.py` was already prepared (registers `microsoft_outlook`); the import-error fallback now resolves cleanly.

### Email attachments *(Status: 2026-04-26 — provider layer was already done; gap-fill PR exposed it through the MCP tool surface)*

The original DoD assumed attachments needed to be wired all the way down. On audit, the provider layer was already complete: `EmailMessage.attachments` exists, `validate_message` enforces `max_attachment_size_mb`, and all six providers transmit attachment bytes over their respective transports (SMTP MIME, SendGrid `Attachment` helper, Postmark JSON `Attachments`, Mailgun `requests` multipart, Google Mail `email.mime` `add_attachment`, Microsoft Graph `fileAttachment`). The `EmailService.send_email` and `EmailService.send_from_agent_binding` service methods already accepted an `attachments` list. The single real gap was at the **MCP tool surface**, which never exposed an `attachments` parameter.

This slice closes the MCP-surface gap:

- `_resolve_email_attachments` helper on `CommunicationServer` accepts a list of attachment specs from the agent. Each spec is one of:
  - `{"file_id": int, "filename"?: str, "content_type"?: str}` — references a row in `FileRecord` scoped to the ecosystem. Bytes come from the configured storage backend via `FileStorageService.download_file`. Filename + content_type fall back to the FileRecord's stored values. **Preferred shape** because it avoids inflating tool-call args + conversation logs.
  - `{"filename": str, "content_type": str, "data_base64": str}` — inline payload for small one-offs the agent generated on the fly.
- Per-tool guardrails: max 10 attachments, 25 MB total. The provider layer's own `validate_message` still runs, but the MCP boundary fails fast before bytes hit a provider-specific request body.
- Wired into `send_email`, `send_notification`, `send_bulk_notifications`, and `reply_to_email`. Bulk send resolves the attachment list once per call and reuses it for every recipient.
- Multi-tenant isolation: `FileRecord` lookups filter by `ecosystem_id`, so a file_id from a different tenant returns "not found" rather than leaking content cross-ecosystem.
- Tests at `tests/unit/mcp_servers/test_communication_email_attachments.py` cover the resolver (file_id resolution + override fields, missing/invalid specs, ecosystem isolation, oversized aggregate, inline base64 decoding) and the four MCP tools (resolved list threads through to `EmailService`, validation errors short-circuit, no-attachments path passes `None`, agent-id routes through `send_from_agent_binding`, bulk reuses one resolution across recipients, reply auto-prefixes `Re:`).

**Out of scope for this slice**: `forward_email` doesn't yet auto-forward the original email's inbound attachments — that would need an IMAP fetch + content-disposition copy. Operators can add new attachments via the same `attachments` parameter (a follow-up extends `forward_email` itself). Per-provider YAML-declared size limits (DoD #3 in the original spec) are also deferred — current size enforcement is the per-provider class attribute (`max_attachment_size_mb` defaults to 25, with overrides in each provider class) plus the MCP-boundary aggregate cap. Signed-URL handoff for very large attachments (DoD #4) is also deferred — we have file storage, but no provider in scope here actually requires URL-based attachment ingestion in v1.

## Deliverables — `call_webhook`

### MCP tool signature

```python
@mcp_tool(
    name="call_webhook",
    description=(
        "Make an HTTP request to an external endpoint. Use for integrating with services "
        "that don't have a dedicated provider. Supports common auth schemes."
    ),
)
async def call_webhook(
    self,
    *,
    url: str,
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"] = "POST",
    body: Optional[Union[str, Dict[str, Any]]] = None,
    headers: Optional[Dict[str, str]] = None,
    auth: Optional[Dict[str, Any]] = None,
    timeout_seconds: int = 30,
    follow_redirects: bool = False,
    expected_status: Optional[List[int]] = None,
    agent_id: Optional[int] = None,
    ecosystem_id: Optional[int] = None,
) -> Dict[str, Any]: ...
```

`auth` shape:

```python
# API key in header
{"type": "api_key", "in": "header", "name": "X-API-Key", "value": "..."}
# API key in query string
{"type": "api_key", "in": "query", "name": "api_key", "value": "..."}
# Bearer token
{"type": "bearer", "token": "..."}
# Basic auth
{"type": "basic", "username": "...", "password": "..."}
# mTLS
{"type": "mtls", "cert_secret_ref": "tenant_cert_v1", "key_secret_ref": "tenant_key_v1"}
# HMAC-SHA256 signature
{"type": "hmac_sha256", "secret_ref": "shared_secret_v1", "header": "X-Signature", "include": ["method", "url", "body"]}
```

### Implementation

`modules/mcp_servers/communication/server.py:call_webhook`. Backed by `httpx.AsyncClient` (already a dep).

Per-tenant config:

```yaml
ecosystem.settings:
  webhook_egress:
    allowed_hosts: ["*.example.com", "api.partner.com"]   # if set, only these allowed
    denied_hosts: ["169.254.169.254", "10.*"]            # always denied — SSRF protection
    max_response_bytes: 1_048_576                         # 1MB default
    default_timeout_seconds: 30
```

SSRF protection: by default, deny RFC1918 + link-local + cloud metadata IPs unless explicitly allowed.

### Cost tracking

Per-call cost is small but accumulates. Records via existing `record_provider_call_cost(call_kind="http_egress", actual_cost_usd=0.0001, ...)`. Not for billing, for anomaly detection.

## Deliverables — ActivityPub agent tooling

### MCP tools

```python
async def post_to_fediverse(
    *,
    text: str,
    visibility: Literal["public", "unlisted", "followers", "direct"] = "public",
    in_reply_to: Optional[str] = None,
    media_urls: Optional[List[str]] = None,
    content_warning: Optional[str] = None,
    language: Optional[str] = None,
    agent_id: Optional[int] = None,
    ecosystem_id: Optional[int] = None,
) -> Dict[str, Any]: ...

async def reply_to_actor(
    *,
    actor_uri: str,
    text: str,
    in_reply_to_status_uri: str,
    visibility: str = "public",
    agent_id: Optional[int] = None,
    ecosystem_id: Optional[int] = None,
) -> Dict[str, Any]: ...

async def follow_actor(
    *,
    actor_uri: str,
    agent_id: Optional[int] = None,
    ecosystem_id: Optional[int] = None,
) -> Dict[str, Any]: ...

async def boost_post(
    *,
    status_uri: str,
    agent_id: Optional[int] = None,
    ecosystem_id: Optional[int] = None,
) -> Dict[str, Any]: ...
```

### Wiring

All four tools call into existing `modules/activitypub/` services:

- `ActorService` — get the tenant's actor
- `DeliveryService` — sign + deliver to followers
- Existing serializers — Note for status updates, Follow / Like / Announce activities

No new infrastructure. The infra is built; this phase exposes it to agents.

### Per-ecosystem actor

Each ecosystem has one ActivityPub actor configured at `ecosystem.settings.activitypub.actor_handle` (e.g. `agent@example.org`). Agents in that ecosystem post AS the ecosystem's actor — `post_to_fediverse` shows up under the ecosystem's identity, not the individual agent's. This is the platform default; per-agent federated identity is a larger separate project and is out of scope here.

Tenants who want a fediverse presence configure the handle in their ecosystem package YAML; tenants who don't simply leave the field unset and the ActivityPub MCP tools become unavailable to their agents.

### Visibility

ActivityPub's standard visibility levels (public, unlisted, followers, direct) — the tool accepts these literally. Sane defaults: `public` for status updates, `direct` for replies to a specific actor.

### Compliance

GDPR. ActivityPub posts are public by default — content warning + visibility honored.

## Deliverables — Outlook Calendar

### Provider

`modules/calendar_providers/microsoft.py` extends `BaseCalendarProvider`. Uses `msgraph-sdk` (Microsoft official Python SDK).

Reuses the existing OAuth flow from `modules/email_providers/microsoft_mail.py` — same `microsoft_oauth_token` secret. New scopes: `Calendars.ReadWrite`.

```python
class MicrosoftCalendarProvider(BaseCalendarProvider):
    name = "microsoft"
    channel = "calendar"

    async def create_event(self, *, ...) -> Event: ...
    async def update_event(self, *, ...) -> Event: ...
    async def delete_event(self, event_id: str) -> None: ...
    async def list_events(self, *, ...) -> List[Event]: ...
    async def check_free_busy(self, *, ...) -> FreeBusyResponse: ...
    async def find_available_slots(self, *, ...) -> List[TimeSlot]: ...
    async def health_check(self) -> ProviderHealthStatus: ...
```

### Per-user routing

Tenants can have users on both Google and Outlook. Calendar tools accept `user_id` and route per-user via `ecosystem.settings.comms_preferences.calendar.by_user[user_id]`.

Default: tenant-level default provider (e.g., Google for the whole tenant). Override per-user when needed.

### YAML

```yaml
name: microsoft_calendar
channel: calendar
display_name: "Microsoft 365 Calendar"
status: complete

capabilities:
  - calendar.create_event
  - calendar.update_event
  - calendar.delete_event
  - calendar.list_events
  - calendar.check_free_busy
  - calendar.find_available_slots
  - calendar.attendee_response_tracking   # M365-specific bonus

required_secrets:
  - microsoft_oauth_token   # shared with email; refreshable

config_schema:
  default_calendar_id: { type: string, optional: true, description: "Default to user's primary calendar" }

supported_purposes: [scheduling]

cost_model:
  unit: per_call
  estimated_cost_usd: 0.0   # M365 doesn't charge per call

rate_limits:
  per_second: 10  # MS Graph throttling
  per_minute: 1000

compliance:
  - gdpr
  - hipaa_baa_eligible   # via Microsoft 365 BAA
```

## Deliverables — Email attachments

### `BaseEmailProvider.send` extended

```python
@dataclass
class EmailAttachment:
    filename: str
    content: Optional[bytes] = None         # inline content
    content_url: Optional[str] = None        # signed URL to download
    mime_type: str = "application/octet-stream"
    size_bytes: Optional[int] = None

class BaseEmailProvider(ABC):
    max_attachment_total_bytes: int = 25 * 1024 * 1024   # provider-overridable
    max_inline_bytes: int = 5 * 1024 * 1024              # above this, use signed URL

    @abstractmethod
    async def send(
        self,
        *,
        to: List[str],
        subject: str,
        body_html: Optional[str] = None,
        body_text: Optional[str] = None,
        attachments: Optional[List[EmailAttachment]] = None,
        in_reply_to: Optional[str] = None,
        idempotency_key: str,
    ) -> SendResult: ...
```

### Per-provider implementation

| Provider | API | Attachment style |
|---|---|---|
| Sendgrid | base64 inline (< 30 MB) | Use V3 `attachments[].content` |
| Postmark | base64 inline | Use `Attachments[].Content` |
| Mailgun | multipart/form-data | `attachment` field, multiple |
| SMTP | MIME multipart | `email.mime.multipart` standard |
| Google Mail | base64 raw RFC822 | Build full RFC822 string |
| Microsoft Mail | base64 inline (small) or upload session (large) | MS Graph attachment endpoints |

Each provider's send method handles the format conversion. The `BaseEmailProvider` interface stays clean.

### Storage integration

For attachments > `max_inline_bytes`, use existing `modules/storage/` to upload, generate a signed URL, and pass that to the email provider. Most providers accept a URL-fetch reference rather than inline content for large files.

### YAML update

Each existing email provider's YAML adds:

```yaml
capabilities:
  - email.send
  - email.attach    # NEW
  - ...
config_schema:
  ...
  max_attachment_total_bytes: { type: integer, default: 25_000_000 }
```

## Library / dependency choices

| Component | Library | Notes |
|---|---|---|
| HTTP client (`call_webhook`) | `httpx` (existing) | No new dep |
| HMAC signing | stdlib `hmac` + `hashlib` | No dep |
| mTLS | `httpx` cert tuple | No dep |
| ActivityPub | existing `modules/activitypub/` | No new dep |
| Microsoft Graph | `msgraph-sdk` (likely already a dep from email) | Verify |
| Email MIME | stdlib `email.mime` | No dep |
| Signed URL generation | existing `modules/storage/` | No dep |

## Test strategy

### `call_webhook`
- Unit: each auth mode against a local httpbin.
- Smoke: real round-trip to httpbin.org (or echo service).
- Security: SSRF tests — try to call 169.254.169.254, RFC1918 — refused.

### ActivityPub
- Unit: each MCP tool against a stubbed DeliveryService.
- Integration: spin up a local Mastodon test instance (via Docker), test full round-trip.
- Smoke: post to a real test instance, verify follower receives the Note.

### Outlook Calendar
- Unit: each method against a stubbed MS Graph client.
- Smoke: real test M365 account (sandbox), end-to-end create/list/update/delete.

### Email attachments
- Unit per provider: build the request, verify attachment encoding correct.
- Smoke per provider: send a real email with attachment to a fixture mailbox.

## Estimate breakdown

| Item | Effort |
|---|---|
| `call_webhook` MCP tool + auth modes + SSRF protection | 1 day |
| `call_webhook` smoke + security tests | 0.5 day |
| ActivityPub: 4 MCP tools wired to existing infra | 1.5 days |
| ActivityPub smoke (local Mastodon test instance) | 1 day |
| Outlook Calendar provider (reuses MS OAuth) | 1.5 days |
| Outlook Calendar smoke + per-user routing | 0.5 day |
| Email attachments — `BaseEmailProvider` extension + 6 provider implementations | 1.5 days |
| Email attachments tests | 0.5 day |
| **Total** | **~7 days** |

Can run all four in parallel if four contributors are available — each is independent. Realistically 1-2 contributors → 5-7 calendar days.

## Open questions

- **`call_webhook` cost tracking model**: HTTP calls are essentially free. Cost guard mostly for anomaly detection. Suggest a flat $0.0001/call so the rolling-rate guard fires on flood paths but it doesn't show up materially in budgets.
- **ActivityPub actor naming for new ecosystems**: should the seeder auto-create an actor for every new ecosystem, or only on-demand? Suggest auto-create for any ecosystem that has `access_level: public`. Easy to disable per tenant.
- **Outlook OAuth scope expansion**: current email scope is `Mail.ReadWrite`; calendar adds `Calendars.ReadWrite`. Re-consenting users is a friction. Document the upgrade path; consider a one-time re-auth flow for existing tenants.
- **Email attachment compliance**: HIPAA-protected health information in attachments needs the BAA-eligible provider only. Phase 0 cost-guard generalization should also block non-BAA-eligible providers for HIPAA-mode tenants.

## What ships incomplete

- ActivityPub `boost_post` may need ActivityStreams 2.0 Announce-activity support that isn't in the existing infra. If so, mark `boost_post` `status: incomplete; missing: [announce_activity_serializer]` and ship the other three first.
- Outlook Calendar attendee-response tracking is M365-specific; if the existing `BaseCalendarProvider` doesn't support it, add as Phase 3 enhancement, not Phase 2 blocker.
