# Install Spec + Headless Launch + Key Preflight

**Status:** v1 implemented (CLI). Interactive capability-selection screen deferred.
**Date:** 2026-06-26
**Related:** [INTERACTIVE_INSTALLER_PLAN.md](INTERACTIVE_INSTALLER_PLAN.md),
[DESKTOP_APP_AND_DEPENDENCY_BOOTSTRAP.md](DESKTOP_APP_AND_DEPENDENCY_BOOTSTRAP.md),
[cli/CLAUDE.md](../../cli/CLAUDE.md)

## Why

For the public release, two installer audiences must reach the same outcome over
one spec — "two ways in":

1. **A human** running the guided `lf launch` TUI.
2. **A coding agent** (the kind that will drive the fresh-repo bring-up) applying
   a spec **headlessly**, no TUI.

Before this, `lf launch` configured *topology* (env, reset profile, optional
services, ecosystems) but never *credentials*, and there was no non-interactive
entrypoint. A fresh clone has no `config/api_keys.yaml` (gitignored), so "does
this instance have what it needs to actually function" was unanswerable until
something failed at runtime. This closes both gaps.

## Security contract (non-negotiable)

**Keys never enter a persisted or committable spec.** The deployment spec
declares only the *names* of required capabilities/providers. Actual key
material is resolved at apply time from:

1. environment variables (`OPENROUTER_API_KEY`, `ANTHROPIC_API_KEY`, …;
   `GOOGLE_API_KEY`/`GEMINI_API_KEY` for google/gemini), then
2. the gitignored `config/api_keys.yaml` (the canonical seed-time store).

The interactive prompt writes entered keys **only** to that gitignored file
(creating it if absent). No new secret storage; no leak surface. This is the
same posture as the rest of the source-available release — see
[`SECURITY.md`](../../SECURITY.md) and the credential architecture doc.

## The spec

`config.DeploymentProfile` (already serialized for one-click replay) gains two
additive, secret-free fields:

- `capabilities` — functional outcomes the instance needs keys for
  (`text`, `embedding`, `tts`, `stt`, `search`, `image`, `video`).
- `required_providers` — providers required by name.

A capability is satisfied by **any one** keyed provider that can serve it
(`cli/internal/installspec/spec.go` holds the capability→providers map). Local
keyless engines (ollama) are intentionally excluded from the map — they need a
running endpoint, not a key, and are handled by detection + the ollama profile;
an all-local install simply declares no cloud capabilities.

If a spec declares no requirements, a baseline is **derived** from the selected
service profiles: every functional install needs `text` + `embedding`; the
`voice` service adds `tts` + `stt`; `video-production` adds `video`.

## The preflight

`installspec.KeyResolver.Preflight(Requirements)` returns, per requirement,
whether a usable (non-placeholder) key exists, with concrete remediation
("set OPENROUTER_API_KEY, or run: lf config set openrouter <key>"). It is the
shared gate both front-ends use.

## Two ways in

**Human (interactive `lf launch`):** unchanged flow (env → features → services →
ecosystems → confirm). At confirm, for a local target, the preflight runs on the
derived requirements; on a miss it offers to enter the missing keys (stored in
the gitignored `api_keys.yaml`) and otherwise proceeds — a keyless seed is
allowed (the deterministic floor; capabilities backfill once keys are added).
The derived capabilities are persisted on the saved profile for replay.

**Agent (headless):**

```
lf launch --config <spec.json>          # dry run: print plan + preflight, exit
lf launch --config <spec.json> --yes    # apply (local apply resets the stack)
lf launch --profile <saved-id> --yes    # apply a previously-saved profile
  [--capabilities text,embedding,search]   # override required capabilities
  [--providers openrouter,tavily]          # override required providers
  [--allow-missing-keys]                   # keyless deterministic seed
```

Contract for the agent path:
- Without `--yes` it is a **dry run** — prints the plan + preflight result and stops.
- A failed preflight **exits non-zero** with remediation, unless
  `--allow-missing-keys` is given (then it warns and proceeds with a keyless
  deterministic seed). Declaring no requirements (and no derivation trigger)
  also passes.
- GCP targets skip the local preflight (keys live on the VM).

The `--config` file is a JSON `DeploymentProfile` (same shape as the persisted
`profiles.json`), so an agent can author one directly or export/edit a saved one.

## Verified

`cli/internal/installspec` unit tests (capability derivation, env + file key
resolution, placeholder handling, satisfied/missing/unknown preflight). Headless
dry-run smoke-tested end-to-end: no-keys → fail + remediation + exit 1; env key
→ pass; `--allow-missing-keys` → proceed; gitignored `api_keys.yaml`
auto-discovered up-tree.

## Deferred (fast-follow, not v1)

- A dedicated interactive **capability-selection screen** (today the interactive
  path derives requirements from service selections rather than asking directly).
- Per-ecosystem key scoping in the spec (the `lf config set --ecosystem` tool
  already supports it; the spec/preflight model global keys for v1).
- The Wails desktop app consumes this same spec + headless apply as its
  bring-up backend — see DESKTOP_APP_AND_DEPENDENCY_BOOTSTRAP.md.
