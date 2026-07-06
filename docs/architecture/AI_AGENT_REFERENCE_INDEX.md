# AI Agent Reference Index

**Purpose**: Single entry point for AI agents to quickly find relevant documentation when working with this codebase.

**⚠️ MVP Context**: This is an active proof-of-concept for "vibe coding" AI agent workflows with no production users yet. Features may be partially implemented or under active development.

---

## Quick Navigation

### For AI Agents Working in This Codebase

**If you're looking for...**

- **Core principles & workflow** → Start with [.cursorrules](mdc:.cursorrules)
- **Agent API patterns** → [.cursor/rules/agents-api.mdc](mdc:.cursor/rules/agents-api.mdc)
- **Backend structure** → [.cursor/rules/backend-architecture.mdc](mdc:.cursor/rules/backend-architecture.mdc)
- **Frontend patterns** → [.cursor/rules/frontend-architecture.mdc](mdc:.cursor/rules/frontend-architecture.mdc)
- **Database schema** → [.cursor/rules/database-schema.mdc](mdc:.cursor/rules/database-schema.mdc)
- **Full agent docs** → [docs/architecture/modules/api/agents.md](mdc:docs/architecture/modules/api/agents.md)
- **UI/UX issues (Discover, ecosystem, settings)** → [docs/UI_UX_AUDIT.md](mdc:docs/UI_UX_AUDIT.md)
- **Discover/content 404s and route/link misalignments** → [docs/ROUTES_AND_LINKS_AUDIT.md](mdc:docs/ROUTES_AND_LINKS_AUDIT.md)
- **Ecosystem config: seeded vs discover vs settings vs MCP (matrix)** → [docs/ECOSYSTEM_CONFIG_SURFACE.md](mdc:docs/ECOSYSTEM_CONFIG_SURFACE.md)
- **Protocol stack (MCP, A2A, ADP, federation, external agents)** → [docs/architecture/PROTOCOL_STACK.md](mdc:docs/architecture/PROTOCOL_STACK.md)

---

## Documentation Hierarchy

### Tier 1: Always-Loaded Context (Quick Reference)

**Load these first - They're optimized for AI agent consumption**

| File | Lines | Purpose | When to Use |
|------|-------|---------|-------------|
| [.cursorrules](mdc:.cursorrules) | 209 | Core principles, workflow, non-negotiables | Every task - establishes ground rules |
| [.cursor/rules/agents-api.mdc](mdc:.cursor/rules/agents-api.mdc) | ~160 | Agent CRUD patterns, access control | Working with agent endpoints |
| [.cursor/rules/backend-architecture.mdc](mdc:.cursor/rules/backend-architecture.mdc) | ~83 | Backend file structure, data flow | Understanding backend organization |
| [.cursor/rules/frontend-architecture.mdc](mdc:.cursor/rules/frontend-architecture.mdc) | ~80 | React/TS patterns, component structure | Building/modifying UI |
| [.cursor/rules/database-schema.mdc](mdc:.cursor/rules/database-schema.mdc) | ~90 | Core tables, relationships | Database queries/migrations |
| [.cursor/rules/docker-commands.mdc](mdc:.cursor/rules/docker-commands.mdc) | ~70 | Docker operations | Running containers, debugging |

**Total always-loaded: ~692 lines (~9,000 tokens)**

---

### Tier 2: Contextual Reference (On-Demand)

**Search/load these when you need deep context**

#### Agent System
- [docs/architecture/modules/api/agents.md](mdc:docs/architecture/modules/api/agents.md) - Comprehensive agent API documentation with execution flow
- [docs/features/LANGGRAPH_IMPLEMENTATION.md](mdc:docs/features/LANGGRAPH_IMPLEMENTATION.md) - LangGraph runtime architecture
- [modules/api/agents.py](mdc:modules/api/agents.py) - Actual agent CRUD implementation
- [modules/conversations/graph_factory.py](mdc:modules/conversations/graph_factory.py) - LangGraph graph builder

#### Provider & Model System
- [modules/providers/factory.py](mdc:modules/providers/factory.py) - Dynamic LLM client creation
- [modules/providers/openai.py](mdc:modules/providers/openai.py) - OpenAI implementation
- [modules/providers/anthropic.py](mdc:modules/providers/anthropic.py) - Anthropic implementation
- [modules/seed_provider_system.py](mdc:modules/seed_provider_system.py) - Provider/model seeding

#### Tool System
- [config/tools/example_tool_registry.yaml](mdc:config/tools/example_tool_registry.yaml) - Tool definitions (YAML-based)
- [modules/tools/](mdc:modules/tools/) - Tool implementations
- **Status**: 🚧 Partially implemented - some tools hardcoded

#### Memory System
- [modules/conversations/memory_store.py](mdc:modules/conversations/memory_store.py) - Memory persistence
- [modules/tools/memory_tools.py](mdc:modules/tools/memory_tools.py) - Memory tool implementations
- **Status**: ✅ Complete - Vector DB + LangGraph checkpointing

#### Privacy & Visibility (Phase 1)
- [docs/ECOSYSTEM_CONFIG_SURFACE.md](mdc:docs/ECOSYSTEM_CONFIG_SURFACE.md) - **Where ecosystem settings appear** (seed, `/discover`, auth discover, privacy editor, MCP)
- [docs/architecture/privacy/](mdc:docs/architecture/privacy/) - Privacy/visibility system
- [modules/api/public.py](mdc:modules/api/public.py) - Public discovery endpoints
- [modules/api/privacy.py](mdc:modules/api/privacy.py) - Privacy settings API
- [modules/permissions/visibility.py](mdc:modules/permissions/visibility.py) - Permission checking
- **Status**: ✅ Backend complete, 🚧 UI partial

#### API Endpoints
- [modules/api/conversations.py](mdc:modules/api/conversations.py) - Chat/conversation API
- [modules/api/auth.py](mdc:modules/api/auth.py) - Authentication & JWT
- [modules/api/settings.py](mdc:modules/api/settings.py) - Configuration management
- [modules/api/analytics.py](mdc:modules/api/analytics.py) - Analytics & metrics

#### Protocol & Interoperability
- [docs/architecture/PROTOCOL_STACK.md](mdc:docs/architecture/PROTOCOL_STACK.md) - **Canonical** MCP, A2A, ADP, federation, External Tools API
- [docs/architecture/FEDERATION_IDENTITY_STANDARD.md](mdc:docs/architecture/FEDERATION_IDENTITY_STANDARD.md) - DID, VC, NodeInfo, Agent Cards
- [docs/architecture/MULTI_ENVIRONMENT_FEDERATION.md](mdc:docs/architecture/MULTI_ENVIRONMENT_FEDERATION.md) - Dev/staging/prod instance chains
- [modules/protocols/a2a/server.py](mdc:modules/protocols/a2a/server.py) - A2A gateway
- [modules/api/federation.py](mdc:modules/api/federation.py) - Federation API
- [modules/api/agent_discovery.py](mdc:modules/api/agent_discovery.py) - `/api/discovery` (ADP semantics)
- [modules/api/external_tools.py](mdc:modules/api/external_tools.py) - External Tools API
- [docs/features/AGENT_DISCOVERY_PROTOCOL.md](mdc:docs/features/AGENT_DISCOVERY_PROTOCOL.md) - ADP draft spec (not `/api/adp/v1` router)

#### Database
- [modules/models.py](mdc:modules/models.py) - SQLAlchemy ORM models
- [modules/database.py](mdc:modules/database.py) - Database connection
- [alembic/versions/](mdc:alembic/versions/) - Database migrations
- [docs/development/LAUNCH_RESET_SCHEMA_STRATEGY.md](mdc:docs/development/LAUNCH_RESET_SCHEMA_STRATEGY.md) - Installer-first launch/reset + schema ownership + squashing strategy

#### Frontend
- [frontend/src/pages/](mdc:frontend/src/pages/) - React pages
- [frontend/src/components/](mdc:frontend/src/components/) - React components
- [frontend/src/api.ts](mdc:frontend/src/api.ts) - API client
- [docs/UI_UX_AUDIT.md](mdc:docs/UI_UX_AUDIT.md) - Known UI/UX issues (contrast, layout, clarity) on discover, ecosystem profile, and ecosystem settings subpages
- [docs/architecture/INDEX_CONTROLS_DESIGN.md](mdc:docs/architecture/INDEX_CONTROLS_DESIGN.md) - **Proposed** unified sort/filter schema for discover indexes (datetime, cost/token, table headers)

---

## Search by Use Case

### "I need to..."

#### Add/Modify Agent Functionality
1. Start: [.cursor/rules/agents-api.mdc](mdc:.cursor/rules/agents-api.mdc) - Quick patterns
2. Deep dive: [docs/architecture/modules/api/agents.md](mdc:docs/architecture/modules/api/agents.md) - Full docs
3. Implementation: [modules/api/agents.py](mdc:modules/api/agents.py) - Code

#### Integrate a New LLM Provider
1. Pattern: [modules/providers/factory.py](mdc:modules/providers/factory.py) - Factory pattern
2. Example: [modules/providers/anthropic.py](mdc:modules/providers/anthropic.py) - Reference implementation
3. Seeding: [modules/seed_provider_system.py](mdc:modules/seed_provider_system.py) - How to register

#### Add a New Tool
1. Example: [config/tools/example_tool_registry.yaml](mdc:config/tools/example_tool_registry.yaml) - Tool schema
2. Implementation: [modules/tools/](mdc:modules/tools/) - Tool code
3. Registration: [modules/conversations/graph_factory.py](mdc:modules/conversations/graph_factory.py) - How tools are loaded
4. **Note**: 🚧 Tool registry partially implemented, some tools still hardcoded

#### Modify the Conversation Flow
1. Runtime: [docs/features/LANGGRAPH_IMPLEMENTATION.md](mdc:docs/features/LANGGRAPH_IMPLEMENTATION.md) - Architecture
2. Graph builder: [modules/conversations/graph_factory.py](mdc:modules/conversations/graph_factory.py) - Graph construction
3. Executor: [modules/conversations/graph_executor.py](mdc:modules/conversations/graph_executor.py) - Execution logic

#### Work with Memory/RAG
1. Memory store: [modules/conversations/memory_store.py](mdc:modules/conversations/memory_store.py) - Persistence
2. Memory tools: [modules/tools/memory_tools.py](mdc:modules/tools/memory_tools.py) - Tool implementations
3. Integration: [modules/conversations/graph_factory.py](mdc:modules/conversations/graph_factory.py) - memory_scope handling

#### Add Privacy/Visibility Features
1. Overview: [docs/architecture/privacy/PRIVACY_VISIBILITY_MATRIX.md](mdc:docs/architecture/privacy/PRIVACY_VISIBILITY_MATRIX.md)
2. Public API: [modules/api/public.py](mdc:modules/api/public.py) - Discovery endpoints
3. Permissions: [modules/permissions/visibility.py](mdc:modules/permissions/visibility.py) - Access checks
4. UI: [frontend/src/components/settings/PrivacyTab.tsx](mdc:frontend/src/components/settings/PrivacyTab.tsx) - Settings UI

#### Review or fix UI/UX (Discover & ecosystem)
1. Known issues: [docs/UI_UX_AUDIT.md](mdc:docs/UI_UX_AUDIT.md) - Contrast, layout, clarity
2. Design guidance: [AGENTS.md](mdc:AGENTS.md) - Mobile/desktop philosophy
3. Discover analysis: [docs/reports/DISCOVER_UI_ANALYSIS_2026_03.md](mdc:docs/reports/DISCOVER_UI_ANALYSIS_2026_03.md)
4. Index sort/filter roadmap: [docs/architecture/INDEX_CONTROLS_DESIGN.md](mdc:docs/architecture/INDEX_CONTROLS_DESIGN.md) - Datetime, cost/token, reusable controls (2026-06-17)

#### Debug a Chat Issue
1. Entry point: [modules/api/conversations.py](mdc:modules/api/conversations.py) - Chat endpoints
2. Execution: [modules/conversations/graph_executor.py](mdc:modules/conversations/graph_executor.py) - Graph runner
3. Troubleshooting: [docs/architecture/modules/api/agents.md](mdc:docs/architecture/modules/api/agents.md) - See "Troubleshooting" section

#### Wire external agents or federation
1. Start: [docs/architecture/PROTOCOL_STACK.md](mdc:docs/architecture/PROTOCOL_STACK.md) - Layer map and registration paths
2. A2A: [modules/protocols/a2a/server.py](mdc:modules/protocols/a2a/server.py)
3. Federation: [imports/packages/platform/ecosystems/admin/documents/architecture/FEDERATION_SYSTEM.md](mdc:imports/packages/platform/ecosystems/admin/documents/architecture/FEDERATION_SYSTEM.md)
4. Instance tiering: `imports/packages/platform/system/instance_config.yaml`

#### Modify the Database Schema
1. Quick ref: [.cursor/rules/database-schema.mdc](mdc:.cursor/rules/database-schema.mdc)
2. Models: [modules/models.py](mdc:modules/models.py)
3. Migrations: [docs/development/ALEMBIC_MIGRATION_GUIDE.md](mdc:docs/development/ALEMBIC_MIGRATION_GUIDE.md) — always use `--autogenerate`

#### Build/Modify UI Components
1. Patterns: [.cursor/rules/frontend-architecture.mdc](mdc:.cursor/rules/frontend-architecture.mdc)
2. Pages: [frontend/src/pages/](mdc:frontend/src/pages/)
3. Components: [frontend/src/components/](mdc:frontend/src/components/)
4. API client: [frontend/src/api.ts](mdc:frontend/src/api.ts)

---

## Key Technology Versions (2025)

**Training data is likely outdated! Use web search or Context7 for current docs.**

- Python: `>=3.11,<3.13`
- FastAPI: `^0.115.0` (Pydantic v2!)
- LangChain: `^0.3.27` (major restructuring)
- LangGraph: `^0.6.6` (new state management)
- LiteLLM: `^1.76.2`
- OpenAI: `^1.100.0`
- Anthropic: `^0.64.0`

**Breaking changes from older versions**:
- Pydantic v2: `regex=` → `pattern=`, `orm_mode` → `from_attributes`
- LangChain 0.3: Imports moved to separate packages
- LangGraph 0.6: New checkpointing APIs

See [docs/architecture/modules/api/agents.md](mdc:docs/architecture/modules/api/agents.md) for full version list.

---

## Implementation Status Legend

| Symbol | Meaning |
|--------|---------|
| ✅ | Complete and production-ready |
| 🚧 | Partially implemented or under development |
| ❌ | Planned but not started |
| 🔍 | Unknown status, needs investigation |

---

## Development Workflow

### Before Making Changes
1. Read [.cursorrules](mdc:.cursorrules) - Core principles
2. Check relevant quick reference file (`.cursor/rules/*.mdc`)
3. Search comprehensive docs if needed (`docs/architecture/`)
4. Examine actual code implementation

### During Development
1. Follow Docker-first approach (all commands via Docker)
2. Never hardcode models, providers, API keys
3. Use dynamic configuration from ecosystem settings
4. Implement proper error handling & logging (no emojis!)

### After Making Changes
1. Update [CHANGELOG.md](mdc:docs/project-management/version-control/CHANGELOG.md)
2. Track file changes (`+` new, `~` modified, `-` deleted)
3. Update version if significant (MAJOR.MINOR.PATCH)
4. Leave testing/builds for manual execution

---

## Finding Missing Information

### If Documentation Doesn't Exist Yet

**Use codebase_search**:
```
"How does X work?" where X is the feature you're investigating
```

**Use grep for exact code**:
```
grep for class names, function names, imports
```

**Use web search**:
```
For library/framework documentation (training data is outdated!)
```

**Use Context7**:
```
For up-to-date official documentation of LangChain, LangGraph, etc.
```

### Common Gaps (Known)

🚧 **Partially Documented**:
- Multi-agent conversation workflows
- MCP tool integration details
- Prompt budget optimization strategies
- Agent-to-agent communication patterns

❌ **Not Yet Documented**:
- Agent marketplace/sharing workflows (backend exists)
- Real-time monitoring dashboard architecture
- Agent collaboration graph patterns
- Performance tuning guidelines

If you discover gaps, consider contributing documentation!

---

## Related Roadmaps & Plans

- [docs/development/AGENTS_DOCUMENTATION_ROADMAP.md](mdc:docs/development/AGENTS_DOCUMENTATION_ROADMAP.md) - This documentation improvement plan (5 phases)
- [docs/architecture/privacy/IMPLEMENTATION_GUIDE.md](mdc:docs/architecture/privacy/IMPLEMENTATION_GUIDE.md) - Phase 1 privacy features (complete)
- [docs/features/LANGGRAPH_IMPLEMENTATION.md](mdc:docs/features/LANGGRAPH_IMPLEMENTATION.md) - LangGraph migration (complete)

---

## Emergency Reference

**If something breaks:**

1. **Agent not responding**: Check `config/api_keys.yaml` for ecosystem
2. **Docker issues**: See [.cursor/rules/docker-commands.mdc](mdc:.cursor/rules/docker-commands.mdc)
3. **Database errors**: Check Alembic migrations are applied
4. **Frontend build**: Run through Docker, never on host
5. **Import errors**: Pydantic v2 or LangChain 0.3 breaking changes likely

**Always check**: [.cursorrules](mdc:.cursorrules) for project-specific context and constraints.

---

*Last updated: 2025-10-17 (Phase 1 & 2 documentation optimization complete)*

