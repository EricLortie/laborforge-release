# First 5 Minutes Runbook (Admin Agent)

**Audience:** Admin Agent + on-call operators  
**Status:** Shipped reference — June 2026

Use this when something looks broken or “stuck” and you need a fast, evidence-based diagnosis.

### 0) Decide the context

- If this is a **public/anonymous** interaction: avoid high-impact actions; gather evidence first.
- If this is **internal ops**: use diagnostics tools and document results.

### 1) Check integrity first (fastest signal)

- Open **Admin → Integrity** (or use integrity tooling if available).
- If integrity reports a WARN/FAIL, note which checks are failing and the “Details” payload.

### 2) Check MCP health (tool substrate)

Common failure pattern: agents “can’t do anything” because tool discovery or MCP calls are failing.

- Go to **Settings → MCP Servers** (platform scope when appropriate).
- For any instance in error:
  - Inspect `last_error`, `last_tool_sync`, and recent logs/tool calls.
  - Run **Sync Tools** for the specific instance (or Force Discovery if needed).

If MCP is unhealthy, most “agent failures” are downstream symptoms.

### 3) Check quota + scheduler (autonomy substrate)

Common failure pattern: tasks pile up because autonomy is throttled.

- Look for concurrency/quotas:
  - “Concurrency limit reached” should usually be a **defer/reschedule** condition, not a fatal error.
- If many tasks fire at once after a reset:
  - Expect jitter to spread execution (if configured).
  - Identify whether failures are real (exceptions) vs throttling/backoff.

### 3.5) Tooling readiness quick check (launch gate)

Use this when validating "ready for agents to be active again."

- Confirm external tool surface resolves:
  - `/api/external/tools/available` returns a stable, non-empty list for a known test token.
- Confirm execution path works:
  - execute one low-risk diagnostic tool (for example a health/info read tool), verify success and deterministic payload shape.
- Confirm permission enforcement:
  - test one allowed tool and one intentionally denied tool; denied must fail with an authorization/permission response.
- Confirm no stale discovery symptoms:
  - if "tool not found" appears for known healthy tools, force MCP sync and retest once before escalating.
- Confirm autonomy substrate:
  - scheduler + workers are healthy and due-task polling is running (no silent backlog growth).

### 4) Check recent logs and timeline

Goal: find the first real error in the chain.

- Filter logs by category:
  - `mcp`: tool discovery/call failures
  - `task`: scheduler/autonomy issues
  - `system`: import errors, migrations, runtime exceptions
- Prefer “first failure” timestamps; later failures may be cascading symptoms.

### 5) Create one canonical incident record

To prevent duplicate effort:

- If an incident already exists, **extend it** (add an update) rather than creating a parallel report.
- Otherwise create a single incident report with:
  - what failed, when, impact
  - evidence (logs, integrity details)
  - root cause hypothesis (if supported by evidence)
  - remediation steps taken + next steps

### 6) After stabilization

- Save a short “institutional memory” note pointing to the canonical report and the final remediation.
- If this is a recurring pattern, add a small checklist to `TROUBLESHOOTING_GUIDE.md`.
- For heartbeat/action-awareness incidents, also update `AGENT_HEARTBEAT_AND_ACTION_AWARENESS.md`.
