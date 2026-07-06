"""Unit tests for ``EcosystemImporter``.

Pins the contract between the importer and its callers (HTTP endpoints,
MCP tools, the round-trip driver in ``modules/export/ecosystem_round_trip.py``).

The bug this file primarily guards against: the importer used to
unconditionally set ``result['success'] = True`` at the bottom of the
``import_ecosystem_from_zip`` body, regardless of whether the seeder
actually landed an ``Ecosystem`` row on the target DB. A silent rollback
mid-seed (caught + swallowed somewhere upstream) was indistinguishable
from a real success. The round-trip driver added a defensive post-install
DB query as a workaround (see ``EcosystemRoundTripDriver._verify_install_landed``),
but every other caller -- HTTP endpoint, MCP tool, ad-hoc scripts -- was
still being misled.

These tests pin the post-fix contract: ``result['success']`` is True
**only** when an Ecosystem row with the expected slug exists after the
seeder returns.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import yaml

from modules.services.ecosystem_importer import EcosystemImporter


# ----------------------------------------------------------------------
# Bundle fixtures
# ----------------------------------------------------------------------


def _build_minimal_bundle_zip(tmp_path: Path, slug: str = "test-slug") -> Path:
    """Build the smallest bundle ZIP the importer's extraction path accepts.

    The importer extracts the ZIP, walks ``packages/platform/manifest.json``,
    and asks ``PackageReader`` for ecosystem slugs. None of those touch the
    DB, so a minimal bundle that passes structural checks is enough to
    drive the post-extraction code path under test.
    """
    staging = tmp_path / "stage"
    bundle_dir = staging / "test-bundle"
    platform_dir = bundle_dir / "packages" / "platform"
    eco_dir = platform_dir / "ecosystems" / slug
    eco_dir.mkdir(parents=True)

    manifest = {
        "format_version": "1.0",
        "package_id": "platform",
        "display_name": "Test Platform",
        "description": "Minimal bundle for importer unit tests",
        "version": "0.1.0",
        "ecosystems": [slug],
    }
    (platform_dir / "manifest.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )

    eco_yaml = {
        "slug": slug,
        "name": "Test Ecosystem",
        "description": "Minimal ecosystem for importer unit tests",
    }
    (eco_dir / "ecosystem.yaml").write_text(
        yaml.safe_dump(eco_yaml), encoding="utf-8"
    )

    archive = shutil.make_archive(
        str(tmp_path / "bundle"), "zip",
        root_dir=staging, base_dir="test-bundle",
    )
    return Path(archive)


def _preview_data(slug: str = "test-slug") -> dict:
    """Stand-in for ``validate_zip_structure``'s preview_data return."""
    return {
        "ecosystem_name": "Test Ecosystem",
        "ecosystem_slug": slug,
        "files_found": [],
        "directories_found": [],
        "agents_count": 0,
        "users_count": 0,
        "jobs_count": 0,
        "documents_count": 0,
        "ecosystem_schema": None,
        "agents_schema": [],
        "users_schema": [],
        "jobs_schema": [],
        "social_rooms_schema": [],
        "documents_list": [],
    }


def _seed_result_success(slug: str = "test-slug") -> dict:
    """A seed_result that looks successful by the seeder's own lights.

    Crucially this is what the seeder reports *even when* its work
    rolled back -- the seeder can complete its outer try/except without
    raising while a nested transaction silently aborted. The importer
    must not trust this report on its own.
    """
    return {
        "ecosystems": [{"slug": slug, "status": "created"}],
        "agents": [
            {"status": "created"},
            {"status": "created"},
            {"status": "updated"},
        ],
        "users": [{"status": "created"}],
        "jobs": [],
        "documents": {"files_processed": 5},
        "errors": [],
    }


# ----------------------------------------------------------------------
# Success reporting -- the regression bug
# ----------------------------------------------------------------------


def test_import_reports_failure_when_ecosystem_row_missing(tmp_path):
    """Seeder claims success but no Ecosystem row exists -> result['success']=False.

    This is the exact failure mode PR #593's round-trip driver had to
    work around: the seeder ran to completion and reported per-step
    success, but the Ecosystem row never landed. Previously the importer
    set success=True unconditionally at the end of its body, masking
    the rollback.
    """
    zip_path = _build_minimal_bundle_zip(tmp_path, slug="test-slug")

    fake_db = MagicMock()
    # Post-install verification query returns None -- the row didn't land.
    fake_db.query.return_value.filter_by.return_value.first.return_value = None

    fake_seeder = MagicMock()
    fake_seeder.seed_all.return_value = _seed_result_success("test-slug")

    importer = EcosystemImporter(fake_db)
    with patch.object(
        importer, "validate_zip_structure",
        return_value=(True, [], _preview_data("test-slug")),
    ), patch(
        "modules.services.ecosystem_importer.YAMLSeeder",
        return_value=fake_seeder,
    ):
        result = importer.import_ecosystem_from_zip(zip_path)

    assert result["success"] is False, (
        f"silent rollback should be reported as failure, got result={result}"
    )
    assert result["ecosystem_id"] is None
    # The error message should point operators at the seeder transaction.
    assert any(
        "no Ecosystem row exists" in e for e in result["errors"]
    ), result["errors"]
    assert any("rolled back" in e for e in result["errors"]), result["errors"]


def test_import_reports_success_when_ecosystem_row_lands(tmp_path):
    """Happy path: seeder runs AND Ecosystem row exists -> success=True."""
    zip_path = _build_minimal_bundle_zip(tmp_path, slug="real-slug")

    fake_ecosystem = SimpleNamespace(id=42, slug="real-slug", name="Real Slug")
    fake_db = MagicMock()
    fake_db.query.return_value.filter_by.return_value.first.return_value = fake_ecosystem

    fake_seeder = MagicMock()
    fake_seeder.seed_all.return_value = _seed_result_success("real-slug")

    importer = EcosystemImporter(fake_db)
    with patch.object(
        importer, "validate_zip_structure",
        return_value=(True, [], _preview_data("real-slug")),
    ), patch(
        "modules.services.ecosystem_importer.YAMLSeeder",
        return_value=fake_seeder,
    ):
        result = importer.import_ecosystem_from_zip(zip_path)

    assert result["success"] is True, result
    assert result["ecosystem_id"] == 42
    assert result["ecosystem_slug"] == "real-slug"
    assert result["ecosystem_name"] == "Real Slug"
    assert result["agents_created"] == 2  # two with status="created"
    assert result["users_created"] == 1
    assert result["documents_created"] == 5
    assert result["errors"] == []


def test_import_warns_when_seeder_reports_existing_ecosystem(tmp_path):
    """Seeder status='exists' surfaces a warning, not a failure."""
    zip_path = _build_minimal_bundle_zip(tmp_path, slug="existing-slug")

    fake_ecosystem = SimpleNamespace(
        id=7, slug="existing-slug", name="Existing Slug"
    )
    fake_db = MagicMock()
    fake_db.query.return_value.filter_by.return_value.first.return_value = fake_ecosystem

    fake_seeder = MagicMock()
    fake_seeder.seed_all.return_value = {
        "ecosystems": [{"slug": "existing-slug", "status": "exists"}],
        "agents": [],
        "users": [],
        "jobs": [],
        "documents": {},
        "errors": [],
    }

    importer = EcosystemImporter(fake_db)
    with patch.object(
        importer, "validate_zip_structure",
        return_value=(True, [], _preview_data("existing-slug")),
    ), patch(
        "modules.services.ecosystem_importer.YAMLSeeder",
        return_value=fake_seeder,
    ):
        result = importer.import_ecosystem_from_zip(zip_path)

    assert result["success"] is True
    assert any(
        "already existed" in w for w in result["warnings"]
    ), result["warnings"]


def test_import_surfaces_counts_even_on_silent_rollback(tmp_path):
    """On silent rollback, sub-entity counts still reflect what the seeder
    *claimed* to do -- useful for operators diagnosing the rollback.

    The counts come from ``seed_result``; the success flag comes from
    the DB. The fix populates counts before the DB verify so the failure
    response still carries diagnostic information.
    """
    zip_path = _build_minimal_bundle_zip(tmp_path, slug="diag-slug")

    fake_db = MagicMock()
    fake_db.query.return_value.filter_by.return_value.first.return_value = None

    fake_seeder = MagicMock()
    fake_seeder.seed_all.return_value = _seed_result_success("diag-slug")

    importer = EcosystemImporter(fake_db)
    with patch.object(
        importer, "validate_zip_structure",
        return_value=(True, [], _preview_data("diag-slug")),
    ), patch(
        "modules.services.ecosystem_importer.YAMLSeeder",
        return_value=fake_seeder,
    ):
        result = importer.import_ecosystem_from_zip(zip_path)

    assert result["success"] is False
    # Even though the install didn't land, the seeder's per-step report
    # is still visible -- operators can compare "what the seeder said"
    # against "what the DB shows" without re-running.
    assert result["agents_created"] == 2
    assert result["users_created"] == 1
    assert result["documents_created"] == 5


def test_import_propagates_seeder_top_level_error(tmp_path):
    """Seeder returning {"error": ...} short-circuits before DB verify.

    Pre-existing behavior, but pin it so the new DB-verify path doesn't
    swallow these errors. The seeder's own validation failures (model
    validation, data validation) come back this way.
    """
    zip_path = _build_minimal_bundle_zip(tmp_path, slug="errored")

    fake_db = MagicMock()
    fake_seeder = MagicMock()
    fake_seeder.seed_all.return_value = {
        "error": "Model validation failed",
        "details": ["agent X uses missing model Y"],
    }

    importer = EcosystemImporter(fake_db)
    with patch.object(
        importer, "validate_zip_structure",
        return_value=(True, [], _preview_data("errored")),
    ), patch(
        "modules.services.ecosystem_importer.YAMLSeeder",
        return_value=fake_seeder,
    ):
        result = importer.import_ecosystem_from_zip(zip_path)

    assert result["success"] is False
    assert "Model validation failed" in result["errors"]
    assert "agent X uses missing model Y" in result["errors"]
    # The DB verify step is never reached.
    fake_db.query.assert_not_called()


def test_import_propagates_validation_failure(tmp_path):
    """ZIP validation failure short-circuits before any seeder work."""
    zip_path = _build_minimal_bundle_zip(tmp_path, slug="invalid")

    fake_db = MagicMock()

    importer = EcosystemImporter(fake_db)
    with patch.object(
        importer, "validate_zip_structure",
        return_value=(False, ["bundle is malformed"], _preview_data("invalid")),
    ), patch(
        "modules.services.ecosystem_importer.YAMLSeeder",
    ) as seeder_cls:
        result = importer.import_ecosystem_from_zip(zip_path)

    assert result["success"] is False
    assert result["errors"] == ["bundle is malformed"]
    seeder_cls.assert_not_called()
