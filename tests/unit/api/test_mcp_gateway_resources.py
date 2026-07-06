"""
Unit tests for the MCP gateway resources/list and resources/read endpoints.

These endpoints are Phase 2 of the MCP UI surface — they replace the
legacy `/mcp/{server}/ui/{component}` ad-hoc proxy with proper MCP
2025-11-25 resource reads, routed through the gateway with ecosystem
auth and session header support.

The endpoints are thin: they resolve the server instance, dispatch to
`MCPClientManager.{discover_resources,read_resource}`, and return the
underlying response. We test:
  - 200 path for both endpoints
  - 400 for missing / non-ui:// uri on read_resource
  - 404 when the underlying read returns no payload
  - 502 when the client manager raises

Run via Docker:
  docker exec laborforge-dev-api-1 pytest tests/unit/api/test_mcp_gateway_resources.py -v
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from modules.api import mcp_gateway as gateway


def _make_instance(instance_id: int = 11):
    inst = MagicMock()
    inst.id = instance_id
    return inst


@pytest.fixture(autouse=True)
def _stub_dependencies():
    """Stub the ecosystem-membership and instance-resolution helpers so the
    tests can focus on the route behavior. These are exercised in their own
    integration tests."""
    with patch.object(
        gateway,
        "_resolve_server_instance",
        return_value=_make_instance(),
    ) as resolve_mock:
        yield resolve_mock


# ---------------------------------------------------------------------------
# resources/list
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_list_resources_returns_discovered_resources():
    user = MagicMock(id=1)
    db = MagicMock()

    manager = MagicMock()
    manager.discover_resources = AsyncMock(
        return_value=[
            {"uri": "ui://content/card", "mimeType": "text/html"},
            {"uri": "ui://content/form", "mimeType": "text/html"},
        ]
    )
    with patch.object(gateway, "get_mcp_client_manager", return_value=manager):
        result = await gateway.list_resources(
            server_name="content",
            mcp_session_id=None,
            ecosystem_id=42,
            db=db,
            user=user,
        )

    assert result == {
        "resources": [
            {"uri": "ui://content/card", "mimeType": "text/html"},
            {"uri": "ui://content/form", "mimeType": "text/html"},
        ]
    }
    manager.discover_resources.assert_awaited_once_with(11)


@pytest.mark.asyncio
async def test_list_resources_returns_empty_list_when_none_published():
    user = MagicMock(id=1)
    db = MagicMock()
    manager = MagicMock()
    manager.discover_resources = AsyncMock(return_value=None)
    with patch.object(gateway, "get_mcp_client_manager", return_value=manager):
        result = await gateway.list_resources(
            server_name="content",
            mcp_session_id=None,
            ecosystem_id=42,
            db=db,
            user=user,
        )
    assert result == {"resources": []}


@pytest.mark.asyncio
async def test_list_resources_wraps_manager_errors_as_502():
    user = MagicMock(id=1)
    db = MagicMock()
    manager = MagicMock()
    manager.discover_resources = AsyncMock(side_effect=RuntimeError("boom"))
    with patch.object(gateway, "get_mcp_client_manager", return_value=manager):
        with pytest.raises(HTTPException) as excinfo:
            await gateway.list_resources(
                server_name="content",
                mcp_session_id=None,
                ecosystem_id=42,
                db=db,
                user=user,
            )
        assert excinfo.value.status_code == 502


# ---------------------------------------------------------------------------
# resources/read
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_read_resource_returns_underlying_payload():
    user = MagicMock(id=1)
    db = MagicMock()
    payload = {
        "contents": [
            {
                "uri": "ui://content/card",
                "mimeType": "text/html",
                "text": "<p>hello</p>",
            }
        ]
    }
    manager = MagicMock()
    manager.read_resource = AsyncMock(return_value=payload)
    with patch.object(gateway, "get_mcp_client_manager", return_value=manager):
        result = await gateway.read_resource(
            server_name="content",
            uri="ui://content/card",
            mcp_session_id="sess-1",
            ecosystem_id=42,
            db=db,
            user=user,
        )
    assert result == payload
    manager.read_resource.assert_awaited_once_with(11, "ui://content/card")


@pytest.mark.asyncio
async def test_read_resource_rejects_non_ui_scheme():
    user = MagicMock(id=1)
    db = MagicMock()
    with patch.object(
        gateway, "get_mcp_client_manager", return_value=MagicMock()
    ):
        with pytest.raises(HTTPException) as excinfo:
            await gateway.read_resource(
                server_name="content",
                uri="https://example.org/bad",
                mcp_session_id=None,
                ecosystem_id=42,
                db=db,
                user=user,
            )
        assert excinfo.value.status_code == 400
        assert "ui://" in excinfo.value.detail


@pytest.mark.asyncio
async def test_read_resource_rejects_empty_uri():
    user = MagicMock(id=1)
    db = MagicMock()
    with patch.object(
        gateway, "get_mcp_client_manager", return_value=MagicMock()
    ):
        with pytest.raises(HTTPException) as excinfo:
            await gateway.read_resource(
                server_name="content",
                uri="",
                mcp_session_id=None,
                ecosystem_id=42,
                db=db,
                user=user,
            )
        assert excinfo.value.status_code == 400


@pytest.mark.asyncio
async def test_read_resource_404_when_manager_returns_falsy():
    user = MagicMock(id=1)
    db = MagicMock()
    manager = MagicMock()
    manager.read_resource = AsyncMock(return_value=None)
    with patch.object(gateway, "get_mcp_client_manager", return_value=manager):
        with pytest.raises(HTTPException) as excinfo:
            await gateway.read_resource(
                server_name="content",
                uri="ui://content/missing",
                mcp_session_id=None,
                ecosystem_id=42,
                db=db,
                user=user,
            )
        assert excinfo.value.status_code == 404


@pytest.mark.asyncio
async def test_read_resource_502_when_manager_raises():
    user = MagicMock(id=1)
    db = MagicMock()
    manager = MagicMock()
    manager.read_resource = AsyncMock(side_effect=RuntimeError("upstream gone"))
    with patch.object(gateway, "get_mcp_client_manager", return_value=manager):
        with pytest.raises(HTTPException) as excinfo:
            await gateway.read_resource(
                server_name="content",
                uri="ui://content/card",
                mcp_session_id=None,
                ecosystem_id=42,
                db=db,
                user=user,
            )
        assert excinfo.value.status_code == 502


# ---------------------------------------------------------------------------
# 404-semantics fix: client manager wraps "unknown resource" as success:false
# rather than raising. Browser verification on 2026-05-11 found these slip
# through as 200 because the dict body is truthy. The gateway now translates
# the success:false envelope into a real 404 (or 502 for unrecognized errors).
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_read_resource_404_on_client_manager_unknown_resource_envelope():
    user = MagicMock(id=1)
    db = MagicMock()
    manager = MagicMock()
    manager.read_resource = AsyncMock(
        return_value={
            "success": False,
            "error": "Connection error for MCP server 8 at http://mcp-content:8080/mcp/: Unknown resource: ui://content/nonexistent",
        }
    )
    with patch.object(gateway, "get_mcp_client_manager", return_value=manager):
        with pytest.raises(HTTPException) as excinfo:
            await gateway.read_resource(
                server_name="content",
                uri="ui://content/nonexistent",
                mcp_session_id=None,
                ecosystem_id=42,
                db=db,
                user=user,
            )
        assert excinfo.value.status_code == 404


@pytest.mark.asyncio
async def test_read_resource_404_on_simple_not_found_envelope():
    user = MagicMock(id=1)
    db = MagicMock()
    manager = MagicMock()
    manager.read_resource = AsyncMock(
        return_value={"success": False, "error": "Resource not found"}
    )
    with patch.object(gateway, "get_mcp_client_manager", return_value=manager):
        with pytest.raises(HTTPException) as excinfo:
            await gateway.read_resource(
                server_name="content",
                uri="ui://content/x",
                mcp_session_id=None,
                ecosystem_id=42,
                db=db,
                user=user,
            )
        assert excinfo.value.status_code == 404


@pytest.mark.asyncio
async def test_read_resource_502_on_other_success_false_errors():
    """Non-404 errors in the success:false envelope stay as 502 — the gateway
    reached the server but the server reported a problem we don't recognize
    as a missing resource."""
    user = MagicMock(id=1)
    db = MagicMock()
    manager = MagicMock()
    manager.read_resource = AsyncMock(
        return_value={"success": False, "error": "Permission denied"}
    )
    with patch.object(gateway, "get_mcp_client_manager", return_value=manager):
        with pytest.raises(HTTPException) as excinfo:
            await gateway.read_resource(
                server_name="content",
                uri="ui://content/x",
                mcp_session_id=None,
                ecosystem_id=42,
                db=db,
                user=user,
            )
        assert excinfo.value.status_code == 502
        assert "Permission denied" in excinfo.value.detail
