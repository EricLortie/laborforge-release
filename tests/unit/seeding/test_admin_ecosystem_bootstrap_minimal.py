"""Phase 2 of the admin source-of-truth refactor.

``seed_admin_ecosystem`` used to hardcode the entire admin agent
(persona, instructions, provider, model, tools, settings) inline.  Those
values were stale (e.g. ``openrouter/polaris-alpha`` model string) AND
were immediately overwritten by the YAML importer reading
``imports/packages/agents/admin/agent.yaml`` — so they were both wrong
and irrelevant.

The function is now a minimal bootstrap that only creates the ecosystem
row (with placeholder fields) so that other early seed steps with FK
lookups on ``slug='admin'`` have something to point at.  The importer
enriches the row in place and creates the admin agent.

These tests pin that contract:
  - ``seed_admin_ecosystem`` MUST NOT create the admin agent.
  - ``seed_admin_ecosystem`` MUST create the admin ecosystem row.
  - The ecosystem fields it sets are minimal/placeholder; the importer
    is the source of truth for the real values.
"""

from __future__ import annotations

import inspect

import pytest

from modules import seed_complete_database
from modules.seed_complete_database import seed_admin_ecosystem


class TestSeedAdminEcosystemIsMinimalBootstrap:
    """Source-level guardrails — no DB session needed.

    These tests parse the function source rather than running it because
    the unit test suite runs without a DB.  Integration coverage of the
    full reset+seed pipeline lives elsewhere; here we just lock in the
    contract that this function does NOT recreate the admin agent.
    """

    def test_does_not_construct_an_agent(self):
        """The function body must not contain ``Agent(...)`` construction.

        If a future change accidentally reintroduces the hardcoded admin
        agent (the exact regression Phase 2 was deleting), this test
        fires before merge.
        """
        src = inspect.getsource(seed_admin_ecosystem)
        # The literal ``Agent(`` is the SQLAlchemy model constructor.
        # Comments/docstrings legitimately mention the word "agent", so
        # we look specifically for the constructor call.
        assert "Agent(" not in src, (
            "seed_admin_ecosystem must not construct an Agent.  The "
            "admin agent comes from "
            "imports/packages/agents/admin/agent.yaml via the "
            "ecosystem_importer.  Reintroducing hardcoded agent fields "
            "here will silently drift from the YAML source of truth."
        )

    def test_does_not_assign_primary_agent_id(self):
        """No primary_agent_id assignment — the importer does that after
        creating the admin agent from YAML.

        Assigning here would either reference a not-yet-created agent
        (AttributeError) or pin a value the importer would overwrite.
        Either way, the assignment is wrong from this function.
        """
        src = inspect.getsource(seed_admin_ecosystem)
        assert "primary_agent_id" not in src, (
            "seed_admin_ecosystem must not set primary_agent_id; the "
            "ecosystem_importer assigns it after creating the admin "
            "agent from YAML."
        )

    def test_does_not_hardcode_model_or_provider(self):
        """No hardcoded model/provider strings — those come from YAML."""
        src = inspect.getsource(seed_admin_ecosystem)
        # Specific stale values we want to make sure never come back.
        for forbidden in (
            "polaris-alpha",
            'provider="openrouter"',
            'model="openrouter/',
        ):
            assert forbidden not in src, (
                f"seed_admin_ecosystem must not hardcode {forbidden!r}; "
                f"provider/model come from agent.yaml via the importer."
            )

    def test_creates_ecosystem_row(self):
        """The function must still construct the bootstrap Ecosystem row.

        Deleting that would break ordering — downstream seeders look up
        the admin ecosystem by slug before the importer runs.
        """
        src = inspect.getsource(seed_admin_ecosystem)
        assert "Ecosystem(" in src, (
            "seed_admin_ecosystem must still create the bootstrap "
            "Ecosystem row so downstream seeders have an FK target "
            "before the importer runs."
        )
        # Confirm it's pinned to the well-known slug.
        assert 'slug="admin"' in src or "slug='admin'" in src, (
            "Bootstrap ecosystem must use slug='admin' — the importer "
            "matches on slug to find and enrich this row."
        )

    def test_module_does_not_reexport_old_hardcoded_admin_helpers(self):
        """If someone extracted the deleted hardcoded values into a
        helper, that helper name should not survive as a public symbol
        of the module (signals stale code path is still wired up
        somewhere).
        """
        forbidden_symbols = (
            "_HARDCODED_ADMIN_AGENT_TOOLS",
            "_DEFAULT_ADMIN_AGENT_PERSONA",
            "DEFAULT_ADMIN_AGENT_MODEL",
        )
        for name in forbidden_symbols:
            assert not hasattr(seed_complete_database, name), (
                f"Stale helper {name!r} still on the module — the Phase "
                f"2 deletion was supposed to remove all references to "
                f"hardcoded admin agent fields."
            )
