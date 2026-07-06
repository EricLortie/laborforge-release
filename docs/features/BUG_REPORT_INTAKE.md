# Bug Report Intake (Report Issue)

Form-first public bug reporting on discover surfaces. Users always get a reference code without LLM; optional Admin chat enriches triage; async workers sync to the LF internal project.

## User flow

1. Click **Report issue** (footer, alpha banner, or floating FAB on discover).
2. Complete the GameTheme drawer form and submit.
3. Receive `BR-XXXX` reference code immediately (`POST /api/public/bug-report`).
4. Optionally **Talk to intake agent** when `chat_available` is true on `GET /api/public/bug-intake/agent`.
5. Admin dedupes (`find_similar_bug_reports`, `search_issues`), triages (`triage_bug_report`), and async workers file LF issues.

## Configuration

Cascades from admin ecosystem `settings.bug_intake` (seeded in `imports/packages/platform/ecosystems/admin/ecosystem.yaml`):

| Key | Default | Purpose |
|-----|---------|---------|
| `enabled` | `true` | Master switch; hides public button when false |
| `agent_slug` | `admin` | Intake agent |
| `allow_create_issue` | `false` | If false, `create_issue` stripped from chat tool surface |
| `rate_limit_per_hour` | `10` | Separate bucket from general public chat |

## Degradation behavior

| Condition | Form submit | Chat CTA |
|-----------|-------------|----------|
| LLM providers down | Works | Hidden/disabled (`chat_available: false`) |
| Platform maintenance | Works | Hidden (503 on chat initiate) |
| `interactive_chat` paused | Works | Hidden |

## Backend components

- **Form API:** `modules/api/public/catalogs.py` → `BugReportService`
- **Chat link:** `modules/api/public/chat.py` → `_link_existing_bug_report` when `extra.bug_report_id` present
- **Opening:** `modules/services/bug_report_opening_service.py` acknowledges form-backed summaries
- **Post-triage:** `modules/services/bug_report_post_triage.py` → incident review + `sync_bug_report_to_project`
- **PM sync:** `modules/services/bug_report_sync_service.py` → LF project, dedupe by reference code

## Verification (no LLM)

```bash
docker exec laborforge-dev-api-1 python scripts/verify_bug_intake_pre_reset.py
```

## Manual dev test (with LLM)

1. Open `/discover`, click Report issue, submit form.
2. Click Talk to intake agent; confirm Admin opening mentions reference code.
3. Reply with repro details; confirm `triage_bug_report` in tool trace.
4. Check `bug_reports.sync_status=synced` and LF issue contains `BR-XXXX`.

## Interaction surface manifest

`imports/packages/interaction_surfaces/bug-report/surface.yaml` documents the three-tier pattern for future surfaces (feature requests, onboarding help).
