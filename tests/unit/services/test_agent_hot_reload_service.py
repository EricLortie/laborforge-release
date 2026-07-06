"""Unit tests for the agent hot-reload service.

Focused on the parts that can run without a DB session: package location and
the manifest-vs-agent ecosystem match guard. The full reload path
(`reload_agent_from_yaml`) is covered by integration tests; the locator
catches the bulk of the failure modes statically.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from modules.services.agent_hot_reload_service import (
    DEFAULT_PACKAGES_ROOT,
    HOT_RELOAD_DIFF_FIELDS,
    _normalize_for_diff,
    locate_agent_package,
)


def _write_manifest(
    dir_path: Path,
    *,
    agent_slug: str,
    target_ecosystem: str | None,
    package_type: str = "agent",
) -> None:
    """Write a minimal valid agent-package manifest.json for tests."""
    dir_path.mkdir(parents=True, exist_ok=True)
    manifest = {
        "format_version": "1.0",
        "package_id": agent_slug,
        "display_name": f"Test {agent_slug}",
        "description": "Test package fixture",
        "version": "0.0.1",
        "package_type": package_type,
        "agent_slug": agent_slug,
        "agent_name": agent_slug.title(),
        "target_ecosystem": target_ecosystem,
    }
    (dir_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_locate_returns_path_when_manifest_matches_ecosystem(tmp_path):
    pkg_dir = tmp_path / "test-agent"
    _write_manifest(pkg_dir, agent_slug="test-agent", target_ecosystem="public")

    located = locate_agent_package("test-agent", "public", packages_root=tmp_path)

    assert located == pkg_dir


def test_locate_returns_none_when_ecosystem_mismatches(tmp_path):
    pkg_dir = tmp_path / "test-agent"
    _write_manifest(pkg_dir, agent_slug="test-agent", target_ecosystem="public")

    located = locate_agent_package("test-agent", "different-eco", packages_root=tmp_path)

    assert located is None


def test_locate_returns_none_when_package_missing(tmp_path):
    located = locate_agent_package("nonexistent", "public", packages_root=tmp_path)
    assert located is None


def test_locate_returns_none_when_manifest_missing(tmp_path):
    pkg_dir = tmp_path / "test-agent"
    pkg_dir.mkdir()  # directory exists but no manifest.json

    located = locate_agent_package("test-agent", "public", packages_root=tmp_path)

    assert located is None


def test_locate_returns_none_when_manifest_invalid_json(tmp_path):
    pkg_dir = tmp_path / "test-agent"
    pkg_dir.mkdir()
    (pkg_dir / "manifest.json").write_text("not-json", encoding="utf-8")

    located = locate_agent_package("test-agent", "public", packages_root=tmp_path)

    assert located is None


def test_locate_returns_none_when_package_type_is_not_agent(tmp_path):
    """Drift guard: a directory with the right slug but the wrong package type
    (ecosystem, job, ...) must not be picked up."""
    pkg_dir = tmp_path / "test-agent"
    _write_manifest(
        pkg_dir,
        agent_slug="test-agent",
        target_ecosystem="public",
        package_type="ecosystem",  # wrong type
    )

    located = locate_agent_package("test-agent", "public", packages_root=tmp_path)

    assert located is None


def test_locate_uses_default_packages_root_when_unset(monkeypatch, tmp_path):
    """When `packages_root` is None, the locator falls back to
    `imports/packages/agents`. We verify the fallback wiring by patching the
    module-level default to the tempdir."""
    monkeypatch.setattr(
        "modules.services.agent_hot_reload_service.DEFAULT_PACKAGES_ROOT",
        tmp_path,
    )

    pkg_dir = tmp_path / "test-agent"
    _write_manifest(pkg_dir, agent_slug="test-agent", target_ecosystem="public")

    located = locate_agent_package("test-agent", "public")  # no override

    assert located == pkg_dir


def test_hot_reload_diff_fields_includes_load_bearing_attrs():
    """Pins the set of fields the service diffs against. Adding a load-bearing
    attribute to an agent (e.g., a new policy field) requires either adding it
    here or making a conscious decision to leave it out of the no-op detection
    surface."""
    expected_subset = {
        "persona",
        "instructions",
        "capabilities",
        "tools",
        "model",
        "provider",
        "enabled",
    }
    assert expected_subset.issubset(set(HOT_RELOAD_DIFF_FIELDS))


def test_default_packages_root_points_at_imports_packages_agents():
    """Documents the default location so a future move (e.g., reorg of
    imports/) surfaces here rather than via a confused operator."""
    assert DEFAULT_PACKAGES_ROOT == Path("imports/packages/agents")


# =============================================================================
# _normalize_for_diff — semantic-equivalence diff polish
# =============================================================================


@pytest.mark.parametrize(
    "raw,expected",
    [
        # Strings: strip, treat all-whitespace as None
        ("hello", "hello"),
        ("hello\n", "hello"),
        ("  hello  ", "hello"),
        ("\n\n\thello world\n", "hello world"),
        ("", None),
        ("   \n  ", None),
        # Lists: None ≡ []
        (None, []),
        ([], []),
        (["a", "b"], ["a", "b"]),
        # Other primitives pass through
        (True, True),
        (False, False),
        (0, 0),
        (0.8, 0.8),
        (42, 42),
    ],
)
def test_normalize_for_diff_canonical_forms(raw, expected):
    assert _normalize_for_diff(raw) == expected


def test_normalize_collapses_trailing_newline_string_diff():
    """The real-world case: YAML's `|` literal-block scalar appends a
    trailing newline that the AgentPackageInstaller strips on write.
    Naive equality reports the field as 'changed' on every reload; the
    normalizer makes them equivalent."""
    yaml_value = "## Role\nVideo production specialist.\n"
    db_value = "## Role\nVideo production specialist."
    assert yaml_value != db_value  # baseline: naive comparison sees a diff
    assert _normalize_for_diff(yaml_value) == _normalize_for_diff(db_value)


def test_normalize_collapses_none_vs_empty_list():
    """The other real-world case: YAML omits a `tools:` key; the seeder
    writes `[]`. Both should be one in the diff output."""
    assert _normalize_for_diff(None) == _normalize_for_diff([])


def test_normalize_preserves_meaningful_list_diff():
    """A genuine difference in list contents must not be erased by the
    None ≡ [] rule."""
    assert _normalize_for_diff(["a"]) != _normalize_for_diff([])
    assert _normalize_for_diff(None) != _normalize_for_diff(["a"])


def test_normalize_preserves_meaningful_string_diff():
    """Real substring changes survive the .strip() pass."""
    assert _normalize_for_diff("hello") != _normalize_for_diff("hello world")
    assert _normalize_for_diff("Hello") != _normalize_for_diff("hello")  # case matters
