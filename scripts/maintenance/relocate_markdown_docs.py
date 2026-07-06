"""
Relocate markdown documentation files into /docs for long-term organization.

Goal:
- Move stray *.md files that live outside /docs into a sensible /docs/* location
- Never move README*.md (user requested)
- Never move seeded content docs under /imports (these are "content", not repo docs)
- Provide a dry-run preview and a manifest/report to support future cleanups

This tool is intentionally conservative:
- If a file can't be confidently classified, it goes into docs/_inbox/
- It writes a JSON manifest and a Markdown report every run
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple


README_RE = re.compile(r"^readme(\b|[_\-.]).*\.md$", re.IGNORECASE)
HEADING_RE = re.compile(r"^\s*#\s+(.+?)\s*$", re.MULTILINE)
ROOT_CONTRACT_DOCS = {"AGENTS.md"}


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _is_readme(path: Path) -> bool:
    return bool(README_RE.match(path.name))

def _is_root_contract_doc(path: Path) -> bool:
    # Certain docs are expected to live at repo root (Cursor/agent contracts).
    return path.name in ROOT_CONTRACT_DOCS


def _is_under(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except Exception:
        return False


def _read_heading_and_sample(path: Path, max_bytes: int = 16_384) -> Tuple[Optional[str], str]:
    try:
        raw = path.read_bytes()[:max_bytes]
        text = raw.decode("utf-8", errors="ignore")
    except Exception:
        return None, ""
    m = HEADING_RE.search(text)
    heading = m.group(1).strip() if m else None
    return heading, text


@dataclass(frozen=True)
class Candidate:
    src: Path
    rel_src: str
    heading: Optional[str]
    sample: str


def _iter_markdown_files(root: Path) -> Iterable[Path]:
    ignore_dir_names = {
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        "node_modules",
        "dist",
        "build",
        ".vite",
        "exports",
        "logs",
        "data",
    }

    for dirpath, dirnames, filenames in os.walk(root):
        # prune ignored directories early
        pruned = []
        for d in dirnames:
            if d in ignore_dir_names:
                continue
            pruned.append(d)
        dirnames[:] = pruned

        for fn in filenames:
            if not fn.lower().endswith(".md"):
                continue
            yield Path(dirpath) / fn


def _classify_destination(rel_src: str, filename: str, heading: Optional[str], sample: str) -> Tuple[str, str]:
    """
    Return (category_dir, reason)
    """
    rel_lower = rel_src.lower()
    name_upper = filename.upper()
    heading_upper = (heading or "").upper()
    haystack_upper = "\n".join([name_upper, heading_upper, sample[:2000].upper()])

    # Filename special-cases
    if filename.upper() == "AGENTS.MD" or "AI AGENT GUIDE" in haystack_upper:
        return "docs/development", "AI agent guide"

    # Folder-based strong signals
    if rel_lower.startswith("installer/") or "LAUNCHER" in haystack_upper:
        return "docs/installer", "installer/launcher signal"
    if rel_lower.startswith("scripts/introspection/") or "INTROSPECTION" in haystack_upper:
        return "docs/development/introspection", "introspection signal"

    # Keyword-based classification (weighted)
    rules: List[Tuple[str, List[str]]] = [
        ("docs/security", ["SECURITY", "PRIVACY", "COMPLIANCE"]),
        ("docs/migrations", ["MIGRATION", "ALEMBIC", "SCHEMA DRIFT", "DOWN_REVISION"]),
        ("docs/testing", ["TEST", "TESTING", "PYTEST", "PLAYWRIGHT", "E2E"]),
        ("docs/troubleshooting", ["TROUBLESHOOT", "DEBUG", "DIAGNOSTIC", "ERROR", "FIX"]),
        ("docs/analysis", ["ANALYSIS", "AUDIT", "INVESTIGATION", "POSTMORTEM", "REPORT"]),
        ("docs/implementation-history", ["IMPLEMENTATION", "COMPLETE", "INTEGRATION", "PHASE", "SUMMARY", "READY FOR TESTING"]),
        ("docs/architecture", ["ARCHITECTURE", "SYSTEM DESIGN", "DESIGN", "CORE SYSTEMS"]),
        ("docs/features", ["FEATURE", "WORKFLOW", "RAG", "MCP", "AGENT", "SUMMAR", "CHAT", "VOICE"]),
        ("docs/development", ["DEVELOPMENT", "DEV", "LOCAL", "SETUP", "INSTALL", "QUICKSTART"]),
        ("docs/project-management", ["ROADMAP", "PLANNING", "PLAN", "STATUS"]),
    ]

    best_dir = "docs/_inbox"
    best_score = 0
    best_reason = "no confident match"

    for dest, needles in rules:
        score = 0
        hits: List[str] = []
        for n in needles:
            if n in haystack_upper:
                score += 1
                hits.append(n)
        if score > best_score:
            best_score = score
            best_dir = dest
            best_reason = f"keywords: {', '.join(hits[:6])}"

    # Special-case: root ALL_CAPS-ish docs are usually legacy status docs
    if "/" not in rel_src and re.fullmatch(r"[A-Z0-9_\-\.]+", filename) and best_dir == "docs/_inbox":
        return "docs/_inbox/root-legacy", "root ALL_CAPS-ish doc"

    return best_dir, best_reason


def _unique_dest(dest: Path) -> Path:
    if not dest.exists():
        return dest
    stem = dest.stem
    suffix = dest.suffix
    parent = dest.parent
    for i in range(1, 1000):
        cand = parent / f"{stem}__dup{i}{suffix}"
        if not cand.exists():
            return cand
    # fall back (should be unreachable)
    return parent / f"{stem}__dup9999{suffix}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="Actually move files (default is dry-run).")
    ap.add_argument("--max-bytes", type=int, default=16_384, help="Max bytes to read from each file for classification.")
    ap.add_argument(
        "--only-root",
        action="store_true",
        help="Only consider markdown files at repo root (not recursive).",
    )
    ap.add_argument(
        "--scan-all",
        action="store_true",
        help="Scan all folders in the repo (more aggressive; not recommended).",
    )
    ap.add_argument(
        "--include",
        action="append",
        default=[],
        help="Include an additional top-level folder to scan (can be repeated). Default scans: repo root files + scripts/ + installer/",
    )
    args = ap.parse_args()

    root = _repo_root()
    docs_dir = root / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)

    run_id = time.strftime("%Y%m%d_%H%M%S")
    maintenance_dir = docs_dir / "_maintenance"
    maintenance_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = maintenance_dir / f"doc_relocation_manifest_{run_id}.json"
    report_path = maintenance_dir / f"doc_relocation_report_{run_id}.md"

    candidates: List[Candidate] = []
    md_files: List[Path] = []
    if args.only_root:
        md_files = [p for p in root.iterdir() if p.is_file() and p.name.lower().endswith(".md")]
    else:
        if args.scan_all:
            md_files = list(_iter_markdown_files(root))
        else:
            include_dirs = ["scripts", "installer"] + list(args.include or [])
            # Always include root-level markdown files
            md_files.extend([p for p in root.iterdir() if p.is_file() and p.name.lower().endswith(".md")])
            for d in include_dirs:
                p = root / d
                if p.exists() and p.is_dir():
                    md_files.extend(list(_iter_markdown_files(p)))

    ignored: List[Dict[str, str]] = []
    for p in md_files:
        if _is_under(p, docs_dir):
            continue
        if _is_under(p, root / "imports"):
            ignored.append({"file": str(p), "reason": "imports/ (seeded content docs, not repo docs)"})
            continue
        # The `content/` folder can contain app-owned markdown (seed sources, examples). Keep it in place.
        if _is_under(p, root / "content"):
            ignored.append({"file": str(p), "reason": "content/ (app-owned content, not repo docs)"})
            continue
        if _is_under(p, root / "exports") or _is_under(p, root / "logs") or _is_under(p, root / "data"):
            ignored.append({"file": str(p), "reason": "generated/runtime directory"})
            continue
        if _is_root_contract_doc(p):
            ignored.append({"file": str(p), "reason": "repo-root contract doc (excluded by policy)"})
            continue
        if _is_readme(p):
            ignored.append({"file": str(p), "reason": "README (excluded by policy)"})
            continue

        try:
            rel_src = p.relative_to(root).as_posix()
        except Exception:
            rel_src = str(p)
        heading, sample = _read_heading_and_sample(p, max_bytes=args.max_bytes)
        candidates.append(Candidate(src=p, rel_src=rel_src, heading=heading, sample=sample))

    moves: List[Dict[str, str]] = []
    conflicts: List[Dict[str, str]] = []
    errors: List[Dict[str, str]] = []

    for c in sorted(candidates, key=lambda x: x.rel_src.lower()):
        dest_dir_str, reason = _classify_destination(c.rel_src, c.src.name, c.heading, c.sample)
        dest_dir = root / dest_dir_str
        dest_dir.mkdir(parents=True, exist_ok=True)

        dest = dest_dir / c.src.name
        final_dest = _unique_dest(dest)
        if final_dest != dest:
            conflicts.append({"src": c.rel_src, "dest": str(dest.relative_to(root).as_posix()), "final_dest": str(final_dest.relative_to(root).as_posix())})

        moves.append(
            {
                "src": c.rel_src,
                "dest": str(final_dest.relative_to(root).as_posix()),
                "category": dest_dir_str,
                "reason": reason,
                "heading": c.heading or "",
            }
        )

        if args.apply:
            try:
                final_dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(c.src), str(final_dest))
            except Exception as e:
                errors.append({"src": c.rel_src, "dest": str(final_dest), "error": str(e)})

    manifest = {
        "run_id": run_id,
        "mode": "apply" if args.apply else "dry_run",
        "repo_root": str(root),
        "scope": "scan_all" if args.scan_all else ("only_root" if args.only_root else "root+scripts+installer"),
        "moved_count": len(moves) - len(errors) if args.apply else len(moves),
        "candidates_count": len(candidates),
        "ignored_count": len(ignored),
        "conflicts_count": len(conflicts),
        "error_count": len(errors),
        "moves": moves,
        "ignored": ignored,
        "conflicts": conflicts,
        "errors": errors,
        "report_path": str(report_path),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    # Write human report
    lines: List[str] = []
    lines.append("# Documentation Relocation Report")
    lines.append("")
    lines.append(f"- Run: `{run_id}`")
    lines.append(f"- Mode: `{manifest['mode']}`")
    lines.append(f"- Candidates: {len(candidates)}")
    lines.append(f"- Ignored: {len(ignored)}")
    lines.append(f"- Conflicts: {len(conflicts)}")
    lines.append(f"- Errors: {len(errors)}")
    lines.append("")
    lines.append("## Proposed moves")
    lines.append("")
    if not moves:
        lines.append("- (none)")
    else:
        for m in moves[:300]:
            lines.append(f"- `{m['src']}` -> `{m['dest']}`")
            if m.get("heading"):
                lines.append(f"  - heading: {m['heading']}")
            lines.append(f"  - reason: {m['reason']}")
        if len(moves) > 300:
            lines.append(f"- (truncated: {len(moves) - 300} more)")
    lines.append("")
    lines.append("## Ignored")
    lines.append("")
    if not ignored:
        lines.append("- (none)")
    else:
        for it in ignored[:200]:
            lines.append(f"- `{Path(it['file']).relative_to(root).as_posix()}` - {it['reason']}")
        if len(ignored) > 200:
            lines.append(f"- (truncated: {len(ignored) - 200} more)")
    lines.append("")
    lines.append("## Notes")
    lines.append("")
    lines.append("- This tool does not rewrite links between markdown files.")
    lines.append("- Any low-confidence docs are placed into `docs/_inbox/` for future sorting.")
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"[INFO] Mode: {manifest['mode']}")
    print(f"[INFO] Candidates: {len(candidates)} | Ignored: {len(ignored)} | Moves: {len(moves)} | Conflicts: {len(conflicts)} | Errors: {len(errors)}")
    print(f"[INFO] Manifest: {manifest_path}")
    print(f"[INFO] Report: {report_path}")

    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())


