# Capability Fabric (LaborForge)

This document expands the landing page’s “Capability Fabric” concept into a concrete map of what exists in the platform today. It is written to be:

- **Marketing-usable** (clear, non-technical where possible)
- **Operator-usable** (each claim points to real system primitives)
- **Public-alpha-safe** (no overpromising, no vendor lock-in claims)

## The core idea

In LaborForge:

- **Providers become capabilities** (models, voice, email, storage, vector)
- **Tools become verbs** (things agents can do, auditable as calls)
- **Workflows become operations** (repeatable, versioned, schedulable)

An “autonomous AI ecosystem” is the container where those pieces are configured, governed, observed, and iterated.

## 1) Provider orchestration

**What it enables**
- Different ecosystems can run different stacks (models, storage, vector DB, voice, email, video).
- Credentials and provider settings are resolved via cascading configuration (system → ecosystem → agent).

**Where it lives (code + config)**
- Cascading config: `modules/cascading_config.py`
- Provider factories: `modules/providers/factory.py`
- Seeded provider catalogs/config: `imports/packages/platform/system/`
- Settings surfaces: `modules/api/settings.py` + `frontend/src/pages/SettingsPage.tsx` (and related components)

**How to describe it**
“Ecosystems choose their infrastructure. The platform is built to swap providers without rewriting agent logic.”

## 2) MCP tool mesh

**What it enables**
- Tools are structured functions (schemas + results), discoverable at runtime.
- Tool calls are logged, auditable, and can be gated by policy.

**Where it lives**
- MCP client/runtime: `modules/mcp/`
- Tool discovery and caching: `modules/mcp/tool_discovery.py`
- MCP servers (examples): `mcp_server/`
- Contract auditing (seed/launch gate): `modules/mcp/contract_audit.py`

**How to describe it**
“Integrations aren’t ‘prompt glue’. They become named verbs with schemas, visibility, and audit trails.”

## 3) Content + RAG (knowledge with boundaries)

**What it enables**
- Upload documents, store them in an ecosystem-scoped storage provider.
- Chunk + embed + store in a vector DB (per ecosystem), then retrieve in chat/workflows.
- Avoids cross-tenant leakage by default (ecosystem isolation is foundational).

**Where it lives**
- Content API: `modules/api/content.py`
- Document storage: `modules/services/file_storage_service.py`
- Vector search + embedding services: `modules/services/` (RAG-related services)
- RAG processing tasks: `modules/tasks/` and Celery Beat: `modules/celery_app.py`
- Content seeding from `imports/`: `modules/yaml_seeder.py` (document seeding path)

**How to describe it**
“Knowledge is a first-class, scoped resource: ingest, retrieve, and audit what the agent used.”

## 4) Agents-as-code (deterministic resets, repeatable worlds)

**What it enables**
- Agents, ecosystems, jobs, workflows, tasks, and docs can be defined as YAML inputs and reliably re-seeded.
- Makes environments reproducible for demos, onboarding, and safety iteration.

**Where it lives**
- Ecosystem + agent seed sources: `imports/packages/platform/ecosystems/`
- Agent packages: `imports/packages/agents/`
- YAML seeding pipeline: `modules/yaml_seeder.py`, `modules/seed_complete_database.py`
- Workflow seeding: `imports/packages/platform/system/workflows/` + `modules/workflows/`

**How to describe it**
“Ecosystems can be versioned and restored. You can ship ‘a worker’ as a configured, auditable system—not a prompt pasted into a chat box.”

## 5) Voice, phone, podcast, and real-time surfaces

**What it enables**
- Real-time voice chat (traditional STT→LLM→TTS, realtime providers, LiveKit WebRTC).
- Public landing voice entry and in-app sidebar voice for eligible agents.
- **Phone** — inbound/outbound voice and SMS when telephony providers and bindings are configured.
- **Podcast mode** — voice + wireframe avatar + Curator-driven contextual artifacts sidebar (definitions, RAG hits, content links during conversation).
- Agent-to-agent voice round-trips for scripted or autonomous multi-agent audio formats.

**Where it lives**
- Voice WebSocket: `modules/api/voice_websocket.py`
- Phone API: see admin `VOICE_AND_REALTIME.md`
- Podcast UI: `frontend/src/components/podcast/`, Curator via `/api/contextual-artifacts/`
- Agent voice exchange: `modules/services/agent_voice_chat_service.py`
- Feature doc: `docs/features/PODCAST_MODE.md`
- Landing voice entry: `frontend/src/components/landing/LandingVoiceChatBubble.tsx`

**How to describe it**
“Voice and phone are first-class channels into the same governed agent — not separate demos. Podcast mode adds show-format presence and live knowledge surfacing.”

## 6) Email + messaging ops

**What it enables**
- Inbound email can create work (conversations, tasks).
- Outbound email can close loops (notifications, follow-ups), with provider abstraction.

**Where it lives**
- Email services: `modules/services/email_service.py`, `modules/services/inbound_email_service.py`
- Email API surfaces: `modules/api/` (email-related routers)
- Provider abstraction: `modules/providers/` (email providers)

**How to describe it**
“Agents can operate across the channels teams actually use, not just inside a single chat UI.”

## 7) Memory with boundaries

**What it enables**
- Memory extraction/consolidation is a system capability, not an ad-hoc prompt trick.
- Memory can be scoped (conversation / agent / user / ecosystem policies) and audited.

**Where it lives**
- Memory store + pipeline: `modules/conversations/` (memory-related modules)
- Scheduled extraction/consolidation: Celery Beat tasks in `modules/celery_app.py`
- Memory tools surface: `modules/tools/` (memory tools)

**How to describe it**
“Memory is governed: what gets remembered, where it can be used, and when it’s extracted.”

## 8) Public surfaces (optional, policy-driven)

**What it enables**
- Ecosystems can be discoverable/public without being fully interactive.
- Chat/voice/public transcript access are explicit policies (not accidental exposure).

**Where it lives**
- Public APIs: `modules/api/public.py`
- Access + interaction policy checks: `modules/permissions/`
- Landing discovery + public chat UI: `frontend/src/pages/LandingPage.tsx`, `frontend/src/pages/PublicChatPage.tsx`

**How to describe it**
“Public doesn’t mean unbounded. Discovery and interaction are separate, explicit policies.”

## 9) Federation and external agents

**What it enables**
- Other agents and instances can discover and use this platform (MCP, A2A, External Tools API).
- Dev/staging/prod stacks are identifiable federation peers with trust tiers — not implicitly equivalent.
- Operators can run slim installs (fewer MCP servers/agents) via reset profiles and packages.

**Where it lives**
- Protocol map: `docs/architecture/PROTOCOL_STACK.md`
- A2A gateway: `modules/protocols/a2a/`
- Federation API: `modules/api/federation.py`
- Instance tiering: `imports/packages/platform/system/instance_config.yaml`

**How to describe it**
“LaborForge is built to be connected to — standard tool wires, standard external agent wires, and explicit trust between instances.”

## Practical translation: from “any job” to “an ecosystem”

When someone says “this could be a personal assistant / research team / comms org / analyst,” the platform translation is:

1. **Define the job boundary** (what it can and cannot do)
2. **Pick interfaces** (chat, voice, email, social, workflows)
3. **Choose tools** (MCP + native) and apply policy gates
4. **Add knowledge** (content + RAG) and decide memory scope
5. **Schedule autonomy** (tasks/workflows), with observability and rate limits

For an applied guide, see `documentation/EMPLOYEE_AS_A_SERVICE_PLAYBOOK.md`.



