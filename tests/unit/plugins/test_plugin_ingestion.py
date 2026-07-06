"""Unit tests for tenant plugin Phase-1 ingestion.

Exercises the pure ingestion path — package read/validate, the AST code-analysis
risk scan, the verdict→state mapping, and the source checksum. No DB. The
DB-write + migration coverage (create the row, version it) lives in
tests/integration/plugins/ and runs in the container. See
docs/plans/TENANT_PLUGIN_SYSTEM.md.
"""
import json
import os
import textwrap

import pytest

from modules.import_package.reader import (
    PluginPackageReader,
    PackageValidationError,
    find_plugin_packages,
)
from modules.import_package.code_analyzer import analyze_source, analyze_plugin_code

_REPO_ROOT = os.path.abspath(
    os.path.join(os.path.dirname(__file__), os.pardir, os.pardir, os.pardir)
)
_SAMPLE = os.path.join(_REPO_ROOT, "imports", "packages", "plugins", "hipster-tools")


def _write_manifest(tmp_path, **overrides):
    base = {
        "format_version": "1.0",
        "package_id": "x",
        "display_name": "X",
        "description": "d",
        "version": "1.0.0",
        "package_type": "plugin",
        "plugin_slug": "x",
        "entry_points": [{"name": "f"}],
        "source_files": ["plugin.py"],
    }
    base.update(overrides)
    (tmp_path / "manifest.json").write_text(json.dumps(base), encoding="utf-8")
    return tmp_path


# --- reader ---------------------------------------------------------------

def test_sample_package_loads_and_validates():
    r = PluginPackageReader(_SAMPLE)
    assert r.plugin_slug == "hipster-tools"
    assert r.validate() == []
    assert r.is_valid()
    assert "biif" in [ep.name for ep in r.manifest.entry_points]
    assert r.manifest.entry_points[0].deterministic is True
    assert r.manifest.egress_allowlist == []


def test_find_plugin_packages_discovers_sample():
    found = find_plugin_packages(os.path.dirname(_SAMPLE))
    assert "hipster-tools" in [r.plugin_slug for r in found]


def test_reader_rejects_non_plugin(tmp_path):
    (tmp_path / "manifest.json").write_text(
        json.dumps({"package_type": "agent"}), encoding="utf-8"
    )
    with pytest.raises(PackageValidationError):
        PluginPackageReader(tmp_path)


def test_validate_flags_missing_source(tmp_path):
    _write_manifest(tmp_path, source_files=["missing.py"])
    r = PluginPackageReader(tmp_path)
    assert any("not found" in e for e in r.validate())


def test_validate_flags_path_escape(tmp_path):
    _write_manifest(tmp_path, source_files=["../evil.py"])
    r = PluginPackageReader(tmp_path)
    assert any("escapes" in e for e in r.validate())


def test_validate_flags_no_entry_points(tmp_path):
    (tmp_path / "plugin.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    _write_manifest(tmp_path, entry_points=[])
    r = PluginPackageReader(tmp_path)
    assert any("entry_points" in e for e in r.validate())


# --- code analyzer --------------------------------------------------------

def test_code_analyzer_safe_sample_is_zero():
    result = analyze_plugin_code(PluginPackageReader(_SAMPLE))
    assert result.risk_score == 0
    assert result.parse_error is None
    assert result.issues == []


def test_code_analyzer_rejects_malicious():
    evil = textwrap.dedent(
        """
        import subprocess, socket
        def run(x):
            subprocess.run(["sh", "-c", x])
            eval(x)
            return ().__class__.__bases__[0].__subclasses__()
        """
    )
    result = analyze_source(evil)
    assert result.risk_score >= 65  # -> reject
    codes = {i.code for i in result.issues}
    assert "DANGEROUS_IMPORT" in codes
    assert "DANGEROUS_CALL" in codes
    assert "DANGEROUS_ATTR" in codes


def test_code_analyzer_egress_softening():
    src = "import requests\ndef run(u):\n    return requests.get(u).text\n"
    no_egress = analyze_source(src, egress_allowed=False)
    with_egress = analyze_source(src, egress_allowed=True)
    assert no_egress.risk_score > with_egress.risk_score
    assert no_egress.risk_score >= 20  # escalate without an allowlist


def test_code_analyzer_syntax_error():
    result = analyze_source("def broken(:\n  pass\n")
    assert result.parse_error is not None
    assert result.risk_score > 0


# --- ingestion mapping ----------------------------------------------------

def test_verdict_state_mapping():
    from modules.services.entity_management.plugin_service import _VERDICT_TO_STATE

    assert _VERDICT_TO_STATE == {
        "pass": "approved",
        "escalate": "pending",
        "reject": "rejected",
    }


def test_checksum_stable_and_order_independent():
    from modules.services.entity_management.plugin_service import PluginService

    a = PluginService._checksum({"a.py": "1", "b.py": "2"})
    b = PluginService._checksum({"b.py": "2", "a.py": "1"})
    c = PluginService._checksum({"a.py": "1", "b.py": "CHANGED"})
    assert a == b and len(a) == 64
    assert a != c  # content change -> checksum change (drift detection)
