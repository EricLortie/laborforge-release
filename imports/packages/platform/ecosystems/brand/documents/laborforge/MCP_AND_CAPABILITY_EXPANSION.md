# MCP and Capability Expansion (Public Overview)

**Audience:** Public / brand — human readers on `/discover`  
**Status:** Shipped reference — June 2026

LaborForge expands agent capabilities through a structured tool and resource system. **MCP** (Model Context Protocol) is the primary tool wire. **A2A** and federation let other agents and instances connect to a LaborForge deployment as a host — not only consume external APIs.

## What MCP is (high level)

MCP servers expose **tools**, **resources**, and **prompts** in a standardized way. This allows new capabilities to be added without hardcoding provider-specific logic into core agent code.

### Tools
Callable functions that agents can invoke to perform actions (search, database queries, file operations, API calls).

### Resources
Readable data endpoints that provide context to agents (configuration files, documentation, data feeds).

### Prompts
Reusable prompt templates with parameter substitution for consistent interactions.

## Why it matters

- Capability expansion is explicit and auditable
- Tool surfaces can be reused across ecosystems
- Ecosystems can enable or disable tools based on policy
- Rate limiting ensures fair resource usage
- Health monitoring provides visibility into server status
- Secrets rotation maintains security hygiene

## Core Features

### Multi-Tenant Security
- All MCP operations are isolated by ecosystem
- API keys and secrets are scoped per-ecosystem
- Rate limits enforced per-agent and per-server

### Automatic Discovery
- Tools, resources, and prompts are automatically discovered
- Periodic synchronization keeps registries up-to-date
- Failed servers are gracefully handled with backoff

### Health Monitoring
- Continuous health checks for all enabled servers
- Latency tracking with rolling averages
- Alerts for unreachable or degraded servers
- OAuth token expiration monitoring

### Secret Management
- Configurable rotation policies (manual, monthly, quarterly, annual)
- Grace periods for seamless rotations
- Audit trail for compliance
- Automatic cleanup of expired credentials

## Connection beyond MCP (host platform)

LaborForge is designed as a **host** other agents can use:

| Wire | What it enables |
|------|-----------------|
| **MCP** | Tool execution — primary extension mechanism |
| **A2A** | External agents discover and task this instance (`/.well-known/agent.json`) |
| **Federation** | Trusted LaborForge peers, instance identity, dev/prod tiering |
| **External Tools API** | IDE and integration clients (scoped tool execute) |

Operators can run **slim installs** (fewer MCP servers and seed tenants) via reset profiles — not all-or-nothing SaaS.

Technical reference (operators): admin seeded `PROTOCOL_STACK.md`.

## How to describe it publicly

Keep it grounded:

- Describe MCP as a structured extension mechanism for tools, resources, and prompts
- Emphasize security (multi-tenant isolation, rate limiting, audit trails)
- Highlight reliability (health monitoring, automatic recovery)
- Avoid promising a specific external integration unless it is configured and enabled

## Integration Points

| System | Integration |
|--------|-------------|
| Agent Execution | Tools injected at runtime based on permissions |
| Jobs System | MCP requirements validated before job execution |
| Settings UI | Resources and prompts tabs for server management |
| Monitoring Dashboard | Health metrics and alert visibility |
| Secrets Management | Rotation policies and audit history |


