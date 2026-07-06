# {{JOB_DISPLAY_NAME}}

{{JOB_DESCRIPTION}}

## Overview

- **Category**: {{CATEGORY}}
- **Version**: 1.0.0
- **Owner Scope**: system
- **Visibility**: system

## Required Capabilities

This job requires agents to have the following capabilities:

| Capability | Description |
|------------|-------------|
| `{{CATEGORY}}.{{ACTION_1}}` | {{ACTION_1_DESC}} |
| `{{CATEGORY}}.{{ACTION_2}}` | {{ACTION_2_DESC}} |
| `memory.persist` | Save information for later recall |
| `memory.recall` | Retrieve previously saved information |

## MCP Server Requirements

| Server | Scope | Required | Permission |
|--------|-------|----------|------------|
| {{MCP_SERVER_1}} | ecosystem | Yes | read |
| memory | ecosystem | No | write |

## Scheduled Tasks

| Task | Schedule | Status |
|------|----------|--------|
| {{TASK_KEY}} | 9 AM weekdays | Disabled |

## Installation

This job is automatically installed in the following ecosystems:
- admin

## Assignment

This job uses **auto-capability matching** by default. Agents whose `capabilities` overlap with this job's `required_capabilities` are automatically assigned.

**Assignment Configuration** (in `job.yaml`):
```yaml
seed_assignments:
  # Recommended: Auto-capability match
  - ecosystem_slug: admin
    auto_capability_match: true
    min_match_ratio: 0.5  # Agents with 50%+ capability overlap qualify

  # Alternative: Explicit agent
  - ecosystem_slug: admin
    agent_slug: admin

  # Alternative: Tag-based
  - ecosystem_slug: admin
    match_tags: [operations]
```

See: `docs/architecture/JOB_ASSIGNMENT_SYSTEM.md` for full documentation.

## Usage

### Manual Trigger

Agents with this job can be asked to perform {{JOB_SLUG}} tasks in conversation.

### Scheduled Execution

Enable scheduled tasks via:
1. Edit `job.yaml`
2. Set `enabled: true` on desired tasks
3. Re-seed the database

## Customization

To customize this job for your ecosystem:

1. Fork this package
2. Modify `required_capabilities` to match your needs
3. Update `scheduled_tasks` with your cadence
4. Add ecosystem-specific `seed_assignments`

## Related Jobs

- {{RELATED_JOB_1}}
- {{RELATED_JOB_2}}
