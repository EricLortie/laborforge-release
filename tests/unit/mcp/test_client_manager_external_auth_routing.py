"""Tests for `_build_mcp_request_headers` — the auth-type-aware header builder.

This helper is the fix for a historical bug where every discovery / probe
function in the MCP client manager short-circuited to the internal-system
JWT path (signed with INTERNAL_SERVICE_JWT_SECRET). That works against
the ~46 platform-internal MCP servers (auth_type='none') whose middleware
accepts laborforge-system JWTs, but silently fails against any external
integration whose server validates with its own secret.

The symptom on liminal-mcp:
    SecurityTokenSignatureKeyNotFoundException
    IDX10503: Signature validation failed. Token does not have a kid.
1493 such failures in one hour while discovery returned zero tools and
the instance got stuck in error state.

These tests pin the contract:

  - external auth_types (shared_secret_jwt, oauth, api_key) → go through
    the AuthMinter dispatcher (get_mcp_auth_headers).
  - internal auth_type (none, or unknown) → use the legacy
    laborforge-system JWT path.
  - tenant context headers (X-Ecosystem-ID, X-Platform-Scope) attached
    on both paths.

Integration coverage (the full discover-against-liminal loop) lives in
tests/integration/mcp/ since it requires a live external server.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from modules.mcp.client_manager import MCPClientManager


@pytest.fixture
def manager():
    """Construct a manager without invoking its expensive __init__."""
    # __init__ wires up locks/registries that we don't need for this
    # helper's unit-test surface. Sidestepping __init__ keeps the test
    # narrow to the routing logic.
    return MCPClientManager.__new__(MCPClientManager)


def _patch_db(server_id: int, auth_type: str, definition_id: int = 42):
    """Patch SessionLocal so the helper sees a server with the given auth_type."""
    server = SimpleNamespace(id=server_id, definition_id=definition_id, secrets={"X": "y"})
    definition = SimpleNamespace(id=definition_id, name=f"fake-{auth_type}", auth_type=auth_type)

    def make_query():
        q = MagicMock()
        q.filter.return_value = q
        # Two different first() returns: first call returns server, second returns definition
        q.first.side_effect = [server, definition]
        return q

    session = MagicMock()
    session.query.return_value = make_query()
    session.close = MagicMock()
    return session, server, definition


class TestExternalAuthRouting:
    """Servers with auth_type in {shared_secret_jwt, oauth, api_key} must
    receive Authorization from the AuthMinter, not from the internal JWT."""

    @pytest.mark.parametrize("auth_type", ["shared_secret_jwt", "oauth", "api_key"])
    def test_external_auth_uses_minter(self, manager, auth_type):
        session, _, _ = _patch_db(server_id=48, auth_type=auth_type)
        with patch("modules.mcp.client_manager.SessionLocal", return_value=session):
            with patch("modules.mcp.client_manager.get_mcp_auth_headers") as mock_minter:
                mock_minter.return_value = {"Authorization": f"Bearer minter-{auth_type}-token"}
                headers = manager._build_mcp_request_headers(
                    server_id=48, ecosystem_id=8, is_platform_server=False,
                    subject="tool-discovery", scopes=["tools:discover"],
                )

        assert headers["Authorization"] == f"Bearer minter-{auth_type}-token"
        assert headers["X-Ecosystem-ID"] == "8"
        assert headers["X-Platform-Scope"] == "false"
        # Critical: the internal-JWT path was NOT taken
        mock_minter.assert_called_once()

    def test_external_minter_returns_empty_logs_warning(self, manager, caplog):
        """When the minter returns no Authorization (misconfigured manifest),
        the helper logs a clear warning so the operator knows where to look."""
        session, _, _ = _patch_db(server_id=48, auth_type="shared_secret_jwt")
        with patch("modules.mcp.client_manager.SessionLocal", return_value=session):
            with patch("modules.mcp.client_manager.get_mcp_auth_headers", return_value={}):
                with caplog.at_level("WARNING"):
                    headers = manager._build_mcp_request_headers(
                        server_id=48, ecosystem_id=8, is_platform_server=False,
                        subject="tool-discovery", scopes=["tools:discover"],
                    )

        assert "Authorization" not in headers
        assert any("got no Authorization header from the minter" in r.message for r in caplog.records)


class TestInternalAuthRouting:
    """Internal/platform servers (auth_type='none') keep the historical
    laborforge-system JWT path — backwards-compatible behaviour."""

    @pytest.mark.parametrize("auth_type", ["none", "", None, "unrecognized"])
    def test_internal_auth_uses_system_jwt(self, manager, auth_type):
        session, _, _ = _patch_db(server_id=1, auth_type=auth_type or "none")
        with patch("modules.mcp.client_manager.SessionLocal", return_value=session):
            with patch("modules.mcp.client_manager.get_mcp_auth_headers") as mock_minter, \
                 patch("modules.api.internal_auth.generate_internal_jwt", return_value="sys-jwt-stub"):
                headers = manager._build_mcp_request_headers(
                    server_id=1, ecosystem_id=1, is_platform_server=True,
                    subject="tool-discovery", scopes=["tools:discover"],
                )

        assert headers["Authorization"] == "Bearer sys-jwt-stub"
        assert headers["X-Ecosystem-ID"] == "1"
        assert headers["X-Platform-Scope"] == "true"
        # Critical: minter was NOT called for internal servers
        mock_minter.assert_not_called()


class TestMissingServerOrDefinition:
    """Defensive: if the server row or definition is gone, fall back to
    the internal JWT path. Better to fail loudly with auth headers than
    silently with no auth headers — the request will still 401 if the
    target needs external auth, but at least the logs will show it."""

    def test_missing_server_falls_back_to_internal(self, manager):
        session = MagicMock()
        q = MagicMock()
        q.filter.return_value = q
        q.first.return_value = None
        session.query.return_value = q
        session.close = MagicMock()

        with patch("modules.mcp.client_manager.SessionLocal", return_value=session):
            with patch("modules.api.internal_auth.generate_internal_jwt", return_value="fallback-jwt"):
                headers = manager._build_mcp_request_headers(
                    server_id=999, ecosystem_id=1, is_platform_server=False,
                    subject="tool-discovery", scopes=["tools:discover"],
                )
        assert headers["Authorization"] == "Bearer fallback-jwt"
