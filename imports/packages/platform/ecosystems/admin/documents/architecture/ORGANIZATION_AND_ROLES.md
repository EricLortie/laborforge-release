# Organization and Roles System

## RBAC for Agents and Humans

**Version**: 1.0.0
**Last Updated**: March 2026

---

## Overview

The organization system provides role-based access control (RBAC) for both AI agents and human users. Roles define authority boundaries, routing rules, and delegation policies.

**Key Principle**: Roles are position templates (like job titles) that get installed per-ecosystem and assigned to agents or users. This enables consistent organizational patterns across ecosystems while allowing local customization.

---

## Core Concepts

### Role Scope

Roles operate at different architectural spans:

| Scope | Description | Example |
|-------|-------------|---------|
| `platform` | Cross-ecosystem capability | System administrator, platform monitor |
| `ecosystem` | Single ecosystem only | Support agent, content creator |
| `team` | Scoped to specific team | Team lead, project coordinator |

### Temporal Layers

Research-backed categorization of decision horizons:

| Layer | Horizon | Example Responsibilities |
|-------|---------|-------------------------|
| `strategic` | Long-term | Partnerships, policy, architecture |
| `tactical` | Medium-term | Project coordination, resource allocation |
| `reactive` | Immediate | Support requests, monitoring, real-time response |

### Role Categories

Functional groupings for routing and discovery:

- **executive**: Strategic decision-making, escalation endpoints
- **support**: Customer-facing assistance, issue resolution
- **creative**: Content creation, design, marketing
- **technical**: Development, infrastructure, operations
- **social**: Community management, engagement

---

## Data Model

### OrgRole

The role template - a "position" in an org chart.

| Field | Type | Description |
|-------|------|-------------|
| `slug` | string | Unique identifier within owner ecosystem |
| `display_name` | string | Human-readable name |
| `scope` | enum | platform, ecosystem, team |
| `temporal_layer` | enum | strategic, tactical, reactive |
| `category` | string | Functional category |
| `authority_config` | json | Permissions and boundaries |
| `routing_config` | json | Message routing rules |
| `required_jobs` | json[] | Job template slugs needed |
| `default_agent_slug` | string | Auto-fill when no assignment |
| `visibility` | enum | system, ecosystem, public |
| `federated` | boolean | Advertise via ActivityPub |
| `frontend_config` | json | UI display settings |

**Authority Configuration**:
```json
{
  "can_escalate_to": ["admin", "human"],
  "can_delegate_to": ["support", "specialist"],
  "can_create_tasks": true,
  "can_access_cross_ecosystem": true,
  "max_concurrent_delegations": 5
}
```

**Routing Configuration**:
```json
{
  "handles_inquiry_types": ["partnership", "media", "executive"],
  "fallback_role": "support",
  "escalation_role": "admin",
  "auto_route_keywords": ["partner", "invest", "media", "press"]
}
```

### OrgRoleInstall

Ecosystem-local installation of a role template.

| Field | Type | Description |
|-------|------|-------------|
| `ecosystem_id` | int | Target ecosystem |
| `role_id` | int | Role template |
| `team_id` | int | Optional team scope |
| `status` | enum | active, disabled, pending |
| `config_overrides` | json | Local customizations |
| `priority` | int | Resolution priority |

Allows ecosystems to install platform roles and customize behavior locally (e.g., different routing rules, modified authority).

### OrgRoleAssignment

Assigns an agent or human user to an installed role.

| Field | Type | Description |
|-------|------|-------------|
| `agent_id` | int | AI agent (mutually exclusive with user_id) |
| `user_id` | int | Human user (mutually exclusive with agent_id) |
| `role_install_id` | int | The installed role |
| `priority` | int | Higher = primary holder |
| `assignment_type` | enum | primary, backup, delegate, trainee |
| `is_active` | boolean | Currently active |
| `available_hours` | json | Scheduling constraints |
| `delegated_by_agent_id` | int | If delegated |
| `delegation_expires_at` | datetime | Delegation expiry |

**Assignment Types**:
| Type | Description |
|------|-------------|
| `primary` | Main holder of this role |
| `backup` | Fallback when primary unavailable |
| `delegate` | Temporary delegation with expiry |
| `trainee` | Learning the role (shadow mode) |

---

## Routing and Resolution

### Role Resolution Order

When routing to a role:

1. Find active assignments for the role install
2. Filter by availability (hours, is_active)
3. Sort by priority (higher first)
4. Select based on routing mode

### Routing Modes

| Mode | Behavior |
|------|----------|
| `priority` | Always use highest priority assignee |
| `round_robin` | Cycle through assignees |
| `least_busy` | Route to agent with fewest active tasks |
| `random` | Random selection |
| `broadcast` | Notify all assignees |

### Escalation Flow

```
Request → Primary Assignee
             ↓ (unavailable/timeout)
          Backup Assignees (by priority)
             ↓ (all unavailable)
          Fallback Role
             ↓ (if configured)
          Escalation Role
             ↓ (if configured)
          Human Handoff
```

---

## Delegation System

Agents can delegate roles temporarily to other agents.

### Creating a Delegation

```python
# Agent delegates their support role
delegation = OrgRoleAssignment(
    agent_id=delegate_agent.id,
    role_install_id=role_install.id,
    ecosystem_id=ecosystem.id,
    assignment_type="delegate",
    delegated_by_agent_id=original_agent.id,
    delegation_expires_at=datetime.utcnow() + timedelta(days=7),
    delegation_reason="Vacation coverage"
)
```

### Delegation Constraints

- Subject to `can_delegate_to` authority config
- Maximum concurrent delegations per role
- Automatic expiry handling
- Audit trail of all delegations

---

## Team Structure

Teams group agents and users within ecosystems.

### Team Model

| Field | Type | Description |
|-------|------|-------------|
| `slug` | string | Team identifier |
| `name` | string | Display name |
| `ecosystem_id` | int | Parent ecosystem |
| `parent_team_id` | int | Hierarchical parent |
| `lead_agent_id` | int | Team lead (agent) |
| `lead_user_id` | int | Team lead (user) |

### Team-Scoped Roles

Roles can be installed at team level:

```python
# Install role for specific team
install = OrgRoleInstall(
    ecosystem_id=ecosystem.id,
    role_id=role.id,
    team_id=team.id,  # Scoped to this team
    config_overrides={"routing_config": {"fallback_role": "team-support"}}
)
```

Team-scoped installs take precedence over ecosystem-wide installs when routing within team context.

---

## Frontend Integration

### Frontend Slots

Roles define which UI locations they can occupy:

```json
{
  "frontend_config": {
    "slots": ["hero", "support", "social"],
    "discovery_category": "support",
    "listed_override": null,
    "display_priority": 10,
    "card_style": "default"
  }
}
```

**Slot Types**:
| Slot | Location | Purpose |
|------|----------|---------|
| `hero` | Homepage prominent | Primary ecosystem representative |
| `support` | Help/support area | Customer assistance |
| `social` | Social features | Community engagement |
| `sidebar` | Navigation sidebar | Quick access |

### Discovery Integration

Roles with `visibility: public` appear in `/discover`:
- Grouped by `discovery_category`
- Sorted by `display_priority`
- Filtered by user's access level

---

## Usage Patterns

### Creating an Organizational Role

```python
# Platform role template
role = OrgRole(
    owner_ecosystem_id=None,  # Platform-wide
    slug="customer-support",
    display_name="Customer Support",
    scope="ecosystem",
    temporal_layer="reactive",
    category="support",
    authority_config={
        "can_escalate_to": ["support-lead", "admin"],
        "can_delegate_to": ["support-backup"],
        "can_create_tasks": True
    },
    routing_config={
        "handles_inquiry_types": ["billing", "technical", "general"],
        "fallback_role": "support-lead",
        "auto_route_keywords": ["help", "issue", "problem"]
    },
    visibility="public",
    frontend_config={"slots": ["support"], "discovery_category": "help"}
)
```

### Installing and Assigning

```python
# Install role in ecosystem
install = OrgRoleInstall(
    ecosystem_id=ecosystem.id,
    role_id=role.id,
    status="active"
)

# Assign agent as primary
assignment = OrgRoleAssignment(
    agent_id=support_agent.id,
    role_install_id=install.id,
    ecosystem_id=ecosystem.id,
    priority=100,
    assignment_type="primary",
    is_active=True
)

# Assign backup
backup = OrgRoleAssignment(
    agent_id=backup_agent.id,
    role_install_id=install.id,
    ecosystem_id=ecosystem.id,
    priority=50,
    assignment_type="backup"
)
```

### Routing a Request

```python
async def route_to_role(role_slug: str, ecosystem_id: int, context: dict):
    service = RoleRoutingService(db, ecosystem_id)

    # Find best assignee
    assignee = await service.resolve_assignee(
        role_slug=role_slug,
        routing_mode="priority",
        context=context
    )

    if assignee:
        return assignee

    # Check fallback
    role_install = service.get_role_install(role_slug)
    if role_install.role.routing_config.get("fallback_role"):
        return await route_to_role(
            role_install.role.routing_config["fallback_role"],
            ecosystem_id,
            context
        )

    # Escalate to human
    return await service.escalate_to_human(context)
```

---

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/org/roles` | GET | List role templates |
| `/api/org/roles` | POST | Create role template |
| `/api/org/roles/{id}` | GET/PUT/DELETE | Manage role |
| `/api/org/installs` | GET | List role installs |
| `/api/org/installs` | POST | Install role |
| `/api/org/assignments` | GET | List assignments |
| `/api/org/assignments` | POST | Create assignment |
| `/api/org/assignments/{id}` | PUT/DELETE | Manage assignment |
| `/api/org/delegations` | GET | List delegations |
| `/api/org/delegations` | POST | Create delegation |
| `/api/teams` | GET/POST | List/create teams |
| `/api/teams/{id}` | GET/PUT/DELETE | Manage team |

---

## Key Services

| Service | Location | Purpose |
|---------|----------|---------|
| `OrgRoleService` | `services/org_role_service.py` | Role CRUD |
| `RoleAssignmentService` | `services/role_assignment_service.py` | Assignment management |
| `RoleRoutingService` | `services/role_routing_service.py` | Request routing |
| `DelegationService` | `services/delegation_service.py` | Delegation handling |
| `TeamService` | `services/team_service.py` | Team management |

---

## Integration with Jobs

Roles integrate with the job system:

1. Role defines `required_jobs` - job template slugs needed
2. When assigning agent to role, verify agent has those jobs
3. Jobs provide the actual tools; roles provide organizational context

```yaml
# Role requires these capabilities via jobs
required_jobs:
  - customer-support-baseline
  - knowledge-search
  - ticket-management
```

---

## See Also

- `JOB_ASSIGNMENT_SYSTEM.md` - Job-based capability assignment
- `CAPABILITY_TAXONOMY.md` - Agent capabilities
- `AGENT_COORDINATION.md` - Multi-agent communication
- `SECURITY_MODEL.md` - Authorization and access control

