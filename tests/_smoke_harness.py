"""Shared helpers for the agential smoke suites (``tests/smoke_test_*.py``).

These suites run against the live stack as the local Claude Code external
agent (``python tests/smoke_test_X.py`` inside the API container). Every
suite needs the same two pieces of plumbing:

1. ``parse_mcp_result`` — unwrap tool results that come back wrapped in
   MCP content-block format.
2. ``bootstrap_platform_client`` / ``get_claude_code_token`` — authenticate
   as the local Claude Code agent and build a ``ClaudeCodePlatformClient``.

Platform imports are deferred inside the functions (matching the smoke
files' own style) so this module imports cleanly outside the container.
"""

from __future__ import annotations

import json
from typing import Any


def parse_mcp_result(result_data: Any, *, text_fallback: bool = False) -> Any:
    """Parse an MCP tool result which may be wrapped in content format.

    MCP results can come in the format::

        {
            "success": true,
            "content": [{"type": "text", "text": "{...json...}"}]
        }

    This extracts and parses the inner JSON. Anything that isn't in that
    shape is returned unchanged.

    Args:
        text_fallback: What to return when the inner text isn't valid
            JSON — ``False`` (default) returns the original wrapper dict;
            ``True`` returns the raw inner text string (the behaviour
            the tool-integration suite relies on).
    """
    if not isinstance(result_data, dict):
        return result_data

    if "content" in result_data and isinstance(result_data["content"], list):
        for item in result_data["content"]:
            if isinstance(item, dict) and item.get("type") == "text" and "text" in item:
                try:
                    return json.loads(item["text"])
                except json.JSONDecodeError:
                    return item["text"] if text_fallback else result_data

    return result_data


def get_claude_code_token() -> str:
    """Return the access token for the local Claude Code external agent."""
    from modules.services.local_agent_registration_service import (
        AgentType,
        get_local_agent_token,
    )

    return get_local_agent_token(agent_type=AgentType.CLAUDE_CODE)


def bootstrap_platform_client(
    *,
    token: str | None = None,
    timeout: float | None = None,
    announce: bool = False,
):
    """Build a ``ClaudeCodePlatformClient`` authenticated as the local agent.

    Args:
        token: Pre-fetched access token. When ``None`` the token is fetched
            via :func:`get_claude_code_token`.
        timeout: Optional client timeout in seconds. When ``None`` the
            client's own default applies.
        announce: Print the standard smoke-test auth progress lines
            (token prefix + "Client initialized").

    Returns:
        A ready-to-use ``ClaudeCodePlatformClient``. Callers own its
        lifecycle (``await client.close()``).
    """
    from modules.providers.external_agents.runtimes.claude_code.platform_client import (
        ClaudeCodePlatformClient,
    )

    if announce:
        print("1. Authenticating as Claude Code external agent...")
    if token is None:
        token = get_claude_code_token()
    if announce:
        print(f"   Token obtained: {token[:20]}...")

    kwargs: dict[str, Any] = {"access_token": token}
    if timeout is not None:
        kwargs["timeout"] = timeout
    client = ClaudeCodePlatformClient(**kwargs)

    if announce:
        print("   Client initialized")
    return client
