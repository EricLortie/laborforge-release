# External Integrations

## OAuth, Calendar, Email, and Third-Party Services

**Version**: 1.1.0
**Last Updated**: June 2026

---

## Overview

The platform integrates with external services through provider interfaces: OAuth for authentication, calendar providers for scheduling, email providers for communication, and phone/voice providers for calls. Each integration uses the factory pattern for consistent access.

---

## External agent and protocol integrations

LaborForge is a **host** for external agents — not only a consumer of third-party APIs.

| Integration | Protocol | Entry |
|-------------|----------|-------|
| MCP tool clients | MCP | `/.well-known/mcp.json`, registered server URLs |
| A2A peers | A2A | `/.well-known/agent.json`, `/a2a/v1/` |
| IDE / coding agents | External Tools API | `/api/external/tools/*` |
| OpenClaw / Claude Code | Provider adapters | `modules/providers/external_agents/` |
| Local Coding Agent | External Tools + bootstrap | `docs/features/LOCAL_CODING_AGENT_INTEGRATION.md` |
| External product (game, SaaS) | MCP server package | `imports/packages/mcp_servers/*` |

**Canonical reference**: [PROTOCOL_STACK.md](PROTOCOL_STACK.md) (admin architecture docs) or `docs/architecture/PROTOCOL_STACK.md`.

OAuth, calendar, email, and voice integrations below are **provider** integrations (human services). Protocol integrations above are **agent** interoperability.

---

## OAuth Integration

### OAuth Flow

1. User initiates OAuth flow for a service (Google, Microsoft, etc.)
2. Platform redirects to provider's authorization URL
3. User grants permissions
4. Provider redirects back with authorization code
5. Platform exchanges code for access/refresh tokens
6. Tokens stored encrypted per ecosystem

### OAuth Token Storage

```sql
-- oauth_tokens table (simplified)
oauth_tokens:
  ecosystem_id: FK → ecosystems.id
  user_id: FK → users.id (optional)
  provider: string  -- google, microsoft, etc.
  access_token: encrypted
  refresh_token: encrypted
  expires_at: timestamp
  scopes: array
  metadata: jsonb
```

### Token Refresh

Automatic token refresh before expiration:

```python
from modules.mcp.oauth_service import OAuthTokenService

service = OAuthTokenService(db, ecosystem_id)
token = await service.get_valid_token("google", user_id=user.id)
# Returns refreshed token if expired
```

### Supported OAuth Providers

| Provider | Service | Scopes |
|----------|---------|--------|
| Google | Calendar, Gmail | calendar.events, gmail.send |
| Microsoft | Outlook, O365 | Calendars.ReadWrite, Mail.Send |

---

## Calendar Providers

### Provider Interface

All calendar providers implement `BaseCalendarProvider`:

```python
from modules.calendar_providers.factory import get_calendar_provider

provider = await get_calendar_provider(
    ecosystem_id=3,
    provider_type="google_calendar",
    user_id=user.id,
)

# List calendars
calendars = await provider.list_calendars()

# Create event
event = await provider.create_event(
    calendar_id="primary",
    event=CreateEventRequest(
        summary="Team Meeting",
        start_time=start,
        end_time=end,
        attendees=["team@example.com"],
    ),
)
```

### Supported Providers

| Provider | Key | Features |
|----------|-----|----------|
| Google Calendar | `google_calendar` | Recurring, attendees, Meet |
| Microsoft Outlook | `outlook_calendar` | Recurring, attendees, Teams |

### Calendar Capabilities

| Capability | Google | Outlook |
|------------|--------|---------|
| Recurring events | Yes | Yes |
| Attendees | Yes | Yes |
| Reminders | Yes | Yes |
| Video conferencing | Meet | Teams |
| Free/busy | Yes | Yes |
| Delegation | Yes | Yes |

---

## Email Providers

### Provider Interface

```python
from modules.email_providers.factory import get_email_provider

provider = get_email_provider(ecosystem_id=3)

# Send email
result = await provider.send_email(
    to=["recipient@example.com"],
    subject="Hello",
    body_html="<p>Message body</p>",
    reply_to="sender@example.com",
)
```

### Supported Providers

| Provider | Config Key | Features |
|----------|------------|----------|
| SendGrid | `sendgrid` | Templates, tracking, webhooks |
| Postmark | `postmark` | Templates, tracking |
| Mailgun | `mailgun` | Templates, tracking |
| SMTP | `smtp` | Generic SMTP |

### Email Configuration

In ecosystem settings:

```yaml
settings:
  email_provider: sendgrid
  email_config:
    from_email: notifications@ecosystem.com
    from_name: Ecosystem Notifications
    reply_to: support@ecosystem.com
```

### Inbound Email Processing

Email polling for incoming messages:

```python
# Celery beat (every 5 min)
'email-polling-every-5-minutes': {
    'task': 'modules.tasks.email_tasks.poll_inbound_emails',
    'schedule': crontab(minute='*/5'),
}
```

---

## Voice Providers

### TTS (Text-to-Speech)

| Provider | Config Key | Features |
|----------|------------|----------|
| ElevenLabs | `elevenlabs` | Natural voices, cloning |
| OpenAI | `openai` | TTS-1, TTS-1-HD |
| Deepgram | `deepgram` | Fast synthesis |

### STT (Speech-to-Text)

| Provider | Config Key | Features |
|----------|------------|----------|
| Deepgram | `deepgram` | Real-time, diarization |
| OpenAI | `openai` | Whisper |
| AssemblyAI | `assemblyai` | Real-time, sentiment |

### Voice Configuration

```yaml
settings:
  voice_providers:
    tts: elevenlabs
    stt: deepgram
  voice_config:
    default_voice: "rachel"
    language: "en-US"
```

---

## Phone Providers

### Twilio Integration

```python
from modules.phone_providers.factory import get_phone_provider

provider = get_phone_provider(ecosystem_id=3)

# Make outbound call
call = await provider.initiate_call(
    to="+1234567890",
    from_="+0987654321",
    agent_id=42,
)
```

### Webhooks

Twilio webhooks for call events:

| Webhook | Purpose |
|---------|---------|
| `/api/webhooks/twilio/voice` | Incoming call handling |
| `/api/webhooks/twilio/status` | Call status updates |
| `/api/webhooks/twilio/dtmf` | Keypad input |

---

## Search Providers

### Web Search

| Provider | Config Key | Features |
|----------|------------|----------|
| Tavily | `tavily` | AI-optimized search |
| SearXNG | `searxng` | Self-hosted meta-search |
| Jina | `jina` | Reader API for content |

### Search in Agents

Agents use search via MCP tools:

```yaml
capabilities:
  - knowledge.web_search
```

This surfaces the appropriate search tool based on configured provider.

---

## Project Management

### Supported Providers

| Provider | Config Key | Features |
|----------|------------|----------|
| Asana | `asana` | Tasks, projects |
| Linear | `linear` | Issues, projects |
| Jira | `jira` | Issues, sprints |
| Todoist | `todoist` | Tasks |

### Factory Pattern

```python
from modules.project_providers.factory import get_project_provider

provider = await get_project_provider(
    ecosystem_id=3,
    provider_type="asana",
    user_id=user.id,
)

tasks = await provider.list_tasks(project_id="12345")
```

---

## Webhook Handling

### Inbound Webhooks

Standard webhook endpoint pattern:

```
POST /api/webhooks/{provider}/{event_type}
```

### Webhook Verification

Each provider has signature verification:

```python
@router.post("/api/webhooks/twilio/voice")
async def handle_twilio_webhook(
    request: Request,
    db: Session = Depends(get_db),
):
    # Verify Twilio signature
    signature = request.headers.get("X-Twilio-Signature")
    if not verify_twilio_signature(signature, await request.body()):
        raise HTTPException(status_code=401, detail="Invalid signature")
```

### Webhook Events

| Provider | Events |
|----------|--------|
| Twilio | call.initiated, call.completed, call.failed |
| SendGrid | delivered, opened, clicked, bounced |
| Stripe | payment.succeeded, subscription.updated |

---

## Integration Configuration

### Per-Ecosystem Settings

```yaml
settings:
  integrations:
    calendar:
      provider: google_calendar
      default_calendar_id: primary
    email:
      provider: sendgrid
      from_email: notifications@eco.com
    voice:
      tts_provider: elevenlabs
      stt_provider: deepgram
    phone:
      provider: twilio
      default_number: +1234567890
    search:
      provider: tavily
```

### Credential Storage

Integration credentials use `UnifiedCredentialService`:

```python
# Credential naming convention
api:google:client_id
api:google:client_secret
api:twilio:account_sid
api:twilio:auth_token
api:sendgrid:api_key
```

---

## Key Files

| File | Purpose |
|------|---------|
| `modules/mcp/oauth_service.py` | OAuth token management |
| `modules/api/oauth2.py` | OAuth flow endpoints |
| `modules/calendar_providers/` | Calendar integrations |
| `modules/email_providers/` | Email integrations |
| `modules/phone_providers/` | Phone integrations |
| `modules/api/provider_webhooks.py` | Webhook handlers |

---

## Best Practices

1. **Use factory pattern** - Never instantiate providers directly
2. **Refresh tokens proactively** - Don't wait for expiration
3. **Verify webhooks** - Always validate signatures
4. **Handle rate limits** - Respect provider quotas
5. **Encrypt credentials** - Use UnifiedCredentialService
