from types import SimpleNamespace
from unittest.mock import MagicMock

from modules.providers.external_agents.tool_gateway import (
    ExternalToolGateway,
    _infer_tool_category,
)
from modules.providers.external_agents.types import AgentCapability, InteractionMode


def _access(tool_policy):
    return SimpleNamespace(
        interaction_mode=InteractionMode.MCP_DIRECT.value,
        allowed_mcp_servers=["search"],
        tool_policy=tool_policy,
        has_capability=lambda capability: capability == AgentCapability.MCP_TOOLS.value,
        has_category_access=lambda category: category == "read",
    )


def test_check_tool_permission_respects_tool_denylist():
    gateway = ExternalToolGateway(MagicMock())

    allowed, error = gateway.check_tool_permission(
        _access({"mode": "denylist", "allowed_tools": [], "denied_tools": ["search_public_web"]}),
        "search_public_web",
        server_name="search",
        server_definition_name="search",
        capabilities=[],
    )

    assert allowed is False
    assert "explicitly denied" in error


def test_check_tool_permission_respects_tool_allowlist():
    gateway = ExternalToolGateway(MagicMock())

    allowed, error = gateway.check_tool_permission(
        _access({"mode": "allowlist", "allowed_tools": ["search_public_web"], "denied_tools": []}),
        "search_public_web",
        server_name="search",
        server_definition_name="search",
        capabilities=[],
    )

    assert allowed is True
    assert error is None


# ─── Tool category inference ──────────────────────────────────────────────────


def test_action_verbs_resolve_to_write():
    """Action tools whose verb isn't a classic CRUD word must be gated as
    writes, not under-gated to read/admin.

    Before the fix these fell through the name-prefix allowlist:
    - escalate_issue / request_approval defaulted to "read" (a read-only agent
      could escalate or request approval), and
    - report_error inherited the admin server's "admin" fallback (too strict —
      any agent should be able to report an error it hit).
    """
    assert _infer_tool_category("escalate_issue", "org-structure", []) == "write"
    assert _infer_tool_category("request_approval", "human-interaction", []) == "write"
    # report_error lives on the admin server, but the verb must win over the
    # server-type fallback so it resolves to "write" (loosens admin -> write).
    assert _infer_tool_category("report_error", "admin", []) == "write"


def test_read_only_annotation_overrides_name_prefix():
    """A declared read_only=True annotation wins over the tool name.

    Even when the name looks like a write verb, an explicit readOnlyHint keeps
    the tool classified as "read" — the annotation is authoritative.
    """
    read_only = {"readOnlyHint": True}
    # Name says "create" (a write verb) but the tool declares read-only.
    assert _infer_tool_category("create_widget", "content", [], read_only) == "read"
    # Real-world case: resolve_template starts with the newly-added write verb
    # "resolve_" but is decorated read_only=True, so it must stay "read".
    assert (
        _infer_tool_category("resolve_template", "entity-management", [], read_only)
        == "read"
    )
    # Sanity: without the annotation, that same name is treated as a write.
    assert _infer_tool_category("resolve_template", "entity-management", []) == "write"


def test_destructive_annotation_resolves_to_write_regardless_of_name():
    """A declared destructive=True annotation wins over a read-looking name."""
    destructive = {"destructiveHint": True}
    # Name says "get" (a read verb) but the tool declares it destructive.
    assert _infer_tool_category("get_record", "content", [], destructive) == "write"


def test_admin_security_patterns_win_over_annotations():
    """Annotations are hints from a possibly-untrusted server and must not be
    able to downgrade a known platform-control tool to read."""
    read_only = {"readOnlyHint": True}
    assert (
        _infer_tool_category("platform_recovery_execute", "platform-debug", [], read_only)
        == "admin"
    )
