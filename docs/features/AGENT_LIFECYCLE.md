## Agent Lifecycle (Archiving / Timeboxing)

### Goal

Enable agents to be explicitly timeboxed and gracefully retired without deleting historical context. The lifecycle system supports:
- A restrictive “archiving” phase (tool surface + job-category constrained)
- A final “archived” state (cannot execute)
- “Reactivation” via successor forking (see `docs/architecture/agents/AGENT_FORKING.md`)

### Lifecycle States

- **active**
  - No lifecycle restrictions applied.
- **archiving**
  - Agent can still exist and be viewed, but runtime tool resolution is filtered by `Agent.lifecycle_restrictions.allowed_tools`.
  - Job stack updates are constrained by `Agent.lifecycle_restrictions.allowed_job_categories`.
- **archived**
  - Agent is disabled and cannot execute turns.
  - The agent remains in the database for lineage/audit and forking.

### Source of Truth (Phase 1)

Lifecycle restrictions are explicit allowlists stored on the agent:
- `Agent.lifecycle_restrictions.allowed_tools`
- `Agent.lifecycle_restrictions.allowed_job_categories`

Defaults are defined in `modules/agents/lifecycle.py` (`DEFAULT_LIFECYCLE_RESTRICTIONS`).

### Enforcement Points

- **Chat execution guard**: `modules/api/conversations.py`
  - Denies execution for archived agents and for archiving agents past `expires_at`.
- **Tool filtering**: `modules/conversations/graph_factory.py`
  - Applies allowlist filtering after normal tool policy resolution (ecosystem + jobs + agent overrides).
- **Job assignment filtering**: `modules/api/jobs.py`
  - Blocks assigning jobs outside the allowed categories while archiving.
- **Scheduled archiving**: `modules/scheduler/__init__.py` + seeding in `modules/seed_complete_database.py`
  - Daily task archives agents whose `expires_at` has passed while in `archiving`.

### Operator Workflow

- Flag an agent for archiving: `POST /api/agents/{agent_id}/lifecycle/flag-archiving`
- Extend archiving: `POST /api/agents/{agent_id}/lifecycle/extend`
- Cancel archiving: `POST /api/agents/{agent_id}/lifecycle/cancel-archiving`
- Archive immediately: `POST /api/agents/{agent_id}/lifecycle/archive`
- Fork successor: `POST /api/agents/{agent_id}/fork`


