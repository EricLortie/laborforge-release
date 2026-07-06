# Visibility Classification and the Auditor Agent

**Status**: shipping (feature branch `feat/auditor-visibility-classification`)
**Owners**: Platform Security
**Related**: [MEMORY.md](MEMORY.md), [PROMPT_COMPOSITION.md](PROMPT_COMPOSITION.md), conversation-audit subsystem (`modules/security/conversation_audit.py`)

## Why this exists

LaborForge has primitives for visibility already — `agent_memories.visibility`,
`conversations.access_level`, `agents.access_level`, `content.access_level` —
but the **policy** that sets and enforces those labels has historically been
manual. Memories defaulted to `private` plus a one-shot migration backfill;
summaries had no visibility at all; conversation `access_level` only gated
the conversation itself, not the artifacts produced inside it.

The gap that mattered: a platform agent (Summarizer, an institutional-memory
writer, an autonomous reflector) running inside an authenticated conversation
could write content that became `private` purely by default, while content
from a public conversation could be marked `public` without anyone checking
whether it was actually safe for the discovery surface.

This subsystem adds two complementary mechanisms — the **Auditor agent**
acting as content classifier, and a **conversation → derivative ceiling**
acting as enforcement — and threads them through the existing memory and
summary chokepoints.

## Architecture at a glance

```
┌──────────────────────────────────────────────────────────────────────┐
│  Memory write / Summary creation                                      │
│                                                                       │
│   declared visibility ──┐                                             │
│                         │                                             │
│              ┌──────────▼──────────┐                                  │
│              │   Auditor classifier │                                 │
│              │  (per-tenant policy) │                                 │
│              │                      │                                 │
│              │  1. mode + sampling  │  -> may skip entirely          │
│              │  2. deterministic    │  -> credentials / PII /        │
│              │     prepass          │     markers → private          │
│              │  3. optional LLM     │  -> ambiguous → escalate       │
│              └──────────┬──────────┘                                  │
│                         │ floor (Auditor can only LOWER)              │
│           ┌─────────────▼───────────────┐                             │
│           │ Conversation → memory       │                             │
│           │ ceiling (soft | hard)       │                             │
│           │                              │                             │
│           │ access_level    -> ceiling  │                             │
│           │ ──────────────────────────  │                             │
│           │ private/participants -> priv│                             │
│           │ ecosystem/authenticated -> ecosystem                      │
│           │ public          -> public   │                             │
│           └─────────────┬───────────────┘                             │
│                         │                                             │
│            final = min(declared, auditor_floor, ceiling)              │
│                         │                                             │
│                         ▼                                             │
│        Persisted on agent_memories.visibility (memory writes)         │
│        or extended_data.audit (summaries — pending column)            │
└──────────────────────────────────────────────────────────────────────┘
```

`final` is the most-restrictive of the three; the chain is fail-closed at
every step. Auditor verdicts and ceiling decisions are recorded under
`agent_memories.structured_data.audit` (or `summaries.extended_data.audit`)
so the decision is auditable without a new column.

## Agents involved

These four agents are all real `Agent` rows in `imports/packages/agents/`,
all `is_platform_agent: true`, all cascading from the admin ecosystem at
lookup time (per `workflow_trigger.py:_find_summarizer_agent` pattern):

| Agent | Authority | When it runs | Where it lives |
|---|---|---|---|
| **Auditor** | Classification (sets the visibility floor) | Write-time, summarization-time | `modules.security.visibility_classifier` |
| **Guard** | Enforcement (blocks / revokes capabilities) | Execution-time | `modules.services.computer_control.guard_oversight` (in production for desktop automation; conversation-level wiring is a follow-up) |
| **Ethicist** | Judgment on harmful content | Async post-flag | `modules.security.conversation_audit` (escalation hints) |
| **Summarizer** | Reduction (with derivative ceiling) | Post-conversation | `modules.api.internal_content.create_summary` |

This subsystem wires Auditor into the memory and summary write paths. Guard
and Ethicist wiring sit on top of the same chokepoints but are tracked
separately — see [Future work](#future-work).

## Cascading config

All policy levers live under `audit.*` in ecosystem settings and resolve via
`CascadingConfigManager.get_audit_config(ecosystem_id)`:

```yaml
audit:
  # When the Auditor visibility classifier runs at write time.
  #   inline | threshold:<N> | background | disabled
  classifier_mode: "threshold:0.6"

  # Ceiling enforcement mode.
  #   soft (default) — ceiling decisions recorded for a future override path
  #   hard           — ceiling is locked, no override
  ceiling_mode: "soft"

  # Per-conversation-access-level sampling rates (0.0..1.0). The classifier
  # is invoked at this rate for writes originating from each level.
  sampling_rates:
    public: 1.0           # every public-conversation write
    authenticated: 0.25
    ecosystem: 0.25
    participants: 0.10
    private: 0.05
    default: 0.10

  # Sub-stage toggles
  deterministic_prepass_enabled: true
  llm_escalation_enabled: true

  # Optional override for the classifier LLM ("provider:model"). null = use
  # the ecosystem's text_generation capability (same fallback the write
  # classifier uses).
  classifier_model: null

  # Off by default until the conversation-level Guard observer is wired.
  guard_observer_enabled: false

  # Route harmful-content flags to Ethicist asynchronously.
  ethicist_review_enabled: true

  # Public-conversation tool allowlist (graph_factory). When set, public
  # conversations only see tools whose name starts with one of these
  # prefixes. null = no filter (current behavior).
  tool_allowlist_for_public: null
```

The cascade resolves ecosystem → admin defaults → hardcoded defaults
(`get_audit_config` in `cascading_config.py`). Tenants tune via their
ecosystem settings; admins set platform defaults; the code-level defaults
are conservative.

## What runs where

### Memory write path — `LaborForgeMemoryStore.put`

After the existing dedup classifier (`write_classifier.py`), the visibility
chain runs:

1. Look up the source `Conversation.access_level` if a `conversation_id` was
   passed in `kwargs`. Compute the ceiling.
2. Call `resolve_visibility(...)`:
   - `should_run_classifier(mode, importance, sampling_rate)` gates the
     entire chain.
   - Deterministic pre-pass scans for credentials (AWS keys, OAuth tokens,
     JWTs, `password=…` assignments, PEM headers), PII (email / SSN-SIN /
     credit-card patterns), and explicit confidentiality markers. Hits
     short-circuit to `visibility=private`.
   - Ambiguous (pre-pass clean) writes go to a single cheap LLM call to the
     Auditor's classifier model. Failure-closes to `private`.
3. Apply `final = min(declared, auditor_floor, ceiling)`.
4. Persist `agent_memories.visibility = final` and write the full chain to
   `structured_data.audit` for audit log.

The classifier is **sampling-gated**: at the default 0.05 private-conv rate
plus `threshold:0.6` mode, only ambiguous high-importance writes from
private conversations trigger an LLM call. Public conversations classify
every write (rate=1.0).

### Memory retrieval — `LaborForgeMemoryStore.search` and siblings

When a caller passes `conversation_access_level=...`, the retriever output
is post-filtered by the corresponding ceiling. Implementation does a single
batched `SELECT memory_id, visibility` and drops rows exceeding the
ceiling. Over-fetch is capped at 3x the requested limit.

This means: a public conversation will not surface ecosystem-private
memories even if they semantically match the query. The check happens
**outside** the retriever, so retriever changes can't silently bypass it.

### Summary creation — `modules/api/internal_content.create_summary`

For both insert and update paths, `apply_summary_visibility(db, summary)`
derives a ceiling from the summary's polymorphic subject:

- `subject_type=conversation` → ceiling from `Conversation.access_level`
- `subject_type=workflow` → ecosystem
- `subject_type=task` → private
- `subject_type=agent` → derived from `Agent.access_level`
- `subject_type=content` / `document` → derived from `Content.access_level`

Result lands in `summaries.extended_data.audit` (no migration needed — the
`Summary` model has no first-class visibility column yet; this is the
forward-compatible shim).

### Public-discovery summary enforcement — `/discover` listings

Public listings that attach summaries (`/discover/content`, `/discover/jobs`,
`/discover/skills`, the public content browse, the social-posts list) now
call `summary_visible_in_context(summary, context_visibility="public")`
when building the batched summary dict. Summaries whose stamped visibility
is below public are dropped from the attachment — the listing row itself
still shows (its own access gate is separate), just without the summary
metadata.

The helper is conservative on legacy data: a summary with no
`extended_data.audit` stamp defaults to `private` and is **not** surfaced.
That's the right direction of drift — Summarizer reruns will restamp old
summaries with derived visibility, and until they do, the public surface
omits them rather than risk leaking content nobody classified.

Detail-page endpoints (single-summary fetches by subject_id) are not yet
gated by this helper; they're a known-narrower leak surface (caller already
gated the parent entity by access_level) and a follow-up.

### Public-conversation tool allowlist — `graph_factory._get_agent_tools`

When `conversation.access_level == "public"` and the tenant has set
`audit.tool_allowlist_for_public` to a non-null value, the tool surface is
narrowed to tools whose name starts with any allowlisted prefix. Empty list
means "no tools at all in public conversations"; null means "no filter"
(today's behavior).

The filter runs after all existing policy-based filtering and before the
diagnostic `list_available_tools` is added.

## Failure modes

| Failure | Effect | Why it's acceptable |
|---|---|---|
| `get_audit_config` raises | Conservative defaults applied (`classifier_mode=threshold:0.6`, `ceiling_mode=soft`) | Fail-functional: writes still get classified |
| Pre-pass false positive | Memory marked `private` unnecessarily | Recoverable: a future override path can lift; data is not lost |
| LLM call fails | `visibility = private`, stage = `LLM_FAILED` | Fail-closed |
| Conversation lookup fails | Ceiling not applied, declared visibility used | Logged at debug; rare in practice (a write came in with a conv id that didn't resolve) |
| Visibility post-filter on retrieval fails | Caller gets the unfiltered result | Acceptable only because the user's session would not normally reach the search path with a public-conv context; defense-in-depth on RLS + ORM still applies |

## Observability

Per-write log extras emitted by `LaborForgeMemoryStore.put`:

```json
{
  "visibility": "ecosystem",
  "visibility_lowered": true,
  "auditor_stage": "prepass_flagged",
  "classifier_verdict": "independent",
  "memory_id": "...",
  "category": "memory"
}
```

`structured_data.audit` on each memory holds the full chain — final, declared,
ceiling, auditor verdict (with detectors, confidence, redactions), and the
ceiling-application record when the ceiling actually lowered the visibility.

Equivalent metadata appears on `summaries.extended_data.audit`.

## What this does NOT do

- **It does not enforce visibility at every public surface.** This is the
  write-side classifier and the retrieval-side filter. Endpoints that bypass
  `LaborForgeMemoryStore.search` (custom SQL on `agent_memories`) still need
  to honor `visibility` themselves; RLS catches the cross-tenant case but
  within-tenant filtering is the application's job.
- **It does not implement a Guard observer on the conversation hot path.**
  That's a separate work item — Guard subscribes asynchronously to the
  execution-hook registry (`modules/conversations/execution_hooks.py`) with
  capability-revocation rights. The seam is wired; the agent isn't.
- **It does not classify on every write.** Sampling + threshold mode means
  most writes resolve deterministically or skip the classifier entirely.
  That's intentional — exchange-classifier patterns from 2026 production
  systems (Anthropic, Meta, OpenAI) explicitly traded "always-on judge LLM"
  for "cheap on the hot path, expensive off the hot path with intervention
  rights."

## Future work

Listed in rough dependency order:

1. **Public-discovery surface enforcement.** `/discover/...` endpoints that
   list summaries / memories need to honor
   `extended_data.audit.final_visibility` and `agent_memories.visibility`
   respectively. The write side is now correct; the read side on
   discovery routes is still ORM-filter only.
2. **First-class `Summary.visibility` column.** Today we use
   `extended_data.audit.final_visibility` to avoid a migration from a
   worktree. A proper column with a CHECK constraint and an index is the
   right home — to be added in a non-worktree checkout per the alembic
   discipline note.
3. **Auditor-approved override path.** Soft ceiling mode records the
   ceiling decision but cannot lift it. Wiring the override approval flow
   (Auditor agent + human-in-loop via MCP Elicitation) is the next layer.
4. **Conversation/Message RLS.** `agent_memories` has RLS; `conversations`
   and `messages` rely on ORM filtering. Defense-in-depth gap.
5. **Async Guard observer.** Subscribe Guard to `BEFORE_GRAPH_STREAM`,
   `BEFORE_TOOL_CALL`, `AFTER_TOOL_CALL`, `AFTER_GRAPH_STREAM` over an event
   bus with capability-revocation rights. Modeled on
   `guard_oversight.py`'s cumulative-risk-with-decay pattern.
6. **Ethicist task wiring.** Auditor escalations on harmful-content axes
   should create an `AgentTask` for Ethicist (mirroring how Summarizer is
   triggered today).
7. **OpenTelemetry GenAI semantic-convention spans** for classifier calls,
   ceiling decisions, retrieval-time filter applications.

## Post-merge smoke test

This branch is structured so the high-confidence pieces can be exercised
against a running stack immediately, with the remaining items deferred to
a full `lf` reset cycle. Suggested order after merging to `main`:

### 1. Run the unit tests (no stack required)

```bash
docker exec laborforge-dev-api-1 pytest tests/unit/security/test_visibility_classifier.py -v --tb=short
```

Should cover: ordering, ceiling, deterministic pre-pass (credentials / PII /
markers), mode + sampling gate, full `resolve_visibility` chain, soft/hard
ceiling metadata, summary visibility helpers. All run without DB or LLM.

### 2. Verify cascading config exposes the audit block

```bash
docker exec laborforge-dev-api-1 python -c "
from modules.database import SessionLocal
from modules.cascading_config import CascadingConfigManager
db = SessionLocal()
try:
    import json
    cfg = CascadingConfigManager(db).get_audit_config(ecosystem_id=1)
    print(json.dumps(cfg, indent=2))
finally:
    db.close()
"
```

Expected: a dict with `classifier_mode='threshold:0.6'`, `ceiling_mode='soft'`,
`sampling_rates` keyed by access-level, etc. Tenants can override via
`ecosystem.settings.audit.*`.

### 3. Exercise the memory write classifier end-to-end

Create a public conversation, have an agent that runs Summarizer (or any
agent that writes memory) handle a message containing a credential-looking
string. Then:

```bash
docker exec laborforge-dev-api-1 python -c "
from modules.database import SessionLocal
from modules.models import AgentMemory
db = SessionLocal()
try:
    # Latest memory written by anything
    m = db.query(AgentMemory).order_by(AgentMemory.created_at.desc()).first()
    if m:
        print('visibility:', m.visibility)
        print('audit:', (m.structured_data or {}).get('audit'))
finally:
    db.close()
"
```

Expected: when content contained a credential pattern, `visibility='private'`
and `structured_data.audit.classifier.stage == 'prepass_flagged'`. When
content is clean and the source conversation is public, `visibility='public'`
with `ceiling='public'`.

### 4. Verify public discovery summary filtering

After running Summarizer on any conversation/content, visit `/discover/content`
or `/discover/jobs`. Summaries whose `extended_data.audit.final_visibility`
is `ecosystem` or `private` should NOT appear in the listing's summary
attachment (the row itself still shows). Legacy summaries with no audit
stamp also don't appear — operators can rerun Summarizer to restamp.

### 5. Items to test after a full `lf` reset

These need a clean slate to verify end-to-end:

- **Cascading config seeding** — any platform-defaults overrides for
  `audit.*` propagate to fresh ecosystems via the admin cascade.
- **System-agent cascade** — Summarizer / Auditor / Guard / Ethicist records
  re-seed correctly and the lookup-time fallback (`workflow_trigger._find_summarizer_agent` pattern) still works.
- **Multi-agent flows** — a Summarizer task on a fresh authenticated
  conversation produces a Summary with `extended_data.audit.final_visibility ==
  'ecosystem'`; the same flow on a public conversation produces `'public'`.
- **Public-conversation tool allowlist** — when a tenant sets
  `audit.tool_allowlist_for_public: ["content.search"]`, a public
  conversation's agent sees only `content.search` plus the diagnostic
  `list_available_tools` tool.
- **External agent integration** — after `lf` reset, re-bootstrap the
  external agent (per `docs/features/LOCAL_CODING_AGENT_INTEGRATION.md`),
  then call a memory-writing tool from outside; verify `agent_memories.visibility`
  reflects the source conversation's ceiling.

### Known follow-ups (won't fail the merge)

- `Summary.visibility` first-class column (alembic migration from a
  non-worktree checkout).
- Read-side enforcement on single-summary detail endpoints (only batch
  listings are gated on this branch).
- Async Guard observer wiring — config key exists (`guard_observer_enabled:
  false`), implementation is a separate work item.
- Conversation/Message RLS parity with `agent_memories`.

## Configuration reference

See `modules/cascading_config.py:get_audit_config` for the canonical defaults
and `modules/security/visibility_classifier.py` for the implementation.

Test surface: `tests/unit/security/test_visibility_classifier.py`. The unit
tests cover the pure logic without DB or LLM calls; integration tests for
the memory-store wiring need to run against the full Docker stack on `main`
(per the worktree testing note in `CLAUDE.md`).
