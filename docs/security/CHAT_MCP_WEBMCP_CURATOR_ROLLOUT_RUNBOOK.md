# Chat + MCP + WebMCP + Curator Rollout Runbook

## Scope

This runbook covers the completion rollout for:

- game-chat stream completion/cancel determinism
- canonical MCP frontend contract at `/api/mcp/{server}/*`
- UI command execution bridge from streamed tool outputs
- WebMCP public-surface filtering/cache coherency
- curator tenant guards, enqueue idempotency, and execution claim hardening

## Contract Changes

- Stream completion:
  - `streaming_complete` is the canonical completion signal.
  - transport-close remains fallback only.
  - duplicate finalization is suppressed in `StreamingChatHandler`.
- MCP-UI/frontend transport:
  - canonical base path is `/api/mcp`.
  - implemented endpoints include:
    - `POST /api/mcp/{server}/initialize`
    - `DELETE /api/mcp/session`
    - `GET /api/mcp/{server}/tools/list`
    - `GET /api/mcp/{server}/tasks/get/{taskId}`
    - `GET /api/mcp/{server}/tasks/result/{taskId}`
    - `POST /api/mcp/{server}/tasks/cancel/{taskId}`
    - `POST /api/mcp/{server}/resources/subscribe`
    - `POST /api/mcp/{server}/resources/unsubscribe`
    - `GET /api/mcp/{server}/resources/stream`
- WebMCP gateway:
  - only public ecosystems/content/social visibility are surfaced.
  - error payloads are sanitized (no raw exception details).
- Curator:
  - direct analyze API now requires authenticated ecosystem membership/superuser.
  - direct analyze conversation must match requested ecosystem.
  - enqueue task id is deterministic per conversation/message pair.
  - scheduler execution now atomically claims tasks before running.

## Validation Checklist

- Chat stream behavior
  - verify one agent finalization per streamed turn.
  - verify cancel aborts active request and removes placeholder state.
- MCP UI
  - initialize/load tools from `/api/mcp/{server}` succeeds with auth headers.
  - task poll/cancel endpoints resolve (no endpoint drift).
- WebMCP
  - public tools call `/api/public/*` or the public discovery endpoints under `/api/discover/*` for workflow/job catalogs.
  - gateway tool responses do not include non-public ecosystem/content.
  - cache invalidates when auth state changes.
  - `WebMCPBridge.getToolNames()` / `getToolCount()` reflect the filtered tool set actually registered for the current route.
  - `UIControlServer.navigate_to_page` only accepts normalized paths that match the approved route whitelist (`/discover`, `/share`, `/login`, `/my`, `/ecosystem/:slug/*`, `/status`, `/dashboard`).
- Curator
  - cross-ecosystem analyze attempts are denied.
  - duplicate enqueue for same source message does not create duplicate tasks.
  - hidden curator transcript messages still hydrate sidebar/context artifacts.

## Targeted Tests

- `tests/unit/mcp_framework/test_webmcp_catalog_consistency.py`
- `tests/unit/mcp_servers/test_ui_control_screenshot.py`
- `frontend/src/webmcp/__tests__/WebMCPBridge.test.ts`
- `frontend/src/webmcp/__tests__/useUIControl.test.ts`
- `tests/unit/conversations/test_public_anonymous_tool_policy.py`
- `tests/unit/mcp_framework/test_tool_execution_permissions.py`

## Operational Notes

- If MCP tool surfaces appear empty:
  - check server instance enabled state and discovered tools for the resolved server instance.
  - verify user ecosystem membership context and `X-Ecosystem-ID`.
- If curator artifacts are missing:
  - check task status for deterministic `curator_artifacts_{conversation_id}_{source_message_id}`.
  - verify hidden curator message (`display_hints.hide_in_transcript=true`) contains `artifacts`.
