"""Tests for plain_text_excerpt_from_raw."""

from modules.utils.plain_text_excerpt import plain_text_excerpt_from_raw


def test_strips_markdown_and_truncates():
    raw = """---
title: Ignored
---
# Heading

**Bold** and *italic* and `code` and [link text](https://x.com).

![alt text](https://x.com/i.png)

More words here for length.
"""
    out = plain_text_excerpt_from_raw(raw, max_chars=120)
    assert "Heading" in out
    assert "Bold" in out and "italic" in out
    assert "link text" in out
    assert "`" not in out
    assert "#" not in out
    assert "[" not in out or "(" not in out  # link markdown removed
    assert len(out) <= 123  # ellipsis


def test_empty():
    assert plain_text_excerpt_from_raw("") == ""
    assert plain_text_excerpt_from_raw("   \n\t  ") == ""
