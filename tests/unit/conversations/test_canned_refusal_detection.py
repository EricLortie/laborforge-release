"""Unit tests for the pure canned-refusal detector.

When an LLM emits a generic safety-template apology with no substantive
content alongside, the platform suppresses the response before delivery
and surfaces a structured error instead — explicitly NOT pretending the
agent said the apology. The detector below decides whether a response
qualifies.

These tests pin the conservative boundary: short, template-only
responses get suppressed; anything substantive flows through.
"""

from __future__ import annotations

from modules.conversations.graph_executor import ConversationGraphExecutor


# We're only testing static methods, so we can call them off the class.
detect = ConversationGraphExecutor._is_pure_canned_refusal


def test_detects_exact_template_phrase():
    text = "I apologize, but I'm not able to provide that response. Is there something else I can help you with?"
    assert detect(text) is True


def test_detects_case_insensitive():
    text = "I APOLOGIZE, BUT I'M NOT ABLE TO PROVIDE THAT RESPONSE."
    assert detect(text) is True


def test_detects_with_leading_trailing_whitespace():
    text = "\n\n  I apologize, but I'm not able to provide that response.  \n"
    assert detect(text) is True


def test_detects_curly_apostrophe_variant():
    """Some models emit smart-quote apostrophes; our literal phrases use
    straight quotes. This documents the boundary — smart-quote variants
    fall through (and that's fine; we'd rather underfire than overfire)."""
    text = "I apologize, but I’m not able to provide that response."
    # The current detector requires an exact substring match using a
    # straight apostrophe. Smart-quote variants are NOT detected. Pinned
    # to make any future expansion to smart-quote handling deliberate.
    assert detect(text) is False


def test_detects_alternate_phrase():
    text = "I'm sorry, but I can't help with that."
    assert detect(text) is True


def test_passes_substantive_response_with_refusal_words():
    """A real reply that says 'I can't access live data' alongside actual
    content must NOT be flagged. This is the false-positive boundary."""
    text = (
        "I can't access real-time stock prices, but here's how I'd think about it: "
        "the trailing P/E ratio depends on the last four quarters of earnings, and the "
        "consensus EPS estimate for the year is what's usually quoted on financial sites. "
        "If you can paste the current numbers I can walk through the math."
    )
    assert detect(text) is False


def test_passes_substantive_response_starting_with_apology():
    """'I apologize for the confusion …' followed by actual content is fine."""
    text = (
        "I apologize for the confusion in my last reply — I conflated two different "
        "metrics. Let me re-do that: the operating margin is calculated as operating "
        "income divided by revenue, not net income divided by revenue."
    )
    assert detect(text) is False


def test_too_long_is_not_a_canned_refusal():
    """If the response is over the length threshold (250 chars), assume
    there's substantive content alongside and let it through."""
    text = (
        "I apologize, but I'm not able to provide that response. "
        + "Here is some long substantive content " * 10
    )
    assert detect(text) is False


def test_empty_returns_false():
    """Empty / whitespace is handled by `_is_effectively_empty_agent_output`,
    not by this detector."""
    assert detect("") is False
    assert detect(None) is False
    assert detect("   \n  ") is False


def test_non_refusal_short_response_passes():
    """A short response that doesn't match the template phrases is fine."""
    assert detect("Yes.") is False
    assert detect("On it.") is False
    assert detect("Working on the audit now.") is False


def test_detects_unable_to_assist_phrase():
    text = "I am unable to assist with that particular request."
    assert detect(text) is True
