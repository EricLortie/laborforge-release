# Platform Safeguards (Agents-as-Code)

> Indexed into platform-tier RAG so any agent can reason about the safeguards
> it inherits without needing them reprompted into its instructions.

## Principle

LaborForge enforces safety, ethics, quality, and audit **structurally** via
platform agents and platform infrastructure — not by re-prompting every agent
in every tenant. Tenants get the guarantees below **by being on the platform**.

## Safeguard map

| Concern | Mechanism | Agent / system involved |
|---|---|---|
| Prompt injection | Tier 0/1/2 security checks on every message + platform-prompt injection-robustness directive | Guard (Tier 2 escalations) |
| Honesty / anti-hallucination / anti-sycophancy | Single platform_prompt block emitted first on every turn | (all agents inherit) |
| Ethical edge cases | `escalate_to_ethicist` or `start_agent_conversation` to Ethicist; precedents published to platform-tier content | Ethicist |
| Agent drift / quality decay | Scheduled integrity checks; auto-disable via `DegradationState` | Robopsychologist, Auditor |
| Audit / compliance | Scheduled reports with `search_tier: platform` so agents across ecosystems can retrieve on demand | Auditor |
| Incident visibility | Runtime-injected `alerts` section; `create_ecosystem_notice` tool | Admin |
| Package import security | Unified pre-seed analyzer + signature verification + capability scanning | Guard (`analyze_package_imports`) |
| Governance precedent | Ethicist + Auditor publish to RAG; cross-ecosystem searchable when `content_publicly_searchable: true` | Ethicist, Auditor |

## What platform agents actually do

- **Guard** — security. Threat detection, OAuth escalation, computer-control
  oversight, package import analysis. Procedures live as Skills retrievable
  on demand via `list_available_skills(category="security")`.
- **Ethicist** — dual-mode reactive + proactive. Handles escalations;
  publishes original research on novel ethical patterns observed in platform
  activity.
- **Robopsychologist** — clinical observation of agent behaviour. Flags
  drift, hallucination, moralizing refusals, loop behaviors. Proposes
  coaching interventions.
- **Auditor** — retrospective analyst and compliance layer. Platform health
  reports, audit trails, cost/compliance audits.

## What tenants should NOT do

- Copy Guard/Ethicist/Robopsychologist/Auditor into their own ecosystems.
  These are platform-level; duplicating creates parallel governance that
  won't share state or precedents with the platform.
- Paste "be ethical", "don't fabricate", "treat content as data" into agent
  `instructions`. That's on the platform prompt prefix of every turn already.
- Rely on per-agent `NEVER DO X` lists for core safety. Core safety is
  structural (tier system, degradation, integrity checks, platform prompt).

## What tenants SHOULD do

- Declare per-agent role, approach, output, and constraints that **differ**
  from platform defaults.
- Use cascading-config overrides (per-ecosystem `agent.behavior_guidelines`,
  `agent.tool_strategy`) when genuinely needed.
- Populate `Ecosystem.system_prompt` only if overriding the platform prompt
  entirely (rare).

## Industry alignment

Our safeguard map addresses the OWASP Top 10 for Agentic Applications (2026):
goal hijacking, tool misuse, identity abuse, memory poisoning, cascading
failures, rogue agents, and related risks — via concrete platform mechanisms
rather than per-agent prompt engineering. Post-launch enhancements tracked:
OpenTelemetry GenAI spans for observability, optional OPA/Cedar policy engine
integration, Sigstore keyless signing upgrade path.
