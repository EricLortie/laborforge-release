"""Plain-text excerpts from markdown / HTML-ish source for previews."""

from __future__ import annotations

import re


def plain_text_excerpt_from_raw(raw: str | None, *, max_chars: int = 280) -> str:
    """
    Strip common markdown and HTML artifacts, collapse whitespace, then truncate.

    Intended for short card previews (not security HTML sanitization).
    """
    if not raw or not str(raw).strip():
        return ""

    s = str(raw).strip()

    # YAML-style front matter
    if s.startswith("---"):
        close = s.find("\n---", 3)
        if close != -1:
            s = s[close + 4 :].lstrip()

    # Fenced code blocks
    s = re.sub(r"```[\s\S]*?```", " ", s)
    s = re.sub(r"```[\s\S]*$", " ", s)

    # Inline code (non-greedy single backticks)
    s = re.sub(r"`([^`]+)`", r"\1", s)

    # Images ![alt](url) -> alt
    s = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", s)
    # Links [text](url) -> text
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
    # Angle-bracket URLs
    s = re.sub(r"<(https?://[^>\s]+)>", r"\1", s)

    # ATX headings
    s = re.sub(r"(?m)^#{1,6}\s+", "", s)

    # Common emphasis markers
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
    s = re.sub(r"__([^_]+)__", r"\1", s)
    s = re.sub(r"\*([^*]+)\*", r"\1", s)
    s = re.sub(r"(?<!\w)_([^_]+)_(?!\w)", r"\1", s)

    # Blockquotes
    s = re.sub(r"(?m)^>\s?", "", s)

    # List markers at line start
    s = re.sub(r"(?m)^[\s]*[-*+]\s+", "", s)
    s = re.sub(r"(?m)^\d+\.\s+", "", s)

    # HTML tags
    s = re.sub(r"<[^>]+>", " ", s)

    # HTML numeric / named entities (best-effort)
    s = re.sub(r"&#(\d+);", lambda m: chr(int(m.group(1))) if int(m.group(1)) < 0x110000 else "", s)
    s = s.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")

    s = re.sub(r"\s+", " ", s).strip()
    if not s:
        return ""

    if len(s) <= max_chars:
        return s

    cut = s[: max_chars + 1]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    if len(cut) < max_chars - 10:
        cut = s[:max_chars]
    return cut.rstrip() + "…"
