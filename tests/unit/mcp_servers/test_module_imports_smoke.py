"""Import-time smoke test for every MCP-server tool and server module.

Background
----------
The MCP framework uses class-level decorators (``@mcp_tool(...)``) on
tool methods. Decorator keyword arguments are evaluated when Python
first executes the class body — i.e. at module import time. A typo or
bad enum reference in one of those arguments therefore raises at
import, before the test runner ever invokes the method.

PR #463 hot-fixed a real instance: ``DurationEstimate.MEDIUM`` (the
enum defines only ``INSTANT / FAST / MODERATE / SLOW / LONG``). The
faulty decorator on ``_spawn_condition_reengagement`` in
``modules/mcp_servers/admin/tools/condition_resolution_tools.py`` broke
the API container's startup chain. The existing per-tool unit tests
missed it because they instantiate the mixin via ``object.__new__()``
and never re-evaluate the class body.

What this test does
-------------------
Walks ``modules.mcp_servers`` and, for every tool module under any
``*/tools/`` subpackage and every server entrypoint (``*/server.py``
plus the sidecar-container shim ``*/mcp_server.py``), calls
``importlib.import_module``. A decorator-arg typo, a bad enum
reference, or any other class-body error surfaces as a failure on the
parametrized case for that module.

``mcp_server.py`` is the FastAPI/uvicorn entry point each MCP
sidecar container actually launches; it imports ``server.py``
transitively, so import-time errors there usually surface via the
``server.py`` case too — but exercising it directly catches any
errors that live in the sidecar-shim layer itself (e.g. a future
decorated tool defined in ``mcp_server.py`` rather than the mixin).

The cost is one full import per module — currently ~30 tool files
plus ~70 server entrypoints — which is fast enough for the unit
suite and means no regression like #463 can slip past CI without at
least one red test.
"""

from __future__ import annotations

import importlib
import pkgutil

import pytest


def _is_target_module(module_name: str) -> bool:
    """True for any ``*/tools/...`` module or any server entrypoint.

    Server entrypoints are both ``*/server.py`` (the mixin-composing
    application class) and ``*/mcp_server.py`` (the FastAPI/uvicorn
    shim each sidecar container actually launches).
    """
    # ``"tools" in module_name`` matches both the ``tools`` subpackage
    # itself (``...admin.tools``) and every file under it
    # (``...admin.tools.condition_resolution_tools``). Every file with
    # ``tool(s)`` in its filename currently lives inside a ``tools/``
    # directory, so the substring check is unambiguous in practice.
    return (
        "tools" in module_name
        or module_name.endswith(".server")
        or module_name.endswith(".mcp_server")
    )


def _enumerate_target_modules() -> list[str]:
    import modules.mcp_servers as pkg

    return sorted(
        info.name
        for info in pkgutil.walk_packages(
            pkg.__path__,
            prefix=f"{pkg.__name__}.",
        )
        if _is_target_module(info.name)
    )


_TARGET_MODULES = _enumerate_target_modules()


def test_enumeration_found_modules() -> None:
    """Guardrail: discovery must yield non-trivial coverage.

    Without this check a refactor that moves all the tool modules would
    silently parametrize zero cases and the suite would pass green.
    """
    assert _TARGET_MODULES, (
        "No tool or server modules discovered under modules.mcp_servers. "
        "Either the package layout changed (and this test needs updating) "
        "or modules/mcp_servers/__init__.py itself failed to import."
    )


@pytest.mark.parametrize("module_name", _TARGET_MODULES)
def test_module_imports_cleanly(module_name: str) -> None:
    """Import each MCP tool/server module; decorator-arg errors surface here.

    A failure means the module's class body — typically a ``@mcp_tool(...)``
    decorator — raised at import. The traceback points at the bad enum
    member or typo'd argument.
    """
    importlib.import_module(module_name)
