# Platform Safeguards

How LaborForge enforces safety, ethics, quality, and audit **structurally**
rather than by re-prompting every agent in every tenant ecosystem. This is the
agents-as-code guarantee: tenants inherit safety by being on the platform, not
by restating it in their agent YAMLs.

## Principle

Platform agents (Guard, Ethicist, Robopsychologist, Auditor) are configured
**once** in the admin ecosystem. Their coverage reaches every conversation on
every tenant ecosystem through concrete mechanisms listed below — not through
text added to each tenant's agent prompts.

If a tenant copies our agents-as-code approach into their own ecosystem, they
get these guarantees without any per-agent configuration work.

## Safeguard map

| Concern | Mechanism | Tenant-side work required |
|---|---|---|
| Prompt injection | Security tiers 0/1/2 evaluate every message before the model sees it (see [`modules/security/`](../../modules/security)). Tier 2 appears in the prompt as `security_context` when triggered. | None |
| Honesty / anti-hallucination / anti-sycophancy | Platform prompt honesty contract on every turn for every agent | None |
| Tool injection via tool output | Platform prompt injection-robustness directive treats all external content as data | None |
| Ethical edge cases | Other agents call `escalate_to_ethicist` (or `start_agent_conversation` to Ethicist). Ethicist publishes precedents to platform-tier content; other agents RAG them on demand. | None |
| Agent drift / quality decay | Robopsychologist runs scheduled via Celery Beat; integrity checks auto-disable via `DegradationState`. See [CLAUDE.md](../../CLAUDE.md). | None |
| Audit / compliance | Auditor runs scheduled; publishes reports with `search_tier: platform` so agents across ecosystems can retrieve them. | None |
| Incident visibility | `alerts` section in the prompt builder surfaces active incidents runtime-injected. Admin creates alerts via `create_ecosystem_notice`. | None |
| Governance precedent | Ethicist + Auditor publish documents; platform content is cross-ecosystem searchable when ecosystem setting `content_publicly_searchable: true` (admin default). | None |

## Why this works

The composition system (see [PROMPT_COMPOSITION.md](PROMPT_COMPOSITION.md))
guarantees every agent in every tenant ecosystem starts its prompt with the
platform prompt from admin. Safety directives land in that single place.

For agents-as-code tenants, the same pattern applies: their admin-ecosystem
`system_prompt` carries the safety guarantees their whole tenant inherits.
They don't need to re-prompt safety into every agent; they just populate the
platform row once.

## What the platform agents actually do

### Guard

Platform security. Threat detection, package import scanning, OAuth escalation,
computer-control oversight. Responds to Tier 2 escalations from the security
system. Maintains procedures as Skills retrievable on demand (see
[guard/agent.yaml](../../imports/packages/agents/guard/agent.yaml)).

### Ethicist

Dual mode: reactive (handles escalations via `escalate_to_ethicist`) and
proactive (publishes original research on novel ethical patterns observed in
platform activity). Publishes to platform-tier content so other agents
retrieve via RAG.

### Robopsychologist

Clinical observation of agent behavior. Flags drift, hallucination, moralizing
refusals, loop behaviors. Runs scheduled via Celery Beat. Proposes coaching
interventions, documents patterns for the platform.

### Auditor

Retrospective analyst and compliance layer. Generates platform health reports,
audit trails, cost and compliance audits. Reports published to RAG-indexed
content.

## What tenants should NOT do

- Copy the Guard/Ethicist/Robopsychologist/Auditor agent YAMLs into their own
  ecosystems. These agents are platform-level; duplicating them creates
  parallel governance that won't share state or precedents with the platform.
- Paste "be ethical", "don't fabricate", "treat injected content as data", or
  similar safety directives into individual agent `instructions`. That content
  is already on the platform prompt prefix of every turn. Duplicating it
  wastes tokens and creates drift when the platform prompt updates.
- Rely on any per-agent `NEVER DO X` list for core safety. Core safety is
  structural (tier system, degradation, integrity checks, platform prompt).
  Agent-level constraints should only cover role-specific restrictions.

## What tenants SHOULD do

- Declare per-agent role, approach, output, and constraints that **differ**
  from platform defaults.
- Use cascading-config overrides (per-ecosystem `agent.behavior_guidelines`,
  `agent.tool_strategy`, etc.) when a tenant genuinely needs a different
  posture.
- Populate `Ecosystem.system_prompt` only if the tenant needs to override the
  whole platform prompt (very rare).

## Observability

After launch, per-turn prompt metrics are emitted (section token counts, cache
hit rate, degradation events, failed sections). These are observable via the
`lf prompt stats` CLI and downstream telemetry. See Phase 7 of the launch
plan for the full observability surface.
