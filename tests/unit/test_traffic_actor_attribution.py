"""
Traffic/audit actor attribution (Phase A hardening).

The actor recorded in request/traffic logs must come from the *validated*
principal stamped onto request.state by the auth dependency — never the inbound
X-User-ID header, which is unauthenticated at the middleware layer and therefore
forgeable by any external client. These tests lock that security property so a
future refactor can't silently reintroduce header-trust.
"""

from types import SimpleNamespace

from starlette.requests import Request

from modules.middleware import _resolve_actor_user_id
from modules.api.auth import _stamp_authenticated_actor


def _make_request(headers=None, state=None) -> Request:
    raw_headers = [
        (k.lower().encode("latin-1"), v.encode("latin-1"))
        for k, v in (headers or {}).items()
    ]
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/agents",
        "headers": raw_headers,
        "state": dict(state or {}),
    }
    return Request(scope)


def test_actor_is_none_before_auth_runs():
    """No validated principal yet -> no actor (honest absence)."""
    request = _make_request()
    assert _resolve_actor_user_id(request) is None


def test_spoofable_x_user_id_header_is_ignored():
    """A client-supplied X-User-ID must NOT become the logged actor."""
    request = _make_request(headers={"X-User-ID": "999999"})
    assert _resolve_actor_user_id(request) is None


def test_validated_principal_on_state_is_used():
    """Once auth stamps request.state, that id is the actor."""
    request = _make_request(state={"auth_user_id": 42})
    assert _resolve_actor_user_id(request) == "42"


def test_validated_principal_wins_over_spoofed_header():
    """State (validated) is authoritative even if a header is also present."""
    request = _make_request(
        headers={"X-User-ID": "999999"},
        state={"auth_user_id": 42},
    )
    assert _resolve_actor_user_id(request) == "42"


def test_stamp_authenticated_actor_records_validated_user():
    """The auth chokepoint records id + superuser flag on request.state."""
    request = _make_request()
    user = SimpleNamespace(id=7, is_superuser=True)

    _stamp_authenticated_actor(request, user)

    assert request.state.auth_user_id == 7
    assert request.state.auth_is_superuser is True
    assert _resolve_actor_user_id(request) == "7"


def test_stamp_authenticated_actor_never_raises_on_bad_user():
    """Stamping is best-effort and must never break the auth path."""
    request = _make_request()
    # A user-like object whose id can't be coerced to int must be swallowed.
    _stamp_authenticated_actor(request, SimpleNamespace(id=object(), is_superuser=False))
    assert _resolve_actor_user_id(request) is None
