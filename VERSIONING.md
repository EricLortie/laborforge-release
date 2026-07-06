# Versioning

LaborForge follows [Semantic Versioning 2.0.0](https://semver.org), with the caveats below for what a
release of *this* project actually means.

## Single source of truth

The canonical version is the **`VERSION`** file at the repo root. A release is the git tag `v<VERSION>`
(e.g. `v0.1.0`). The in-tree mirrors are kept in sync with `VERSION` at release time:

| Where | Why |
|---|---|
| `VERSION` | **canonical** |
| `frontend/package.json` → `version` | the web app build |
| `imports/packages/platform/system/instance_config.yaml` → `version` | the value the running instance reports via `/api/public/status` and its instance / A2A cards |
| CLI `main.version` | stamped from the git tag (`git describe --tags`) at build time — see `cli/Makefile` |

> A release workflow should stamp these from `VERSION`; until that automation lands, keep them in sync by
> hand whenever you bump `VERSION`.

## What the numbers mean here

LaborForge is **released source-available and unmaintained, as a demonstration artifact** (see
[`NOTICE`](NOTICE) and [`LICENSE`](LICENSE)). Versioning reflects that:

- **`0.x` — pre-1.0, no stability guarantees.** APIs, schemas, config, and the **data layer** may change
  or be reset between any two versions. There is no deprecation window and no migration promise.
- **The public release line starts fresh at `0.1.0`.** It is the *first version of the public artifact*,
  not a continuation of the private development history — that history (and its prior internal version
  strings) is discarded when the public snapshot is cut. See
  [`docs/SOURCE_AVAILABLE_READINESS.md`](docs/SOURCE_AVAILABLE_READINESS.md).
- **No `1.0.0` is planned.** `1.0.0` would signal a stability / maintenance commitment the project does
  not make.

## Bumping

When a release is cut (clean snapshot → tag):

- **MINOR** (`0.1.0 → 0.2.0`) — a meaningful new public snapshot.
- **PATCH** (`0.1.0 → 0.1.1`) — a small fix snapshot.
- **MAJOR** stays `0` for the life of the project.

Record every release in [`CHANGELOG.md`](CHANGELOG.md) (Keep a Changelog format).

## Not to be confused with: entity versioning

The platform *also* has an internal **entity-versioning** system (agents, ecosystems, skills, workflows,
jobs — deploy / rollback snapshots). That is a runtime feature documented separately; it is not this
project's release version.
