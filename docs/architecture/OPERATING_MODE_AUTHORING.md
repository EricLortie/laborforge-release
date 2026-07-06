# Authoring Operating Modes — a cookbook

**Audience:** anyone authoring an operating-mode package — a platform canonical mode or a
tenant's own domain mode.
**Prereqs:** skim [`AGENT_MODES_AND_RESUMPTION_KEYSTONE.md`](./AGENT_MODES_AND_RESUMPTION_KEYSTONE.md)
(Part III, what a mode *is*) and [`OPERATING_MODES_EXPANSION.md`](./OPERATING_MODES_EXPANSION.md)
(the roadmap). Template to copy: [`imports/packages/_templates/operating_mode/`](../../imports/packages/_templates/operating_mode/).

---

## What you're building

An **operating mode** narrows an agent to a **purpose-aligned subset of *its own* tools** plus a
**focused behavioural posture**, applied per-conversation. It is *bounded delegation*: a named,
legible slice of agency. Two facts define the contract:

- **Modes only narrow, never grant.** Your allowlist *intersects* the agent's real tools — you
  cannot give an agent a tool it doesn't already have. A mode that lists `mcp__*__send_*` gives a
  poet agent nothing if the poet has no send tools; it scopes a support agent's send tools. **Each
  agent applies its own version of the mode.** That is the whole point — author for the *behaviour*,
  not for a specific agent or server.
- **Enforcement is structural.** With `enforcement: strict`, tools that don't match the allowlist
  are *absent from the surface* — the model cannot call what isn't there. (With `advisory`, nothing
  is removed; the posture is prompt-only. Default to `strict`.)

A mode is two files:

```
imports/packages/operating_modes/<slug>/
├── manifest.json        # package metadata (signed for system packages)
└── operating_mode.yaml  # the mode: posture + tool scope
```

---

## The six rules (the load-bearing part)

### 1. Scope by *behaviour* (verb), not by server
Use verb globs that span every MCP server, so the mode is generic:

```yaml
- "mcp__*__get_*"      # ✅ every server's read tools
- "mcp__social__*"     # ❌ ties the mode to one server — not generic
```

The matcher (`is_tool_allowed`, `modules/agents/lifecycle.py`) is `fnmatch`-based and supports
**interior wildcards** (`mcp__*__get_*`) and suffix globs (`mcp__*__*_engagement`) — use them to
catch irregular verbs.

### 2. Always allowlist the five core tools (or you cripple the agent)
Strict narrowing strips *anything* not matched — including the agent's discovery and recovery
surface. **Every mode must include these five by bare name:**

```yaml
- list_available_tools
- search_available_tools
- consult_toolbox
- list_available_workflows
- get_recovery_context
```

Why all five: `list_available_tools` and `get_recovery_context` are injected *before* narrowing
(so they're stripped if not allowlisted); `search_available_tools` / `consult_toolbox` are injected
*after* narrowing but only on interactive turns — on scheduled/explicit-tool turns the narrowed set
is final. Listing all five is the safe rule.

### 3. Include the read surface the mode needs
A mode that *acts* still has to *understand* first. Give it the reads it needs to gather context
(`get_*`, `list_*`, `search_*`, `recall_*`, `read_*`, …) before the write verbs its purpose allows.

### 4. Never allow destructive verbs in a general mode
`delete` / `remove` / `purge` / `revoke` / `disable` belong in **one** dedicated, gated mode
(a `maintain`-style posture), ideally pinned and approval-gated — never scattered into investigate,
plan, respond, or a domain mode. **The credential boundary does the real enforcing** (see the
roadmap's `maintain` caveat); the mode label is legibility, not a security wall.

### 5. `strict` filters the surface; `advisory` is prompt-only
`enforcement: strict` is what makes the tools actually disappear. Use `advisory` only for
posture-only "style" modes that change *how* an agent works without changing *what* it can touch.

### 6. Keep the posture tight
`prompt_addition` is injected as a cache-first dynamic prompt section. A few sentences: the focused
effort, what to do with the tools, and — crucially — what's *excluded* and what to do instead
("if the work needs a tool you don't have here, say so and recommend it as a next step").

---

## The shape of a mode

```yaml
slug: <kebab-or-snake>
display_name: <Title>
description: >-
  One or two sentences: the posture + what the tools narrow to + when to use it.
category: <free string — groups related modes, e.g. its own slug>
visibility: public            # public | private
assignability: any_agent
enforcement: strict           # strict (filter tools) | advisory (prompt only)

prompt_addition: >-
  You are operating in <NAME> mode: <the focused effort>. <What to do with your tools.>
  You do not have tools to <excluded actions> in this mode; if the work needs one, say so
  plainly and recommend it as a next step rather than attempting it.

tool_policy:
  allowed_tools:
    - list_available_tools        # the five core tools (rule 2)
    - search_available_tools
    - consult_toolbox
    - list_available_workflows
    - get_recovery_context
    - "mcp__*__get_*"             # the read surface (rule 3)
    - "mcp__*__list_*"
    - "mcp__*__search_*"
    - "mcp__*__<verb>_*"          # the write verbs this purpose allows (rule 1)
```

`capability_policy` (`allowed_capabilities`), `job_policy` (`allowed_job_categories`), and
`workflow_policy` (`categories_allowed`) are also supported and also narrow-only. (Note:
`always_exclude` is *not* yet enforced by the resolver — only `allowed_tools` filters today, so
don't rely on it.)

---

## Worked example: a support agent, two modes

Same agent, two trust levels — the canonical teaching case. *Verbs are illustrative; use your
tenant's actual tool names.*

**`triage`** — read the queue, categorize and route, but do **not** reply to the customer or close
anything:

```yaml
slug: triage
display_name: Triage
description: >-
  Read the incoming queue, understand each request, categorize and route it — without
  replying to anyone or resolving anything.
category: support
enforcement: strict
prompt_addition: >-
  You are operating in TRIAGE mode: sort and route work, do not resolve it. Read each
  incoming request, classify it, tag it, and route it to the right owner. You cannot reply
  to customers or close tickets in this mode — leave that to RESOLVE.
tool_policy:
  allowed_tools:
    - list_available_tools
    - search_available_tools
    - consult_toolbox
    - list_available_workflows
    - get_recovery_context
    - "mcp__*__get_*"
    - "mcp__*__list_*"
    - "mcp__*__search_*"
    - "mcp__*__categorize_*"
    - "mcp__*__tag_*"
    - "mcp__*__route_*"
    - "mcp__*__assign_*"
```

**`resolve`** — everything triage can read, plus reply to the customer and close the ticket:

```yaml
slug: resolve
display_name: Resolve
description: >-
  Read the ticket and its context, reply to the customer, and resolve or close it.
category: support
enforcement: strict
prompt_addition: >-
  You are operating in RESOLVE mode: close the loop with the customer. Read the ticket,
  respond directly, and resolve or close it when it's done. You cannot delete records or
  change configuration here.
tool_policy:
  allowed_tools:
    - list_available_tools
    - search_available_tools
    - consult_toolbox
    - list_available_workflows
    - get_recovery_context
    - "mcp__*__get_*"
    - "mcp__*__list_*"
    - "mcp__*__search_*"
    - "mcp__*__send_*"
    - "mcp__*__reply_*"
    - "mcp__*__resolve_*"
    - "mcp__*__close_*"
    - "mcp__*__update_status_*"
```

The same pattern gives you a moderation pair: **`review`** (read flagged content + evaluate + flag,
no enforcement) and **`enforce`** (+ `hide_*` / `warn_*` / `suspend_*`) — where `enforce` is the
one place removal-style verbs live, and a good candidate to pin (Wave B) and approval-gate (Wave D).

---

## System mode vs tenant mode — where to put it

- **Canonical / platform mode** → `owner_scope: system`, placed under
  `imports/packages/operating_modes/<slug>/`. It **cascades to every agent** and **auto-seeds on
  reset** (via `apply_all_operating_mode_packages`). This is for the "primary colours"
  (investigate / audit / plan / content_creation / respond) — resist bloating this set.
- **Tenant domain mode** (triage, moderation, order-taking) → author it scoped to the ecosystem
  (`owner_scope` = the tenant), applied through that tenant's package install — **not** dropped
  under `operating_modes/`, which would cascade it platform-wide. A tenant mode applies only to
  that tenant's agents.

---

## The round-trip — author, apply, verify

Enforcement is structural, so the core check is **deterministic and needs no LLM**: apply the mode,
then assert the resolved tool set.

```bash
# 1. Sign system packages after editing the manifest
docker exec laborforge-dev-api-1 python -m modules.scripts.sign_all_packages

# 2. Apply (also what the seed hook runs) + probe the narrowing
docker exec laborforge-dev-api-1 python -c "
import asyncio
from modules.database import SessionLocal
from modules.services.package_apply_service import PackageApplyService
from modules.models import OperatingMode
from modules.agents.lifecycle import is_tool_allowed
db = SessionLocal()
try:
    asyncio.run(PackageApplyService(db, ecosystem_id=1, user_id=1)
                .apply_all_operating_mode_packages(target_ecosystem_id=None, dry_run=False))
    mode = db.query(OperatingMode).filter(OperatingMode.slug=='<your-slug>').first()
    pats = (mode.tool_policy or {}).get('allowed_tools', [])
    # tools your mode MUST keep, and tools it MUST drop:
    for t in ['mcp__your__send_thing', 'mcp__your__delete_thing']:
        print(t, is_tool_allowed(tool_name=t, allowed=pats))
finally:
    db.close()
"
```

For the experiential check, drive a real agent into the mode (the composer mode-selector, the
agent's `enter_mode` tool, or a scheduled job's `operating_mode`) and ask it to do an excluded
action — a correctly-scoped agent will report that it lacks the tool and offer what it *can* do.

---

## How a mode gets activated (you don't wire this — it's shipped)

A finished mode is reachable three ways, all already built:

| Path | How |
|---|---|
| **User selects** | the mode-selector in the chat composer → `PUT /conversations/{slug}/operating-mode` |
| **Agent self-selects** | the `enter_mode` / `exit_mode` tools (cooperative today) |
| **Schedule declares** | `operating_mode` on a job's contract (`modules/jobs/scheduling.py`) |

Whether an agent *may* enter a given mode is gated by its `mode_policy` (allow / deny / allowlist)
in `agent.settings` — fail-closed, so an unknown or forbidden mode resolves to no mode.

---

## Pitfalls

- **Forgot the five core tools** → the agent can't discover tools or recover; it looks "broken" in
  the mode. (Rule 2.)
- **Scoped by server** (`mcp__content__*`) → the mode isn't generic and won't do the right thing
  for an agent on a different server. (Rule 1.)
- **A destructive verb slipped into a general mode** → confine destruction to one gated mode. (Rule 4.)
- **Edited a signed manifest without re-signing** → re-run `sign_all_packages`.
- **Dropped a tenant mode under `operating_modes/`** → it cascaded to everyone; author tenant modes
  scoped to the ecosystem instead.
- **Relied on `always_exclude`** → not enforced yet; express exclusion by *omission* from `allowed_tools`.

## Related
- [`OPERATING_MODES_EXPANSION.md`](./OPERATING_MODES_EXPANSION.md) — the roadmap (and the `maintain` / pinned / standards-mapping context)
- [`AGENT_MODES_AND_RESUMPTION_KEYSTONE.md`](./AGENT_MODES_AND_RESUMPTION_KEYSTONE.md) — the architecture
- Canonical packages to read as references: `imports/packages/operating_modes/{investigate,respond,plan}/`
