"""Regression guard: the internal-platform MCP instance seed loop must apply
the environment profile gate.

Bug (2026-06-13 prod_launch): seed_platform_mcp_instances' first loop selected
ALL internal platform-scoped definitions with no env filter and re-created
instances for dev/local-only servers (terminal, browser, simulation,
ecosystem-ui, import_security, vm_provisioning) that have no prod containers —
undoing the cleanup the canonical seed_mcp_instances already did, leaving them
stranded in status='error' and churning tool-discovery degradation. The sibling
stdio/external loop already had this gate; the internal-server loop was missed.
Only a real full prod_launch surfaces it (oss_minimal is admin-only).
"""

import inspect


def test_internal_platform_instance_loop_is_env_gated():
    from modules.seed_complete_database import seed_platform_mcp_instances

    src = inspect.getsource(seed_platform_mcp_instances)
    assert "get_servers_for_environment" in src, (
        "seed_platform_mcp_instances must gate the internal-platform loop by the "
        "active env profile (get_servers_for_environment), else a prod seed "
        "re-creates dev/local-only phantom instances."
    )
    assert "other_platform_defs = [d for d in other_platform_defs" in src, (
        "other_platform_defs must be filtered to the active profile before seeding."
    )
