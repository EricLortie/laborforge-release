"""Tests for the stale ``local-coding-agent-*`` cleanup sweep.

The auto-generated agent slug embeds a hostname hash, so every fresh
bootstrap run mints a brand-new agent row (+ token + ExternalAgentAccess)
even on the same dev box. Until this fix, the previous rows were left
``is_active=True``, ``is_platform_agent=True`` in the admin ecosystem and
piled up across resets. The ``jobs.agents_without_jobs`` integrity check
then flagged each one as a degraded agent, drowning the operator queue.

The cleanup sweep runs inside ``LocalCodingAgentRegistrationService.bootstrap``
after a successful registration. It does NOT hard-delete anything —
preserves history — but flips:

- ``Agent.enabled = False`` (synonym for ``is_active``) on every stale
  ``local-coding-agent-%`` row in the admin ecosystem.
- ``ExternalAgentAccess.enabled = False`` on the matching access row so
  the stale tokens stop authenticating.

The freshly-registered agent (``keep_agent_id``) is always spared.

Tests use mock sessions / source-pin style — the no-DB conventions from
``tests/unit/lifecycle/test_lifecycle_phase_6.py`` — so they run fast and
don't require a live Postgres.
"""

from __future__ import annotations

import importlib
import re
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


# The behaviour tests need the real service module, which transitively imports
# modules.models -> pgvector. On a bare host (no docker) pgvector isn't
# installed, so we skip those tests with a clear marker instead of letting
# them fail with a confusing ModuleNotFoundError. The source-pin tests below
# don't need any import and always run.
try:  # pragma: no cover - env-dependent
    importlib.import_module("pgvector.sqlalchemy")
    _HAS_PGVECTOR = True
except Exception:
    _HAS_PGVECTOR = False

requires_pgvector = pytest.mark.skipif(
    not _HAS_PGVECTOR,
    reason=(
        "pgvector not installed on host — these behaviour tests run in the "
        "docker test stack (see project memory `feedback_worktree_testing.md`)."
    ),
)


# ---------------------------------------------------------------------------
# Source-pin helpers (mirror the lifecycle phase-6 pattern so we don't have
# to import the real service module — which would pull in the SQLAlchemy
# model tree, pgvector, etc. — just to assert structural invariants).
# ---------------------------------------------------------------------------


def _read_service_source() -> str:
    """Read the service module source directly.

    Avoids importing ``modules.services.local_coding_agent_registration_service``
    at unit-test time, so the suite runs in any Python environment, not
    just docker.
    """
    p = (
        Path(__file__).resolve().parents[3]
        / "modules"
        / "services"
        / "local_coding_agent_registration_service.py"
    )
    return p.read_text(encoding="utf-8")


def _extract_method_source(source: str, method_name: str) -> str:
    """Extract one method body from the class source by name."""
    pattern = re.compile(
        rf"    def {re.escape(method_name)}\(.*?(?=\n    def |\nclass |\Z)",
        re.DOTALL,
    )
    m = pattern.search(source)
    return m.group(0) if m else ""


# ---------------------------------------------------------------------------
# Source-level pins — structural invariants that would break the cleanup
# even if behaviour-level tests still appeared to pass.
# ---------------------------------------------------------------------------


class TestCleanupSourcePins:
    def test_slug_pattern_constant_exists(self):
        """The LIKE pattern must be a module-level constant so other
        callers (one-off cleanup scripts, ad-hoc operator queries)
        match the bootstrap sweep exactly. Hard-coding the literal in
        two places invites drift."""
        source = _read_service_source()
        assert 'LOCAL_CODING_AGENT_SLUG_PATTERN = "local-coding-agent-%"' in source, (
            "Module must define LOCAL_CODING_AGENT_SLUG_PATTERN as the "
            "single source of truth for the slug LIKE pattern."
        )

    def test_cleanup_method_defined(self):
        source = _read_service_source()
        assert "def _deactivate_stale_local_coding_agents(" in source, (
            "Class must define _deactivate_stale_local_coding_agents — "
            "the sweep that flips stale rows to is_active=False."
        )

    def test_cleanup_filters_to_admin_ecosystem_only(self):
        """Sweep must be scoped to the admin ecosystem. A bug that
        widens the scope (e.g. all ecosystems) would deactivate any
        legitimate ``local-coding-agent-*`` rows tenants happen to have
        — those don't exist today but the guard rail matters."""
        source = _read_service_source()
        method = _extract_method_source(
            source, "_deactivate_stale_local_coding_agents"
        )
        assert method, "couldn't locate the cleanup method in the source file"
        assert "admin_eco" in method and "ecosystem_id" in method, (
            "Cleanup must filter by the admin ecosystem id, not run "
            "globally across every ecosystem."
        )

    def test_cleanup_filters_to_system_agents_only(self):
        """The sweep targets ``is_platform_agent=True`` rows — the
        bootstrap is what creates them; the filter keeps user-created
        agents (which shouldn't have this slug pattern anyway, but
        defense in depth) out of scope."""
        source = _read_service_source()
        method = _extract_method_source(
            source, "_deactivate_stale_local_coding_agents"
        )
        assert "is_platform_agent.is_(True)" in method, (
            "Cleanup must require is_platform_agent=True so user-created "
            "agents are never swept."
        )

    def test_cleanup_uses_module_level_slug_pattern(self):
        """Don't re-spell the literal — use the constant."""
        source = _read_service_source()
        method = _extract_method_source(
            source, "_deactivate_stale_local_coding_agents"
        )
        assert "LOCAL_CODING_AGENT_SLUG_PATTERN" in method, (
            "Cleanup must reference the module-level LOCAL_CODING_AGENT_SLUG_PATTERN, "
            "not duplicate the LIKE literal."
        )

    def test_cleanup_spares_keep_agent_id(self):
        """The sweep must explicitly exclude the just-registered row.
        Otherwise the fresh registration would be flipped to inactive
        by its own cleanup — defeating the entire bootstrap."""
        source = _read_service_source()
        method = _extract_method_source(
            source, "_deactivate_stale_local_coding_agents"
        )
        assert "Agent.id != keep_agent_id" in method, (
            "Cleanup must spare the keep_agent_id row so the fresh "
            "registration survives its own sweep."
        )

    def test_cleanup_uses_soft_delete_only(self):
        """The contract: NO hard-deletes. Operators rely on the agent
        + access rows surviving for history/audit."""
        source = _read_service_source()
        method = _extract_method_source(
            source, "_deactivate_stale_local_coding_agents"
        )
        # We expect `enabled = False` on both agent and access; we
        # should NEVER see a self.db.delete() call.
        assert ".delete(" not in method, (
            "Cleanup must NOT hard-delete agent or access rows — "
            "preserves history for audit."
        )
        assert "agent.enabled = False" in method, (
            "Cleanup must flip Agent.enabled=False"
        )
        assert "access.enabled = False" in method, (
            "Cleanup must flip the matching ExternalAgentAccess.enabled=False "
            "so stale tokens stop authenticating."
        )

    def test_cleanup_called_after_successful_bootstrap(self):
        """The bootstrap method must invoke the cleanup after a
        successful super().bootstrap() call. Pin this so a future
        refactor doesn't quietly drop the wiring."""
        source = _read_service_source()
        method = _extract_method_source(source, "bootstrap")
        assert method, "couldn't locate bootstrap method"
        assert "_deactivate_stale_local_coding_agents" in method, (
            "bootstrap() must call _deactivate_stale_local_coding_agents "
            "after a successful super().bootstrap()."
        )

    def test_cleanup_only_runs_on_success(self):
        """The cleanup must be gated on result.get('success') — a
        failed bootstrap mustn't trigger a sweep based on stale state."""
        source = _read_service_source()
        method = _extract_method_source(source, "bootstrap")
        # The cleanup call is inside the `if result.get("success"):` branch.
        # Find that branch and confirm the cleanup is in it.
        success_idx = method.find('if result.get("success"):')
        cleanup_idx = method.find("_deactivate_stale_local_coding_agents")
        assert success_idx >= 0, "bootstrap must have a success branch"
        assert cleanup_idx > success_idx, (
            "Cleanup call must be inside the success branch — failed "
            "bootstraps must not trigger the sweep."
        )

    def test_cleanup_failure_is_non_fatal(self):
        """A failure in the cleanup sweep must not roll back the
        successful registration. Pin the try/except wrapper."""
        source = _read_service_source()
        method = _extract_method_source(source, "bootstrap")
        # Look for try/except around the cleanup call.
        # Crude check: the cleanup call sits inside a try block.
        assert "try:" in method and "except Exception" in method, (
            "Cleanup call must be wrapped in try/except so a failure "
            "doesn't roll back the successful registration."
        )


# ---------------------------------------------------------------------------
# Behavioural tests — exercise the cleanup with mock sessions.
# ---------------------------------------------------------------------------


class _FakeAgent:
    """Stand-in for the real Agent ORM model.

    Tracks .enabled (the canonical attribute; ``is_active`` is its
    synonym) so the test can assert the cleanup flipped it.
    """

    def __init__(self, id: int, slug: str, ecosystem_id: int = 1, is_platform_agent: bool = True):
        self.id = id
        self.slug = slug
        self.ecosystem_id = ecosystem_id
        self.is_platform_agent = is_platform_agent
        self.enabled = True  # synonym for is_active
        self.is_active = True


class _FakeAccess:
    """Stand-in for ExternalAgentAccess."""

    def __init__(self, agent_id: int):
        self.agent_id = agent_id
        self.enabled = True
        self.is_active = True
        self.updated_at = None


def _make_service_with_admin_eco():
    """Build a service instance whose admin-eco lookup returns a stub."""
    from modules.services.local_coding_agent_registration_service import (
        LocalCodingAgentRegistrationService,
    )

    service = LocalCodingAgentRegistrationService(db=MagicMock())
    admin_eco = MagicMock()
    admin_eco.id = 1
    # Override the lookup so the cleanup branch proceeds.
    service.get_admin_ecosystem = MagicMock(return_value=admin_eco)  # type: ignore[method-assign]
    return service


@requires_pgvector
class TestDeactivateStaleAgents:
    """Behavioural pins for ``_deactivate_stale_local_coding_agents``."""

    def test_empty_admin_ecosystem_returns_empty_list(self):
        """If no admin ecosystem exists, the method must short-circuit
        to an empty list rather than blow up on a missing eco."""
        from modules.services.local_coding_agent_registration_service import (
            LocalCodingAgentRegistrationService,
        )

        service = LocalCodingAgentRegistrationService(db=MagicMock())
        service.get_admin_ecosystem = MagicMock(return_value=None)  # type: ignore[method-assign]

        result = service._deactivate_stale_local_coding_agents(keep_agent_id=42)
        assert result == []

    def test_no_stale_rows_returns_empty_list(self):
        """When the only matching row is the keep_agent_id, the method
        must early-return [] without touching the access table."""
        service = _make_service_with_admin_eco()
        # Query chain returns no stale agents.
        chain = service.db.query.return_value.filter.return_value
        chain.all.return_value = []

        result = service._deactivate_stale_local_coding_agents(keep_agent_id=42)
        assert result == []
        # Commit should not be called when there's nothing to do.
        service.db.commit.assert_not_called()

    def test_deactivates_agent_and_access_row(self):
        """The happy path: one stale row found, its .enabled flipped
        and the matching ExternalAgentAccess row deactivated too."""
        service = _make_service_with_admin_eco()

        stale = _FakeAgent(id=63, slug="local-coding-agent-36367df4")
        access = _FakeAccess(agent_id=63)

        # First query is for stale agents.
        agents_chain = MagicMock()
        agents_chain.all.return_value = [stale]
        # Second query is for the access row of each stale agent.
        access_chain = MagicMock()
        access_chain.first.return_value = access

        # session.query is called twice with different models. The
        # cleanup pattern is: query(Agent).filter(...).all() then for
        # each agent query(ExternalAgentAccess).filter(...).first().
        # Stub by returning the appropriate chain based on call order.
        call_count = {"n": 0}

        def _query_side_effect(model):
            call_count["n"] += 1
            # First call: Agent query
            if call_count["n"] == 1:
                return MagicMock(filter=MagicMock(return_value=agents_chain))
            # Subsequent calls: ExternalAgentAccess lookups
            return MagicMock(filter=MagicMock(return_value=access_chain))

        service.db.query.side_effect = _query_side_effect

        result = service._deactivate_stale_local_coding_agents(keep_agent_id=65)

        # The stale agent should be flipped.
        assert stale.enabled is False
        # The access row should be flipped.
        assert access.enabled is False
        # The return value documents what was touched.
        assert result == [
            {
                "agent_id": 63,
                "slug": "local-coding-agent-36367df4",
                "had_access_row": True,
            }
        ]
        # A single commit batches the soft-deletes.
        service.db.commit.assert_called_once()

    def test_deactivates_agent_without_access_row(self):
        """An agent with no attached access row (shouldn't happen, but
        possible if a half-baked bootstrap got interrupted) must still
        be deactivated — and the result must record had_access_row=False."""
        service = _make_service_with_admin_eco()

        stale = _FakeAgent(id=63, slug="local-coding-agent-36367df4")

        agents_chain = MagicMock()
        agents_chain.all.return_value = [stale]
        access_chain = MagicMock()
        access_chain.first.return_value = None  # no access row

        call_count = {"n": 0}

        def _query_side_effect(model):
            call_count["n"] += 1
            if call_count["n"] == 1:
                return MagicMock(filter=MagicMock(return_value=agents_chain))
            return MagicMock(filter=MagicMock(return_value=access_chain))

        service.db.query.side_effect = _query_side_effect

        result = service._deactivate_stale_local_coding_agents(keep_agent_id=65)
        assert stale.enabled is False
        assert result == [
            {
                "agent_id": 63,
                "slug": "local-coding-agent-36367df4",
                "had_access_row": False,
            }
        ]
        service.db.commit.assert_called_once()

    def test_deactivates_multiple_stale_rows(self):
        """Reproduces the 2026-05-18 production state: two stale rows
        from prior resets that the new bootstrap must catch in one go."""
        service = _make_service_with_admin_eco()

        stale1 = _FakeAgent(id=63, slug="local-coding-agent-36367df4")
        stale2 = _FakeAgent(id=64, slug="local-coding-agent-7d87a9da")
        access1 = _FakeAccess(agent_id=63)
        access2 = _FakeAccess(agent_id=64)

        agents_chain = MagicMock()
        agents_chain.all.return_value = [stale1, stale2]

        # Access lookups: alternate per stale agent.
        access_results = [access1, access2]

        call_count = {"n": 0}

        def _query_side_effect(model):
            call_count["n"] += 1
            if call_count["n"] == 1:
                return MagicMock(filter=MagicMock(return_value=agents_chain))
            access_chain = MagicMock()
            access_chain.first.return_value = access_results.pop(0)
            return MagicMock(filter=MagicMock(return_value=access_chain))

        service.db.query.side_effect = _query_side_effect

        result = service._deactivate_stale_local_coding_agents(keep_agent_id=65)

        assert stale1.enabled is False
        assert stale2.enabled is False
        assert access1.enabled is False
        assert access2.enabled is False
        assert len(result) == 2
        assert {r["agent_id"] for r in result} == {63, 64}
        # All deactivations land in one commit.
        service.db.commit.assert_called_once()


# ---------------------------------------------------------------------------
# Integration with bootstrap() — verify the cleanup is wired up.
# ---------------------------------------------------------------------------


@requires_pgvector
class TestBootstrapInvokesCleanup:
    """Pin that ``bootstrap`` calls the cleanup after a successful registration."""

    def test_cleanup_called_with_fresh_agent_id_on_success(self):
        """A successful bootstrap must invoke the cleanup with the
        just-registered agent's id as keep_agent_id."""
        from modules.services import local_coding_agent_registration_service as svc
        from modules.services.local_agent_registration_service import (
            LocalAgentRegistrationService,
        )

        def _fake_super_bootstrap(self, **kwargs):
            return {
                "success": True,
                "agent": {"id": 65, "slug": "local-coding-agent-518940f8"},
                "access": {"token_created": True},
            }

        service = svc.LocalCodingAgentRegistrationService(db=MagicMock())
        service._deactivate_stale_local_coding_agents = MagicMock(  # type: ignore[method-assign]
            return_value=[{"agent_id": 63, "slug": "local-coding-agent-36367df4", "had_access_row": True}]
        )

        with patch.object(LocalAgentRegistrationService, "bootstrap", _fake_super_bootstrap):
            result = service.bootstrap()

        service._deactivate_stale_local_coding_agents.assert_called_once_with(
            keep_agent_id=65,
        )
        assert result["success"] is True
        # The cleanup's return value should propagate so operators see it.
        assert result["deactivated_stale_agents"] == [
            {"agent_id": 63, "slug": "local-coding-agent-36367df4", "had_access_row": True}
        ]

    def test_cleanup_not_called_on_failed_bootstrap(self):
        """A failed bootstrap must skip the cleanup entirely."""
        from modules.services import local_coding_agent_registration_service as svc
        from modules.services.local_agent_registration_service import (
            LocalAgentRegistrationService,
        )

        def _fake_super_bootstrap(self, **kwargs):
            return {"success": False, "error": "admin ecosystem missing"}

        service = svc.LocalCodingAgentRegistrationService(db=MagicMock())
        service._deactivate_stale_local_coding_agents = MagicMock()  # type: ignore[method-assign]

        with patch.object(LocalAgentRegistrationService, "bootstrap", _fake_super_bootstrap):
            result = service.bootstrap()

        service._deactivate_stale_local_coding_agents.assert_not_called()
        assert result["success"] is False

    def test_cleanup_failure_does_not_break_bootstrap(self):
        """If the cleanup sweep raises, the bootstrap result must still
        report success — the just-registered agent + token exist and
        are usable; the stale rows are operator noise, not a blocker."""
        from modules.services import local_coding_agent_registration_service as svc
        from modules.services.local_agent_registration_service import (
            LocalAgentRegistrationService,
        )

        def _fake_super_bootstrap(self, **kwargs):
            return {
                "success": True,
                "agent": {"id": 65, "slug": "local-coding-agent-518940f8"},
                "access": {"token_created": True},
            }

        service = svc.LocalCodingAgentRegistrationService(db=MagicMock())
        service._deactivate_stale_local_coding_agents = MagicMock(  # type: ignore[method-assign]
            side_effect=RuntimeError("boom")
        )

        with patch.object(LocalAgentRegistrationService, "bootstrap", _fake_super_bootstrap):
            result = service.bootstrap()

        # Bootstrap result still successful.
        assert result["success"] is True
        # The deactivated_stale_agents key is absent on failure (no list
        # to report) but the success metadata is preserved.
        assert "deactivated_stale_agents" not in result
        assert result["admin_access"] is True
        assert result["platform_maintenance"] is True

    def test_cleanup_skipped_when_no_agent_id_returned(self):
        """Defensive: if the super().bootstrap() result doesn't carry an
        agent id (malformed result, partial failure), the cleanup must
        not run — we can't safely identify what to spare."""
        from modules.services import local_coding_agent_registration_service as svc
        from modules.services.local_agent_registration_service import (
            LocalAgentRegistrationService,
        )

        def _fake_super_bootstrap(self, **kwargs):
            return {"success": True, "agent": {}}  # no id

        service = svc.LocalCodingAgentRegistrationService(db=MagicMock())
        service._deactivate_stale_local_coding_agents = MagicMock()  # type: ignore[method-assign]

        with patch.object(LocalAgentRegistrationService, "bootstrap", _fake_super_bootstrap):
            result = service.bootstrap()

        service._deactivate_stale_local_coding_agents.assert_not_called()
        assert result["success"] is True
