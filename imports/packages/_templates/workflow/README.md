# Workflow Package Template

Workflow packages bundle reusable multi-step orchestrations.

## What Are Workflows?

Workflows are DAG-based orchestrations that:
- Chain multiple operations together
- Support conditional branching
- Can call agents, tools, and functions
- Support scheduling for periodic execution
- Handle errors and retries

## Quick Start

1. Copy this directory:
   ```bash
   cp -r imports/packages/_templates/workflow imports/packages/workflows/my-workflows
   ```

2. Rename template files:
   ```bash
   cd imports/packages/workflows/my-workflows
   mv manifest.json.template manifest.json
   mv index.json.template index.json
   mv example-workflow.yaml.template my-workflow.yaml
   ```

3. Replace placeholders in all files.

## Placeholders

| Placeholder | Description | Examples |
|-------------|-------------|----------|
| `{{PACKAGE_ID}}` | Unique package identifier | `content-workflows` |
| `{{PACKAGE_NAME}}` | Display name | `Content Workflows` |
| `{{PACKAGE_DESCRIPTION}}` | Package description | |
| `{{AUTHOR}}` | Package author | `LaborForge` |
| `{{LICENSE}}` | License | `MIT` |
| `{{CREATED_AT}}` | Creation date | `2026-02-09` |
| `{{WORKFLOW_CATEGORY}}` | Workflow category | `content`, `research`, `automation` |
| `{{WORKFLOW_SLUG}}` | Workflow identifier | `generate-report` |
| `{{WORKFLOW_NAME}}` | Workflow display name | `Generate Report` |
| `{{WORKFLOW_DESCRIPTION}}` | What the workflow does | |
| `{{AGENT_SLUG}}` | Agent to invoke | `admin` |

## Directory Structure

```
my-workflows/
├── manifest.json           # Package manifest (required)
├── index.json              # Workflow index (required)
├── workflow-one.yaml       # Individual workflow definitions
├── workflow-two.yaml
└── README.md               # Package documentation
```

## Node Types

| Type | Description | Use Case |
|------|-------------|----------|
| `input` | Entry point | Workflow start |
| `output` | Exit point | Workflow end |
| `agent_call` | Invoke an agent | LLM reasoning |
| `tool_call` | Invoke a tool | External actions |
| `function_call` | Call a Python function | Data transformation |
| `conditional` | Branch based on condition | Decision logic |
| `parallel` | Execute nodes in parallel | Concurrent operations |
| `loop` | Iterate over items | Batch processing |

## Workflow Categories

Common categories:
- `automation` - Automated processes
- `content` - Content generation pipelines
- `research` - Multi-step research flows
- `orchestration` - Agent coordination
- `analytics` - Data processing
- `lifecycle` - Entity lifecycle management

## Example: Multi-Agent Research Workflow

```yaml
slug: "research-and-write"
name: "Research and Write"
description: "Research a topic and produce a written report"

nodes:
  - id: "start"
    type: "input"
    outputs: ["research"]

  - id: "research"
    type: "agent_call"
    config:
      agent_slug: "researcher"
      prompt_template: "Research: {{topic}}"
    outputs: ["write"]

  - id: "write"
    type: "agent_call"
    config:
      agent_slug: "writer"
      prompt_template: |
        Write a report based on this research:
        {{research.output}}
    outputs: ["end"]

  - id: "end"
    type: "output"
```

## Platform Workflows Reference

See existing platform workflows:
- `imports/packages/platform/system/workflows/`
