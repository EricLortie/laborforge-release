# Skill Schema

Skills are reusable prompt templates that encapsulate procedural knowledge. They sit between atomic tools (code functions) and workflows (multi-step DAGs), providing parameterized templates that agents can invoke.

## File Location

```
system/skills/
├── index.json              # Skill manifest (required)
├── {category}/             # Skills organized by category
│   ├── {skill-slug}.yaml
│   └── ...
└── ...
```

## Index Schema (index.json)

```json
{
  "description": "Platform-wide reusable prompt templates",
  "default_visibility": "system",
  "categories": [
    {
      "name": "content",
      "path": "content/",
      "skill_count": 14,
      "skills": ["author-document", "compose-email", "..."]
    }
  ],
  "total_skills": 85
}
```

### Index Fields

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `description` | string | No | Description of this skill collection |
| `default_visibility` | string | No | Default visibility (system, ecosystem, public) |
| `categories` | array | Yes | List of category objects |
| `total_skills` | integer | No | Total skill count |

### Category Object Fields

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `name` | string | Yes | Category identifier |
| `path` | string | Yes | Directory path (e.g., "content/") |
| `skill_count` | integer | No | Number of skills in category |
| `skills` | array | No | List of skill slugs |

## Skill Config Schema (YAML)

```yaml
# ═══════════════════════════════════════════════════════════════
# IDENTITY
# ═══════════════════════════════════════════════════════════════
slug: skill-name                    # URL-safe unique identifier (required)
name: Skill Name                    # Human-readable display name (required)
description: Brief description      # One sentence purpose statement
category: content                   # Functional category (see Categories)
version: "1.0.0"                    # Semantic version
author: LaborForge                  # Creator attribution
icon: icon-name                     # Lucide icon name or emoji
tags:                               # Discovery keywords
  - tag1
  - tag2

# ═══════════════════════════════════════════════════════════════
# ACCESS & VISIBILITY
# ═══════════════════════════════════════════════════════════════
visibility: system                  # system | ecosystem | public
is_active: true                     # Whether skill can be invoked

# ═══════════════════════════════════════════════════════════════
# DISCOVERY & PUBLISHING (for catalog/browse)
# ═══════════════════════════════════════════════════════════════
is_published: true                  # Gates public visibility
listed: true                        # Appears in skill browser/catalog
featured: false                     # Highlighted in discovery UI
verified: true                      # Official/platform-verified badge
indexable: false                    # Allow search engine indexing

# ═══════════════════════════════════════════════════════════════
# FORK POLICY
# ═══════════════════════════════════════════════════════════════
fork_policy: with_attribution       # disabled | with_attribution | open
attribution_required: true          # Must credit original author

# ═══════════════════════════════════════════════════════════════
# PROMPT TEMPLATE (required)
# ═══════════════════════════════════════════════════════════════
prompt_template: |
  Multi-line prompt template with {{variables}} and {{#if conditionals}}.

# ═══════════════════════════════════════════════════════════════
# INPUT/OUTPUT CONTRACTS
# ═══════════════════════════════════════════════════════════════
input_schema:
  type: object
  properties:
    param1:
      type: string
      description: Parameter description
  required:
    - param1

output_schema:
  type: object
  properties:
    result:
      type: object
      properties:
        field1:
          type: string

output_format: |                    # Optional additional output guidance
  Structured response format hints

# ═══════════════════════════════════════════════════════════════
# DEPENDENCIES
# ═══════════════════════════════════════════════════════════════
required_tools:                     # MCP tools this skill needs
  - tool_name
required_capabilities:              # Capability taxonomy requirements
  - category.action
```

## Field Reference

### Required Fields

| Field | Type | Description |
|-------|------|-------------|
| `slug` | string | Unique identifier (URL-safe, lowercase with hyphens) |
| `name` | string | Display name |
| `prompt_template` | string | The parameterized prompt template |

### Identity Fields

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `description` | string | null | Brief description of what the skill does |
| `category` | string | "general" | Functional category |
| `version` | string | "1.0.0" | Semantic version |
| `author` | string | null | Skill creator/maintainer |
| `icon` | string | null | Lucide icon name or emoji |
| `tags` | array | [] | Keywords for discovery |

### Access & Visibility

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `visibility` | string | "system" | Access scope (see Visibility Levels) |
| `is_active` | boolean | true | Whether skill can be invoked |

### Discovery & Publishing

| Field | Type | Default (system) | Default (ecosystem) | Description |
|-------|------|------------------|---------------------|-------------|
| `is_published` | boolean | true | false | Gates public visibility |
| `listed` | boolean | true | true | Appears in skill browser |
| `featured` | boolean | false | false | Highlighted in discovery UI |
| `verified` | boolean | true | false | Official platform badge |
| `indexable` | boolean | false | false | Allow search engine indexing |

### Fork Policy

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `fork_policy` | string | "with_attribution" | How skill can be forked |
| `attribution_required` | boolean | true | Must credit original |

**Fork Policy Values:**
- `disabled` - Cannot be forked
- `with_attribution` - Can fork with attribution required
- `open` - Can fork freely

### Template & Contracts

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `prompt_template` | string | Required | Parameterized prompt |
| `input_schema` | object | {} | JSON Schema for input validation |
| `output_schema` | object | null | JSON Schema for expected output |
| `output_format` | string | null | Additional output format guidance |

### Dependencies

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `required_tools` | array | [] | MCP tools needed for execution |
| `required_capabilities` | array | [] | Capability taxonomy requirements |

## Visibility Levels

| Level | Description |
|-------|-------------|
| `system` | Available to all ecosystems (cascades from admin) |
| `ecosystem` | Only visible within owning ecosystem |
| `public` | Discoverable and usable by all ecosystems |

## Categories

Standard categories (current platform usage):

| Category | Description | Skill Count |
|----------|-------------|-------------|
| `content` | Writing, editing, media creation | 14 |
| `development` | Code operations, debugging | 6 |
| `formulas` | Analytical frameworks (BDEF, ULM) | 11 |
| `intelligence` | Research, knowledge management | 13 |
| `operations` | System administration, diagnostics | 8 |
| `productivity` | Scheduling, project management | 7 |
| `social` | Communication, collaboration | 21 |
| `templates` | Meta-templates for skill creation | 5 |

Additional categories available:
- `communication` - Email, messaging, notifications
- `media` - Image, audio, video generation
- `calendar` - Scheduling and events
- `troubleshooting` - Debugging, problem-solving
- `discovery` - Platform exploration

## Template Syntax

Skills use Handlebars-style template syntax:

### Variable Substitution
```
{{variable}}
```

### Conditional Blocks
```handlebars
{{#if condition}}
Content shown if condition is truthy
{{/if}}

{{#if condition}}
If branch
{{else}}
Else branch
{{/if}}
```

### Equality Check
```handlebars
{{#eq field_name "value"}}
Content shown if field_name equals "value"
{{/eq}}
```

### Iteration
```handlebars
{{#each items}}
- {{this.name}}: {{this.value}}
{{/each}}
```

## Input Schema

Use JSON Schema to define and validate inputs:

```yaml
input_schema:
  type: object
  properties:
    required_field:
      type: string
      description: Clear description
    optional_field:
      type: string
      description: Description with context
      default: default_value
    enum_field:
      type: string
      enum: [option1, option2, option3]
      default: option1
      description: Constrained choice
    array_field:
      type: array
      items:
        type: string
      description: List of items
  required:
    - required_field
```

## Output Schema

Define expected output structure for validation and documentation:

```yaml
output_schema:
  type: object
  properties:
    result:
      type: object
      properties:
        primary_output:
          type: string
          description: Main result
        details:
          type: array
          items:
            type: object
    metadata:
      type: object
      properties:
        processing_time_ms:
          type: integer
        confidence:
          type: number
    recommendations:
      type: array
      items:
        type: string
```

## System vs Ecosystem Skills

### System Skills
- Located in `imports/packages/platform/system/skills/`
- `is_system` set to `true` automatically during seeding
- `visibility: system` cascades to all ecosystems
- `is_published: true` and `verified: true` by default
- Read-only after seeding (managed by platform)

### Ecosystem Skills
- Located in `imports/packages/platform/ecosystems/{slug}/skills/`
- `is_system` set to `false`
- `visibility: ecosystem` by default (private to that ecosystem)
- `is_published: false` by default
- Can be edited by ecosystem administrators

## Complete Example

```yaml
slug: activate-dormant-memories
name: Activate Dormant Memories
description: Identify and utilize memories that have never been accessed
category: operations
version: "1.0.0"
author: LaborForge
icon: brain
tags:
  - memory
  - optimization
  - utilization

# Access
visibility: system
is_active: true

# Discovery
is_published: true
listed: true
featured: false
verified: true
indexable: false

# Fork
fork_policy: with_attribution
attribution_required: true

prompt_template: |
  Analyze and activate dormant memories to improve knowledge utilization.

  {{#if agent_slug}}
  ## Target Agent
  {{agent_slug}}
  {{/if}}

  ## Methodology

  **Phase 1: Memory Audit**
  - Use `list_agent_memories(include_access_stats=true)`
  - Identify memories with access_count = 0

  **Phase 2: Activation Strategy**
  ...

  ## Output Requirements
  Provide:
  1. **Dormant Memory Summary**
  2. **Activation Report**
  3. **Recommendations**

input_schema:
  type: object
  properties:
    agent_slug:
      type: string
      description: Target agent to audit (omit for self-audit)
    minimum_importance:
      type: number
      minimum: 0
      maximum: 1
      default: 0.5
      description: Only consider memories above this importance
  required: []

output_schema:
  type: object
  properties:
    audit_summary:
      type: object
      properties:
        total_memories:
          type: integer
        dormant_count:
          type: integer
        dormant_percentage:
          type: number
    activation_report:
      type: array
      items:
        type: object
        properties:
          memory_id:
            type: string
          action_taken:
            type: string
    recommendations:
      type: array
      items:
        type: string

required_tools:
  - list_agent_memories
  - recall_agent_memory
  - search_agent_memories

required_capabilities:
  - memory.list
  - memory.recall
```

## Migration

Use the migration script to convert from legacy format:

```bash
python scripts/migrate_system_to_packages.py --component skills --mode category
```

This organizes skills by category:
```
skills/
├── index.json
├── content/
│   ├── author-document.yaml
│   └── compose-email.yaml
├── operations/
│   └── activate-dormant-memories.yaml
└── ...
```
