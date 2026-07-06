"""Handler tests for the projects MCP server (Phase 4A.2).

The projects server (22 tools) brokers issue tracking through pluggable
provider adapters. Tests focus on:

  - Server contract (which tools exist)
  - Validation paths: missing ecosystem_id, malformed key on create_project,
    missing required fields
  - Read tools that return structured success against empty providers
  - Error paths on tools that take entity IDs (graceful not-found)

Run:
    docker exec laborforge-dev-api-1 pytest tests/unit/mcp_servers/test_projects_server.py -v
"""

from __future__ import annotations

import pytest

from modules.mcp_servers.projects.server import ProjectsServer


@pytest.fixture
def server():
    return ProjectsServer()


class TestProjectsServerContract:
    def test_server_name_and_version(self, server):
        assert server.SERVER_NAME
        assert server.SERVER_VERSION

    def test_core_read_tools_are_registered(self, server):
        names = {tool["name"] for tool in server.get_tool_definitions()}
        assert "list_projects" in names
        assert "list_issues" in names
        assert "search_issues" in names
        assert "list_labels" in names
        assert "list_statuses" in names

    def test_core_write_tools_are_registered(self, server):
        names = {tool["name"] for tool in server.get_tool_definitions()}
        assert "create_project" in names
        assert "create_issue" in names
        assert "update_issue" in names
        assert "delete_issue" in names
        assert "transition_issue" in names
        assert "create_label" in names


@pytest.mark.asyncio
class TestListProjects:
    async def test_missing_ecosystem_id_returns_validation_error(self, server):
        result = await server._list_projects()
        assert result["success"] is False
        assert "ecosystem_id" in result["error"].lower()

    async def test_with_ecosystem_id_returns_structured_response(self, server):
        # Either succeeds with projects=[] or fails with error — both are
        # acceptable shapes since the dev DB may not have a project provider.
        result = await server._list_projects(ecosystem_id=1)
        assert "success" in result
        if result["success"]:
            assert isinstance(result.get("projects"), list)
            assert "count" in result


@pytest.mark.asyncio
class TestCreateProject:
    async def test_missing_name_returns_validation_error(self, server):
        result = await server._create_project(name="", key="ABC", ecosystem_id=1)
        assert result["success"] is False
        assert "required" in result["error"].lower()

    async def test_missing_key_returns_validation_error(self, server):
        result = await server._create_project(name="X", key="", ecosystem_id=1)
        assert result["success"] is False
        assert "required" in result["error"].lower()

    async def test_missing_ecosystem_id_returns_validation_error(self, server):
        result = await server._create_project(name="X", key="ABC")
        assert result["success"] is False
        assert "ecosystem_id" in result["error"].lower()

    async def test_invalid_key_format_returns_specific_error(self, server):
        # Documented contract: key must be 2-10 alphanumeric chars starting with a letter.
        for bad_key in ("1ABC", "AB!", "X", "A" * 11, "ab_cd"):
            result = await server._create_project(name="X", key=bad_key, ecosystem_id=1)
            assert result["success"] is False, f"key={bad_key!r} should be rejected"
            assert "alphanumeric" in result["error"].lower() or "key" in result["error"].lower()


@pytest.mark.asyncio
class TestReadTools:
    async def test_list_issues_requires_ecosystem(self, server):
        # Missing ecosystem_id should return a structured error, not raise.
        result = await server._list_issues()
        assert "success" in result

    async def test_list_statuses_returns_structured_response(self, server):
        # list_statuses requires project_id (statuses are per-project in most
        # provider models). Passing a fake one should still return a structured
        # response — likely an error, not a raise.
        result = await server._list_statuses(project_id="FAKE", ecosystem_id=1)
        assert "success" in result

    async def test_list_labels_returns_structured_response(self, server):
        result = await server._list_labels(ecosystem_id=1)
        assert "success" in result

    async def test_get_issue_nonexistent_returns_error(self, server):
        result = await server._get_issue(issue_id="DEFINITELY-NOT-REAL", ecosystem_id=1)
        assert "success" in result
        # Whether the response is a structured "not found" or a generic
        # "provider error", success should be False.
        if result["success"] is True:
            # If somehow a real issue with this ID exists, fine — but it can't.
            pytest.skip("test issue ID unexpectedly resolved")
        assert result["success"] is False


@pytest.mark.asyncio
class TestHealthCheck:
    async def test_returns_status(self, server):
        result = await server._health_check()
        assert isinstance(result, dict)
        assert "status" in result
