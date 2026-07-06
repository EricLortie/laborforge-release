"""Unit tests for first-party import graph in codebase_analysis."""

from __future__ import annotations

from scripts.maintenance.codebase_analysis import (
    _build_import_graph,
    _is_first_party_module,
    _indexed_modules,
)


def test_is_first_party_module_exact_and_prefix() -> None:
    indexed = {"modules.api.content", "runtime.bootstrap", "scripts.maintenance.foo"}
    assert _is_first_party_module("modules.api.content", indexed)
    assert _is_first_party_module("modules.api", indexed)
    assert _is_first_party_module("modules", indexed)
    assert not _is_first_party_module("fastapi", indexed)
    assert not _is_first_party_module("modules.api.cont", indexed)


def test_build_import_graph_first_party_only() -> None:
    symbol_index = {
        "files": [
            {
                "file": "modules/a.py",
                "classes": [],
                "functions": [],
                "imports": [
                    {"module": "modules.b", "names": ["x"], "line": 1, "is_relative": False},
                    {"module": "json", "names": [], "line": 2, "is_relative": False},
                    {"module": "httpx", "names": ["AsyncClient"], "line": 3, "is_relative": False},
                ],
            },
            {
                "file": "modules/b.py",
                "classes": [],
                "functions": [],
                "imports": [],
            },
        ]
    }
    indexed = _indexed_modules(symbol_index)
    assert indexed == {"modules.a", "modules.b"}

    deps, rev = _build_import_graph(symbol_index)
    assert "modules.a" in deps
    targets = [d.target for d in deps["modules.a"]]
    assert "modules.b" in targets
    assert "json" not in targets
    assert "httpx" not in targets
    assert rev.get("modules.b") == {"modules.a"}
