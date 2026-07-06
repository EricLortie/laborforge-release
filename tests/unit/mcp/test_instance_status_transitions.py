"""Tests for the shared unreachability status transition.

``demote_unreachable_instance`` is the single guard used by the health
monitor, the client manager's connection-error path, and the tool-discovery
failure paths when a reachability signal fails for an MCP instance.

The contract under test:

  * An instance WITH discovered catalog rows demotes to ``active`` — still
    inside HEALTHY_STATUSES, so ``get_tools_for_agent`` keeps surfacing its
    catalog. A transient probe failure must not flap whole catalogs out of
    visibility (the smoke suite saw those tools as registry drift because
    they appeared in neither the available list nor the exclusions list).
  * An instance WITHOUT catalog rows demotes to ``error`` — nothing to
    hide, and the loud status feeds the integrity checks.
  * ``last_error`` / ``last_health_check`` are recorded either way.

Sustained outages are out of scope here: the circuit breaker DISABLEs the
instance after consecutive failures, which removes the catalog from
visibility deliberately.
"""

from __future__ import annotations

from uuid import uuid4

import pytest

from modules.database import SessionLocal
from modules.mcp.constants import HEALTHY_STATUSES, MCPServerStatus
from modules.mcp.instance_status import demote_unreachable_instance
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
        name=f"MCP-Status-{uuid4().hex[:6]}",
        slug=f"mcp-status-{uuid4().hex[:6]}",
        description="instance status transition test eco",
        is_active=True,
        settings={},
    )
    db.add(eco)
    db.commit()
    db.refresh(eco)
    return eco


@pytest.fixture
def mcp_instance(db, ecosystem):
    """Real MCPServerInstance + minimal definition for the FK."""
    definition = MCPServerDefinition(
        name=f"test-server-{uuid4().hex[:6]}",
        display_name="Test MCP Server",
        description="instance status transition tests",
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
        status=MCPServerStatus.HEALTHY.value,
        connection_config={"url": "http://test-server:1234/mcp"},
        is_active=True,
    )
    db.add(instance)
    db.commit()
    db.refresh(instance)
    return instance


def _add_catalog_row(db, instance) -> MCPDiscoveredTool:
    tool = MCPDiscoveredTool(
        server_instance_id=instance.id,
        tool_name=f"test_tool_{uuid4().hex[:8]}",
        description="status transition test tool",
        input_schema={"type": "object", "properties": {}},
        is_active=True,
    )
    db.add(tool)
    db.commit()
    db.refresh(tool)
    return tool


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_demote_with_catalog_keeps_visibility(db, mcp_instance):
    """A reachability failure on a server WITH discovered tools must land on
    a status that keeps the catalog visible (active ∈ HEALTHY_STATUSES)."""
    _add_catalog_row(db, mcp_instance)

    new_status = demote_unreachable_instance(
        db, mcp_instance, "connect timeout", reason="health check failed"
    )
    db.commit()
    db.refresh(mcp_instance)

    assert new_status == MCPServerStatus.ACTIVE.value
    assert mcp_instance.status == MCPServerStatus.ACTIVE.value
    assert mcp_instance.status in HEALTHY_STATUSES
    assert mcp_instance.last_error == "connect timeout"
    assert mcp_instance.last_health_check is not None


def test_demote_without_catalog_marks_error(db, mcp_instance):
    """With no catalog rows there is nothing to hide — demote to error so
    integrity checks and recovery see the instance loudly."""
    new_status = demote_unreachable_instance(
        db, mcp_instance, "connection refused"
    )
    db.commit()
    db.refresh(mcp_instance)

    assert new_status == MCPServerStatus.ERROR.value
    assert mcp_instance.status == MCPServerStatus.ERROR.value
    assert mcp_instance.status not in HEALTHY_STATUSES
    assert mcp_instance.last_error == "connection refused"


def test_demote_is_idempotent_for_catalog_servers(db, mcp_instance):
    """Repeated transient failures keep the server at active (no ratchet
    toward error while the catalog exists)."""
    _add_catalog_row(db, mcp_instance)

    for attempt in range(3):
        new_status = demote_unreachable_instance(
            db, mcp_instance, f"blip {attempt}"
        )
        db.commit()
        assert new_status == MCPServerStatus.ACTIVE.value

    db.refresh(mcp_instance)
    assert mcp_instance.status == MCPServerStatus.ACTIVE.value
    assert mcp_instance.last_error == "blip 2"
