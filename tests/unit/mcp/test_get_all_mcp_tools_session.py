"""Regression guard for the public-discovery connection-pool deadlock.

`MCPToolDiscoveryService.get_all_mcp_tools` used to unconditionally open its
own ``SessionLocal()``. On the public discovery path that meant a single
``async def`` request held its request connection open (idle in transaction
after the ecosystem SELECT) and then synchronously checked out a SECOND pooled
connection for the per-ecosystem MCP-tool count. Under the parallel
landing-page burst this amplification drained one worker's whole pool while the
event loop was frozen inside ``pool.connect()`` waiting for a connection no
suspended coroutine could release — a self-deadlock that wedged the API.

The fix lets callers thread their existing request session in. These tests pin
the two contracts that prevent the regression:

* when a ``session`` is provided it is REUSED (no second connection) and NOT
  closed (the caller owns its lifecycle);
* when omitted, the original standalone behavior is preserved (open one private
  session, close it).

``get_all_mcp_tools`` does not touch ``self``, so we bypass ``__init__`` (which
builds the real MCP client manager) to keep this a pure unit test. ``SessionLocal``
and ``select_effective_runtime_instances`` are patched so no database is needed;
an empty instance set short-circuits to ``[]`` before any tool query runs.
"""
from unittest.mock import MagicMock, patch

from modules.mcp.tool_discovery import MCPToolDiscoveryService


def _service() -> MCPToolDiscoveryService:
    return MCPToolDiscoveryService.__new__(MCPToolDiscoveryService)


def test_reuses_provided_session_and_does_not_close_it():
    svc = _service()
    provided = MagicMock(name="request_session")

    with patch("modules.mcp.tool_discovery.SessionLocal") as session_local, patch(
        "modules.mcp.tool_discovery.select_effective_runtime_instances",
        return_value=[],
    ):
        result = svc.get_all_mcp_tools(ecosystem_id=7, session=provided)

    assert result == []
    # No SECOND pooled connection — this is the connection-amplification fix.
    session_local.assert_not_called()
    # Caller owns the session lifecycle; the callee must not close it.
    provided.close.assert_not_called()
    # The work actually ran on the caller's session.
    assert provided.query.called


def test_opens_and_closes_a_private_session_when_none_provided():
    svc = _service()
    own = MagicMock(name="private_session")

    with patch(
        "modules.mcp.tool_discovery.SessionLocal", return_value=own
    ) as session_local, patch(
        "modules.mcp.tool_discovery.select_effective_runtime_instances",
        return_value=[],
    ):
        result = svc.get_all_mcp_tools(ecosystem_id=7)

    assert result == []
    # Standalone callers are unaffected: exactly one private session, closed.
    session_local.assert_called_once()
    own.close.assert_called_once()
