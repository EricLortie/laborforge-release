# Agent Integration Bindings System

## Overview

The agent binding system enables agents to access external resources (calendars, projects, email, storage, communication channels) with granular, per-agent permissions. This is a core architectural pattern for enabling agents to perform digital tasks.

## Key Concepts

### BindingRegistry
A class-level registry that auto-discovers all binding types. The prompt builder uses this to dynamically generate integration context without hardcoded checks.

```python
from modules.models import BindingRegistry

# Get all registered binding types
BindingRegistry.get_all()  # {'calendar': ..., 'project': ..., 'email': ...}

# Get binding class for a job
BindingRegistry.get_for_job("core-calendar")  # AgentCalendarBinding
```

### Binding Types

| Binding | Job Required | Provider | Purpose |
|---------|--------------|----------|---------|
| AgentCalendarBinding | core-calendar | CalendarProvider | Google Calendar, Outlook |
| AgentProjectBinding | core-projects | ProjectProvider | Linear, Jira, GitHub |
| AgentEmailBinding | core-email | EmailProvider | Gmail, Outlook, SendGrid |
| AgentStorageBinding | core-storage | FileStorageProvider | S3, GCS, Azure Blob |
| AgentCommunicationBinding | core-communication | CommunicationProvider | Slack, Discord, Teams |

### How Bindings Appear in Prompts

Bindings only appear in an agent's prompt when:
1. The agent has the corresponding job assigned (e.g., `core-calendar`)
2. The provider is active (`is_active = True`)
3. For OAuth providers: `oauth_status = 'connected'`

Example prompt section generated:
```
## Calendar Access
You have access to the following resources:
- **Work Calendar** (primary) via google_calendar: read, write, manage_attendees
- **Team Calendar** via google_calendar: read

Use calendar tools to check schedules, create events, and manage appointments.
```

## Common Operations

### Checking Agent Bindings
```sql
-- List all calendar bindings for an agent
SELECT acb.*, cp.provider_name
FROM agent_calendar_bindings acb
JOIN calendar_providers cp ON acb.calendar_provider_id = cp.id
WHERE acb.agent_id = ?;
```

### Understanding Provider Override
Agents can use `provider_override_id` to use their own OAuth credentials:
- If `provider_override_id` is set, that provider's credentials are used
- Otherwise, falls back to the primary `{type}_provider_id`

### Adding Bindings via API
```bash
# Add calendar binding
POST /api/agents/{agent_id}/calendars
{
  "calendar_provider_id": 1,
  "calendar_id": "primary",
  "calendar_name": "Work Calendar",
  "can_read": true,
  "can_write": true,
  "is_primary": true
}
```

## Job Template Requirements

For bindings to be effective, agents need:
1. **The job assigned**: Jobs provide the MCP tools (e.g., `list_calendars`, `create_event`)
2. **Bindings configured**: Specify which resources and permissions
3. **Provider connected**: OAuth or API key configured and active

Jobs are defined as **packages** in `imports/packages/jobs/{slug}/` (manifest + `job.yaml`) and assigned via ecosystem YAML:
- `mcp_requirements` - Required MCP servers/definitions
- `tool_policy` - Tools included/excluded
- `scheduled_tasks` - Automated tasks

## Database Tables

| Table | Purpose |
|-------|---------|
| `agent_calendar_bindings` | Calendar access control |
| `agent_project_bindings` | Project management access |
| `agent_email_bindings` | Email inbox access |
| `agent_storage_bindings` | File storage access |
| `agent_communication_bindings` | Messaging channel access |
| `communication_providers` | Slack/Discord/Teams config |

## Troubleshooting

### Bindings Not Appearing in Prompt
1. Check if job is assigned: `SELECT * FROM job_assignments WHERE agent_id = ?`
2. Check provider status: Verify `is_active = true` and `oauth_status = 'connected'`
3. Check binding exists: Query the appropriate `agent_*_bindings` table

### OAuth Not Connected
The provider needs OAuth connection before bindings work:
```sql
UPDATE calendar_providers SET oauth_status = 'connected' WHERE id = ?;
```

## Related Components

- `modules/models.py` - BindingRegistry, AgentBindingMixin, all binding models
- `modules/conversations/unified_prompt_builder.py` - `_build_integration_context()`
- `modules/api/agent_integrations.py` - REST API for binding CRUD
- `imports/packages/jobs/*/` — Job package definitions
- `imports/packages/platform/ecosystems/admin/ecosystem.yaml` — Team/job assignments
