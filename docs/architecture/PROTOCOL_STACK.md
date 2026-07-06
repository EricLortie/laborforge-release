# LaborForge Protocol & Interoperability Stack

**Version**: 1.0.0  
**Last Updated**: 2026-06-17  
**Status**: Launch reference — supersedes scattered ADP endpoint references in older docs

This document is the **single source of truth** for how LaborForge layers protocols. Seeded copy (RAG): `imports/packages/platform/ecosystems/admin/documents/architecture/PROTOCOL_STACK.md` — keep in sync.

---

## Executive summary

LaborForge is a **host platform**: other agents and instances connect through standard wires (MCP, A2A) plus LaborForge-native discovery semantics (ADP) and trust-tiered federation. Layers compose; they do not replace each other.

| Layer | Protocol | Outward wire? | Primary endpoints / modules |
|-------|----------|---------------|----------------------------|
| Tools | **MCP** (Anthropic) | Yes | `/.well-known/mcp.json`, per-server MCP URLs, `mcp-runtime` stdio bridge |
| External agents | **A2A** (Google / LF) | Yes | `/.well-known/agent.json`, `/a2a/v1/` JSON-RPC |
| Internal discovery | **ADP** (LF-native, draft spec) | No (semantics) | `AgentDiscoveryService`, `/api/discovery`, federation agent search |
| Instance ↔ instance | **Federation** | Yes (policy-gated) | `/api/federation/v1`, Instance Cards, trust levels |
| Identity | **did:web**, **VC 2.0**, **NodeInfo** | Yes | See [FEDERATION_IDENTITY_STANDARD.md](FEDERATION_IDENTITY_STANDARD.md) |
| Social | **ActivityPub** + **WebFinger** | Yes | `/.well-known/webfinger`, ActivityPub actors |
| Browser agents | **WebMCP** | Yes | `webmcp/`, `platform_gateway` MCP |
| IDE / tool clients | **External Tools API** | Yes | `/api/external/tools/*` |

---

## Layer details

### MCP — tool execution

- **Role**: Structured tool calls (schemas, audit trail, policy gates).
- **Discovery**: Aggregate `GET /.well-known/mcp.json`; per-server cards at host `/.well-known/mcp.json`.
- **Runtime**: ~50 MCP server implementations; streamable HTTP / SSE / stdio via `mcp-runtime`.
- **Packages**: `imports/packages/mcp_servers/*` — signed manifests, compose profiles (e.g. `gaming` for external product bridges).
- **Code**: `modules/mcp/`, `modules/api/mcp_servers.py`, `modules/api/mcp_registry.py`.

### A2A — external agent gateway

- **Role**: Standard discovery + task JSON-RPC for non-LaborForge agents (ChatGPT-class clients, enterprise A2A peers).
- **Endpoints**: `GET /.well-known/agent.json` (Agent Card), `POST /a2a/v1/` (tasks).
- **Replaces**: The deprecated plan to expose agent invoke via `GET/POST /api/adp/v1/*` at the **external** boundary. That HTTP router was never kept as the public surface; A2A is.
- **Code**: `modules/protocols/a2a/`, mounted in `runtime/api.py`.

**Inbound flow:** discover Agent Card → federation trust check → task on `/a2a/v1/` → internal LangGraph / MCP execution.

### ADP — Agent Discovery Protocol (LaborForge-native)

- **Role**: Cross-ecosystem **discovery model** — agent identity (`@mention` syntax), capability descriptors, visibility, collaboration semantics.
- **Spec**: [docs/features/AGENT_DISCOVERY_PROTOCOL.md](../features/AGENT_DISCOVERY_PROTOCOL.md) (draft).
- **Implementation (internal, not a separate `/api/adp/v1` router)**:
  - `modules/services/agent_discovery_service.py` (and related)
  - `modules/api/agent_discovery.py` → `/api/discovery`
  - Federation agent directory search
  - Mention routing: [MENTION_BASED_ROUTING.md](../features/MENTION_BASED_ROUTING.md)
- **ADP vs A2A**: ADP is the **data model and internal API** for “find the right agent.” A2A is the **wire format at the instance boundary** for external peers. Converging, not duplicate.

> **Do not** document or test `GET /api/adp/v1/agents` as live unless the router is reintroduced. Older guides (`docs/protocols/ADP_TESTING_GUIDE.md`, `FEDERATION_ROADMAP.md` Phase 1 tables) are historical.

### Federation — instance trust and peering

- **Role**: LaborForge instances (and verified peers) discover each other, exchange Instance Cards, apply trust policy, gossip.
- **API**: `/api/federation/v1` — `modules/api/federation.py`
- **Trust levels**: `unknown` → `verified` → `trusted` → `blocked`
- **Config**: `imports/packages/platform/system/federation_settings.yaml`, `federation_posture.yaml`
- **Operator guide**: [FEDERATION_SYSTEM.md](../../imports/packages/platform/ecosystems/admin/documents/architecture/FEDERATION_SYSTEM.md)

### ActivityPub + WebFinger — social federation

- Mastodon-shaped interop for social actors and feeds.
- Mounted at `/.well-known/webfinger`, NodeInfo — `runtime/api.py`.

### WebMCP — browser agent surface

- W3C WebMCP draft: `navigator.modelContext` on `/discover` and related public surfaces.
- Complements human-readable discovery; does not replace MCP or A2A.

### External Tools API — IDE and integration clients

- **Role**: Scoped tool catalog + execute for clients that are not full MCP or A2A stacks.
- **Endpoints**: `/api/external/tools/*` — `modules/api/external_tools.py`
- **Examples**: Local Coding Agent (Cursor-class), custom enterprise integrations.
- **Bootstrap**: [LOCAL_CODING_AGENT_INTEGRATION.md](../features/LOCAL_CODING_AGENT_INTEGRATION.md)

### External agent runtimes (inbound registration)

| Client | Registration path |
|--------|-------------------|
| A2A peers | Agent Card + `/a2a/v1/`; inbound policy in `federation_settings.yaml` |
| MCP clients | Registered `MCPServerInstance` URLs; platform or tenant-scoped |
| External Tools API | `ExternalAgentAccess` bearer token per integration |
| OpenClaw / Claude Code | `modules/providers/external_agents/` registry + adapters |
| Local Coding Agent | Bootstrap token → `/api/external/tools` |

Packages: `imports/packages/integrations/openclaw/`, `coding-agent/`, `federation/`.

---

## Instance tiering and multi-environment federation

Operators run multiple stacks (dev, staging, prod). LaborForge identifies them without treating them as equivalent.

| Mechanism | Purpose | Location |
|-----------|---------|----------|
| **Instance context** | Injected into every agent prompt (type, URL, risk framing) | `imports/packages/platform/system/instance_config.yaml`, `modules/conversations/instance_context.py` |
| **Federation tier** | How instance presents to peers (`development` \| `trusted` \| `public`) | `instance_config.yaml` → `federation.tier` |
| **Environment type** | `dev` \| `staging` \| `prod` label | `instance_config.yaml` → `instance.type` |
| **MCP env profiles** | Which MCP servers seed/start | `mcp_environment_profiles.py`; CLI `lf reset --profile minimal\|dev\|standard\|full` |
| **Compose profiles** | Optional capability slices | e.g. `gaming` for external product MCP |
| **Org-linked environments** | Cryptographic chain dev↔staging↔prod | [MULTI_ENVIRONMENT_FEDERATION.md](MULTI_ENVIRONMENT_FEDERATION.md) — **partial** (org identity + enrollment API; full chain WIP) |

Prod and dev are **identifiable federation peers** with policy-gated trust — dev is typically `federation.tier: development` and not implicitly trusted by production.

---

## Installability and variable depth

LaborForge is intended as **open, self-hostable** infrastructure with operator-chosen depth:

| Profile | Typical MCP count | Use case |
|---------|-------------------|----------|
| `minimal` | ~14–28 core | Smoke test, constrained hardware |
| `dev` / `standard` | ~31 | Development |
| `full` | ~37+ | Full capability surface |

- **CLI**: `lf reset --profile …`, `lf install --bundle minimal|standard|full`
- **Packages**: Agents, jobs, MCP servers, content install independently — see [IMPORT_PACKAGE_SYSTEM.md](../../imports/packages/platform/ecosystems/admin/documents/architecture/IMPORT_PACKAGE_SYSTEM.md)
- **Open-source intent**: Documented in `README.md` and brand materials; shrink-wrapped “small edition” SKU is operator configuration, not a separate product binary.

---

## External product integration pattern

Vertical integrations (game engine, CMS, internal API) ship as **ecosystem-scoped MCP server packages**:

1. Define `imports/packages/mcp_servers/<name>/manifest.json` (HTTP transport, ecosystem scope, compose profile).
2. Register tools with stable capability IDs.
3. Bind agents/jobs in target ecosystem YAML.
4. Optional compose profile starts sidecar container.

**Reference implementation** (capability demo): `liminal-game` — POLYGONE ecosystem agents orchestrate via platform jobs; game runtime is external HTTP MCP. Pattern generalizes to any product bridge.

---

## Architecture diagram

```
External agents (A2A clients, MCP clients, IDE integrations)
         │
         ├─ A2A ──────────────► /.well-known/agent.json  →  /a2a/v1/
         ├─ MCP ──────────────► /.well-known/mcp.json    →  MCP servers / mcp-runtime
         └─ External Tools ─► /api/external/tools/*
         │
         ▼
┌─────────────────────────────────────┐
│     Federation trust layer          │  Instance Cards, trust levels, kill switch
│     /api/federation/v1              │
└─────────────┬───────────────────────┘
              │
┌─────────────▼───────────────────────┐
│     Internal discovery (ADP)          │  AgentDiscoveryService, /api/discovery
│     Mentions, cross-ecosystem search  │
└─────────────┬───────────────────────┘
              │
┌─────────────▼───────────────────────┐
│     Execution core                  │  LangGraph, agents, jobs, memory, RAG
│     MCP tool calls (in-process)     │
└─────────────────────────────────────┘
```

---

## Related documents

| Doc | Topic |
|-----|-------|
| [FEDERATION_IDENTITY_STANDARD.md](FEDERATION_IDENTITY_STANDARD.md) | DID, VC, NodeInfo, Agent Card tiers |
| [MULTI_ENVIRONMENT_FEDERATION.md](MULTI_ENVIRONMENT_FEDERATION.md) | Org identity, dev/staging/prod chain |
| [FEDERATION_SYSTEM.md](../../imports/packages/platform/ecosystems/admin/documents/architecture/FEDERATION_SYSTEM.md) | Trust, kill switch, operator tools |
| [INSTANCE_CONTEXT.md](../../imports/packages/platform/ecosystems/admin/documents/architecture/INSTANCE_CONTEXT.md) | Per-deployment agent framing |
| [AGENT_DISCOVERY_PROTOCOL.md](../features/AGENT_DISCOVERY_PROTOCOL.md) | ADP draft specification |
| [LOCAL_CODING_AGENT_INTEGRATION.md](../features/LOCAL_CODING_AGENT_INTEGRATION.md) | External Tools API / Cursor-class |
| [celery/CELERY_MIGRATION_GUIDE.md](celery/CELERY_MIGRATION_GUIDE.md) | Scheduling (replaces APScheduler) |

---

## Revision log

| Date | Change |
|------|--------|
| 2026-06-17 | Initial launch reference; ADP/A2A boundary clarified; deprecated `/api/adp/v1` noted |
