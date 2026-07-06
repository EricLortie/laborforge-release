"""
Backfill ``Summary.extended_data.audit`` for rows created before the
SQLAlchemy ``before_flush`` auto-stamp listener was wired (see
``modules/security/visibility_classifier.py``).

Without this backfill, summaries written by ten different code paths
(auto-summarization task, post-seed content audit, document-summarization
workflow, MCP content server, dedupe service, etc.) ship without a
visibility ceiling stamp. Read-side surfaces like ``/discover`` then
treat unstamped summaries as ``private`` (the conservative default) and
drop them from public listings. This script applies the same
``apply_summary_visibility`` logic the listener would have applied at
insert time.

Idempotent: a Summary that already has ``extended_data.audit.final_visibility``
is skipped unless ``--force`` is passed. Batches commits so a stuck row
doesn't lose progress.

Usage (inside the API container):

    docker exec laborforge-dev-api-1 python /app/scripts/backfill_summary_visibility.py
    docker exec laborforge-dev-api-1 python /app/scripts/backfill_summary_visibility.py --force --batch-size 100

The script must run with a Postgres role that can BYPASSRLS for memory
reads inside ``derive_visibility_for_subject`` (it queries Agent / Content
which are RLS-protected). The default ``SessionLocal`` (``laborforge_app``)
is sufficient for Summary itself; the subject lookups within
``apply_summary_visibility`` use their own admin session where needed.
"""
from __future__ import annotations

import argparse
import logging
import sys
from typing import Dict, Iterable

from modules.database import SessionLocal
from modules.models import Summary
from modules.security.visibility_classifier import apply_summary_visibility

logger = logging.getLogger("backfill_summary_visibility")


def _needs_backfill(summary: Summary, *, force: bool) -> bool:
    if force:
        return True
    ed = summary.extended_data
    if not isinstance(ed, dict):
        return True
    audit = ed.get("audit")
    if not isinstance(audit, dict):
        return True
    return not audit.get("final_visibility")


def backfill(*, batch_size: int = 100, force: bool = False, dry_run: bool = False) -> Dict[str, int]:
    """
    Walk Summary rows in id order and stamp ``extended_data.audit`` where missing.

    Returns a counts dict (``scanned`` / ``stamped`` / ``skipped`` / ``errors``).
    Commits per batch so partial progress survives a crash.
    """
    db = SessionLocal()
    counts = {"scanned": 0, "stamped": 0, "skipped": 0, "errors": 0}
    try:
        last_id = 0
        while True:
            page = (
                db.query(Summary)
                .filter(Summary.id > last_id)
                .order_by(Summary.id.asc())
                .limit(batch_size)
                .all()
            )
            if not page:
                break

            for summary in page:
                counts["scanned"] += 1
                last_id = summary.id

                if not _needs_backfill(summary, force=force):
                    counts["skipped"] += 1
                    continue

                try:
                    audit_meta = apply_summary_visibility(db, summary)
                    counts["stamped"] += 1
                    logger.info(
                        "stamped summary id=%s subject=%s/%s -> visibility=%s",
                        summary.id,
                        summary.subject_type,
                        summary.subject_id,
                        audit_meta.get("final_visibility"),
                    )
                except Exception as exc:
                    counts["errors"] += 1
                    logger.warning(
                        "stamp failed summary id=%s subject=%s/%s: %s",
                        summary.id,
                        summary.subject_type,
                        summary.subject_id,
                        exc,
                    )

            if dry_run:
                db.rollback()
            else:
                db.commit()

            logger.info(
                "batch committed: scanned=%d stamped=%d skipped=%d errors=%d",
                counts["scanned"],
                counts["stamped"],
                counts["skipped"],
                counts["errors"],
            )
    finally:
        db.close()
    return counts


def main(argv: Iterable[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--batch-size",
        type=int,
        default=100,
        help="Number of summary rows per commit batch (default: 100).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-stamp summaries that already carry an audit block.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Roll back each batch instead of committing. Use to preview counts.",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
    )
    args = parser.parse_args(list(argv))

    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    counts = backfill(
        batch_size=args.batch_size,
        force=args.force,
        dry_run=args.dry_run,
    )

    print(
        "backfill complete:",
        " ".join(f"{k}={v}" for k, v in counts.items()),
    )
    return 0 if counts["errors"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
