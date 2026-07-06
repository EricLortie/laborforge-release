"""Unit tests for entity_workflow_tools MCP admin tools."""

from unittest.mock import MagicMock, patch

import pytest

from modules.mcp_servers.admin.tools.entity_workflow_tools import (
    EntityWorkflowToolsMixin,
)
from modules.services.entity_management.types import EntityResult


@pytest.fixture
def tool_instance():
    class _Host(EntityWorkflowToolsMixin):
        pass

    return _Host()


# ---------------------------------------------------------------------------
# create_workflow
# ---------------------------------------------------------------------------


class TestCreateWorkflow:
    @pytest.mark.asyncio
    async def test_rejects_missing_required_fields(self, tool_instance):
        # name missing
        r = await tool_instance.create_workflow(
            name="", slug="x", reactflow_definition={}, langgraph_definition={},
            target_ecosystem_id=1,
        )
        assert not r["success"]

        # slug missing
        r = await tool_instance.create_workflow(
            name="x", slug="", reactflow_definition={}, langgraph_definition={},
            target_ecosystem_id=1,
        )
        assert not r["success"]

        # reactflow_definition missing (None)
        r = await tool_instance.create_workflow(
            name="x", slug="x", reactflow_definition=None,
            langgraph_definition={}, target_ecosystem_id=1,
        )
        assert not r["success"]

    @pytest.mark.asyncio
    async def test_rejects_missing_ecosystem(self, tool_instance):
        r = await tool_instance.create_workflow(
            name="x", slug="x",
            reactflow_definition={}, langgraph_definition={},
        )
        assert not r["success"]
        assert "ecosystem" in r["error"].lower()

    @pytest.mark.asyncio
    async def test_resolves_ecosystem_by_slug(self, tool_instance):
        mock_eco = MagicMock(id=42, slug="hipster")
        mock_workflow = MagicMock(
            id=100, ecosystem_id=42, name="Test", slug="test", version=1,
            is_active=True, is_public=False, is_system=False,
        )
        result_obj = EntityResult.success_created(entity=mock_workflow)
        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = mock_eco
        mock_service = MagicMock()
        mock_service.create.return_value = result_obj

        with patch("modules.database.SessionLocal", return_value=mock_db), \
             patch(
                "modules.services.entity_management.WorkflowService",
                return_value=mock_service,
             ):
            r = await tool_instance.create_workflow(
                name="Test",
                slug="test",
                reactflow_definition={"nodes": []},
                langgraph_definition={"nodes": []},
                target_ecosystem_slug="hipster",
            )
        assert r["success"]
        assert r["workflow_id"] == 100
        assert r["version"] == 1
        # Service called with the resolved ecosystem id.
        call_kwargs = mock_service.create.call_args.kwargs
        assert call_kwargs["ecosystem_id"] == 42

    @pytest.mark.asyncio
    async def test_passes_fields_blob_to_service(self, tool_instance):
        mock_eco = MagicMock(id=1)
        mock_workflow = MagicMock(
            id=1, ecosystem_id=1, name="X", slug="x", version=1,
            is_active=True, is_public=False, is_system=True,
        )
        result_obj = EntityResult.success_created(entity=mock_workflow)
        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = mock_eco
        mock_service = MagicMock()
        mock_service.create.return_value = result_obj

        with patch("modules.database.SessionLocal", return_value=mock_db), \
             patch(
                "modules.services.entity_management.WorkflowService",
                return_value=mock_service,
             ):
            await tool_instance.create_workflow(
                name="X",
                slug="x",
                reactflow_definition={"nodes": []},
                langgraph_definition={"nodes": []},
                target_ecosystem_id=1,
                is_system=True,
                schedule_cron="@daily",
                timeout_seconds=900,
                workflow_category="analysis",
                tags=["a", "b"],
            )
        fields = mock_service.create.call_args.kwargs["fields"]
        assert fields["is_system"] is True
        assert fields["schedule_cron"] == "@daily"
        assert fields["timeout_seconds"] == 900
        assert fields["workflow_category"] == "analysis"
        assert fields["tags"] == ["a", "b"]


# ---------------------------------------------------------------------------
# update_workflow
# ---------------------------------------------------------------------------


class TestUpdateWorkflow:
    @pytest.mark.asyncio
    async def test_rejects_missing_workflow_id(self, tool_instance):
        r = await tool_instance.update_workflow(
            workflow_id=0, updates={"name": "x"},
        )
        assert not r["success"]

    @pytest.mark.asyncio
    async def test_rejects_empty_updates(self, tool_instance):
        r = await tool_instance.update_workflow(workflow_id=1, updates={})
        assert not r["success"]

    @pytest.mark.asyncio
    async def test_rejects_non_dict_updates(self, tool_instance):
        r = await tool_instance.update_workflow(
            workflow_id=1, updates="not a dict",  # type: ignore
        )
        assert not r["success"]

    @pytest.mark.asyncio
    async def test_routes_through_service(self, tool_instance):
        mock_workflow = MagicMock(id=1, version=2)
        result_obj = EntityResult.success_updated(
            entity=mock_workflow, changed_fields=["description"],
        )
        mock_db = MagicMock()
        mock_service = MagicMock()
        mock_service.update.return_value = result_obj

        with patch("modules.database.SessionLocal", return_value=mock_db), \
             patch(
                "modules.services.entity_management.WorkflowService",
                return_value=mock_service,
             ):
            r = await tool_instance.update_workflow(
                workflow_id=1,
                updates={"description": "new"},
            )
        assert r["success"]
        assert r["workflow_id"] == 1
        assert r["version"] == 2
        assert r["changed_fields"] == ["description"]
        assert r["updated"] is True

    @pytest.mark.asyncio
    async def test_allow_system_passes_through(self, tool_instance):
        mock_workflow = MagicMock(id=1, version=3)
        result_obj = EntityResult.success_updated(
            entity=mock_workflow, changed_fields=["description"],
        )
        mock_db = MagicMock()
        mock_service = MagicMock()
        mock_service.update.return_value = result_obj

        with patch("modules.database.SessionLocal", return_value=mock_db), \
             patch(
                "modules.services.entity_management.WorkflowService",
                return_value=mock_service,
             ):
            await tool_instance.update_workflow(
                workflow_id=1,
                updates={"description": "tweaked"},
                allow_system=True,
                bump_version=False,
            )
        call_kwargs = mock_service.update.call_args.kwargs
        assert call_kwargs["allow_system"] is True
        assert call_kwargs["bump_version"] is False
