# Entity Versioning System

## Universal Version Control for Platform Entities

**Version**: 1.0.0
**Audience:** Operators + Admin Agent  
**Status:** Shipped reference  
**Last Updated:** June 2026


---

## Overview

The platform provides universal versioning for 7 entity types with workspace-based deployments, rollback support, and automated version creation. Every significant configuration change creates an immutable snapshot that can be compared, deployed, or restored.

**Key Principle**: Versioning is automatic and non-blocking. If versioning fails, the entity update still succeeds.

---

## Supported Entity Types

| Type | Model | What Gets Versioned |
|------|-------|---------------------|
| `agent` | Agent | Persona, instructions, model, capabilities, tools, access policy |
| `ecosystem` | Ecosystem | Settings, access policy, federation config |
| `skill` | Skill | Prompt template, input/output schema, requirements |
| `workflow` | LangGraphWorkflow | ReactFlow/LangGraph definition, schedule, timeout |
| `job` | JobTemplate | Display name, visibility, MCP requirements |
| `mcp_server_definition` | MCPServerDefinition | Config schema, permissions, capabilities |
| `system_prompt_template` | SystemPromptTemplate | Content, variables, template type |

---

## Database Models

### EntityVersion

Stores configuration snapshots:

| Column | Purpose |
|--------|---------|
| `entity_type`, `entity_id` | What entity this versions |
| `version_number` | Sequential integer per entity |
| `version_label` | Optional semantic version (v1.0.0) |
| `config_snapshot` | Full JSONB configuration |
| `config_hash` | SHA-256 for deduplication |
| `change_summary` | Human-readable description |
| `changed_fields` | List of fields that changed |
| `diff_from_previous` | Computed diff |
| `workspace` | Which workspace (development, staging, production) |
| `is_active` | Currently deployed in this workspace |
| `created_by_user_id` | Who created this version |

### Workspace

Deployment targets:

| Column | Purpose |
|--------|---------|
| `name` | development, staging, production, or custom |
| `workspace_type` | Type for categorization |
| `git_branch` | Optional git branch association |
| `protected` | Requires approval for changes |
| `approval_required_by_role` | Which roles can approve |

### Deployment

Tracks deployments:

| Column | Purpose |
|--------|---------|
| `entity_version_id` | Which version was deployed |
| `workspace_id` | Target workspace |
| `deployment_status` | pending, approved, deployed, rolled_back |
| `deployed_by_user_id` | Who deployed |
| `rollback_reason` | Why it was rolled back (if applicable) |

### SettingsChangeLog

Fine-grained audit trail for individual setting changes:

| Column | Purpose |
|--------|---------|
| `entity_type`, `entity_id` | What changed |
| `setting_path` | Dot-notation path (e.g., `settings.model_config.provider`) |
| `old_value`, `new_value` | Before/after values |
| `change_source` | api, ui, migration, seed |
| `ip_address`, `request_id` | For audit |

---

## Version Service

### Creating Versions

```python
from modules.services.version_service import VersionService

service = VersionService(db, user_id=current_user.id)

version = await service.create_version(
    entity_type="agent",
    entity_id=123,
    change_summary="Updated persona and instructions",
)
# Returns: EntityVersion with version_number=N
```

### Deployment Workflow

```python
# Deploy version to production
await service.deploy_version(
    entity_type="agent",
    entity_id=123,
    version_number=5,
    target_workspace="production",
)

# Rollback if issues found
await service.rollback(
    entity_type="agent",
    entity_id=123,
    workspace="production",
    reason="Performance regression detected",
)
```

### Comparing Versions

```python
diff = await service.compare_versions(
    entity_type="agent",
    entity_id=123,
    from_version=3,
    to_version=5,
)
# Returns detailed diff of changed fields
```

### Forking Entities

```python
fork = await service.fork_version(
    entity_type="skill",
    entity_id=456,
    version_number=2,
    new_entity_id=789,
    fork_summary="Forked for customization",
)
# Creates new version with lineage tracking
```

---

## Auto-Versioning

Auto-versioning creates versions automatically when significant fields change.

### Significant Fields (Trigger Versioning)

```python
# Agent
"persona", "instructions", "model", "provider", "capabilities",
"tools", "access_level", "chat_policy", "settings"

# Skill
"prompt_template", "input_schema", "output_schema", "required_tools"

# Workflow
"reactflow_definition", "langgraph_definition", "schedule_cron",
"timeout_seconds", "is_active"
```

### Ignored Fields (Never Trigger Versioning)

```python
"updated_at", "created_at", "last_seen_at",
"avatar_url", "cover_photo_url", "logo_url",
"listed", "featured"
```

### Integration in API Endpoints

```python
from modules.services.auto_versioning import auto_version_entity

@router.put("/agents/{agent_id}")
async def update_agent(agent_id: int, updates: AgentUpdate, ...):
    # Apply updates
    agent = update_agent_logic(db, agent_id, updates)
    db.commit()

    # Auto-version if significant changes
    await auto_version_entity(
        db=db,
        entity_type="agent",
        entity_id=agent_id,
        changed_fields=list(updates.dict(exclude_unset=True).keys()),
        user_id=current_user.id,
    )

    return agent
```

### Using the Mixin

```python
from modules.services.auto_versioning import AutoVersioningMixin

class AgentService(AutoVersioningMixin):
    def __init__(self, db: Session, user_id: int):
        self.db = db
        self.user_id = user_id
        self.init_auto_versioning("agent")

    async def update_agent(self, agent_id: int, updates: dict):
        agent = self.db.query(Agent).get(agent_id)
        old_settings = agent.settings.copy() if agent.settings else {}

        for k, v in updates.items():
            setattr(agent, k, v)
        self.db.commit()

        # Auto-version
        await self.auto_version_if_needed(
            entity_id=agent_id,
            changed_fields=list(updates.keys()),
        )

        # Log settings changes for fine-grained audit
        if "settings" in updates:
            await self.log_settings_diff(
                entity_id=agent_id,
                old_settings=old_settings,
                new_settings=agent.settings,
            )
```

---

## Config Deduplication

Versions are deduplicated using SHA-256 hash of the config snapshot:

```python
config_hash = hashlib.sha256(
    json.dumps(config_snapshot, sort_keys=True, default=str).encode()
).hexdigest()
```

If a version with the same `config_hash` already exists, no new version is created. This prevents duplicate snapshots from repeated saves without changes.

---

## MCP Server Tools

The versioning MCP server (`modules/mcp_servers/versioning/server.py`) provides 13 tools for agent self-service:

| Tool | Purpose |
|------|---------|
| `get_version_history` | List versions for an entity |
| `create_version` | Create explicit version snapshot |
| `compare_versions` | Diff between two versions |
| `deploy_version` | Deploy version to workspace |
| `rollback_entity` | Rollback to previous version |
| `fork_entity` | Fork with lineage tracking |
| `list_workspaces` | List available workspaces |
| `get_active_versions` | Get currently active version per workspace |
| `get_version_by_number` | Get specific version details |
| `get_settings_change_log` | Get fine-grained settings audit trail |
| `create_workspace` | Create custom workspace |
| `get_deployment_history` | List deployments for entity |
| `approve_deployment` | Approve pending deployment |

---

## Snapshot Fields

Each entity type has defined fields that get captured in snapshots:

**Agent**: slug, name, email, enabled, persona, instructions, provider, model, capabilities, tools, access_level, chat_policy, settings, lifecycle_enabled, ap_federation_enabled

**Ecosystem**: slug, name, description, settings, access_level, listed, interaction_policy, ap_federation_enabled

**Skill**: slug, name, description, prompt_template, input_schema, output_schema, required_tools, visibility

**Workflow**: slug, name, reactflow_definition, langgraph_definition, schedule_cron, is_active, timeout_seconds

---

## Key Files

| File | Purpose |
|------|---------|
| `modules/services/version_service.py` | Core versioning logic |
| `modules/services/auto_versioning.py` | Automatic versioning on updates |
| `modules/mcp_servers/versioning/server.py` | MCP tools for agents |
| `modules/models.py` | EntityVersion, Workspace, Deployment, SettingsChangeLog |

---

## Best Practices

1. **Let auto-versioning work** - Don't manually version unless you need explicit checkpoints
2. **Use meaningful summaries** - Auto-generated summaries list changed fields, but explicit summaries are more useful
3. **Check before rollback** - Use `compare_versions` to understand what will change
4. **Protect production** - Use `protected=True` on production workspaces to require approval
5. **Don't version timestamps** - Ignored fields exist for a reason
