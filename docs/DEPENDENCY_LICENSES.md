# Dependency License Audit

**Last run:** 2026-06-26 · **re-audited 2026-06-27** (new surfaces: LocalAI image
gen + the Wails desktop app — see "2026-06-27 re-audit" below).
**Scope:** runtime + dev dependencies of the API (`docker/requirements.txt`,
resolved in the API image), the frontend (`frontend/package-lock.json`), and the
Wails desktop module (`cli/desktop/go.mod`). External Docker services that the
user opts to pull (e.g. LocalAI) are noted but are not redistributed dependencies.
**Purpose:** satisfy the open-source-readiness R4 check — confirm no dependency
imposes copyleft obligations incompatible with redistributing LaborForge under
its non-copyleft, source-available license (PolyForm Small Business 1.0.0 +
public-sector grant). See [`SOURCE_AVAILABLE_READINESS.md`](SOURCE_AVAILABLE_READINESS.md).

This is a point-in-time audit. Re-run it (commands below) when dependencies
change materially; there is no maintainer to do this on a schedule.

## Summary

| Surface | Result |
|---------|--------|
| Frontend (npm, production + dev) | **Clean.** MIT/ISC/Apache-2.0/BSD only. The two MPL-2.0 packages are file-level copyleft (no obligation on first-party code). No GPL/AGPL/LGPL. |
| Python (pip) | **Clean after gating CalDAV.** One AGPL transitive (`icalendar-searcher`) removed from the default install; remaining copyleft is LGPL/MPL (fine unmodified) and dual-licensed packages (permissive side elected). *Unchanged since 2026-06-26 — `requirements.txt`/`pyproject.toml` untouched; image gen added no Python dep.* |
| Go — Wails desktop (`cli/desktop`) | **Clean.** All direct + indirect deps are MIT / BSD-2 / BSD-3 / Apache-2.0 (Wails, labstack/echo, gorilla/websocket, leaanthony/*, mattn/*, valyala/*, golang.org/x/*). No GPL/AGPL/LGPL/MPL. Compiled into the shipped desktop binary. |
| LocalAI (image gen) | **Clean — external service, not redistributed.** Pulled as the `localai/localai:latest` Docker image via an opt-in overlay and reached over HTTP; its code is not bundled in the repo or images. LocalAI itself is MIT. |

LaborForge's own first-party code carries no copyleft obligation from these
dependencies.

## Python findings & dispositions

| Package | License | Disposition |
|---------|---------|-------------|
| `icalendar-searcher` (transitive via `caldav`) | **AGPL-3.0-or-later** | **Gated.** Removed from the default install. `caldav` + `icalendar` moved to the opt-in [`docker/requirements-caldav.txt`](../docker/requirements-caldav.txt); the built-in Google/Outlook calendar providers are unaffected. The base distribution carries no network-copyleft dependency. |
| `caldav` | GPL-3.0-or-later **OR** Apache-2.0 (dual) | Permissive side (Apache-2.0) elected. Also gated as above. |
| `text-unidecode` | Artistic-1.0 **OR** GPL (dual) | Permissive side (Artistic) elected. No action needed. |
| `psycopg`, `psycopg-binary`, `psycopg-pool`, `psycopg2-binary`, `recurring-ical-events`, `x-wr-timezone` | LGPL-3.0 family | Used unmodified as libraries (no static modification). LGPL imposes no copyleft on first-party code. Keep. |
| `certifi`, `orjson`, `pathspec`, `tqdm`, `pytest-base-url`, `pytest-metadata` | MPL-2.0 (incl. combined) | File-level copyleft: only modifications to the MPL files themselves must be shared. Used unmodified. Keep. |
| Everything else | MIT / Apache-2.0 / BSD / ISC / PSF / Unlicense | No obligation. Keep. |

### Why CalDAV is gated rather than dropped or kept

CalDAV is the self-hosted / sovereign calendar option (it is *not* redundant
with the built-in Google and Outlook providers). Dropping it would leave the
base install able to talk only to Google and Microsoft for calendaring, which
cuts against the platform's stated provider-plurality principle. Gating it as an
opt-in extra removes the AGPL dependency from the *default* install while
preserving the sovereign option for tenants who choose to enable it (and thereby
accept the AGPL terms for the unmodified library).

## 2026-06-27 re-audit — new surfaces (LocalAI, Wails desktop)

Re-run after the local image-generation + desktop-app work merged. **Result: still clean.**

- **Python / frontend — unchanged.** `docker/requirements.txt`, `pyproject.toml`, and
  `frontend/package.json` were untouched since 2026-06-26, so the findings above
  stand. Local image generation added **no** Python dependency — the
  `modules/providers/image/` backends call the engine over HTTP via the
  already-present `httpx`/`litellm` (no `diffusers`/`torch` vendored).
- **LocalAI — external service, not a redistributed dependency.** Brought up only via
  the opt-in `docker/docker-compose.localai.yml` overlay (`image: localai/localai:latest`)
  and reached at `http://localai:8080`. Its code is never vendored into the repo or the
  API image, so it imposes no copyleft obligation on first-party code. (LocalAI is MIT;
  models are pulled separately and carry their own licenses — an operator concern,
  surfaced at install.)

### Go — Wails desktop module (`cli/desktop/go.mod`)

A separate Go module (kept off the lean `lf` CLI). Its deps compile into the shipped
desktop binary, so their licenses bear on redistributing that binary. **All permissive —
no GPL/AGPL/LGPL/MPL.**

| Dependency | License |
|---|---|
| `wailsapp/wails/v2` (+ `go-webview2`, `mimetype`) | MIT |
| `labstack/echo/v4`, `labstack/gommon` | MIT |
| `gorilla/websocket` | BSD-2-Clause |
| `godbus/dbus/v5` | BSD-2-Clause |
| `pkg/browser`, `pkg/errors` | BSD-2-Clause |
| `google/uuid` | BSD-3-Clause |
| `leaanthony/*` (gosod/slicer/u/go-ansi-parser), `jchv/go-winloader`, `go-ole/go-ole`, `jackmordaunt/go-toast/v2`, `bep/debounce`, `mattn/go-colorable`, `mattn/go-isatty`, `rivo/uniseg`, `samber/lo`, `valyala/bytebufferpool`, `valyala/fasttemplate` | MIT |
| `tkrajina/go-reflector` | Apache-2.0 |
| `golang.org/x/*` (crypto/net/sys/text, via echo) | BSD-3-Clause |

**Method:** reviewed `cli/desktop/go.mod` against known upstream licenses. A
`go-licenses` run needs the Wails + WebView2/CGO toolchain, not yet wired into CI
(the module is still scaffolding) — re-run it with `go-licenses report ./...` once
that lands.

## How to re-run

```bash
# Python (inside the API container)
docker exec laborforge-dev-api-1 sh -c "pip install -q pip-licenses && pip-licenses --format=csv" \
  | grep -iE 'GPL|AGPL|LGPL|MPL|EUPL|CDDL|OSL|CeCILL'

# Frontend (from frontend/)
npx --yes license-checker --summary
npx --yes license-checker --summary | grep -iE 'GPL|MPL|EUPL|CDDL|OSL'

# Go — Wails desktop module (from cli/desktop/; needs the Wails/WebView2 toolchain)
go install github.com/google/go-licenses@latest
go-licenses report ./... 2>/dev/null | grep -iE 'GPL|MPL|EUPL|CDDL|OSL'
```

Flag any **AGPL** or **GPL** (non-dual) result on a dependency in the default
install — those are the licenses that conflict with non-copyleft source-available
redistribution. LGPL and MPL on unmodified libraries, and dual-licensed packages
where a permissive option exists, are acceptable.
