"""
Authorization denials must be audited at a chokepoint (Phase B hardening).

AUTHZ_ACCESS_DENIED was defined and registered but never emitted anywhere, so a
403 produced only a generic 'Client error' warning with no
who-was-denied-what-on-which semantics. LoggingMiddleware is the one place that
sees the final status of every request; these tests lock that a 403 emits a
structured AUTHZ_ACCESS_DENIED row and that the emission can never break the
response.
"""

from unittest.mock import AsyncMock, patch

import pytest
from starlette.requests import Request

from modules.middleware import _emit_access_denied_audit, _coerce_int


def _make_request(path="/api/agents", method="GET", state=None) -> Request:
    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "headers": [],
        "state": dict(state or {}),
    }
    return Request(scope)


def test_coerce_int_handles_str_none_and_garbage():
    assert _coerce_int("42") == 42
    assert _coerce_int(None) is None
    assert _coerce_int("not-a-number") is None


@pytest.mark.asyncio
async def test_403_emits_structured_authz_denied_row():
    from modules.security.audit_service import SecurityEventType

    request = _make_request(path="/api/agents/9", method="DELETE", state={"auth_user_id": 42})
    with patch(
        "modules.security.audit_service.SecurityAudit.log", new=AsyncMock()
    ) as mock_log:
        await _emit_access_denied_audit(request, 403, "42", "7")

    mock_log.assert_awaited_once()
    kwargs = mock_log.await_args.kwargs
    assert kwargs["event_type"] == SecurityEventType.AUTHZ_ACCESS_DENIED
    assert kwargs["user_id"] == 42          # validated actor, coerced to int
    assert kwargs["ecosystem_id"] == 7
    assert kwargs["resource_type"] == "http_endpoint"
    assert kwargs["resource_id"] == "/api/agents/9"
    assert kwargs["outcome"] == "failure"
    assert kwargs["details"]["method"] == "DELETE"
    assert kwargs["details"]["status_code"] == 403


@pytest.mark.asyncio
async def test_emission_is_best_effort_and_never_raises():
    request = _make_request()
    with patch(
        "modules.security.audit_service.SecurityAudit.log",
        new=AsyncMock(side_effect=RuntimeError("audit backend down")),
    ):
        # Must swallow the error — auditing can never break the request path.
        await _emit_access_denied_audit(request, 403, None, None)


@pytest.mark.asyncio
async def test_anonymous_denial_records_no_actor():
    request = _make_request()
    with patch(
        "modules.security.audit_service.SecurityAudit.log", new=AsyncMock()
    ) as mock_log:
        await _emit_access_denied_audit(request, 403, None, None)
    assert mock_log.await_args.kwargs["user_id"] is None
