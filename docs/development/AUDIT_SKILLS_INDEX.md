# LaborForge audit skills — human index

Cursor agents can load project skills from **`.agents/skills/`**. This index mirrors the **L1–L5** ladder for audits that scale.

## Skills (load order for full audit)

| Order | Directory | `name` (frontmatter) | Use when |
|-------|-----------|----------------------|----------|
| 0 | `laborforge-audit` | `laborforge-audit` | Planning: which levels to run |
| 1 | `laborforge-audit-l1-route-map` | `laborforge-audit-l1-route-map` | Coverage map, WebMCP gaps |
| 2 | `laborforge-audit-l2-ux-public` | `laborforge-audit-l2-ux-public` | UX consistency (A/R) |
| 3 | `laborforge-audit-l3-responsive` | `laborforge-audit-l3-responsive` | Mobile / breakpoints |
| 4 | `laborforge-audit-l4-agent-communicability` | `laborforge-audit-l4-agent-communicability` | Agents, APIs, WebMCP (G) |
| 5 | `laborforge-audit-l5-platform-depth` | `laborforge-audit-l5-platform-depth` | Release-depth checklist |

## Docs tied to skills

| Doc | Levels |
|-----|--------|
| [PUBLIC_DISCOVER_UX_AUDIT.md](./PUBLIC_DISCOVER_UX_AUDIT.md) | L2, L3 (inventory + A/R) |
| [PUBLIC_DISCOVER_UX_AUDIT_RESULTS.md](./PUBLIC_DISCOVER_UX_AUDIT_RESULTS.md) | L2 output log |
| [AGENT_AND_WEBMCP_COMMUNICABILITY.md](./AGENT_AND_WEBMCP_COMMUNICABILITY.md) | L4 |

## Example prompts

- “Run **L1** on public routes and list WebMCP gaps.”
- “**L2** audit PUB-008 and PUB-015; log to results.”
- “**L3** only on `/discover/agents` and `/discover/chat`.”
- “**L4** on all discover catalogue pages.”
- “**L5** release checklist for discover + login.”

## Adding a level

Clone an existing `SKILL.md`, adjust `name` / `description`, and add a row here + in `laborforge-audit/SKILL.md` level table.
