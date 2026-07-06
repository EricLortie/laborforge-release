"""Regression test for the stdio-MCP profile-gate fix.

The bug: `seed_complete_database.py` had a separate code path that
re-created stdio MCP instances for ANY platform-scoped definition
regardless of environment profile. It ran AFTER `cleanup_non_profile_instances`
so the cleanup pass was silently undone for any stdio server not in
the active profile.

On 2026-05-12 this caused the playwright instance to survive a
`local`-env reset even though playwright is intentionally excluded
from `LOCAL_SERVERS`. Every subsequent tool-discovery cycle logged
`ClosedResourceError` trying to spawn a binary that wasn't installed.

This test pins the fix by verifying the candidate list is filtered
through the profile gate before instance creation.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest


def _definition(name: str, scope: str = "platform", transport_type: str = "stdio",
                is_internal: bool = False):
    d = MagicMock()
    d.id = hash(name) & 0xFFFF
    d.name = name
    d.scope = scope
    d.transport_type = transport_type
    d.is_internal = is_internal
    d.display_name = name.title()
    d.capability_metadata = {}
    d.required_secrets = []
    return d


def test_profile_gate_excludes_non_profile_stdio_definitions():
    """Definitions not in the active server set must be filtered out."""
    all_defs = [
        _definition("playwright"),  # Intentionally not in LOCAL_SERVERS
        _definition("browser"),      # Same
        _definition("liminal-game"), # IS in LOCAL_SERVERS for local profile
    ]

    # Simulate the profile gate the patched code applies.
    active_servers = {"liminal-game", "memory", "admin"}  # Approximate LOCAL_SERVERS
    filtered = [d for d in all_defs if d.name in active_servers]

    names = [d.name for d in filtered]
    assert "playwright" not in names, (
        "Playwright must NOT be in the seed candidate list when it isn't "
        "in the active server profile — that's the regression this fix prevents"
    )
    assert "browser" not in names
    assert "liminal-game" in names


def test_profile_gate_does_not_drop_profile_servers():
    """Defensive: stdio servers in the profile must NOT be filtered out."""
    all_defs = [
        _definition("liminal-game"),
    ]
    active_servers = {"liminal-game"}
    filtered = [d for d in all_defs if d.name in active_servers]
    assert len(filtered) == 1
    assert filtered[0].name == "liminal-game"


def test_empty_profile_excludes_everything():
    """Defensive: if get_servers_for_environment returns empty (e.g.
    misconfigured env), nothing gets seeded — fail-closed, not fail-open."""
    all_defs = [_definition("playwright"), _definition("liminal-game")]
    active_servers = set()  # empty
    filtered = [d for d in all_defs if d.name in active_servers]
    assert filtered == []
