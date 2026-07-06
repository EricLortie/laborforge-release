# Dynamic Custom Fields Architecture

A schema-validated, tenant-configurable system for extending entities with custom metadata across the LaborForge platform.

---

## Table of Contents

1. [Executive Summary](#executive-summary)
2. [Content Types (Field Sets) — As Built](#content-types-field-sets--as-built)
3. [Plugin Integration: Computed Fields](#plugin-integration-computed-fields)
4. [Relationship to Ontology System](#relationship-to-ontology-system)
5. [Agent Self-Fields](#agent-self-fields)
6. [Visibility & Access Control](#visibility--access-control)
7. [Extensibility & Future Modules](#extensibility--future-modules)
8. [Use Cases](#use-cases)
9. [Data Model](#data-model)
10. [YAML Configuration](#yaml-configuration)
11. [Service Layer](#service-layer)
12. [Integration Points](#integration-points)
13. [Implementation Phases](#implementation-phases)

---

## Executive Summary

**Problem**: Different ecosystems need different data captured in conversations, posts, content, and other entities. Currently, adding fields requires code changes.

**Solution**: A dynamic custom fields system that allows ecosystems to:
1. Define custom fields via YAML configuration
2. Validate field values against JSON Schema
3. Store values in existing JSONB metadata columns
4. Auto-generate UI forms from field definitions
5. Enable LLM extraction of field values from conversations

**Design Principles**:
- Build on existing JSONB metadata patterns (no schema migration per field)
- Leverage Pydantic validation already in codebase
- Use cascading config pattern for field inheritance
- Keep it simple: YAML in, validated JSON out

---

## Content Types (Field Sets) — As Built

> This section documents the **shipped** content-type layer, which the rest of
> this (older, aspirational) doc predates. It's the keystone that turns a generic
> entity into a *typed* one — the WordPress custom-post-type + ACF-field-group
> model, agent-native and under the same visibility/write/audit controls.

### Concept

A **content type** is a named group of custom fields that applies to a record
only when a **discriminator** field matches. A `social_post` with `kind=release`
becomes a *release* and gains `version`/`channel`/`breaking`/`components`; a
plain post never sees them. The discriminator (`kind` by convention) is itself an
ordinary base custom field whose options are the type keys.

- **Base fields** (`field_set_key IS NULL`) always apply.
- **Type fields** (`field_set_key = <key>`) apply only when the record's
  discriminator value equals that type's `discriminator_value`.

### Data model

- **`CustomFieldSet`** (`custom_field_sets` table) — one row per content type:
  `ecosystem_id` (cascades like definitions), `entity_type`, `set_key`, `label`,
  `discriminator_field` (default `kind`), `discriminator_value`, and a `config`
  JSONB that carries the higher layers (`view` / `collection` / `on_publish`) —
  **declared but inert** until the render/query/behavior layers land.
- **`custom_field_definitions.field_set_key`** — a nullable string tagging a
  definition as belonging to a content type. It is a plain key (not an FK) so
  fields and sets can seed in any order.
- Migration: `fdefb8ecd491` (`custom_field_sets` + `field_set_key`).

### Resolution (service)

`CustomFieldService` (`modules/custom_fields/service.py`):

- `get_field_sets(entity_type)` / `get_field_set(entity_type, key)` — cascaded
  content types (platform → admin → ecosystem, merged by `set_key`).
- `resolve_content_type(entity_type, entity_id)` — the record's active type: the
  set whose `discriminator_value` equals the record's discriminator-field value.
- `get_applicable_field_definitions(entity_type, entity_id=…|set_key=…)` — base
  fields plus exactly one type's fields (the record's resolved type, or an
  explicit `set_key` for a create form). This is "which fields does *this* record
  have?", vs `get_field_definitions()` which returns every definition for admin
  views.

### YAML

Content types live in a top-level `content_types:` block in `ecosystem.yaml`,
seeded by `seed_content_types()` (folded into `seed_all_custom_field_definitions`):

```yaml
custom_fields:
  social_post:
    - name: kind            # the discriminator — a base field
      type: select
      options: [standard, release]
      default: standard

content_types:
  social_post:
    - key: release
      label: "Release Notes"
      discriminator_field: kind
      discriminator_value: release
      config:               # inert until higher layers land
        view: release-card
        collection: { sort: [version desc] }
        on_publish: [{ tool: social.syndicate }]
      fields:
        - { name: version, type: text, pattern: '^v?\d+\.\d+' }
        - { name: channel, type: select, options: [stable, beta] }
```

### Cascade & override

Content types cascade exactly like fields: **admin (id=1) definitions are
inherited by every ecosystem**; a tenant **adds** a type (new `set_key`) or
**overrides** one (same `set_key`) in its own YAML — last-writer-wins. A tenant
that adds a content type on an entity typically restates that entity's `kind`
base field to include its own discriminator value alongside inherited ones
(override shadows the admin field by name). There is **no non-inherit switch** —
see the note under *Visibility & Access Control*.

### Surface

- **REST**: `GET /api/custom-fields/content-types/{entity_type}` (list types),
  `GET /api/custom-fields/{entity_type}/{entity_id}/schema` (a record's resolved
  type + applicable fields, visibility-filtered).
- **MCP** (admin server): `list_content_types`, `get_entity_field_schema`
  (alongside `set/get_entity_custom_field`, `list_custom_field_definitions`,
  self-field tools).

### Seeded content types

Platform defaults (admin, cascade to all): `social_post` → `release`,
`changelog`, `incident`, `event`; `content` → `doc`. Per-tenant examples:
`public` → `essay`, `athenaeum` → `correspondence`, `polygone` → `build_task`.

### Layer roadmap

The `config` JSONB (`view` / `collection` / `on_publish`) is the contract for the
next layers, wired but inert today:

- **Compute** (built, un-wired in seed): a field's value derived by a tenant
  plugin via `ui_config.compute = "plugin:<slug>.<entry>"`, zero LLM.
- **Behavior** (`on_publish` / value-change events) → depends on the tenant plugin
  runtime.
- **Query** (`collection`) → a predicate/faceting surface over
  `custom_field_values`.
- **Render** (`view`) → binds a type to a frontend/page-section template.

---

## Plugin Integration: Computed Fields

The first of the higher layers to actually *wire* is **Compute**: a custom field
whose value is not written by a human or an LLM but **derived by a sandboxed
tenant plugin from its sibling fields**, at read time, deterministically and with
zero LLM inference.

### The `ui_config.compute` seam

A field opts into computation by carrying, in its `ui:` block (which the seeder
maps to the `ui_config` JSONB column), a `compute` directive of the form:

```yaml
ui:
  compute: "plugin:<slug>.<entry_point>"
```

When `CustomFieldService` resolves that field's value, it does **not** read a
stored value from `custom_field_values`. Instead it:

1. Gathers the record's **sibling** custom-field values and passes them to the
   plugin runtime wrapped as `{"components": {<field_name>: <value>, …}}`.
2. Invokes `plugin:<slug>.<entry_point>` through the tenant plugin sandbox
   (`PluginRuntime.invoke`).
3. **Reduces the plugin's output dict to a scalar** — the field's own value — and
   returns it. The plugin returns a small dict (e.g.
   `{"impact_score": 82.0, "interpretation": "high"}`); the hook extracts the
   scalar keyed for that field.

Because the value is derived, a computed field is `writable_by: [system]` — no
human or agent sets it directly; it recomputes from its siblings. The plugins
that back these fields are pure-stdlib and deterministic (low AST risk → they
seed `approved`), so a computed field is a **zero-LLM, reproducible** derivation,
not a probabilistic extraction.

> This is distinct from the `extraction_hint` / `auto_extract` path elsewhere in
> this doc, which asks an **LLM** to infer a value from conversation. Computed
> fields are the deterministic counterpart: a formula in sandboxed code, not a
> prompt.

### Seeded Phase-0 examples

These field sets + backing plugins are seed content in the platform ecosystem
YAMLs; they materialize on the next full reset + seed. Each was verified
in-container (both the direct `PluginRuntime.invoke` path and the
`CustomFieldService.get_field_value` hook returning the scalar):

| Ecosystem | Content type | Plugin `slug.entry` | Computed field | From siblings |
|---|---|---|---|---|
| `admin` | `release` | `platform-signals.release_impact` | `impact_score` | `channel`, `breaking`, `components` |
| `brand` | `brand-asset` | `brand-signals.brand_strength` | `brand_strength_score` | `clarity`, `consistency`, `distinctiveness` |
| `social` | `signal-post` | `social-signals.engagement_potential` | `engagement_potential_score` | `hook_strength`, `timeliness`, `cta_clarity` |
| `hipster-energy` | `belief-post` | `hipster-tools.biif` | `biif_score` | `alignment_of_actions`, `influence` |

A worked instance — the `admin` `release` type. The record's affected-components
list, its `channel`, and a `breaking` flag are ordinary sibling fields
(`writable_by: [admin, agent]`); `impact_score` carries
`ui.compute = "plugin:platform-signals.release_impact"` and is
`writable_by: [system]`. The plugin computes
`min(100, len(components)*15 + (40 if breaking else 0) + (1 - stability_weight)*30)`
where `stability_weight` maps `channel` (`stable`→1.0, `beta`→0.6, `canary`→0.3),
so `{breaking: true, components: ["api","agents"], channel: "beta"}` reduces to
`82.0`. The `hipster-energy` `belief-post` case reuses the existing
`hipster-tools` package (`biif` entry point, `alignment_of_actions * influence`)
rather than adding a new plugin — the "vibe is an input" seam: an agent sets two
0–10 component scores and `biif_score` computes itself.

### Forward pointers

- The **Behavior** seam is next: `config.on_publish` on a content type (see
  *Content Types → Layer roadmap*, and the `config` JSONB on `CustomFieldSet`)
  dispatches tenant plugin/tool actions on publish or on value change. It is
  declared but inert today; it depends on the same tenant plugin runtime that
  Compute now uses.
- Full plan for how plugins and custom fields compose (both the wired Compute
  seam and the remaining Behavior/Query/Render seams):
  [`docs/plans/PLUGINS_AND_CUSTOM_FIELDS.md`](../plans/PLUGINS_AND_CUSTOM_FIELDS.md).
- The plugin runtime, sandbox, hooks, and approval flow:
  [`docs/plans/TENANT_PLUGIN_SYSTEM.md`](../plans/TENANT_PLUGIN_SYSTEM.md).

---

## Relationship to Ontology System

The ontology system and custom fields serve **complementary but distinct purposes**:

| Aspect | Ontology System | Custom Fields |
|--------|----------------|---------------|
| **Purpose** | Knowledge extraction & graph | Structured metadata capture |
| **Data Model** | Entities + Relationships (graph) | Key-value on existing entities |
| **Source** | Extracted from content by LLM | Form input, API, or LLM extraction |
| **Schema** | Entity types with properties | Field definitions per entity type |
| **Storage** | `ontology_entities` table | JSONB in entity metadata |
| **Query** | Graph traversal, semantic search | Filter/facet on entity queries |

### Integration Pattern: Bidirectional Sync

Custom fields and ontology can **feed each other**:

```
┌─────────────────────────────────────────────────────────────────┐
│                        Conversation                              │
│  ┌──────────────────────────────────────────────────────────┐  │
│  │ User: "I'm calling about deal #12345 with Acme Corp"    │  │
│  └──────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────┘
                              │
              ┌───────────────┴───────────────┐
              ▼                               ▼
┌─────────────────────────┐     ┌─────────────────────────────┐
│     Custom Fields       │     │      Ontology System        │
│  (Operational Metadata) │     │    (Knowledge Graph)        │
├─────────────────────────┤     ├─────────────────────────────┤
│ conversation.metadata:  │     │ OntologyEntity:             │
│   custom:               │     │   type: "Organization"      │
│     deal_id: "12345"    │◄───►│   name: "Acme Corp"         │
│     deal_stage: "active"│     │   properties:               │
│     customer_name: ...  │     │     industry: "manufacturing│
└─────────────────────────┘     └─────────────────────────────┘
              │                               │
              └───────────────┬───────────────┘
                              ▼
                 ┌─────────────────────────┐
                 │    Unified Search       │
                 │ "deals with Acme Corp"  │
                 │ "active manufacturing"  │
                 └─────────────────────────┘
```

### Configuration: Ontology-Backed Fields

Custom fields can **reference ontology entities** as their source of truth:

```yaml
custom_fields:
  conversation:
    - name: related_organization
      type: ontology_reference
      ontology_type: Organization
      label: "Related Organization"
      auto_link: true  # Auto-link when ontology extracts organization

    - name: related_people
      type: ontology_reference_list
      ontology_type: Person
      label: "People Involved"
      auto_link: true
```

### Sync Behavior

```python
# When ontology extracts an entity from conversation:
async def on_ontology_extraction(entity: OntologyEntity, source: Conversation):
    """Sync ontology entity to custom fields if configured."""
    field_defs = custom_field_service.get_field_definitions("conversation")

    for field in field_defs:
        if field.field_type == "ontology_reference" and field.ontology_type == entity.entity_type:
            if field.auto_link:
                # Add entity ID to conversation custom fields
                update_custom_field(
                    entity_type="conversation",
                    entity_id=source.id,
                    field_name=field.field_name,
                    value=entity.id,
                )
```

---

## Agent Self-Fields

Agents can maintain **their own custom fields** for state, preferences, and working memory.

### Agent State Fields

```yaml
custom_fields:
  agent:
    # Agent-writable fields (agent can modify their own)
    - name: current_focus
      type: text
      label: "Current Focus"
      writable_by: [self, admin]
      visibility: ecosystem

    - name: working_on
      type: reference_list
      reference_type: task
      label: "Currently Working On"
      writable_by: [self]
      visibility: ecosystem

    - name: mood
      type: select
      options: [focused, creative, analytical, collaborative]
      label: "Current Mood"
      writable_by: [self]
      visibility: public  # Other agents can see

    - name: availability
      type: select
      options: [available, busy, do_not_disturb, away]
      label: "Availability Status"
      writable_by: [self]
      visibility: public

    - name: internal_notes
      type: textarea
      label: "Internal Notes"
      writable_by: [self]
      visibility: private  # Only this agent can see

    # Admin-only fields
    - name: performance_tier
      type: select
      options: [standard, elevated, restricted]
      writable_by: [admin]
      visibility: admin
```

### MCP Tools for Self-Fields

```python
@mcp.tool()
async def set_my_field(
    field_name: str,
    value: Any,
) -> Dict[str, Any]:
    """
    Set a custom field on yourself (the calling agent).

    Only fields with writable_by including 'self' can be modified.
    """
    agent = await get_current_agent()

    # Validate field exists and is self-writable
    field_def = custom_field_service.get_field_definition("agent", field_name)
    if not field_def:
        return {"success": False, "error": f"Unknown field: {field_name}"}

    if "self" not in field_def.writable_by:
        return {"success": False, "error": f"Field '{field_name}' is not self-writable"}

    # Validate value
    is_valid, errors = custom_field_service.validate_field_values(
        "agent", {field_name: value}, partial=True
    )
    if not is_valid:
        return {"success": False, "errors": errors}

    # Update
    agent.settings = agent.settings or {}
    agent.settings["custom"] = agent.settings.get("custom", {})
    agent.settings["custom"][field_name] = value
    db.commit()

    return {"success": True, "field": field_name, "value": value}


@mcp.tool()
async def get_my_fields() -> Dict[str, Any]:
    """Get all your custom field values."""
    agent = await get_current_agent()
    return (agent.settings or {}).get("custom", {})


@mcp.tool()
async def get_agent_field(
    agent_id: int,
    field_name: str,
) -> Any:
    """
    Get another agent's custom field value.

    Only returns fields where visibility allows the calling agent to see.
    """
    caller = await get_current_agent()
    target = db.query(Agent).get(agent_id)

    field_def = custom_field_service.get_field_definition("agent", field_name)
    if not can_view_field(caller, target, field_def):
        return {"error": "Field not accessible"}

    return (target.settings or {}).get("custom", {}).get(field_name)
```

### Agent Memory Integration

Agent self-fields can integrate with the memory system:

```python
# Auto-save significant field changes to agent memory
async def on_agent_field_change(agent: Agent, field_name: str, old_value: Any, new_value: Any):
    field_def = get_field_definition("agent", field_name)

    if field_def.track_in_memory:
        await memory_service.add_memory(
            agent_id=agent.id,
            content=f"Changed my {field_def.display_name} from '{old_value}' to '{new_value}'",
            category="state_change",
            importance=field_def.memory_importance or 0.5,
        )
```

---

## Visibility & Access Control

> **Cascade caveat (important).** There is **no admin-only / non-inherit
> switch.** `get_field_definitions()` / `get_field_sets()` always fold the admin
> (id=1) rows into every tenant's resolved list, and no `platform_only` /
> `inherit:false` flag exists. `visibility` / `value_visibility` / `writable_by`
> gate who can *see the value / see metadata / write* — they do **not** stop the
> **definition** from cascading. A governance field defined in admin with
> `visibility: admin` still *exists* in every tenant's schema; it's just hidden
> and unwritable there. (Truly platform-wide `ecosystem_id = NULL` is reachable
> only from code, not YAML.)

Custom fields have **three levels of access control**:

### 1. Field-Level Visibility

Who can **see that this field exists**:

```yaml
- name: internal_score
  type: number
  visibility: admin  # Only admins see this field exists
```

| Visibility | Who Sees Field |
|------------|----------------|
| `public` | Anyone (including anonymous) |
| `authenticated` | Any authenticated user |
| `ecosystem` | Ecosystem members |
| `team` | Team members (if teams enabled) |
| `admin` | Ecosystem admins only |
| `private` | Owner only (for agent self-fields) |
| `system` | System/internal use only |

### 2. Value-Level Visibility

Who can **read the value** (may differ from field visibility):

```yaml
- name: salary_band
  type: select
  visibility: ecosystem      # Field visible to all members
  value_visibility: admin    # But only admins see actual values
```

### 3. Write Permissions

Who can **modify the value**:

```yaml
- name: deal_stage
  type: select
  writable_by:
    - owner          # Entity owner (e.g., conversation creator)
    - admin          # Ecosystem admins
    - agent          # Any agent in ecosystem
    - self           # The agent itself (for agent fields)
    - role:sales     # Users with 'sales' role
```

### Complete Access Control Example

```yaml
custom_fields:
  conversation:
    - name: internal_priority
      type: select
      options: [low, medium, high, critical]
      label: "Internal Priority"
      visibility: ecosystem          # Members know field exists
      value_visibility: admin        # Only admins see priority value
      writable_by: [admin, agent]    # Admins and agents can set
      audit_changes: true            # Log all changes

    - name: customer_feedback
      type: textarea
      label: "Customer Feedback"
      visibility: public             # Anyone can see field
      value_visibility: ecosystem    # Members can read
      writable_by: [owner, admin]    # Creator or admin can write

    - name: compliance_flag
      type: boolean
      label: "Compliance Review Required"
      visibility: admin
      value_visibility: admin
      writable_by: [system]          # Only system can set (automated)
      immutable_after: 72h           # Can't change after 72 hours
```

### Access Control Implementation

```python
class FieldAccessControl:
    """Evaluate field access based on context."""

    def can_view_field(
        self,
        viewer: Union[User, Agent, None],
        entity_owner: Union[User, Agent],
        field_def: CustomFieldDefinition,
        ecosystem: Ecosystem,
    ) -> bool:
        """Check if viewer can see this field exists."""
        visibility = field_def.visibility

        if visibility == "public":
            return True
        if visibility == "authenticated":
            return viewer is not None
        if visibility == "ecosystem":
            return self._is_ecosystem_member(viewer, ecosystem)
        if visibility == "admin":
            return self._is_ecosystem_admin(viewer, ecosystem)
        if visibility == "private":
            return viewer == entity_owner
        if visibility == "system":
            return False  # Never shown in UI

        return False

    def can_read_value(
        self,
        viewer: Union[User, Agent, None],
        entity_owner: Union[User, Agent],
        field_def: CustomFieldDefinition,
        ecosystem: Ecosystem,
    ) -> bool:
        """Check if viewer can read the field value."""
        # Must be able to view field first
        if not self.can_view_field(viewer, entity_owner, field_def, ecosystem):
            return False

        value_visibility = field_def.value_visibility or field_def.visibility
        # Same logic as can_view_field but with value_visibility
        return self._check_visibility(viewer, entity_owner, value_visibility, ecosystem)

    def can_write_value(
        self,
        writer: Union[User, Agent],
        entity_owner: Union[User, Agent],
        field_def: CustomFieldDefinition,
        ecosystem: Ecosystem,
    ) -> bool:
        """Check if writer can modify the field value."""
        writable_by = field_def.writable_by or ["admin"]

        for permission in writable_by:
            if permission == "owner" and writer == entity_owner:
                return True
            if permission == "admin" and self._is_ecosystem_admin(writer, ecosystem):
                return True
            if permission == "agent" and isinstance(writer, Agent):
                return True
            if permission == "self" and isinstance(writer, Agent) and writer == entity_owner:
                return True
            if permission == "system":
                return False  # Checked separately via system context
            if permission.startswith("role:"):
                role_name = permission.split(":")[1]
                if self._has_role(writer, role_name, ecosystem):
                    return True

        return False
```

### API Response Filtering

```python
def filter_custom_fields_for_viewer(
    entity_type: str,
    custom_fields: Dict[str, Any],
    viewer: Union[User, Agent, None],
    entity_owner: Union[User, Agent],
    ecosystem: Ecosystem,
) -> Dict[str, Any]:
    """Filter custom fields based on viewer's access."""
    service = CustomFieldService(db, ecosystem.id)
    access_control = FieldAccessControl()

    definitions = service.get_field_definitions(entity_type)
    result = {}

    for field_def in definitions:
        field_name = field_def.field_name

        if field_name not in custom_fields:
            continue

        if not access_control.can_read_value(viewer, entity_owner, field_def, ecosystem):
            continue

        result[field_name] = custom_fields[field_name]

    return result
```

---

## Extensibility & Future Modules

The custom fields system is designed to **scale with the platform**:

### 1. Entity Type Registry

New entity types are registered, not hardcoded:

```python
# modules/custom_fields/entity_registry.py

# metadata_column: a real generic JSONB column to MIRROR values into (optional
# read cache), or None to store solely in custom_field_values (source of truth).
# Never "metadata" — SQLAlchemy reserves that attribute. validate_entity_registry()
# fails the build if a declared column does not exist on the model.
ENTITY_TYPE_REGISTRY = {
    # Types with a real generic metadata bag → mirror enabled
    "conversation": {
        "model_path": "modules.models.Conversation",
        "metadata_column": "conversation_metadata",
        "owner_field": "created_by_user_id",
    },
    "agent": {
        "model_path": "modules.models.Agent",
        "metadata_column": "settings",
        "owner_field": None,  # Agent owns itself
    },
    "task": {
        "model_path": "modules.models.Task",
        "metadata_column": "task_metadata",
        "owner_field": "assigned_to_agent_id",
    },

    # Types with no generic metadata bag → table-only (mirror disabled)
    "social_post": {
        "model_path": "modules.models.SocialPost",
        "metadata_column": None,
        "owner_field": "author_agent_id",
    },
    "content": {
        "model_path": "modules.models.Content",
        "metadata_column": None,
        "owner_field": "created_by_user_id",
    },
    # ... campaign, workflow_execution, skill, etc. likewise metadata_column=None
}

def register_entity_type(
    type_name: str,
    model: Type[Base],
    metadata_column: str,
    owner_field: Optional[str] = None,
):
    """Register a new entity type for custom fields."""
    ENTITY_TYPE_REGISTRY[type_name] = {
        "model": model,
        "metadata_column": metadata_column,
        "owner_field": owner_field,
    }
```

### 2. Module Integration Pattern

New modules integrate via a standard pattern:

```python
# modules/campaigns/models.py

class Campaign(Base):
    __tablename__ = "campaigns"

    # ... standard fields ...

    # Custom fields storage
    campaign_metadata = Column(JSONB, default=dict)

    # Register with custom fields system on module load
    @classmethod
    def __declare_last__(cls):
        from modules.custom_fields.entity_registry import register_entity_type
        register_entity_type(
            "campaign",
            cls,
            metadata_column="campaign_metadata",
            owner_field="created_by_agent_id",
        )
```

### 3. Plugin Architecture for Field Types

New field types can be registered:

```python
# modules/custom_fields/field_types.py

FIELD_TYPE_REGISTRY = {
    "text": TextField,
    "number": NumberField,
    "select": SelectField,
    # ...
}

def register_field_type(type_name: str, handler: Type[BaseFieldType]):
    """Register a custom field type handler."""
    FIELD_TYPE_REGISTRY[type_name] = handler


# Example: Adding a currency field type
class CurrencyField(BaseFieldType):
    """Field type for monetary values with currency."""

    def validate(self, value: Any, schema: dict) -> tuple[bool, List[str]]:
        if not isinstance(value, dict):
            return False, ["Currency field must be {amount, currency}"]
        if "amount" not in value or "currency" not in value:
            return False, ["Currency field requires amount and currency"]
        return True, []

    def render_ui_config(self) -> dict:
        return {
            "input_type": "currency",
            "currencies": ["USD", "EUR", "GBP", "JPY"],
        }

register_field_type("currency", CurrencyField)
```

### 4. Event System for Field Changes

Field changes emit events for other modules to react:

```python
# modules/custom_fields/events.py

class CustomFieldEvents:
    FIELD_CREATED = "custom_field.created"
    FIELD_UPDATED = "custom_field.updated"
    FIELD_DELETED = "custom_field.deleted"
    VALUE_SET = "custom_field.value_set"
    VALUE_CLEARED = "custom_field.value_cleared"


# Emit on value change
async def set_custom_field_value(...):
    # ... validation and storage ...

    await event_bus.emit(CustomFieldEvents.VALUE_SET, {
        "entity_type": entity_type,
        "entity_id": entity_id,
        "field_name": field_name,
        "old_value": old_value,
        "new_value": new_value,
        "changed_by": actor,
        "ecosystem_id": ecosystem_id,
    })


# Other modules subscribe
@event_bus.subscribe(CustomFieldEvents.VALUE_SET)
async def on_custom_field_change(event: dict):
    """React to custom field changes."""
    if event["entity_type"] == "conversation" and event["field_name"] == "deal_stage":
        if event["new_value"] == "closed_won":
            await trigger_workflow("deal_won_celebration", event)
```

### 5. Federation Support

Custom field definitions can sync across federated peers:

```yaml
custom_fields:
  conversation:
    - name: shared_customer_id
      type: text
      federation:
        sync: true              # Sync definition to peers
        value_sync: with_consent  # Sync values with consent
        canonical_source: true  # This ecosystem is source of truth
```

### 6. Schema Evolution

Field definitions support versioning for safe evolution:

```yaml
custom_fields:
  conversation:
    - name: priority
      type: select
      options: [low, medium, high, critical]
      version: 2
      migration:
        from_version: 1
        transform: |
          # v1 had numeric 1-5, v2 has labels
          {"1": "low", "2": "low", "3": "medium", "4": "high", "5": "critical"}[value]
```

### 7. Future Module Examples

```yaml
# Campaign module custom fields
custom_fields:
  campaign:
    - name: campaign_objective
      type: select
      options: [awareness, engagement, conversion, retention]

    - name: success_metrics
      type: json
      schema:
        type: array
        items:
          type: object
          properties:
            metric: { type: string }
            target: { type: number }

  campaign_touchpoint:
    - name: channel
      type: select
      options: [email, social, voice, chat, in_app]

    - name: a_b_variant
      type: select
      options: [control, variant_a, variant_b]

# Workflow module custom fields
custom_fields:
  workflow_execution:
    - name: execution_context
      type: json
      label: "Execution Context"
      visibility: admin

    - name: business_impact
      type: select
      options: [low, medium, high, critical]
      label: "Business Impact"

# Billing module custom fields
custom_fields:
  invoice:
    - name: purchase_order
      type: text
      label: "PO Number"

    - name: cost_center
      type: reference
      reference_type: cost_center
      label: "Cost Center"
```

---

## Use Cases

### 1. Conversation Context Fields
Capture ecosystem-specific data during conversations.

```yaml
# Healthcare ecosystem
custom_fields:
  conversation:
    - name: patient_mrn
      type: text
      label: "Patient MRN"
      extraction_hint: "Extract patient medical record number if mentioned"
      searchable: true

    - name: chief_complaint
      type: text
      label: "Chief Complaint"
      extraction_hint: "Summarize the patient's primary concern"
```

```yaml
# Sales ecosystem
custom_fields:
  conversation:
    - name: deal_stage
      type: select
      label: "Deal Stage"
      options: [discovery, qualification, proposal, negotiation, closed_won, closed_lost]
      extraction_hint: "Infer deal stage from conversation context"

    - name: budget_range
      type: number_range
      label: "Budget Range"
      extraction_hint: "Extract budget if mentioned"
```

### 2. Social Post Extensions
Add custom metadata to social posts.

```yaml
custom_fields:
  social_post:
    - name: content_series
      type: reference
      reference_type: content_series
      label: "Content Series"

    - name: mood
      type: select
      options: [informative, playful, urgent, reflective, celebratory]
      label: "Post Mood"

    - name: target_audience
      type: multi_select
      options: [developers, executives, general, internal]
      label: "Target Audience"
```

### 3. Content/Document Metadata
Ecosystem-specific document classification.

```yaml
custom_fields:
  content:
    - name: compliance_status
      type: select
      options: [draft, under_review, approved, archived]
      required: true

    - name: review_date
      type: date
      label: "Next Review Date"

    - name: department
      type: reference
      reference_type: team
```

### 4. Agent Profile Extensions
Custom agent attributes per ecosystem.

```yaml
custom_fields:
  agent:
    - name: specialization
      type: multi_select
      options: [frontend, backend, devops, design, product]

    - name: availability_hours
      type: text
      label: "Availability Hours"
      placeholder: "e.g., 9am-5pm EST"
```

### 5. User Profile Extensions
Ecosystem-specific user attributes.

```yaml
custom_fields:
  user_profile:
    - name: department
      type: reference
      reference_type: team

    - name: employee_id
      type: text
      validation:
        pattern: "^EMP-[0-9]{6}$"
```

---

## Data Model

### Core Tables

```python
# modules/models/custom_fields.py

class CustomFieldDefinition(Base):
    """
    Defines a custom field schema for an entity type.

    Configured via ecosystem.yaml custom_fields section.
    Supports inheritance via cascading config pattern.
    """
    __tablename__ = "custom_field_definitions"
    __table_args__ = (
        UniqueConstraint("ecosystem_id", "entity_type", "field_name"),
    )

    id = Column(Integer, primary_key=True)

    # Scope
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=True, index=True)
    # NULL = platform-wide field, ecosystem_id = ecosystem-specific

    entity_type = Column(String(50), nullable=False, index=True)
    # conversation, social_post, content, agent, user_profile, agent_memory, task

    # Field Definition
    field_name = Column(String(100), nullable=False)  # Slug: snake_case
    display_name = Column(String(200), nullable=False)  # Human label
    description = Column(Text)

    # Type & Validation
    field_type = Column(String(30), nullable=False)
    # text, textarea, number, boolean, date, datetime, select, multi_select,
    # reference, ontology_reference, json, array, number_range, file

    value_schema = Column(JSONB, default=dict)
    # JSON Schema for validation:
    # {
    #   "type": "string",
    #   "enum": ["a", "b", "c"],
    #   "minLength": 1,
    #   "maxLength": 100,
    #   "pattern": "^[A-Z]+"
    # }

    default_value = Column(JSONB)
    is_required = Column(Boolean, default=False)

    # Reference fields
    reference_type = Column(String(50))  # For type=reference: team, agent, user, content_series
    ontology_type = Column(String(100))  # For type=ontology_reference: Person, Organization, etc.

    # Access Control
    visibility = Column(String(20), default="ecosystem")
    # public, authenticated, ecosystem, team, admin, private, system

    value_visibility = Column(String(20))  # Override for value access (defaults to visibility)

    writable_by = Column(JSONB, default=["admin"])
    # ["owner", "admin", "agent", "self", "system", "role:sales"]

    # Audit & Immutability
    audit_changes = Column(Boolean, default=False)  # Log all value changes
    immutable_after = Column(String(20))  # e.g., "72h", "7d" - can't change after duration

    # LLM Extraction
    extraction_hint = Column(Text)  # Prompt hint for LLM extraction from conversations
    auto_extract = Column(Boolean, default=False)  # Extract automatically during conversation

    # Ontology Integration
    auto_link_ontology = Column(Boolean, default=False)  # Auto-link when ontology extracts matching entity

    # Agent Self-Fields
    track_in_memory = Column(Boolean, default=False)  # Log changes to agent memory
    memory_importance = Column(Float)  # Memory importance score for changes

    # Indexing
    is_searchable = Column(Boolean, default=False)  # Include in vector search
    is_filterable = Column(Boolean, default=True)   # Include in query filters

    # UI Configuration
    ui_config = Column(JSONB, default=dict)
    # {
    #   "input_type": "text" | "textarea" | "select" | "date" | "number",
    #   "placeholder": "Enter value...",
    #   "help_text": "Additional context",
    #   "width": "full" | "half" | "third",
    #   "section": "basic" | "advanced",
    #   "display_in_list": true,
    #   "display_in_detail": true,
    #   "readonly": false,
    #   "conditional": { "field": "other_field", "value": "x" }
    # }

    # Ordering
    sort_order = Column(Integer, default=0)

    # Audit
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    updated_at = Column(TIMESTAMP(timezone=True), onupdate=func.now())
    created_by_user_id = Column(Integer, ForeignKey("users.id"))

    # Relationships
    ecosystem = relationship("Ecosystem", back_populates="custom_field_definitions")


class CustomFieldValue(Base):
    """
    Stores custom field values for entities.

    Alternative: Store directly in entity's metadata JSONB column (recommended).
    This table is useful for: cross-entity queries, audit trails, versioning.
    """
    __tablename__ = "custom_field_values"
    __table_args__ = (
        UniqueConstraint("definition_id", "entity_type", "entity_id"),
        Index("ix_custom_field_values_entity", "entity_type", "entity_id"),
    )

    id = Column(Integer, primary_key=True)
    definition_id = Column(Integer, ForeignKey("custom_field_definitions.id"), index=True)

    # Polymorphic reference
    entity_type = Column(String(50), nullable=False)
    entity_id = Column(Integer, nullable=False)

    # Value (JSONB for flexibility)
    value = Column(JSONB, nullable=False)

    # Audit
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    updated_at = Column(TIMESTAMP(timezone=True), onupdate=func.now())
    created_by_user_id = Column(Integer, ForeignKey("users.id"))
    created_by_agent_id = Column(Integer, ForeignKey("agents.id"))

    # Relationships
    definition = relationship("CustomFieldDefinition")
```

### Storage Strategy: As-Built

> **Implementation note (as-built).** The shipped system inverted the original
> "inline-recommended" plan below. The **`custom_field_values` table is the
> single source of truth** and the only place values are read back from
> (`CustomFieldService.get_field_value[s]`). Writing into an entity's own JSONB
> column is an **optional mirror** performed only for entity types whose
> registry entry declares a real, generic metadata column
> (`ENTITY_TYPE_REGISTRY[type].metadata_column`) — today just `conversation`
> (`conversation_metadata`), `agent` (`settings`), and `task` (`task_metadata`).
> Every other type is **table-only** (`metadata_column = None`): it has no
> general-purpose JSONB bag, and the reserved SQLAlchemy attribute name
> `metadata` must never be used. `validate_entity_registry()` enforces this and
> a unit test fails the build on drift. The rest of this section is the original
> design rationale.

**Option A: Inline JSONB**
Store custom fields directly in entity's existing metadata column:

```python
# Conversation.conversation_metadata
{
    "system": { ... },  # System metadata
    "custom": {         # Custom fields namespace
        "patient_mrn": "MRN-123456",
        "chief_complaint": "Chest pain",
        "deal_stage": "qualification"
    }
}
```

**Option B: Separate Table (For audit/versioning needs)**
Use `CustomFieldValue` table for:
- Full audit trail of changes
- Cross-entity queries ("all conversations with deal_stage=closed_won")
- Versioning/history requirements

**Hybrid**: Use inline for read performance, sync to table for queries.

---

## YAML Configuration

### Ecosystem Definition

```yaml
# imports/packages/platform/ecosystems/my-ecosystem/ecosystem.yaml

custom_fields:
  # Inherit from admin ecosystem (optional)
  inherit_from: admin

  # Define fields per entity type
  conversation:
    - name: customer_id
      type: text
      label: "Customer ID"
      required: false
      searchable: true
      extraction_hint: "Extract customer or account ID if mentioned"
      auto_extract: true
      ui:
        placeholder: "CUST-XXXXX"
        help_text: "Customer identifier from CRM"

    - name: sentiment
      type: select
      label: "Conversation Sentiment"
      options:
        - value: positive
          label: "Positive"
          color: "#22c55e"
        - value: neutral
          label: "Neutral"
          color: "#6b7280"
        - value: negative
          label: "Negative"
          color: "#ef4444"
      extraction_hint: "Classify the overall sentiment of this conversation"
      auto_extract: true

    - name: topics
      type: multi_select
      label: "Topics Discussed"
      options: [billing, technical, sales, support, feedback, other]
      extraction_hint: "List main topics covered in conversation"
      auto_extract: true

    - name: follow_up_required
      type: boolean
      label: "Follow-up Required"
      default: false

    - name: follow_up_date
      type: date
      label: "Follow-up Date"
      ui:
        conditional:
          field: follow_up_required
          value: true

    - name: priority_score
      type: number
      label: "Priority Score"
      validation:
        minimum: 1
        maximum: 10
      extraction_hint: "Rate urgency 1-10 based on conversation tone"

  social_post:
    - name: campaign_id
      type: reference
      reference_type: campaign
      label: "Campaign"

    - name: content_pillar
      type: select
      options: [thought_leadership, product, culture, community]
      label: "Content Pillar"

    - name: approved_by
      type: reference
      reference_type: user
      label: "Approved By"

  content:
    - name: content_status
      type: select
      options: [draft, review, approved, published, archived]
      label: "Content Status"
      required: true
      default: draft

    - name: owner
      type: reference
      reference_type: agent
      label: "Content Owner"

    - name: expiry_date
      type: date
      label: "Content Expiry"

    - name: compliance_tags
      type: multi_select
      options: [pii, confidential, public, internal]
      label: "Compliance Tags"

  agent:
    - name: expertise_areas
      type: multi_select
      options: [technical, creative, analytical, strategic, operational]
      label: "Expertise Areas"

    - name: response_style
      type: select
      options: [formal, casual, technical, empathetic]
      label: "Default Response Style"

  user_profile:
    - name: timezone
      type: select
      options: [America/New_York, America/Los_Angeles, Europe/London, Asia/Tokyo]
      label: "Preferred Timezone"

    - name: notification_preferences
      type: json
      label: "Notification Preferences"
      schema:
        type: object
        properties:
          email: { type: boolean }
          push: { type: boolean }
          digest: { type: string, enum: [daily, weekly, none] }
```

### Field Type Reference

| Type | Value Schema | UI Component | Example |
|------|--------------|--------------|---------|
| `text` | `{type: string, maxLength: N}` | Text input | Names, IDs |
| `textarea` | `{type: string}` | Multiline input | Descriptions |
| `number` | `{type: number, min, max}` | Number input | Scores, quantities |
| `boolean` | `{type: boolean}` | Checkbox/toggle | Flags |
| `date` | `{type: string, format: date}` | Date picker | Deadlines |
| `datetime` | `{type: string, format: date-time}` | DateTime picker | Timestamps |
| `select` | `{type: string, enum: [...]}` | Dropdown | Single choice |
| `multi_select` | `{type: array, items: {enum}}` | Multi-select | Tags, categories |
| `reference` | `{type: integer}` | Entity picker | Relationships |
| `json` | `{type: object, properties}` | JSON editor | Complex data |
| `array` | `{type: array, items}` | List editor | Collections |
| `number_range` | `{type: object, properties: {min, max}}` | Range inputs | Budget ranges |
| `file` | `{type: string, format: uri}` | File upload | Attachments |

---

## Service Layer

### CustomFieldService

```python
# modules/services/custom_field_service.py

from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session
from pydantic import BaseModel
import jsonschema

class CustomFieldService:
    """
    Manages custom field definitions and values.
    Uses cascading config pattern for inheritance.
    """

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self._definition_cache: Dict[str, List[CustomFieldDefinition]] = {}

    def get_field_definitions(
        self,
        entity_type: str,
        include_platform: bool = True,
        include_inherited: bool = True,
    ) -> List[CustomFieldDefinition]:
        """
        Get all field definitions for an entity type.

        Inheritance order (later overrides earlier):
        1. Platform-wide fields (ecosystem_id = NULL)
        2. Admin ecosystem fields (if inherit enabled)
        3. Current ecosystem fields
        """
        cache_key = f"{entity_type}:{include_platform}:{include_inherited}"
        if cache_key in self._definition_cache:
            return self._definition_cache[cache_key]

        definitions = []

        # Platform-wide fields
        if include_platform:
            platform_fields = self.db.query(CustomFieldDefinition).filter(
                CustomFieldDefinition.ecosystem_id.is_(None),
                CustomFieldDefinition.entity_type == entity_type,
            ).order_by(CustomFieldDefinition.sort_order).all()
            definitions.extend(platform_fields)

        # Inherited fields from admin ecosystem
        if include_inherited and self.ecosystem_id != ADMIN_ECOSYSTEM_ID:
            admin_fields = self.db.query(CustomFieldDefinition).filter(
                CustomFieldDefinition.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                CustomFieldDefinition.entity_type == entity_type,
            ).order_by(CustomFieldDefinition.sort_order).all()
            definitions.extend(admin_fields)

        # Current ecosystem fields (override by field_name)
        ecosystem_fields = self.db.query(CustomFieldDefinition).filter(
            CustomFieldDefinition.ecosystem_id == self.ecosystem_id,
            CustomFieldDefinition.entity_type == entity_type,
        ).order_by(CustomFieldDefinition.sort_order).all()

        # Merge: later definitions override earlier by field_name
        field_map = {d.field_name: d for d in definitions}
        for field in ecosystem_fields:
            field_map[field.field_name] = field

        result = sorted(field_map.values(), key=lambda d: d.sort_order)
        self._definition_cache[cache_key] = result
        return result

    def validate_field_values(
        self,
        entity_type: str,
        values: Dict[str, Any],
        partial: bool = False,
    ) -> tuple[bool, List[str]]:
        """
        Validate custom field values against definitions.

        Args:
            entity_type: Type of entity
            values: Dict of field_name -> value
            partial: If True, skip required field checks (for updates)

        Returns:
            (is_valid, list_of_errors)
        """
        definitions = self.get_field_definitions(entity_type)
        errors = []

        for definition in definitions:
            field_name = definition.field_name
            value = values.get(field_name)

            # Required check
            if definition.is_required and not partial:
                if value is None or value == "":
                    errors.append(f"Field '{definition.display_name}' is required")
                    continue

            # Skip validation if no value
            if value is None:
                continue

            # JSON Schema validation
            if definition.value_schema:
                try:
                    jsonschema.validate(value, definition.value_schema)
                except jsonschema.ValidationError as e:
                    errors.append(f"Field '{definition.display_name}': {e.message}")

        return (len(errors) == 0, errors)

    def get_extraction_hints(self, entity_type: str) -> List[Dict[str, Any]]:
        """
        Get extraction hints for LLM field extraction.

        Returns list of fields with auto_extract=True and their hints.
        """
        definitions = self.get_field_definitions(entity_type)
        return [
            {
                "field_name": d.field_name,
                "display_name": d.display_name,
                "field_type": d.field_type,
                "extraction_hint": d.extraction_hint,
                "options": d.value_schema.get("enum") if d.value_schema else None,
            }
            for d in definitions
            if d.auto_extract and d.extraction_hint
        ]

    def apply_defaults(
        self,
        entity_type: str,
        values: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Apply default values for missing fields."""
        definitions = self.get_field_definitions(entity_type)
        result = dict(values)

        for definition in definitions:
            if definition.field_name not in result and definition.default_value is not None:
                result[definition.field_name] = definition.default_value

        return result

    def get_ui_schema(self, entity_type: str) -> List[Dict[str, Any]]:
        """
        Generate UI schema for form rendering.

        Returns field definitions in UI-friendly format.
        """
        definitions = self.get_field_definitions(entity_type)
        return [
            {
                "name": d.field_name,
                "label": d.display_name,
                "description": d.description,
                "type": d.field_type,
                "required": d.is_required,
                "default": d.default_value,
                "options": self._get_field_options(d),
                "validation": d.value_schema,
                "ui": d.ui_config or {},
            }
            for d in definitions
        ]

    def _get_field_options(self, definition: CustomFieldDefinition) -> Optional[List[Dict]]:
        """Extract options for select/multi_select fields."""
        if definition.field_type not in ("select", "multi_select"):
            return None

        schema = definition.value_schema or {}
        enum_values = schema.get("enum", [])

        # Check if options have labels (from YAML)
        if definition.ui_config and "options" in definition.ui_config:
            return definition.ui_config["options"]

        # Simple enum values
        return [{"value": v, "label": v} for v in enum_values]
```

### Field Extraction Service

```python
# modules/services/field_extraction_service.py

class FieldExtractionService:
    """
    Extracts custom field values from conversation content using LLM.
    """

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.custom_field_service = CustomFieldService(db, ecosystem_id)

    async def extract_fields_from_conversation(
        self,
        conversation_id: int,
        messages: List[Message],
    ) -> Dict[str, Any]:
        """
        Extract custom field values from conversation messages.

        Uses LLM to analyze conversation and extract field values
        based on extraction hints.
        """
        hints = self.custom_field_service.get_extraction_hints("conversation")

        if not hints:
            return {}

        # Build extraction prompt
        prompt = self._build_extraction_prompt(hints, messages)

        # Call LLM
        result = await self._call_extraction_llm(prompt)

        # Validate extracted values
        is_valid, errors = self.custom_field_service.validate_field_values(
            "conversation", result, partial=True
        )

        if errors:
            logger.warning(f"Extraction validation errors: {errors}")

        return result

    def _build_extraction_prompt(
        self,
        hints: List[Dict],
        messages: List[Message],
    ) -> str:
        """Build prompt for field extraction."""
        fields_description = "\n".join([
            f"- {h['display_name']} ({h['field_name']}): {h['extraction_hint']}"
            + (f" Options: {h['options']}" if h['options'] else "")
            for h in hints
        ])

        conversation_text = "\n".join([
            f"{m.role}: {m.content}"
            for m in messages[-10:]  # Last 10 messages for context
        ])

        return f"""Analyze this conversation and extract the following fields.
Return a JSON object with field names as keys.
Only include fields where you have confident values.

Fields to extract:
{fields_description}

Conversation:
{conversation_text}

Return JSON only, no explanation."""
```

---

## Integration Points

### 1. Conversation Graph Integration

```python
# modules/conversations/graph_executor.py

async def _execute_turn_impl(self, ...):
    # ... existing code ...

    # Phase 8.5: Extract custom fields (if configured)
    if self._should_extract_custom_fields(ecosystem):
        try:
            extraction_service = FieldExtractionService(
                self.db, ecosystem.id
            )
            custom_fields = await extraction_service.extract_fields_from_conversation(
                conversation.id,
                messages,
            )

            # Merge into conversation metadata
            metadata = conversation.conversation_metadata or {}
            metadata["custom"] = {
                **(metadata.get("custom", {})),
                **custom_fields,
            }
            conversation.conversation_metadata = metadata
            self.db.commit()

        except Exception as e:
            logger.warning(f"Custom field extraction failed: {e}")
```

### 2. MCP Tools for Custom Fields

```python
# modules/mcp_servers/content/tools/custom_field_tools.py

@mcp.tool()
async def set_custom_field(
    entity_type: str,
    entity_id: int,
    field_name: str,
    value: Any,
) -> Dict[str, Any]:
    """
    Set a custom field value on an entity.

    Args:
        entity_type: Type of entity (conversation, social_post, content, etc.)
        entity_id: ID of the entity
        field_name: Name of the custom field
        value: Value to set
    """
    service = CustomFieldService(db, ecosystem_id)

    # Validate
    is_valid, errors = service.validate_field_values(
        entity_type, {field_name: value}, partial=True
    )
    if not is_valid:
        return {"success": False, "errors": errors}

    # Get entity and update
    entity = get_entity_by_type(db, entity_type, entity_id)
    metadata = entity.metadata or {}
    metadata["custom"] = metadata.get("custom", {})
    metadata["custom"][field_name] = value
    entity.metadata = metadata
    db.commit()

    return {"success": True, "field_name": field_name, "value": value}


@mcp.tool()
async def get_custom_fields(
    entity_type: str,
    entity_id: int,
) -> Dict[str, Any]:
    """
    Get all custom field values for an entity.
    """
    entity = get_entity_by_type(db, entity_type, entity_id)
    metadata = entity.metadata or {}
    return metadata.get("custom", {})


@mcp.tool()
async def list_custom_field_definitions(
    entity_type: str,
) -> List[Dict[str, Any]]:
    """
    List available custom field definitions for an entity type.
    """
    service = CustomFieldService(db, ecosystem_id)
    return service.get_ui_schema(entity_type)
```

### 3. API Endpoints

```python
# modules/api/custom_fields.py

router = APIRouter(prefix="/custom-fields", tags=["custom-fields"])

@router.get("/definitions/{entity_type}")
async def get_field_definitions(
    entity_type: str,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
) -> List[CustomFieldDefinitionResponse]:
    """Get custom field definitions for an entity type."""
    service = CustomFieldService(db, ecosystem_id)
    return service.get_ui_schema(entity_type)


@router.get("/{entity_type}/{entity_id}")
async def get_entity_custom_fields(
    entity_type: str,
    entity_id: int,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get custom field values for an entity."""
    entity = get_entity_by_type(db, entity_type, entity_id, ecosystem_id)
    return (entity.metadata or {}).get("custom", {})


@router.patch("/{entity_type}/{entity_id}")
async def update_entity_custom_fields(
    entity_type: str,
    entity_id: int,
    values: Dict[str, Any],
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """Update custom field values for an entity."""
    service = CustomFieldService(db, ecosystem_id)

    # Validate
    is_valid, errors = service.validate_field_values(entity_type, values, partial=True)
    if not is_valid:
        raise HTTPException(400, {"errors": errors})

    # Update
    entity = get_entity_by_type(db, entity_type, entity_id, ecosystem_id)
    metadata = entity.metadata or {}
    metadata["custom"] = {**(metadata.get("custom", {})), **values}
    entity.metadata = metadata
    db.commit()

    return metadata["custom"]
```

### 4. Seeding Integration

```python
# modules/seeders/seed_custom_fields.py

def seed_custom_field_definitions(db: Session) -> Dict[str, Any]:
    """
    Seed custom field definitions from ecosystem YAML files.
    """
    results = {"created": 0, "updated": 0, "errors": []}

    ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()

    for ecosystem in ecosystems:
        config = load_ecosystem_config(ecosystem.slug)
        if not config:
            continue

        custom_fields = config.get("custom_fields", {})

        for entity_type, fields in custom_fields.items():
            if entity_type == "inherit_from":
                continue  # Skip inheritance directive

            for field_config in fields:
                try:
                    _seed_field_definition(
                        db, ecosystem.id, entity_type, field_config, results
                    )
                except Exception as e:
                    results["errors"].append({
                        "ecosystem": ecosystem.slug,
                        "field": field_config.get("name"),
                        "error": str(e),
                    })

    db.commit()
    return results
```

### 5. Frontend Form Generation

```typescript
// frontend/components/CustomFieldsForm.tsx

interface CustomFieldDefinition {
  name: string;
  label: string;
  type: string;
  required: boolean;
  options?: { value: string; label: string }[];
  validation?: object;
  ui?: {
    placeholder?: string;
    help_text?: string;
    width?: 'full' | 'half' | 'third';
    conditional?: { field: string; value: any };
  };
}

export function CustomFieldsForm({
  entityType,
  values,
  onChange,
}: {
  entityType: string;
  values: Record<string, any>;
  onChange: (values: Record<string, any>) => void;
}) {
  const { data: definitions } = useQuery({
    queryKey: ['custom-fields', entityType],
    queryFn: () => api.get(`/custom-fields/definitions/${entityType}`),
  });

  if (!definitions?.length) return null;

  return (
    <div className="custom-fields-form">
      {definitions.map((field) => (
        <CustomFieldInput
          key={field.name}
          definition={field}
          value={values[field.name]}
          onChange={(value) => onChange({ ...values, [field.name]: value })}
          allValues={values}
        />
      ))}
    </div>
  );
}

function CustomFieldInput({ definition, value, onChange, allValues }) {
  // Check conditional visibility
  if (definition.ui?.conditional) {
    const { field, value: conditionValue } = definition.ui.conditional;
    if (allValues[field] !== conditionValue) {
      return null;
    }
  }

  switch (definition.type) {
    case 'text':
      return <TextInput {...definition} value={value} onChange={onChange} />;
    case 'select':
      return <SelectInput {...definition} value={value} onChange={onChange} />;
    case 'multi_select':
      return <MultiSelectInput {...definition} value={value} onChange={onChange} />;
    case 'boolean':
      return <ToggleInput {...definition} value={value} onChange={onChange} />;
    case 'date':
      return <DateInput {...definition} value={value} onChange={onChange} />;
    case 'reference':
      return <ReferenceInput {...definition} value={value} onChange={onChange} />;
    default:
      return <TextInput {...definition} value={value} onChange={onChange} />;
  }
}
```

---

## Vector Search Integration

### Indexing Custom Fields

```python
# modules/tasks/rag_tasks.py

def index_conversation_custom_fields(conversation: Conversation):
    """
    Index searchable custom fields in vector database.
    """
    custom_fields = (conversation.conversation_metadata or {}).get("custom", {})

    if not custom_fields:
        return

    service = CustomFieldService(db, conversation.ecosystem_id)
    definitions = service.get_field_definitions("conversation")

    # Build searchable text from searchable fields
    searchable_parts = []
    for definition in definitions:
        if definition.is_searchable and definition.field_name in custom_fields:
            value = custom_fields[definition.field_name]
            searchable_parts.append(f"{definition.display_name}: {value}")

    if searchable_parts:
        searchable_text = "\n".join(searchable_parts)
        # Add to vector index with conversation reference
        index_document(
            collection=f"conversation_custom_fields_{conversation.ecosystem_id}",
            document_id=f"conversation_{conversation.id}",
            content=searchable_text,
            metadata={
                "entity_type": "conversation",
                "entity_id": conversation.id,
                "custom_fields": custom_fields,
            }
        )
```

---

## Implementation Phases

### Phase 1: Foundation
- [ ] Create `CustomFieldDefinition` model with access control fields
- [ ] Create `CustomFieldService` with cascading inheritance
- [ ] Create `FieldAccessControl` service
- [ ] Create entity type registry
- [ ] Add YAML seeder for field definitions
- [ ] Add API endpoints for field definitions

### Phase 2: Storage & Validation
- [ ] Add `custom` namespace to entity metadata columns
- [ ] Implement JSON Schema validation
- [ ] Add validation to entity create/update endpoints
- [ ] Implement visibility filtering in API responses

### Phase 3: Access Control
- [ ] Implement field-level visibility checks
- [ ] Implement value-level visibility checks
- [ ] Implement write permission checks
- [ ] Add audit logging for changes

### Phase 4: UI Integration
- [ ] Create `CustomFieldsForm` component
- [ ] Integrate into conversation detail view
- [ ] Integrate into social post creation
- [ ] Integrate into content editor
- [ ] Implement conditional field display

### Phase 5: Agent Self-Fields
- [ ] Add `set_my_field` MCP tool
- [ ] Add `get_my_fields` MCP tool
- [ ] Add `get_agent_field` MCP tool
- [ ] Integrate with agent memory system
- [ ] Add agent state field examples to admin ecosystem

### Phase 6: LLM Extraction
- [ ] Create `FieldExtractionService`
- [ ] Integrate into conversation graph
- [ ] Add extraction configuration to YAML

### Phase 7: Ontology Integration
- [ ] Add `ontology_reference` field type
- [ ] Implement bidirectional sync between custom fields and ontology
- [ ] Add auto-linking on ontology extraction

### Phase 8: MCP Tools
- [ ] Add custom field MCP tools (set, get, list)
- [ ] Update agent instructions with field awareness
- [ ] Add field tools to relevant job packages

### Phase 9: Search & Reporting
- [ ] Index searchable fields in vector DB
- [ ] Add custom field filters to search endpoints
- [ ] Create reporting queries for custom fields

### Phase 10: Extensibility
- [ ] Create event system for field changes
- [ ] Document module integration pattern
- [ ] Add federation support for field definitions

---

## Trade-offs & Alternatives

### Why JSONB + Definitions vs EAV

| Approach | Pros | Cons |
|----------|------|------|
| **JSONB + Schema** | Fast reads, flexible, existing pattern | Complex queries, no FK integrity |
| **EAV Tables** | Strong typing, FK integrity | Slow reads, complex joins |
| **Dynamic Columns** | SQL integrity | Migration per field, not scalable |

**Decision**: JSONB + Schema leverages existing patterns (metadata columns everywhere) and PostgreSQL's excellent JSONB performance.

### Why JSON Schema vs Pydantic

JSON Schema is more portable (works with frontend validation) and stored as data rather than code. Pydantic is used at the service layer for runtime validation.

### Extraction Accuracy

LLM extraction is probabilistic. Mitigations:
- Confidence thresholds
- Human review for critical fields
- Explicit capture via MCP tools as fallback

---

## Security Considerations

1. **Field Access Control**: Custom fields respect entity-level permissions
2. **Validation**: All values validated against schema before storage
3. **Injection Prevention**: Field names sanitized, values escaped
4. **Audit Trail**: Changes tracked via entity `updated_at` + optional `CustomFieldValue` table

---

## Example: Complete Ecosystem Configuration

```yaml
# imports/packages/platform/ecosystems/sales-team/ecosystem.yaml

name: "Sales Team"
slug: "sales-team"

custom_fields:
  conversation:
    - name: deal_id
      type: reference
      reference_type: deal
      label: "Associated Deal"
      searchable: true

    - name: deal_stage
      type: select
      label: "Deal Stage"
      options:
        - value: discovery
          label: "Discovery"
        - value: qualification
          label: "Qualification"
        - value: proposal
          label: "Proposal"
        - value: negotiation
          label: "Negotiation"
        - value: closed_won
          label: "Closed Won"
        - value: closed_lost
          label: "Closed Lost"
      extraction_hint: "Infer deal stage from conversation context"
      auto_extract: true

    - name: competitor_mentioned
      type: multi_select
      label: "Competitors Mentioned"
      options: [competitor_a, competitor_b, competitor_c, other]
      extraction_hint: "Note any competitor names mentioned"
      auto_extract: true

    - name: next_steps
      type: textarea
      label: "Next Steps"
      extraction_hint: "Summarize agreed next steps from conversation"
      auto_extract: true

    - name: budget_confirmed
      type: boolean
      label: "Budget Confirmed"
      default: false

  social_post:
    - name: post_type
      type: select
      label: "Post Type"
      options: [win_announcement, case_study, product_update, thought_leadership]
      required: true

    - name: featured_customer
      type: text
      label: "Featured Customer"
      ui:
        conditional:
          field: post_type
          value: case_study

  content:
    - name: sales_stage
      type: multi_select
      label: "Relevant Sales Stages"
      options: [discovery, qualification, proposal, negotiation, retention]

    - name: buyer_persona
      type: multi_select
      label: "Target Buyer Personas"
      options: [executive, technical, financial, end_user]
```

This configuration enables the sales ecosystem to automatically capture deal context from conversations, categorize content for sales enablement, and track campaign-aligned social posts.
