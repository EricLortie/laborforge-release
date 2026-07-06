"""Unit tests for entity_jobs_tools MCP admin tools.

Mocks the SessionLocal + JobService so we test the tool's contract
(arg validation, ecosystem resolution, service routing, response shape)
without touching the real DB. Integration coverage of JobService
itself lives in tests/integration/entity_management/test_job_service_parity.py.
"""

from unittest.mock import MagicMock, patch

import pytest

from modules.mcp_servers.admin.tools.entity_jobs_tools import EntityJobsToolsMixin
from modules.services.entity_management.types import EntityResult


@pytest.fixture
def tool_instance():
    """The mixin needs a host class to instantiate; bare instance is enough."""
    class _Host(EntityJobsToolsMixin):
        pass

    return _Host()


# ---------------------------------------------------------------------------
# create_job_template
# ---------------------------------------------------------------------------


class TestCreateJobTemplate:
    @pytest.mark.asyncio
    async def test_rejects_empty_slug(self, tool_instance):
        result = await tool_instance.create_job_template(
            slug="", display_name="X",
        )
        assert not result["success"]
        assert "slug" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_rejects_empty_display_name(self, tool_instance):
        result = await tool_instance.create_job_template(
            slug="x", display_name="",
        )
        assert not result["success"]
        assert "display_name" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_resolves_ecosystem_by_slug(self, tool_instance):
        mock_eco = MagicMock(id=42, slug="hipster")
        mock_template = MagicMock(id=100, slug="research", owner_ecosystem_id=42)
        mock_release = MagicMock(id=200, version="1.0.0")

        result_obj = EntityResult.success_created(entity=mock_template)
        result_obj.raw = {"release": mock_release, "template": mock_template}

        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = mock_eco
        mock_service = MagicMock()
        mock_service.create_template_with_initial_release.return_value = result_obj

        with patch("modules.database.SessionLocal", return_value=mock_db), \
             patch(
                "modules.services.entity_management.JobService",
                return_value=mock_service,
             ):
            result = await tool_instance.create_job_template(
                slug="research",
                display_name="Research",
                target_ecosystem_slug="hipster",
            )

        assert result["success"]
        assert result["template_id"] == 100
        assert result["template_slug"] == "research"
        assert result["release_id"] == 200
        assert result["release_version"] == "1.0.0"
        assert result["owner_ecosystem_id"] == 42
        # The service was called with the resolved ecosystem id.
        call_kwargs = mock_service.create_template_with_initial_release.call_args.kwargs
        assert call_kwargs["owner_ecosystem_id"] == 42

    @pytest.mark.asyncio
    async def test_missing_ecosystem_slug_returns_404(self, tool_instance):
        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = None

        with patch("modules.database.SessionLocal", return_value=mock_db):
            result = await tool_instance.create_job_template(
                slug="x",
                display_name="X",
                target_ecosystem_slug="does-not-exist",
            )
        assert not result["success"]
        assert "does-not-exist" in result["error"]

    @pytest.mark.asyncio
    async def test_no_ecosystem_creates_platform_template(self, tool_instance):
        # No target ecosystem -> platform-level template (owner_ecosystem_id=None)
        mock_template = MagicMock(id=1, slug="platform-job", owner_ecosystem_id=None)
        mock_release = MagicMock(id=2, version="1.0.0")
        result_obj = EntityResult.success_created(entity=mock_template)
        result_obj.raw = {"release": mock_release, "template": mock_template}

        mock_db = MagicMock()
        mock_service = MagicMock()
        mock_service.create_template_with_initial_release.return_value = result_obj

        with patch("modules.database.SessionLocal", return_value=mock_db), \
             patch(
                "modules.services.entity_management.JobService",
                return_value=mock_service,
             ):
            result = await tool_instance.create_job_template(
                slug="platform-job", display_name="Platform Job",
            )
        assert result["success"]
        assert result["owner_ecosystem_id"] is None
        call_kwargs = mock_service.create_template_with_initial_release.call_args.kwargs
        assert call_kwargs["owner_ecosystem_id"] is None


# ---------------------------------------------------------------------------
# install_job_release
# ---------------------------------------------------------------------------


class TestInstallJobRelease:
    @pytest.mark.asyncio
    async def test_rejects_missing_release_id(self, tool_instance):
        result = await tool_instance.install_job_release(
            release_id=0, ecosystem_id=1,
        )
        assert not result["success"]
        assert "release_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_rejects_missing_ecosystem(self, tool_instance):
        result = await tool_instance.install_job_release(release_id=100)
        assert not result["success"]
        assert "ecosystem" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_installs_via_service(self, tool_instance):
        mock_install = MagicMock(
            id=500, ecosystem_id=42, release_id=100, status="installed",
        )
        result_obj = EntityResult.success_created(entity=mock_install)
        mock_db = MagicMock()
        mock_service = MagicMock()
        mock_service.install_release_to_ecosystem.return_value = result_obj

        with patch("modules.database.SessionLocal", return_value=mock_db), \
             patch(
                "modules.services.entity_management.JobService",
                return_value=mock_service,
             ):
            result = await tool_instance.install_job_release(
                release_id=100, ecosystem_id=42,
            )
        assert result["success"]
        assert result["install_id"] == 500
        assert result["status"] == "installed"
        assert result["created"] is True


# ---------------------------------------------------------------------------
# assign_job_to_agent / assign_job_to_role
# ---------------------------------------------------------------------------


class TestAssignJob:
    @pytest.mark.asyncio
    async def test_assign_to_agent_rejects_zero_ids(self, tool_instance):
        result = await tool_instance.assign_job_to_agent(
            job_install_id=0, agent_id=5,
        )
        assert not result["success"]

    @pytest.mark.asyncio
    async def test_assign_to_role_rejects_zero_ids(self, tool_instance):
        result = await tool_instance.assign_job_to_role(
            job_install_id=5, org_role_id=0,
        )
        assert not result["success"]

    @pytest.mark.asyncio
    async def test_assign_to_agent_routes_through_service(self, tool_instance):
        mock_assignment = MagicMock(
            id=10, job_install_id=1, agent_id=5, stack_order=3,
        )
        result_obj = EntityResult.success_created(entity=mock_assignment)
        mock_db = MagicMock()
        mock_service = MagicMock()
        mock_service.assign_install_to_agent.return_value = result_obj

        with patch("modules.database.SessionLocal", return_value=mock_db), \
             patch(
                "modules.services.entity_management.JobService",
                return_value=mock_service,
             ):
            result = await tool_instance.assign_job_to_agent(
                job_install_id=1, agent_id=5, stack_order=3,
            )
        assert result["success"]
        assert result["assignment_id"] == 10
        assert result["stack_order"] == 3

    @pytest.mark.asyncio
    async def test_assign_to_role_routes_through_service(self, tool_instance):
        mock_assignment = MagicMock(
            id=11, job_install_id=1, org_role_id=20, stack_order=0, is_active=True,
        )
        result_obj = EntityResult.success_created(entity=mock_assignment)
        mock_db = MagicMock()
        mock_service = MagicMock()
        mock_service.assign_install_to_role.return_value = result_obj

        with patch("modules.database.SessionLocal", return_value=mock_db), \
             patch(
                "modules.services.entity_management.JobService",
                return_value=mock_service,
             ):
            result = await tool_instance.assign_job_to_role(
                job_install_id=1, org_role_id=20,
            )
        assert result["success"]
        assert result["assignment_id"] == 11
        assert result["org_role_id"] == 20
