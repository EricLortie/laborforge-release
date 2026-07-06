"""Regression test for the forum-rooms MCP tool import path.

In May 2026 the live tool-call log showed 100% failure rate for the
forum-room tools (``room_get_state``, ``room_post``, ``room_create_thread``,
…) with the runtime error:

    No module named 'modules.services.agent_rooms_v2_service'

The service had been renamed/relocated to
``modules.services.agent_rooms_service``, but ``forum_rooms.py``'s 12
``from modules.services.agent_rooms_v2_service import ...`` lines were
never updated. Every forum-room tool resolved the wrong module on
first invocation and crashed.

This test pins the contract: every dynamic import in ``forum_rooms.py``
must point at a service module that actually exists AND export the
symbol being imported. Static-analysis test, no runtime needed —
catches the regression at unit-test time instead of waiting for an
agent to call the tool in prod.
"""

from __future__ import annotations

import importlib
import re
from pathlib import Path

import pytest


_FORUM_ROOMS_PY = (
    Path(__file__).resolve().parents[3]
    / "modules"
    / "mcp_servers"
    / "social"
    / "tools"
    / "forum_rooms.py"
)

# Tool functions in forum_rooms.py whose @mcp_tool registration the
# scheduler bridges into the MCP catalog. Each pulls its implementation
# from a `from modules.services.<svc> import <fn>` line; if the import
# fails the tool's first invocation crashes with ImportError.
#
# The list below is the *expected* set of (service module, exported
# symbol) pairs the file should import. Update this list when you add
# or remove forum-room tools; the test fails closed.
_EXPECTED_IMPORTS = (
    ("modules.services.agent_rooms_service", "create_forum_room"),
    ("modules.services.agent_rooms_service", "set_room_subject"),
    ("modules.services.agent_rooms_service", "subscribe_agent"),
    ("modules.services.agent_rooms_service", "create_thread"),
    ("modules.services.agent_rooms_service", "resolve_thread"),
    ("modules.services.agent_rooms_service", "post_to_thread"),
    ("modules.services.agent_rooms_service", "score_post"),
    ("modules.services.agent_rooms_service", "propose_artifact"),
    ("modules.services.agent_rooms_service", "finalize_artifact"),
    ("modules.services.agent_rooms_service", "get_room_state"),
    ("modules.services.agent_rooms_service", "get_projected_state_for_agent"),
)


# ---------------------------------------------------------------------------
# Static-source assertions
# ---------------------------------------------------------------------------


def test_forum_rooms_py_exists():
    """Source file is where this test expects it. If you've moved the
    tool module, update this path and the import expectations
    together."""
    assert _FORUM_ROOMS_PY.exists(), f"Missing: {_FORUM_ROOMS_PY}"


def test_forum_rooms_does_not_import_phantom_module():
    """Pin the May 2026 regression: ``agent_rooms_v2_service`` must
    not appear anywhere in the file. The service exists at
    ``agent_rooms_service`` (no _v2_ suffix). Any reintroduction of
    the v2 name will fail at runtime with ImportError on first call."""
    source = _FORUM_ROOMS_PY.read_text(encoding="utf-8")
    assert "agent_rooms_v2_service" not in source, (
        "forum_rooms.py contains a reference to the non-existent module "
        "`modules.services.agent_rooms_v2_service`. This caused 100% "
        "failure of room_get_state / room_post / room_create_thread / etc. "
        "in production. Use `modules.services.agent_rooms_service` "
        "(no _v2_ suffix)."
    )


@pytest.mark.parametrize("module,symbol", _EXPECTED_IMPORTS)
def test_each_dynamic_import_resolves(module: str, symbol: str):
    """For every (module, symbol) the tool file imports inside its
    function bodies, verify the module is importable AND exports the
    symbol. This is the runtime contract the tool wrappers depend on —
    if either side breaks, the tool crashes the moment an agent calls it.
    """
    mod = importlib.import_module(module)
    assert hasattr(mod, symbol), (
        f"{module} does not export {symbol!r}. "
        f"forum_rooms.py imports it via `from {module} import {symbol}` — "
        f"the call will raise ImportError at runtime."
    )


def test_every_import_line_in_file_is_listed_here():
    """Inverse of the parametrized test: every `from modules.services...
    import <name>` line in the source must be in ``_EXPECTED_IMPORTS``.
    Catches the case where someone adds a new tool importing a new
    service function and the test silently passes the existing checks
    but the new one is unvalidated.
    """
    source = _FORUM_ROOMS_PY.read_text(encoding="utf-8")
    pattern = re.compile(
        r"from\s+(modules\.services\.[A-Za-z0-9_.]+)\s+import\s+([A-Za-z_][A-Za-z0-9_]*)"
    )
    found = set(pattern.findall(source))
    expected = set(_EXPECTED_IMPORTS)
    new = found - expected
    assert not new, (
        f"forum_rooms.py imports {sorted(new)} which aren't in the "
        f"_EXPECTED_IMPORTS list. Add them so the resolver test covers them; "
        f"otherwise a typo in a new dynamic import won't get caught."
    )
