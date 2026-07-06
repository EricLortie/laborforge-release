# Package Analyzer (Pre-Seed Launch Gate)

> `modules/import_package/analyzer.py` is the canonical entrypoint.
> Invocations: `lf analyze`, `analyze_package_imports` (admin MCP),
> `POST /api/admin/packages/analyze` (superuser HTTP), `reset` step 6d.

## What it does

Three layers of validation over the entire bundled package tree
(`imports/packages/**`):

1. **Structural** — every `*PackageReader.validate()` runs against raw
   YAML/JSON. Catches missing required fields, malformed configs, broken
   references to bundled documents/skills/files.
2. **Composition** — slug alignment (`ecosystem.agent_packages` ↔
   `manifest.target_ecosystem`), platform_prompt presence on admin,
   stale-rebrand detection (`"The Lofts"` / `"laborforge ecosystem"`),
   `UnifiedPromptBuilder.ASSEMBLY_ORDER` drift.
3. **Security** — Ed25519 signature verification, capability wildcards,
   prompt-injection patterns, aggregated risk score with PASS/ESCALATE/REJECT
   verdict (thresholds from `modules/import_package/security.py`).

## Profiles

- **seed** (default) — bundled platform packages are trusted code. Security
  findings are informational; only structural + composition errors block.
- **strict** — untrusted external uploads. All security findings promote to
  blocking errors. Unsigned manifests reject.

## Verdicts

- **pass** — safe to seed.
- **escalate** — warnings or risk in the ESCALATE band (20-64); review.
- **reject** — hard errors or risk ≥ AUTO_REJECT (65); must fix before seed.

## Integration points

| Surface | How it fires |
|---|---|
| CLI | `lf analyze [--profile=seed\|strict] [--fail-on=reject\|escalate\|any]` |
| Reset gate | `lf reset` step 6d. Halts on `verdict=reject` before seeding starts. |
| HTTP | `GET /api/admin/packages/analyze` (superuser). Use for UI dashboards. |
| MCP | `analyze_package_imports` on admin server. Used by Guard on check-ins. |
| CI | Run in GitHub Actions on any PR touching `imports/packages/**`. |

## Guard's role

Guard owns ongoing monitoring. During scheduled check-ins it calls
`get_package_analysis_summary` and:
- On `pass` — no action.
- On `escalate` — file an audit note for Auditor to review.
- On `reject` — create an `ecosystem_notice` at warning severity and alert
  platform admins via `contact_human`.

This closes the agents-as-code loop: package health becomes a living platform
capability, not just a dev-time script.

## Why the seed profile is permissive

Bundled platform packages ship with the release — they are trusted code
maintained by the platform team. Agents like Admin, Guard, and Orchestrator
use wildcard capabilities (`admin.*`, `workflow.*`) on purpose. Their
instructions are longer than the external-upload limit for valid reasons.
The seed profile reports these findings so operators see them, but does not
halt the reset over them.

External uploads (packages dropped into the platform at runtime via the
import UI or MCP tool) are treated under strict profile. Wildcards reject,
unsigned rejects, oversized instructions reject.

## Running ad-hoc

```bash
lf analyze                          # human-readable summary, verdict via exit code
lf analyze --json > report.json     # full per-package report
lf analyze --profile=strict         # simulate an external-upload scan
```

The exit code is 0 on pass, 2 on `--fail-on` breach, 1 on analyzer crash.
CI and automation should check exit code directly.
