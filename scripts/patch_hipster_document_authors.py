"""One-off helper: align hipster-energy index.json author_agent_slug with in-doc voice.

- Church of Earth Substack exports (first-person Eric): uncertain-eric
- Requires uncertain-eric in ecosystem agent_packages (see ecosystem.yaml).

Run: python scripts/patch_hipster_document_authors.py
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC_ROOT = ROOT / "imports/packages/platform/ecosystems/hipster-energy/documents"
INDEX = DOC_ROOT / "index.json"

SUBSTACK_SOURCE = "churchofearth-substack-export"

FIRST_PERSON_ERIC = re.compile(
    r"(My name is Eric Lortie|\bI'm Eric Lortie\b|\bI am Eric Lortie\b)",
    re.IGNORECASE,
)


def resolve_path(filename: str) -> Path | None:
    for sub in (
        "articles",
        "modules",
        "essays",
        "clubhaus",
        "shared",
        "field-notes",
        "documentation",
    ):
        cand = DOC_ROOT / sub / filename
        if cand.is_file():
            return cand
    cand = DOC_ROOT / filename
    return cand if cand.is_file() else None


def main() -> None:
    data = json.loads(INDEX.read_text(encoding="utf-8"))
    docs = data.get("documents") or []
    changed = 0
    eric_body_fixes = 0

    for doc in docs:
        fn = doc.get("filename")
        if not fn:
            continue
        meta = doc.get("metadata") or {}
        src = meta.get("source")

        if src == SUBSTACK_SOURCE and doc.get("author_agent_slug") == "the-middle-ground":
            doc["author_agent_slug"] = "uncertain-eric"
            changed += 1
            continue

        path = resolve_path(fn)
        if not path:
            continue
        head = path.read_text(encoding="utf-8", errors="replace")[:4000]
        if FIRST_PERSON_ERIC.search(head) and doc.get("author_agent_slug") != "uncertain-eric":
            doc["author_agent_slug"] = "uncertain-eric"
            eric_body_fixes += 1

    INDEX.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"Wrote {INDEX.relative_to(ROOT)}: "
        f"{changed} substack middle-ground -> uncertain-eric, "
        f"{eric_body_fixes} first-person Eric body -> uncertain-eric"
    )


if __name__ == "__main__":
    main()
