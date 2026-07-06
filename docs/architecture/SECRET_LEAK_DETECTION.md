# Secret-leak detection — Guard runbook

## What this system protects against

LaborForge stores credentials it *intentionally* receives (via
`config/agent_bindings.yaml`, the connected-accounts flow, OAuth)
in `UnifiedCredentialService` — encrypted at rest, never plaintext
in any JSONB column or API response. That's PR #426's contract.

The dual problem this system handles: credentials that end up in
the database **unintentionally**. The user pastes a Gmail app-password
into a chat to set up a binding. An agent dictates an OpenAI key
back to itself while debugging. A workflow logs a JWT in a memory
chunk. A federation message includes a session token in plaintext.

These aren't intentional credential storage. They're operational
noise — but they're real credentials sitting in `messages.content`,
`agent_memories.content`, `log_entries.message`, etc. — visible to
anyone with read access to those tables.

The pipeline detects, alerts, and scrubs:

1. **Scanner** (`modules.tasks.secret_leak_scan.scan_for_secret_leaks`)
   runs every hour via Celery beat. Walks recent rows, calls the
   pure-function detector, opens `SecretLeakAlert` rows for
   credential-shaped material.
2. **Notification surface**
   (`SecretLeakNotificationService.fire_alert_notifications`) surfaces
   each new alert to ecosystem admins + platform superusers. Priority
   = high / normal / low based on detection confidence.
3. **Triage tools** on the security MCP server let Guard (and any
   other agent with the right MCP permissions) review and resolve
   alerts — either by **scrubbing** (moving the credential to the
   encrypted `leak_intake` namespace + replacing the source-row span
   with an opaque token) or **dismissing** (false positive).

## Triage flow for Guard

### Step 1: List open alerts

```
list_secret_leaks(ecosystem_id=<id>, status="open", limit=50)
```

Returns the alerts the auditor agent should look at. Useful filters:

- `suspected_shape="gmail_app_password"` — see just one detection class.
- `min_confidence=0.9` — only the high-precision shapes; safe to
  auto-scrub.
- `status="all"` — include scrubbed + dismissed for audit lookback.

The response carries the preview (`first4…last4`) but never the raw
secret. Guard reads the detection metadata to decide.

### Step 2: Decide scrub vs. dismiss

Each alert carries enough metadata to triage without seeing the
secret:

- **`suspected_shape`** — what shape fired.
- **`confidence`** — 0..1 hint.
- **`detector_note`** — short human-readable description (e.g.,
  "16-char lowercase, 4-group app-password layout", "sk-ant-
  provider prefix").
- **`preview`** — `first4…last4` of the matched value.
- **`source.table` / `source.id` / `source.column`** — where the
  detection was found.

Decision rules Guard should apply:

| Shape | Confidence | Default action |
|---|---|---|
| `anthropic_key`, `openrouter_key`, `slack_*_token`, `private_key_pem`, `google_oauth_access_token` | ≥0.99 | Scrub. Provider-specific prefixes mean very low false-positive risk. |
| `openai_key`, `jwt` | ≥0.95 | Scrub. Distinctive shape; check preview against legitimate public test tokens. |
| `gmail_app_password`, `url_embedded_credentials`, `sk_prefix_api_key` | ≥0.85 | Scrub by default, but dismiss if the source row context indicates documentation (e.g., a `.example` file walkthrough). |
| `contextual_password_line`, `contextual_api_key_line` | ~0.70 | Read the source row. If the value looks like a real credential, scrub. If it's a placeholder (`password: changeme`), dismiss. |

### Step 3: Scrub

```
scrub_secret_leak(alert_id=<id>, action="scrub", reason="<optional>")
```

What happens:

1. The matched span is extracted from the source row.
2. The value is stored in `UnifiedCredentialService` under
   `cred:leak_intake:leak-<alert_id>-<short_uuid>` (api_key shape).
3. The source row's content is rewritten with an opaque
   `<<secret:leak_intake/leak-<alert_id>-<short_uuid>>>` token at the
   matched span.
4. The alert row transitions `open → scrubbed` with the credential
   pointer recorded.
5. The notification is archived.

The original plaintext is gone from the source row. If the
credential is real and legitimately needed (rotating it on the
upstream service, for instance), an operator can fetch it via:

```python
from modules.services.credential_service import UnifiedCredentialService
svc = UnifiedCredentialService(db, ecosystem_id=<id>)
cred = svc.get_credential(
    namespace="leak_intake",
    identifier="leak-<alert_id>-<short_uuid>",
    expected_shape="api_key",
)
# cred["api_key"] is the recovered value
```

### Step 4: Dismiss (false positive)

```
scrub_secret_leak(alert_id=<id>, action="dismiss", reason="<required>")
```

`reason` is required — Guard must articulate why the detection
isn't real. Common dismissal reasons:

- "Public Slack channel id, not a bot token."
- "Documentation walkthrough in a .example file."
- "Placeholder value in a test fixture, not a real credential."
- "Truncated example in an error message."

The source row is left untouched. The alert transitions
`open → dismissed`. Notification is archived. Reason is logged for
later audit lookback ("are we getting too many false positives on
shape X?").

## Failure modes Guard should handle

### `source_text_drift`

The source row was edited between when the scanner saw it and when
the scrub ran. The span no longer aligns with the original match
— scrubbing at those offsets would corrupt unrelated content.

**Action**: Dismiss with reason like
`"source row edited after detection; let next scanner pass re-detect"`.
The next hourly scan will re-detect if the secret is still present.

### `source_row_vanished`

The row the alert referenced is gone (deleted between scan and
resolution).

**Action**: Dismiss with reason `"source row deleted"`. The detection
moved out of scope.

### `unsupported_source_table`

Phase 2 will expand scan targets to `agent_memories`, `log_entries`,
nested JSONB fields. Phase 1 only knows how to scrub `messages.content`.
If a future scanner generation opens alerts on tables this Guard
generation can't scrub, the tool returns this error.

**Action**: Bump the scrubber's `_SOURCE_HANDLERS` dispatch table
(code change, not Guard's job). Leave the alert open until the
handler ships.

### `already_resolved`

Two operators raced — one already scrubbed or dismissed. The terminal
guard refused the second action.

**Action**: Re-fetch the alert with `list_secret_leaks` and confirm
the resolution shape matches what Guard intended. Done.

## When the scanner gets too noisy

If `list_secret_leaks(ecosystem_id=<id>, status="open")` returns a
huge backlog suddenly:

1. **Group by shape.** A regex with a wide false-positive blast
   radius will dominate one shape:
   ```
   list_secret_leaks(suspected_shape="contextual_password_line", limit=500)
   ```
2. **Sample 10 hits, read the source rows.** If 9/10 are clearly
   false positives, the regex is too loose. File a ticket against
   `modules/services/secret_detector.py`.
3. **Mass-dismiss with a per-shape reason** while the regex is being
   tuned. The audit log will surface "we dismissed 50 of shape X
   in one hour" as a signal the pattern needs work.

## When the scanner is too quiet

If you expect a recent leak but no alert opened:

1. **Confirm the row is within the lookback window** (default 2 hours
   for the hourly scanner). Older rows aren't re-scanned.
2. **Check the detection set.** If the leaked credential isn't one
   of the shapes in `KNOWN_SHAPES`, no detection fires. File a
   ticket to add the shape.
3. **Confirm the row has an `ecosystem_id` via its parent
   conversation.** System / cross-tenant rows (no ecosystem_id)
   are skipped in phase 1 — alerts are always tenant-scoped.
4. **Trigger a manual scan** if needed:
   ```bash
   docker exec laborforge-dev-api-1 python -c "
   from modules.database import SessionLocal
   from modules.tasks.secret_leak_scan import run_secret_leak_scan
   db = SessionLocal()
   try:
       result = run_secret_leak_scan(db, lookback_hours=24)
       print(result.to_dict())
   finally:
       db.close()
   "
   ```

## Phase 2 follow-ups (deliberate, not gaps)

- **Auto-scrub for confidence ≥ 0.99 shapes.** After we see how the
  high-precision detectors behave on real corpora, the highest-
  confidence shapes can scrub themselves without operator approval.
  Requires an opt-in flag at the ecosystem level.
- **Expand scan targets.** `agent_memories.content`, `log_entries.message`,
  `messages.message_metadata` JSONB nested fields. Adding each is a
  per-table handler in `_SOURCE_HANDLERS` plus updates to the
  scanner's table iteration.
- **Shape-agnostic entropy heuristics.** Catches novel credential
  formats but generates many false positives. Worth doing once the
  high-precision-shape false-positive baseline is known.
- **Vector-store re-embed.** A scrubbed message body still has its
  original embedding in ChromaDB carrying the secret. Re-embed
  pipeline addresses this.
- **REST endpoints** at `/api/security/secret-leaks/{id}/scrub` and
  `/dismiss` for the operator UI. The MCP tools are complete; the
  REST surface is a thin wrapper that's a follow-up.
