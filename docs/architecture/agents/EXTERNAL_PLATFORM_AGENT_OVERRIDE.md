# External Platform Agent Override (System Agents)

## Scope

This document covers:

- The **current** mechanism for selecting and overriding *system agents* (orchestrator/judge/moderator) per ecosystem.
- The **gap**: there is **no** implementation today for replacing a system agent with an **external platform-hosted agent** (for example, an agent that lives behind an ElevenLabs-hosted API endpoint).
- A **proposal** for how to implement external overrides in a provider-agnostic, multi-tenant way.

This is intentionally scoped to *system agents* used for orchestration and governance. It is not a phone/SMS provider design.

## Current System-Agent Architecture (Implemented)

### System agents live in ecosystem 1 (Admin)

System agents are stored in the database as `agents` rows with:

- `ecosystem_id = 1`
- `is_platform_agent = true`
- `enabled = true`

They are seeded from YAML (Admin ecosystem) and then referenced at runtime:

- Seed source: `imports/ecosystems/admin/agents.yaml`
- Loader: `modules/yaml_seeder.py` (ecosystems are seeded in required order: admin → laborforge → the-lofts)

### SystemAgentManager constructs runtime system-agent instances

System agents used for orchestration are loaded and instantiated via `modules/conversations/system_agent_manager.py`.

Key behaviors:

- A **system agent slug** is defined per conversation pattern (via `load_conversation_pattern()`).
- The system agent is looked up in ecosystem 1 by `slug` + `is_platform_agent == True`.
- A `UnifiedAgent` is built using the system agent’s provider/model/tools, plus a dynamically resolved prompt.

## Current Override Mechanism (Implemented)

The platform supports **ecosystem-specific overrides** for orchestration system agents.

### Where overrides are read

`SystemAgentManager` checks `CascadingConfigManager.get_setting(ecosystem_id, "<setting_key>")` for:

- `system_agents.orchestrator`
- `system_agents.judge`
- `system_agents.moderator`

See: `modules/conversations/system_agent_manager.py`.

### What can be overridden today

Per role (where implemented), the override supports:

- **`agent_slug`**: switch *which* system agent in ecosystem 1 is used.
- **`override_provider` / `override_model` / `override_temperature`**: change runtime LLM configuration for the system agent.
- **`enabled`** (judge only): disable the judge for an ecosystem.

Important constraint:

- The system agent runtime is still instantiated with **`ecosystem_id = 1`** in the agent config, so **credentials and provider settings resolve as “system”** (ecosystem 1), not as the requesting ecosystem.

### How overrides are stored (important detail)

`CascadingConfigManager.get_setting()` looks up a key directly in `ecosystems.settings` (a JSON column).

It does **not** parse dot-paths. That implies the key is expected to exist literally as:

- `"system_agents.orchestrator"` (as a top-level JSON key)

See: `modules/cascading_config.py` (`get_setting`).

Note: The Settings API currently writes structured fields under keys like `"agents"`, `"ui"`, etc. (`modules/api/settings.py`). There is no dedicated API/UI wiring found for the `"system_agents.*"` keys yet; if this is currently used in production/dev, it is likely set via direct DB updates or a not-yet-documented settings pathway.

## What Is Not Implemented (Current Gap)

There is **no** implementation found in `modules/` that allows a system agent to be replaced by an **external platform agent** that:

- Lives outside LaborForge (remote endpoint owned by ElevenLabs or any third-party),
- Receives conversation turns via HTTP,
- Returns assistant messages (optionally streaming),
- Participates in the existing LangGraph + MCP tool pipeline.

The existing override mechanism is limited to choosing a different **internal** agent row and/or changing its LLM provider/model settings.

## Proposal: External Platform Agent Override (Not Implemented)

This section is a design proposal to enable “system agent override by external platform agent” while staying provider-agnostic.

### Goals

- Allow replacing specific **system roles** (orchestrator/judge/moderator/others) with an external agent backend.
- Keep the override mechanism **provider-agnostic** (ElevenLabs is one provider, not a special case).
- Preserve multi-tenancy and avoid leaking system credentials into tenant operations.
- Maintain observability, auditing, and safety controls.

### Non-goals

- Implementing telephony (voice calls/SMS) providers.
- Replacing every agent with external execution (start with system roles).

### Suggested architecture

Introduce a new “agent runtime backend” concept:

- **InternalRuntime** (existing): `UnifiedAgent` + provider factory + LangGraph + MCP tools.
- **ExternalRuntime** (new): an adapter that calls an external endpoint and returns a normalized assistant response.

Suggested integration point:

- `modules/conversations/system_agent_manager.py` is the most direct place to branch: after loading the “role agent” config, choose a runtime backend.

### Suggested configuration shape

Add a structured override config (stored in `ecosystems.settings` or a dedicated table) keyed by role:

- `system_agents.orchestrator.runtime = "internal" | "external"`
- `system_agents.orchestrator.external = { provider_name, endpoint, auth_ref, capabilities }`

If stored in `ecosystems.settings`, do not rely on dotted keys; store nested JSON and add a helper that reads nested paths.

### External runtime contract (high-level)

Define a provider-agnostic request/response envelope:

- Request includes:
  - `ecosystem_id`, `agent_role`, `conversation_id`
  - normalized conversation messages (roles + content)
  - optional tool catalog snapshot (if external agent is allowed to request tool calls)
  - correlation IDs (`trace_id`, `request_id`)
- Response includes:
  - assistant content
  - optional structured tool-call requests (if tools are mediated)
  - optional metadata (token usage, cost, provider trace IDs)

### Tooling options (choose one)

- **Option A (simplest)**: external system agents run with **no tool calling**; they only return text.
- **Option B (mediated tools)**: external agent requests tool calls using a strict schema; LaborForge executes tools and returns results; external agent then produces final output.
- **Option C (external tools)**: external agent executes its own tools; LaborForge only records output (lowest integration, weakest governance/observability).

### Credential and tenancy rules

- Store external-agent credentials using the secrets provider (`UnifiedCredentialService`) under ecosystem scope appropriate to the use:
  - If “system role override” is a platform feature, store in **ecosystem 1** and restrict editing to superusers.
  - If per-ecosystem external overrides are allowed, store per ecosystem and ensure tenant isolation.

### Security and governance requirements

- Strong auth for external endpoints (signed requests, shared secret, or OAuth2 client credentials).
- Rate limiting per ecosystem/role.
- Audit logs of outbound calls and responses (including failures).
- Clear fallback strategy (if external runtime fails, fall back to internal runtime or fail closed depending on role).

## Related Files (Current Implementation)

- System agent selection/override: `modules/conversations/system_agent_manager.py`
- Ecosystem settings cascade: `modules/cascading_config.py`
- Settings update endpoint: `modules/api/settings.py`
- Agent execution pipeline: `modules/conversations/graph_executor.py`
- Agent runtime (internal): `modules/agents/unified_agent.py`
- System ecosystems/agents seed: `modules/yaml_seeder.py`, `imports/ecosystems/admin/agents.yaml`































