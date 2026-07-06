#!/usr/bin/env python3
"""
Snapshot every active tenant ecosystem to a timestamped directory.

Designed to be called by the Go CLI reset flow BEFORE the destructive
DB wipe — so that baselines, memories, degradation history, eval
results, and timeline events survive the reset cycle.

Run (inside api container):
    python scripts/snapshot/snapshot_all_tenants.py

Environment Variables:
    SNAPSHOT_OUTPUT_DIR           — root output dir.
                                    Default: imports/snapshots/<timestamp>/
    SNAPSHOT_ECOSYSTEMS           — comma-separated slug allowlist.
                                    Default: every active ecosystem.
    SNAPSHOT_EXCLUDE_SECTIONS     — comma-separated section names to skip
                                    (e.g., 'timeline_events,memories').
                                    Default: none (export everything).
    SNAPSHOT_SIGN                 — 'true' (default) / 'false'. Set 'false'
                                    only for local dev where keys are absent.
    SNAPSHOT_SIGNER_NAME          — override signer identity string.

Exit codes:
    0  all ecosystems exported cleanly
    1  at least one ecosystem failed; see logs.
       Partial directory is preserved for inspection.
    2  preflight failure (no ecosystems matched filter, output dir unwritable).
"""

from __future__ import annotations

import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional


logger = logging.getLogger(__name__)


def _parse_bool_env(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _parse_list_env(name: str) -> List[str]:
    raw = os.environ.get(name, "")
    return [x.strip() for x in raw.split(",") if x.strip()]


def _resolve_output_dir() -> Path:
    explicit = os.environ.get("SNAPSHOT_OUTPUT_DIR")
    if explicit:
        return Path(explicit)
    # Default: imports/snapshots/<timestamp>/
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    repo_root = Path(__file__).resolve().parent.parent.parent
    return repo_root / "imports" / "snapshots" / timestamp


def _resolve_ecosystems(allowlist: List[str]) -> List[str]:
    """Return the slugs to snapshot."""
    from modules.database import AdminSessionLocal
    from modules.models import Ecosystem

    db = AdminSessionLocal()
    try:
        q = db.query(Ecosystem).filter(Ecosystem.is_active == True)
        rows = q.all()
    finally:
        db.close()

    slugs = [e.slug for e in rows]
    if allowlist:
        # Preserve the user's order; warn about unknowns.
        known = set(slugs)
        kept = [s for s in allowlist if s in known]
        unknown = [s for s in allowlist if s not in known]
        if unknown:
            logger.warning(
                "SNAPSHOT_ECOSYSTEMS requested slugs that don't exist or "
                "aren't active: %s", unknown
            )
        return kept
    return slugs


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    output_root = _resolve_output_dir()
    allowlist = _parse_list_env("SNAPSHOT_ECOSYSTEMS")
    exclude_sections = _parse_list_env("SNAPSHOT_EXCLUDE_SECTIONS")
    sign = _parse_bool_env("SNAPSHOT_SIGN", default=True)
    signer_name = os.environ.get(
        "SNAPSHOT_SIGNER_NAME",
        "LaborForge Platform <platform@laborforge.com>",
    )

    try:
        ecosystems = _resolve_ecosystems(allowlist)
    except Exception:
        logger.exception("Could not resolve ecosystem list")
        return 2

    if not ecosystems:
        logger.error(
            "No ecosystems to snapshot. Allowlist=%s — nothing matched.",
            allowlist,
        )
        return 2

    try:
        output_root.mkdir(parents=True, exist_ok=True)
    except Exception:
        logger.exception("Output dir %s is not writable", output_root)
        return 2

    from modules.export.tenant_state_export import (
        DEFAULT_SECTIONS,
        export_tenant_state,
    )

    include = [s for s in DEFAULT_SECTIONS if s not in set(exclude_sections)]

    logger.info(
        "Snapshotting %d ecosystems -> %s (include=%s, sign=%s)",
        len(ecosystems), output_root, include, sign,
    )

    failures: List[str] = []
    for slug in ecosystems:
        try:
            result = export_tenant_state(
                slug,
                output_root,
                include=include,
                sign=sign,
                signer_name=signer_name,
            )
            logger.info(
                "  OK  %-24s bytes=%d sections=%s",
                slug, result.bytes_written, result.sections,
            )
        except Exception as e:
            failures.append(slug)
            logger.exception("FAIL %s: %s", slug, e)

    # Write a top-level MANIFEST.json summarizing the run so restore
    # scripts can find every package in one place.
    summary = {
        "snapshot_root": str(output_root),
        "taken_at": datetime.now(timezone.utc).isoformat(),
        "ecosystems_attempted": ecosystems,
        "ecosystems_succeeded": [s for s in ecosystems if s not in failures],
        "ecosystems_failed": failures,
        "excluded_sections": exclude_sections,
    }
    import json as _json
    (output_root / "SNAPSHOT_RUN.json").write_text(
        _json.dumps(summary, indent=2),
        encoding="utf-8",
    )

    if failures:
        logger.error(
            "Snapshot completed with %d/%d failures: %s",
            len(failures), len(ecosystems), failures,
        )
        return 1

    logger.info(
        "Snapshot SUCCESS: %d ecosystems -> %s",
        len(ecosystems), output_root,
    )
    # Print the path to stdout so callers (Go CLI, shell) can capture
    # it for the subsequent restore step. This is the ONE line of
    # non-log output — everything else goes through logging.
    print(str(output_root))
    return 0


if __name__ == "__main__":
    sys.exit(main())
