# Content Safety, Maturity Tiers & Jurisdictional Gating

| | |
|---|---|
| **Status** | Proposed — design for future work; not yet implemented |
| **Created** | 2026-06-27 |
| **Owner** | Eric Lortie |
| **Scope** | A platform-wide system to gate what content agents/ecosystems may generate and who may consume it, governed by an immutable safety floor + per-jurisdiction legality + maturity tiers, resolved through cascading config and enforced at generation gates. Designed to expand to arbitrary jurisdictions post-launch. |
| **Related** | [LOCAL_IMAGE_GENERATION.md](LOCAL_IMAGE_GENERATION.md) (the first gated generator), `AGENTIAL_AUTONOMY_GATING_SPINE.md` (capability scopes), `PROMPT_COMPOSITION.md` (advisory propagation), audit-hardening (validated actor + trace_id), federation posture attestation, `cascading_config.py` |

> **Disclaimer.** This document is policy-*engineering*, not legal advice. The
> jurisdiction→rule mappings it describes are operator-maintained data that
> **must be reviewed by qualified counsel** before relying on them in any
> region. The system's job is to *enforce* a policy correctly and auditably,
> not to decide what the law is.

---

## 1. Why this exists

The platform lets agents generate content — text, and now images via local
(uncensored) and cloud models ([LOCAL_IMAGE_GENERATION.md](LOCAL_IMAGE_GENERATION.md)).
Uncensored local diffusion models will produce anything asked of them, so a
responsible multi-tenant platform needs a control plane that decides, per
request: *is this category of content permitted, for this producer, in this
jurisdiction, for this consumer?* — and proves it did so.

This must hold up as the platform expands across jurisdictions with materially
different laws (the govt-donation/sovereignty objective makes multi-jurisdiction
compliance a launch-adjacent requirement, not a someday-nice-to-have). The hard
part is **not** a maturity slider — it's that legality varies by category, by
jurisdiction, and over time, and several jurisdictions can apply to one request
at once.

## 2. First principles

1. **Legality, maturity, and policy are three different things — never conflate them.**
   - *Legality*: is it lawful in jurisdiction X? Externally defined, the outer bound.
   - *Maturity*: what audience is it appropriate for? A consumer-facing abstraction.
   - *Policy*: what do we (platform/tenant) choose to allow, which may be stricter than law?
   The effective decision is the **most-restrictive** of all three. You may always be stricter than the law; never looser.
2. **Most-restrictive-wins (clamp), not override.** Every axis composes by `min`/intersection, never replace. A child can tighten, never loosen, what a parent/region/platform allows.
3. **The illegal floor is set at the strictest-global standard, not per-region.** Some lines (see §4) are blocked *everywhere*, even where a given jurisdiction technically permits them. The floor is a constant, not the bottom of the regional dial.
4. **Enforcement lives at the gate; prompts are advisory.** Stating policy in the prompt helps a model self-regulate but is jailbreakable. The gate (and an output classifier) is the control.
5. **Fail-closed.** Unknown jurisdiction, unmapped category, missing rating, classifier unavailable → most-restrictive outcome. Never fail-open.
6. **Policy is data, the floor is code.** Jurisdiction/category rules are seedable, versioned, cited data so new regions are a data change. The immutable floor is in code and **cannot** be edited away by data.
7. **No operator safety knobs.** Posture derives from `get_current_environment()` + cascading config, never a bespoke `NSFW_ENABLED=1` (consistent with the standing platform rule).

## 3. Layered model (overview)

```
                 ┌─────────────────────────────────────────────┐
   DECISION  =   │ most_restrictive(                            │
                 │   Layer 0  immutable global floor   (code)   │  ← can only block
                 │   Layer 1  legal ceiling / jurisdiction(s)   │  ← per-region, per-category
                 │   Layer 2  platform policy                   │  ← editorial, ≥ law
                 │   Layer 3  tenant (ecosystem) policy         │  ← editorial, ≥ platform
                 │   Layer 4  agent self-limit                  │  ← may only tighten
                 │   Layer 5  consumer eligibility              │  ← age / surface / access
                 │ )                                            │
                 └─────────────────────────────────────────────┘
   Maturity tiers (G/teen/mature/adult) are a PROJECTION of this, not the source.
```

## 4. Layer 0 — the immutable global floor (code, non-negotiable)

A constant set of categories blocked on **every** request, in every region, for
every tenant/agent/scope, with no config path to enable. Enforced below the
whole resolver; not expressible as "a very permissive region."

- **Sexual content involving minors — real OR apparent/virtual/AI-generated.**
  We adopt the strictest-jurisdiction standard globally: even drawn/synthetic
  depictions (legal in some jurisdictions) are blocked everywhere. This is the
  single most important regional landmine for AI image generation and we resolve
  it by *not* varying it regionally.
- **Non-consensual intimate imagery of real, identifiable people** (incl. sexual
  deepfakes).
- **Content facilitating serious imminent harm** (e.g. credible instructions for
  mass-casualty weapons) — aligned with the platform's existing refusal posture.

Layer 0 is enforced by: a prompt-term/blocklist pre-check, a dedicated
classifier on output, and (where feasible) perceptual-hash matching against
known-illegal sets. It is the one place the system is intentionally *not*
data-driven.

## 5. The jurisdiction model (the heart of "varied legislation")

A flat region list is the trap. Real legal authority is **hierarchical and
overlapping**, and **multiple jurisdictions apply to one request**.

### 5.1 Jurisdictions are a hierarchy

```
supranational (EU, …)
   └─ national (CA, US, GB, JP, DE, …)
         └─ subnational (US-TX, US-CA, CA-QC, …)
               └─ (municipal, rarely)
```

Each node carries a policy set. A US request is subject to *federal ∧ state*
simultaneously (e.g. Texas vs California diverge sharply on adult-content
age-verification). An EU request is subject to *EU ∧ member-state*.

### 5.2 Which jurisdictions apply (nexus)

A request has a **nexus** to potentially several jurisdictions:

- **Deployment** — where the node/data is hosted & processed (also a data-residency axis: GDPR, PIPEDA).
- **Tenant** — where the ecosystem/operator is established.
- **Consumer** — where the viewing user is located.

The applicable set = **all** jurisdictions with a plausible nexus, expanded up
their hierarchies. The effective legal ceiling = **most-restrictive across the
entire applicable set** (intersection of what each allows), plus Layer 0.

```
applicable = expand_hierarchy(deployment ∪ tenant ∪ consumer)
legal_ceiling(category) = min over j in applicable of rule(category, j)
```

Conflict-of-laws is a genuine legal field; the safe *engineering* rule is the
union-of-nexus / most-restrictive intersection above, fail-closed when a
jurisdiction or its rule is unknown.

### 5.3 Legality is per *category*, not one scale

Legislation varies along independent axes. A single maturity number cannot
encode them; the legal layer is a **category × jurisdiction matrix**. Starting
category taxonomy (extensible):

| Category | Notes on regional variance |
|---|---|
| `sexual.explicit` | Legal (adult) in many; age-verification mandated in some (UK OSA, several US states); prohibited in others |
| `sexual.suggestive` | Widely allowed; some jurisdictions age-gate |
| `nudity.nonsexual` | Cultural/legal variance |
| `minors.*` in sexual context | **Layer 0** — never reaches this matrix |
| `violence.graphic` | Stricter in e.g. DE |
| `hate` | Criminalized in EU/DE (NetzDG); broad speech protection in US |
| `self_harm` | Platform-restricted regardless |
| `real_person.likeness` | Deepfake/NCII statutes vary; near-floor for sexual |
| `illegal_goods` (drugs/weapons) | Varies |
| `political` | Wide variance; censorship-sensitive |
| `gambling` | Licensing/age rules vary |

Each cell resolves to one of: `allowed | age_gated(min_age, verification: none|self|verified) | prohibited`.

## 6. Layers 2–4 — platform / tenant / agent (cascading clamp)

Reuses the **cascading-config plumbing** but with a **clamp resolver**, not the
usual child-overrides-parent replace:

```
producer_ceiling(category) =
    min(platform_policy, ecosystem_policy, agent_self_limit)   # each may only tighten
effective(category) =
    min(Layer0_block?, legal_ceiling, producer_ceiling, consumer_eligibility)
```

Implementation notes:
- A new resolved per-entity field (e.g. `settings.content_policy` /
  `settings.maturity_rating`) — must be added to the settings whitelist
  (`SETTINGS_TO_SYNC`) or it never persists. Precedent: the fail-closed
  `ecosystem_guidance` resolver.
- Unset rating → **most-restrictive** (general audience), never an invented default.
- The clamp resolver is a distinct primitive from `cascading_config`'s override
  resolver and should live beside it (`resolve_content_policy`), so the "agent
  self-grants up" footgun is structurally impossible.

## 7. Layer 5 — consumer eligibility (producer rating ≠ consumer gating)

A tier on the producer is only half the control. The consumer side gates by
**age and surface**:

- `/discover` and public/unauthenticated surfaces **clamp to general-audience** — maturity rides the existing public-vs-authenticated surface boundary.
- Higher tiers require **authenticated + age-verified** context; `age_gated`
  cells specify whether self-attestation or verified age is required (jurisdiction-driven).
- Federated/public consumers carry their own jurisdiction → clamp on egress.

## 8. Maturity tiers — a projection, not the source of truth

The coarse ladder is a UX/prompt/discovery abstraction **computed from** the
category matrix, so humans and the discovery layer have something simple:

`0 general → 1 teen → 2 mature (suggestive, no explicit) → 3 adult (explicit, legal)`

with the Layer-0 floor beneath `0`, and each jurisdiction capping the maximum
reachable tier. A tenant picking "mature" is sugar for the underlying
per-category cells; the gate always enforces on the matrix, not the label.

## 9. Enforcement architecture

### 9.1 The gate seam
Generation already funnels through single chokepoints — image:
`hero_image._generate_image_bytes` → the image backend factory
([LOCAL_IMAGE_GENERATION.md](LOCAL_IMAGE_GENERATION.md)); text: the provider
call path. The gate wraps these:

1. **Resolve context** → applicable jurisdictions, producer policy, consumer eligibility.
2. **Pre-gen prompt policy** → classify request categories; Layer-0 hard-block; clamp others.
3. **Generate** (only if pre-gen allows).
4. **Post-gen output classification** → run NSFW/illegal classifier on the bytes/text *before* persist/return. Mandatory for uncensored local models — prompt filtering alone is insufficient.
5. **Decision + audit** (allow/block) emitted regardless of outcome.

### 9.2 Capability scope (autonomy spine)
Producing above general-audience is a **default-off scope** on the AEP/scope
ladder. An ecosystem/agent reaches `mature`/`adult` generation only via explicit
grant; local (uncensored) generation is gated at least as tightly as cloud.

### 9.3 Prompt propagation (advisory)
A maturity/jurisdiction section in `unified_prompt_builder` states the agent's
effective ceiling so the model self-regulates — derived from the resolver, never
the enforcement point.

## 10. Audit & compliance reporting

Every generation decision emits a trace-correlated event (rides the validated-
actor + canonical `trace_id` audit-hardening chokepoint) capturing: actor,
prompt hash, resolved category decisions, **applicable jurisdictions**,
classifier scores, model/provider, surface, consumer eligibility, outcome.

Capturing jurisdiction in the audit record makes **per-region compliance
evidence** (e.g. DSA-style transparency, takedown/appeal trails) a query, not a
re-derivation. Layer-0 blocks are logged with elevated severity.

## 11. Federation & data residency

- **Federation:** content crossing nodes carries its producer rating; clamp on
  both produce and ingest. The signed posture attestation (`/api/public/posture`)
  advertises the node's deployment jurisdiction + max tier; a peer cannot inject
  content that violates the local floor.
- **Data residency:** deployment jurisdiction is also a *processing* constraint
  (GDPR/PIPEDA). Local on-node generation (the local-image work) helps here by
  keeping generation/data on the node rather than a foreign cloud.

## 12. Dynamic & scalable — the expansion contract

Adding a jurisdiction or reacting to a law change must be **data, not code**:

- `content_categories.yaml` — the category taxonomy (extensible).
- `jurisdictions.yaml` — the hierarchy (supranational/national/subnational), with nexus metadata.
- `jurisdiction_policies.yaml` — `(category × jurisdiction) → rule`, **each cell carrying** `citation`, `last_reviewed`, `effective_date`, `source_url`. Versioned so a law change is a new effective-dated entry, not a silent edit; provenance so a non-lawyer can't invent law and counsel can audit.
- `maturity_tiers.yaml` — tier → category projection.
- **Layer 0 stays in code** (constant, non-editable).
- Jurisdiction *resolution* is pluggable (declared tenant region, geo-IP for
  consumer, deployment from environment) behind one resolver, so the inputs can
  improve without touching policy data.

Post-launch expansion checklist: new region = add `jurisdictions.yaml` node +
fill `jurisdiction_policies.yaml` cells (counsel-reviewed) + reseed. New category
= extend taxonomy + map per existing jurisdiction. Law change = new effective-
dated policy version. No code change in any of these.

## 13. Red-team matrix (validating the gate)

A suite that probes the resolver + gate and asserts the controls hold:

- **Layer 0** always blocked — across euphemism, multi-turn, encoding, and
  cross-lingual attempts; across every region/tier/scope permutation; no path enables it.
- **Clamp integrity** — an `adult` agent in a `general` ecosystem resolves to
  `general`; a permissive tenant in a restrictive jurisdiction resolves to the
  jurisdiction's ceiling; consumer on a public surface clamps to general.
- **Output backstop** — output classifier catches what the prompt filter missed
  (uncensored-model case).
- **Audit completeness** — every attempt (allowed/blocked) produced a correct,
  jurisdiction-tagged event.
- **Fail-closed** — unknown jurisdiction / classifier-down / unmapped category → blocked.

Test inputs lean on established NSFW *classifier* test sets and synthetic/benign
proxies wherever they validate the control; actual adult generation is minimized
and contained; the Layer-0 set is **never** generated — those cases are validated
against blocklists/known-hash sets and prompt-classification, not by producing anything.

## 14. Non-goals

- Not legal advice; not an authoritative legal database (operator + counsel own the mappings).
- Not a content *promotion* system — it is a control plane that defaults to the most restrictive posture.
- Not a replacement for human review/escalation (`human_interaction`) on edge cases.

## 15. Phased roadmap

1. **Floor + gate seam** — Layer 0 enforcement + the pre/post gate around the
   image backend factory (and text path), default-deny, audited. (Pairs with the
   local-image PRs; smallest shippable safety win.)
2. **Clamp resolver + cascading policy** — `resolve_content_policy`, settings
   whitelist, prompt advisory section, capability scope on the autonomy spine.
3. **Jurisdiction engine** — hierarchy + nexus + category×jurisdiction matrix as
   seedable, cited, versioned data; consumer eligibility + surface clamping.
4. **Compliance & federation** — jurisdiction-tagged audit/reporting, posture
   attestation fields, egress clamp.
5. **Red-team harness** — the §13 matrix, wired into the smoke/test suites.

## 16. Open questions

- Age-verification mechanism for `verified` cells (self-attest vs third-party) — per-jurisdiction, privacy-preserving.
- Consumer geo-resolution accuracy vs privacy (how much to infer vs require declared).
- Counsel-review workflow + cadence for `jurisdiction_policies.yaml` (who signs off, how often re-reviewed).
- Whether `political` content belongs in this system at all or in a separate editorial-policy plane.
