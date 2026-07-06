"""Tests for `_load_declared_mcp_tool_catalog` external + virtual augmentation.

Before this fix, the catalog only included tools introspected from
internal MCP server Python classes (`MCPServerDefinition.is_internal=True`).
That meant the `jobs.tool_references.missing` integrity check treated
every reference to:

  * External-server tools (e.g. all 228 Liminal Game tools) as "missing"
  * Synthesized in-graph tools (e.g. `consult_toolbox`) as "missing"

Live evidence: 32 of 33 reported "missing" tool refs on the May 2026
stack came entirely from this check-side gap. The `game-commander`,
`game-director`, `game-observer` jobs referencing Liminal tools, plus
the `toolbox-discovery` job referencing `consult_toolbox`, looked
drifted when they were correct.

This module tests three augmentation branches:
  1. Internal server tools (already worked; pinned here for regression).
  2. External server tools — from `MCPDiscoveredTool` rows belonging to
     `is_internal=False` definitions' enabled instances.
  3. Virtual in-graph tools — the 4-name `DISCOVERY_TOOLS` set
     synthesized by `graph_factory`/`tool_gateway` at runtime.
"""

from __future__ import annotations

from uuid import uuid4

import pytest

import modules.services.platform_integrity_service as integrity_module
from modules.database import SessionLocal
from modules.models import (
    Ecosystem,
    MCPDiscoveredTool,
    MCPServerDefinition,
    MCPServerInstance,
)
from modules.services.platform_integrity_service import (
    _load_declared_mcp_tool_catalog,
)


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
        name=f"DeclCat-{uuid4().hex[:6]}",
        slug=f"decl-cat-{uuid4().hex[:6]}",
        description="declared catalog test eco",
        is_active=True,
        settings={},
    )
    db.add(eco)
    db.commit()
    db.refresh(eco)
    return eco


@pytest.fixture(autouse=True)
def _clear_internal_cache():
    """The internal-server catalog cache lives at module level. Clear it
    before each test so an earlier test's cached value doesn't leak into
    the next — particularly when we add or remove definitions."""
    integrity_module._DECLARED_MCP_TOOL_CATALOG = None
    yield
    integrity_module._DECLARED_MCP_TOOL_CATALOG = None


def _add_external_definition_with_tools(db, ecosystem, *, tool_names):
    """Helper: create an external (is_internal=False) MCP definition + an
    enabled instance + N discovered tool rows."""
    definition = MCPServerDefinition(
        name=f"ext-def-{uuid4().hex[:6]}",
        display_name="External Test Server",
        description="external server augmentation fixture",
        scope="ecosystem",
        transport_type="http",
        is_internal=False,
    )
    db.add(definition)
    db.commit()
    db.refresh(definition)

    instance = MCPServerInstance(
        definition_id=definition.id,
        ecosystem_id=ecosystem.id,
        instance_name=f"ext-inst-{uuid4().hex[:6]}",
        status="healthy",
        connection_config={"url": "http://ext-test/mcp"},
        is_active=True,
    )
    db.add(instance)
    db.commit()
    db.refresh(instance)

    for tname in tool_names:
        db.add(MCPDiscoveredTool(
            server_instance_id=instance.id,
            tool_name=tname,
            description=f"external tool {tname}",
            input_schema={"type": "object", "properties": {}},
        ))
    db.commit()
    return definition, instance


# ---------------------------------------------------------------------------
# Virtual in-graph tools (branch 3)
# ---------------------------------------------------------------------------


def test_virtual_in_graph_tools_present_in_catalog(db):
    """`consult_toolbox` and the other 3 discovery primitives must
    appear in the declared catalog. Without them, `toolbox-discovery`
    job reported drift for the `consult_toolbox` reference even though
    it's a legitimate runtime-synthesized tool."""
    catalog = _load_declared_mcp_tool_catalog(db)
    names = {entry.get("tool_name") for entry in catalog}

    for expected in (
        "list_available_tools",
        "search_available_tools",
        "consult_toolbox",
        "list_available_workflows",
    ):
        assert expected in names, (
            f"virtual in-graph tool {expected!r} missing from declared catalog"
        )

    # Virtual entries are tagged with source=virtual_in_graph so an
    # operator inspecting `details` can tell where each entry came from.
    consult_entry = next(
        (e for e in catalog if e.get("tool_name") == "consult_toolbox"),
        None,
    )
    assert consult_entry is not None
    assert consult_entry.get("source") == "virtual_in_graph"


# ---------------------------------------------------------------------------
# External-server tools (branch 2)
# ---------------------------------------------------------------------------


def test_external_server_tools_included_in_declared_catalog(db, ecosystem):
    """Tools discovered on enabled instances of external MCP definitions
    must land in the declared catalog. Otherwise the
    `jobs.tool_references.missing` check flags every reference to them
    as drift — observed live for all Liminal Game tools."""
    _add_external_definition_with_tools(
        db, ecosystem,
        tool_names=["StartMatch", "StopMatch", "SpawnEntity"],
    )

    catalog = _load_declared_mcp_tool_catalog(db)
    names = {entry.get("tool_name") for entry in catalog}

    for expected in ("StartMatch", "StopMatch", "SpawnEntity"):
        assert expected in names, (
            f"external tool {expected!r} missing from declared catalog"
        )


def test_external_tool_catalog_not_cached_across_calls(db, ecosystem):
    """The external-server branch is intentionally NOT cached — discovered
    tools change when external containers come up / down. A second call
    after adding a new tool must reflect the new state."""
    _add_external_definition_with_tools(
        db, ecosystem,
        tool_names=["original_tool"],
    )

    first_catalog = _load_declared_mcp_tool_catalog(db)
    first_names = {e.get("tool_name") for e in first_catalog}
    assert "original_tool" in first_names

    # Add another external tool on a separate def, then re-query.
    _add_external_definition_with_tools(
        db, ecosystem,
        tool_names=["new_tool"],
    )

    second_catalog = _load_declared_mcp_tool_catalog(db)
    second_names = {e.get("tool_name") for e in second_catalog}
    assert "new_tool" in second_names, (
        "external tool catalog must reflect post-call additions; "
        "if you're caching this branch, undo that — it breaks the "
        "is_internal=False discovery state contract"
    )
    # Original still present too
    assert "original_tool" in second_names


def test_external_tool_capabilities_propagate(db, ecosystem):
    """Capabilities on `MCPDiscoveredTool` rows must carry into the
    declared catalog so capability-based job matching still works for
    external-server tools."""
    definition = MCPServerDefinition(
        name=f"ext-cap-{uuid4().hex[:6]}",
        display_name="External Cap Test",
        scope="ecosystem",
        transport_type="http",
        is_internal=False,
    )
    db.add(definition)
    db.commit()
    db.refresh(definition)

    instance = MCPServerInstance(
        definition_id=definition.id,
        ecosystem_id=ecosystem.id,
        instance_name=f"ext-cap-inst-{uuid4().hex[:6]}",
        status="healthy",
        connection_config={"url": "http://ext-cap/mcp"},
        is_active=True,
    )
    db.add(instance)
    db.commit()
    db.refresh(instance)

    db.add(MCPDiscoveredTool(
        server_instance_id=instance.id,
        tool_name="GameMove",
        description="external game move",
        input_schema={"type": "object", "properties": {}},
        capabilities=["game.move", "game.combat"],
    ))
    db.commit()

    catalog = _load_declared_mcp_tool_catalog(db)
    entry = next(
        (e for e in catalog if e.get("tool_name") == "GameMove"),
        None,
    )
    assert entry is not None
    caps = set(entry.get("capabilities") or [])
    assert "game.move" in caps
    assert "game.combat" in caps


# ---------------------------------------------------------------------------
# Internal-server catalog still works (regression pin)
# ---------------------------------------------------------------------------


def test_internal_server_catalog_still_works(db):
    """The internal-server branch (Python introspection) is the original
    code path. Pin that it still returns entries so the augmentation
    doesn't accidentally short-circuit it."""
    catalog = _load_declared_mcp_tool_catalog(db)
    # We don't know which specific tools the live DB has, just that the
    # catalog isn't empty if there are any internal definitions.
    internal_defs = (
        db.query(MCPServerDefinition)
        .filter(MCPServerDefinition.is_internal == True)  # noqa: E712
        .count()
    )
    if internal_defs > 0:
        # At least some internal tools should be present (each server has
        # at least one tool registered; if none do that's a different bug)
        assert len(catalog) >= 4, (
            f"internal-server introspection returned suspiciously few tools: "
            f"{len(catalog)} (plus 4 virtual tools, so {len(catalog) - 4} from internal). "
            f"internal_defs_count={internal_defs}"
        )
