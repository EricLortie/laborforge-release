"""Tests for the single-transaction per-server catalog swap.

``MCPToolDiscoveryService._sync_tools_to_database`` must commit the catalog
rows (upsert + delete-stale) AND the server's status/last_tool_sync flip in
ONE transaction. Before this, the status update ran in a second
session/commit: a server sitting at status=error got its fresh catalog
committed first, and availability resolution (which filters on
HEALTHY_STATUSES) racing in between still hid every one of its tools —
the agential smoke suite classified those as registry drift.

These tests exercise the sync method directly with stub tool definitions
(no MCP network round-trip) against a real instance row.
"""

from __future__ import annotations

from uuid import uuid4

import pytest

from modules.database import SessionLocal
from modules.mcp.constants import MCPServerStatus
from modules.mcp.tool_discovery import MCPToolDiscoveryService
from modules.models import (
    Ecosystem,
    MCPDiscoveredTool,
    MCPServerDefinition,
    MCPServerInstance,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture
def ecosystem(db):
    eco = Ecosystem(
        name=f"MCP-Sync-{uuid4().hex[:6]}",
        slug=f"mcp-sync-{uuid4().hex[:6]}",
        description="tool sync atomicity test eco",
        is_active=True,
        settings={},
    )
    db.add(eco)
    db.commit()
    db.refresh(eco)
    return eco


@pytest.fixture
def mcp_instance(db, ecosystem):
    """Real MCPServerInstance + minimal definition, starting at status=error
    the way a not-yet-converged post-seed instance does."""
    definition = MCPServerDefinition(
        name=f"test-server-{uuid4().hex[:6]}",
        display_name="Test MCP Server",
        description="tool sync atomicity tests",
        scope="ecosystem",
        transport_type="http",
        is_internal=True,
    )
    db.add(definition)
    db.commit()
    db.refresh(definition)

    instance = MCPServerInstance(
        definition_id=definition.id,
        ecosystem_id=ecosystem.id,
        instance_name=f"test-instance-{uuid4().hex[:6]}",
        status=MCPServerStatus.ERROR.value,
        last_error="seed-time probe failed",
        connection_config={"url": "http://test-server:1234/mcp"},
        is_active=True,
    )
    db.add(instance)
    db.commit()
    db.refresh(instance)
    return instance


def _tool_def(name: str) -> dict:
    return {
        "name": name,
        "description": f"stub tool {name}",
        "input_schema": {"type": "object", "properties": {}},
    }


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_sync_flips_status_and_catalog_together(db, mcp_instance):
    """After a sync, the instance row carries healthy status, a
    last_tool_sync stamp, and a cleared last_error — written by the same
    method (same transaction) that wrote the catalog rows."""
    service = MCPToolDiscoveryService()
    tool_name = f"atomic_tool_{uuid4().hex[:8]}"

    result = service._sync_tools_to_database(
        mcp_instance.id, [_tool_def(tool_name)]
    )

    assert result["tools_discovered"] == 1
    assert result["tools_added"] == 1

    db.expire_all()
    refreshed = db.query(MCPServerInstance).filter(
        MCPServerInstance.id == mcp_instance.id
    ).first()
    assert refreshed.status == MCPServerStatus.HEALTHY.value
    assert refreshed.last_tool_sync is not None
    assert refreshed.last_error is None

    row = db.query(MCPDiscoveredTool).filter(
        MCPDiscoveredTool.server_instance_id == mcp_instance.id,
        MCPDiscoveredTool.tool_name == tool_name,
    ).first()
    assert row is not None
    assert row.is_active is True


def test_sync_replaces_stale_tools_in_same_swap(db, mcp_instance):
    """A second sync with a different tool set removes stale rows and
    upserts the new set; the server stays healthy throughout."""
    service = MCPToolDiscoveryService()
    old_name = f"stale_tool_{uuid4().hex[:8]}"
    new_name = f"fresh_tool_{uuid4().hex[:8]}"

    service._sync_tools_to_database(mcp_instance.id, [_tool_def(old_name)])
    result = service._sync_tools_to_database(mcp_instance.id, [_tool_def(new_name)])

    assert result["tools_added"] == 1
    assert result["tools_removed"] == 1

    db.expire_all()
    names = {
        r.tool_name
        for r in db.query(MCPDiscoveredTool).filter(
            MCPDiscoveredTool.server_instance_id == mcp_instance.id
        )
    }
    assert names == {new_name}

    refreshed = db.query(MCPServerInstance).filter(
        MCPServerInstance.id == mcp_instance.id
    ).first()
    assert refreshed.status == MCPServerStatus.HEALTHY.value
