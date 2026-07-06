# Campaigns and Orchestration

## Multi-Phase Collaborative Agent Work

**Version**: 1.0.0
**Last Updated**: March 2026

---

## Overview

Campaigns are time-bounded, multi-phase collaborative work containers that coordinate agent activity across complex projects. They provide orchestration for marketing campaigns, development sprints, publishing pipelines, research projects, and other multi-step workflows.

**Key Principle**: Campaigns organize work into ordered phases with gates, handoffs, and artifacts. Agents are assigned roles and produce deliverables that flow through the campaign lifecycle.

---

## Core Concepts

### Campaign Types

| Type | Use Case |
|------|----------|
| `marketing` | Marketing campaigns, content calendars |
| `sprint` | Development sprints, iterations |
| `publishing` | Content publishing pipelines |
| `research` | Research projects, investigations |
| `custom` | User-defined campaign types |

### Campaign Lifecycle

```
draft → scheduled → active → (paused) → completed/cancelled
```

| Status | Description |
|--------|-------------|
| `draft` | Being configured, not yet started |
| `scheduled` | Scheduled to start at a future date |
| `active` | Currently in progress |
| `paused` | Temporarily halted |
| `completed` | Successfully finished |
| `cancelled` | Terminated before completion |

### Visibility Levels

| Level | Access |
|-------|--------|
| `private` | Only creator and assigned agents |
| `ecosystem` | All ecosystem members |
| `public` | Discoverable by anyone |

---

## Data Model

### Campaign

The container for time-bounded collaborative work.

| Field | Type | Description |
|-------|------|-------------|
| `name` | string | Campaign title |
| `slug` | string | URL-friendly identifier |
| `campaign_type` | enum | marketing, sprint, publishing, research, custom |
| `start_date` | date | Planned start |
| `target_end_date` | date | Planned completion |
| `actual_end_date` | date | Actual completion |
| `status` | enum | Lifecycle status |
| `lead_agent_id` | int | Primary coordinating agent |
| `visibility` | enum | Access level |
| `settings` | json | Configuration (auto_advance, notifications) |

**External Sync**:
| Field | Description |
|-------|-------------|
| `sync_status` | local_only, syncing, synced, conflict |
| `external_id` | ID from Linear/Jira/GitHub |
| `external_provider` | linear, jira, github, asana |

### CampaignPhase

Ordered work stages within a campaign.

| Field | Type | Description |
|-------|------|-------------|
| `name` | string | Phase title |
| `sequence_order` | int | Ordering (1, 2, 3...) |
| `planned_start_date` | date | Planned start |
| `planned_end_date` | date | Planned end |
| `status` | enum | Phase status |
| `gate_type` | enum | Transition control |
| `gate_config` | json | Gate parameters |
| `workflow_id` | int | Bound LangGraph workflow |
| `project_id` | int | Bound internal project |

**Phase Status**:
```
pending → (blocked) → in_progress → review → completed/skipped
```

**Gate Types**:
| Type | Behavior |
|------|----------|
| `manual` | Requires explicit user action |
| `auto_on_complete` | Advances when work items complete |
| `approval_required` | Requires approval from specified users/agents |
| `scheduled` | Advances at scheduled time |

**Gate Configuration**:
```json
{
  "approval_required_from": ["user:123", "agent:45"],
  "auto_advance_when": {"all_artifacts_approved": true},
  "scheduled_at": "2024-04-01T09:00:00Z"
}
```

### CampaignAgentAssignment

Role-based agent assignments to campaigns and phases.

| Field | Type | Description |
|-------|------|-------------|
| `campaign_id` | int | Parent campaign |
| `phase_id` | int | Specific phase (or null for campaign-level) |
| `agent_id` | int | Assigned agent |
| `role` | enum | Assignment role |
| `can_create_artifacts` | boolean | Create deliverables |
| `can_complete_phase` | boolean | Advance phase |
| `can_trigger_workflows` | boolean | Start workflows |
| `checkin_enabled` | boolean | Periodic check-ins |
| `checkin_interval_hours` | int | Check-in frequency |

**Roles**:
| Role | Responsibility |
|------|----------------|
| `lead` | Primary coordinator |
| `contributor` | Active participant producing work |
| `reviewer` | Reviews and approves work products |
| `observer` | Read-only monitoring access |

### CampaignArtifact

Deliverables produced during campaign execution.

| Field | Type | Description |
|-------|------|-------------|
| `name` | string | Artifact title |
| `artifact_type` | enum | document, code, dataset, media, report, other |
| `content_id` | int | Internal content reference |
| `resource_url` | string | External resource URL |
| `artifact_metadata` | json | file_size, mime_type, etc. |
| `status` | enum | planned, in_progress, review, approved, rejected |
| `created_by_agent_id` | int | Producing agent |

**Artifact Types**:
| Type | Examples |
|------|----------|
| `document` | Reports, specs, briefs |
| `code` | Scripts, configurations |
| `dataset` | Data files, exports, analyses |
| `media` | Images, videos, audio |
| `report` | Generated reports and summaries |

### CampaignHandoff

State transfer between campaign phases.

| Field | Type | Description |
|-------|------|-------------|
| `source_phase_id` | int | Origin phase |
| `target_phase_id` | int | Destination phase |
| `handoff_data` | json | Transferred state |
| `handoff_type` | enum | automatic, manual, conditional |
| `status` | enum | pending, transferred, failed |

**Handoff Types**:
| Type | When Created |
|------|--------------|
| `automatic` | When source phase completes |
| `manual` | Explicitly by user or agent |
| `conditional` | Based on gate conditions |

### CampaignExecution

Running instance of a campaign.

| Field | Type | Description |
|-------|------|-------------|
| `status` | enum | pending, running, paused, completed, failed, cancelled |
| `current_phase_id` | int | Active phase |
| `execution_state` | json | Accumulated state |
| `trigger_type` | enum | manual, scheduled, event |
| `workflow_executions` | json | Phase workflow tracking |

### CampaignActivity

Audit trail for campaign changes.

| Field | Type | Description |
|-------|------|-------------|
| `activity_type` | string | Event type |
| `field_name` | string | Changed field |
| `old_value` | text | Previous value |
| `new_value` | text | New value |
| `actor_user_id` | int | User who made change |
| `actor_agent_id` | int | Agent who made change |

**Activity Types**:
- `phase_started`, `phase_completed`
- `artifact_created`, `artifact_approved`
- `status_changed`, `field_updated`
- `agent_assigned`, `agent_removed`

---

## MCP Tools

The `campaigns` MCP server provides agent access:

### Campaign Management

| Tool | Capability | Description |
|------|------------|-------------|
| `list_campaigns` | `campaigns.list` | List campaigns |
| `get_campaign` | `campaigns.get` | Get campaign details |
| `create_campaign` | `campaigns.create` | Create new campaign |
| `start_campaign` | `campaigns.execute` | Start execution |
| `pause_campaign` | `campaigns.execute` | Pause execution |

### Phase Management

| Tool | Capability | Description |
|------|------------|-------------|
| `create_phase` | `campaigns.phases` | Add phase |
| `advance_phase` | `campaigns.phases` | Move to next phase |
| `complete_phase` | `campaigns.phases` | Mark phase complete |

### Artifact Management

| Tool | Capability | Description |
|------|------------|-------------|
| `create_artifact` | `campaigns.artifacts` | Create deliverable |
| `list_artifacts` | `campaigns.artifacts` | List phase artifacts |
| `approve_artifact` | `campaigns.artifacts` | Approve deliverable |

### Orchestration

| Tool | Capability | Description |
|------|------------|-------------|
| `orchestrate_campaign` | `campaigns.orchestrate` | Full campaign coordination |
| `coordinate_phases` | `campaigns.orchestrate` | Multi-phase coordination |

---

## Usage Patterns

### Creating a Campaign

```python
campaign = Campaign(
    ecosystem_id=ecosystem.id,
    name="Q2 Marketing Campaign",
    slug="q2-marketing",
    campaign_type="marketing",
    start_date=date(2024, 4, 1),
    target_end_date=date(2024, 6, 30),
    lead_agent_id=marketing_agent.id,
    visibility="ecosystem",
    settings={"auto_advance": True, "notifications": True}
)
```

### Defining Phases

```python
phases = [
    CampaignPhase(
        campaign_id=campaign.id,
        name="Planning",
        sequence_order=1,
        gate_type="approval_required",
        gate_config={"approval_required_from": ["user:owner"]}
    ),
    CampaignPhase(
        campaign_id=campaign.id,
        name="Content Creation",
        sequence_order=2,
        gate_type="auto_on_complete",
        workflow_id=content_workflow.id
    ),
    CampaignPhase(
        campaign_id=campaign.id,
        name="Review & Publish",
        sequence_order=3,
        gate_type="manual"
    )
]
```

### Assigning Agents

```python
# Campaign-level lead
CampaignAgentAssignment(
    campaign_id=campaign.id,
    agent_id=lead_agent.id,
    role="lead",
    can_complete_phase=True
)

# Phase-specific contributor
CampaignAgentAssignment(
    campaign_id=campaign.id,
    phase_id=content_phase.id,
    agent_id=writer_agent.id,
    role="contributor",
    can_create_artifacts=True
)
```

### Creating Artifacts

```python
artifact = CampaignArtifact(
    campaign_id=campaign.id,
    phase_id=content_phase.id,
    name="Blog Post Draft",
    artifact_type="document",
    content_id=document.id,
    status="in_progress",
    created_by_agent_id=writer_agent.id
)
```

### Phase Handoffs

```python
handoff = CampaignHandoff(
    campaign_id=campaign.id,
    source_phase_id=planning_phase.id,
    target_phase_id=content_phase.id,
    handoff_data={
        "topics": ["AI trends", "Platform updates"],
        "target_audience": "developers",
        "tone": "technical but accessible"
    },
    handoff_type="automatic"
)
```

---

## Workflow Integration

Phases can bind to LangGraph workflows:

```python
# Phase with workflow
phase = CampaignPhase(
    name="Content Generation",
    workflow_id=content_gen_workflow.id,
    workflow_input_template={
        "topic": "{{handoff.topic}}",
        "word_count": 1500,
        "include_images": True
    }
)
```

When the phase starts:
1. Workflow input populated from template + handoff data
2. Workflow execution triggered
3. Results captured as artifacts
4. Phase advances based on gate conditions

---

## External Provider Integration

Campaigns can sync with external tools:

| Provider | Integration |
|----------|-------------|
| Linear | Issues, projects, cycles |
| Jira | Issues, sprints, epics |
| GitHub | Issues, milestones, projects |
| Asana | Tasks, projects, sections |

**Sync Status**:
| Status | Meaning |
|--------|---------|
| `local_only` | No external sync |
| `syncing` | Sync in progress |
| `synced` | In sync with external |
| `conflict` | Conflicting changes |

---

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/campaigns` | GET | List campaigns |
| `/api/campaigns` | POST | Create campaign |
| `/api/campaigns/{id}` | GET | Get campaign |
| `/api/campaigns/{id}` | PUT | Update campaign |
| `/api/campaigns/{id}/start` | POST | Start execution |
| `/api/campaigns/{id}/pause` | POST | Pause execution |
| `/api/campaigns/{id}/phases` | GET/POST | Manage phases |
| `/api/campaigns/{id}/phases/{pid}/advance` | POST | Advance phase |
| `/api/campaigns/{id}/artifacts` | GET/POST | Manage artifacts |
| `/api/campaigns/{id}/assignments` | GET/POST | Manage assignments |
| `/api/campaigns/{id}/activities` | GET | Get audit trail |

---

## Key Services

| Service | Location | Purpose |
|---------|----------|---------|
| `CampaignService` | `services/campaign_service.py` | Core campaign CRUD |
| `CampaignPhaseService` | `services/campaign_phase_service.py` | Phase management |
| `CampaignExecutionService` | `services/campaign_execution_service.py` | Execution orchestration |
| `CampaignArtifactService` | `services/campaign_artifact_service.py` | Deliverable management |
| `CampaignSyncService` | `services/campaign_sync_service.py` | External provider sync |

---

## See Also

- `WORKFLOWS_AND_AUTOMATION.md` - Workflow engine
- `JOB_ASSIGNMENT_SYSTEM.md` - Agent job assignments
- `AGENT_COORDINATION.md` - Multi-agent communication
- `CAPABILITY_TAXONOMY.md` - Campaign capabilities

