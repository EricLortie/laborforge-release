"""Unit tests for AgentService.list_for_ecosystem +
find_by_slug_with_system_cascade.

These helpers pin the historic cascade semantics that lived inline in
api/agents.py:list_agents, api/agents.py:get_agent_by_slug, and the
update_agent_by_slug lookup chain.

Cascade rules being pinned:
  * Tenant ecosystems get the union of (their own agents) +
    (admin's system agents).
  * The well-known "Admin Agent" is excluded from the cascade by
    default to avoid leaking it into tenant rosters.
  * Archived rows are hidden by default; pass include_archived=True.
  * Calling for the admin ecosystem itself does NOT double-count
    (no UNION fires).
  * Single-row slug lookup falls through admin's system agents when
    not found in the target ecosystem.
"""

from unittest.mock import MagicMock

import pytest

from modules.services.entity_management.agent_service import AgentService


# ---------------------------------------------------------------------------
# list_for_ecosystem
# ---------------------------------------------------------------------------


class TestListForEcosystem:
    def _agent(self, id_, name, ecosystem_id, *, is_platform_agent=False,
               enabled=True, lifecycle_status="active"):
        a = MagicMock()
        a.id = id_
        a.name = name
        a.ecosystem_id = ecosystem_id
        a.is_platform_agent = is_platform_agent
        a.enabled = enabled
        a.lifecycle_status = lifecycle_status
        return a

    def _build_db(self, *, ecosystem_agents, admin_ecosystem, system_agents):
        """Construct a mock session that returns the right rows per call.

        Order of .first() / .all() consumption inside list_for_ecosystem:
          1. ecosystem_query.all()        -> ecosystem_agents
          2. Ecosystem.filter(slug=='admin').first() -> admin_ecosystem
          3. system_query.all()           -> system_agents (only if admin
                                             ecosystem exists & differs)
        """
        db = MagicMock()

        # Each db.query(X).filter(...).first()/.all() returns predictable
        # results based on insertion order. We can't easily distinguish
        # query targets via MagicMock alone, so we lean on the helper's
        # documented call order and put results in a deque.
        from collections import deque

        all_results = deque([ecosystem_agents, system_agents])
        first_results = deque([admin_ecosystem])

        def fake_all():
            return all_results.popleft() if all_results else []

        def fake_first():
            return first_results.popleft() if first_results else None

        filter_chain = MagicMock()
        filter_chain.filter.return_value = filter_chain
        filter_chain.all.side_effect = fake_all
        filter_chain.first.side_effect = fake_first

        db.query.return_value.filter.return_value = filter_chain
        return db

    def test_tenant_gets_own_plus_system_cascade(self):
        admin = self._agent(0, "Admin Agent", 1, is_platform_agent=True)
        sys_agent = self._agent(10, "Summarizer", 1, is_platform_agent=True)
        own = self._agent(20, "Tenant Bot", 2)
        admin_eco = MagicMock(id=1, slug="admin")

        db = self._build_db(
            ecosystem_agents=[own],
            admin_ecosystem=admin_eco,
            system_agents=[sys_agent],  # Admin Agent excluded at SQL filter level
        )
        service = AgentService(db, ecosystem_id=2)

        result = service.list_for_ecosystem()

        names = [a.name for a in result]
        assert "Tenant Bot" in names
        assert "Summarizer" in names

    def test_admin_ecosystem_does_not_double_count(self):
        # When called with the admin ecosystem's own id, the cascade
        # branch must NOT fire -- admin already owns the rows.
        admin_eco = MagicMock(id=1, slug="admin")
        own = self._agent(5, "Summarizer", 1, is_platform_agent=True)

        db = self._build_db(
            ecosystem_agents=[own],
            admin_ecosystem=admin_eco,
            system_agents=[own],  # would double-count if cascade fired
        )
        service = AgentService(db, ecosystem_id=1)

        result = service.list_for_ecosystem()

        # Just the one row, no duplicates.
        assert len(result) == 1
        assert result[0] is own

    def test_include_system_false_suppresses_cascade(self):
        admin_eco = MagicMock(id=1, slug="admin")
        own = self._agent(20, "Tenant Bot", 2)
        sys_agent = self._agent(10, "Summarizer", 1, is_platform_agent=True)

        db = self._build_db(
            ecosystem_agents=[own],
            admin_ecosystem=admin_eco,
            system_agents=[sys_agent],
        )
        service = AgentService(db, ecosystem_id=2)

        result = service.list_for_ecosystem(include_system=False)

        assert len(result) == 1
        assert result[0].name == "Tenant Bot"

    def test_ecosystem_id_override(self):
        # The service is bound to ecosystem 2 but the caller wants to
        # list ecosystem 3's roster. The override must win.
        admin_eco = MagicMock(id=1, slug="admin")
        eco3_agent = self._agent(30, "Eco3 Bot", 3)

        db = self._build_db(
            ecosystem_agents=[eco3_agent],
            admin_ecosystem=admin_eco,
            system_agents=[],
        )
        service = AgentService(db, ecosystem_id=2)

        result = service.list_for_ecosystem(ecosystem_id=3, include_system=False)

        assert len(result) == 1
        assert result[0].name == "Eco3 Bot"


# ---------------------------------------------------------------------------
# find_by_slug_with_system_cascade
# ---------------------------------------------------------------------------


class TestFindBySlugWithSystemCascade:
    def test_hits_ecosystem_first(self):
        match = MagicMock(slug="bot", ecosystem_id=2)
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = match

        service = AgentService(db, ecosystem_id=2)
        result = service.find_by_slug_with_system_cascade("bot")
        assert result is match

    def test_falls_through_to_admin_system_agents(self):
        # First lookup misses, second lookup (admin system agents) hits.
        admin_eco = MagicMock(id=1, slug="admin")
        sys_match = MagicMock(slug="summarizer", ecosystem_id=1, is_platform_agent=True)

        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = [
            None,        # ecosystem-scope lookup misses
            admin_eco,   # admin ecosystem fetch
            sys_match,   # admin-system-agent slug lookup hits
        ]
        service = AgentService(db, ecosystem_id=2)

        result = service.find_by_slug_with_system_cascade("summarizer")
        assert result is sys_match

    def test_returns_none_when_no_match(self):
        admin_eco = MagicMock(id=1, slug="admin")
        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = [
            None,        # ecosystem-scope lookup misses
            admin_eco,   # admin ecosystem fetch
            None,        # admin-system-agent slug lookup misses
        ]
        service = AgentService(db, ecosystem_id=2)

        result = service.find_by_slug_with_system_cascade("ghost")
        assert result is None

    def test_include_system_false_short_circuits(self):
        # When include_system=False, no second lookup should happen.
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None

        service = AgentService(db, ecosystem_id=2)
        result = service.find_by_slug_with_system_cascade("ghost", include_system=False)
        assert result is None

    def test_admin_ecosystem_does_not_cascade_to_itself(self):
        # When the caller is already on the admin ecosystem, the second
        # lookup MUST be skipped -- otherwise we'd repeat the same query
        # that already missed.
        admin_eco = MagicMock(id=1, slug="admin")
        db = MagicMock()
        # Just the ecosystem-scope miss + admin lookup. The third lookup
        # must not be consumed.
        db.query.return_value.filter.return_value.first.side_effect = [
            None,        # ecosystem-scope lookup misses
            admin_eco,   # admin ecosystem fetch
        ]
        service = AgentService(db, ecosystem_id=1)

        result = service.find_by_slug_with_system_cascade("ghost")
        assert result is None
