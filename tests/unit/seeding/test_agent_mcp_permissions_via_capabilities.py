"""Tests for seed_all_agents_mcp_permissions_via_capabilities().

Why this function exists (test docstring as design pin):

The legacy ``seed_all_agents_mcp_permissions`` joins agents' ``tools`` lists
against ``mcp_discovered_tools`` to find which MCP servers expose those
tools. That table is populated by MCP server containers AFTER they start
up and respond to ``tools/list`` — but the bootstrap sequence runs perm
seeding BEFORE the MCP server containers complete discovery. The discovery
table is empty at perm-seed time, the legacy function silently produces
zero rows, and every tenant agent on every prior reset has been silently
un-permissioned to call any MCP server.

This new function takes the same approach Admin gets (via
``seed_admin_agent_mcp_permissions``) — grant instance access directly,
no discovery dependency — but uses capability-tag overlap as the gate
instead of "Admin gets everything." Both sides of the match
(``Agent.capabilities`` and ``MCPServerDefinition.default_capability_tags``)
are populated at seed time from YAML, so the function works regardless of
container readiness.
"""

from __future__ import annotations

import inspect
from unittest.mock import MagicMock

import pytest


@pytest.mark.unit
class TestSeedFunctionShape:
    """Structural tests — function exists with the right signature/return shape."""

    def test_function_exists_and_is_callable(self):
        from modules.seed_complete_database import (
            seed_all_agents_mcp_permissions_via_capabilities,
        )
        assert callable(seed_all_agents_mcp_permissions_via_capabilities)

    def test_function_takes_db_session_only(self):
        from modules.seed_complete_database import (
            seed_all_agents_mcp_permissions_via_capabilities,
        )
        sig = inspect.signature(seed_all_agents_mcp_permissions_via_capabilities)
        params = list(sig.parameters.keys())
        assert params == ["db"], (
            f"expected exactly one positional arg 'db', got {params!r}"
        )


@pytest.mark.unit
class TestBootstrapWiring:
    """The capability-based function must be the one called from bootstrap."""

    def test_capability_based_function_imported_by_bootstrap(self):
        with open(
            "modules/services/platform_bootstrap_service.py", "r", encoding="utf-8"
        ) as f:
            source = f.read()
        assert "seed_all_agents_mcp_permissions_via_capabilities" in source, (
            "bootstrap must import the capability-based variant — the legacy "
            "discovery-based function creates zero perms at bootstrap time"
        )

    def test_capability_based_function_called_by_bootstrap(self):
        with open(
            "modules/services/platform_bootstrap_service.py", "r", encoding="utf-8"
        ) as f:
            source = f.read()
        # Look for the actual call site, not just the import
        assert "seed_all_agents_mcp_permissions_via_capabilities(self.db)" in source, (
            "bootstrap must CALL the capability-based variant, not just import it"
        )


@pytest.mark.unit
class TestLogicBehavior:
    """Mock-DB tests that pin the function's matching/scoping behavior.

    Uses ``unittest.mock.MagicMock`` rather than a real SQLAlchemy session
    because ``AgentMCPPermission`` / ``MCPServerInstance`` use JSONB and
    other PG-specific column types that an in-memory SQLite can't host.
    The trade-off is that we verify *what the function tells the session
    to do*, not what actually lands in the DB — but the function's logic
    is set-intersection + scoping, which is exactly what the mock can
    observe.
    """

    def _make_agent(self, id_: int, ecosystem_id: int, slug: str, capabilities):
        a = MagicMock()
        a.id = id_
        a.ecosystem_id = ecosystem_id
        a.slug = slug
        a.capabilities = capabilities
        return a

    def _make_definition(self, id_: int, name: str, tags):
        d = MagicMock()
        d.id = id_
        d.name = name
        d.default_capability_tags = tags
        return d

    def _make_instance(self, id_: int, definition_id: int, ecosystem_id, name: str):
        i = MagicMock()
        i.id = id_
        i.definition_id = definition_id
        i.ecosystem_id = ecosystem_id
        i.instance_name = name
        return i

    def _build_db_mock(self, agents, definitions, instances, existing_perms=None):
        """Compose a MagicMock that answers the three queries the function makes
        plus the per-(agent, instance) "does perm already exist?" check."""
        existing_perms = existing_perms or {}
        added_perms: list = []

        # We need to differentiate the queries by their first model class.
        def query_router(model):
            from modules.models import (
                Agent, AgentMCPPermission, MCPServerDefinition, MCPServerInstance,
            )
            q = MagicMock()
            if model is Agent:
                q.filter.return_value.all.return_value = [
                    a for a in agents if a.slug != "admin"
                ]
            elif model is MCPServerDefinition:
                q.all.return_value = definitions
            elif model is MCPServerInstance:
                q.all.return_value = instances
            elif model is AgentMCPPermission:
                def filter_by(**kw):
                    sub = MagicMock()
                    key = (kw["agent_id"], kw["mcp_instance_id"])
                    sub.first.return_value = existing_perms.get(key)
                    return sub
                q.filter_by.side_effect = filter_by
            else:
                raise AssertionError(f"unexpected query for {model!r}")
            return q

        db = MagicMock()
        db.query.side_effect = query_router
        db.add.side_effect = lambda perm: added_perms.append(perm)
        db.flush = MagicMock()
        return db, added_perms

    def test_agent_gets_perm_for_definition_when_capabilities_intersect(self):
        from modules.seed_complete_database import (
            seed_all_agents_mcp_permissions_via_capabilities,
        )
        agent = self._make_agent(10, 8, "apex", ["content.create", "memory.persist"])
        content_def = self._make_definition(12, "content", ["content.read", "content.create"])
        content_inst = self._make_instance(100, 12, None, "content-mcp-server")  # platform-wide

        db, added = self._build_db_mock([agent], [content_def], [content_inst])
        result = seed_all_agents_mcp_permissions_via_capabilities(db)

        assert result["created"] == 1
        assert len(added) == 1
        perm = added[0]
        assert perm.agent_id == 10
        assert perm.mcp_instance_id == 100
        assert perm.allowed_tools is None  # full server access; runtime filters by job
        assert perm.permission_level == "write"
        assert perm.enabled is True

    def test_agent_with_no_capabilities_gets_no_perms(self):
        from modules.seed_complete_database import (
            seed_all_agents_mcp_permissions_via_capabilities,
        )
        agent = self._make_agent(10, 8, "apex", [])  # empty caps
        content_def = self._make_definition(12, "content", ["content.read"])
        content_inst = self._make_instance(100, 12, None, "content-mcp-server")

        db, added = self._build_db_mock([agent], [content_def], [content_inst])
        result = seed_all_agents_mcp_permissions_via_capabilities(db)

        assert result["created"] == 0
        assert added == []

    def test_cross_tenant_instance_is_not_granted(self):
        """A POLYGONE agent must not get a perm for an instance scoped to
        a different tenant (e.g. Hipster Energy's private MCP)."""
        from modules.seed_complete_database import (
            seed_all_agents_mcp_permissions_via_capabilities,
        )
        polygone_agent = self._make_agent(10, 8, "apex", ["content.create"])
        content_def = self._make_definition(12, "content", ["content.read", "content.create"])
        # Instance is scoped to ecosystem 7 (Hipster Energy), not POLYGONE (8) or platform (None)
        other_tenant_inst = self._make_instance(100, 12, 7, "content-hipster-private")

        db, added = self._build_db_mock([polygone_agent], [content_def], [other_tenant_inst])
        result = seed_all_agents_mcp_permissions_via_capabilities(db)

        assert result["created"] == 0
        assert added == []

    def test_same_tenant_instance_is_granted(self):
        """An ecosystem-scoped instance in the agent's own tenant counts."""
        from modules.seed_complete_database import (
            seed_all_agents_mcp_permissions_via_capabilities,
        )
        polygone_agent = self._make_agent(10, 8, "apex", ["content.create"])
        content_def = self._make_definition(12, "content", ["content.create"])
        same_tenant_inst = self._make_instance(100, 12, 8, "content-polygone")

        db, added = self._build_db_mock([polygone_agent], [content_def], [same_tenant_inst])
        result = seed_all_agents_mcp_permissions_via_capabilities(db)

        assert result["created"] == 1
        assert added[0].agent_id == 10
        assert added[0].mcp_instance_id == 100

    def test_definitions_without_capability_tags_are_ignored(self):
        from modules.seed_complete_database import (
            seed_all_agents_mcp_permissions_via_capabilities,
        )
        agent = self._make_agent(10, 8, "apex", ["content.create"])
        bare_def = self._make_definition(99, "bare", [])  # no tags
        inst = self._make_instance(100, 99, None, "bare-mcp")

        db, added = self._build_db_mock([agent], [bare_def], [inst])
        result = seed_all_agents_mcp_permissions_via_capabilities(db)

        assert result["created"] == 0
        assert added == []

    def test_admin_agent_is_skipped(self):
        """Admin has its own seeding path (seed_admin_agent_mcp_permissions) that
        grants full instance access without capability matching. We must not
        double-grant or interfere."""
        from modules.seed_complete_database import (
            seed_all_agents_mcp_permissions_via_capabilities,
        )
        admin = self._make_agent(1, 1, "admin", ["content.create"])
        content_def = self._make_definition(12, "content", ["content.create"])
        content_inst = self._make_instance(100, 12, None, "content-mcp-server")

        db, added = self._build_db_mock([admin], [content_def], [content_inst])
        result = seed_all_agents_mcp_permissions_via_capabilities(db)

        # Admin was filtered out of the agents query entirely.
        assert result["agents_processed"] == 0
        assert result["created"] == 0
        assert added == []

    def test_idempotent_does_not_duplicate_existing_perms(self):
        from modules.seed_complete_database import (
            seed_all_agents_mcp_permissions_via_capabilities,
        )
        agent = self._make_agent(10, 8, "apex", ["content.create"])
        content_def = self._make_definition(12, "content", ["content.create"])
        content_inst = self._make_instance(100, 12, None, "content")

        existing = {(10, 100): MagicMock()}  # perm already there
        db, added = self._build_db_mock([agent], [content_def], [content_inst], existing)
        result = seed_all_agents_mcp_permissions_via_capabilities(db)

        assert result["created"] == 0
        assert result["existing"] == 1
        assert added == []

    def test_returns_telemetry_dict_with_expected_keys(self):
        from modules.seed_complete_database import (
            seed_all_agents_mcp_permissions_via_capabilities,
        )
        db, _ = self._build_db_mock([], [], [])
        result = seed_all_agents_mcp_permissions_via_capabilities(db)
        assert set(result.keys()) == {
            "created", "existing", "agents_processed", "agents_matched",
        }


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
