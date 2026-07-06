## Agential Activity Control (Kill Switch) + Future Status System

This feature provides a reliable way to **stop cost-driving agential activity** at the actual execution call sites.

The implementation supports four scopes (with a stable precedence model):
- **System**: stored as the Admin ecosystem (ecosystem ID 1) `ecosystems.settings.activity_control`
- **Ecosystem**: stored as the current ecosystem `ecosystems.settings.activity_control` (override)
- **Agent**: `agents.enabled`
- **Conversation**: `conversations.execution_paused` / `conversations.execution_paused_reason`

The system is designed to be provider-agnostic and does not hardcode models or providers.

### Phase 1 (implemented): Cascading gates + enforcement

#### Storage
- **System + ecosystem**: `ecosystems.settings.activity_control`
- **Agent**: `agents.enabled`
- **Conversation**: `conversations.execution_paused`

The `activity_control` object is a minimal, future-safe shape:
- `mode`: `"active" | "paused"`
- `reason`: optional string
- `block`: optional category booleans
  - `interactive_chat`
  - `autonomous_tasks`
  - `agent_to_agent`
  - `inbound_email`
  - `mcp_tool_calls`

When `mode="paused"` and `block` is omitted, **all categories are treated as blocked** (cost-safety default).

See: `modules/activity_control/gates.py`

#### Central decision logic
All enforcement calls a single helper:
- `check_activity_allowed(...)` in `modules/activity_control/gates.py`

This is the “single source of truth” for whether activity is allowed at a given scope/category.

#### Enforcement points (high-signal)
The gate is enforced before cost-driving execution:
- **Conversation/LangGraph execution**: `modules/conversations/graph_executor.py`
  - Blocks early, emits a user-visible chunk and a `streaming_complete` chunk so UI does not hang.
- **Scheduled multi-agent conversation advancement**: `modules/scheduler/conversation_executor_task.py`
- **Agent check-ins**: `modules/scheduler/agent_checkin_manager.py`
- **Autonomy moments**: `modules/scheduler/agent_autonomy_manager.py`
- **Inbound email polling**: `modules/scheduler/inbound_email_polling.py`
- **Inbound email auto-response**: `modules/services/inbound_email_service.py`
- **MCP tool calls**: `modules/mcp/tool_execution.py`
- **Agent outreach (agent-to-agent workflow)**: `modules/tasks/agent_outreach_executor.py`

#### UI surfaces
- **Settings**: `frontend/src/components/settings/ActivityControlTab.tsx`
  - Writes `ecosystems.settings.activity_control` via `/api/admin/ecosystems/{id}` (superuser-only endpoint).
  - Shows effective decisions using the API below.
- **Agent view/edit**: `frontend/src/pages/AgentViewPage.tsx`, `frontend/src/pages/AgentEditPage.tsx`
- **Conversation viewer**: `frontend/src/pages/ConversationViewerPage.tsx`
  - Adds a pause/resume execution control backed by `/api/conversations/{conversation_id}/execution-pause`.

#### API surfaces
- **Effective gate evaluation (UI)**: `modules/api/activity_control.py`
  - `GET /api/activity-control/effective`
- **Conversation execution pause control**: `modules/api/conversations.py`
  - `PUT /api/conversations/{conversation_id}/execution-pause`

#### Seeding defaults
The system default is seeded in:
- `imports/ecosystems/admin/ecosystem.yaml` → `settings.activity_control`

### Phase 2 (planned): Status timeline + notifications + workflows + MCP tools

Phase 2 is not required for “cost to 0” enforcement (Phase 1 already prevents LLM/MCP execution at the call sites),
but it is the natural next step to make activity state observable and actionable.

Potential expansions:
- **Unified status model** (polymorphic table similar in spirit to `focus_statuses`)
  - entity types: `system|ecosystem|agent|conversation|workflow`
  - fields: `mode`, `reason`, timestamps, optional policy JSON
- **Status timeline + notifications**
  - user notifications for repeated blocks
  - agent messages for escalation/coaching flows
  - integration with scheduled workflows and existing monitoring
- **MCP integration**
  - Admin MCP server tools to query/set activity control at scoped levels


