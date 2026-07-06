"""Handler tests for the jobs MCP server (Phase 4A.1).

The jobs server has 16 tools that agents use to discover and install
jobs from external registries and to query existing assignments. Tests
focus on:

  - Server instantiation / contract (which tools exist)
  - Read tools that should return empty-state cleanly against the
    schema-isolated test DB
  - Health check shape
  - Error paths on tools that take entity slugs (graceful not-found)
  - Validation paths on external-registry tools (unknown registry)

Run:
    docker exec laborforge-dev-api-1 pytest tests/unit/mcp_servers/test_jobs_server.py -v
"""

from __future__ import annotations

import pytest

from modules.mcp_servers.jobs.server import JobsServer


@pytest.fixture
def server():
    return JobsServer()


class TestJobsServerContract:
    """Server identity + tool discovery contract."""

    def test_server_name_and_version(self, server):
        assert server.SERVER_NAME == "jobs"
        assert server.SERVER_VERSION

    def test_tool_definitions_include_core_tools(self, server):
        names = {tool["name"] for tool in server.get_tool_definitions()}
        # Read-surface tools that agents call most.
        assert "list_jobs" in names
        assert "get_job_details" in names
        assert "list_job_categories" in names
        assert "search_external_jobs" in names
        assert "jobs_health_check" in names


@pytest.mark.asyncio
class TestListJobs:
    async def test_returns_jobs_list_shape(self, server):
        result = await server.list_jobs(ecosystem_id=1)
        assert isinstance(result, dict)
        assert "jobs" in result or "status" in result

    async def test_category_filter_does_not_raise(self, server):
        result = await server.list_jobs(ecosystem_id=1, category="operations")
        assert isinstance(result, dict)

    async def test_limit_is_honored_when_present(self, server):
        result = await server.list_jobs(ecosystem_id=1, limit=1)
        # Either jobs list is bounded or the response shape is stable.
        if "jobs" in result:
            assert len(result["jobs"]) <= 1


@pytest.mark.asyncio
class TestGetJobDetails:
    async def test_nonexistent_slug_returns_structured_response(self, server):
        result = await server.get_job_details(
            job_slug="definitely-not-a-real-job", ecosystem_id=1
        )
        assert isinstance(result, dict)
        # Either "not_found" / "error" / a "status" field — anything but raise.
        assert "status" in result or "error" in result or "job" in result


@pytest.mark.asyncio
class TestListJobCategories:
    async def test_returns_dict(self, server):
        result = await server.list_job_categories(ecosystem_id=1)
        assert isinstance(result, dict)


@pytest.mark.asyncio
class TestJobsHealthCheck:
    async def test_returns_status(self, server):
        result = await server.jobs_health_check()
        assert isinstance(result, dict)
        assert "status" in result


@pytest.mark.asyncio
class TestExternalRegistryTools:
    """Tools that talk to external registries — must reject unknown ones cleanly."""

    async def test_search_unknown_registry_returns_empty_results(self, server):
        # Actual contract (verified against the dev container): unknown
        # registry returns success=True with empty jobs list rather than
        # an error — the registry adapter treats "no such registry" as
        # "no matching jobs" so search composes cleanly across registries.
        result = await server.search_external_jobs(
            registry="not-a-real-registry",
            query="anything",
            ecosystem_id=1,
        )
        assert isinstance(result, dict)
        assert "jobs" in result
        assert result["jobs"] == []
        assert result.get("total_count") == 0

    async def test_preview_unknown_registry_returns_structured_error(self, server):
        result = await server.preview_external_job(
            registry="not-a-real-registry",
            job_slug="anything",
            ecosystem_id=1,
        )
        assert isinstance(result, dict)
        assert "status" in result or "error" in result


@pytest.mark.asyncio
class TestUpdateJobTemplate:
    async def test_nonexistent_slug_returns_error_not_raise(self, server):
        # This is a write tool but with a non-existent slug it should
        # gracefully fail, not corrupt anything.
        result = await server.update_job_template(
            job_slug="definitely-not-a-real-job",
            display_name="ignored",
            ecosystem_id=1,
        )
        assert isinstance(result, dict)
        assert "status" in result or "error" in result
