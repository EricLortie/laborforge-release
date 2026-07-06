"""
Remove launch-blocking legacy code blocks from modules/api/conversations.py.

This repo is in "launch version" mode: no legacy chat endpoints, no stored legacy
implementations, and no fragile triple-quote artifacts.

Run (inside docker):
  docker exec laborforge-dev-api-1 python scripts/dev/cleanup_conversations_legacy.py --apply

Dry-run:
  docker exec laborforge-dev-api-1 python scripts/dev/cleanup_conversations_legacy.py
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path


def _sub_once(text: str, pattern: str, replacement: str, label: str) -> tuple[str, bool]:
    new_text, n = re.subn(pattern, replacement, text, count=1, flags=re.MULTILINE)
    if n != 1:
        raise RuntimeError(f"{label}: expected 1 replacement, got {n}")
    return new_text, True


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Write changes to disk")
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parents[2]
    path = repo_root / "modules" / "api" / "conversations.py"
    original = path.read_text(encoding="utf-8")
    text = original

    changed = False

    # 1) Remove legacy LangChain generator function (entire block).
    #    Keep the surrounding file intact.
    text, did = _sub_once(
        text,
        pattern=r"\nasync def _generate_agent_response\([\s\S]*?\n(?=@router\.post\(\"/\{conversation_id\}/messages/stream\"\))",
        replacement="\n",
        label="remove _generate_agent_response",
    )
    changed |= did

    # 2) Remove legacy streaming endpoint (/messages/stream/legacy) (entire block).
    text, did = _sub_once(
        text,
        pattern=r"\n@router\.post\(\"/\{conversation_id\}/messages/stream/legacy\"\)[\s\S]*?\n(?=@router\.post\(\"/\{conversation_id\}/analyze\"\))",
        replacement="\n",
        label="remove /messages/stream/legacy endpoint",
    )
    changed |= did

    # 3) Remove legacy agent-to-agent streaming endpoint (/agent-messages/stream) (entire block).
    text, did = _sub_once(
        text,
        pattern=r"\n@router\.post\(\"/\{conversation_id\}/agent-messages/stream\"\)[\s\S]*?\n(?=@router\.get\(\"/multi-agent/list\")\)",
        replacement="\n",
        label="remove /agent-messages/stream endpoint",
    )
    changed |= did

    # 4) Remove stray standalone triple-quote closers that were only used to terminate stored legacy blocks.
    #    These lines can break imports if left behind.
    text2, n = re.subn(r"^\s*'''\s*$\n", "", text, flags=re.MULTILINE)
    if n:
        text = text2
        changed = True

    if not changed or text == original:
        raise RuntimeError("No changes produced; patterns may not match the current file.")

    if args.apply:
        path.write_text(text, encoding="utf-8")
        print(f"Applied cleanup to: {path}")
    else:
        print("Dry-run OK. Re-run with --apply to write changes.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())































