#!/usr/bin/env python3
"""
Backfill Summary.title (and EcosystemDocument.title) from seed index.json.

Use after fixing titles in imports/packages/platform/ecosystems/*/documents/index.json
when prod already has seeded content. Matches rows by ecosystem slug + filename
(+ category when ambiguous).

Does not re-vectorize. For Hipster article body boilerplate stripping, run with
--strip-hipster-boilerplate to overwrite storage and queue re-processing.

Usage:
  docker exec laborforge-dev-api-1 python scripts/patch_seeded_content_titles.py
  docker exec laborforge-dev-api-1 python scripts/patch_seeded_content_titles.py --apply
  docker exec laborforge-dev-api-1 python scripts/patch_seeded_content_titles.py --apply --strip-hipster-boilerplate
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import logging
import re
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.database import SessionLocal
from modules.models import Content, Ecosystem, Summary
from modules.models.vector_db import EcosystemDocument
logger = logging.getLogger("patch_seeded_content_titles")

ECOSYSTEMS_DIR = ROOT / "imports" / "packages" / "platform" / "ecosystems"
DEFAULT_ECOSYSTEMS = ("sonder-uncertainly", "hipster-energy")
OUTPUT_DIR = ROOT / "scripts" / "debug" / "output"

CONTENT_MARKER = re.compile(r"^\*\*Content:\*\*\s*$", re.MULTILINE)
ARTICLE_EXPORT = re.compile(r"^## Article Title:", re.MULTILINE)


@dataclass
class IndexEntry:
    ecosystem_slug: str
    category: str
    filename: str
    title: str


def load_index_entries(ecosystem_slugs: Tuple[str, ...]) -> List[IndexEntry]:
    entries: List[IndexEntry] = []
    for slug in ecosystem_slugs:
        index_path = ECOSYSTEMS_DIR / slug / "documents" / "index.json"
        if not index_path.is_file():
            logger.warning("Missing index.json for %s", slug)
            continue
        data = json.loads(index_path.read_text(encoding="utf-8"))
        for doc in data.get("documents") or []:
            filename = (doc.get("filename") or "").strip()
            title = (doc.get("title") or "").strip()
            if not filename or not title:
                continue
            entries.append(
                IndexEntry(
                    ecosystem_slug=slug,
                    category=(doc.get("category") or "").strip(),
                    filename=filename,
                    title=title[:255],
                )
            )
    return entries


def _basename(filename: str) -> str:
    return Path(filename).name


def find_content_row(
    db,
    *,
    ecosystem_id: int,
    filename: str,
    category: str,
    by_eco_filename: Dict[Tuple[int, str], List[Content]],
) -> Optional[Content]:
    candidates = by_eco_filename.get((ecosystem_id, _basename(filename)), [])
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]

    if category:
        for c in candidates:
            if (c.category or "").strip() == category:
                return c
        for c in candidates:
            cat_slug = getattr(getattr(c, "category_rel", None), "slug", None)
            if cat_slug == category:
                return c

    return sorted(candidates, key=lambda c: c.id)[0]


def strip_hipster_export_boilerplate(text: str) -> Tuple[str, bool]:
    if not ARTICLE_EXPORT.search(text):
        return text, False

    match = CONTENT_MARKER.search(text)
    if match:
        stripped = text[match.end() :].lstrip("\n")
        return stripped, stripped != text

    lines = text.splitlines(keepends=True)
    out: List[str] = []
    skipping = True
    for line in lines:
        if skipping:
            if line.strip() == "**Content:**":
                skipping = False
            continue
        out.append(line)
    if out and "".join(out) != text:
        return "".join(out).lstrip("\n"), True
    return text, False


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--ecosystems",
        default=",".join(DEFAULT_ECOSYSTEMS),
        help="Comma-separated ecosystem slugs",
    )
    parser.add_argument("--apply", action="store_true", help="Commit DB changes")
    parser.add_argument(
        "--strip-hipster-boilerplate",
        action="store_true",
        help="Rewrite hipster article_*.md in storage when export header remains",
    )
    parser.add_argument("--limit", type=int, default=0, help="Max rows to patch (0=all)")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    ecosystem_slugs = tuple(s.strip() for s in args.ecosystems.split(",") if s.strip())
    index_entries = load_index_entries(ecosystem_slugs)

    db = SessionLocal()
    counts = {
        "scanned": 0,
        "title_unchanged": 0,
        "title_would_patch": 0,
        "title_patched": 0,
        "summary_missing": 0,
        "content_missing": 0,
        "ecosystem_missing": 0,
        "body_would_strip": 0,
        "body_stripped": 0,
        "revectorize_queued": 0,
    }
    report: List[dict] = []

    try:
        eco_by_slug = {
            e.slug: e for e in db.query(Ecosystem).filter(Ecosystem.slug.in_(ecosystem_slugs)).all()
        }

        eco_ids = [e.id for e in eco_by_slug.values()]
        contents = (
            db.query(Content)
            .filter(Content.ecosystem_id.in_(eco_ids))
            .all()
            if eco_ids
            else []
        )
        by_eco_filename: Dict[Tuple[int, str], List[Content]] = defaultdict(list)
        for c in contents:
            by_eco_filename[(int(c.ecosystem_id), c.filename)].append(c)

        content_ids = [int(c.id) for c in contents]
        summaries_by_content: Dict[int, Summary] = {}
        if content_ids:
            for s in db.query(Summary).filter(
                Summary.subject_type == "document",
                Summary.subject_id.in_(content_ids),
            ):
                summaries_by_content[int(s.subject_id)] = s

        doc_ids = [int(c.vector_document_id) for c in contents if c.vector_document_id]
        eco_docs: Dict[int, EcosystemDocument] = {}
        if doc_ids:
            for d in db.query(EcosystemDocument).filter(EcosystemDocument.id.in_(doc_ids)):
                eco_docs[int(d.id)] = d

        hipster_articles_dir = ECOSYSTEMS_DIR / "hipster-energy" / "documents" / "articles"

        for entry in index_entries:
            if args.limit and counts["title_would_patch"] + counts["title_unchanged"] >= args.limit:
                break

            counts["scanned"] += 1
            eco = eco_by_slug.get(entry.ecosystem_slug)
            if not eco:
                counts["ecosystem_missing"] += 1
                continue

            content = find_content_row(
                db,
                ecosystem_id=int(eco.id),
                filename=entry.filename,
                category=entry.category,
                by_eco_filename=by_eco_filename,
            )
            if not content:
                counts["content_missing"] += 1
                report.append(
                    {
                        "ecosystem_slug": entry.ecosystem_slug,
                        "filename": entry.filename,
                        "category": entry.category,
                        "issue": "content_not_found",
                        "seed_title": entry.title,
                    }
                )
                continue

            summary = summaries_by_content.get(int(content.id))
            old_title = (summary.title if summary else "") or content.filename
            new_title = entry.title
            title_changed = old_title.strip() != new_title.strip()

            row = {
                "ecosystem_slug": entry.ecosystem_slug,
                "content_id": int(content.id),
                "filename": content.filename,
                "category": entry.category,
                "old_title": old_title,
                "new_title": new_title,
                "summary_id": int(summary.id) if summary else None,
                "vector_document_id": int(content.vector_document_id) if content.vector_document_id else None,
            }

            if not title_changed:
                counts["title_unchanged"] += 1
            else:
                counts["title_would_patch"] += 1
                row["title_patch"] = True
                if args.apply:
                    if summary:
                        summary.source_title = summary.source_title or old_title
                        summary.title = new_title
                    else:
                        counts["summary_missing"] += 1
                        row["issue"] = "summary_missing"

                    if content.vector_document_id:
                        doc = eco_docs.get(int(content.vector_document_id))
                        if doc and (doc.title or "").strip() != new_title:
                            doc.title = new_title

                    counts["title_patched"] += 1

            if (
                args.strip_hipster_boilerplate
                and entry.ecosystem_slug == "hipster-energy"
                and _basename(entry.filename).startswith("article_")
            ):
                seed_path = hipster_articles_dir / _basename(entry.filename)
                if seed_path.is_file() and content.path:
                    seed_text = seed_path.read_text(encoding="utf-8", errors="replace")
                    cleaned_seed, _ = strip_hipster_export_boilerplate(seed_text)
                    try:
                        from modules.services.file_storage_service import FileStorageService

                        storage = FileStorageService(db, int(content.ecosystem_id))
                        stored = asyncio.run(storage.download_file_by_key(str(content.path)))
                        stored_text = stored.read().decode("utf-8", errors="replace") if stored else ""
                        if stored:
                            stored.close()
                        if ARTICLE_EXPORT.search(stored_text):
                            counts["body_would_strip"] += 1
                            row["body_strip"] = True
                            if args.apply:
                                payload = io.BytesIO(cleaned_seed.encode("utf-8"))
                                asyncio.run(
                                    storage.upload_file_with_canonical_key(
                                        canonical_key=str(content.path),
                                        file_data=payload,
                                        filename=content.filename,
                                        content_type="text/markdown",
                                    )
                                )
                                content.vector_processing_status = "pending"
                                content.vector_processing_error = None
                                counts["body_stripped"] += 1
                                counts["revectorize_queued"] += 1
                    except Exception as exc:
                        row["body_strip_error"] = str(exc)
                        logger.warning(
                            "Body strip failed content_id=%s filename=%s: %s",
                            content.id,
                            content.filename,
                            exc,
                        )

            if title_changed or row.get("body_strip"):
                report.append(row)

        if args.apply:
            db.commit()
            logger.info("Committed changes")
        else:
            db.rollback()

        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        report_path = OUTPUT_DIR / "patch_seeded_content_titles_report.json"
        report_path.write_text(json.dumps({"counts": counts, "rows": report}, indent=2), encoding="utf-8")

        print(json.dumps({"counts": counts, "report_path": str(report_path)}, indent=2))
        if not args.apply:
            print("Dry run — pass --apply to commit")

    finally:
        db.close()


if __name__ == "__main__":
    main()
