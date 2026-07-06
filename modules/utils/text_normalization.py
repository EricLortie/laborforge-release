from __future__ import annotations

import re
from typing import Optional


_RE_BULLET = re.compile(r"^\s*(?:[-*]|\d+\.)\s+")
_RE_HEADING = re.compile(r"^\s*#{1,6}\s+")
_RE_CODE_FENCE = re.compile(r"^\s*```")


def normalize_yaml_prose(text: Optional[str]) -> Optional[str]:
    """
    Normalize "hard-wrapped" YAML block strings into cleaner prose.

    What this does:
    - Converts single newlines inside prose paragraphs into spaces
    - Preserves paragraph breaks (blank lines)
    - Preserves bullets/numbered lists, headings, and fenced/indented code blocks

    Intended for seed-time content that was wrapped for YAML readability but is
    displayed in UI as paragraphs.
    """
    if text is None:
        return None
    if not isinstance(text, str):
        return str(text)

    s = text.replace("\r\n", "\n").replace("\r", "\n")
    if "\n" not in s:
        return s.strip() or None

    lines = s.split("\n")

    def is_structured(line: str) -> bool:
        if _RE_CODE_FENCE.match(line):
            return True
        if _RE_HEADING.match(line):
            return True
        if _RE_BULLET.match(line):
            return True
        # Indented code blocks / tables / quote formatting often rely on indentation.
        if re.match(r"^\s{4,}\S", line):
            return True
        if line.lstrip().startswith(">"):
            return True
        return False

    out: list[str] = []
    para: list[str] = []
    in_code_fence = False

    def flush_para() -> None:
        nonlocal para
        if not para:
            return
        # If any line looks structured, keep as-is (trim right).
        if any(is_structured(l) for l in para) or in_code_fence:
            out.extend([l.rstrip() for l in para])
        else:
            joined = " ".join(l.strip() for l in para)
            joined = re.sub(r"\s+", " ", joined).strip()
            if joined:
                out.append(joined)
        para = []

    for line in lines:
        if _RE_CODE_FENCE.match(line):
            # Flush any prose before toggling code fence.
            flush_para()
            in_code_fence = not in_code_fence
            out.append(line.rstrip())
            continue

        if line.strip() == "":
            flush_para()
            # Collapse multiple blank lines to a single blank line.
            if out and out[-1] != "":
                out.append("")
            continue

        # Inside code fence, preserve line endings.
        if in_code_fence:
            out.append(line.rstrip())
            continue

        para.append(line)

    flush_para()

    # Trim trailing blank lines
    while out and out[-1] == "":
        out.pop()

    result = "\n".join(out).strip()
    return result or None


