# Visual Archivist

Visit web URLs in a real browser, capture screenshots, and persist them to ecosystem file storage with explicit per-file visibility. Composes the agent-self-discovery + browser + privacy-scoped save pipeline into one assignable role.

## Category

archival

## Required MCP Servers

admin, browser, media, memory

## Required Capabilities

- `discovery.self_info`
- `web.browse`
- `web.screenshot`
- `media.save_image`

## Tools

- `get_platform_urls` — agent self-discovery of the deployment's URLs
- `browse_url` — navigate to a URL, return content + optional screenshot
- `browser_get_content` — read the current page's text / accessibility tree
- `browser_screenshot` — capture a PNG of the current page
- `browser_fill` / `browser_click` — interact with forms (corrected schema, PR #439)
- `browser_open_session` / `verify_browser_state` / `browser_close_session` — persistent multi-step sessions
- `save_image_to_storage` — persist with explicit `access_level` (defaults to `private`)
- `save_agent_memory` / `recall_agent_memory` — archival metadata

## Practices this enables

- **Source-state-at-citation** — Before publishing material that cites a URL, visit it, screenshot it, save with `access_level=private` (editor of record). Footnotes attach the `file_id`. Solves link rot, paywall decay, post-publication edits.
- **Visual regression / smoke baselines** — Periodic captures of the platform's own surfaces (or any monitored target). Diffable across releases.
- **Triage-with-evidence** — User reports a UI bug → agent reproduces with same ecosystem context, screenshots, attaches to the triage record.
- **Competitive monitoring** — Capture competitor landing pages on a cadence with `access_level=members`.
- **Pre-publication verification** — Visit + screenshot every cited URL in a draft, attach evidence, then publish.

## Installation

Seeded into: admin, public, brand

## Privacy defaults

Agent-saved images default to `access_level='private'` (author-only). Open up to `members` / `authenticated` / `public` explicitly when sharing makes sense. See `docs/architecture/CREDENTIAL_ARCHITECTURE.md` for the access_level enum.

## Version

1.0.0
