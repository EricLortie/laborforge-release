# Agent Integration Bindings Architecture

This document describes the agent binding system that enables agents to access external resources (calendars, projects, email, storage, communication channels) with granular permissions.

## Overview

The binding system provides:
- **Per-agent resource access control**: Each agent can have different access to different resources
- **Granular permissions**: Fine-grained control over what actions agents can perform
- **Provider override capability**: Agents can use their own OAuth credentials instead of ecosystem-level ones
- **Dynamic prompt integration**: Bindings are automatically included in agent prompts when relevant jobs are assigned
- **Scalable architecture**: New binding types can be added without modifying the prompt builder

## Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                              BindingRegistry                                 │
│  - Discovers all registered binding types at import time                    │
│  - Provides iteration for prompt builder                                    │
│  - Maps job slugs to binding types                                          │
└─────────────────────────────────────────────────────────────────────────────┘
                                      │
                    ┌─────────────────┼─────────────────┐
                    ▼                 ▼                 ▼
┌──────────────────────┐  ┌──────────────────────┐  ┌──────────────────────┐
│  AgentBindingMixin   │  │   Provider Models    │  │    Job Templates     │
│  - Common fields     │  │   - CalendarProvider │  │    - core-calendar   │
│  - Permission helpers│  │   - ProjectProvider  │  │    - core-projects   │
│  - Metadata for      │  │   - EmailProvider    │  │    - core-email      │
│    prompt generation │  │   - FileStorage...   │  │    - core-storage    │
│                      │  │   - Communication... │  │    - core-communication│
└──────────────────────┘  └──────────────────────┘  └──────────────────────┘
           │
           ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│                          Concrete Binding Models                             │
│  @BindingRegistry.register                                                   │
│  class AgentCalendarBinding(AgentBindingMixin, Base):                       │
│      _required_job_slug = "core-calendar"                                   │
│      _provider_model = "CalendarProvider"                                   │
│      _prompt_section_title = "Calendar Access"                              │
│      ...                                                                     │
└──────────────────────────────────────────────────────────────────────────────┘
```

## Core Components

### BindingRegistry (`modules/models.py`)

Class-level registry that auto-discovers binding types:

```python
from modules.models import BindingRegistry

# Get all registered binding types
for binding_type, binding_class in BindingRegistry.get_all().items():
    print(f"{binding_type}: {binding_class._required_job_slug}")

# Get binding for a specific job
calendar_binding = BindingRegistry.get_for_job("core-calendar")

# Get all binding type names
types = BindingRegistry.get_binding_types()
# ['calendar', 'project', 'email', 'storage', 'communication']
```

### AgentBindingMixin (`modules/models.py`)

Base mixin providing common fields and metadata for all bindings:

**Required Metadata (subclasses must define):**
| Attribute | Purpose | Example |
|-----------|---------|---------|
| `_provider_id_column` | FK column name | `"calendar_provider_id"` |
| `_provider_model` | Provider class name | `"CalendarProvider"` |
| `_required_job_slug` | Job that provides tools | `"core-calendar"` |
| `_prompt_section_title` | Title in prompt | `"Calendar Access"` |
| `_prompt_instructions` | Usage guidance | `"Use calendar tools to..."` |
| `_resource_display_field` | Display name field | `"calendar_name"` |
| `_resource_id_field` | ID field | `"calendar_id"` |
| `_requires_oauth` | OAuth check needed | `True` |

**Common Fields:**
- `can_read` - Read access (default: True)
- `can_delete` - Delete access (default: False)
- `is_primary` - Primary resource designation
- `binding_config` - JSON for custom configuration
- `created_at`, `updated_at` - Timestamps

**Helper Methods:**
- `get_display_name()` - Returns human-readable name
- `get_permissions_list()` - Returns list of granted permissions
- `get_permissions_dict()` - Returns all permission columns as dict
- `get_metadata()` - Returns all metadata for prompt generation

## Registered Binding Types

### AgentCalendarBinding
- **Job**: `core-calendar`
- **Provider**: CalendarProvider (Google Calendar, Outlook, etc.)
- **Permissions**: `can_read`, `can_write`, `can_delete`, `can_manage_attendees`
- **Resource ID**: `calendar_id` (e.g., "primary", "work@company.com")

### AgentProjectBinding
- **Job**: `core-projects`
- **Provider**: ProjectProvider (Linear, Jira, GitHub Issues, etc.)
- **Permissions**: `can_read`, `can_create`, `can_update`, `can_delete`, `can_assign`, `can_transition`, `can_comment`
- **Resource ID**: `project_id`, `project_key`

### AgentEmailBinding
- **Job**: `core-email`
- **Provider**: EmailProvider (Gmail, Outlook, SendGrid, etc.)
- **Permissions**: `can_read`, `can_send`, `can_reply`, `can_forward`, `can_delete`, `can_manage_labels`, `can_manage_drafts`
- **Resource ID**: `mailbox_id`, `email_address`

### AgentStorageBinding
- **Job**: `core-storage`
- **Provider**: FileStorageProvider (S3, GCS, Azure Blob, MinIO)
- **Permissions**: `can_read`, `can_write`, `can_delete`, `can_list`, `can_create_folders`
- **Resource ID**: `bucket_name`, `path_prefix`

### AgentCommunicationBinding
- **Job**: `core-communication`
- **Provider**: CommunicationProvider (Slack, Discord, Teams, Telegram)
- **Permissions**: `can_read`, `can_post`, `can_reply`, `can_react`, `can_mention`, `can_upload`, `can_manage_threads`, `can_delete`
- **Resource ID**: `channel_id`, `workspace_id`

## Prompt Integration

The `UnifiedPromptBuilder._build_integration_context()` method dynamically generates prompt sections for all bindings.

**Flow:**
1. Query agent's assigned jobs to get `assigned_job_slugs`
2. Iterate over `BindingRegistry.get_all()`
3. For each binding type:
   - Check if `_required_job_slug` is in assigned jobs
   - Query bindings where provider is active (and OAuth connected if required)
   - Build prompt section with title, resources, and permissions

**Example Output in Prompt:**
```markdown
## Calendar Access
You have access to the following resources:

- **Work Calendar** (primary) via google_calendar: read, write, manage_attendees
- **Team Calendar** via google_calendar: read

Use calendar tools to check schedules, create events, and manage appointments.

## Project Management Access
You have access to the following resources:

- **Engineering** (primary) via linear: read, create, update, assign, transition, comment

Use project management tools to track issues, update status, and manage work items.
```

## Adding a New Binding Type

1. **Create the binding model** in `modules/models.py`:

```python
@BindingRegistry.register
class AgentNewServiceBinding(AgentBindingMixin, Base):
    __tablename__ = "agent_new_service_bindings"
    __table_args__ = (
        UniqueConstraint("agent_id", "provider_id", "resource_id", name="uq_agent_new_service_binding"),
        {"extend_existing": True},
    )

    # Registry metadata (REQUIRED)
    _provider_id_column = "provider_id"
    _provider_model = "NewServiceProvider"
    _required_job_slug = "core-new-service"
    _prompt_section_title = "New Service Access"
    _prompt_instructions = "Use new service tools to..."
    _resource_display_field = "resource_name"
    _resource_id_field = "resource_id"
    _requires_oauth = True

    # Standard columns
    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    provider_id = Column(Integer, ForeignKey("new_service_providers.id", ondelete="CASCADE"), nullable=False, index=True)
    provider_override_id = Column(Integer, ForeignKey("new_service_providers.id", ondelete="SET NULL"), nullable=True)
    resource_id = Column(String(255), nullable=False)
    resource_name = Column(String(255), nullable=True)

    # Service-specific permissions
    can_custom_action = Column(Boolean, default=True, nullable=False)

    # Relationships
    agent = relationship("Agent", foreign_keys=[agent_id], backref="new_service_bindings")
```

2. **Create migration**:
```python
# alembic/versions/xxx_add_new_service_bindings.py
def upgrade():
    op.create_table('agent_new_service_bindings', ...)
```

3. **Add job template** in `imports/ecosystems/admin/jobs.yaml`:
```yaml
- slug: core-new-service
  display_name: "Core: New Service"
  # ... tool_policy, scheduled_tasks, etc.
```

4. **No changes needed to prompt builder** - it auto-discovers via registry.

## API Endpoints

Bindings are managed through `modules/api/agent_integrations.py`:

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/agents/{id}/calendars` | GET | List calendar bindings |
| `/agents/{id}/calendars` | POST | Create calendar binding |
| `/agents/{id}/calendars/{binding_id}` | PUT | Update binding |
| `/agents/{id}/calendars/{binding_id}` | DELETE | Remove binding |
| `/agents/{id}/integrations/summary` | GET | All bindings summary |
| `/ecosystems/{id}/integration-providers` | GET | Available providers |

## Security Considerations

1. **Provider Override**: Agents can use `provider_override_id` to use their own OAuth credentials instead of ecosystem-level credentials. This enables:
   - Personal calendar access
   - Agent-specific email accounts
   - Isolated communication workspace access

2. **Permission Hierarchy**: Bindings only grant access if:
   - Agent has the corresponding job assigned
   - Provider is active (`is_active = True`)
   - Provider is authenticated (for OAuth providers: `oauth_status = 'connected'`)
   - Binding exists with appropriate permissions

3. **Unique Constraints**: Each binding type has a unique constraint preventing duplicate bindings (e.g., same agent can't have two bindings to the same calendar).

## Database Tables

| Table | Foreign Keys |
|-------|--------------|
| `agent_calendar_bindings` | `agents.id`, `calendar_providers.id` |
| `agent_project_bindings` | `agents.id`, `project_providers.id` |
| `agent_email_bindings` | `agents.id`, `email_providers.id` |
| `agent_storage_bindings` | `agents.id`, `file_storage_providers.id` |
| `agent_communication_bindings` | `agents.id`, `communication_providers.id` |

## Related Files

- `modules/models.py` - BindingRegistry, AgentBindingMixin, binding models
- `modules/conversations/unified_prompt_builder.py` - Dynamic prompt generation
- `modules/api/agent_integrations.py` - REST API endpoints
- `imports/ecosystems/admin/jobs.yaml` - Job template definitions
- `alembic/versions/` - Database migrations
