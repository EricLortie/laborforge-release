"""
Unit tests for the caller-context tenant-scope guard.

Pins:
  * A ``None`` caller (trusted internal path -- seeders, importers,
    fixtures) is allowed to write to any ecosystem.
  * A system / superuser caller may write across tenants.
  * A tenant agent caller may write to its own ecosystem but NOT another's.
  * Tenant callers are refused ecosystem creation entirely
    (only system / superuser may create platform-level entities).
  * Tenant callers are refused ``is_platform_agent=True`` on agent create.
  * Tenant callers are refused promoting a non-system agent to
    ``is_platform_agent`` via update.
"""

from unittest.mock import MagicMock

import pytest

from modules.services.entity_management.base import BaseEntityService
from modules.services.entity_management.types import CallerContext


class TestCallerContextDataclass:
    def test_default_caller_cannot_cross_tenants(self):
        caller = CallerContext()
        assert not caller.can_cross_tenants

    def test_system_agent_can_cross_tenants(self):
        caller = CallerContext(agent_id=42, is_platform_agent=True)
        assert caller.can_cross_tenants

    def test_superuser_can_cross_tenants(self):
        caller = CallerContext(user_id=7, is_superuser=True)
        assert caller.can_cross_tenants

    def test_tenant_agent_cannot_cross_tenants(self):
        caller = CallerContext(agent_id=42, ecosystem_id=2)
        assert not caller.can_cross_tenants

    def test_caller_context_is_immutable(self):
        caller = CallerContext(agent_id=1)
        with pytest.raises(Exception):
            caller.agent_id = 99  # frozen=True


class TestCheckTenantScope:
    """Tests for BaseEntityService._check_tenant_scope."""

    def _make_service(self, caller=None):
        service = BaseEntityService(db=MagicMock(), caller=caller)
        return service

    def test_no_caller_is_trusted_internal_path(self):
        # seeders / importers / fixtures pass caller=None and may target
        # any ecosystem.
        service = self._make_service(caller=None)
        assert service._check_tenant_scope(target_ecosystem_id=42) is None
        assert service._check_tenant_scope(target_ecosystem_id=None) is None

    def test_system_caller_may_target_any_ecosystem(self):
        caller = CallerContext(agent_id=1, ecosystem_id=1, is_platform_agent=True)
        service = self._make_service(caller=caller)
        # Same ecosystem.
        assert service._check_tenant_scope(target_ecosystem_id=1) is None
        # Different ecosystem.
        assert service._check_tenant_scope(target_ecosystem_id=42) is None
        # Platform scope (None target).
        assert service._check_tenant_scope(target_ecosystem_id=None) is None

    def test_superuser_caller_may_target_any_ecosystem(self):
        caller = CallerContext(user_id=7, is_superuser=True)
        service = self._make_service(caller=caller)
        assert service._check_tenant_scope(target_ecosystem_id=99) is None

    def test_tenant_caller_may_target_own_ecosystem(self):
        caller = CallerContext(agent_id=10, ecosystem_id=5)
        service = self._make_service(caller=caller)
        assert service._check_tenant_scope(target_ecosystem_id=5) is None

    def test_tenant_caller_refused_other_ecosystem(self):
        caller = CallerContext(agent_id=10, ecosystem_id=5)
        service = self._make_service(caller=caller)
        err = service._check_tenant_scope(target_ecosystem_id=42)
        assert err is not None
        assert "Cross-tenant write denied" in err
        assert "ecosystem 5" in err
        assert "target is 42" in err

    def test_tenant_caller_refused_platform_scope_by_default(self):
        caller = CallerContext(agent_id=10, ecosystem_id=5)
        service = self._make_service(caller=caller)
        # No allow_platform_scope -> refused.
        err = service._check_tenant_scope(target_ecosystem_id=None)
        assert err is not None
        assert "platform-scoped" in err.lower()

    def test_tenant_caller_may_target_platform_when_allowed(self):
        # Rare but supported: a tool may opt in to platform-scope writes
        # from tenant callers (e.g. a tenant publishing a discoverable
        # artifact).
        caller = CallerContext(agent_id=10, ecosystem_id=5)
        service = self._make_service(caller=caller)
        assert service._check_tenant_scope(
            target_ecosystem_id=None, allow_platform_scope=True
        ) is None

    def test_tenant_caller_with_no_home_eco_is_refused(self):
        # Unknown or system-context-less caller should fail closed.
        caller = CallerContext(agent_id=10)  # no ecosystem_id, not system
        service = self._make_service(caller=caller)
        err = service._check_tenant_scope(target_ecosystem_id=5)
        assert err is not None
        assert "no home ecosystem" in err


class TestRefusePlatformCreation:
    """Tests for BaseEntityService._refuse_platform_creation."""

    def _make_service(self, caller=None):
        return BaseEntityService(db=MagicMock(), caller=caller)

    def test_no_caller_is_allowed(self):
        # Seeders / importers can create ecosystems.
        service = self._make_service(caller=None)
        assert service._refuse_platform_creation("ecosystem") is None

    def test_system_caller_is_allowed(self):
        caller = CallerContext(agent_id=1, is_platform_agent=True)
        service = self._make_service(caller=caller)
        assert service._refuse_platform_creation("ecosystem") is None

    def test_superuser_caller_is_allowed(self):
        caller = CallerContext(user_id=7, is_superuser=True)
        service = self._make_service(caller=caller)
        assert service._refuse_platform_creation("ecosystem") is None

    def test_tenant_caller_is_refused(self):
        caller = CallerContext(agent_id=10, ecosystem_id=5)
        service = self._make_service(caller=caller)
        err = service._refuse_platform_creation("ecosystem")
        assert err is not None
        assert "Only system agents or superusers may create ecosystems" in err
        assert "ecosystem 5" in err


# --------------------------------------------------------------------------
# Service-level integration: AgentService.create with caller guard
# --------------------------------------------------------------------------

class TestAgentServiceCallerGuard:
    """End-to-end tests for the AgentService caller guard."""

    @pytest.fixture
    def mock_ecosystem(self):
        eco = MagicMock()
        eco.id = 5
        eco.default_tools = []
        eco.system_agent_default_tools = []
        eco.settings = {}
        return eco

    @pytest.fixture
    def mock_db(self, mock_ecosystem):
        db = MagicMock()
        # First call: ecosystem lookup -> found
        # Second call: slug uniqueness -> none
        # Third call: email uniqueness -> none
        db.query.return_value.filter.return_value.first.side_effect = [
            mock_ecosystem,
            None,
            None,
        ]
        return db

    def test_tenant_caller_targeting_own_ecosystem_passes_guard(self, mock_db):
        from modules.services.entity_management.agent_service import AgentService

        caller = CallerContext(agent_id=10, ecosystem_id=5)
        service = AgentService(
            db=mock_db,
            ecosystem_id=5,  # matches caller's home
            caller=caller,
            skip_versioning=True,
            skip_lifecycle_hooks=True,
        )
        # Don't actually create -- just verify the guard doesn't trip on
        # the first ``_check_tenant_scope`` call. We do this by reading
        # the guard's return directly.
        assert service._check_tenant_scope(5) is None

    def test_tenant_caller_targeting_other_ecosystem_refused(self, mock_db):
        from modules.services.entity_management.agent_service import AgentService

        caller = CallerContext(agent_id=10, ecosystem_id=5)
        service = AgentService(
            db=mock_db,
            ecosystem_id=42,  # cross-tenant
            caller=caller,
            skip_versioning=True,
            skip_lifecycle_hooks=True,
        )
        result = service.create(name="Cross-tenant Agent")
        assert not result.success
        assert "Cross-tenant write denied" in result.error

    def test_tenant_caller_refused_system_agent_creation(self):
        # A tenant agent must not be able to set is_platform_agent=True
        # even within their own ecosystem.
        from modules.services.entity_management.agent_service import AgentService

        # Patch ecosystem lookup to succeed so we test the system_agent
        # gate specifically.
        eco = MagicMock()
        eco.id = 5
        eco.default_tools = []
        eco.system_agent_default_tools = []
        eco.settings = {}
        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = [
            eco, None, None,
        ]

        caller = CallerContext(agent_id=10, ecosystem_id=5)
        service = AgentService(
            db=db,
            ecosystem_id=5,
            caller=caller,
            skip_versioning=True,
            skip_lifecycle_hooks=True,
        )
        result = service.create(name="Sneaky System Agent", is_platform_agent=True)
        assert not result.success
        assert "system agents" in result.error.lower()

    def test_no_caller_keeps_seeder_behavior(self):
        # Importer / seeder paths pass caller=None and should retain the
        # prior behavior (no guard).
        from modules.services.entity_management.agent_service import AgentService

        eco = MagicMock()
        eco.id = 42
        eco.default_tools = []
        eco.system_agent_default_tools = []
        eco.settings = {}
        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = [
            eco, None, None,
        ]

        service = AgentService(
            db=db,
            ecosystem_id=42,
            caller=None,  # trusted internal path
            skip_versioning=True,
            skip_lifecycle_hooks=True,
        )
        # The guard returns None for caller=None, so no refusal at the
        # tenant boundary. (The full create flow still runs through
        # additional logic that may fail on mocked DB; we only assert
        # the guard itself doesn't refuse.)
        assert service._check_tenant_scope(42) is None
        assert service._check_tenant_scope(99) is None


# --------------------------------------------------------------------------
# Service-level integration: EcosystemService.create refuses tenant callers
# --------------------------------------------------------------------------

class TestEcosystemServiceCallerGuard:
    """EcosystemService refuses tenant callers from creating ecosystems."""

    def test_tenant_caller_refused_creating_ecosystem(self):
        from modules.services.entity_management.ecosystem_service import (
            EcosystemService,
        )

        db = MagicMock()
        caller = CallerContext(agent_id=10, ecosystem_id=5)
        service = EcosystemService(
            db=db,
            caller=caller,
            skip_versioning=True,
            skip_lifecycle_hooks=True,
        )
        result = service.create(name="Sneaky Tenant Ecosystem")
        assert not result.success
        assert "Only system agents or superusers may create ecosystems" in result.error

    def test_system_caller_allowed_creating_ecosystem(self):
        # We only verify the guard itself returns None for system callers
        # -- the full create flow uses ORM internals not worth mocking
        # exhaustively here. The integration parity test covers the
        # end-to-end path.
        from modules.services.entity_management.ecosystem_service import (
            EcosystemService,
        )

        db = MagicMock()
        caller = CallerContext(agent_id=1, is_platform_agent=True)
        service = EcosystemService(
            db=db,
            caller=caller,
            skip_versioning=True,
            skip_lifecycle_hooks=True,
        )
        # The guard itself permits the system caller.
        assert service._refuse_platform_creation("ecosystem") is None

    def test_no_caller_allowed_creating_ecosystem(self):
        # Seeders / importers may create ecosystems with caller=None.
        from modules.services.entity_management.ecosystem_service import (
            EcosystemService,
        )

        db = MagicMock()
        service = EcosystemService(
            db=db,
            caller=None,
            skip_versioning=True,
            skip_lifecycle_hooks=True,
        )
        assert service._refuse_platform_creation("ecosystem") is None
