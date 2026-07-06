# Prompt Editing Suite Implementation

## Overview

The prompt editing suite provides a comprehensive system for managing all hardcoded prompts in the LaborForge platform. Prompts are organized by type, support cascading configuration (system → ecosystem), and can be edited through a unified API.

## Architecture

### 1. Database Schema

**Model**: `SystemPromptTemplate` (`modules/models.py`)

- `template_key`: Unique identifier (e.g., "analysis.standard", "checkin.agent")
- `template_type`: Category ("analysis", "checkin", "system_task", "structured_output")
- `ecosystem_id`: NULL for system defaults (ecosystem_id=1), or specific ecosystem for overrides
- `content`: Template content with `{variables}`
- `variables`: JSON array of variable names extracted from template
- `is_system_template`: Flag indicating if template can be deleted

**Index**: Unique constraint on (`template_key`, `ecosystem_id`)

### 2. Cascading Configuration

**Manager**: `CascadingConfigManager` (`modules/cascading_config.py`)

Resolution order:
1. Ecosystem-specific override (ecosystem_id match)
2. System default (ecosystem_id = 1)
3. Hardcoded fallback (backward compatibility during migration)

Methods:
- `get_system_prompt_template()`: Get template with variable substitution
- `list_prompt_templates()`: List all templates for ecosystem
- `set_prompt_template()`: Create/update ecosystem override
- `reset_prompt_template_to_inherit()`: Delete override
- `get_prompt_template_inheritance_chain()`: Show inheritance path

### 3. Template Organization

Templates are organized by type:

**Analysis Templates** (`analysis.*`):
- `analysis.standard` - Standard conversation analysis
- `analysis.quick` - Quick analysis
- `analysis.deep` - Deep comprehensive analysis
- `analysis.performance_review` - Agent performance review
- `analysis.escalation_check` - Escalation assessment

**Check-In Templates** (`checkin.*`):
- `checkin.agent` - Agent self-check-in prompt
- `checkin.admin_initiation` - Admin agent initiation prompt
- `checkin.task_description` - Task description template

**System Task Templates** (`system_task.*`):
- `system_task.analytics_collection` - Daily analytics collection prompt

**Structured Output** (`structured_output.*`):
- `structured_output.concise` - Concise structured output instructions

### 4. Seeding

**Function**: `seed_prompt_templates()` (`modules/seed_complete_database.py`)

- Extracts prompts from source modules during database seeding
- Seeds into `SystemPromptTemplate` with `ecosystem_id=1` (system defaults)
- Automatically extracts variables from template content
- Uses upsert logic (updates if exists, inserts if new)
- Integrated into `yaml_seeder.py` seeding flow (step 14)

### 5. API Endpoints

**Router**: `/api/prompts/templates` (`modules/api/prompts.py`)

- `GET /prompts/templates` - List all templates (organized by type)
- `GET /prompts/templates/{template_key}` - Get specific template with inheritance chain
- `PUT /prompts/templates/{template_key}` - Update ecosystem override
- `DELETE /prompts/templates/{template_key}` - Reset to inherit from system
- `GET /prompts/templates/{template_key}/inheritance-chain` - Show inheritance path

**Response Organization**:
- Templates grouped by `template_type` for UI organization
- Type metadata includes name, description, icon, and order
- Variables extracted and included in responses
- Inheritance status clearly indicated

### 6. Code Integration

All prompt usage has been updated to use cascading config:

**Analysis** (`modules/conversations/analysis_templates.py`):
- `get_analysis_prompt()` now accepts `ecosystem_id` parameter
- Falls back to hardcoded template if cascading config fails

**Check-In** (`modules/scheduler/agent_checkin_templates.py`):
- `get_checkin_prompt()` accepts `ecosystem_id`
- `get_admin_initiation_prompt()` accepts `ecosystem_id`
- `get_checkin_task_description()` accepts `ecosystem_id`
- `get_checkin_prompt_with_tools()` uses cascading config

**System Tasks** (`modules/seed_analytics_task.py`):
- `_get_analytics_prompt()` gets prompt from cascading config

**Structured Output** (`modules/conversations/prompt_templates.py`):
- `build_structured_system_prompt()` uses cascading config for structured output instructions

## Usage Examples

### Getting a Template

```python
from modules.cascading_config import CascadingConfigManager
from modules.database import SessionLocal

db = SessionLocal()
config_manager = CascadingConfigManager(db)

# Get template with variable substitution
template = config_manager.get_system_prompt_template(
    template_key="analysis.standard",
    ecosystem_id=1,
    conversation_id=123,
    agent_name="Assistant",
    ecosystem_name="Main",
    message_count=5,
    user_message="Hello",
    agent_message="Hi there!"
)
```

### Listing Templates

```python
# List all templates for ecosystem
templates = config_manager.list_prompt_templates(
    ecosystem_id=1,
    template_type="analysis"  # Optional filter
)

# Response includes:
# - templates_by_type: Organized by type
# - type_metadata: UI metadata for each type
# - inheritance status for each template
```

### Creating Ecosystem Override

```python
# Create ecosystem-specific override
success = config_manager.set_prompt_template(
    template_key="analysis.standard",
    ecosystem_id=2,
    content="Custom analysis prompt...",
    name="Custom Analysis",
    description="Customized analysis for this ecosystem"
)
```

## Variable Substitution

Templates support `{variable}` placeholders. Variables are:
- Automatically extracted during seeding
- Validated when templates are formatted
- Included in API responses for UI display

Example template:
```
Analyze conversation {conversation_id} for agent {agent_name}.
```

Variables: `["conversation_id", "agent_name"]`

## Best Practices

1. **Always pass ecosystem_id**: Ensure calling code passes `ecosystem_id` to enable cascading
2. **Use descriptive template_keys**: Use dot notation for organization (e.g., "analysis.standard")
3. **Extract variables properly**: Variables are auto-extracted, but can be manually specified
4. **Test inheritance**: Verify templates cascade correctly from system → ecosystem
5. **Document variables**: Include variable descriptions in template comments when possible

## Migration Notes

- Hardcoded prompts remain as fallback during migration
- All templates are seeded automatically during database reset/seed
- Ecosystem overrides take precedence over system defaults
- System templates (ecosystem_id=1) are updated during seeding

## Frontend Integration

The API is designed for a dynamic, organized UI:

1. **Templates grouped by type**: `templates_by_type` provides organized structure
2. **Type metadata**: Each type has name, description, icon, and order for UI
3. **Inheritance visualization**: `inheritance_chain` shows where template comes from
4. **Variable highlighting**: Variables are included for UI highlighting
5. **Edit/Reset functionality**: Clear paths for editing and resetting to inherit

## Testing Checklist

- [ ] Database migration creates table correctly
- [ ] Seeding extracts and stores all templates
- [ ] Cascading config resolves templates correctly
- [ ] Ecosystem overrides work
- [ ] Reset to inherit works
- [ ] Variable substitution works
- [ ] API endpoints return correct data
- [ ] All calling code passes ecosystem_id
- [ ] Fallback to hardcoded works if DB unavailable


