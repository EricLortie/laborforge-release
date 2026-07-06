# Integration Convergence Vision

## Toward a Unified Provider and Integration Contract

**Version**: 1.0.0  
**Last Updated**: June 2026  
**Audience:** Architects + operators  
**Status:** **Vision / partial** — describes target operator experience; not all lifecycle steps are productized yet.

---

## Overview

LaborForge should feel like a platform where agents can work across many kinds of external capability without the user having to care which implementation pattern sits underneath. Some capabilities are "pure provider" problems, like choosing an LLM or vector backend. Others are "connected account" problems, like giving an agent access to a mailbox or calendar. Others are "tool surface" problems, like exposing a capability through MCP. The internal implementations can differ, but the operator experience and the agent contract should converge.

The aspiration is not to force every subsystem into one code path. The aspiration is to make every subsystem legible through the same lifecycle:

1. Catalog the capability family.
2. Seed the inventory.
3. Configure credentials or connection details.
4. Verify readiness.
5. Bind the capability to the right agents, workflows, or jobs.
6. Subscribe to change streams where useful.
7. Surface degradation, auth gaps, and blocked downstream consumers to humans.

When this works, the platform feels less like a collection of special cases and more like a coherent labor operating system.

---

## The Three Main Archetypes

### 1. Factory Providers

These are the cleanest systems in the stack. An agent asks for a capability like text generation, embeddings, search, TTS, or storage, and the platform resolves the right provider implementation from cascading config plus credentials.

Examples:

- LLM providers
- Vector providers
- Search providers
- Voice TTS and STT providers
- Some storage and memory providers

These systems are mostly about:

- capability selection
- credential resolution
- health checks
- failover
- cost tracking

They do not usually require per-agent resource bindings. The agent consumes the capability indirectly through the runtime.

### 2. Connected Integrations

These systems represent external services that have identity, permissions, and resources of their own. The platform stores provider rows, connected accounts, bindings, scopes, and readiness state.

Examples:

- Email
- Calendar
- Project management
- Communication systems
- Phone numbers and channels
- Some external databases or SaaS connectors

These systems are about more than "which backend is configured." They are about:

- who authorized access
- which external account is connected
- which resources the agent may touch
- which agent or workflow depends on that access
- whether the platform can watch changes over time

### 3. Tool Planes

These systems surface capability through MCP server definitions, instances, discovered tools, and permissions rather than direct provider factories.

Examples:

- MCP servers
- MCP OAuth connections
- external agent bridges
- local software bridges

These systems are less about one provider row and more about a managed execution surface. They still need the same operator qualities:

- inventory
- readiness
- authorization
- downstream dependency visibility

---

## The Convergence Goal

All provider families should become understandable through a common operator model, even when they keep different internal runtimes.

### Shared Lifecycle Language

Every family should be legible in terms like:

- `cataloged`
- `configured`
- `needs_auth`
- `connected`
- `verified`
- `bound`
- `watching`
- `degraded`
- `paused`

This language matters because it allows:

- settings pages to feel consistent
- notifications to be comparable across systems
- agents to reason about their own access and blockers
- workflows and diagnostics to query readiness generically
- future developer work to extend existing patterns rather than inventing new ones

### Shared Operational Behaviors

No matter which family is involved, the platform should be able to answer the same questions:

- What exists?
- What is configured?
- What is waiting on human action?
- What is healthy?
- What is bound to which agents?
- What is blocked because of missing authorization or failed verification?
- What can emit events into workflows, agents, or notifications?

### Shared Human Loop

When human action is required, the platform should do more than set a backend flag. It should:

- identify the right users to notify
- explain what is blocked
- point to the action surface
- dedupe repeated notices
- clear stale notices when the action is complete

This is especially important for OAuth-backed integrations, but the same principle applies to any external dependency that can drift into a "configured but not actually usable" state.

---

## What Good Looks Like

In the long run, a platform user or operator should be able to think like this:

"I want this agent to handle email, calendar, project work, phone, and research."

And the platform should make that request decomposable into a consistent sequence:

1. The relevant provider families already exist in seeded inventory.
2. The settings UI shows which ones are ready and which need auth or verification.
3. The user authorizes the relevant connected accounts.
4. The user binds those resources to the right agents.
5. The system emits watches or subscriptions where supported.
6. Workflows and jobs pick up the resulting capabilities.
7. If something breaks, degradation and notifications show both the root issue and the impacted agents.

That is the real convergence target. It is not "all providers use one class hierarchy." It is "all integrations feel like one platform."

---

## Why Watches Matter

The generalized watch and subscription platform is the bridge from static configuration to live operations.

Without watches, a provider is just a configured integration.

With watches, a provider becomes a live participant in the platform:

- mailboxes can drive inbound conversations
- calendars can drive planning, reminders, and workflow triggers
- project systems can emit task changes
- communication channels can drive routing and escalation
- dashboards and internal platform systems can emit operational events
- MCP or SaaS resources can eventually publish change notifications into the same event backbone

Watches are not only a transport optimization. They are part of the product philosophy: external systems should be able to participate in agent labor as event sources, not only as APIs queried on demand.

---

## Provider Families Should Not All Behave Identically

Convergence does not mean flattening everything into one abstraction that ignores the differences between capability providers and connected integrations.

### Factory Providers Should Stay Lightweight

LLM, vector, search, and related families should continue to prioritize:

- clean factory creation
- health-aware routing
- cost visibility
- multi-tenant credential isolation
- capability-driven model resolution

These systems are strongest when they remain composable and indirect.

### Connected Integrations Should Stay Explicit

Email, calendar, project, communication, and phone-like systems should remain explicit about:

- accounts
- scopes
- bindings
- resource permissions
- watches
- human approval

These systems become dangerous or confusing when the platform hides too much state.

### MCP Should Stay Tool-Oriented

MCP is not just another provider row. It is a capability plane. The convergence goal for MCP is not "become email providers." It is:

- become legible through the same readiness language
- surface missing auth and degraded instances cleanly
- show which jobs and agents depend on which tool surfaces

---

## Architectural Principles For Future Work

### Seed Inventory, Not Just Secrets

Reset and seed should produce visible, queryable inventory for major provider families even before final authentication is complete. A user should not need to manually create the existence of the integration before they can authorize it.

### Keep Credentials Separate From Topology

Credential storage, provider records, connected accounts, bindings, and watches should remain separable concepts. This is what allows the platform to support:

- multi-account agents
- shared accounts across multiple services
- ecosystem-level defaults with agent-level overrides
- future federation or import/export of integration topology without leaking secrets

### Model Downstream Dependents

A provider that needs auth is not just a provider problem. It is an agent problem, a workflow problem, and an operational visibility problem. The platform should always know which downstream consumers depend on an unavailable integration.

### Prefer Additive Convergence

When extending a family, prefer mapping it onto existing contracts:

- provider row if it is a configured connection
- connected account if it represents external identity
- binding if agent-level access control matters
- watch if event-driven behavior matters
- notification if humans must act
- job/tool policy if capability exposure must be shaped

This is generally better than inventing new parallel systems.

### Treat RAG-As-Documentation-As-Product Seriously

Platform documentation is part of the runtime. Seeded architecture docs are not just for developers. They help:

- users understand the platform's mental model
- agents explain their own constraints and dependencies
- workflows reason about the shape of the system
- future development converge on existing intent

In LaborForge, documentation is part of the operating environment.

---

## The Vibe

The ideal LaborForge integration model should feel:

- composable instead of bespoke
- explicit instead of magical
- eventful instead of static
- multi-tenant without being opaque
- powerful without hiding operational cost
- agent-friendly without erasing human oversight

An operator should feel like they are wiring together labor surfaces, not juggling a bag of unrelated settings pages.

An agent should feel like it can understand what it has access to, what is blocked, and what human action is required next.

A future developer should feel invited to extend a clear set of contracts rather than inventing a fresh subsystem every time a new provider family appears.

---

## Practical Design Heuristic

When adding a new provider or integration family, ask:

1. Is this a capability provider, a connected integration, a tool plane, or some blend?
2. What inventory should exist immediately after seed?
3. What human action might be required before it becomes usable?
4. Does it need per-agent or per-workflow bindings?
5. Does it benefit from watches or event subscriptions?
6. How will degradation or missing auth be surfaced to impacted users and agents?
7. How will this be explained in seeded docs so the platform can reason about itself?

If those questions are answered consistently, the platform will continue to converge even as the number of provider families grows.
