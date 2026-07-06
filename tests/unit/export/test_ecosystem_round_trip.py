"""Unit tests for the round-trip driver.

The driver itself is a thin orchestrator -- the heavy lifting lives in
EcosystemPackageExporter (already tested in test_ecosystem_package_export)
and EcosystemImporter (its own tests). These tests pin the integration
contract: who gets called, with what arguments, and how failures
propagate.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from modules.export.ecosystem_round_trip import (
    EcosystemRoundTripDriver,
    RoundTripExportResult,
    RoundTripInstallResult,
    _build_argument_parser,
)


# ----------------------------------------------------------------------
# .export()
# ----------------------------------------------------------------------


def _make_exporter_result(success=True, package_path="/tmp/pkg", warnings=None, errors=None):
    """SimpleNamespace stand-in for an EcosystemPackageExportResult."""
    return SimpleNamespace(
        success=success,
        package_path=package_path,
        manifest_path=f"{package_path}/manifest.json" if package_path else None,
        stats=SimpleNamespace(
            __dataclass_fields__={"agents": None, "documents": None},
            agents=16,
            documents=265,
        ),
        warnings=list(warnings or []),
        errors=list(errors or []),
    )


def test_export_calls_exporter_then_bundler_with_returned_path(tmp_path):
    """The driver pipes the exporter's package_path into bundle_package."""
    exporter_result = _make_exporter_result(package_path=str(tmp_path / "pkg"))

    with patch(
        "modules.export.ecosystem_package_export.EcosystemPackageExporter"
    ) as exporter_cls, patch(
        "modules.export.ecosystem_package_export.bundle_package",
        return_value=Path(tmp_path / "pkg.zip"),
    ) as bundle_fn:
        exporter_cls.return_value.export.return_value = exporter_result

        driver = EcosystemRoundTripDriver(db=MagicMock())
        result = driver.export(ecosystem_id=42, output_dir=str(tmp_path))

    assert result.success
    assert result.package_path == str(tmp_path / "pkg")
    assert result.bundle_path == str(tmp_path / "pkg.zip")
    # Exporter was constructed once with the driver's DB + the output_dir,
    # and called with the ecosystem id.
    exporter_cls.assert_called_once()
    exporter_cls.return_value.export.assert_called_once_with(42)
    # Bundler was called with the package path.
    bundle_fn.assert_called_once()
    bundle_arg = bundle_fn.call_args.args[0]
    assert Path(bundle_arg) == Path(tmp_path / "pkg")


def test_export_failure_short_circuits_bundling(tmp_path):
    """If the exporter fails, bundle is NOT called -- nothing to bundle."""
    exporter_result = _make_exporter_result(success=False, package_path=None, errors=["nope"])

    with patch(
        "modules.export.ecosystem_package_export.EcosystemPackageExporter"
    ) as exporter_cls, patch(
        "modules.export.ecosystem_package_export.bundle_package"
    ) as bundle_fn:
        exporter_cls.return_value.export.return_value = exporter_result

        driver = EcosystemRoundTripDriver(db=MagicMock())
        result = driver.export(ecosystem_id=42, output_dir=str(tmp_path))

    assert result.success is False
    assert result.errors == ["nope"]
    assert result.bundle_path is None
    bundle_fn.assert_not_called()


def test_export_bundling_failure_warns_but_keeps_success(tmp_path):
    """Bundle failure is non-fatal -- package directory is still useful."""
    exporter_result = _make_exporter_result(package_path=str(tmp_path / "pkg"))

    with patch(
        "modules.export.ecosystem_package_export.EcosystemPackageExporter"
    ) as exporter_cls, patch(
        "modules.export.ecosystem_package_export.bundle_package",
        side_effect=OSError("disk full"),
    ):
        exporter_cls.return_value.export.return_value = exporter_result

        driver = EcosystemRoundTripDriver(db=MagicMock())
        result = driver.export(ecosystem_id=42, output_dir=str(tmp_path))

    # Export itself succeeded; the package is usable. Bundle path is
    # missing and a warning fires.
    assert result.success is True
    assert result.bundle_path is None
    assert any("disk full" in w for w in result.warnings), result.warnings


def test_export_threads_through_all_options(tmp_path):
    """All driver-level export options reach the underlying exporter."""
    exporter_result = _make_exporter_result(package_path=str(tmp_path / "pkg"))

    with patch(
        "modules.export.ecosystem_package_export.EcosystemPackageExporter"
    ) as exporter_cls, patch(
        "modules.export.ecosystem_package_export.bundle_package",
        return_value=Path(tmp_path / "pkg.zip"),
    ):
        exporter_cls.return_value.export.return_value = exporter_result

        driver = EcosystemRoundTripDriver(db=MagicMock())
        driver.export(
            ecosystem_id=42,
            output_dir=str(tmp_path),
            include_runtime=True,
            include_document_bodies=True,
            include_required_secrets=False,
            redact_pii=True,
            package_id_override="forced-id",
        )

    # The first arg to EcosystemPackageExporter(...) is the db; the
    # third is the options dataclass.
    call_args = exporter_cls.call_args
    options = call_args.args[2] if len(call_args.args) >= 3 else call_args.kwargs.get("options")
    assert options.include_runtime is True
    assert options.include_document_bodies is True
    assert options.include_required_secrets is False
    assert options.redact_pii is True
    assert options.package_id_override == "forced-id"


# ----------------------------------------------------------------------
# .install()
# ----------------------------------------------------------------------


def test_install_calls_ecosystem_importer_with_path(tmp_path):
    """The driver wraps EcosystemImporter.import_ecosystem_from_zip."""
    fake_zip = tmp_path / "fake.zip"
    fake_zip.write_bytes(b"fake")

    fake_importer = MagicMock()
    fake_importer.import_ecosystem_from_zip.return_value = {
        "success": True,
        "ecosystem_id": 99,
        "ecosystem_slug": "imported-demo",
        "ecosystem_name": "Imported Demo",
        "agents_created": 5,
        "users_created": 1,
        "jobs_created": 2,
        "documents_created": 12,
        "warnings": [],
        "errors": [],
    }

    with patch(
        "modules.services.ecosystem_importer.EcosystemImporter",
        return_value=fake_importer,
    ):
        driver = EcosystemRoundTripDriver(db=MagicMock())
        result = driver.install(str(fake_zip))

    assert result.success
    assert result.ecosystem_id == 99
    assert result.ecosystem_slug == "imported-demo"
    assert result.agents_created == 5
    fake_importer.import_ecosystem_from_zip.assert_called_once()
    # First positional arg is the path; signature takes a Path object.
    called_path = fake_importer.import_ecosystem_from_zip.call_args.args[0]
    assert Path(called_path) == fake_zip


def test_install_missing_file_returns_error(tmp_path):
    """No bundle -> no install attempt; surface as an error, not a crash."""
    driver = EcosystemRoundTripDriver(db=MagicMock())
    result = driver.install(str(tmp_path / "missing.zip"))

    assert result.success is False
    assert any("missing.zip" in e for e in result.errors), result.errors
    assert result.ecosystem_id is None


def test_install_propagates_seed_documents_flag(tmp_path):
    fake_zip = tmp_path / "fake.zip"
    fake_zip.write_bytes(b"fake")

    fake_importer = MagicMock()
    fake_importer.import_ecosystem_from_zip.return_value = {"success": True}

    with patch(
        "modules.services.ecosystem_importer.EcosystemImporter",
        return_value=fake_importer,
    ):
        driver = EcosystemRoundTripDriver(db=MagicMock())
        driver.install(str(fake_zip), seed_documents=False)

    kwargs = fake_importer.import_ecosystem_from_zip.call_args.kwargs
    assert kwargs.get("seed_documents") is False


# ----------------------------------------------------------------------
# .round_trip()
# ----------------------------------------------------------------------


def test_round_trip_chains_export_into_install(tmp_path):
    """round_trip() pipes the exported bundle into install()."""
    driver = EcosystemRoundTripDriver(db=MagicMock())

    export_result = RoundTripExportResult(
        success=True,
        package_path=str(tmp_path / "pkg"),
        bundle_path=str(tmp_path / "pkg.zip"),
    )
    install_result = RoundTripInstallResult(success=True, ecosystem_id=11)

    with patch.object(driver, "export", return_value=export_result) as exp, \
         patch.object(driver, "install", return_value=install_result) as inst:
        out = driver.round_trip(ecosystem_id=42, output_dir=str(tmp_path))

    exp.assert_called_once()
    inst.assert_called_once_with(export_result.bundle_path, target_slug=None)
    assert out["export"] is export_result
    assert out["install"] is install_result


def test_round_trip_skips_install_when_export_fails(tmp_path):
    driver = EcosystemRoundTripDriver(db=MagicMock())

    failed = RoundTripExportResult(success=False, errors=["export blew up"])
    with patch.object(driver, "export", return_value=failed), \
         patch.object(driver, "install") as inst:
        out = driver.round_trip(ecosystem_id=42, output_dir=str(tmp_path))

    inst.assert_not_called()
    assert out["install"] is None


# ----------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------


def test_cli_parser_action_required():
    parser = _build_argument_parser()
    with pytest.raises(SystemExit):
        parser.parse_args([])


def test_cli_parser_export_flags():
    parser = _build_argument_parser()
    args = parser.parse_args(
        [
            "--action", "export",
            "--ecosystem-id", "7",
            "--include-runtime",
            "--include-document-bodies",
            "--redact-pii",
            "--package-id", "demo-pkg",
            "--no-required-secrets",
        ]
    )
    assert args.action == "export"
    assert args.ecosystem_id == 7
    assert args.include_runtime is True
    assert args.include_document_bodies is True
    assert args.redact_pii is True
    assert args.package_id == "demo-pkg"
    assert args.no_required_secrets is True


def test_cli_parser_install_flags():
    parser = _build_argument_parser()
    args = parser.parse_args(
        [
            "--action", "install",
            "--bundle-path", "/tmp/foo.zip",
            "--no-seed-documents",
        ]
    )
    assert args.action == "install"
    assert args.bundle_path == "/tmp/foo.zip"
    assert args.no_seed_documents is True


def test_cli_main_rejects_export_without_ecosystem_id():
    from modules.export.ecosystem_round_trip import main

    # Capture stderr (printed by main) by patching sys.stderr.
    with patch(
        "modules.database.SessionLocal"
    ) as sess_cls:
        sess_cls.return_value = MagicMock()
        rc = main(["--action", "export"])
    assert rc == 2


def test_cli_main_rejects_install_without_bundle_path():
    from modules.export.ecosystem_round_trip import main

    with patch(
        "modules.database.SessionLocal"
    ) as sess_cls:
        sess_cls.return_value = MagicMock()
        rc = main(["--action", "install"])
    assert rc == 2


# ----------------------------------------------------------------------
# rename_ecosystem_slug_in_bundle
# ----------------------------------------------------------------------


def _make_renameable_bundle(tmp_path, slug="hipster-energy"):
    """Build a minimal bundle ZIP that the rename helper can chew on."""
    import io
    import zipfile

    bundle_name = f"ecosystem-{slug}-fixture"
    files = {
        f"{bundle_name}/packages/platform/manifest.json": (
            '{"format_version": "1.0", "package_id": "'
            + bundle_name
            + '", "display_name": "fixture", "description": "x",'
            ' "version": "1.0.0", "package_type": "ecosystem",'
            ' "ecosystems": ["' + slug + '"]}'
        ),
        f"{bundle_name}/packages/platform/ecosystems/{slug}/ecosystem.yaml": (
            f"name: Demo\nslug: {slug}\ndescription: x\n"
            f"ecosystem_prompt: x\nis_active: true\nprimary_agent_name: Admin\n"
        ),
        f"{bundle_name}/packages/platform/ecosystems/{slug}/agents/curator.yaml": (
            f"name: Curator\nslug: curator\necosystem_name: {slug}\n"
            f"enabled: true\ncapabilities: [content.search]\n"
            f"persona: x\ninstructions: x\n"
        ),
        f"{bundle_name}/packages/platform/ecosystems/{slug}/users.yaml": (
            f"- email: eric@example.org\n  username: eric\n  hashed_password: \"\"\n"
            f"  is_active: true\n  is_superuser: false\n  role: admin\n"
            f"  ecosystem_name: {slug}\n"
        ),
        f"{bundle_name}/packages/platform/ecosystems/{slug}/jobs.yaml": (
            f"jobs:\n  - slug: curator\n    display_name: Curator\n"
            f"    seed_installs: [{slug}]\n"
            f"    seed_assignments:\n      - ecosystem_slug: {slug}\n        agent_slug: curator\n"
        ),
    }
    zip_path = tmp_path / f"{bundle_name}.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return zip_path, bundle_name


def test_rename_slug_rewrites_directory_and_yaml_fields(tmp_path):
    """End-to-end: rename in the bundle and verify all references updated."""
    import yaml
    import zipfile

    from modules.export.ecosystem_round_trip import (
        rename_ecosystem_slug_in_bundle,
    )

    src_zip, _ = _make_renameable_bundle(tmp_path, slug="hipster-energy")
    out_zip = tmp_path / "renamed.zip"
    rename_ecosystem_slug_in_bundle(src_zip, out_zip, target_slug="hipster-clone")

    assert out_zip.exists()
    with zipfile.ZipFile(out_zip, "r") as zf:
        names = zf.namelist()
        # ecosystem dir renamed.
        assert any("ecosystems/hipster-clone/ecosystem.yaml" in n for n in names)
        assert not any("ecosystems/hipster-energy/" in n for n in names)

        # ecosystem.yaml slug rewritten.
        ecosystem_path = next(
            n for n in names if n.endswith("ecosystems/hipster-clone/ecosystem.yaml")
        )
        eco = yaml.safe_load(zf.read(ecosystem_path))
        assert eco["slug"] == "hipster-clone"
        assert eco["primary_agent_name"] == "Admin"  # untouched

        # agents/*.yaml ecosystem_name rewritten.
        agent_path = next(
            n for n in names if n.endswith("agents/curator.yaml")
        )
        agent = yaml.safe_load(zf.read(agent_path))
        assert agent["ecosystem_name"] == "hipster-clone"

        # users.yaml ecosystem_name rewritten.
        users_path = next(n for n in names if n.endswith("users.yaml"))
        users = yaml.safe_load(zf.read(users_path))
        assert users[0]["ecosystem_name"] == "hipster-clone"

        # jobs.yaml seed_installs + seed_assignments rewritten.
        jobs_path = next(n for n in names if n.endswith("jobs.yaml"))
        jobs = yaml.safe_load(zf.read(jobs_path))
        assert jobs["jobs"][0]["seed_installs"] == ["hipster-clone"]
        assert jobs["jobs"][0]["seed_assignments"][0]["ecosystem_slug"] == "hipster-clone"

        # manifest.json ecosystems rewritten.
        manifest_path = next(n for n in names if n.endswith("manifest.json"))
        import json
        manifest = json.loads(zf.read(manifest_path))
        assert manifest["ecosystems"] == ["hipster-clone"]


def test_rename_slug_noop_when_target_matches_source(tmp_path):
    """Renaming to the same slug just re-zips -- no exception, no surprise edits."""
    from modules.export.ecosystem_round_trip import rename_ecosystem_slug_in_bundle

    src_zip, _ = _make_renameable_bundle(tmp_path, slug="same")
    out_zip = tmp_path / "noop.zip"
    rename_ecosystem_slug_in_bundle(src_zip, out_zip, target_slug="same")
    assert out_zip.exists()


def test_rename_slug_refuses_missing_input(tmp_path):
    from modules.export.ecosystem_round_trip import rename_ecosystem_slug_in_bundle

    with pytest.raises(FileNotFoundError):
        rename_ecosystem_slug_in_bundle(
            tmp_path / "missing.zip", tmp_path / "out.zip", "demo",
        )


def test_install_with_target_slug_runs_renamer_before_importer(tmp_path):
    """install(target_slug=...) calls the rename helper, then the importer."""
    from modules.export.ecosystem_round_trip import EcosystemRoundTripDriver

    fake_zip = tmp_path / "src.zip"
    fake_zip.write_bytes(b"fake")

    fake_importer = MagicMock()
    fake_importer.import_ecosystem_from_zip.return_value = {
        "success": True,
        "ecosystem_id": 100,
        "ecosystem_slug": "renamed-demo",
        "ecosystem_name": "Renamed Demo",
        "agents_created": 1,
        "users_created": 0,
        "jobs_created": 0,
        "documents_created": 0,
        "warnings": [],
        "errors": [],
    }

    renamed = tmp_path / "renamed.zip"
    renamed.write_bytes(b"renamed")

    with patch(
        "modules.export.ecosystem_round_trip.rename_ecosystem_slug_in_bundle",
        return_value=renamed,
    ) as rename_fn, patch(
        "modules.services.ecosystem_importer.EcosystemImporter",
        return_value=fake_importer,
    ):
        driver = EcosystemRoundTripDriver(db=MagicMock())
        result = driver.install(str(fake_zip), target_slug="renamed-demo")

    assert result.success
    rename_fn.assert_called_once()
    # importer was called with the renamed zip, not the source.
    importer_arg = fake_importer.import_ecosystem_from_zip.call_args.args[0]
    assert Path(importer_arg) == renamed


def test_install_target_slug_rename_failure_returns_error(tmp_path):
    """A rename exception surfaces as a clean InstallResult error, not a crash."""
    from modules.export.ecosystem_round_trip import EcosystemRoundTripDriver

    fake_zip = tmp_path / "src.zip"
    fake_zip.write_bytes(b"fake")

    with patch(
        "modules.export.ecosystem_round_trip.rename_ecosystem_slug_in_bundle",
        side_effect=ValueError("bundle malformed"),
    ):
        driver = EcosystemRoundTripDriver(db=MagicMock())
        result = driver.install(str(fake_zip), target_slug="x")

    assert result.success is False
    assert any("bundle malformed" in e for e in result.errors), result.errors


def test_cli_parser_install_with_target_slug():
    from modules.export.ecosystem_round_trip import _build_argument_parser

    args = _build_argument_parser().parse_args(
        [
            "--action", "install",
            "--bundle-path", "/tmp/foo.zip",
            "--target-slug", "demo-clone",
        ]
    )
    assert args.target_slug == "demo-clone"


# ----------------------------------------------------------------------
# defensive post-install DB verification (works around upstream bug
# where EcosystemImporter sets success=True even on silent failure)
# ----------------------------------------------------------------------


def test_install_verifies_ecosystem_row_exists_after_seeder(tmp_path):
    """The driver queries DB for the expected slug; missing row -> success=False."""
    from modules.export.ecosystem_round_trip import EcosystemRoundTripDriver

    fake_zip = tmp_path / "fake.zip"
    fake_zip.write_bytes(b"fake")

    fake_importer = MagicMock()
    # Upstream bug shape: success=True but no ecosystem actually created.
    # Importer also reports the slug it "installed" (via preview_data),
    # so the verifier has something to query the DB by.
    fake_importer.import_ecosystem_from_zip.return_value = {
        "success": True,
        "ecosystem_id": None,
        "ecosystem_slug": "missing-clone",
        "ecosystem_name": None,
    }

    # DB query for the slug returns None -> install didn't actually land.
    fake_db = MagicMock()
    fake_db.query.return_value.filter.return_value.first.return_value = None

    with patch(
        "modules.services.ecosystem_importer.EcosystemImporter",
        return_value=fake_importer,
    ):
        driver = EcosystemRoundTripDriver(db=fake_db)
        result = driver.install(str(fake_zip))

    assert result.success is False
    assert any("rolled back silently" in e for e in result.errors), result.errors


def test_install_verification_backfills_identifiers(tmp_path):
    """When the importer drops id/slug/name, the verifier picks them up from DB."""
    from modules.export.ecosystem_round_trip import EcosystemRoundTripDriver

    fake_zip = tmp_path / "fake.zip"
    fake_zip.write_bytes(b"fake")

    fake_importer = MagicMock()
    fake_importer.import_ecosystem_from_zip.return_value = {
        "success": True,
        # Importer reports the slug it processed; identifier backfill
        # then comes from the DB query.
        "ecosystem_id": None,
        "ecosystem_slug": "found-clone",
        "ecosystem_name": None,
    }

    fake_eco = SimpleNamespace(id=123, slug="found-clone", name="Found Clone")
    fake_db = MagicMock()
    fake_db.query.return_value.filter.return_value.first.return_value = fake_eco

    with patch(
        "modules.services.ecosystem_importer.EcosystemImporter",
        return_value=fake_importer,
    ):
        driver = EcosystemRoundTripDriver(db=fake_db)
        result = driver.install(str(fake_zip))

    assert result.success is True
    assert result.ecosystem_id == 123
    assert result.ecosystem_slug == "found-clone"
    assert result.ecosystem_name == "Found Clone"


def test_install_verification_tolerates_db_query_failure(tmp_path):
    """A DB error during verify shouldn't override an importer success.

    The verifier's job is to catch silent rollbacks, not to add new
    failure modes.
    """
    from modules.export.ecosystem_round_trip import EcosystemRoundTripDriver

    fake_zip = tmp_path / "fake.zip"
    fake_zip.write_bytes(b"fake")

    fake_importer = MagicMock()
    fake_importer.import_ecosystem_from_zip.return_value = {
        "success": True,
        "ecosystem_id": 5,
        "ecosystem_slug": "ok",
        "ecosystem_name": "OK",
    }

    fake_db = MagicMock()
    fake_db.query.side_effect = RuntimeError("connection reset")

    with patch(
        "modules.services.ecosystem_importer.EcosystemImporter",
        return_value=fake_importer,
    ):
        driver = EcosystemRoundTripDriver(db=fake_db)
        result = driver.install(str(fake_zip))

    # Importer said success; DB verify couldn't confirm or deny --
    # surface the importer's report.
    assert result.success is True
    assert result.ecosystem_id == 5


# ----------------------------------------------------------------------
# install_minimal (lightweight install bypassing the platform-wide seeder)
# ----------------------------------------------------------------------


def _make_minimal_bundle(tmp_path, slug="demo-eco", agents=("alice", "bob")):
    """Build a tiny EcosystemImporter-shaped bundle ZIP with the minimal
    files install_minimal actually reads: ecosystem.yaml + agents/*.yaml."""
    import zipfile

    bundle_name = f"ecosystem-{slug}-test"
    files = {
        f"{bundle_name}/packages/platform/manifest.json": (
            '{"format_version": "1.0", "package_id": "x", "display_name": "x",'
            ' "description": "x", "version": "1.0.0", "package_type": "ecosystem",'
            ' "ecosystems": ["' + slug + '"]}'
        ),
        f"{bundle_name}/packages/platform/ecosystems/{slug}/ecosystem.yaml": (
            f"name: Demo\nslug: {slug}\ndescription: x\n"
            f"ecosystem_prompt: x\nis_active: true\nprimary_agent_name: alice\n"
        ),
    }
    for agent_slug in agents:
        files[
            f"{bundle_name}/packages/platform/ecosystems/{slug}/agents/{agent_slug}.yaml"
        ] = (
            f"name: {agent_slug.title()}\nslug: {agent_slug}\n"
            f"persona: x\ninstructions: x\n"
            f"capabilities: [content.search]\nenabled: true\n"
        )
    zip_path = tmp_path / f"{bundle_name}.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return zip_path


def test_install_minimal_creates_ecosystem_only(tmp_path):
    """Happy path: ecosystem + agents via service layer, no full seeder."""
    from modules.export.ecosystem_round_trip import EcosystemRoundTripDriver

    bundle = _make_minimal_bundle(tmp_path, slug="demo")

    fake_eco_service = MagicMock()
    fake_eco_service.upsert_by_slug.return_value = SimpleNamespace(
        success=True,
        entity=SimpleNamespace(id=42, slug="demo", name="Demo"),
        error=None,
    )

    fake_agent_service = MagicMock()
    fake_agent_service.upsert_by_slug.return_value = SimpleNamespace(
        success=True, entity=SimpleNamespace(id=1), error=None,
    )

    with patch(
        "modules.services.entity_management.EcosystemService",
        return_value=fake_eco_service,
    ), patch(
        "modules.services.entity_management.AgentService",
        return_value=fake_agent_service,
    ):
        driver = EcosystemRoundTripDriver(db=MagicMock())
        result = driver.install_minimal(str(bundle))

    assert result.success
    assert result.ecosystem_id == 42
    assert result.ecosystem_slug == "demo"
    assert result.agents_created == 2
    # EcosystemService was called once with the slug/name from the YAML.
    fake_eco_service.upsert_by_slug.assert_called_once()
    eco_kwargs = fake_eco_service.upsert_by_slug.call_args.kwargs
    assert eco_kwargs["slug"] == "demo"
    assert eco_kwargs["name"] == "Demo"


def test_install_minimal_missing_bundle_returns_error(tmp_path):
    from modules.export.ecosystem_round_trip import EcosystemRoundTripDriver

    driver = EcosystemRoundTripDriver(db=MagicMock())
    result = driver.install_minimal(str(tmp_path / "missing.zip"))
    assert result.success is False
    assert any("not found" in e for e in result.errors), result.errors


def test_install_minimal_ecosystem_upsert_failure_stops(tmp_path):
    """When the ecosystem upsert fails, agents are NOT attempted."""
    from modules.export.ecosystem_round_trip import EcosystemRoundTripDriver

    bundle = _make_minimal_bundle(tmp_path, slug="conflict")

    fake_eco_service = MagicMock()
    fake_eco_service.upsert_by_slug.return_value = SimpleNamespace(
        success=False, entity=None,
        error="Ecosystem name already exists",
    )

    fake_agent_service = MagicMock()

    with patch(
        "modules.services.entity_management.EcosystemService",
        return_value=fake_eco_service,
    ), patch(
        "modules.services.entity_management.AgentService",
        return_value=fake_agent_service,
    ):
        driver = EcosystemRoundTripDriver(db=MagicMock())
        result = driver.install_minimal(str(bundle))

    assert result.success is False
    assert any("ecosystem upsert failed" in e for e in result.errors), result.errors
    # Agent service was never constructed -- ecosystem failure short-circuited.
    fake_agent_service.upsert_by_slug.assert_not_called()


def test_install_minimal_agent_failure_warns_not_errors(tmp_path):
    """A single agent upsert failure warns; the ecosystem still ships."""
    from modules.export.ecosystem_round_trip import EcosystemRoundTripDriver

    bundle = _make_minimal_bundle(tmp_path, slug="partial", agents=("alpha", "beta"))

    fake_eco_service = MagicMock()
    fake_eco_service.upsert_by_slug.return_value = SimpleNamespace(
        success=True,
        entity=SimpleNamespace(id=99, slug="partial", name="Partial"),
        error=None,
    )

    fake_agent_service = MagicMock()
    fake_agent_service.upsert_by_slug.side_effect = [
        SimpleNamespace(success=True, entity=SimpleNamespace(id=1), error=None),
        SimpleNamespace(
            success=False, entity=None,
            error="Agent slug 'beta' already exists",
        ),
    ]

    with patch(
        "modules.services.entity_management.EcosystemService",
        return_value=fake_eco_service,
    ), patch(
        "modules.services.entity_management.AgentService",
        return_value=fake_agent_service,
    ):
        driver = EcosystemRoundTripDriver(db=MagicMock())
        result = driver.install_minimal(str(bundle))

    assert result.success is True   # ecosystem still landed
    assert result.agents_created == 1
    assert any("beta" in w for w in result.warnings), result.warnings


def test_install_minimal_calls_renamer_when_target_slug_provided(tmp_path):
    """target_slug -> rewrite the bundle via rename_ecosystem_slug_in_bundle."""
    from modules.export.ecosystem_round_trip import EcosystemRoundTripDriver

    bundle = _make_minimal_bundle(tmp_path, slug="orig")
    renamed = tmp_path / "renamed.zip"
    # Make the renamed zip a real (different) bundle so install_minimal can read it.
    renamed_bundle = _make_minimal_bundle(tmp_path, slug="cloned")
    renamed_bundle.rename(renamed)

    fake_eco_service = MagicMock()
    fake_eco_service.upsert_by_slug.return_value = SimpleNamespace(
        success=True,
        entity=SimpleNamespace(id=77, slug="cloned", name="Cloned"),
        error=None,
    )
    fake_agent_service = MagicMock()
    fake_agent_service.upsert_by_slug.return_value = SimpleNamespace(
        success=True, entity=SimpleNamespace(id=1), error=None,
    )

    with patch(
        "modules.export.ecosystem_round_trip.rename_ecosystem_slug_in_bundle",
        return_value=renamed,
    ) as rename_fn, patch(
        "modules.services.entity_management.EcosystemService",
        return_value=fake_eco_service,
    ), patch(
        "modules.services.entity_management.AgentService",
        return_value=fake_agent_service,
    ):
        driver = EcosystemRoundTripDriver(db=MagicMock())
        result = driver.install_minimal(str(bundle), target_slug="cloned")

    assert result.success
    rename_fn.assert_called_once()


def test_cli_parser_install_minimal_action():
    from modules.export.ecosystem_round_trip import _build_argument_parser

    args = _build_argument_parser().parse_args(
        [
            "--action", "install_minimal",
            "--bundle-path", "/tmp/foo.zip",
            "--target-slug", "clone",
        ]
    )
    assert args.action == "install_minimal"
    assert args.target_slug == "clone"


def test_cli_main_rejects_install_minimal_without_bundle_path():
    from modules.export.ecosystem_round_trip import main

    with patch("modules.database.SessionLocal") as sess_cls:
        sess_cls.return_value = MagicMock()
        rc = main(["--action", "install_minimal"])
    assert rc == 2

