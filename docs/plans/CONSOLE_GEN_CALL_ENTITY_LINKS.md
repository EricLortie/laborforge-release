# Console: Generation Call Entity Links

**Branch:** `claude/console-gen-calls-entity-links`  
**Status:** In progress

## Goal

Enrich each generation call card in the Console Overview with the in-app objects
that issued the call (ecosystem, agent, conversation, workflow) and add a navigate
button that deep-links directly to that entity in an authenticated superadmin
session — using the `/console/launch?as=superadmin` pipeline the sidebar already
establishes.

## Data model (already on `ProviderCallAttempt`)

| Column | Nullable | Used for |
|---|---|---|
| `ecosystem_id` | No | Always — ecosystem name + slug |
| `agent_id` | Yes | Which agent issued the call |
| `conversation_id` | Yes | Chat/turn context |
| `workflow_execution_id` | Yes | Workflow run context (2-join deep) |
| `skill_execution_id` | Yes | Skill context (no route yet — skip) |
| `operation` | Yes | Sub-type within modality ("chat", "embed") |

## Routes (confirmed from `frontend/src/App.tsx`)

| Entity | Route |
|---|---|
| Ecosystem | `/ecosystem/{eco_slug}` |
| Agent | `/ecosystem/{eco_slug}/agent/{agent_slug}` |
| Conversation | `/ecosystem/{eco_slug}/conversation/{conv_slug}` |
| Workflow | `/ecosystem/{eco_slug}/workflows/{workflow_slug}` |

All slugs are available from the DB — `Conversation.slug` is a non-null 24-char
column; `LangGraphWorkflow.slug` is non-null and indexed.

## Navigate button deep-link priority

```
agent present  →  /ecosystem/{eco_slug}/agent/{agent_slug}
conversation   →  /ecosystem/{eco_slug}/conversation/{conv_slug}
workflow       →  /ecosystem/{eco_slug}/workflows/{workflow_slug}
fallback       →  /ecosystem/{eco_slug}
```

All targets arrive via `/console/launch?as=superadmin&then={encoded_path}` so
the user lands already authenticated.

## Implementation — 4 commits

### 1. `frontend/src/pages/ConsoleLaunchPage.tsx`

Add `?then=` passthrough. Capture at mount alongside `?as=`; validate the value
is an internal path (starts with `/`, not `//`); pass to `navigate()` after
successful auth. Invalid or absent `?then=` falls back to `/my/ecosystems`.
Security: the existing gate (`inConsole` + backend dev-bypass) is unchanged —
`?then=` only controls the redirect destination, not whether the auth fires.

### 2. `modules/services/generation_feed.py`

Add `joinedload` options to the single existing query — stays one SQL statement
with up to 4 LEFT JOINs:

```python
.options(
    joinedload(ProviderCallAttempt.ecosystem)
        .load_only(Ecosystem.id, Ecosystem.name, Ecosystem.slug),
    joinedload(ProviderCallAttempt.agent)
        .load_only(Agent.id, Agent.name, Agent.slug),
    joinedload(ProviderCallAttempt.conversation)
        .load_only(Conversation.slug),
    joinedload(ProviderCallAttempt.workflow_execution)
        .joinedload(WorkflowExecution.workflow)
        .load_only(LangGraphWorkflow.slug, LangGraphWorkflow.name),
)
```

Output additions per call:
- `ecosystem: {id, name, slug}` (always present)
- `agent: {id, name, slug} | null`
- `conversationSlug: str | null`
- `workflowSlug: str | null`
- `workflowName: str | null`
- `operation: str | null`

The 2-second in-process cache keeps this off the hot path regardless.

### 3. `cli/internal/appservice/generation_calls.go`

Add `CallEntityRef` sub-struct. Add to `GenerationCallView`:
- `Ecosystem *CallEntityRef`
- `Agent *CallEntityRef`
- `ConversationSlug string`
- `WorkflowSlug string`
- `WorkflowName string`
- `Operation string`

### 4. `cli/desktop/frontend/dist/main.js` + `style.css`

Card gets a context breadcrumb row and a navigate button:

```
[💬] claude-3-5-sonnet · openrouter     512↑ 240↓  3.2s  ✓
     llm · conversation
     Eric's Space  ›  Buddy              [Open ↗]
```

- `.call-ctx` — muted breadcrumb line: `eco name [› agent name]`
- `.call-nav` — small outline button, right-aligned within `.call-main`
- Button calls `gotoRoute('/console/launch?as=superadmin&then=' + encodeURIComponent(deepLink))`
- Disabled when ecosystem data absent (API down)
