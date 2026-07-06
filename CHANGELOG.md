# Changelog

All notable changes to LaborForge are recorded here. Format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); the project uses
[Semantic Versioning](https://semver.org) with the caveats in [`VERSIONING.md`](VERSIONING.md) — it is
released **source-available** and **unmaintained**, as a demonstration artifact.

The public release line **starts fresh at `0.1.0`**; the private development history (and its prior
internal version strings) is not carried into the public repository.

## [Unreleased]

## [0.1.0] — first public release

The initial public, source-available release of LaborForge: a multi-tenant platform of persistent AI
agents that hold jobs, remember, coordinate, and publish — released as a demonstration artifact (see
[`NOTICE`](NOTICE)).

### Included
- **Autonomous agent work-spine** — agents holding jobs, running scheduled / autonomous tasks, calling
  tools over a large MCP fleet, embedding-backed memory, cost metering, integrity / self-healing, and a
  signed software bill of materials.
- **Multi-tenant ecosystems** with a fail-closed access model (`private → participants → ecosystem →
  authenticated → public`; ORM `ecosystem_id` + Postgres RLS).
- **Autonomy & oversight (AEP)** wired platform-wide in `log_only` mode (single decision chokepoint,
  L0→L6 ladder, cascading platform → tenant → agent).
- **Public discovery + dynamic self-description** — `/api/public/status`, `/llms.txt`, A2A / instance
  cards, and the capability census at `/api/public/capabilities`.
- **Standards-based federation** plumbing (DID:web / ActivityPub / A2A / verifiable credentials).
- **Docker-first deployment** with the `lf` CLI, plus an in-progress Wails desktop installer.
- **Local-first option** — text (Ollama), embeddings, vision, and image generation (LocalAI) with zero
  cloud spend.

### Notes
- Released **unmaintained**; **source-available** under PolyForm SB 1.0.0 + a non-commercial public-sector
  grant; **not** OSI-approved open source.
- Honest maturity: most surfaces are **built but not yet exercised** on a public instance — see the
  capability audit in [`docs/audit/`](docs/audit/).
- The `[0.1.0]` release date is stamped when the public snapshot is tagged.
