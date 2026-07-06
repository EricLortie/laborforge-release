#!/usr/bin/env python3
"""
Restore every tenant snapshot found in a directory.

Intended to be called by the Go CLI reset flow AFTER the seed step,
so baselines / memories / eval results present in the pre-reset
snapshot are re-pinned into the fresh DB.

Run (inside api container):
    SNAPSHOT_INPUT_DIR=/path/to/snapshots/<timestamp> \\
    python scripts/snapshot/restore_all_tenants.py

Environment Variables:
    SNAPSHOT_INPUT_DIR            — root directory containing one or more
                                    tenant-state packages. REQUIRED.
                                    Accepts either a specific timestamped
                                    dir or the parent (will find every
                                    tenant-state package recursively).
    SNAPSHOT_MODE                 — 'restore' (default) or 'migrate'.
    SNAPSHOT_VERIFY_SIGNATURE     — 'true' (default) / 'false'. Set 'false'
                                    only for local dev.
    SNAPSHOT_FORCE_SCHEMA_MISMATCH — 'true' / 'false' (default). Override
                                    the schema-version gate; read the
                                    migration diff first.
    SNAPSHOT_OVERWRITE_EXISTING   — 'true' / 'false' (default). Force
                                    in-place UPDATE where supported.
    SNAPSHOT_INCLUDE_ECOSYSTEMS   — comma-separated slug allowlist for
                                    partial restores.

Exit codes:
    0  every package restored successfully
    1  at least one package failed; logs have the detail
    2  preflight failure (input dir missing, no packages found)
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import List


logger = logging.getLogger(__name__)


def _parse_bool_env(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _parse_list_env(name: str) -> List[str]:
    raw = os.environ.get(name, "")
    return [x.strip() for x in raw.split(",") if x.strip()]


def _find_packages(root: Path) -> List[Path]:
    """Locate every tenant-state package under ``root``.

    A package is a directory containing a manifest.json with
    ``package_type == 'tenant-state'``. We scan with rglob so the
    caller can point at either:
      - a specific snapshot dir (one package), or
      - a parent containing multiple snapshot dirs (many packages).
    """
    import json

    found: List[Path] = []
    for manifest in root.rglob("manifest.json"):
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except Exception:
            continue
        if data.get("package_type") == "tenant-state":
            found.append(manifest.parent)
    return sorted(found)


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    input_dir = os.environ.get("SNAPSHOT_INPUT_DIR")
    if not input_dir:
        logger.error("SNAPSHOT_INPUT_DIR is required")
        return 2
    input_path = Path(input_dir)
    if not input_path.exists():
        logger.error("SNAPSHOT_INPUT_DIR %s does not exist", input_path)
        return 2

    packages = _find_packages(input_path)
    if not packages:
        logger.error("No tenant-state packages found under %s", input_path)
        return 2

    mode = os.environ.get("SNAPSHOT_MODE", "restore")
    verify_signature = _parse_bool_env("SNAPSHOT_VERIFY_SIGNATURE", default=True)
    force_schema_mismatch = _parse_bool_env("SNAPSHOT_FORCE_SCHEMA_MISMATCH", default=False)
    overwrite_existing = _parse_bool_env("SNAPSHOT_OVERWRITE_EXISTING", default=False)
    include_slugs = set(_parse_list_env("SNAPSHOT_INCLUDE_ECOSYSTEMS"))

    from modules.export.tenant_state_import import (
        TenantStateImportError,
        import_tenant_state,
    )
    from modules.import_package.reader import TenantStatePackageReader

    logger.info(
        "Restoring %d snapshot packages from %s (mode=%s, verify_sig=%s, "
        "force_schema=%s, overwrite=%s, include=%s)",
        len(packages), input_path, mode, verify_signature,
        force_schema_mismatch, overwrite_existing,
        sorted(include_slugs) if include_slugs else "all",
    )

    failures: List[str] = []
    for pkg in packages:
        try:
            peek = TenantStatePackageReader(pkg)
            slug = peek.source_ecosystem_slug
        except Exception as e:
            logger.exception("Could not read manifest at %s: %s", pkg, e)
            failures.append(str(pkg))
            continue

        if include_slugs and slug not in include_slugs:
            logger.info("  skip %-24s (not in include list)", slug)
            continue

        try:
            result = import_tenant_state(
                pkg,
                mode=mode,
                verify_signature=verify_signature,
                force_schema_mismatch=force_schema_mismatch,
                overwrite_existing=overwrite_existing,
            )
            logger.info(
                "  OK   %-24s restored=%s skipped=%s",
                slug, result.rows_restored, result.rows_skipped,
            )
            for w in result.warnings:
                logger.warning("    WARN: %s", w)
        except TenantStateImportError as e:
            logger.error("FAIL %s: %s", slug, e)
            failures.append(slug)
        except Exception:
            logger.exception("FAIL %s: unexpected", slug)
            failures.append(slug)

    if failures:
        logger.error(
            "Restore completed with %d failures: %s",
            len(failures), failures,
        )
        return 1

    logger.info("Restore SUCCESS: %d packages", len(packages))
    return 0


if __name__ == "__main__":
    sys.exit(main())
