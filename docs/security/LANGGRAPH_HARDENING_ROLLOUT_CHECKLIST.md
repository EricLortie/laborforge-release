# LangGraph Hardening Rollout Checklist

This checklist covers operational verification for the LangGraph chat/workflow hardening changes.

## Required production defaults

- Ensure `ENVIRONMENT=production`.
- Do not set `MCP_PERMISSION_ALLOW_MISSING_CONTEXT` in production.
- Do not set `MCP_DISCOVERY_FAIL_OPEN` in production.

## New safety behaviors to validate

- Workflow APIs require request-scoped `X-Ecosystem-ID` membership context (no implicit admin fallback).
- Conversation and public streaming endpoints return sanitized client-facing errors with reference IDs.
- MCP permission checks deny execution when agent/server context is missing (unless explicit compatibility flag is enabled).
- MCP tool discovery/config scanning fails closed in production when scanner/config checks fail.
- Anonymous public tool surfacing is allowlist-driven and blocks unclassified tools.
- Tier 0 deterministic security checks run consistently across:
  - Authenticated message endpoint
  - Authenticated streaming endpoint
  - Public streaming endpoint

## Verification commands (Docker)

Run from the API container:

```bash
pytest tests/unit/api/test_chat_error_sanitization.py \
  tests/unit/mcp_framework/test_tool_execution_permissions.py \
  tests/unit/mcp_framework/test_tool_surfacing.py \
  tests/unit/conversations/test_public_anonymous_tool_policy.py \
  tests/unit/security/test_chat_gate.py \
  tests/integration/api/test_multitenant_authorization_hardening.py -v --tb=short
```

## Rollback toggles (temporary only)

Use only for emergency compatibility while investigating failures:

- `MCP_PERMISSION_ALLOW_MISSING_CONTEXT=true`
- `MCP_DISCOVERY_FAIL_OPEN=true`

Both toggles intentionally weaken protections and must be removed after incident mitigation.
