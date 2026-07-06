"""Regression: the social MCP server manifest tool names must match the runtime.

The manifest (imports/.../mcp_servers/social/server.yaml) declared `add_comment`, but
the runtime implements `add_post_comment`. Agent tool grants flow from the manifest, so
`add_comment` was granted-but-unavailable for 31 agents. These tests guard against
manifest <-> runtime tool-name drift on the social server.
"""

import re
from pathlib import Path

import yaml

# tests/unit/mcp_servers/<file> -> repo root
REPO = Path(__file__).resolve().parents[3]
SERVER_PY = REPO / "modules/mcp_servers/social/server.py"
MANIFEST = REPO / "imports/packages/mcp_servers/social/server.yaml"


def _runtime_tool_names() -> set:
    src = SERVER_PY.read_text(encoding="utf-8")
    names = set(re.findall(r'name=["\']([a-z0-9_]+)["\']', src))      # @mcp_tool(name="...")
    names |= set(re.findall(r'async def ([a-z0-9_]+)\s*\(', src))     # bare @mcp_tool() -> method name
    return names


def _manifest_tool_names() -> set:
    manifest = yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))
    tools = (manifest.get("capability_metadata") or {}).get("mcp_tools") or []
    return {t["name"] for t in tools if isinstance(t, dict) and t.get("name")}


def test_social_manifest_has_no_stale_add_comment():
    names = _manifest_tool_names()
    assert "add_comment" not in names, "stale `add_comment` still declared in social manifest"
    assert "add_post_comment" in names, "social manifest missing the real `add_post_comment`"


def test_social_manifest_tools_all_exist_in_runtime():
    drifted = _manifest_tool_names() - _runtime_tool_names()
    assert not drifted, (
        f"social manifest declares tool names with no runtime implementation: {sorted(drifted)}"
    )


def _ecosystem_social_tools() -> set:
    """The hardcoded social-tool grant list injected per social-enabled ecosystem
    (modules/tools/effective_tool_policy.py). This — not the manifest — is what
    `compute_effective_tool_policy` actually grants."""
    src = (REPO / "modules/tools/effective_tool_policy.py").read_text(encoding="utf-8")
    m = re.search(r"ecosystem_social_tools\s*=\s*\[(.*?)\]", src, re.S)
    assert m, "ecosystem_social_tools list not found in effective_tool_policy.py"
    # Strip line comments so a quoted tool name inside a comment isn't counted.
    body = "\n".join(line.split("#", 1)[0] for line in m.group(1).splitlines())
    return set(re.findall(r'"([a-z0-9_]+)"', body))


def test_social_grant_list_has_no_stale_add_comment():
    tools = _ecosystem_social_tools()
    assert "add_comment" not in tools, "stale `add_comment` still in the social grant list"
    assert "add_post_comment" in tools, "social grant list missing the real `add_post_comment`"


def test_social_grant_list_tools_all_exist_in_runtime():
    """Every tool the social grant injects must exist on the runtime social server,
    or it is granted-but-unavailable (the 31-agent add_comment symptom)."""
    drifted = _ecosystem_social_tools() - _runtime_tool_names()
    assert not drifted, (
        f"effective_tool_policy social grant references tools with no runtime impl: {sorted(drifted)}"
    )
