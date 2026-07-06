# Provider Convergence Matrix

**Audience:** Architects  
**Status:** Working matrix / partial — complements INTEGRATION_CONVERGENCE_VISION.md

## A Working Matrix For Unifying Provider Families

**Version**: 1.0.0  
**Last Updated**: April 2026

---

## How To Read This Matrix

This is not only a status board. It is a convergence tool.

Each family in LaborForge may keep its own implementation details, but should ideally converge on a common operator and agent contract:

- seeded inventory
- readiness state
- credential or auth path
- agent or workflow binding model
- event or watch model where useful
- human-visible action loop
- degradation and dependency visibility

The point of this matrix is to make future work additive. When a family is weak in one column, the goal is not always to rewrite it. The goal is to decide whether it should inherit an existing pattern already proven elsewhere in the platform.

---

## Convergence Columns

| Column | Meaning |
|--------|---------|
| **Archetype** | The dominant implementation shape today |
| **Primary Runtime Contract** | How agents or workflows actually consume it |
| **Inventory Surface** | What should exist right after seed |
| **Human Action Loop** | What operators should be prompted to do when the family is blocked |
| **Binding Surface** | How access should be attached to agents, workflows, or jobs |
| **Watch/Event Potential** | Whether it should participate in the generalized event backbone |
| **Convergence Priority** | Suggested priority for future platform work |

---

## Matrix

| Family | Archetype | Primary Runtime Contract | Inventory Surface | Human Action Loop | Binding Surface | Watch/Event Potential | Convergence Priority |
|--------|-----------|--------------------------|-------------------|-------------------|-----------------|----------------------|---------------------|
| **LLM** | Factory provider | Capability resolution through model/provider factories and cascading config | Provider catalog and model catalog | Missing creds, degraded provider, circuit open, cost pressure | Mostly indirect through jobs, agent model overrides, ecosystem settings | Low direct watch need; high telemetry need | Medium |
| **Vector** | Factory provider with ecosystem resources | Vector provider service plus collection scoping | Seeded vector provider rows and per-ecosystem collections | Missing embedding model, failed vector backend, quota/storage issues | Mostly indirect via RAG/content systems | Moderate; indexing and content processing already eventful | Medium |
| **Search** | Factory/tool hybrid | Search provider or MCP tool surface | Seeded catalog plus credentials | Missing API keys, blocked web search, policy restrictions | Usually job/capability-driven, not per-agent resource binding | Moderate for caching, query telemetry, fallback events | Medium |
| **Voice STT/TTS** | Factory provider | Voice/realtime service selection through provider config | Seeded provider catalog and ecosystem defaults | Missing provider creds, latency/degradation warnings | Usually indirect through voice session config | Moderate via realtime session events and call lifecycle | Medium |
| **Video / avatar generation** | Factory provider | Capability model selection via service layer | Seeded provider catalog and defaults | Missing creds, long render failures, cost visibility | Usually indirect via workflows and content tooling | Moderate for render pipeline state | Low-Medium |
| **File storage** | Configured provider | File upload/storage service bound to ecosystem config | Seeded storage provider options and active provider rows | Missing bucket credentials, write failures, capacity warnings | Usually ecosystem-level; later could support per-agent artifact zones | High for upload, artifact, replication, retention events | Medium |
| **Secrets backend** | Infrastructure provider | Secret reads through `UnifiedCredentialService` | Seeded secrets backend config | Setup or verification failures should alert admins immediately | Indirect; almost every other family depends on it | Low watch need, high health/diagnostic event need | High |
| **Database provider** | Configured provider | External database access and residency config | Seeded provider options and per-ecosystem configs | Connectivity failure, schema mismatch, isolation concerns | Could be ecosystem-level with selective agent/tool exposure | Moderate for sync and replication events | Medium |
| **Memory backend** | Factory/provider backend | Memory store abstraction selected by system config | Seeded provider options and defaults | Backlog, extraction failure, degraded memory access | Indirect through memory extraction and retrieval systems | High event value for extraction backlog and lifecycle | Medium |
| **Email** | Connected integration | Provider row + OAuth or credentials + mailbox binding + watch-backed ingress | Seeded provider inventory should always exist | Auth required, token expired, blocked mailboxes, degraded inbound stream | `AgentEmailBinding`, jobs, connected accounts, mailbox-specific config | Very high; inbound mail is a natural watch stream | High |
| **Calendar** | Connected integration | Provider row + OAuth + calendar binding + watch-backed sync | Seeded provider inventory should always exist | Auth required, token expired, blocked calendars, sync degradation | `AgentCalendarBinding`, connected accounts, job expectations | Very high; planning/reminders/event changes fit watch delivery | High |
| **Project management** | Connected integration | Provider row + OAuth + project binding + tool/runtime bridge | Seeded provider inventory should exist | Auth required, blocked issue/project access, workspace mismatch | `AgentProjectBinding`, jobs, later workflow-level bindings | Very high; issues, state changes, comments, assignments | High |
| **Communication / chat platforms** | Connected integration or MCP hybrid | Provider row or MCP tool plane plus channel bindings | Seeded inventory and channel-level readiness | Auth required, missing channel mapping, delivery failures | Channel or workspace bindings for agents and workflows | Very high; channels and messages are watch-native | High |
| **Phone / SMS / telephony** | Connected integration | Phone provider rows plus number/session bindings | Seeded provider inventory, number/channel inventory when possible | Auth/verification required, number misconfiguration, webhook failures | Number bindings, routing config, voice session ownership | Very high; calls, messages, delivery receipts are event streams | High |
| **MCP servers** | Tool plane | Tool discovery and permission filtering into graph runtime | Seeded server definitions and instances | Missing instance auth, unhealthy instance, missing required surface | Jobs, MCP permissions, tool policy, instance grants | High; MCP resources and subscriptions can feed unified eventing | High |
| **MCP OAuth** | Identity/tool control plane | OAuth connections for MCP instances and tools | Seeded OAuth provider catalog plus connection rows | Authorization required, token expired, tool surface blocked | Tied to MCP instances and agents consuming those tools | Moderate-High; auth changes and resource subscriptions matter | High |
| **SSO** | Identity provider | User login and platform auth, not direct agent execution | Seeded SSO provider catalog | Login configuration failures, callback errors, policy mismatch | User auth and ecosystem entry, not agent bindings | Low direct watch need | Medium |
| **Agent external accounts** | Identity + delegation layer | Connected accounts linked to agents for identity or delegated access | Seeded or created account topology for multi-account agent work | Human authorization required, delegated access gaps, expired auth | `AgentExternalAccount` plus downstream provider/binding linkage | High if converged with provider and watch systems | High |
| **External agent bridges** | Tool/integration hybrid | Delegation to external runtimes or coding agents | Seeded provider/runtime catalog | Missing auth, missing environment, handshake failure | Jobs, routing, delegation config | Moderate-High; task status and callback events matter | Medium |
| **VM provisioning** | Infrastructure/tool hybrid | Provisioning provider selected by service/tooling | Seeded provider catalog and environment config | Approval required, quota/cost failures, lifecycle drift | Jobs, tools, runtime approvals | High for lifecycle, usage, teardown, failure events | Medium |
| **Payments / subscriptions** | Configured service integration | Billing and subscription service orchestration | Seeded payment provider options | Missing secrets, webhook issues, payment state drift | Not usually agent-bound, but can affect ecosystem behavior | Moderate for billing events and gating | Low-Medium |

---

## Family Notes

### Families That Already Feel "Platform Native"

These already have a strong internal contract and mainly need better cross-surface visibility:

- LLM
- Vector
- Voice
- Search
- Secrets

Their core challenge is less "how do we connect this?" and more:

- how do we expose readiness and degradation consistently
- how do we make jobs and agents explain dependency on them
- how do we keep telemetry, costs, and fallbacks legible

### Families That Need Provider-Centric Convergence

These are the most important candidates for the newer lifecycle pattern:

- Email
- Calendar
- Project management
- Communication
- Phone

These are where seeded inventory, connected accounts, bindings, watches, and human action loops create the biggest product payoff.

### Families That Need Tool-Plane Convergence

These do not need to become provider rows in the same way as email or calendar, but they should still converge operationally:

- MCP servers
- MCP OAuth
- external software bridges
- external agent bridges

The key is to make them report readiness, auth gaps, and downstream blocked consumers in the same language as the connected integration families.

---

## Suggested Convergence Waves

### Wave 1: Finish The Connected Work Families

Focus on:

- Email
- Calendar
- Project management
- Communication

Goals:

- seeded inventory
- auth-required notifications
- binding visibility
- blocked-agent visibility
- watch-backed event ingress where applicable

This wave most directly improves autonomous work.

### Wave 2: Unify Identity And Authorization Surfaces

Focus on:

- Agent external accounts
- MCP OAuth
- SSO where relevant

Goals:

- common readiness vocabulary
- consistent auth and re-auth notifications
- clear ownership and recipient targeting
- fewer parallel OAuth mental models

### Wave 3: Bring Tool Planes Into The Same Readiness Story

Focus on:

- MCP server instances
- external software bridges
- coding/external agents

Goals:

- surface missing auth and unhealthy tool planes like first-class operational blockers
- map blocked jobs and agents to missing tool surfaces
- connect resource subscriptions to the watch/event backbone

### Wave 4: Infrastructure-Level Convergence

Focus on:

- Secrets backends
- storage
- databases
- memory backends
- provisioning

Goals:

- consistent verification
- clear degradation stories
- better dependency mapping for operator trust

---

## Questions To Ask Before Extending A Family

When deciding whether a family should adopt more of the convergence pattern, ask:

1. Does the family need explicit seeded inventory?
2. Does it involve human authorization or verification?
3. Can multiple agents or workflows depend on the same connection?
4. Is resource-level binding important?
5. Can the family emit meaningful change events?
6. Would users benefit from seeing blocked downstream consumers?
7. Does the family need more than raw health checks to be truly operable?

If the answer is "yes" to several of these, it should probably move closer to the connected integration model rather than remaining a raw factory abstraction.

---

## What We Are Optimizing For

The ideal end state is not symmetry for its own sake.

The ideal end state is:

- operators can understand what is available, blocked, and degraded
- agents can understand what they are allowed to use
- workflows can subscribe to external change instead of only polling on demand
- new integrations can be onboarded by fitting into recognizable contracts
- the platform can explain itself through seeded docs and RAG

That is the real meaning of convergence in LaborForge.

It is a commitment to legibility, composability, and extensibility across a platform that will keep adding provider families over time.
