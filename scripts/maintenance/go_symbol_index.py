"""
Go symbol index (CLI tree) — regex-based, no `go` binary required.

Walks cli/**/*.go and records package plus top-level func/type/const/var names.
Suitable for LLM-oriented codebase maps alongside python.json / typescript.json.

  python scripts/maintenance/go_symbol_index.py --root . --out exports/symbol_index/go.json
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, List


# Top-level declarations (best-effort; ignores generics edge cases)
RE_PACKAGE = re.compile(r"^\s*package\s+(\w+)\s*$")
RE_FUNC = re.compile(r"^\s*func\s+(?:\([^)]*\)\s+)?(\w+)\s*\(")
RE_TYPE = re.compile(r"^\s*type\s+(\w+)\s+")
RE_CONST = re.compile(r"^\s*const\s+")
RE_VAR = re.compile(r"^\s*var\s+")


def _iter_go_files(root: Path) -> List[Path]:
    cli = root / "cli"
    if not cli.exists():
        return []
    out: List[Path] = []
    for p in cli.rglob("*.go"):
        if "vendor" in p.parts or ".git" in p.parts:
            continue
        out.append(p)
    return sorted(out, key=lambda x: str(x).lower())


def _parse_go_file(rel: str, text: str) -> Dict[str, Any]:
    pkg = ""
    symbols: List[Dict[str, str]] = []
    lines = text.splitlines()

    for i, line in enumerate(lines, start=1):
        m = RE_PACKAGE.match(line)
        if m:
            pkg = m.group(1)
            continue
        m = RE_FUNC.match(line)
        if m:
            symbols.append({"kind": "func", "name": m.group(1), "line": i})
            continue
        m = RE_TYPE.match(line)
        if m:
            symbols.append({"kind": "type", "name": m.group(1), "line": i})
            continue
        if RE_CONST.match(line):
            # const ( ... ) or const A =, const A, B =
            rest = line.split("const", 1)[-1].strip()
            if rest.startswith("("):
                continue
            for part in rest.split(","):
                part = part.strip()
                if not part or part == "(":
                    continue
                name = part.split()[0].strip()
                if name and name[0].isupper() or name.isidentifier():
                    symbols.append({"kind": "const", "name": name, "line": i})
            continue
        if RE_VAR.match(line):
            rest = line.split("var", 1)[-1].strip()
            if rest.startswith("("):
                continue
            for part in rest.split(","):
                part = part.strip()
                if not part:
                    continue
                name = part.split()[0].strip()
                if name.isidentifier():
                    symbols.append({"kind": "var", "name": name, "line": i})

    symbols.sort(key=lambda s: (s["kind"], s["name"]))
    return {"file": rel, "package": pkg, "symbols": symbols}


def build_index(root: Path) -> Dict[str, Any]:
    files_out: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []

    for path in _iter_go_files(root):
        rel = str(path.relative_to(root)).replace("\\", "/")
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as e:
            errors.append({"file": rel, "error": str(e)})
            continue
        files_out.append(_parse_go_file(rel, text))

    return {
        "kind": "go_symbol_index",
        "version": "1.0",
        "root": str(root.resolve()),
        "summary": {
            "files_indexed": len(files_out),
            "parse_errors": len(errors),
        },
        "files": files_out,
        "errors": errors,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".", help="Repository root")
    ap.add_argument("--out", required=True, help="Output JSON path")
    args = ap.parse_args()
    root = Path(args.root).resolve()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    data = build_index(root)
    out.write_text(json.dumps(data, indent=2), encoding="utf-8")
    s = data["summary"]
    print(f"[OK] Go: indexed {s['files_indexed']} files under cli/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
