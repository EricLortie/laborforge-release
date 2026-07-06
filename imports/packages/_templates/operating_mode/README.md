# {{MODE_DISPLAY_NAME}} Mode

{{MODE_DESCRIPTION}}

## Overview

- **Slug**: {{MODE_SLUG}}
- **Category**: {{MODE_CATEGORY}}
- **Enforcement**: strict
- **Owner Scope**: system (cascades to every agent) — scope to a tenant for a private mode
- **Version**: 1.0.0

## What an operating mode is

A mode narrows an agent to a purpose-aligned subset of **its own** tools plus a focused posture,
applied per-conversation. Modes **narrow, never grant** — the allowlist intersects the agent's
real tools, so each agent applies its own version. Full guide:
[docs/architecture/OPERATING_MODE_AUTHORING.md](../../../../docs/architecture/OPERATING_MODE_AUTHORING.md).

## Files

| File | Purpose |
|------|---------|
| `manifest.json` | Package metadata (signed for system packages) |
| `operating_mode.yaml` | The mode: posture + tool scope |

## Authoring checklist

1. Fill every `{{PLACEHOLDER}}` in `manifest.json` and `operating_mode.yaml`.
2. Keep the five core tools in `allowed_tools` — or strict narrowing strips discovery + recovery.
3. Scope writes by **verb** (`mcp__*__send_*`), never by **server** (`mcp__social__*`).
4. **Never** allow destructive verbs (`delete`/`remove`/`purge`) in a general mode.
5. Sign system packages: `python -m modules.scripts.sign_all_packages`.
6. Apply + verify the resolved tool set (the cookbook's "round-trip" section).

## Scope: system vs tenant

- **System** (`owner_scope: system`, placed under `imports/packages/operating_modes/<slug>/`)
  → cascades to **every** agent and auto-seeds on reset. Reserve for the "primary colours."
- **Tenant** (a domain mode like `triage` or `moderation`) → author it scoped to the ecosystem and
  apply it through that tenant's package install. **Do not** drop a tenant mode under
  `operating_modes/` — it would cascade platform-wide.

## Related

- Cookbook: [docs/architecture/OPERATING_MODE_AUTHORING.md](../../../../docs/architecture/OPERATING_MODE_AUTHORING.md)
- Reference packages: `imports/packages/operating_modes/{investigate,respond,plan}/`
