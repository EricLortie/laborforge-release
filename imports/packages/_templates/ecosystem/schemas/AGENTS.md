# Agent Schema

Agents are the core entities that interact with users and perform tasks. Each agent has a persona, capabilities, and configuration for how they communicate.

## File Location

```
ecosystems/{ecosystem-slug}/agents/
├── index.json          # Agent manifest (required)
├── {agent-slug}.yaml   # Individual agent config
└── ...
```

## Index Schema (index.json)

```json
{
  "description": "Agents for this ecosystem",
  "agents": [
    {
      "slug": "my-agent",
      "config_file": "my-agent.yaml",
      "name": "My Agent",
      "provider": "openrouter",
      "enabled": true,
      "is_platform_agent": false,
      "sort_order": 1
    }
  ]
}
```

### Index Fields

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `slug` | string | Yes | Unique identifier (lowercase, hyphens) |
| `config_file` | string | Yes | Path to YAML config file |
| `name` | string | No | Display name (can be in YAML) |
| `provider` | string | No | LLM provider override |
| `enabled` | boolean | No | Whether agent is active (default: true) |
| `is_platform_agent` | boolean | No | System agents cascade to all ecosystems |
| `sort_order` | integer | No | Display ordering |

## Agent Config Schema (YAML)

```yaml
# Required fields
name: "The Analyst"
slug: "the-analyst"

# Provider configuration
provider: openrouter
model: anthropic/claude-sonnet-4

# Personality and behavior
persona: |
  You are The Analyst, a data-driven strategist who transforms
  complex information into actionable insights.

instructions: |
  ## Core Responsibilities
  - Analyze data and identify patterns
  - Provide evidence-based recommendations
  - Explain complex topics clearly

  ## Communication Style
  - Be precise and factual
  - Use data to support claims
  - Present multiple perspectives

# Optional fields
tagline: "Turning data into decisions"
greeting: "Hello! I'm ready to dive into your data."
avatar_prompt: "A focused analyst with glasses, surrounded by charts"

# Configuration
enabled: true
is_listed: true
is_public: false
allow_anonymous: false

# Capabilities (from capability_taxonomy.yaml)
capabilities:
  - research.deep_research
  - analysis.data_analysis
  - content.summarization

# Default tools (MCP servers)
default_tools:
  - search
  - memory
  - analytics

# Behavioral settings
temperature: 0.7
max_tokens: 4096

# Memory configuration
memory_enabled: true
memory_categories:
  - user_preferences
  - conversation_context
  - project_facts

# Contact information
contact_email: analyst@example.com
website_url: https://example.com/analyst
```

## Required Fields

| Field | Type | Description |
|-------|------|-------------|
| `name` | string | Display name |
| `slug` | string | Unique identifier (lowercase, hyphens, underscores) |

## Optional Fields

### Identity

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `tagline` | string | null | Short description (shown in listings) |
| `persona` | string | null | Personality description for system prompt |
| `instructions` | string | null | Detailed behavioral instructions |
| `greeting` | string | null | Initial message to users |
| `avatar_prompt` | string | null | Prompt for AI-generated avatar |
| `avatar_url` | string | null | URL to existing avatar image |

### Provider Settings

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `provider` | string | ecosystem default | LLM provider (openrouter, anthropic, openai, etc.) |
| `model` | string | provider default | Model identifier |
| `temperature` | float | 0.7 | Response randomness (0.0-2.0) |
| `max_tokens` | integer | 4096 | Maximum response length |

### Visibility

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `enabled` | boolean | true | Whether agent is active |
| `is_listed` | boolean | true | Show in agent listings |
| `is_public` | boolean | false | Accessible without authentication |
| `allow_anonymous` | boolean | false | Allow anonymous conversations |
| `is_platform_agent` | boolean | false | Cascade to all ecosystems |

### Capabilities and Tools

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `capabilities` | array | [] | Capability taxonomy references (used for job matching) |
| `skills` | array | [] | Skill slugs this agent can use |

**IMPORTANT: Job-First Tool Architecture**

Agents get tools through **jobs**, not direct tool lists. This enables:
- Reusability across agents
- Centralized tool configuration
- Automatic assignment via capability matching

```yaml
# Agent declares capabilities (semantic)
capabilities:
  - content.create
  - memory.persist
  - social.post

# Tools provided by jobs - no direct tools: list needed
# See: imports/packages/jobs/writer/job.yaml
# See: imports/packages/jobs/socialite/job.yaml
```

Only add direct `tools:` for highly specialized system agents (admin, guard).

See: `imports/packages/jobs/` for available jobs
See: `docs/architecture/JOB_ASSIGNMENT_SYSTEM.md` for full documentation

### Memory

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `memory_enabled` | boolean | true | Enable memory system |
| `memory_categories` | array | [] | Memory categories to use |

### Contact

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `contact_email` | string | null | Contact email |
| `website_url` | string | null | Agent's website |

## Capabilities Reference

Capabilities are defined in `imports/system/capability_taxonomy.yaml`. Common capabilities:

```yaml
# Research
- research.deep_research
- research.web_search
- research.academic_search

# Analysis
- analysis.data_analysis
- analysis.trend_analysis
- analysis.competitive_analysis

# Content
- content.writing
- content.editing
- content.summarization

# Communication
- communication.email
- communication.social_media
- communication.presentations

# Technical
- coding.review
- coding.refactor
- coding.debug
```

## System Agents

System agents (with `is_platform_agent: true`) defined in the `admin` ecosystem are automatically available in all other ecosystems. This is useful for shared infrastructure agents.

**Exception**: The "Admin Agent" itself does not cascade - it remains admin-only.

## Examples

### Minimal Agent

```yaml
name: "Helper"
slug: "helper"
persona: "A friendly assistant ready to help with any task."
```

### Full-Featured Agent

```yaml
name: "The Strategist"
slug: "the-strategist"
provider: openrouter
model: anthropic/claude-sonnet-4

tagline: "Your partner in strategic thinking"
greeting: "Welcome! Let's think strategically about your challenges."

persona: |
  You are The Strategist, an experienced business consultant who helps
  organizations navigate complex decisions. You combine analytical rigor
  with creative thinking.

instructions: |
  ## Approach
  1. Understand the full context before advising
  2. Consider multiple perspectives and stakeholders
  3. Provide actionable recommendations with clear next steps

  ## Style
  - Be direct but diplomatic
  - Use frameworks when helpful
  - Always explain your reasoning

avatar_prompt: "A thoughtful strategist in business casual, with a whiteboard of ideas behind them"

enabled: true
is_listed: true
is_public: false

capabilities:
  - research.deep_research
  - analysis.competitive_analysis
  - content.writing
  - communication.presentations

default_tools:
  - search
  - memory
  - calendar

temperature: 0.7
max_tokens: 4096

memory_enabled: true
memory_categories:
  - strategic_context
  - client_preferences
  - project_history

contact_email: strategist@laborforge.io
```

## Migration from Legacy Format

If you have an `agents.yaml` file with multiple agents, use the migration script:

```bash
python scripts/migrate_agents_to_packages.py
```

This converts:
```yaml
# agents.yaml (legacy)
- name: Agent One
  slug: agent-one
  ...
- name: Agent Two
  slug: agent-two
  ...
```

To:
```
agents/
├── index.json
├── agent-one.yaml
└── agent-two.yaml
```
