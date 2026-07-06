"""Unit tests for the create_team org-structure MCP tool (AEP org.create_team)."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

SVC_PATCH = "modules.services.org_structure_service.OrgStructureService"
CALLER_PATCH = "modules.mcp_servers.admin.tools.entity_jobs_tools._build_caller_context"
DB_PATCH = "modules.database.SessionLocal"


def _server():
    from modules.mcp_servers.org_structure.server import OrgStructureServer

    return OrgStructureServer()


def _team(team_id=5, slug="builders", eco=2):
    return SimpleNamespace(
        id=team_id, slug=slug, display_name="Builders", team_type="team",
        ecosystem_id=eco, parent_team_id=None,
    )


def _caller(eco=2, system=False):
    return SimpleNamespace(ecosystem_id=eco, can_cross_tenants=system)


class TestCreateTeamTool:
    def test_registered(self):
        server = _server()
        assert "create_team" in server._tool_definitions

    @pytest.mark.asyncio
    async def test_validations(self):
        server = _server()
        with patch(DB_PATCH, return_value=MagicMock()):
            assert (await server.create_team(slug="", display_name="X"))["status"] == "error"
            assert (await server.create_team(slug="x", display_name=""))["status"] == "error"
            result = await server.create_team(slug="x", display_name="X", team_type="squad")
            assert result["status"] == "error" and "team_type" in result["error"]

    @pytest.mark.asyncio
    async def test_tenant_pinned_to_own_ecosystem(self):
        server = _server()
        service = MagicMock()
        service.get_team.return_value = None
        service.create_team.return_value = _team(eco=2)
        with patch(DB_PATCH, return_value=MagicMock()), \
             patch(CALLER_PATCH, return_value=_caller(eco=2, system=False)), \
             patch(SVC_PATCH, return_value=service) as SVC:
            result = await server.create_team(
                slug="builders", display_name="Builders",
                ecosystem_id=9,  # tenant tries another ecosystem
                agent_id=3,
            )
        assert result["status"] == "success"
        # Service constructed for the CALLER's ecosystem, not the requested one.
        args, _ = SVC.call_args
        assert args[1] == 2

    @pytest.mark.asyncio
    async def test_system_agent_can_target_other_ecosystem(self):
        server = _server()
        service = MagicMock()
        service.get_team.return_value = None
        service.create_team.return_value = _team(eco=9)
        with patch(DB_PATCH, return_value=MagicMock()), \
             patch(CALLER_PATCH, return_value=_caller(eco=1, system=True)), \
             patch(SVC_PATCH, return_value=service) as SVC:
            result = await server.create_team(
                slug="builders", display_name="Builders",
                ecosystem_id=9, agent_id=1,
            )
        assert result["status"] == "success"
        args, _ = SVC.call_args
        assert args[1] == 9

    @pytest.mark.asyncio
    async def test_duplicate_slug_refused(self):
        server = _server()
        service = MagicMock()
        service.get_team.return_value = _team()
        with patch(DB_PATCH, return_value=MagicMock()), \
             patch(CALLER_PATCH, return_value=_caller()), \
             patch(SVC_PATCH, return_value=service):
            result = await server.create_team(
                slug="builders", display_name="Builders", agent_id=3,
            )
        assert result["status"] == "error"
        assert "already exists" in result["error"]
        service.create_team.assert_not_called()

    @pytest.mark.asyncio
    async def test_success_shape(self):
        server = _server()
        service = MagicMock()
        service.get_team.return_value = None
        service.create_team.return_value = _team()
        with patch(DB_PATCH, return_value=MagicMock()), \
             patch(CALLER_PATCH, return_value=_caller()), \
             patch(SVC_PATCH, return_value=service):
            result = await server.create_team(
                slug="builders", display_name="Builders",
                parent_team_slug="eng", agent_id=3,
            )
        assert result["status"] == "success"
        assert result["team_id"] == 5
        assert "list_teams" in result["next_steps"]
        _, kwargs = service.create_team.call_args
        assert kwargs["parent_team_slug"] == "eng"
