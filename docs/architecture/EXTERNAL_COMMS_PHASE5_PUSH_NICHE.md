# Phase 5 — Push Notifications, Fax, File Share

**Status**: DRAFT — no code yet
**Effort**: ~7-10 days
**Depends on**: Phase 0 (plumbing)
**Parallelizable**: With Phase 2, 3, 4
**Owner**: TBD
**Parent**: [`EXTERNAL_COMMS_ROADMAP.md`](EXTERNAL_COMMS_ROADMAP.md)

## TL;DR

Three remaining channels:

1. **Push notifications** (~5-7 days) — APNs (iOS), FCM (Android), Web Push (browser). Fan-out routing because users have devices on all three.
2. **Fax** (~2-3 days) — RingCentral or Documo. Niche but mandatory for civic/legal/healthcare tenants.
3. **Signed-URL file share** (~1-2 days) — agent generates time-limited download links via existing storage backends, sends via configured channel.

## Goals

- `BasePushProvider` abstraction with APNs + FCM + Web Push concrete providers.
- Single `send_push_notification(user_id, title, body, ...)` MCP tool.
- Fan-out routing as the default — one user, multiple devices, multiple platforms.
- Fax provider in `modules/fax_providers/`.
- `share_file(content_id, recipient, channel)` MCP tool generating signed URLs via existing `modules/storage/`.

## Definition of Done

### Push

| # | Item | How to verify |
|---|---|---|
| 1 | `BasePushProvider` shipped; APNs + FCM + Web Push subclasses | All three tested |
| 2 | Per-user device registry | Each user can register multiple devices across platforms |
| 3 | `send_push_notification(user_id, ...)` fans out to all user's registered devices | Test user with iOS + Android + browser receives all three |
| 4 | Per-tenant rate limits + cost guard wired | Forced burst trips guard |
| 5 | Token expiry + invalidation handling | Stale tokens removed automatically |
| 6 | Smoke test passes | Real test push to test devices |

### Fax

| # | Item | How to verify |
|---|---|---|
| 1 | `BaseFaxProvider` + RingCentral provider (or Documo) | Real test fax sent + received |
| 2 | `send_fax(to, document_url)` MCP tool | Tested |
| 3 | Inbound fax webhook routes to a Conversation | Test fax received and parsed |
| 4 | OCR'd text extracted from inbound fax PDFs | OCR result stored alongside the fax |

### File share

| # | Item | How to verify |
|---|---|---|
| 1 | `share_file(content_id, recipient, channel, expires_in)` MCP tool | Generates signed URL, sends via specified channel |
| 2 | Reuses existing `modules/storage/` (S3, Azure Blob, Cloudflare R2) | Works against all 3 storage backends |
| 3 | Time-limited signed URLs | URL expires at configured time |
| 4 | Channel routing — can send via email, WhatsApp, SMS, Signal, etc. | All channels tested |
| 5 | Audit log of who shared what to whom, when, with what expiry | Persisted to dedicated table |

## Deliverables — Push notifications

### `BasePushProvider`

```python
# modules/push_providers/base.py
class BasePushProvider(ABC):
    name: str          # 'apns' | 'fcm' | 'webpush'
    platform: str      # 'ios' | 'android' | 'web'

    @abstractmethod
    async def send(
        self,
        *,
        device_token: str,
        title: str,
        body: str,
        data: Optional[Dict[str, Any]] = None,
        deep_link: Optional[str] = None,
        badge: Optional[int] = None,
        sound: Optional[str] = None,
        idempotency_key: str,
    ) -> SendResult: ...

    @abstractmethod
    async def health_check(self) -> ProviderHealthStatus: ...

    @abstractmethod
    def is_token_invalid_error(self, error: Exception) -> bool: ...
    """Used to mark a device token as expired and stop retrying."""
```

### APNs provider

**Library**: `aioapns`
**Auth**: Provider Auth Key (.p8 file) + Team ID + Bundle ID per tenant.

```yaml
name: apns
channel: push
display_name: "Apple Push Notification Service"
status: complete

capabilities:
  - push.send
  - push.silent_push           # background data delivery
  - push.rich_payload          # iOS 10+ media attachments

required_secrets:
  - apns_auth_key_p8           # the actual .p8 file content
  - apns_team_id
  - apns_bundle_id

config_schema:
  environment: { type: string, default: "production", enum: ["sandbox", "production"] }

cost_model:
  unit: per_push
  estimated_cost_usd: 0.0      # APNs is free

rate_limits:
  per_second: 1000             # very generous

compliance: [gdpr]
```

### FCM provider

**Library**: `firebase-admin` (official)
**Auth**: Service account JSON per tenant.

### Web Push provider

**Library**: `pywebpush` (industry standard)
**Auth**: VAPID keys per tenant (generated once, stored in tenant secrets).

### Device registry

Per-user device tokens persisted to a dedicated table:

```sql
CREATE TABLE user_push_devices (
    id BIGSERIAL PRIMARY KEY,
    ecosystem_id INTEGER NOT NULL REFERENCES ecosystems(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    platform VARCHAR(16) NOT NULL,         -- 'ios' | 'android' | 'web'
    device_token TEXT NOT NULL,
    device_label VARCHAR(128),              -- "Alice's iPhone 15"
    last_active_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    invalidated_at TIMESTAMPTZ,
    UNIQUE (ecosystem_id, user_id, platform, device_token)
);
```

API endpoints (existing `modules/api/users.py` extension) for device registration / deregistration.

### `send_push_notification` MCP tool

```python
@mcp_tool(
    name="send_push_notification",
    description="Send a push notification to a user across all their registered devices.",
)
async def send_push_notification(
    self,
    *,
    user_id: int,
    title: str,
    body: str,
    data: Optional[Dict[str, Any]] = None,
    deep_link: Optional[str] = None,
    badge: Optional[int] = None,
    platforms: Optional[List[str]] = None,        # restrict to subset
    fail_mode: Literal["best_effort", "first_success"] = "best_effort",
    agent_id: Optional[int] = None,
    ecosystem_id: Optional[int] = None,
) -> Dict[str, Any]: ...
```

Default fan-out: one user → all registered devices across all platforms.

### Token invalidation

When a provider returns an "expired token" error (APNs `BadDeviceToken`, FCM `UNREGISTERED`, Web Push `410 Gone`), mark the token invalidated and stop trying.

Background task `cleanup_invalid_push_tokens` runs daily, prunes invalidated tokens older than 30 days.

## Deliverables — Fax

### Why this matters

Civic / legal / healthcare sectors still depend on fax. The brand's public-utility positioning explicitly references civic precedents — fax is part of that operational reality.

Use cases:
- Court filings (most courts still accept fax)
- Healthcare records (HIPAA-compliant fax is the default in many medical practices)
- Government agencies (many gov forms require fax submission)
- Legal services

### Provider — RingCentral OR Documo

**RingCentral** is the dominant US/Canada fax-over-IP provider. **Documo** is a competitor with international coverage.

Phase 5 ships RingCentral first (US-focused). Documo follows if international demand.

**Library**: RingCentral Python SDK (`ringcentral`).

### MCP tools

```python
async def send_fax(
    *,
    to: str,                          # E.164 fax number
    document_url: str,                # PDF URL (signed URL via storage)
    cover_page_text: Optional[str] = None,
    agent_id: Optional[int] = None,
    ecosystem_id: Optional[int] = None,
) -> Dict[str, Any]: ...

async def list_faxes(
    *,
    direction: Literal["inbound", "outbound", "all"] = "all",
    since: Optional[datetime] = None,
    agent_id: Optional[int] = None,
    ecosystem_id: Optional[int] = None,
) -> Dict[str, Any]: ...

async def get_fax(
    *,
    fax_id: str,
    include_document: bool = True,
    agent_id: Optional[int] = None,
    ecosystem_id: Optional[int] = None,
) -> Dict[str, Any]: ...
```

### Inbound fax handling

Webhook from provider → fax PDF stored in `modules/storage/` → OCR'd via existing OCR (Vision MCP server has this capability) → text persisted to a Conversation → agent gets notified.

### YAML

```yaml
name: ringcentral_fax
channel: fax
display_name: "RingCentral Fax"
status: complete

capabilities:
  - fax.send
  - fax.receive
  - fax.cover_page

required_secrets:
  - ringcentral_client_id
  - ringcentral_client_secret
  - ringcentral_username       # phone number
  - ringcentral_password       # or token-based auth
  - ringcentral_extension

config_schema:
  default_caller_id: { type: string, optional: true }

supported_purposes: [civic, legal, healthcare]

cost_model:
  unit: per_page
  estimated_cost_usd:
    inbound: 0.05
    outbound: 0.10

rate_limits:
  per_minute: 10               # provider default

compliance:
  - hipaa_baa_eligible         # RingCentral offers BAA
  - tcpa
```

## Deliverables — Signed-URL file share

### Why this is a comms tool

Tenants frequently need to send files to recipients via email or messaging — receipts, reports, contracts, invoices. Today: agents would have to manually upload to storage, manually generate a URL, manually compose an email. Phase 5 ships a single MCP tool that does all three.

### `share_file` MCP tool

```python
@mcp_tool(
    name="share_file",
    description=(
        "Generate a time-limited signed URL for a file in storage and send it to a recipient "
        "via email, WhatsApp, SMS, or other configured channel."
    ),
)
async def share_file(
    self,
    *,
    content_id: int,                              # existing Content row
    recipient: str,                               # email / phone / handle
    channel: Literal["email", "sms", "whatsapp", "telegram", "signal"],
    expires_in_hours: int = 24,
    message_text: Optional[str] = None,           # accompanying body
    require_password: bool = False,
    password: Optional[str] = None,
    agent_id: Optional[int] = None,
    ecosystem_id: Optional[int] = None,
) -> Dict[str, Any]: ...
```

### Implementation

1. Resolve `content_id` to a stored file via existing `Content` model.
2. Generate signed URL via storage backend (S3/R2/Azure all support time-limited signed URLs natively).
3. Compose message: `message_text` (or default) + URL.
4. Send via the specified channel using the existing provider for that channel.
5. Persist a `file_share_audit` row.

### Audit table

```sql
CREATE TABLE file_share_audit (
    id BIGSERIAL PRIMARY KEY,
    ecosystem_id INTEGER NOT NULL REFERENCES ecosystems(id) ON DELETE CASCADE,
    agent_id INTEGER REFERENCES agents(id),
    user_id INTEGER REFERENCES users(id),
    content_id INTEGER NOT NULL REFERENCES content(id),
    recipient VARCHAR(256) NOT NULL,
    channel VARCHAR(32) NOT NULL,
    signed_url_hash VARCHAR(64) NOT NULL,         -- SHA256 of the URL, not the URL itself
    expires_at TIMESTAMPTZ NOT NULL,
    accessed_at TIMESTAMPTZ,                      -- nullable; set on first access via the URL
    revoked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

### Compliance

- HIPAA: For PHI shares, must use BAA-eligible storage + BAA-eligible channel. Phase 0 cost-guard generalization should enforce this.
- GDPR: signed URL access logged; expiry enforced.
- Configurable expiry caps per tenant (e.g., HIPAA tenant max 24h).

## Library / dependency choices

| Component | Library | Rationale |
|---|---|---|
| APNs | `aioapns` | Async, modern HTTP/2 |
| FCM | `firebase-admin` | Google official |
| Web Push | `pywebpush` | Standard VAPID implementation |
| Fax | `ringcentral` Python SDK | Mature, US-dominant provider |
| Storage signed URLs | existing `modules/storage/` | Already supports S3/R2/Azure |
| OCR (inbound fax) | existing Vision MCP server | Already wired |

## Test strategy

### Push
- Unit per provider against stubbed HTTP.
- Integration: real test devices (iOS sim + Android emulator + browser).
- Token invalidation test: force expired token, verify cleanup.

### Fax
- Unit against stubbed RingCentral.
- Integration: send a real fax to a test number; receive via webhook.
- OCR: send a fax with known content; verify OCR text matches.

### File share
- Unit: signed URL generation per storage backend.
- Integration: end-to-end share via email channel; click URL; verify download.
- Audit: verify all shares logged.

## Estimate breakdown

| Item | Effort |
|---|---|
| `BasePushProvider` + factory | 0.5 day |
| APNs provider | 1 day |
| FCM provider | 1 day |
| Web Push provider | 1 day |
| Per-user device registry + API endpoints | 1 day |
| `send_push_notification` MCP tool with fan-out | 1 day |
| Token invalidation cleanup task | 0.5 day |
| Push smoke tests | 0.5 day |
| `BaseFaxProvider` + RingCentral | 2 days |
| Inbound fax webhook + OCR pipeline | 1 day |
| Fax smoke | 0.5 day |
| `share_file` MCP tool + audit table | 1 day |
| File share tests | 0.5 day |
| **Total** | **~10-11 days** |

If parallelized (push + fax + file-share each by different contributor): ~5 days calendar.

## Lead-time items

- **APNs Auth Key** — generated in Apple Developer portal, immediate.
- **FCM service account** — Firebase console, immediate.
- **Web Push VAPID keys** — generate locally, immediate.
- **RingCentral account** — 1-2 days for setup + fax number provisioning.

## Open questions

- **Per-user push preference**: should users be able to opt out of certain notification categories per-channel? Phase 5 ships all-or-nothing per device; per-category prefs is a UX project.
- **Rich push (images, videos) for APNs/FCM**: requires extra infrastructure (Notification Service Extension on iOS). Phase 5 ships text + data; rich payloads as Phase 6+ if demand.
- **Fax cover page templating**: tenants want branded covers. Phase 5 ships plain text cover; templated covers as bonus or follow-up.
- **File share to recipients without an account**: signed URL works regardless. But how do agents target the right channel for an external recipient? Default: agent supplies email or phone; channel parameter dictates.

## What ships incomplete

- **Web Push browser support**: requires service-worker registration in the frontend. If frontend hasn't wired up service workers, Web Push provider lands `incomplete; missing: [frontend_service_worker_registration]`. APNs and FCM ship complete.
- **Documo (international fax)**: deferred unless international demand surfaces. RingCentral ships complete; Documo as `incomplete; missing: [provider_implementation]` placeholder for the slot.
- **Fax cover page templating**: ships plain-text cover only; rich-template cover as `missing: [cover_page_template_engine]`.

## What this completes

After Phase 5, the comms surface has:

- Email + 6 providers (Phases existing + Phase 2 attachments)
- SMS + Twilio (existing)
- Outbound voice (existing) + Inbound voice / call center (Phase 1)
- Universal messaging × 5 platforms (Phase 1)
- Calendar × 3 providers — Google + Outlook + CalDAV (Phases existing + 2 + 3)
- Chat × 3 providers — Slack + Discord + Teams (Phases existing + 3)
- ActivityPub federation with agent-facing tooling (Phase 2)
- Public social × 5 platforms with fan-out (Phase 4)
- HTTP egress (`call_webhook`) (Phase 2)
- Push notifications × 3 platforms (Phase 5)
- Fax (Phase 5)
- File share via signed URL (Phase 5)

Plus: cross-cutting reliability infra (DLQ, circuit breakers, anomaly detection), provider validation framework, multi-provider routing across all channels, per-channel cost guards, compliance framework (TCPA, GDPR, HIPAA-BAA gating).

That's a complete production-grade comms layer for a 2026 agent platform.
