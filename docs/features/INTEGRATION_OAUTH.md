# Integration OAuth Configuration Guide

This guide explains how to configure OAuth integrations for email, calendar, and project management providers.

## Overview

LaborForge supports OAuth-based integrations with:

| Integration | Type | Provider |
|-------------|------|----------|
| Google Mail | Email | `google_mail` |
| Microsoft Mail | Email | `microsoft_mail` |
| Google Calendar | Calendar | `google_calendar` |
| Microsoft Outlook | Calendar | `microsoft_outlook` |
| Linear | Project | `linear` |
| Jira | Project | `jira` |
| GitHub Issues | Project | `github_issues` |

## Architecture

The OAuth system follows the same multi-tenant pattern as LLM providers:

```text
┌──────────────────────────────────────────────────────────────────┐
│                    IntegrationOAuthService                        │
│  - Handles OAuth flow (authorization URL, token exchange)        │
│  - Multi-tenant credential storage via UnifiedCredentialService  │
│  - Provider registry for OAuth endpoints/scopes                  │
└──────────────────────────────────────────────────────────────────┘
                              │
          ┌───────────────────┼───────────────────┐
          ▼                   ▼                   ▼
┌──────────────────┐  ┌──────────────────┐  ┌──────────────────┐
│ CalendarProvider │  │ ProjectProvider  │  │  EcosystemSecret │
│  Factory         │  │  Factory         │  │  (Token Storage) │
└──────────────────┘  └──────────────────┘  └──────────────────┘
```

## Configuration Steps

### Step 1: Create OAuth Application

#### Google Calendar

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a new project or select existing
3. Enable the Google Calendar API
4. Create OAuth 2.0 credentials:
   - Application type: Web application
   - Authorized redirect URIs: `https://your-domain.com/oauth/google_calendar/callback`
5. Copy the Client ID and Client Secret

#### Linear

1. Go to [Linear Settings > API](https://linear.app/settings/api)
2. Under "OAuth Applications", click "New OAuth Application"
3. Configure:
   - Name: Your app name
   - Redirect URIs: `https://your-domain.com/oauth/linear/callback`
4. Copy the Client ID and Client Secret

#### Jira

1. Go to [Atlassian Developer Console](https://developer.atlassian.com/console/myapps/)
2. Create a new OAuth 2.0 app
3. Configure:
   - Callback URL: `https://your-domain.com/oauth/jira/callback`
   - Permissions: `read:jira-work`, `write:jira-work`, `read:jira-user`, `offline_access`
4. Copy the Client ID and Client Secret

#### GitHub

1. Go to [GitHub Developer Settings](https://github.com/settings/developers)
2. Create a new OAuth App
3. Configure:
   - Callback URL: `https://your-domain.com/oauth/github_issues/callback`
4. Copy the Client ID and Client Secret

### Step 2: Configure api_keys.yaml

Add your OAuth credentials to `config/api_keys.yaml`:

```yaml
# Google Calendar Integration
google_calendar:
  client_id: "YOUR_GOOGLE_CLIENT_ID.apps.googleusercontent.com"
  client_secret: "YOUR_GOOGLE_CLIENT_SECRET"
  # Optional: Pre-authorized tokens for "works from seed"
  # access_token: "ya29.xxx..."
  # refresh_token: "1//xxx..."

# Google Mail Integration
# You can reuse the same OAuth app as Google Calendar.
google_mail:
  client_id: "YOUR_GOOGLE_CLIENT_ID.apps.googleusercontent.com"
  client_secret: "YOUR_GOOGLE_CLIENT_SECRET"
  # Optional: Pre-authorized mail tokens for "works from seed"
  # access_token: "ya29.xxx..."
  # refresh_token: "1//xxx..."

# Microsoft Mail Integration
# You can reuse the same OAuth app as Outlook Calendar.
microsoft_mail:
  client_id: "YOUR_MICROSOFT_CLIENT_ID"
  client_secret: "YOUR_MICROSOFT_CLIENT_SECRET"
  tenant_id: "common"

# Linear Integration
linear:
  client_id: "YOUR_LINEAR_CLIENT_ID"
  client_secret: "YOUR_LINEAR_CLIENT_SECRET"
  # Optional: Pre-authorized tokens
  # access_token: "lin_api_xxx..."
  # refresh_token: "xxx..."

# Jira Integration
jira:
  client_id: "YOUR_JIRA_CLIENT_ID"
  client_secret: "YOUR_JIRA_CLIENT_SECRET"
  cloud_id: "your-cloud-id"  # Found in Jira URL or via API
  site_url: "https://yourcompany.atlassian.net"

# GitHub Issues Integration
github_issues:
  client_id: "YOUR_GITHUB_CLIENT_ID"
  client_secret: "YOUR_GITHUB_CLIENT_SECRET"
  default_owner: "your-org"  # Optional: default repository owner
  default_repo: "your-repo"  # Optional: default repository
```

### Step 3: Run Seeding

After configuring `api_keys.yaml`, run the seed process to import credentials:

```bash
python installer/launcher.py
# Select: 4. Seed Database
# Or use Docker: docker exec laborforge-dev-api-1 python -m modules.seed_complete_database
```

### Step 4: Create Or Reuse Provider Records

Reset/seed now creates the canonical Google/Microsoft mail and calendar provider inventory so the platform is configuration-ready immediately. Create explicit ecosystem provider records only when you want an ecosystem-local override or a tenant-specific connection.

Examples:

```bash
# Create a Google Calendar provider override
curl -X POST "http://localhost:8000/api/ecosystems/{ecosystem_id}/calendar-providers" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Ecosystem-ID: {ecosystem_id}" \
  -H "Content-Type: application/json" \
  -d '{
    "provider_name": "google_calendar",
    "display_name": "Google Calendar",
    "is_active": true
  }'

# Create a Linear provider
curl -X POST "http://localhost:8000/api/ecosystems/{ecosystem_id}/project-providers" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Ecosystem-ID: {ecosystem_id}" \
  -H "Content-Type: application/json" \
  -d '{
    "provider_name": "linear",
    "display_name": "Linear",
    "is_active": true
  }'
```

### Step 5: Complete OAuth Flow

Initiate the OAuth flow to connect the provider:

```bash
# Get authorization URL for calendar provider
curl "http://localhost:8000/api/calendar-providers/{provider_id}/oauth/url?redirect_uri=https://your-domain.com/oauth/callback" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Ecosystem-ID: {ecosystem_id}"

# Response:
# {
#   "provider_name": "google_calendar",
#   "authorization_url": "https://accounts.google.com/o/oauth2/v2/auth?...",
#   "state": "{\"r\":\"xxx\",\"p\":1,\"e\":1,\"t\":\"google_calendar\"}"
# }
```

1. Open the `authorization_url` in a browser
2. Complete the OAuth consent flow
3. Handle the callback with the authorization code:

```bash
# Exchange code for tokens
curl -X POST "http://localhost:8000/api/calendar-providers/{provider_id}/oauth/callback?code={auth_code}&redirect_uri=https://your-domain.com/oauth/callback" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Ecosystem-ID: {ecosystem_id}"
```

## API Endpoints

### Email Providers OAuth

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/email-providers/{id}/oauth/url` | GET | Get OAuth authorization URL |
| `/api/email-providers/{id}/oauth/callback` | POST | Handle OAuth callback |
| `/api/email-providers/{id}/oauth/refresh` | POST | Refresh OAuth token |
| `/api/email-providers/{id}/oauth` | DELETE | Disconnect OAuth |

### Calendar Providers OAuth

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/calendar-providers/{id}/oauth/url` | GET | Get OAuth authorization URL |
| `/api/calendar-providers/{id}/oauth/callback` | POST | Handle OAuth callback |
| `/api/calendar-providers/{id}/oauth/refresh` | POST | Refresh OAuth token |
| `/api/calendar-providers/{id}/oauth` | DELETE | Disconnect OAuth |

### Project Providers OAuth

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/project-providers/{id}/oauth/url` | GET | Get OAuth authorization URL |
| `/api/project-providers/{id}/oauth/callback` | POST | Handle OAuth callback |
| `/api/project-providers/{id}/oauth/refresh` | POST | Refresh OAuth token |
| `/api/project-providers/{id}/oauth` | DELETE | Disconnect OAuth |

## Credential Storage

OAuth credentials are stored securely:

- **Client credentials** (client_id, client_secret): Stored in EcosystemSecret via UnifiedCredentialService
  - Key format: `integration:{provider_name}:client_id`, `integration:{provider_name}:client_secret`

- **OAuth tokens** (access_token, refresh_token): Stored via `store_oauth_tokens()`
  - Key format: `oauth:{provider_name}:provider_{provider_id}[:agent_{agent_id}]`

Tokens are automatically encrypted at rest using the platform's encryption system.

## Agent-Specific OAuth

Agents can have their own OAuth connections for isolated access:

1. Use `provider_override_id` on agent binding records
2. OAuth flows support `agent_id` parameter for agent-specific credential storage

This enables scenarios like:

- Personal calendar access per agent
- Isolated Linear workspaces per agent
- Agent-specific GitHub repository access

## Troubleshooting

### "OAuth credentials not configured"

The client_id/client_secret haven't been seeded. Check:

1. `config/api_keys.yaml` has the credentials
2. Run the seed process to import them
3. Verify with: `SELECT * FROM ecosystem_secrets WHERE key LIKE 'integration:%';`

### "Provider not authenticated"

The OAuth flow hasn't been completed:

1. Get the authorization URL
2. Complete the consent flow in browser
3. Handle the callback with the code

### Token Refresh Failures

If token refresh fails:

1. Check if the refresh_token is present
2. Some providers (GitHub) don't use refresh tokens
3. Re-authenticate by initiating a new OAuth flow

### Scopes Issues

If operations fail with permission errors:

1. Check granted scopes in provider record (`oauth_scopes`)
2. Re-authenticate with additional scopes if needed
3. Configure `additional_scopes` parameter in `get_authorization_url()`

## Related Files

- `modules/services/integration_oauth_service.py` - Core OAuth service
- `modules/api/calendar_providers.py` - Calendar OAuth endpoints
- `modules/api/project_providers.py` - Project OAuth endpoints
- `modules/import_api_keys.py` - Credential seeding
- `config/api_keys_template.yaml` - Configuration template
