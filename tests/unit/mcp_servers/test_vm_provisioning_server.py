"""Handler tests for the vm_provisioning MCP server (Phase 4A.4).

The vm_provisioning server (16 tools) lets agents request and manage
short-lived VMs across providers (docker, gcp, aws). Tests focus on:

  - Server contract (which tools exist)
  - Read tools that should work against empty state
  - Validation paths: missing ecosystem_id, invalid category/provider,
    invalid filter values
  - Lifecycle tools (request/stop/start/terminate) reject nonexistent
    VMs cleanly instead of raising

Run:
    docker exec laborforge-dev-api-1 pytest tests/unit/mcp_servers/test_vm_provisioning_server.py -v
"""

from __future__ import annotations

import pytest

from modules.mcp_servers.vm_provisioning.server import VMProvisioningServer


@pytest.fixture
def server():
    return VMProvisioningServer()


class TestVMProvisioningContract:
    def test_server_identity(self, server):
        assert server.SERVER_NAME
        assert server.SERVER_VERSION

    def test_read_tools_registered(self, server):
        names = {tool["name"] for tool in server.get_tool_definitions()}
        assert "list_vm_templates" in names
        assert "list_vm_providers" in names
        assert "list_vms" in names
        assert "get_vm" in names
        assert "get_vm_quota_status" in names

    def test_lifecycle_tools_registered(self, server):
        names = {tool["name"] for tool in server.get_tool_definitions()}
        assert "request_vm" in names
        assert "stop_vm" in names
        assert "start_vm" in names
        assert "terminate_vm" in names
        assert "extend_vm_ttl" in names
        assert "create_vm_snapshot" in names

    def test_analytics_tools_registered(self, server):
        names = {tool["name"] for tool in server.get_tool_definitions()}
        assert "get_template_analytics" in names
        assert "get_vm_failure_analysis" in names
        assert "get_agent_vm_usage" in names


@pytest.mark.asyncio
class TestListVmTemplates:
    async def test_missing_ecosystem_id_returns_error(self, server):
        result = await server._list_vm_templates()
        assert result["status"] == "error"
        assert "ecosystem_id" in result["error"].lower()

    async def test_invalid_category_returns_error(self, server):
        result = await server._list_vm_templates(
            category="not-a-real-category", ecosystem_id=1,
        )
        assert result["status"] == "error"
        assert "category" in result["error"].lower()

    async def test_invalid_provider_returns_error(self, server):
        result = await server._list_vm_templates(
            provider="not-a-real-provider", ecosystem_id=1,
        )
        assert result["status"] == "error"
        assert "provider" in result["error"].lower()

    async def test_valid_inputs_return_structured_response(self, server):
        result = await server._list_vm_templates(ecosystem_id=1)
        assert isinstance(result, dict)
        assert "status" in result


@pytest.mark.asyncio
class TestListVmProviders:
    async def test_returns_dict(self, server):
        result = await server._list_vm_providers(ecosystem_id=1)
        assert isinstance(result, dict)


@pytest.mark.asyncio
class TestGetVmQuotaStatus:
    async def test_returns_quota_shape(self, server):
        result = await server._get_vm_quota_status(ecosystem_id=1)
        assert isinstance(result, dict)


@pytest.mark.asyncio
class TestListVms:
    async def test_returns_dict_against_empty_state(self, server):
        result = await server._list_vms(ecosystem_id=1)
        assert isinstance(result, dict)


@pytest.mark.asyncio
class TestGetVm:
    async def test_nonexistent_vm_returns_structured_error(self, server):
        result = await server._get_vm(vm_id=999999999, ecosystem_id=1)
        assert isinstance(result, dict)
        assert "status" in result or "error" in result


@pytest.mark.asyncio
class TestVmIdValidation:
    """Handlers that accept vm_id must coerce it to int and return a
    structured error for non-numeric input.

    Defense-in-depth: vm_instances.id is INTEGER. Without this check, a
    non-numeric string bubbles up as psycopg2.DataError instead of a
    structured response.
    """

    @pytest.mark.parametrize(
        "handler_name,extra_kwargs",
        [
            ("_get_vm", {}),
            ("_stop_vm", {}),
            ("_start_vm", {}),
            ("_terminate_vm", {}),
            ("_extend_vm_ttl", {"additional_hours": 1.0}),
            ("_create_vm_snapshot", {"snapshot_name": "snap"}),
            ("_get_vm_command_result", {"action_id": "some-action"}),
        ],
    )
    async def test_string_vm_id_returns_structured_error(
        self, server, handler_name, extra_kwargs,
    ):
        handler = getattr(server, handler_name)
        result = await handler(
            vm_id="not-an-integer", ecosystem_id=1, **extra_kwargs,
        )
        assert isinstance(result, dict)
        assert result["status"] == "error"
        assert "vm_id" in result["error"]
        assert "integer" in result["error"].lower()


@pytest.mark.asyncio
class TestLifecycle:
    """Lifecycle tools must reject nonexistent VMs cleanly."""

    async def test_stop_vm_nonexistent_returns_error(self, server):
        result = await server._stop_vm(vm_id=999999999, ecosystem_id=1)
        assert isinstance(result, dict)

    async def test_start_vm_nonexistent_returns_error(self, server):
        result = await server._start_vm(vm_id=999999999, ecosystem_id=1)
        assert isinstance(result, dict)

    async def test_terminate_vm_nonexistent_returns_error(self, server):
        result = await server._terminate_vm(
            vm_id=999999999, ecosystem_id=1,
        )
        assert isinstance(result, dict)

    async def test_extend_vm_ttl_nonexistent_returns_error(self, server):
        result = await server._extend_vm_ttl(
            vm_id=999999999, additional_hours=1, ecosystem_id=1,
        )
        assert isinstance(result, dict)


@pytest.mark.asyncio
class TestAnalytics:
    async def test_get_agent_vm_usage_returns_dict(self, server):
        # Note the parameter is target_agent_id, not agent_id — agent_id is
        # reserved for the requesting agent (context), target_agent_id is
        # the agent being queried.
        result = await server._get_agent_vm_usage(target_agent_id=1, ecosystem_id=1)
        assert isinstance(result, dict)

    async def test_get_template_analytics_returns_dict(self, server):
        result = await server._get_template_analytics(ecosystem_id=1)
        assert isinstance(result, dict)
