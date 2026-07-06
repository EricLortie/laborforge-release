# LaborForge Documentation Index

**Last updated**: 2026-06-17

Use this index to find the right doc. **Prefer live MCP tools** (`get_platform_stats`, `get_platform_health`) for counts and health — not static numbers in older docs.

---

## Start here

| If you need… | Read |
|--------------|------|
| What the platform *is* (nouns + verbs) | [AUTONOMOUS_AI_ECOSYSTEM_MAP.md](architecture/AUTONOMOUS_AI_ECOSYSTEM_MAP.md) |
| What it can *do* (capabilities) | [PLATFORM_CAPABILITIES_AUDIT.md](architecture/PLATFORM_CAPABILITIES_AUDIT.md) |
| Protocols (MCP, A2A, ADP, federation) | [PROTOCOL_STACK.md](architecture/PROTOCOL_STACK.md) |
| Why systems exist (concepts) | [CORE_SYSTEMS_GUIDE.md](architecture/CORE_SYSTEMS_GUIDE.md) |
| Live state (don't guess) | [ACCESSING_PLATFORM_INFO.md](documentation/ACCESSING_PLATFORM_INFO.md) |
| Install / reset / profiles | [INSTALLATION_AND_DEPLOYMENT.md](documentation/INSTALLATION_AND_DEPLOYMENT.md), [RESET_PROFILES.md](documentation/RESET_PROFILES.md) |
| Admin Agent role | [admin_agent_guide.md](documentation/admin_agent_guide.md) |
| First incident triage | [FIRST_5_MINUTES_RUNBOOK.md](documentation/FIRST_5_MINUTES_RUNBOOK.md) |

---

## By role

### Operators (humans)

| Topic | Doc |
|-------|-----|
| Install & deploy | `documentation/INSTALLATION_AND_DEPLOYMENT.md`, `LOCAL_INSTALLATION_GUIDE.md` |
| CLI | `documentation/CLI_CAPABILITIES.md` |
| Troubleshooting | `documentation/TROUBLESHOOTING_GUIDE.md` |
| Instance dev vs prod | `architecture/INSTANCE_CONTEXT.md` |
| Federation & trust | `architecture/FEDERATION_SYSTEM.md` |
| OAuth / calendars / email | `architecture/EXTERNAL_INTEGRATIONS.md` |
| Launch autonomy cadence | `documentation/LAUNCH_AUTONOMY_CADENCE.md` |
| Demo tenant RAG policy | `documentation/DEMO_TENANT_CONTENT.md` |
| Reset gate | `documentation/RESET_GATE_AND_VERDICTS.md` |

### Admin Agent (autonomous ops)

| Topic | Doc |
|-------|-----|
| Diagnostic flow | `documentation/admin_agent_guide.md` |
| Degradation & recovery | `architecture/DEGRADATION_AND_RECOVERY.md` |
| Error patterns | `architecture/ERROR_PATTERNS.md` |
| MCP servers | `architecture/MCP_SERVER_INTEGRATION.md` |
| Jobs & assignments | `documentation/JOBS_GUIDE.md`, `architecture/JOB_ASSIGNMENT_SYSTEM.md` |
| Prompt assembly | `architecture/PROMPT_COMPOSITION.md`, `PROMPT_SYSTEM_ARCHITECTURE.md` |
| Agent heartbeat | `documentation/AGENT_HEARTBEAT_AND_ACTION_AWARENESS.md` |
| Instincts (reflex agents) | `architecture/INSTINCTS.md` |
| Authoring skills & plugins (agent-operated) | `architecture/AGENT_DRIVEN_SKILL_PLUGIN_MANAGEMENT.md` |
| Custom fields & content types (typed metadata on entities) | `architecture/CUSTOM_FIELDS.md` |

### Extending the platform

| Topic | Doc |
|-------|-----|
| Packages (agents, jobs, MCP) | `architecture/IMPORT_PACKAGE_SYSTEM.md` |
| Full extension guide | `documentation/PLATFORM_EXTENSION_GUIDE.md` |
| Providers | `architecture/PROVIDER_SYSTEM.md` |
| Skills | `architecture/SKILLS_SYSTEM.md` |
| Workflows | `documentation/WORKFLOWS_AND_AUTOMATION.md` |

---

### Extending the platform

| Topic | Doc |
|-------|-----|
| Extension hub | `documentation/PLATFORM_EXTENSION_GUIDE.md` |
| Providers | `documentation/extension/EXTENDING_PROVIDERS.md` |
| MCP servers | `documentation/extension/EXTENDING_MCP_SERVERS.md` |
| Workflows | `documentation/extension/EXTENDING_WORKFLOWS.md` |
| Agents & tools | `documentation/extension/EXTENDING_AGENTS_AND_TOOLS.md` |
| Data & seeding | `documentation/extension/EXTENDING_DATA_AND_SEEDING.md` |
| Cascading config | `documentation/extension/EXTENDING_CASCADING_CONFIG.md` |
| Packages | `architecture/IMPORT_PACKAGE_SYSTEM.md` |

---

## Path conventions (seed layout)

| What | Correct path |
|------|----------------|
| Ecosystem YAML | `imports/packages/platform/ecosystems/{slug}/` |
| System config | `imports/packages/platform/system/` |
| Agent/job/MCP packages | `imports/packages/agents/`, `jobs/`, `mcp_servers/` |
| Instance identity | `imports/packages/platform/system/instance_config.yaml` |
| Canonical protocol doc (repo) | `docs/architecture/PROTOCOL_STACK.md` |

Older docs may still say `imports/ecosystems/` or `imports/system/` — those paths are **obsolete**.

---

## Related ecosystems (platform registers)

| Ecosystem | Purpose | Key docs |
|-----------|---------|----------|
| **admin** | Governance, ops | `DOCUMENTATION_INDEX.md` |
| **brand** | Public narrative | `brand/documents/DOCUMENTATION_INDEX.md` |
| **social** | The Lofts, commons | `social/documents/documentation/` |

Other seed tenants are **capability demos** — see `documentation/DEMO_TENANT_CONTENT.md`.

---

## Document freshness

| Status | Meaning |
|--------|---------|
| **2026-06 launch pass** | PROTOCOL_STACK, indexes, extension split, demo tiering, honesty cross-refs |
| **Audience/Status headers** | All core admin reference docs (June 2026 batch) |
| **Roadmap / vision** | ENTITY_IMPORT_INSTALL_ROADMAP, INTEGRATION_CONVERGENCE_VISION, INFRASTRUCTURE_PROVIDER_CONVERGENCE_NOTES — partial future |
| **Demo tenant content** | hipster-energy — `search_tier: ecosystem`; see `documentation/DEMO_TENANT_CONTENT.md` |

When docs conflict, trust: **code** → **PROTOCOL_STACK.md** → **this index** → older prose.
