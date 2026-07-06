# Phase 3 — Chat Parity (Discord, Teams, CalDAV)

**Status**: DRAFT — no code yet
**Effort**: ~5-7 days
**Depends on**: Phase 0 (plumbing). Phase 2 nice-to-have but not strictly required.
**Parallelizable**: With Phase 2 and Phase 5
**Owner**: TBD
**Parent**: [`EXTERNAL_COMMS_ROADMAP.md`](EXTERNAL_COMMS_ROADMAP.md)

## TL;DR

Three integrations, all following the existing-provider paradigm:

1. **Discord** (~1-2 days) — copy the Slack pattern; substitute Ed25519 webhook verification + Discord REST API.
2. **Microsoft Teams** (~2-3 days) — Bot Framework or MS Graph webhooks; reuses Microsoft OAuth from email + Phase 2 calendar.
3. **CalDAV** (~2 days) — civic-sovereignty option for calendar (NextCloud, EteSync, Radicale).

## Goals

Generalize the existing Slack provider pattern into `BaseChatProvider` and ship Discord + Teams against the same interface. CalDAV joins the existing `modules/calendar_providers/` lineup.

After Phase 3, the agent's `send_chat_message(provider, ...)` MCP tool works against Slack, Discord, Teams interchangeably; `create_calendar_event` works against Google, Outlook, OR self-hosted CalDAV.

## Definition of Done

### Discord *(Status: SHIPPED 2026-04-26)*

The original spec called for a `BaseChatProvider` extraction. On audit that abstraction already existed as `BaseCommunicationProvider` in `modules/communication_providers/base.py`, with `SlackCommunicationProvider` already conforming to it and a working factory at `modules/communication_providers/factory.py`. So this slice was just adding Discord to the existing lineup.

- `modules/communication_providers/discord.py` — `DiscordCommunicationProvider` subclasses `BaseCommunicationProvider`. Outbound: REST `POST /channels/{id}/messages` with bot-token auth. Inbound: Ed25519-verified Discord interactions webhooks (slash commands → rendered as `/<command> <option_values>`, message components → rendered as `[component:<custom_id>]`). PING (type 1) and autocomplete/modal types are explicitly ignored at the parser layer.
- Ed25519 verification uses the existing `cryptography` dep (already in `docker/requirements.txt`); no new package required.
- Threading is handled at send time: when the caller passes `thread_id`, we POST to the thread channel id directly (Discord threads are channels under the hood).
- Truncation: messages over Discord's 2000-char content limit are clipped with a `...` marker, and the result metadata flags `truncated: true`.
- Rate-limit handling: HTTP 429 → `record_service_error`, surfaces `retry_after` in the error message; cooldowns and global limits go through the existing `external_service_rate_limiter` wrapper so they share the breaker telemetry.
- Factory registration in `modules/communication_providers/factory.py:_register_default_providers` — Discord is now visible in `list_available_providers()` output for tenant admin UIs.
- Tests in `tests/unit/communication_providers/test_discord.py` cover registration + capability flags, webhook verification (real keypair, missing headers, bad hex, valid + invalid signatures, lowercase headers), inbound parsing (PING / autocomplete / modal_submit ignored, slash commands with and without options + subcommand groups, DM detection, message components, missing channel id, bot-flagged user), and outbound send (success, missing token, thread routing, message_reference for replies, truncation, 429, 4xx, network exception, rate-limiter refusal).

**Real-time Gateway events deferred to v2** — Discord's full message-bus requires a persistent WebSocket connection (Gateway API), which doesn't fit the webhook-driven model the rest of the platform uses. Slash commands cover the agent-invocation use case; ambient channel chatter would need Gateway and is a separate workstream.

### Microsoft Teams

| # | Item | How to verify |
|---|---|---|
| 1 | Teams provider in `modules/communication_providers/teams.py` | Implements `BaseCommunicationProvider` |
| 2 | Bot Framework webhook (or MS Graph) | Inbound message reaches agent |
| 3 | Reuses Microsoft OAuth from Phase 2 calendar (extend scopes) | No new OAuth flow |
| 4 | Threaded conversations + adaptive cards | Adaptive card test renders correctly |
| 5 | Smoke test passes with sandbox tenant | End-to-end |

### Microsoft Teams

| # | Item | How to verify |
|---|---|---|
| 1 | Teams provider in `modules/communication_providers/teams.py` | Implements `BaseChatProvider` |
| 2 | Bot Framework webhook (or MS Graph) | Inbound message reaches agent |
| 3 | Reuses Microsoft OAuth from Phase 2 calendar (extend scopes) | No new OAuth flow |
| 4 | Threaded conversations + adaptive cards | Adaptive card test renders correctly |
| 5 | Smoke test passes with sandbox tenant | End-to-end |

### CalDAV *(Status: SHIPPED 2026-04-26)*

- `modules/calendar_providers/caldav.py` — `CalDAVCalendarProvider` subclasses `BaseCalendarProvider`. Wraps the upstream `caldav` Python library (sync) in `asyncio.to_thread` calls so it doesn't block the event loop. Works against any RFC 4791-compliant server: NextCloud, EteSync, Radicale, SOGo, Baikal, Apple iCloud, Fastmail, Mailfence, mailcow.
- Auth: HTTP Basic with username + app password. The factory's existing OAuth-shaped credential storage is reused — operators store the app password as the `access_token` of an OAuth-shaped credential (`UnifiedCredentialService.set_oauth_tokens`). The provider can also be instantiated directly with an explicit `password` kwarg, which takes precedence over `access_token`. App passwords are strongly preferred over real account passwords (NextCloud "device passwords", iCloud "app-specific passwords", etc.).
- Server URL + username come through `provider_config.provider_config` on the `CalendarProvider` row.
- Calendar IDs are URLs (e.g. `https://cloud.example.com/remote.php/dav/calendars/alice/personal/`) but the provider also accepts calendar *names*, which it resolves against the principal's calendar list.
- Free/busy is computed locally from VEVENT search results rather than via a server-side scheduling extension. Works on every CalDAV server (some don't implement scheduling extensions), at the cost of a few KB of extra bandwidth on those that do.
- Recurrence is iCalendar RRULE strings (the same wire format Google uses). Outlook's structured recurrence is the exception, not the rule.
- Two new deps in `docker/requirements.txt`: `caldav>=1.4.0` and `icalendar>=5.0.0`.
- Factory registration in `modules/calendar_providers/factory.py:_register_default_providers` adds the `caldav` entry alongside `google_calendar` and `microsoft_outlook`.
- Tests in `tests/unit/calendar_providers/test_caldav.py` cover the pure-Python helpers (`_ensure_utc`, `_parse_caldav_dt`, `_serialize_rrule`, `_parse_attendees`), provider construction validation, calendar resolution by URL vs name, list_calendars, list_events with normalization + query filter + max_results + single_events flag + all-day, get_event by URL vs UID + not-found path, delete_event success and failure, get_free_busy busy-slot computation including TENTATIVE handling and CANCELLED filtering, and per-calendar failure returning an empty list rather than blowing up the whole call. Caldav and icalendar libraries are mocked so the tests run without the deps installed.

**What's intentionally not advertised**: VALARM (reminders) and ATTACH (attachments) on VEVENT exist in the spec but server support varies wildly across CalDAV implementations; surfacing them through the dataclass fields would mislead callers. `CAPABILITIES["supports_reminders"]` and `["supports_attachments"]` are `False`. Video conferencing is vendor-specific (Google Meet, Teams, Jitsi) and isn't part of CalDAV. Delegation likewise isn't standardized in the spec.

**Operator setup notes**: Configure a `CalendarProvider` row with `provider_name="caldav"`, `oauth_status="authenticated"`, `provider_config={"server_url": "...", "username": "...", "ssl_verify": true}`, and store the app password via `UnifiedCredentialService.set_oauth_tokens(prefix, OAuthTokens(access_token=app_password))` against the row's `credential_key_prefix`. Tenants who self-host (NextCloud, EteSync, Radicale) can now use the platform without being routed through Google or Outlook.

## Deliverables — Discord

### `BaseChatProvider` extraction

Currently `modules/communication_providers/slack.py` is one-off. Phase 3 first extracts the shared shape:

```
modules/communication_providers/
  base.py                    # NEW — BaseChatProvider
  factory.py                 # NEW — get_chat_provider(ecosystem_id, channel, ...)
  slack.py                   # EXISTING — refactor to subclass BaseChatProvider
  discord.py                 # NEW
  teams.py                   # NEW (Phase 3 second deliverable)
```

`BaseChatProvider`:

```python
class BaseChatProvider(ABC):
    name: str         # 'slack' | 'discord' | 'teams'

    @abstractmethod
    async def send_message(
        self,
        *,
        channel_id: str,                       # e.g. Slack channel ID, Discord channel ID
        body: str,
        thread_id: Optional[str] = None,
        attachments: Optional[List[Attachment]] = None,
        rich_content: Optional[Dict[str, Any]] = None,   # Slack blocks, Discord embeds, Teams cards
        idempotency_key: str,
    ) -> SendResult: ...

    @abstractmethod
    async def list_channels(self) -> List[ChatChannel]: ...

    @abstractmethod
    async def react_to_message(self, message_id: str, emoji: str) -> None: ...

    @abstractmethod
    async def parse_inbound_webhook(self, headers, body) -> Optional[InboundMessage]: ...

    @abstractmethod
    async def health_check(self) -> ProviderHealthStatus: ...
```

### Discord specifics

**Library**: Direct Discord REST API + Ed25519 webhook verification (no full `discord.py` framework needed; the framework is for bots that maintain a websocket — for our use case, REST + webhooks is enough).

```python
class DiscordProvider(BaseChatProvider):
    name = "discord"

    def __init__(self, *, bot_token: str, application_id: str, public_key: str):
        ...

    async def send_message(self, *, channel_id: str, body: str, thread_id: Optional[str] = None, ...):
        # POST https://discord.com/api/v10/channels/{channel_id}/messages
        ...

    async def parse_inbound_webhook(self, headers, body):
        # Verify Ed25519 signature using application's public key
        # Discord sends X-Signature-Ed25519 + X-Signature-Timestamp headers
        ...
```

### YAML

```yaml
name: discord
channel: chat
display_name: "Discord"
status: complete

capabilities:
  - chat.send_message
  - chat.send_rich_content   # Discord embeds
  - chat.threads
  - chat.reactions
  - chat.list_channels
  - chat.receive_webhook
  - chat.slash_commands

required_secrets:
  - discord_bot_token
  - discord_application_id
  - discord_public_key       # for Ed25519 verification

config_schema:
  webhook_url: { type: string, description: "Public URL Discord posts interactions to" }
  default_guild_id: { type: string, optional: true }

supported_purposes: [community, support, alerts]

cost_model:
  unit: per_message
  estimated_cost_usd: 0.0    # Discord doesn't charge

rate_limits:
  per_second: 5      # Discord global rate limit varies; per-route specific
  per_minute: 50

compliance:
  - gdpr
```

## Deliverables — Microsoft Teams

### Bot Framework vs Graph

Two paths:

1. **Bot Framework** — Microsoft's standard bot SDK. Webhooks sent to a bot endpoint; bot can post back, send adaptive cards, handle commands. Mature for Teams.
2. **MS Graph** — direct REST API. Less mature for messaging but better for posting to specific channels without a bot installed.

**Recommended**: Bot Framework for messaging; MS Graph for "post to a channel" admin-style operations.

### Library

`msgraph-sdk` for Graph operations. For Bot Framework, the official `botbuilder-python` SDK works but is heavier. Lighter alternative: direct webhook handling with `botframework-connector`.

### Reuses Phase 2 OAuth

Outlook Calendar (Phase 2) already established Microsoft OAuth in the codebase. Teams adds scopes:

```
Phase 2 scopes: Mail.ReadWrite, Calendars.ReadWrite
Phase 3 adds:   ChatMessage.Send, Chat.ReadWrite, ChannelMessage.Send
```

Re-consent UX flow needed when expanding scopes for existing connections.

### YAML

```yaml
name: microsoft_teams
channel: chat
display_name: "Microsoft Teams"
status: complete

capabilities:
  - chat.send_message
  - chat.send_rich_content   # Adaptive Cards
  - chat.threads             # Teams 'replies'
  - chat.reactions
  - chat.list_channels
  - chat.receive_webhook
  - chat.bot_framework

required_secrets:
  - microsoft_oauth_token
  - bot_framework_app_id
  - bot_framework_app_password

config_schema:
  default_team_id: { type: string, optional: true }

supported_purposes: [enterprise, internal, support]

cost_model:
  unit: per_message
  estimated_cost_usd: 0.0    # M365 doesn't charge per message

rate_limits:
  per_second: 4      # MS Graph + Bot Framework throttling
  per_minute: 30

compliance:
  - gdpr
  - hipaa_baa_eligible
```

## Deliverables — CalDAV

### Why this matters

Provider plurality for the calendar channel. Tenants who self-host (NextCloud, EteSync) or use small-org calendar servers (Radicale, SOGo, Baikal) can't use Google or Outlook — CalDAV is the open standard that interoperates with all of them. Without CalDAV the platform forces every tenant onto Google or Microsoft for calendaring; with it, tenants get the choice.

### Library

`caldav` (community-maintained Python library, mature, NextCloud-tested).

### Provider

```python
# modules/calendar_providers/caldav.py
class CalDAVCalendarProvider(BaseCalendarProvider):
    name = "caldav"

    def __init__(self, *, server_url: str, username: str, password: str, calendar_url: Optional[str] = None):
        ...

    async def create_event(self, ...): ...
    # ... (all BaseCalendarProvider methods)
    async def health_check(self): ...
```

### Per-user config

Unlike Google/Outlook (one OAuth provider with multiple users), CalDAV needs per-user URL + creds:

```yaml
ecosystem.settings.comms_preferences.calendar:
  pattern: purpose_routed
  by_user:
    user_42:
      provider: caldav
      server_url: "https://nextcloud.example.com/remote.php/dav/calendars/alice/"
      credentials_secret_ref: "user_42_caldav_creds"
    user_43:
      provider: google
    user_44:
      provider: caldav
      server_url: "https://etesync.example.com/dav/"
      credentials_secret_ref: "user_44_caldav_creds"
```

### YAML

```yaml
name: caldav
channel: calendar
display_name: "CalDAV (NextCloud, EteSync, Radicale, etc.)"
status: complete

capabilities:
  - calendar.create_event
  - calendar.update_event
  - calendar.delete_event
  - calendar.list_events
  - calendar.check_free_busy

required_secrets:
  - caldav_username
  - caldav_password   # per-user, stored as ecosystem secret

config_schema:
  server_url: { type: string, required: true }
  calendar_url: { type: string, optional: true, description: "Specific calendar to use; defaults to primary" }
  verify_tls: { type: boolean, default: true }

supported_purposes: [scheduling]

cost_model:
  unit: per_call
  estimated_cost_usd: 0.0

rate_limits:
  per_second: 10      # most servers tolerate this; tunable per server

compliance:
  - gdpr
  - sovereign_self_hosted   # custom tag indicating no third-party dependency
```

### Notable: NextCloud-specific extensions

NextCloud's CalDAV implements some non-standard extensions (e.g., shared calendars with permissions). Phase 3 ships standard CalDAV; NextCloud-specific niceties as follow-up if needed.

## Library / dependency choices

| Component | Library | Rationale |
|---|---|---|
| Discord HTTP | `httpx` (existing) | Avoid heavy `discord.py` framework |
| Discord Ed25519 | `pynacl` (likely already a dep — verify) | Industry-standard Ed25519 |
| MS Graph | `msgraph-sdk` (Phase 2) | Already in use |
| Bot Framework | `botframework-connector` | Lighter than full `botbuilder-python` |
| CalDAV | `caldav` | Mature, NextCloud-tested |

## Test strategy

### Discord
- Unit: signature verification, REST request shaping, webhook parsing.
- Integration: real bot in a test Discord server.
- Smoke: send + receive a message via test bot.

### Teams
- Unit: Adaptive Card generation, MS Graph + Bot Framework request shaping.
- Integration: real bot in a test M365 tenant.
- Smoke: send + receive end-to-end.

### CalDAV
- Unit: against a stubbed CalDAV server.
- Integration: against a local Radicale instance (Docker, easy to stand up).
- Smoke: against a real NextCloud test account.

## Estimate breakdown

| Item | Effort |
|---|---|
| Extract `BaseChatProvider` from existing Slack code | 0.5 day |
| Refactor existing Slack provider to use base | 0.5 day |
| Discord provider | 1 day |
| Discord smoke + security tests | 0.5 day |
| Microsoft Teams provider (Bot Framework + Graph) | 2 days |
| Teams OAuth scope expansion + re-consent UX | 0.5 day |
| Teams smoke | 0.5 day |
| CalDAV provider | 1 day |
| CalDAV per-user config support + smoke | 1 day |
| **Total** | **~7-8 days** |

If parallelized across 2-3 contributors: 4-5 calendar days.

## Open questions

- **Discord vs Discord guild model**: should one tenant manage multiple Discord servers (guilds)? Answer: yes, per-channel routing handles this — `chat.channel_id` is per-message.
- **Teams personal-app vs Teams-app**: install path differs. Phase 3 ships Teams-app (installed at team level); personal-app for per-user comms is Phase 5+.
- **CalDAV authentication**: most servers use HTTP Basic; NextCloud supports app-passwords. EteSync uses end-to-end encryption with a different auth model and may need a separate provider class. Spike during implementation.
- **Adaptive Cards vs Slack Block Kit vs Discord Embeds**: each chat provider has its own rich-content format. The `rich_content: Dict[str, Any]` parameter is provider-specific. Document this clearly — agents should NOT try to write portable rich content; use plain text or per-provider rich payloads explicitly.

## What ships incomplete (likely)

- **Teams Adaptive Cards designer integration** — building cards programmatically is fine; UI for non-developer admins to build cards is out of scope. Mark as `missing: [adaptive_card_admin_ui]`.
- **CalDAV against EteSync** — EteSync's encryption model may need additional client work. Mark as `missing: [etesync_e2e_encryption_support]` if not done.
