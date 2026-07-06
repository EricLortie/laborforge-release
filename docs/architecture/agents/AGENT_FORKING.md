## Agent Forking (Lineage + Successors)

### Summary

Agent forking creates a new agent instance derived from an existing agent and records lineage for auditability and attribution. It is used as the “reactivation” mechanism for lifecycle-archived agents: archived agents do not execute, but can be forked into active successors.

### Data Model

- **Lineage on Agent**
  - `agents.forked_from_id` points to the source agent.
  - `agents.fork_count` tracks how many forks have been created from a source agent.
- **Audit row**
  - `agent_forks` records the fork event, including who forked and request customizations.

### API

- `POST /api/agents/{agent_id}/fork`
  - Admin-only (ecosystem `admin|owner` or superuser).
  - System agents require superuser.
  - Creates a new agent with a fresh identity (new slug; email not copied by default).
  - Resets metrics on the successor.
  - Sets successor lifecycle to `active`.

### Runtime Implications

- Forking does not copy conversation history. Conversations remain attached to the original agent for audit and historical review.
- Forked successors should be assigned appropriate jobs (tool surfaces) as part of normal agent management.


