"""
Canonical HEALTHY_STATUSES is the single source of truth for "can this server
serve tools." These tests lock in the two corrections:

1. EXTERNAL is included — external/third-party/federated servers are tool-synced
   and reachable, so their tools must surface to agents (they were hidden before).
2. 'running' is excluded — it is not a member of MCPServerStatus; any hand-rolled
   set that listed it carried a dead value.
"""


def test_healthy_statuses_includes_external():
    from modules.mcp.constants import HEALTHY_STATUSES, MCPServerStatus

    assert MCPServerStatus.EXTERNAL.value in HEALTHY_STATUSES


def test_healthy_statuses_excludes_running_phantom():
    from modules.mcp.constants import HEALTHY_STATUSES, MCPServerStatus

    assert "running" not in HEALTHY_STATUSES
    # 'running' is not a real status at all
    assert "running" not in {s.value for s in MCPServerStatus}


def test_healthy_statuses_canonical_value():
    from modules.mcp.constants import HEALTHY_STATUSES

    assert HEALTHY_STATUSES == frozenset({"healthy", "active", "external"})


def test_external_is_both_syncable_and_healthy():
    """The contradiction this fixes: external was syncable but not 'healthy', so its
    tools were discovered yet never offered."""
    from modules.mcp.constants import HEALTHY_STATUSES, SYNCABLE_STATUSES, MCPServerStatus

    ext = MCPServerStatus.EXTERNAL.value
    assert ext in SYNCABLE_STATUSES
    assert ext in HEALTHY_STATUSES
