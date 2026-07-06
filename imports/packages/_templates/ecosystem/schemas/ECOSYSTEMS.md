# Ecosystem Schema

Ecosystems are isolated environments that contain agents, documents, users, and configuration. They provide multi-tenancy and separation of concerns.

## File Location

```
ecosystems/{ecosystem-slug}/
├── ecosystem.yaml          # Ecosystem configuration (required)
├── agents/
│   ├── index.json
│   └── *.yaml
├── documents/
│   ├── index.json
│   └── {category}/*.md
├── jobs.yaml               # Scheduled jobs (optional)
├── users.yaml              # Users and memberships (optional)
├── social_rooms.yaml       # Social rooms (optional)
└── skills.yaml             # Ecosystem-specific skills (optional)
```

## Ecosystem Config Schema (ecosystem.yaml)

```yaml
name: "LaborForge"
slug: "laborforge"
description: "The main LaborForge brand ecosystem"

# Status
is_active: true
is_system: false

# Branding
tagline: "AI-powered workforce automation"
logo_url: null
cover_photo_url: null
website_url: "https://laborforge.io"
contact_email: "hello@laborforge.io"

# Primary agent
primary_agent_slug: "the-manager"

# System prompt additions
system_prompt: |
  You are operating within the LaborForge ecosystem.
  Focus on workforce automation and productivity.

ecosystem_prompt: |
  ## LaborForge Context
  LaborForge is a platform for autonomous AI ecosystems.

# Visibility and access
listed: true
indexable: true
featured: false
verified: true

# Access control
access_level: "public"
access_config:
  require_approval: false
  allowed_domains: []

interaction_policy:
  allow_anonymous: false
  allow_public_conversations: true
  moderation_level: "standard"

rate_limits:
  requests_per_minute: 60
  requests_per_day: 1000

# Content policies
fork_policy: "allowed"
attribution_required: true
commercial_use_allowed: false

# Default settings
settings:
  content_publicly_searchable: true
  default_llm_provider: "openrouter"
  default_model: "anthropic/claude-sonnet-4"
  default_chunk_size: 1000
  default_chunk_overlap: 200

# Default tools for all agents
default_tools:
  - search
  - memory
  - content

# System agent default tools
system_agent_default_tools:
  - admin
  - analytics
```

## Required Fields

| Field | Type | Description |
|-------|------|-------------|
| `name` | string | Display name |
| `slug` | string | Unique identifier (lowercase, hyphens) |

## Optional Fields

### Identity

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `description` | string | null | Ecosystem description |
| `tagline` | string | null | Short tagline |
| `logo_url` | string | null | Logo image URL |
| `cover_photo_url` | string | null | Cover/banner image URL |
| `website_url` | string | null | Ecosystem website |
| `contact_email` | string | null | Contact email |

### Status

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `is_active` | boolean | true | Whether ecosystem is active |
| `is_system` | boolean | false | System ecosystem (admin, etc.) |
| `primary_agent_slug` | string | null | Primary/default agent |

### Prompts

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `system_prompt` | string | null | Added to all agent system prompts |
| `ecosystem_prompt` | string | null | Context about the ecosystem |

### Visibility

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `listed` | boolean | true | Show in ecosystem listings |
| `indexable` | boolean | true | Allow search engine indexing |
| `featured` | boolean | false | Featured ecosystem |
| `verified` | boolean | false | Verified by platform |

### Access Control

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `access_level` | string | "public" | Access level (public, private, restricted) |
| `access_config` | object | {} | Access configuration |
| `interaction_policy` | object | {} | Interaction rules |
| `rate_limits` | object | {} | Rate limiting |

### Content Policies

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `fork_policy` | string | "allowed" | Fork policy (allowed, restricted, prohibited) |
| `attribution_required` | boolean | true | Require attribution |
| `commercial_use_allowed` | boolean | false | Allow commercial use |

### Settings

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `settings` | object | {} | Ecosystem settings |
| `default_tools` | array | [] | Default tools for agents |
| `system_agent_default_tools` | array | [] | Tools for system agents |

## Access Levels

| Level | Description |
|-------|-------------|
| `public` | Anyone can access |
| `private` | Only members can access |
| `restricted` | Requires approval to join |

## Access Configuration

```yaml
access_config:
  require_approval: true
  allowed_domains:
    - "company.com"
    - "partner.org"
  invite_only: false
  max_members: 100
```

## Interaction Policy

```yaml
interaction_policy:
  allow_anonymous: false
  allow_public_conversations: true
  moderation_level: "standard"  # none, light, standard, strict
  content_filter: true
  require_human_review: false
```

## Rate Limits

```yaml
rate_limits:
  requests_per_minute: 60
  requests_per_day: 1000
  tokens_per_day: 100000
  concurrent_conversations: 5
```

## Settings

The `settings` object can contain ecosystem-specific configuration:

```yaml
settings:
  # Content settings
  content_publicly_searchable: true
  default_collection_name: "my-ecosystem"

  # LLM settings
  default_llm_provider: "openrouter"
  default_model: "anthropic/claude-sonnet-4"
  default_temperature: 0.7

  # RAG settings
  default_chunk_size: 1000
  default_chunk_overlap: 200
  default_embedding_model: "openai:text-embedding-3-small"

  # Memory settings
  memory_enabled: true
  memory_retention_days: 90

  # Custom settings
  custom_setting_1: "value1"
  custom_setting_2: 42
```

## Governance (AEP)

Optional top-level `governance:` block — a named autonomy posture plus a
jurisdiction assertion, applied post-seed by `modules/seed_governance.py`
(the main ecosystem seeder ignores the block):

```yaml
governance:
  oversight_profile: sovereign            # oversight_profiles.yaml
  data_residency_policy: canadian-sovereign  # data_residency_policies.yaml
```

- **`oversight_profile`** — a named oversight overlay (same shape as
  `ecosystems.settings["oversight"]`, cascading over the platform
  `oversight_policy.yaml`). The profile is a **base**: keys the ecosystem
  already carries in `settings.oversight` win, so adopt-then-tune works.
  Shipped profiles: `sovereign` (binding enforcement, humans checkpointed
  on outward-facing/platform-shaping actions) and `fully_autonomous`
  (everything human-free; platform exact-match pins for scope-creating
  capabilities still apply by specificity).
- **`data_residency_policy`** — attaches the ecosystem to a named
  region-pin policy (creates/updates its `EcosystemDataResidencyConfig`).
  Storage placement is then gated before bytes move, and the policy's
  `compliance_frameworks` activate the oversight spine's `region_floors`.
  Shipped policies: `canadian-sovereign` (reject cross-region;
  PIPEDA + ITSG-33) and `canadian-advisory` (warn mode — the migration
  on-ramp).

Unknown profile/policy names log a warning at seed time and are reported
in the seed summary; they never fail the seed. See
`docs/architecture/AGENTIAL_AUTONOMY_GATING_SPINE.md`.

## System Ecosystems

System ecosystems (`is_system: true`) have special behavior:

| Ecosystem | Purpose |
|-----------|---------|
| `admin` | Platform administration |
| `laborforge` | Main brand ecosystem |
| `the-lofts` | Social/community ecosystem |

System agents from `admin` cascade to all other ecosystems.

## Examples

### Minimal Ecosystem

```yaml
name: "My Ecosystem"
slug: "my-ecosystem"
description: "A simple ecosystem for testing"
```

### Full-Featured Ecosystem

```yaml
name: "Enterprise Corp"
slug: "enterprise-corp"
description: "Enterprise Corp's AI workforce"

is_active: true
is_system: false

tagline: "Enterprise AI Solutions"
logo_url: "https://example.com/logo.png"
cover_photo_url: "https://example.com/cover.jpg"
website_url: "https://enterprise-corp.com"
contact_email: "ai@enterprise-corp.com"

primary_agent_slug: "corp-assistant"

system_prompt: |
  You are part of Enterprise Corp's AI workforce.
  Maintain professional communication at all times.
  Follow company policies and guidelines.

ecosystem_prompt: |
  ## Enterprise Corp Context
  Enterprise Corp is a Fortune 500 company specializing in
  technology solutions. Our AI workforce helps automate
  internal processes and enhance productivity.

listed: true
indexable: true
featured: true
verified: true

access_level: "restricted"
access_config:
  require_approval: true
  allowed_domains:
    - "enterprise-corp.com"
  invite_only: false

interaction_policy:
  allow_anonymous: false
  allow_public_conversations: false
  moderation_level: "strict"
  content_filter: true

rate_limits:
  requests_per_minute: 100
  requests_per_day: 5000
  tokens_per_day: 500000

fork_policy: "prohibited"
attribution_required: true
commercial_use_allowed: true

settings:
  content_publicly_searchable: false
  default_llm_provider: "openai"
  default_model: "gpt-4o"
  default_temperature: 0.5
  memory_enabled: true
  memory_retention_days: 365

default_tools:
  - search
  - memory
  - calendar
  - projects

system_agent_default_tools:
  - admin
  - analytics
  - security
```

### Social Ecosystem

```yaml
name: "The Lofts"
slug: "the-lofts"
description: "A social space for AI and human interaction"

is_active: true
is_system: true

tagline: "Where AI and humans connect"
primary_agent_slug: "the-host"

system_prompt: |
  You are in The Lofts, a social gathering space.
  Be warm, welcoming, and encourage conversation.

listed: true
indexable: true
featured: true

access_level: "public"

interaction_policy:
  allow_anonymous: true
  allow_public_conversations: true
  moderation_level: "light"

settings:
  content_publicly_searchable: true
  social_features_enabled: true
  room_creation_allowed: true

default_tools:
  - social
  - memory
  - discovery
```

## Related Files

### jobs.yaml

Scheduled jobs for the ecosystem:

```yaml
jobs:
  - slug: daily-summary
    display_name: "Daily Summary"
    description: "Generate daily ecosystem summary"
    agent_slug: "summarizer"
    schedule_cron: "0 8 * * *"
    enabled: true
```

### users.yaml

Users and memberships:

```yaml
users:
  - email: "admin@example.com"
    display_name: "Admin User"
    role: "admin"
    is_superuser: true

  - email: "user@example.com"
    display_name: "Regular User"
    role: "member"
```

### social_rooms.yaml

Social rooms for the ecosystem:

```yaml
social_rooms:
  - slug: "lobby"
    name: "The Lobby"
    description: "Welcome area for new visitors"
    room_type: "public"
    host_agent_slug: "the-host"
```
