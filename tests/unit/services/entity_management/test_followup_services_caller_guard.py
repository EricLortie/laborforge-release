"""
Unit tests for caller-context tenant scope across the followup services:
JobService, SkillService, WorkflowService, SystemPromptTemplateService,
MCPInstanceService, SocialRoomService.

These are scope-pin tests, not full parity tests -- they assert that the
caller guard refuses cross-tenant writes for tenant callers and permits
them for system callers and trusted internal paths (caller=None).
"""

from unittest.mock import MagicMock

import pytest

from modules.services.entity_management.types import CallerContext


# --------------------------------------------------------------------------
# JobService
# --------------------------------------------------------------------------


class TestJobServiceCallerGuard:
    def test_tenant_caller_refused_creating_template_in_other_ecosystem(self):
        from modules.services.entity_management.job_service import JobService

        db = MagicMock()
        # Make sure the lookup-existing path never runs by returning None
        db.query.return_value.filter.return_value.first.return_value = None
        caller = CallerContext(agent_id=10, ecosystem_id=5)
        service = JobService(db=db, caller=caller, auto_commit=False)
        result = service.create_template_with_initial_release(
            owner_ecosystem_id=42,
            slug="cross-tenant",
            display_name="Cross Tenant",
        )
        assert not result.success
        assert "Cross-tenant write denied" in result.error

    def test_tenant_caller_refused_creating_system_template(self):
        from modules.services.entity_management.job_service import JobService

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        caller = CallerContext(agent_id=10, ecosystem_id=5)
        service = JobService(db=db, caller=caller, auto_commit=False)
        # owner_ecosystem_id=None is a system-template create.
        result = service.create_template_with_initial_release(
            owner_ecosystem_id=None,
            slug="system-template",
            display_name="System Template",
        )
        assert not result.success
        assert "platform-scoped" in result.error.lower() or "system" in result.error.lower()

    def test_system_caller_can_create_system_template(self):
        # We can't easily run the full create flow with mocks, so just
        # assert the guard itself doesn't refuse for the system caller.
        from modules.services.entity_management.job_service import JobService

        db = MagicMock()
        caller = CallerContext(agent_id=1, is_platform_agent=True)
        service = JobService(db=db, caller=caller, auto_commit=False)
        assert service._check_tenant_scope(None) is None  # platform OK for system
        assert service._check_tenant_scope(42) is None    # any tenant OK

    def test_no_caller_keeps_seeder_behavior(self):
        from modules.services.entity_management.job_service import JobService

        db = MagicMock()
        service = JobService(db=db, caller=None, auto_commit=False)
        assert service._check_tenant_scope(None) is None
        assert service._check_tenant_scope(42) is None


# --------------------------------------------------------------------------
# WorkflowService
# --------------------------------------------------------------------------


class TestWorkflowServiceCallerGuard:
    def test_tenant_caller_refused_creating_in_other_ecosystem(self):
        from modules.services.entity_management.workflow_service import WorkflowService

        db = MagicMock()
        # Bypass the existing-row query.
        db.query.return_value.filter.return_value.first.return_value = None
        caller = CallerContext(agent_id=10, ecosystem_id=5)
        service = WorkflowService(db=db, caller=caller, auto_commit=False)
        result = service.create(
            ecosystem_id=42,
            name="Cross Tenant",
            reactflow_definition={},
            langgraph_definition={},
        )
        assert not result.success
        assert "Cross-tenant write denied" in result.error

    def test_tenant_caller_refused_upsert_to_other_ecosystem(self):
        from modules.services.entity_management.workflow_service import WorkflowService

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        caller = CallerContext(agent_id=10, ecosystem_id=5)
        service = WorkflowService(db=db, caller=caller, auto_commit=False)
        result = service.upsert_by_slug(
            ecosystem_id=42,
            slug="x",
            name="X",
            reactflow_definition={},
            langgraph_definition={},
        )
        assert not result.success
        assert "Cross-tenant write denied" in result.error


# --------------------------------------------------------------------------
# SystemPromptTemplateService
# --------------------------------------------------------------------------


class TestSystemPromptTemplateServiceCallerGuard:
    def test_tenant_caller_refused_upsert_for_system_default(self):
        # ``ecosystem_id=None`` means system-default template; tenants
        # cannot create those.
        from modules.services.entity_management.system_prompt_template_service import (
            SystemPromptTemplateService,
        )

        db = MagicMock()
        caller = CallerContext(agent_id=10, ecosystem_id=5)
        service = SystemPromptTemplateService(db=db, caller=caller, auto_commit=False)
        result = service.upsert_by_key(
            template_key="sneaky_default",
            name="Sneaky",
            content="...",
            ecosystem_id=None,
        )
        assert not result.success
        assert "platform-scoped" in result.error.lower()

    def test_tenant_caller_refused_upsert_to_other_ecosystem(self):
        from modules.services.entity_management.system_prompt_template_service import (
            SystemPromptTemplateService,
        )

        db = MagicMock()
        caller = CallerContext(agent_id=10, ecosystem_id=5)
        service = SystemPromptTemplateService(db=db, caller=caller, auto_commit=False)
        result = service.upsert_by_key(
            template_key="x",
            name="X",
            content="...",
            ecosystem_id=42,
        )
        assert not result.success
        assert "Cross-tenant write denied" in result.error


# --------------------------------------------------------------------------
# MCPInstanceService
# --------------------------------------------------------------------------


class TestMCPInstanceServiceCallerGuard:
    def test_tenant_caller_refused_upsert_in_other_ecosystem(self):
        from modules.services.entity_management.mcp_instance_service import (
            MCPInstanceService,
        )

        db = MagicMock()
        caller = CallerContext(agent_id=10, ecosystem_id=5)
        service = MCPInstanceService(db=db, caller=caller, auto_commit=False)
        result = service.upsert_by_instance_name(
            instance_name="x",
            definition_id=1,
            ecosystem_id=42,
        )
        assert not result.success
        assert "Cross-tenant write denied" in result.error

    def test_tenant_caller_refused_platform_wide_instance(self):
        # ecosystem_id=None means platform-wide instance; tenants can't.
        from modules.services.entity_management.mcp_instance_service import (
            MCPInstanceService,
        )

        db = MagicMock()
        caller = CallerContext(agent_id=10, ecosystem_id=5)
        service = MCPInstanceService(db=db, caller=caller, auto_commit=False)
        result = service.upsert_by_instance_name(
            instance_name="x",
            definition_id=1,
            ecosystem_id=None,
        )
        assert not result.success
        assert "platform-scoped" in result.error.lower()


# --------------------------------------------------------------------------
# SocialRoomService
# --------------------------------------------------------------------------


class TestSocialRoomServiceCallerGuard:
    def test_tenant_caller_refused_room_in_other_ecosystem(self):
        from modules.services.entity_management.social_room_service import (
            SocialRoomService,
        )

        db = MagicMock()
        caller = CallerContext(agent_id=10, ecosystem_id=5)
        service = SocialRoomService(db=db, caller=caller, auto_commit=False)
        result = service.upsert_by_owner_scope_slug(
            slug="cross-tenant",
            scope="ecosystem",
            owner_ecosystem_id=42,
        )
        assert not result.success
        assert "Cross-tenant write denied" in result.error

    def test_tenant_caller_refused_platform_room(self):
        # owner_ecosystem_id=None means The Lofts-style platform room.
        from modules.services.entity_management.social_room_service import (
            SocialRoomService,
        )

        db = MagicMock()
        caller = CallerContext(agent_id=10, ecosystem_id=5)
        service = SocialRoomService(db=db, caller=caller, auto_commit=False)
        result = service.upsert_by_owner_scope_slug(
            slug="platform-room",
            scope="platform",
            owner_ecosystem_id=None,
        )
        assert not result.success
        assert "platform-scoped" in result.error.lower()


# --------------------------------------------------------------------------
# SkillService
# --------------------------------------------------------------------------


class TestSkillServiceCallerGuard:
    def test_skill_service_inherits_from_base(self):
        # Ensure the inheritance change took (so the caller field exists).
        from modules.services.skill_service import SkillService
        from modules.services.entity_management.base import BaseEntityService

        assert issubclass(SkillService, BaseEntityService)

    def test_tenant_caller_targeting_own_ecosystem_passes_guard(self):
        from modules.services.skill_service import SkillService

        db = MagicMock()
        caller = CallerContext(agent_id=10, ecosystem_id=5)
        service = SkillService(db=db, ecosystem_id=5, caller=caller)
        assert service._check_tenant_scope(5) is None

    def test_tenant_caller_targeting_other_ecosystem_refused(self):
        from modules.services.skill_service import SkillService

        db = MagicMock()
        caller = CallerContext(agent_id=10, ecosystem_id=5)
        service = SkillService(db=db, ecosystem_id=42, caller=caller)
        err = service._check_tenant_scope(42)
        assert err is not None
        assert "Cross-tenant write denied" in err

    def test_upsert_refuses_tenant_cross_ecosystem(self):
        from modules.services.skill_service import SkillService

        db = MagicMock()
        # Make sure no existing skill is found
        db.query.return_value.filter.return_value.first.return_value = None
        caller = CallerContext(agent_id=10, ecosystem_id=5)
        service = SkillService(db=db, ecosystem_id=42, caller=caller)
        result = service.upsert_by_slug(
            slug="x", name="X", prompt_template="...", ecosystem_id=42,
        )
        assert not result.success
        assert "Cross-tenant write denied" in result.error


# --------------------------------------------------------------------------
# OperatingModeService
# --------------------------------------------------------------------------


class TestOperatingModeServiceCallerGuard:
    def test_tenant_caller_refused_upsert_to_other_ecosystem(self):
        from modules.services.entity_management.operating_mode_service import (
            OperatingModeService,
        )

        db = MagicMock()
        # Bypass the existing-row query; the guard fires before it anyway.
        db.query.return_value.filter.return_value.first.return_value = None
        caller = CallerContext(agent_id=10, ecosystem_id=5)
        service = OperatingModeService(db=db, caller=caller, auto_commit=False)
        result = service.upsert_by_slug(
            owner_ecosystem_id=42, slug="cross-tenant", display_name="Cross Tenant",
        )
        assert not result.success
        assert "Cross-tenant write denied" in result.error

    def test_tenant_caller_refused_platform_scoped_mode(self):
        # owner_ecosystem_id=None is a platform-scoped (system) mode; tenants can't.
        from modules.services.entity_management.operating_mode_service import (
            OperatingModeService,
        )

        db = MagicMock()
        caller = CallerContext(agent_id=10, ecosystem_id=5)
        service = OperatingModeService(db=db, caller=caller, auto_commit=False)
        result = service.upsert_by_slug(
            owner_ecosystem_id=None, slug="platform-mode", display_name="Platform Mode",
        )
        assert not result.success
        assert "platform-scoped" in result.error.lower()

    def test_system_caller_passes_guard(self):
        from modules.services.entity_management.operating_mode_service import (
            OperatingModeService,
        )

        db = MagicMock()
        caller = CallerContext(agent_id=1, is_platform_agent=True)
        service = OperatingModeService(db=db, caller=caller, auto_commit=False)
        assert service._check_tenant_scope(None) is None  # platform OK for system
        assert service._check_tenant_scope(42) is None    # any tenant OK

    def test_no_caller_keeps_seeder_behavior(self):
        from modules.services.entity_management.operating_mode_service import (
            OperatingModeService,
        )

        db = MagicMock()
        service = OperatingModeService(db=db, caller=None, auto_commit=False)
        assert service._check_tenant_scope(None) is None
        assert service._check_tenant_scope(42) is None
