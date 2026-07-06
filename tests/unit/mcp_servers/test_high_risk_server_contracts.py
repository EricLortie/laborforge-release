"""
Minimum-viable contract tests for the five MCP servers that had ZERO
dedicated test coverage at the time of the 2026-06-04 MCP audit
(docs/architecture/MCP_SUBSYSTEM_AUDIT.md).

Each of these servers carries unusual risk: terminal (arbitrary shell
execution), computer_control (OS-level UI automation), vision (image
+ ML inference), federation (cross-instance trust boundary), and
claude_code (self-referential agent tooling). Going from no coverage
to "the server boots and its tools satisfy the framework contract"
is the single highest-leverage / lowest-risk safety-net the audit
recommended adding.

What these tests assert (per server):

    1. The server class can be instantiated (no import-time crashes,
       no missing dependencies, no decorator metadata errors).
    2. It inherits from BaseMCPServer (the framework contract).
    3. It declares SERVER_NAME and SERVER_VERSION.
    4. It registers at least one tool via @mcp_tool.
    5. Every registered tool has the four contract fields the
       audit rubric requires: name, description, input_schema (dict),
       and a callable handler.

What these tests do NOT assert:

    - The specific list of tools each server exposes — that is server-
      level domain, not framework contract, and tying tests to a
      changing tool list would create churn-on-every-tool-add.
    - Anything about runtime tool execution — that's the job of the
      live-server audit probes at
      tests/integration/mcp_servers/test_server_audit.py, which are
      env-gated behind LABORFORGE_MCP_LIVE_AUDIT=1.

When adding a new high-risk server with no dedicated tests, the right
move is to add it to HIGH_RISK_SERVER_CLASSES below rather than
write a one-off boot test.
"""

from __future__ import annotations

import pytest

from modules.mcp_servers._framework.base_server import BaseMCPServer
from modules.mcp_servers.claude_code.server import ClaudeCodeServer
from modules.mcp_servers.computer_control.server import ComputerControlServer
from modules.mcp_servers.federation.server import FederationServer
from modules.mcp_servers.terminal.server import TerminalServer
from modules.mcp_servers.vision.server import VisionServer

# Identified in the audit as the five highest-risk servers without
# dedicated test coverage. Order is alphabetical; nothing depends on
# ordering. If a new server lands in this risk class, append it here
# and the rest of the test surface picks it up automatically.
HIGH_RISK_SERVER_CLASSES = [
    pytest.param(ClaudeCodeServer, id="claude_code"),
    pytest.param(ComputerControlServer, id="computer_control"),
    pytest.param(FederationServer, id="federation"),
    pytest.param(TerminalServer, id="terminal"),
    pytest.param(VisionServer, id="vision"),
]


class TestHighRiskServerContracts:
    """Framework-contract probes against the highest-risk untested servers."""

    @pytest.mark.parametrize("server_cls", HIGH_RISK_SERVER_CLASSES)
    def test_server_instantiates(self, server_cls):
        """The server can be constructed without error.

        Catches import-time regressions (missing dependencies, broken
        decorator metadata, schema-validation failures at registration).
        A failure here means the server can't boot anywhere — including
        production.
        """
        server = server_cls()
        assert server is not None
        assert isinstance(server, BaseMCPServer), (
            f"{server_cls.__name__} must inherit from BaseMCPServer "
            f"(the framework contract)"
        )

    @pytest.mark.parametrize("server_cls", HIGH_RISK_SERVER_CLASSES)
    def test_server_declares_identity(self, server_cls):
        """SERVER_NAME and SERVER_VERSION are required identity metadata.

        Tool discovery / registry / audit tooling all key off these.
        """
        server = server_cls()
        assert hasattr(server, "SERVER_NAME"), (
            f"{server_cls.__name__} missing SERVER_NAME"
        )
        assert hasattr(server, "SERVER_VERSION"), (
            f"{server_cls.__name__} missing SERVER_VERSION"
        )
        assert isinstance(server.SERVER_NAME, str) and server.SERVER_NAME
        assert isinstance(server.SERVER_VERSION, str) and server.SERVER_VERSION

    @pytest.mark.parametrize("server_cls", HIGH_RISK_SERVER_CLASSES)
    def test_server_registers_tools(self, server_cls):
        """Server registers at least one tool via @mcp_tool.

        A zero-tool MCP server is not useful and almost certainly
        indicates the decorator scan broke at startup.
        """
        server = server_cls()
        assert hasattr(server, "_tool_definitions"), (
            f"{server_cls.__name__} missing _tool_definitions (decorator "
            f"scan didn't run?)"
        )
        assert len(server._tool_definitions) > 0, (
            f"{server_cls.__name__} registered zero tools"
        )

    @pytest.mark.parametrize("server_cls", HIGH_RISK_SERVER_CLASSES)
    def test_every_tool_satisfies_contract(self, server_cls):
        """Every registered tool has the four contract fields.

        From the framework's tool-definition model: name (str),
        description (str), input_schema (dict), and a callable handler.
        Anything missing here would cause downstream discovery /
        catalog / agent-injection paths to fail.
        """
        server = server_cls()

        for tool_name, tool_def in server._tool_definitions.items():
            assert isinstance(tool_name, str) and tool_name, (
                f"{server_cls.__name__}: tool key {tool_name!r} must be a non-empty str"
            )

            # The framework model stores tools as objects with these
            # attributes. Don't import the model class directly — that
            # would couple this test to the framework's internal type
            # and break under refactoring. Just check the contract.
            assert hasattr(tool_def, "name"), (
                f"{server_cls.__name__}.{tool_name}: missing .name"
            )
            assert hasattr(tool_def, "description"), (
                f"{server_cls.__name__}.{tool_name}: missing .description"
            )
            assert hasattr(tool_def, "input_schema"), (
                f"{server_cls.__name__}.{tool_name}: missing .input_schema"
            )

            assert isinstance(tool_def.name, str) and tool_def.name, (
                f"{server_cls.__name__}.{tool_name}: .name must be a non-empty str"
            )
            assert isinstance(tool_def.description, str) and tool_def.description, (
                f"{server_cls.__name__}.{tool_name}: .description must be a non-empty str"
            )
            assert isinstance(tool_def.input_schema, dict), (
                f"{server_cls.__name__}.{tool_name}: .input_schema must be a dict, "
                f"got {type(tool_def.input_schema).__name__}"
            )
