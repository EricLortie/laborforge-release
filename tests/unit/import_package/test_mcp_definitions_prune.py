"""
Tests for ``cleanup_obsolete_definitions`` — the reset-time prune step
that removes MCPServerDefinition rows (and dependent instances /
tools / permissions / degradation rows) whose packages no longer
exist on disk.

This is what keeps the MCP registry in sync with the source-of-truth
package tree across reset+seed cycles. Without it, removed packages
like the legacy ``polygone-ui`` accumulate forever.

Run via Docker:
  docker exec laborforge-dev-api-1 pytest tests/unit/import_package/test_mcp_definitions_prune.py -v
"""

import json
from unittest.mock import MagicMock, patch

import pytest

from modules.seed_mcp_definitions import (
    _scan_package_names,
    cleanup_obsolete_definitions,
)


def _write_manifest(packages_dir, server_name: str) -> None:
    """Create a minimal package directory with a manifest declaring
    the given server_name. Used to populate test fixtures on disk."""
    pkg = packages_dir / server_name
    pkg.mkdir(parents=True)
    (pkg / "manifest.json").write_text(
        json.dumps(
            {
                "format_version": "1.0",
                "package_id": server_name,
                "package_type": "mcp_server",
                "server_name": server_name,
                "display_name": server_name.title(),
                "description": "test",
                "version": "1.0.0",
            }
        ),
        encoding="utf-8",
    )


class TestScanPackageNames:
    def test_returns_empty_set_for_empty_dir(self, tmp_path):
        empty = tmp_path / "empty"
        empty.mkdir()
        assert _scan_package_names(empty) == set()

    def test_returns_server_names_from_present_packages(self, tmp_path):
        pkgs = tmp_path / "mcp_servers"
        pkgs.mkdir()
        for name in ("content", "ecosystem-ui", "memory"):
            _write_manifest(pkgs, name)
        names = _scan_package_names(pkgs)
        assert names == {"content", "ecosystem-ui", "memory"}

    def test_skips_directories_without_manifest(self, tmp_path):
        """Stray directories (e.g., .vscode, archives) must not be
        treated as packages."""
        pkgs = tmp_path / "mcp_servers"
        pkgs.mkdir()
        _write_manifest(pkgs, "content")
        (pkgs / "scratch").mkdir()  # no manifest
        (pkgs / "scratch" / "README.md").write_text("x", encoding="utf-8")
        assert _scan_package_names(pkgs) == {"content"}

    def test_falls_back_to_package_id_when_server_name_absent(self, tmp_path):
        pkgs = tmp_path / "mcp_servers"
        pkgs.mkdir()
        pkg = pkgs / "weird"
        pkg.mkdir()
        # Manifest without server_name — falls back to package_id.
        (pkg / "manifest.json").write_text(
            json.dumps(
                {
                    "format_version": "1.0",
                    "package_id": "weird",
                    "package_type": "mcp_server",
                    "display_name": "Weird",
                    "description": "test",
                    "version": "1.0.0",
                }
            ),
            encoding="utf-8",
        )
        assert _scan_package_names(pkgs) == {"weird"}

    def test_ignores_unreadable_manifests(self, tmp_path, caplog):
        pkgs = tmp_path / "mcp_servers"
        pkgs.mkdir()
        broken = pkgs / "broken"
        broken.mkdir()
        (broken / "manifest.json").write_text("{ not json", encoding="utf-8")
        names = _scan_package_names(pkgs)
        assert "broken" not in names


# ---------------------------------------------------------------------------
# cleanup_obsolete_definitions — orchestration with a mocked DB
# ---------------------------------------------------------------------------
#
# We mock the DB instead of using a real session — the logic is pure
# query orchestration, and the per-table delete patterns are stable
# enough to assert on the call shape directly. The integration that
# these helpers are wired into is exercised by seed_complete_database
# tests upstream.


def _mock_db_with_definitions(definition_names_to_ids: dict) -> MagicMock:
    """Build a mock db.query chain that returns a list of fake
    MCPServerDefinition rows when the seeder asks for all of them."""
    db = MagicMock()
    defs = []
    for name, def_id in definition_names_to_ids.items():
        d = MagicMock()
        d.id = def_id
        d.name = name
        defs.append(d)
    # First query is .query(MCPServerDefinition).all() — return defs.
    # Subsequent queries inside the loop have varying shapes; we mock the
    # chain to be permissive (empty results for instance lookups).
    query_results = {
        "all_definitions": defs,
    }

    def _query_factory(model_cls):
        nested = MagicMock()
        if model_cls.__name__ == "MCPServerDefinition":
            nested.all.return_value = query_results["all_definitions"]
        else:
            # All other query chains return empty.
            nested.filter.return_value.all.return_value = []
            nested.filter.return_value.delete.return_value = 0
        return nested

    db.query.side_effect = _query_factory
    return db


def test_prune_returns_zero_when_nothing_obsolete():
    """If every definition in the DB matches a package, nothing is
    pruned and the function returns 0."""
    db = _mock_db_with_definitions({"content": 1, "ecosystem-ui": 2})
    removed = cleanup_obsolete_definitions(
        db, current_names={"content", "ecosystem-ui"}
    )
    assert removed == 0
    db.delete.assert_not_called()


def test_prune_removes_definitions_with_no_matching_package():
    """The classic polygone-ui-vintage case: definition exists in DB
    but its package was removed."""
    db = _mock_db_with_definitions(
        {"content": 1, "ecosystem-ui": 2, "polygone-ui": 99}
    )
    removed = cleanup_obsolete_definitions(
        db, current_names={"content", "ecosystem-ui"}
    )
    assert removed == 1
    # The pruned definition is the polygone-ui mock.
    deleted_obj = db.delete.call_args[0][0]
    assert deleted_obj.name == "polygone-ui"


def test_prune_handles_multiple_obsolete():
    db = _mock_db_with_definitions(
        {
            "content": 1,
            "ecosystem-ui": 2,
            "stale-1": 10,
            "stale-2": 11,
        }
    )
    removed = cleanup_obsolete_definitions(
        db, current_names={"content", "ecosystem-ui"}
    )
    assert removed == 2
    deleted_names = {call.args[0].name for call in db.delete.call_args_list}
    assert deleted_names == {"stale-1", "stale-2"}


def test_prune_refuses_to_run_when_packages_dir_missing(tmp_path, caplog):
    """If the on-disk scan can't find the packages dir, refuse to prune
    rather than nuke everything — the missing directory might be a
    misconfiguration, not "all packages were intentionally removed"."""
    missing = tmp_path / "does-not-exist"
    db = _mock_db_with_definitions({"content": 1})
    removed = cleanup_obsolete_definitions(db, packages_dir=missing)
    assert removed == 0
    db.delete.assert_not_called()


def test_prune_scans_packages_dir_when_current_names_omitted(tmp_path):
    """When the caller doesn't pre-compute current_names, the function
    scans the package dir to derive them."""
    pkgs = tmp_path / "mcp_servers"
    pkgs.mkdir()
    _write_manifest(pkgs, "content")
    _write_manifest(pkgs, "ecosystem-ui")

    db = _mock_db_with_definitions(
        {"content": 1, "ecosystem-ui": 2, "polygone-ui": 99}
    )
    removed = cleanup_obsolete_definitions(db, packages_dir=pkgs)
    assert removed == 1
    deleted_obj = db.delete.call_args[0][0]
    assert deleted_obj.name == "polygone-ui"
