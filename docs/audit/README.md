# Platform Capability & Access Audit (2026-06-27)

A code-grounded, live-reconciled audit of the LaborForge **platform** (not tenants / The Liminal),
organized by **access paradigm** and **provider depth**. Built to inform the README rewrite and the
source-available launch readiness assessment.

## Read in this order

1. **[PLATFORM_COMPLETENESS_REPORT.md](PLATFORM_COMPLETENESS_REPORT.md)** — the synthesis. Verdict per
   access paradigm, the built-vs-proven gradient, provider depth, triaged findings, launch roadmap.
   *Start here.*
2. **[CAPABILITY_INVENTORY.md](CAPABILITY_INVENTORY.md)** — the List. 25 domains / 308 capabilities,
   each with maturity, proven-vs-built, and a code reference. Leads with the live "what fires vs idle" overlay.
3. **[ACCESS_CAPABILITY_MATRIX.md](ACCESS_CAPABILITY_MATRIX.md)** — the Matrix. Every capability ×
   `Public·view/act | User·view/act | Agent·read/act` (●/◐/○) + the gating condition.
4. **[PROVIDER_COVERAGE_MATRIX.md](PROVIDER_COVERAGE_MATRIX.md)** — provider depth. 16 pluggable
   families / 101 backends, graded Vapor→Proven, with three-way test provenance (Auto / Agent / Human).

## The headline

| Axis | Number |
|---|---|
| Capabilities / domains | 308 / 25 |
| Proven vs Built | 90 / 215 (~70% wired-but-unexercised) |
| Public view / act | 37 / 12 (deliberately thin anonymous surface) |
| Provider backends | 101 → **18 Proven, 18 Vapor**, **5 ever ran live**, ~2 human-verified |

**Throughline:** the autonomous agent work-spine is proven end-to-end; the human, social, external, and
multi-provider surfaces are built but idle. Breadth is real; depth is one tested path.

## Documentation hygiene

[`STALE_DOCS.md`](STALE_DOCS.md) records the stale-doc review from this audit (report §11): what was
deprecated, what's kept as dated history, and one audit **false positive** that was corrected
(`FEDERATION_POSTURE_ATTESTATION.md` is a current, shipped feature — not stale).

## Provenance & caveats

Generated against the **admin-only dev stack** (proves loops fire; not the launch substrate). `Proven`
means test-or-runtime evidence — see the provider matrix's Auto/Agent/Human split for the stricter cut.
Re-run against a seeded multi-tenant stack to validate the human-journey and multi-provider tiers. SBOM,
Ontology, LLM, and Media families skipped the adversarial pass (noted inline). Findings in the report's
§7 are triaged into confirmed / needs-verification / false-positive — not all flags are real.

*Regeneration scripts live in the session scratchpad; the intended end state is a programmatic
`/api/public/capabilities` census (Phase 4) that emits these tables from the live database.*
