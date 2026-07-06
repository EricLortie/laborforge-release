# Platform Extension Guide

**Audience:** Operators and contributors extending LaborForge  
**Status:** Shipped reference (hub) — June 2026  
**Last Updated:** 2026-06-17

How to add providers, MCP servers, workflows, tools, and seeded data. This file is the **index**; detailed steps live in focused guides under `extension/` (better for RAG chunking).

---

## Before you extend

1. Read [IMPORT_PACKAGE_SYSTEM.md](../architecture/IMPORT_PACKAGE_SYSTEM.md) — **prefer packages** (`imports/packages/agents/`, `jobs/`, `mcp_servers/`, `content/`) over ad-hoc YAML in legacy layouts.
2. Paths use `imports/packages/platform/ecosystems/` and `imports/packages/platform/system/` — not `imports/ecosystems/` or `imports/system/`.
3. New tools → **MCP server packages** first; legacy `modules/tools/` only when MCP is inappropriate.
4. For protocol surfaces (A2A, federation, external agents), see [PROTOCOL_STACK.md](../architecture/PROTOCOL_STACK.md).

---

## Extension guides (by topic)

| Guide | Topic |
|-------|--------|
| [extension/EXTENDING_PROVIDERS.md](extension/EXTENDING_PROVIDERS.md) | LLM, vector, storage, search, secrets providers |
| [extension/EXTENDING_MCP_SERVERS.md](extension/EXTENDING_MCP_SERVERS.md) | MCP servers (also see package manifests) |
| [extension/EXTENDING_WORKFLOWS.md](extension/EXTENDING_WORKFLOWS.md) | Workflow nodes and DAG patterns |
| [extension/EXTENDING_AGENTS_AND_TOOLS.md](extension/EXTENDING_AGENTS_AND_TOOLS.md) | Agent tool policy and MCP permissions |
| [extension/EXTENDING_DATA_AND_SEEDING.md](extension/EXTENDING_DATA_AND_SEEDING.md) | YAML seed, API upload, MCP-driven content |
| [extension/EXTENDING_CASCADING_CONFIG.md](extension/EXTENDING_CASCADING_CONFIG.md) | System → admin → ecosystem → agent inheritance |
| [extension/EXTENDING_CONTENT_SEARCH.md](extension/EXTENDING_CONTENT_SEARCH.md) | Platform documentation search / RAG collections |

---

## Core design principles

1. **Cascading configuration** — Settings inherit: system → admin ecosystem → ecosystem → agent.
2. **Multi-tenancy** — Resources are ecosystem-scoped; respect `X-Ecosystem-ID` and RLS.
3. **Package-first seeding** — Versioned manifests under `imports/packages/`.
4. **Factory pattern** — Providers via `modules/providers/factory.py` and typed factories.
5. **MCP-first tools** — Standard discovery, audit trail, policy gates.

---

## Quick reference checklist

**Provider:** base class → factory → `imports/packages/platform/system/provider_configs.yaml` → credentials via UnifiedCredentialService.

**MCP server package:** `imports/packages/mcp_servers/{name}/manifest.json` → registry → compose profile if needed → agent/job assignment. See [MCP_SERVER_INTEGRATION.md](../architecture/MCP_SERVER_INTEGRATION.md).

**Workflow node:** `WorkflowNode` subclass → `NODE_REGISTRY` → workflow YAML under `imports/packages/platform/system/workflows/`.

**Agent tools:** MCP permissions via jobs/ecosystem YAML; effective policy in `modules/tools/effective_tool_policy.py`.

**Data:** Content packages (`imports/packages/content/`), ecosystem `documents/`, or runtime API — choose based on version control vs operator upload needs.

**Keyboard shortcuts:** Configurable hotkeys cascade platform → admin → ecosystem → user, exactly like other settings. Defaults are seeded under `settings.hotkeys` in the admin ecosystem and editable per-ecosystem (admins) and per-user (everyone) from Settings → Keyboard Shortcuts. Bindings map a key combo to a named action in the frontend Action Registry — the same vocabulary external agents invoke via WebMCP `execute_action`. To add a bindable action, register it in the Action Registry (`frontend/src/hotkeys`). See [docs/architecture/HOTKEY_BINDINGS.md](../../../../../docs/architecture/HOTKEY_BINDINGS.md).

---

## See also

- [DOCUMENTATION_INDEX.md](../DOCUMENTATION_INDEX.md) — full admin doc map
- [CORE_SYSTEMS_GUIDE.md](../architecture/CORE_SYSTEMS_GUIDE.md) — why systems exist
- [PLATFORM_EXTENSION_GUIDE](PLATFORM_EXTENSION_GUIDE.md) — this hub
- [ACCESSING_PLATFORM_INFO.md](ACCESSING_PLATFORM_INFO.md) — live stats via MCP tools (not static doc counts)
