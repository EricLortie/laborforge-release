# Ecosystem Engineer

LaborForge's **builder** agent. It turns an ecosystem's procedural knowledge into
durable, runnable capability — reusable **skills** (parameterized prompt templates)
and **plugins** (deterministic, tenant-authored code) — and manages their
lifecycle.

## What makes it different

It is an **agent-operated** builder that respects the platform's core contract:
**agents never touch the database.** Every change it makes is a *mediated write*:

```
Ecosystem Engineer  →  capability-gated MCP tool  →  platform service
                        (RLS-scoped, ecosystem-ownership checked)  →  audit log
```

It holds no database access and no secrets, and — critically — it **cannot approve
the code it authors**. Authoring is free; letting code run is a human/superuser
decision (in future, the Admin agent in a conversation with Guard).

## Least-privilege grant

| Capability | What it unlocks |
|---|---|
| `skills.list` | `list_available_skills` |
| `skills.create` | `create_skill`, `update_skill` (including wiring a skill's `backend` to a plugin) |
| `skills.manage` | `get_skill_details`, `deactivate_skill`, `reactivate_skill`, `delete_skill` |
| `plugins.create` | `create_plugin` — authors a plugin that is risk-audited and lands **pending** |
| `plugins.list` | `list_plugins` — see approval state + risk score |
| `memory.recall` / `memory.persist` | its own seeded how-to memories |
| `content.read` | read seeded feature documentation |

It deliberately does **not** hold `plugins.approve`, `admin.*`, `integration.*`, or
any database/secret access. Oversight policy gates its actions
(`plugins.create → agent_review`, `plugins.approve → dual_control`,
`skills.manage → agent_review`).

## The signature move: computed over approximated

When a skill is a deterministic formula or transform, the Engineer authors a plugin
and wires the skill's `backend` to it (`plugin:<slug>.<entry_point>`), turning an
LLM-approximated skill into exact, zero-LLM, free computation. See the worked recipe
in the agent's instructions and its seeded memories.

## Model

Like most agent packages, it **omits `model_config`** and inherits the platform's
default model at runtime. Set a specific model only with operator approval
(CLAUDE.md — *Never Hardcode Model Names*).

## References

- [docs/plans/TENANT_PLUGIN_SYSTEM.md](../../../../docs/plans/TENANT_PLUGIN_SYSTEM.md) — the plugin system it authors into
- [docs/architecture/CAPABILITY_BASED_TOOL_SURFACING.md](../../../../docs/architecture/CAPABILITY_BASED_TOOL_SURFACING.md) — how its capabilities become tools
