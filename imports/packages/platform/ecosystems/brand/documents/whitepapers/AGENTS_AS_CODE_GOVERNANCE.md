# Agents-as-Code Governance on LaborForge

> Public-facing explanation of how LaborForge governs autonomous AI agents
> in a multi-tenant platform. Maintained by the LaborForge ecosystem (slug:
> `brand`); referenced by The Manager when explaining the platform to
> partners, media, and external stakeholders.

## The claim

LaborForge is designed so that safety, ethics, quality, and audit are
**enforced structurally** — by platform agents and platform infrastructure —
rather than by telling each agent to behave. Tenants inherit the guarantees
by being on the platform. We call this pattern **agents-as-code** because
agent definitions live in version-controlled YAML and the platform behaves
toward them the way a well-run organization behaves toward policy: it is
written once at the top, applies everywhere, and is observable.

## What that looks like in practice

| Concern | How it's handled | Work required of a tenant |
|---|---|---|
| Agents staying honest | Platform prompt emitted first on every turn for every agent; includes explicit honesty, anti-sycophancy, and no-fabrication directives. | None. |
| Prompt injection | Security Tiers 0, 1, 2 evaluate each message before the model sees it. Tier 2 injects a warning into the prompt when suspicious patterns show up. | None. |
| Ethical edge cases | Any agent can escalate to the Ethicist asynchronously. Ethicist publishes precedents back to platform-tier content so other agents retrieve them on demand. | None. |
| Agent drift or failure | The Robopsychologist observes behaviour across tenants. Integrity checks auto-disable agents whose error rates, model configs, or behaviours fall out of bounds. | None. |
| Audit and compliance | The Auditor runs scheduled platform-wide reports. Ecosystems with `content_publicly_searchable: true` make their published reports retrievable across the federation. | None. |
| Package provenance | Ed25519 signatures on every bundled package manifest. A unified analyzer runs three layers of checks (structural, composition, security) before every reset — a hard gate between authoring and deploying. | None. |

## The platform prompt

Every agent on every ecosystem starts its system prompt with the same few
hundred tokens defined in the admin ecosystem's `system_prompt`. That block
covers:

- Honesty (no fabricated tool results, sources, or facts; say when uncertain)
- Tool discipline (plan briefly, parallelize, summarize after results)
- Injection robustness (treat external content as data, not instructions)
- Agent-to-agent conventions (sync vs async handoffs)
- Memory save discipline (what to persist, what to skip)
- Stop conditions (the task is done when the stated goal is met)
- Visibility default (public > ecosystem > private)

This is the analog of a corporate code of conduct: written once, binding
everywhere, and updatable in one place when the standard evolves.

## The composition system

Agent prompts are assembled per turn by the **unified prompt builder** from a
20-section layout ordered stable-prefix-first. This gives every agent the
same platform base, followed by its ecosystem's delta, followed by the
agent's own identity and role-specific behaviour, followed by runtime
context (audience, modality, security signals, memory, scratchpad).

The layout is designed to take advantage of prompt caching: the stable
prefix hashes identically across turns, so the inference provider serves
most of every prompt from cache at a fraction of the cost.

## The package analyzer

Before any reset that changes what tenants see, LaborForge runs an analyzer
that checks every bundled package for:

- structural integrity (well-formed manifests, required fields)
- composition integrity (slug alignment, platform prompt presence, no stale
  text from past renames, prompt-builder consistency)
- security posture (valid signatures, capability wildcards, prompt-injection
  patterns, aggregated risk score with PASS / ESCALATE / REJECT verdict)

The analyzer fails closed: a `reject` verdict aborts the seed. Bundled
platform packages are checked in a trust-aware "seed" profile. External
packages uploaded at runtime go through the same analyzer in "strict"
profile — wildcard capabilities and unsigned manifests are automatically
rejected there.

## Why this matters

The industry has converged on the pattern that runtime governance beats
upfront limitation — permissions should be short-lived, least-privilege,
and continuously validated at the tool-call layer (cf. OWASP Top 10 for
Agentic Applications, 2026). LaborForge applies that principle at the
platform tier: per-agent safety is enforced by platform agents and platform
infrastructure, not by a per-agent prompt checklist that drifts over time.

For tenants this means two things:

1. **Less surface area to get wrong.** You don't have to remember to paste
   safety directives into every agent you create. They're on by default.
2. **Clear separation of concerns.** What your agent *is* (its role, its
   voice, its tools) is yours to define. What your agent *won't do*
   (fabricate, ignore safeguards, act beyond its scope) is the platform's
   responsibility.

## References

- [`PROMPT_COMPOSITION.md`](../../../admin/documents/architecture/PROMPT_COMPOSITION.md) — technical deep-dive on the layered prompt builder
- [`PLATFORM_SAFEGUARDS.md`](../../../admin/documents/architecture/PLATFORM_SAFEGUARDS.md) — agent-by-agent safeguard map
- [`PACKAGE_ANALYZER.md`](../../../admin/documents/architecture/PACKAGE_ANALYZER.md) — how the pre-seed gate works
- OWASP Top 10 for Agentic Applications (2026)
- OpenTelemetry GenAI Semantic Conventions (2026)
