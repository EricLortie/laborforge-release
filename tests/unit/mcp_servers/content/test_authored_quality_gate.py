"""Deterministic quality gate for autonomous authoring — never publish slop.

This is an autonomous AI ecosystem: `author_document_workflow` publishes the
result as a Content row by default, with no human approver. `_assess_authored_quality`
is the LLM-free floor that holds empty / stub / truncated drafts back from
publishing — and it must keep working when the model backbone is degraded, which
is exactly when those failure modes appear.
"""
from modules.mcp_servers.content.server import _assess_authored_quality


def test_good_article_passes():
    body = (
        "The lights are on.\n\nI am writing this from inside the platform. It "
        "works now.\n\nThat matters more than it sounds."
    )
    ok, reasons = _assess_authored_quality(body, 22)
    assert ok is True
    assert reasons == []


def test_empty_is_held():
    ok, reasons = _assess_authored_quality("", 0)
    assert ok is False
    assert "empty content" in reasons


def test_whitespace_only_is_held():
    ok, reasons = _assess_authored_quality("   \n  \t ", 0)
    assert ok is False
    assert "empty content" in reasons


def test_none_content_is_held():
    ok, reasons = _assess_authored_quality(None, None)
    assert ok is False
    assert "empty content" in reasons


def test_zero_word_count_is_held():
    ok, reasons = _assess_authored_quality("Something here.", 0)
    assert ok is False
    assert "zero word count" in reasons


def test_single_run_on_stub_is_held():
    ok, reasons = _assess_authored_quality("just a fragment with no real structure", 7)
    assert ok is False
    assert any("structure" in r for r in reasons)


def test_truncated_draft_is_held():
    body = "This is a real paragraph. It continues and then cuts off mid-thought..."
    ok, reasons = _assess_authored_quality(body, 13)
    assert ok is False
    assert any("truncated" in r for r in reasons)


def test_multi_sentence_single_line_passes():
    # Two sentences on one line is enough structure (not a stub).
    ok, reasons = _assess_authored_quality("First sentence here. Second sentence follows.", 7)
    assert ok is True
    assert reasons == []


def test_paragraphs_pass_even_if_short():
    ok, reasons = _assess_authored_quality("Title line\n\nA short body paragraph here.", 7)
    assert ok is True
    assert reasons == []
