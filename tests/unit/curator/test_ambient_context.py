"""Tests for the curator ambient-context contributor helpers."""

from __future__ import annotations

from modules.curator.ambient_context import (
    _coerce_positive_int,
    _extract_artifact_text,
    _render_artifact_block,
)


def test_extract_artifact_text_prefers_definition():
    artifact = {
        "data": {
            "definition": "the meaning",
            "content_preview": "ignored when definition present",
        }
    }
    assert _extract_artifact_text(artifact) == "the meaning"


def test_extract_artifact_text_falls_through_to_summary_preview():
    artifact = {
        "data": {
            "definition": "",
            "summary_preview": "summarized!",
        }
    }
    assert _extract_artifact_text(artifact) == "summarized!"


def test_extract_artifact_text_uses_top_level_content_fallback():
    """When `data` has nothing useful, top-level `content` is the last resort."""
    artifact = {
        "data": {},
        "content": "top-level body",
    }
    assert _extract_artifact_text(artifact) == "top-level body"


def test_extract_artifact_text_returns_none_for_empty_artifact():
    assert _extract_artifact_text({}) is None
    assert _extract_artifact_text({"data": {"definition": "   "}}) is None


def test_extract_artifact_text_handles_non_dict_input():
    assert _extract_artifact_text(None) is None
    assert _extract_artifact_text("not a dict") is None
    assert _extract_artifact_text(42) is None


def test_render_artifact_block_combines_title_and_body():
    artifact = {
        "title": "Heuristic",
        "display_type": "definition",
        "data": {"definition": "a rule of thumb"},
    }
    block = _render_artifact_block(artifact)
    assert block is not None
    assert "Heuristic" in block
    assert "(definition)" in block
    assert "a rule of thumb" in block
    assert block.startswith("- **")


def test_render_artifact_block_skips_when_both_empty():
    assert _render_artifact_block({"title": "", "data": {}}) is None


def test_render_artifact_block_title_only():
    block = _render_artifact_block({"title": "Just a label", "data": {}})
    assert block == "- **Just a label**"


def test_render_artifact_block_no_truncation_when_max_chars_unset():
    """Default behavior: no shipped truncation. When the operator hasn't
    set curator_ambient_max_chars_per_artifact, full body is rendered."""
    long_body = "x" * 2000
    block = _render_artifact_block(
        {"title": "Big", "display_type": "summary", "data": {"summary": long_body}}
    )
    assert block is not None
    assert "…" not in block
    assert long_body in block


def test_render_artifact_block_truncates_when_max_chars_set():
    """When the operator sets a cap, bodies longer than it are truncated
    with an ellipsis."""
    long_body = "x" * 2000
    block = _render_artifact_block(
        {"title": "Big", "display_type": "summary", "data": {"summary": long_body}},
        max_chars=500,
    )
    assert block is not None
    assert "…" in block
    body_portion = block.split("— ", 1)[1] if "— " in block else block
    # cap of N chars renders N-1 + "…" → N total
    assert len(body_portion) <= 501


def test_coerce_positive_int_accepts_positive_ints():
    assert _coerce_positive_int(5, setting_name="x") == 5
    assert _coerce_positive_int(1, setting_name="x") == 1


def test_coerce_positive_int_rejects_zero_and_negative():
    assert _coerce_positive_int(0, setting_name="x") is None
    assert _coerce_positive_int(-3, setting_name="x") is None


def test_coerce_positive_int_rejects_non_int():
    assert _coerce_positive_int("5", setting_name="x") is None
    assert _coerce_positive_int(3.5, setting_name="x") is None
    assert _coerce_positive_int(True, setting_name="x") is None  # bool excluded
    assert _coerce_positive_int(None, setting_name="x") is None
