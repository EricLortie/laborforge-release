#!/usr/bin/env python
"""Backfill report Summary titles that were stored as raw filenames.

The synthetic report-summary generator used to fall back to the content
filename when a report had no explicit title, so public surfaces headlined
``daily-report-2026-06-22.md`` instead of the report's real H1
("Daily Report: The Lofts"). ``ReportGenerationService._write_synthetic_summary``
now uses the body H1, but rows written before that fix still carry the filename.

This script rewrites those rows. It targets ``generation_method='report_excerpt'``
document/content summaries whose ``title`` is a bare filename-with-extension, and
sets the title to the first heading-ish line of the stored summary excerpt
(falling back to a humanized filename). It runs cross-tenant via
``AdminSessionLocal`` (BYPASSRLS) so no tenant rows are silently skipped.

DRY RUN by default — pass ``--apply`` to commit. Run inside the api container:

    docker exec laborforge-dev-api-1 python scripts/maintenance/backfill_report_summary_titles.py
    docker exec laborforge-dev-api-1 python scripts/maintenance/backfill_report_summary_titles.py --apply
"""
from __future__ import annotations

import argparse
import re
import sys

# Mirrors frontend looksLikeFilename + the FILENAME_EXTENSION_RE there.
FILENAME_EXT_RE = re.compile(
    r"\.(md|markdown|txt|rtf|pdf|docx?|html?|odt|csv|tsv|json|ya?ml)$",
    re.IGNORECASE,
)


def _looks_like_filename(value: str) -> bool:
    return bool(FILENAME_EXT_RE.search((value or "").strip()))


def _humanize_filename(filename: str) -> str:
    base = re.sub(r"\.[^/.]+$", "", filename or "")
    spaced = re.sub(r"[-_]+", " ", base).strip()
    return (spaced.title() or "Report")[:255]


def derive_title(summary_body: str, filename: str) -> str:
    """First heading-ish line of the excerpt → human title; else humanized filename."""
    for line in (summary_body or "").splitlines():
        stripped = line.strip().lstrip("#").strip()
        if stripped and not _looks_like_filename(stripped):
            return stripped[:255]
    return _humanize_filename(filename)


def main() -> int:
    parser = argparse.ArgumentParser(description="Backfill report summary titles.")
    parser.add_argument("--apply", action="store_true", help="Commit changes (default: dry run).")
    parser.add_argument("--limit", type=int, default=0, help="Max rows to rewrite (0 = all).")
    args = parser.parse_args()

    from modules.database import AdminSessionLocal
    from modules.models import Summary

    db = AdminSessionLocal()
    scanned = 0
    changed = 0
    try:
        rows = (
            db.query(Summary)
            .filter(
                Summary.subject_type.in_(("document", "content")),
                Summary.generation_method == "report_excerpt",
            )
            .all()
        )
        for s in rows:
            scanned += 1
            title = (s.title or "").strip()
            if not title or not _looks_like_filename(title):
                continue
            new_title = derive_title(s.summary or "", title)
            if not new_title or new_title == title or _looks_like_filename(new_title):
                continue
            mode = "APPLY" if args.apply else "DRY"
            print(f"[{mode}] Summary id={s.id} eco={s.ecosystem_id}: {title!r} -> {new_title!r}")
            if args.apply:
                s.title = new_title
            changed += 1
            if args.limit and changed >= args.limit:
                break

        if args.apply:
            db.commit()
            print(f"Committed {changed} title rewrites (scanned {scanned}).")
        else:
            print(f"DRY RUN: {changed} of {scanned} rows would change. Re-run with --apply to commit.")
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
