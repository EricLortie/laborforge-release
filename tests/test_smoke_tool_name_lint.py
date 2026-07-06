"""Lint: every hardcoded tool name in smoke tests must exist in the MCP registry.

The smoke tests reference dozens of tool names as plain strings:
``await _call(client, "search_content", ...)``. When the platform renames
or deletes a tool, the smoke test silently flips to "tool not found"
errors at runtime — adding noise to every CI run and obscuring real
regressions.

This lint test scans the smoke-test files at collection time, extracts
every tool-name literal, and asserts each one exists as an enabled row
in ``mcp_discovered_tools``. Catches:

  - Hallucinated tool names that never existed
  - Tools that have been deleted from the registry
  - Tool renames that didn't update the consumer

Tools that exist but aren't in the calling agent's scope are NOT
caught here — that's a runtime concern surfaced via
``categorized_exclusions``. This lint is purely "does the name exist?"

Run:
    docker exec laborforge-dev-api-1 pytest tests/test_smoke_tool_name_lint.py -v
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest


# Smoke test files we scan. Each file gets one combined lint check; any
# orphan in any file fails the test loud.
_SMOKE_TEST_FILES = [
    "tests/smoke_test_tool_integration.py",
    "tests/smoke_test_projects.py",
    "tests/smoke_test_mcp_contract.py",
]

# Patterns that match how smoke tests reference tool names. The first
# group is always the tool name. We're conservative: only a small set
# of unambiguous call sites count, so we don't flag arbitrary strings
# that happen to look like tool names.
_TOOL_REF_PATTERNS = [
    # _call(client, "tool_name", ...)
    re.compile(r'_call\s*\(\s*\w+\s*,\s*["\']([a-z][a-z0-9_]+)["\']', re.MULTILINE),
    # _call_once(client, "tool_name", ...)
    re.compile(r'_call_once\s*\(\s*\w+\s*,\s*["\']([a-z][a-z0-9_]+)["\']', re.MULTILINE),
    # client.execute_tool("tool_name", ...)
    re.compile(r'\.execute_tool\s*\(\s*["\']([a-z][a-z0-9_]+)["\']', re.MULTILINE),
    # ("tool_name", {<non-empty>})  — the read-test list pattern uses
    # tuples of (name, params). Require the params dict to be non-empty
    # (at least one character before `}`) so we don't false-positive on
    # `dict.get("key", {})`-style defaults that happen to share the
    # outer (string, dict) shape.
    re.compile(r'\(\s*["\']([a-z][a-z0-9_]+)["\']\s*,\s*\{[^}]', re.MULTILINE),
]

# Names that are not actually tool calls but match the patterns above.
# Add to this list (with a comment explaining why) when a false
# positive shows up.
_KNOWN_NON_TOOL_NAMES = {
    # smoke test internal helpers / status keys (NOT tools)
    # Note: health_quick was previously listed here as a "sentinel" but
    # it IS a real MCP tool on diagnostics-mcp-server — let the lint
    # validate it against the registry instead of false-shielding.
    "ok",
    "memory_id",
    "id",
    "memory",
    "tools",
    "memories",
    "items",
    "content",
    "agents",
    "messages",
    "results",
    "rooms",
    "ecosystems",
    "workflows",
    "templates",
    "jobs",
    "servers",
    "conversations",
    "notices",
    "members",
    "categories",
    "events",
    "count",
    "total",
    "total_count",
    "status",
    "success",
    # subprocess / python invocation strings sometimes look like tool names
    "python",
    "bash",
}


def _project_root() -> Path:
    """Find /app or the repo root depending on where pytest runs."""
    here = Path(__file__).resolve()
    for parent in [here.parent, *here.parents]:
        if (parent / "modules").is_dir() and (parent / "tests").is_dir():
            return parent
    raise RuntimeError("Could not locate project root from " + str(here))


def _scan_referenced_tool_names() -> dict[str, set[str]]:
    """Return ``{filename: set(tool_names)}`` from the smoke test files.

    Resilient to test files not existing (some are optional).
    """
    root = _project_root()
    out: dict[str, set[str]] = {}
    for rel in _SMOKE_TEST_FILES:
        path = root / rel
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        names: set[str] = set()
        for pat in _TOOL_REF_PATTERNS:
            for match in pat.finditer(text):
                name = match.group(1)
                if name and name not in _KNOWN_NON_TOOL_NAMES:
                    names.add(name)
        out[rel] = names
    return out


def _registry_tool_names() -> set[str]:
    """All enabled tool names from ``mcp_discovered_tools``.

    Defers DB import so the test module can still be collected when
    the DB layer isn't initialised.
    """
    from modules.database import SessionLocal
    from modules.models import MCPDiscoveredTool

    db = SessionLocal()
    try:
        rows = (
            db.query(MCPDiscoveredTool.tool_name)
            .filter(MCPDiscoveredTool.enabled.is_(True))
            .all()
        )
        return {r[0] for r in rows if r[0]}
    finally:
        db.close()


@pytest.mark.smoke
def test_every_referenced_tool_name_exists_in_registry() -> None:
    """Hard-fail when smoke tests reference tools that don't exist.

    This catches registry drift before runtime — when a tool is renamed
    or deleted, the smoke test references go stale instantly.
    Hallucinated names from older models that never existed also surface
    here.

    To bypass for a specific intentional-but-unregistered name, add it
    to ``_KNOWN_NON_TOOL_NAMES`` with a comment.
    """
    registry = _registry_tool_names()
    if not registry:
        pytest.skip("MCP tool registry is empty — DB not seeded yet")

    references = _scan_referenced_tool_names()
    if not references:
        pytest.skip("No smoke test files scanned — fixtures not present")

    orphans_by_file: dict[str, list[str]] = {}
    for rel, names in references.items():
        missing = sorted(n for n in names if n not in registry)
        if missing:
            orphans_by_file[rel] = missing

    if orphans_by_file:
        lines = ["Smoke tests reference tool names that don't exist in mcp_discovered_tools:"]
        for rel, names in sorted(orphans_by_file.items()):
            lines.append(f"  {rel}:")
            for name in names:
                lines.append(f"    - {name}")
        lines.append("")
        lines.append(
            "If a tool was renamed, update the smoke test reference to the new name. "
            "If a smoke test legitimately references a non-tool literal that matches "
            "the regex (e.g. a status key), add it to _KNOWN_NON_TOOL_NAMES."
        )
        pytest.fail("\n".join(lines))
