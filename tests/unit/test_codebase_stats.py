"""Unit tests for scripts/maintenance/codebase_stats.py.

Hermetic: the generator is loaded by path (no package assumptions), and the
build() smoke test runs against a tiny temp fixture with scc disabled (the
fallback line counter), so these tests need neither scc, git, nor the app stack.
"""
import importlib.util
import json
import pathlib

import pytest

_HERE = pathlib.Path(__file__).resolve()
_ROOT = _HERE.parents[2]
_MOD = _ROOT / "scripts" / "maintenance" / "codebase_stats.py"
_SCHEMA = str(_ROOT / "schemas" / "codebase_stats.schema.json")

_spec = importlib.util.spec_from_file_location("codebase_stats", _MOD)
cs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cs)


def test_category_buckets():
    assert cs.category("Python") == "code"
    assert cs.category("Go") == "code"
    assert cs.category("Markdown") == "docs"
    assert cs.category("YAML") == "config"
    assert cs.category("CSS") == "markup"


@pytest.mark.parametrize("rel,expected", [
    ("modules/app.py", False),
    ("modules/api/public/status.py", False),
    ("tests/test_app.py", True),
    ("modules/x/tests/helpers.py", True),
    ("cli/internal/foo_test.go", True),
    ("frontend/src/a.test.ts", True),
    ("frontend/src/a.spec.tsx", True),
    ("modules/conftest.py", True),
])
def test_is_test_classification(rel, expected):
    assert cs.is_test(rel) is expected


def test_estimate_is_monotonic_and_documented():
    small = cs.estimate_traditional(100_000)
    large = cs.estimate_traditional(1_000_000)
    assert small["personYearsLow"] <= small["personYearsHigh"]
    assert large["personYearsHigh"] > small["personYearsHigh"]
    assert large["usdHigh"] > small["usdHigh"]
    # methodology must be surfaced as content (decision E), not a token
    assert isinstance(small["methodology"], str) and len(small["methodology"]) > 80


def test_validate_accepts_good_and_rejects_bad():
    good = {
        "_meta": {"schemaVersion": 1},
        "scale": {"firstPartyCodeLines": 10, "sourceLines": 8, "testLines": 2,
                  "byLanguage": [{"lang": "Python", "code": 8}]},
        "structure": {}, "dependencies": {}, "provenance": {}, "tradEquivalent": {},
    }
    assert cs.validate(good, _SCHEMA) == []
    assert cs.validate({"scale": {}}, _SCHEMA) != []  # missing required top-level keys


def test_count_dependencies(tmp_path):
    (tmp_path / "poetry.lock").write_text("[[package]]\nname = 'a'\n\n[[package]]\nname = 'b'\n")
    (tmp_path / "frontend").mkdir()
    (tmp_path / "frontend" / "package.json").write_text(
        json.dumps({"dependencies": {"a": "1", "b": "2"}, "devDependencies": {"c": "3"}}))
    (tmp_path / "cli").mkdir()
    (tmp_path / "cli" / "go.mod").write_text("module x\n\nrequire (\n\tgithub.com/a/b v1.2.3\n)\n")
    deps = cs.count_dependencies(str(tmp_path))
    assert deps["python"] == 2
    assert deps["js"] == 3
    assert deps["go"] == 1


def test_build_smoke_fallback(tmp_path):
    (tmp_path / "modules").mkdir()
    (tmp_path / "modules" / "app.py").write_text("def f():\n    return 1\n\n\nx = 2\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_app.py").write_text("def test_f():\n    assert True\n")
    payload = cs.build(str(tmp_path), scc=None)  # force the no-scc fallback path
    s = payload["scale"]
    assert s["firstPartyCodeLines"] > 0
    assert s["sourceLines"] > 0
    assert s["testLines"] > 0
    assert any(lang["lang"] == "Python" for lang in s["byLanguage"])
    assert payload["_meta"]["schemaVersion"] == cs.SCHEMA_VERSION
    assert cs.validate(payload, _SCHEMA) == []
