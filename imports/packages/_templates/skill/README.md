# Skill Package Template

Skill packages bundle reusable prompt templates that agents can invoke.

## What Are Skills?

Skills are parameterized prompt templates that:
- Accept structured inputs
- Produce consistent outputs
- Can be shared across agents and ecosystems
- Sit between atomic tools and full workflows

## Quick Start

1. Copy this directory:
   ```bash
   cp -r imports/packages/_templates/skill imports/packages/skills/my-skills
   ```

2. Rename template files:
   ```bash
   cd imports/packages/skills/my-skills
   mv manifest.json.template manifest.json
   mv index.json.template index.json
   mv example-skill.yaml.template my-skill.yaml
   ```

3. Replace placeholders in all files.

## Placeholders

| Placeholder | Description | Examples |
|-------------|-------------|----------|
| `{{PACKAGE_ID}}` | Unique package identifier | `data-analysis-skills` |
| `{{PACKAGE_NAME}}` | Display name | `Data Analysis Skills` |
| `{{PACKAGE_DESCRIPTION}}` | Package description | |
| `{{AUTHOR}}` | Package author | `LaborForge` |
| `{{LICENSE}}` | License | `MIT`, `Apache-2.0` |
| `{{CREATED_AT}}` | Creation date | `2026-02-09` |
| `{{SKILL_CATEGORY}}` | Skill category | `analysis`, `coding`, `research` |
| `{{SKILL_SLUG}}` | Skill identifier | `analyze-data` |
| `{{SKILL_NAME}}` | Skill display name | `Analyze Data` |
| `{{SKILL_DESCRIPTION}}` | What the skill does | |
| `{{SKILL_INSTRUCTIONS}}` | Core instructions | |

## Directory Structure

```
my-skills/
├── manifest.json           # Package manifest (required)
├── index.json              # Skill index (required)
├── skill-one.yaml          # Individual skill definitions
├── skill-two.yaml
└── README.md               # Package documentation
```

## Skill Categories

Common categories (use consistently for discoverability):
- `coding` - Code generation, review, debugging
- `research` - Information gathering, analysis
- `writing` - Content creation, editing
- `analysis` - Data analysis, pattern recognition
- `communication` - Emails, messages, notifications
- `orchestration` - Task delegation, coordination

## Visibility Levels

| Level | Description |
|-------|-------------|
| `system` | Available to all agents in all ecosystems |
| `ecosystem` | Available only within specific ecosystems |
| `public` | Publicly discoverable and usable |

## Example: Complete Skill Definition

```yaml
slug: "summarize-document"
name: "Summarize Document"
description: "Create a concise summary of a document"

category: "writing"
visibility: "system"
version: "1.0.0"

parameters:
  - name: "document"
    type: "string"
    description: "The document text to summarize"
    required: true
  - name: "max_length"
    type: "integer"
    description: "Maximum summary length in words"
    required: false
    default: 200

prompt_template: |
  Summarize the following document in {{max_length}} words or less.

  Document:
  {{document}}

  Provide:
  1. A one-sentence TL;DR
  2. Key points (3-5 bullets)
  3. Any action items mentioned

suggested_tools:
  - "save_agent_memory"
```

## Platform Skills Reference

See existing platform skills for more examples:
- `imports/packages/platform/system/skills/`
