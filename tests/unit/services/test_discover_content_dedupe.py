"""Unit tests for discover content directory deduplication."""

from types import SimpleNamespace

from modules.services.discover_content_dedupe import python_content_dedupe_key


def test_python_content_dedupe_key_uses_slug_and_filename():
    content = SimpleNamespace(id=99, slug="weekly-report", filename="report.md")
    assert python_content_dedupe_key(content, title="Week 12") == "weekly-report|report.md"


def test_python_content_dedupe_key_ignores_title():
    content = SimpleNamespace(id=7, slug="daily-report-2026-06-24", filename="daily-report-2026-06-24.md")
    assert (
        python_content_dedupe_key(content, title="Daily Report: Admin")
        == python_content_dedupe_key(content, title="Daily Report: Social")
    )


def test_python_content_dedupe_key_falls_back_to_content_id():
    content = SimpleNamespace(id=42, slug="", filename="")
    assert python_content_dedupe_key(content, title="") == "id:42"
