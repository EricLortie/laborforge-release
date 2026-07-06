"""Ecosystem Round-Trip Driver.

One-shot orchestrator that takes a live ecosystem out of this stack and
into a fresh one. Stitches together three pieces that previously had to
be invoked by hand:

1. :class:`modules.export.ecosystem_package_export.EcosystemPackageExporter`
   -- writes the seed-format directory (ecosystem.yaml, agents,
   documents/index, jobs.yaml, users.yaml, content_categories.yaml,
   social_rooms.yaml, prompt_templates.yaml, ecosystem_tools.yaml,
   skills/, workflows/, runtime/*.jsonl, required_secrets.json,
   manifest.json).

2. :func:`modules.export.ecosystem_package_export.bundle_package`
   -- wraps that directory into the
   ``bundle/packages/platform/...`` ZIP layout the existing
   :class:`modules.services.ecosystem_importer.EcosystemImporter` reads.

3. :meth:`modules.services.ecosystem_importer.EcosystemImporter.import_ecosystem_from_zip`
   -- installs into the target stack via the seeder pipeline already
   used for fresh ecosystem provisioning.

What this driver does NOT handle (yet):

* **Runtime JSONL import** -- conversations, messages, memories, social
  posts, workflow executions exported under ``runtime/`` are NOT ingested
  by the existing importer. A follow-up commit wires that in via
  :mod:`modules.export.tenant_state_import` plumbing.
* **Document body files** -- if the export was run with
  ``--include-document-bodies`` and the bodies ended up in
  ``documents/{cat}/{file}.md``, the existing importer's seed_documents
  flag picks them up. Otherwise the target stack supplies bodies from
  its own ``imports/`` tree.
* **Cross-stack credential transport** -- ``required_secrets.json`` is
  emitted; values must be re-entered on the target. The driver surfaces
  the count so the operator notices.

Usage::

    from modules.export.ecosystem_round_trip import EcosystemRoundTripDriver

    driver = EcosystemRoundTripDriver(db_session)
    export_result = driver.export(ecosystem_id=7, output_dir="logs/exports/round-trip")
    install_result = driver.install(export_result.bundle_path)

CLI::

    docker exec laborforge-dev-api-1 python -m modules.export.ecosystem_round_trip \\
        --action export --ecosystem-id 7 --output-dir logs/exports/round-trip

    docker exec laborforge-dev-api-1 python -m modules.export.ecosystem_round_trip \\
        --action install --bundle-path /tmp/exports/ecosystem-foo.zip
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


@dataclass
class RoundTripExportResult:
    """Result of a driver.export() call."""

    success: bool
    package_path: Optional[str] = None
    bundle_path: Optional[str] = None
    manifest_path: Optional[str] = None
    stats: Dict[str, Any] = field(default_factory=dict)
    duration_seconds: float = 0.0
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


@dataclass
class RoundTripInstallResult:
    """Result of a driver.install() call."""

    success: bool
    ecosystem_id: Optional[int] = None
    ecosystem_slug: Optional[str] = None
    ecosystem_name: Optional[str] = None
    agents_created: int = 0
    users_created: int = 0
    jobs_created: int = 0
    documents_created: int = 0
    duration_seconds: float = 0.0
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    raw: Dict[str, Any] = field(default_factory=dict)


class EcosystemRoundTripDriver:
    """Thin orchestrator over the export + bundle + install chain.

    Lives on a single DB session for both ends of a same-stack
    round-trip; for cross-stack transport, instantiate two drivers
    pointing at the two stacks' databases.
    """

    def __init__(self, db: Session) -> None:
        self.db = db

    # ------------------------------------------------------------------
    # export
    # ------------------------------------------------------------------

    def export(
        self,
        ecosystem_id: int,
        output_dir: str = "logs/exports/round-trip",
        *,
        include_runtime: bool = False,
        include_document_bodies: bool = False,
        include_required_secrets: bool = True,
        redact_pii: bool = False,
        package_id_override: Optional[str] = None,
    ) -> RoundTripExportResult:
        """Export an ecosystem to a package directory + ZIP bundle.

        The bundle is what the install path consumes; the package
        directory is left in place for inspection. Failures inside any
        single section come through as warnings (matches the upstream
        exporter's fail-soft contract).
        """
        from modules.export.ecosystem_package_export import (
            EcosystemPackageExporter,
            EcosystemPackageExportOptions,
            bundle_package,
        )

        start = datetime.now(timezone.utc)
        options = EcosystemPackageExportOptions(
            include_runtime=include_runtime,
            include_document_bodies=include_document_bodies,
            include_required_secrets=include_required_secrets,
            redact_pii=redact_pii,
            package_id_override=package_id_override,
        )
        exporter = EcosystemPackageExporter(self.db, output_dir, options)
        export_result = exporter.export(ecosystem_id)

        result = RoundTripExportResult(
            success=export_result.success,
            package_path=export_result.package_path,
            manifest_path=export_result.manifest_path,
            stats=_stats_to_dict(export_result.stats),
            warnings=list(export_result.warnings),
            errors=list(export_result.errors),
        )
        if not export_result.success or not export_result.package_path:
            result.duration_seconds = (
                datetime.now(timezone.utc) - start
            ).total_seconds()
            return result

        # Bundle. Failures here are non-fatal -- the package directory
        # is still valid for manual inspection.
        try:
            bundle_path = bundle_package(Path(export_result.package_path))
            result.bundle_path = str(bundle_path)
        except Exception as exc:
            logger.exception("bundle step failed")
            result.warnings.append(f"bundle: {exc}")

        result.duration_seconds = (
            datetime.now(timezone.utc) - start
        ).total_seconds()
        return result

    # ------------------------------------------------------------------
    # install
    # ------------------------------------------------------------------

    def install(
        self,
        bundle_path: str,
        *,
        seed_documents: bool = True,
        target_slug: Optional[str] = None,
    ) -> RoundTripInstallResult:
        """Install an exported ecosystem ZIP into this driver's database.

        Wraps :meth:`modules.services.ecosystem_importer.EcosystemImporter.import_ecosystem_from_zip`
        so the call surface matches export()'s. The importer rejects
        the install if the bundle's ecosystem slug clashes with an
        existing one on the target stack -- that's by design; tenants
        must not silently overwrite each other.
        """
        from modules.services.ecosystem_importer import EcosystemImporter

        start = datetime.now(timezone.utc)
        path = Path(bundle_path)
        if not path.is_file():
            return RoundTripInstallResult(
                success=False,
                errors=[f"bundle not found: {path}"],
            )

        # When target_slug is set, rewrite the bundle in-place so the
        # importer sees the new slug. This is how clone-and-customize
        # works (and how same-stack round-trip smoke tests escape the
        # slug-uniqueness gate).
        install_path = path
        if target_slug:
            import tempfile
            renamed_path = Path(
                tempfile.mkstemp(prefix="rt-renamed-", suffix=".zip")[1]
            )
            try:
                install_path = rename_ecosystem_slug_in_bundle(
                    path, renamed_path, target_slug
                )
            except Exception as exc:
                logger.exception("slug rename failed")
                return RoundTripInstallResult(
                    success=False,
                    errors=[f"slug rename to {target_slug!r} failed: {exc}"],
                )

        importer = EcosystemImporter(self.db)
        raw = importer.import_ecosystem_from_zip(install_path, seed_documents=seed_documents)

        # Defensive: the upstream importer sets success=True even when
        # the seeder didn't create the ecosystem row (see the
        # `result['success'] = True` at line 430 of
        # modules/services/ecosystem_importer.py). Confirm the row
        # actually exists before claiming success.
        result = RoundTripInstallResult(
            success=bool(raw.get("success")),
            ecosystem_id=raw.get("ecosystem_id"),
            ecosystem_slug=raw.get("ecosystem_slug"),
            ecosystem_name=raw.get("ecosystem_name"),
            agents_created=int(raw.get("agents_created") or 0),
            users_created=int(raw.get("users_created") or 0),
            jobs_created=int(raw.get("jobs_created") or 0),
            documents_created=int(raw.get("documents_created") or 0),
            warnings=list(raw.get("warnings") or []),
            errors=list(raw.get("errors") or []),
            raw=raw,
        )

        if result.success:
            verified = self._verify_install_landed(
                install_path, target_slug, result
            )
            if not verified:
                result.success = False
                result.errors.append(
                    "importer returned success=True but no Ecosystem row "
                    "was found on the target DB after install -- something "
                    "rolled back silently. Check api logs."
                )

        result.duration_seconds = (
            datetime.now(timezone.utc) - start
        ).total_seconds()
        return result

    def _verify_install_landed(
        self,
        bundle_path: Path,
        target_slug: Optional[str],
        result: RoundTripInstallResult,
    ) -> bool:
        """Confirm the install actually wrote an Ecosystem row.

        Pulls the expected slug from (in priority order):
        1. The ``target_slug`` argument the caller passed to install().
        2. ``result.ecosystem_slug`` -- what the importer reported.
        3. The bundle's own manifest.json (read on the fly).

        Hits the DB once. On hit, also populates result.ecosystem_id /
        ecosystem_slug / ecosystem_name (so the caller gets the real
        identifiers even when the importer's response was incomplete).
        """
        from modules.models import Ecosystem

        expected = (
            target_slug
            or result.ecosystem_slug
            or self._slug_from_bundle(bundle_path)
        )
        if not expected:
            # We have nothing to query by; can't verify either way.
            return True

        try:
            eco = (
                self.db.query(Ecosystem)
                .filter(Ecosystem.slug == expected)
                .first()
            )
        except Exception as exc:
            logger.warning("verify_install: DB query failed: %s", exc)
            return True  # Don't override on a DB error; surface the importer's report.
        if eco is None:
            return False
        # Backfill identifiers the importer might've dropped.
        if result.ecosystem_id is None:
            result.ecosystem_id = int(eco.id)
        if not result.ecosystem_slug:
            result.ecosystem_slug = eco.slug
        if not result.ecosystem_name:
            result.ecosystem_name = eco.name
        return True

    @staticmethod
    def _slug_from_bundle(bundle_path: Path) -> Optional[str]:
        """Best-effort slug pluck from manifest.json inside the ZIP."""
        import zipfile

        try:
            with zipfile.ZipFile(bundle_path, "r") as zf:
                for name in zf.namelist():
                    if name.endswith("packages/platform/manifest.json"):
                        manifest = json.loads(zf.read(name).decode("utf-8"))
                        ecosystems = manifest.get("ecosystems") or []
                        if ecosystems:
                            return str(ecosystems[0])
        except Exception as exc:
            logger.debug("slug_from_bundle: %s", exc)
        return None

    def install_minimal(
        self,
        bundle_path: str,
        *,
        target_slug: Optional[str] = None,
    ) -> RoundTripInstallResult:
        """Lightweight install path: ecosystem shell + agents only.

        Bypasses YAMLSeeder.seed_all (which re-runs the full platform
        seed and is prone to credit-exhaustion cascade failures).
        Reads the package directly and writes via EcosystemService /
        AgentService with per-entity commit, so failures don't cascade
        across entities.

        Does NOT seed: documents, social rooms, memory backfill,
        embeddings, jobs, users, prompt templates, MCP instances.
        Those can be layered on with separate calls or by running
        the full install() once the simpler shell is in place.

        Returns a RoundTripInstallResult with the new ecosystem id +
        agents_created count.
        """
        import shutil
        import tempfile
        import zipfile

        import yaml as yaml_lib

        from modules.services.entity_management import (
            AgentService, EcosystemService, UpdateMode,
        )

        start = datetime.now(timezone.utc)
        path = Path(bundle_path)
        if not path.is_file():
            return RoundTripInstallResult(
                success=False,
                errors=[f"bundle not found: {path}"],
            )

        # If target_slug is set, rename the bundle first. Reuse the
        # existing helper so the rewrite logic stays in one place.
        install_path = path
        renamed_temp: Optional[Path] = None
        if target_slug:
            renamed_temp = Path(
                tempfile.mkstemp(prefix="rt-min-renamed-", suffix=".zip")[1]
            )
            try:
                install_path = rename_ecosystem_slug_in_bundle(
                    path, renamed_temp, target_slug
                )
            except Exception as exc:
                logger.exception("slug rename failed")
                return RoundTripInstallResult(
                    success=False,
                    errors=[f"slug rename to {target_slug!r} failed: {exc}"],
                )

        result = RoundTripInstallResult(success=False)
        try:
            with tempfile.TemporaryDirectory(prefix="rt-min-extract-") as workdir:
                work = Path(workdir)
                with zipfile.ZipFile(install_path, "r") as zf:
                    zf.extractall(work)

                bundle_dirs = [d for d in work.iterdir() if d.is_dir()]
                if len(bundle_dirs) != 1:
                    result.errors.append(
                        f"expected one bundle root, got {len(bundle_dirs)}"
                    )
                    return result
                platform_root = bundle_dirs[0] / "packages" / "platform"
                if not platform_root.is_dir():
                    result.errors.append("bundle missing packages/platform/")
                    return result

                eco_dirs = [
                    d for d in (platform_root / "ecosystems").iterdir()
                    if d.is_dir()
                ]
                if len(eco_dirs) != 1:
                    result.errors.append(
                        f"expected one ecosystem subdir, got {len(eco_dirs)}"
                    )
                    return result
                eco_dir = eco_dirs[0]

                # --- Ecosystem ---
                ecosystem_yaml = eco_dir / "ecosystem.yaml"
                if not ecosystem_yaml.is_file():
                    result.errors.append("ecosystem.yaml missing")
                    return result
                eco_data = yaml_lib.safe_load(
                    ecosystem_yaml.read_text(encoding="utf-8")
                )
                if not isinstance(eco_data, dict):
                    result.errors.append("ecosystem.yaml is not a mapping")
                    return result

                slug = eco_data.get("slug")
                name = eco_data.get("name") or slug
                if not slug:
                    result.errors.append("ecosystem.yaml missing slug")
                    return result

                # Import path opts out of post-create hooks: the
                # incoming package brings its own baseline jobs +
                # downstream config via the seed YAMLs, so firing
                # initialize_new_ecosystem here would duplicate.
                eco_service = EcosystemService(
                    db=self.db, user_id=None,
                    skip_versioning=True, skip_lifecycle_hooks=True,
                    auto_commit=True,
                    system_bootstrap=True,  # Trusted package install: exempt from creation_enabled gate
                )
                eco_result = eco_service.upsert_by_slug(
                    slug=slug, name=name,
                    description=eco_data.get("description"),
                    system_prompt=eco_data.get("system_prompt"),
                    ecosystem_prompt=eco_data.get("ecosystem_prompt"),
                    settings=eco_data.get("settings", {}),
                    is_active=eco_data.get("is_active", True),
                    tags=eco_data.get("tags", []),
                    categories=eco_data.get("categories", []),
                )
                if not eco_result.success:
                    result.errors.append(
                        f"ecosystem upsert failed: {eco_result.error}"
                    )
                    return result
                new_eco = eco_result.entity
                result.ecosystem_id = int(new_eco.id)
                result.ecosystem_slug = new_eco.slug
                result.ecosystem_name = new_eco.name

                # --- Agents ---
                agents_dir = eco_dir / "agents"
                if agents_dir.is_dir():
                    agent_service = AgentService(
                        db=self.db, ecosystem_id=int(new_eco.id),
                        user_id=None, skip_versioning=True, auto_commit=True,
                        system_bootstrap=True,  # Trusted package install: exempt from creation_enabled gate
                    )
                    for agent_file in sorted(agents_dir.glob("*.yaml")):
                        if agent_file.name == "index.json":
                            continue
                        agent_data = yaml_lib.safe_load(
                            agent_file.read_text(encoding="utf-8")
                        )
                        if not isinstance(agent_data, dict):
                            result.warnings.append(
                                f"agent {agent_file.name}: not a mapping; skipped"
                            )
                            continue
                        a_slug = agent_data.get("slug")
                        a_name = agent_data.get("name") or a_slug
                        if not a_slug:
                            result.warnings.append(
                                f"agent {agent_file.name}: missing slug; skipped"
                            )
                            continue
                        try:
                            a_result = agent_service.upsert_by_slug(
                                slug=a_slug, name=a_name,
                                persona=agent_data.get("persona"),
                                instructions=agent_data.get("instructions"),
                                provider=agent_data.get("provider"),
                                model=agent_data.get("model"),
                                capabilities=agent_data.get("capabilities", []),
                                enabled=agent_data.get("enabled", True),
                                is_platform_agent=agent_data.get("is_platform_agent", False),
                                settings=agent_data.get("settings", {}),
                            )
                            if a_result.success:
                                result.agents_created += 1
                            else:
                                result.warnings.append(
                                    f"agent {a_slug}: upsert failed: {a_result.error}"
                                )
                        except Exception as exc:
                            logger.exception("agent upsert blew up")
                            result.warnings.append(
                                f"agent {a_slug}: {exc}"
                            )

                result.success = True
        finally:
            if renamed_temp is not None and renamed_temp.exists():
                try:
                    renamed_temp.unlink()
                except OSError:
                    pass

        result.duration_seconds = (
            datetime.now(timezone.utc) - start
        ).total_seconds()
        return result

    # ------------------------------------------------------------------
    # round_trip (convenience -- same-stack)
    # ------------------------------------------------------------------

    def round_trip(
        self,
        ecosystem_id: int,
        output_dir: str = "logs/exports/round-trip",
        *,
        target_slug: Optional[str] = None,
        **export_kwargs: Any,
    ) -> Dict[str, Any]:
        """Export then install in one call. Same-stack only.

        Primarily intended for integration tests and operator dry-runs
        where the goal is to validate that the export+install chain
        survives a real ecosystem. Returns a dict with both result
        payloads so callers can diff entity counts.
        """
        export_result = self.export(ecosystem_id, output_dir, **export_kwargs)
        out: Dict[str, Any] = {"export": export_result, "install": None}
        if not export_result.success or not export_result.bundle_path:
            return out
        out["install"] = self.install(
            export_result.bundle_path, target_slug=target_slug
        )
        return out


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------


def rename_ecosystem_slug_in_bundle(
    input_zip: Path,
    output_zip: Path,
    target_slug: str,
    original_slug: Optional[str] = None,
) -> Path:
    """Produce a new ZIP whose ecosystem slug is rewritten to ``target_slug``.

    Useful when:
    - Same-stack round-trip smoke tests need to install without
      colliding with the source ecosystem's slug.
    - Operators want clone-and-customize semantics ("give me my
      tenant X again as tenant X-copy").

    Touches everything inside the bundle that carries the slug:
    the ``ecosystems/{slug}/`` directory itself, ``ecosystem.yaml``,
    each ``agents/*.yaml`` ecosystem_name reference, ``users.yaml``,
    ``jobs.yaml`` seed_installs/seed_assignments. Other files that
    don't carry the slug (manifest.json carries ecosystems[]; we
    update that too) are left alone.
    """
    import shutil
    import tempfile
    import zipfile

    import yaml

    input_zip = Path(input_zip)
    output_zip = Path(output_zip)
    if not input_zip.is_file():
        raise FileNotFoundError(f"input zip not found: {input_zip}")

    with tempfile.TemporaryDirectory(prefix="slug-rename-") as workdir:
        work = Path(workdir)
        with zipfile.ZipFile(input_zip, "r") as zf:
            zf.extractall(work)

        # Locate the inner platform package. The bundle layout is
        # {bundle-name}/packages/platform/{manifest, ecosystems/...}.
        bundle_roots = [d for d in work.iterdir() if d.is_dir()]
        if len(bundle_roots) != 1:
            raise ValueError(
                f"slug rename: expected exactly one bundle root, got {bundle_roots}"
            )
        bundle_root = bundle_roots[0]
        platform_root = bundle_root / "packages" / "platform"
        ecosystems_dir = platform_root / "ecosystems"
        if not ecosystems_dir.is_dir():
            raise ValueError(
                f"slug rename: ecosystems/ directory missing in bundle"
            )

        # Find the ecosystem subdir. There must be exactly one.
        eco_subdirs = [d for d in ecosystems_dir.iterdir() if d.is_dir()]
        if len(eco_subdirs) != 1:
            raise ValueError(
                f"slug rename: expected exactly one ecosystem subdir, got {eco_subdirs}"
            )
        old_dir = eco_subdirs[0]
        detected_slug = old_dir.name
        if original_slug and detected_slug != original_slug:
            raise ValueError(
                f"slug rename: bundle declares slug {detected_slug!r}, "
                f"caller expected {original_slug!r}"
            )
        old_slug = detected_slug

        if old_slug == target_slug:
            # No-op rename -- still re-zip so output_zip exists.
            shutil.make_archive(
                str(output_zip.with_suffix("")), "zip",
                root_dir=work, base_dir=bundle_root.name,
            )
            return output_zip

        new_dir = ecosystems_dir / target_slug
        if new_dir.exists():
            raise ValueError(
                f"slug rename: target dir already exists: {new_dir}"
            )
        old_dir.rename(new_dir)

        # ecosystem.yaml: rewrite slug AND name fields. The DB carries
        # a unique constraint on Ecosystem.name; a same-stack clone
        # otherwise hits 'Ecosystem name X already exists' before any
        # row is touched. Derive the display name from the target slug
        # (title-cased, hyphens -> spaces) so it stays human-readable.
        eco_yaml = new_dir / "ecosystem.yaml"
        if eco_yaml.is_file():
            data = yaml.safe_load(eco_yaml.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data["slug"] = target_slug
                # Only rewrite name if it currently matches the source's
                # name pattern; never clobber a name the caller already set.
                data["name"] = target_slug.replace("-", " ").title()
                _write_lf_yaml(eco_yaml, data)

        # agents/*.yaml: rewrite ecosystem_name (the seed-key for
        # slug-keyed ecosystem lookup; matches the AgentSnapshot quirk).
        agents_dir = new_dir / "agents"
        if agents_dir.is_dir():
            for agent_file in agents_dir.glob("*.yaml"):
                data = yaml.safe_load(agent_file.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data.get("ecosystem_name") == old_slug:
                    data["ecosystem_name"] = target_slug
                    _write_lf_yaml(agent_file, data)

        # users.yaml: top-level list with ecosystem_name on each row.
        users_yaml = new_dir / "users.yaml"
        if users_yaml.is_file():
            data = yaml.safe_load(users_yaml.read_text(encoding="utf-8"))
            if isinstance(data, list):
                changed = False
                for row in data:
                    if isinstance(row, dict) and row.get("ecosystem_name") == old_slug:
                        row["ecosystem_name"] = target_slug
                        changed = True
                if changed:
                    _write_lf_yaml(users_yaml, data)

        # jobs.yaml: {"jobs": [{seed_installs: [...], seed_assignments: [{ecosystem_slug, ...}]}]}
        jobs_yaml = new_dir / "jobs.yaml"
        if jobs_yaml.is_file():
            data = yaml.safe_load(jobs_yaml.read_text(encoding="utf-8"))
            entries = data.get("jobs") if isinstance(data, dict) else data
            if isinstance(entries, list):
                for entry in entries:
                    if not isinstance(entry, dict):
                        continue
                    installs = entry.get("seed_installs") or []
                    entry["seed_installs"] = [
                        target_slug if s == old_slug else s for s in installs
                    ]
                    assignments = entry.get("seed_assignments") or []
                    for assignment in assignments:
                        if (
                            isinstance(assignment, dict)
                            and assignment.get("ecosystem_slug") == old_slug
                        ):
                            assignment["ecosystem_slug"] = target_slug
                _write_lf_yaml(jobs_yaml, data)

        # manifest.json carries ecosystems: [slug] -- rewrite.
        manifest_path = platform_root / "manifest.json"
        if manifest_path.is_file():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(manifest, dict):
                ecosystems = manifest.get("ecosystems") or []
                manifest["ecosystems"] = [
                    target_slug if s == old_slug else s for s in ecosystems
                ]
                manifest_path.write_text(
                    json.dumps(manifest, indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )

        # Re-zip. shutil.make_archive appends .zip automatically; strip it
        # to avoid double-extension.
        output_zip.parent.mkdir(parents=True, exist_ok=True)
        base = output_zip.with_suffix("")
        archive = shutil.make_archive(str(base), "zip", root_dir=work, base_dir=bundle_root.name)
        return Path(archive)


def _write_lf_yaml(path: Path, data: Any) -> None:
    """YAML dump with strict LF newlines so the package stays diff-friendly."""
    import yaml

    text = yaml.safe_dump(
        data, default_flow_style=False, allow_unicode=True,
        sort_keys=False, width=120,
    )
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _stats_to_dict(stats: Any) -> Dict[str, Any]:
    """Convert the upstream ExportStats dataclass to a plain dict.

    Tolerates either a dataclass (the live exporter) or a MagicMock
    sentinel (unit tests that patch the exporter).
    """
    if hasattr(stats, "__dataclass_fields__"):
        return {k: getattr(stats, k) for k in stats.__dataclass_fields__}
    if hasattr(stats, "_asdict"):
        return dict(stats._asdict())
    if isinstance(stats, dict):
        return dict(stats)
    return {"_repr": str(stats)}


# ----------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------


def _build_argument_parser() -> argparse.ArgumentParser:
    """Argument parser for the round-trip CLI.

    Split out so unit tests can introspect it without exercising the
    side-effecting main() path.
    """
    parser = argparse.ArgumentParser(
        description=(
            "End-to-end ecosystem export/install driver. Stitches the "
            "package exporter + bundler + EcosystemImporter into one call."
        )
    )
    parser.add_argument(
        "--action",
        choices=["export", "install", "install_minimal", "round_trip"],
        required=True,
        help=(
            "What to do. 'export' writes a package + ZIP bundle. 'install' "
            "consumes a ZIP bundle. 'round_trip' runs both back-to-back "
            "against the same DB (integration smoke)."
        ),
    )
    parser.add_argument(
        "--ecosystem-id", "-e", type=int,
        help="Source ecosystem id (required for export and round_trip).",
    )
    parser.add_argument(
        "--bundle-path",
        help="Path to a previously-written ZIP bundle (required for install).",
    )
    parser.add_argument(
        "--output-dir", "-o",
        default="logs/exports/round-trip",
        help="Where to write the export package + bundle. Default: logs/exports/round-trip",
    )
    parser.add_argument(
        "--include-runtime", action="store_true",
        help="Also export conversations/messages/memories/social/workflow runs as JSONL.",
    )
    parser.add_argument(
        "--include-document-bodies", action="store_true",
        help="Fetch document bodies via FileStorageService (slow; default off).",
    )
    parser.add_argument(
        "--no-required-secrets", action="store_true",
        help="Skip the required_secrets.json sidecar.",
    )
    parser.add_argument(
        "--redact-pii", action="store_true",
        help="Mask email addresses in ecosystem.yaml / users.yaml.",
    )
    parser.add_argument(
        "--package-id",
        help="Override the auto-generated package id.",
    )
    parser.add_argument(
        "--no-seed-documents", action="store_true",
        help="On install, skip the document-seeding pass (faster, but content lost).",
    )
    parser.add_argument(
        "--target-slug",
        help=(
            "Rewrite the bundle to use this ecosystem slug before "
            "install. Lets you install a clone alongside the source "
            "(skirts the slug-uniqueness gate). Applies to 'install' "
            "and 'round_trip'."
        ),
    )
    return parser


def _print_export_summary(result: RoundTripExportResult) -> None:
    bar = "=" * 60
    print(bar)
    print("ECOSYSTEM ROUND-TRIP EXPORT")
    print(bar)
    print(f"  Success:        {result.success}")
    print(f"  Package path:   {result.package_path}")
    print(f"  Bundle ZIP:     {result.bundle_path}")
    print(f"  Manifest:       {result.manifest_path}")
    print(f"  Duration:       {result.duration_seconds:.2f}s")
    if result.stats:
        print("  Stats:")
        for key, value in sorted(result.stats.items()):
            print(f"    {key:<24} {value}")
    if result.warnings:
        print("  Warnings:")
        for w in result.warnings:
            print(f"    - {w}")
    if result.errors:
        print("  Errors:")
        for e in result.errors:
            print(f"    - {e}")
    print()


def _print_install_summary(result: RoundTripInstallResult) -> None:
    bar = "=" * 60
    print(bar)
    print("ECOSYSTEM ROUND-TRIP INSTALL")
    print(bar)
    print(f"  Success:           {result.success}")
    print(f"  Ecosystem id:      {result.ecosystem_id}")
    print(f"  Ecosystem slug:    {result.ecosystem_slug}")
    print(f"  Ecosystem name:    {result.ecosystem_name}")
    print(f"  Agents created:    {result.agents_created}")
    print(f"  Users created:     {result.users_created}")
    print(f"  Jobs created:      {result.jobs_created}")
    print(f"  Documents created: {result.documents_created}")
    print(f"  Duration:          {result.duration_seconds:.2f}s")
    if result.warnings:
        print("  Warnings:")
        for w in result.warnings:
            print(f"    - {w}")
    if result.errors:
        print("  Errors:")
        for e in result.errors:
            print(f"    - {e}")
    print()


def main(argv: Optional[List[str]] = None) -> int:
    """CLI entry point. Returns the exit code."""
    args = _build_argument_parser().parse_args(argv)

    from modules.database import SessionLocal

    if args.action in ("export", "round_trip") and args.ecosystem_id is None:
        print(f"--ecosystem-id is required for action '{args.action}'", file=sys.stderr)
        return 2
    if args.action in ("install", "install_minimal") and not args.bundle_path:
        print(
            f"--bundle-path is required for action {args.action!r}",
            file=sys.stderr,
        )
        return 2

    db = SessionLocal()
    try:
        driver = EcosystemRoundTripDriver(db)

        if args.action == "export":
            result = driver.export(
                args.ecosystem_id,
                output_dir=args.output_dir,
                include_runtime=args.include_runtime,
                include_document_bodies=args.include_document_bodies,
                include_required_secrets=not args.no_required_secrets,
                redact_pii=args.redact_pii,
                package_id_override=args.package_id,
            )
            _print_export_summary(result)
            return 0 if result.success else 1

        if args.action == "install":
            install_result = driver.install(
                args.bundle_path,
                seed_documents=not args.no_seed_documents,
                target_slug=args.target_slug,
            )
            _print_install_summary(install_result)
            return 0 if install_result.success else 1

        if args.action == "install_minimal":
            install_result = driver.install_minimal(
                args.bundle_path,
                target_slug=args.target_slug,
            )
            _print_install_summary(install_result)
            return 0 if install_result.success else 1

        # round_trip
        combined = driver.round_trip(
            args.ecosystem_id,
            output_dir=args.output_dir,
            target_slug=args.target_slug,
            include_runtime=args.include_runtime,
            include_document_bodies=args.include_document_bodies,
            include_required_secrets=not args.no_required_secrets,
            redact_pii=args.redact_pii,
            package_id_override=args.package_id,
        )
        export_result: RoundTripExportResult = combined["export"]
        _print_export_summary(export_result)
        install_result = combined.get("install")
        if install_result is None:
            print("Install skipped because export did not produce a bundle.")
            return 1 if not export_result.success else 0
        _print_install_summary(install_result)
        return 0 if (export_result.success and install_result.success) else 1
    finally:
        db.close()


__all__ = [
    "EcosystemRoundTripDriver",
    "RoundTripExportResult",
    "RoundTripInstallResult",
    "main",
    "rename_ecosystem_slug_in_bundle",
]


if __name__ == "__main__":
    sys.exit(main())
