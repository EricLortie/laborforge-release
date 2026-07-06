# Granola MCP Integration Plan

> **Status**: Planned (not yet implemented)
> **Created**: 2026-02-14
> **Priority**: Future consideration

## Overview

Granola is a meeting note-taking application that captures system-level audio during meetings and uses AI to generate structured meeting notes. This document outlines how to integrate Granola with LaborForge via MCP (Model Context Protocol).

## What is Granola?

- **Purpose**: AI meeting assistant for note-taking
- **Operation**: Runs at OS level, capturing system audio
- **Transcription**: Uses Deepgram/AssemblyAI
- **Enhancement**: GPT-4o or Claude for note generation
- **Local Storage**: `~/Library/Application Support/Granola/cache-v3.json` (macOS)
- **MCP Support**: Official endpoint at `https://mcp.granola.ai/mcp`

## Integration Approaches

### Option 1: Official Granola MCP Endpoint (Recommended)

Connect to Granola's official remote MCP endpoint using OAuth authentication.

**Pros**:
- No Docker infrastructure changes needed
- Uses existing `streamablehttp_client` support
- Official, maintained by Granola team

**Cons**:
- Requires OAuth flow completion per ecosystem
- Requires active Granola account
- External dependency

#### Configuration

**File**: `imports/mcp_servers/official/granola.yaml`

```yaml
name: granola
display_name: Granola Meeting Notes
description: |
  Access meeting notes, transcripts, and action items from Granola.
  Official MCP endpoint: https://mcp.granola.ai/mcp

transport_type: sse
endpoint_url: "https://mcp.granola.ai/mcp"
scope: ecosystem
is_official: true
is_internal: false

auth_type: oauth
oauth_config:
  authorization_url: "https://granola.ai/oauth/authorize"
  token_url: "https://granola.ai/oauth/token"
  scopes:
    - "meetings:read"
    - "notes:read"
    - "transcripts:read"

required_secrets: []

config_schema:
  type: object
  properties:
    include_transcripts:
      type: boolean
      default: false
    days_lookback:
      type: integer
      default: 30

default_permissions:
  permission_level: read
  rate_limit_per_minute: 30
```

**Addition to** `imports/packages/platform/system/mcp_server_definitions.yaml`:

```yaml
granola:
  display_name: "Granola Meeting Notes"
  description: "Access meeting notes, transcripts, and action items from Granola AI meeting assistant."
  transport_type: "sse"
  scope: "ecosystem"
  is_official: true
  is_internal: false
  action_cost: 3

  auth_type: oauth
  oauth_config:
    provider: granola
    authorization_url: "https://granola.ai/oauth/authorize"
    token_url: "https://granola.ai/oauth/token"
    scopes: ["meetings:read", "notes:read"]

  required_secrets: []

  default_permissions:
    permission_level: read
    rate_limit_per_minute: 30

  capability_metadata:
    type: "meeting_notes"

    mcp_connection:
      url: "https://mcp.granola.ai/mcp"
      transport: "sse"
      timeout: 30

    mcp_tools:
      - name: "list_meetings"
        description: "List recent meetings from Granola"
        required_params: []
        optional_params: ["limit", "start_date", "end_date"]

      - name: "get_meeting_notes"
        description: "Get AI-generated notes for a specific meeting"
        required_params: ["meeting_id"]
        optional_params: ["include_transcript"]

      - name: "search_meetings"
        description: "Search across meeting notes and transcripts"
        required_params: ["query"]
        optional_params: ["limit"]
```

### Option 2: Local Cache Reader (Self-Hosted)

For offline access, create a custom MCP server that reads Granola's local cache.

**Pros**:
- Works offline
- No OAuth dependency
- Full control over data access

**Cons**:
- Requires Docker container changes
- Only works on machines with Granola desktop installed
- macOS-specific path

#### Docker Addition

```yaml
# docker/docker-compose.dev.yml
services:
  mcp-granola:
    build:
      context: ../modules/mcp_servers/granola
      dockerfile: Dockerfile
    container_name: laborforge-dev-mcp-granola-1
    volumes:
      - ${HOME}/Library/Application Support/Granola:/app/granola-data:ro
    environment:
      - GRANOLA_CACHE_PATH=/app/granola-data/cache-v3.json
    networks:
      - laborforge-dev
    restart: unless-stopped
```

## Implementation Steps

1. **Add OAuth Provider Support**:
   - Register Granola in `modules/services/oauth_service.py`
   - Add OAuth flow handling for Granola

2. **Create MCP Server Definition**:
   - Add `granola.yaml` to `imports/mcp_servers/official/`
   - Add entry to `mcp_server_definitions.yaml`

3. **Migration** (if needed):
   ```bash
   docker exec laborforge-dev-api-1 alembic revision --autogenerate -m "Add Granola OAuth provider"
   docker exec laborforge-dev-api-1 alembic upgrade head
   ```

4. **Rebuild**:
   ```bash
   docker compose -f docker/docker-compose.dev.yml build api
   docker compose -f docker/docker-compose.dev.yml up -d api worker worker-low
   ```

5. **Enable**:
   - Ecosystem Settings → MCP Servers → Enable "Granola Meeting Notes"
   - Complete OAuth authorization

## Agent Use Cases

- Retrieve meeting summaries
- Extract action items from meetings
- Search across meeting history
- Generate follow-up emails based on meetings
- Cross-reference meeting discussions with project tasks

## Security Considerations

| Consideration | Approach |
|--------------|----------|
| OAuth Tokens | Stored via `SecretsProviderFactory` |
| Rate Limiting | 30 requests/minute per ecosystem |
| Audit Logging | All calls logged in `MCPToolCallLog` |
| Multi-Tenancy | Per-ecosystem OAuth tokens |
| Permissions | Read-only access (no write operations) |

## Limitations

1. Requires Granola desktop app with active account
2. OAuth flow requires browser interaction
3. Users should be aware agents access their meeting notes
4. Read-only operations (cannot modify notes in Granola)

## References

- Granola: https://granola.ai
- Granola MCP Endpoint: `https://mcp.granola.ai/mcp`
- LaborForge MCP Architecture: `modules/mcp/client_manager.py`
- OAuth Service: `modules/services/oauth_service.py`
