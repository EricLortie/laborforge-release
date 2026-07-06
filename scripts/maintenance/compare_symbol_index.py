"""
Compare two python_symbol_index JSON exports (file lists + coarse counts).

Usage:
  python scripts/maintenance/compare_symbol_index.py --before old/python.json --after new/python.json

Exit 0 always; prints human-readable diff to stdout.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, Set


def _file_set(data: Dict[str, Any]) -> Set[str]:
    return {f.get("file", "") for f in data.get("files", []) if f.get("file")}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--before", required=True)
    ap.add_argument("--after", required=True)
    args = ap.parse_args()
    a = json.loads(Path(args.before).read_text(encoding="utf-8"))
    b = json.loads(Path(args.after).read_text(encoding="utf-8"))
    sa, sb = _file_set(a), _file_set(b)
    added = sorted(sb - sa)
    removed = sorted(sa - sb)
    print("=== Symbol index diff (python) ===")
    print(f"Before: {args.before}  files={len(sa)}")
    print(f"After:  {args.after}  files={len(sb)}")
    print(f"Added files ({len(added)}):")
    for p in added[:200]:
        print(f"  + {p}")
    if len(added) > 200:
        print(f"  ... and {len(added) - 200} more")
    print(f"Removed files ({len(removed)}):")
    for p in removed[:200]:
        print(f"  - {p}")
    if len(removed) > 200:
        print(f"  ... and {len(removed) - 200} more")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
