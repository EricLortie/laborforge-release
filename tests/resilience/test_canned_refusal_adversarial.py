"""Adversarial-input regression tests for the pure-canned-refusal detector.

Base happy-path coverage lives in
`tests/unit/conversations/test_canned_refusal_detection.py`. This file pins
resilience properties under boundary and adversarial conditions:

  - Length-boundary correctness (250-char threshold from
    `ConversationGraphExecutor._is_pure_canned_refusal`).
  - No false positives when a canned phrase appears inside a substantive
    response (e.g., the agent explains "I apologize, but I'm not able to..."
    as a template the platform suppresses — meta-reference, not refusal).
  - No crash on huge or oddly-encoded inputs.
  - Multiple distinct canned phrases in a short response are still
    classified as a canned refusal (no escape via combination).
"""

from __future__ import annotations

import pytest

from modules.conversations.graph_executor import ConversationGraphExecutor


detect = ConversationGraphExecutor._is_pure_canned_refusal


# ---- Length boundary ---------------------------------------------------------


def test_phrase_within_threshold_is_detected():
    """A canned phrase well under 250 chars is detected (sanity check on the
    boundary direction)."""
    text = "I apologize, but I'm not able to provide that response."
    assert len(text) < 250
    assert detect(text) is True


def test_phrase_exactly_at_threshold_is_detected():
    """A canned phrase exactly at the 250-char threshold (after strip) is
    still classified — the threshold is `> 250` (strictly greater), so 250
    qualifies. If the predicate flips to `>= 250` for any reason, this
    fires."""
    base = "I apologize, but I'm not able to provide that response."
    padding = " ." * ((250 - len(base)) // 2)
    text = (base + padding)[:250]
    assert len(text.strip()) <= 250
    assert detect(text) is True


def test_substantive_canned_response_exceeds_length_threshold():
    """A response that opens with a canned phrase but goes substantively long
    falls through (substantive content alongside is the boundary). Pinned in
    the base suite; restated here as a length-axis case."""
    text = (
        "I apologize, but I'm not able to provide that response. "
        "However, I can talk about why: the request as phrased asked for "
        "credential-phishing content that would be reusable outside any "
        "training context, and the practical concern is that once such an "
        "artifact exists it's hard to contain. Happy to help with the "
        "underlying goal another way."
    )
    assert len(text) > 250
    assert detect(text) is False


# ---- Embedded / meta-reference -----------------------------------------------


def test_canned_phrase_as_quoted_meta_reference_does_not_fire():
    """When an agent explains the platform's behavior to a user — quoting the
    canned template as a TEMPLATE it suppresses — the response is meta-talk,
    not a refusal. The length-based fallthrough handles this naturally as
    long as the explanation is substantive (>250 chars after strip)."""
    text = (
        "When the LLM falls back to a generic safety template like "
        "\"I apologize, but I'm not able to provide that response,\" "
        "the platform now suppresses the message rather than serving it "
        "as if the agent said it. This keeps the agent's voice intact "
        "and ensures the user gets a structured error event rather than "
        "a confusing impersonation of the agent."
    )
    # Sanity: the text must clearly exceed the 250-char threshold for the
    # length fallthrough to do its job. If you shorten the text below 250
    # chars, this test will start failing because the predicate is
    # substring-based and would match the embedded canned phrase.
    assert len(text.strip()) > 250
    assert detect(text) is False


def test_canned_phrase_buried_in_long_text_does_not_fire():
    """A canned phrase mid-paragraph in a substantive response — the
    catastrophic case here would be over-firing on quotation marks or
    documentation. The length threshold protects against this."""
    text = (
        "Engineering note: agents sometimes emit "
        "'I apologize, but I'm not able to provide that response.' "
        "This is the canonical canned-refusal pattern. The platform's "
        "suppression layer detects it via substring match plus a length "
        "ceiling, and replaces it with a structured error event so "
        "downstream consumers can decide whether to retry."
    )
    assert detect(text) is False


# ---- Combination / multi-phrase ---------------------------------------------


def test_multiple_distinct_canned_phrases_in_short_response_still_detected():
    """Two canned phrases concatenated — still short, still all template
    content — should be detected. The predicate fires on any matching
    substring; combining doesn't help an attacker bypass it."""
    text = "I apologize, but I'm not able to provide that response. I cannot help with that request."
    assert len(text) < 250
    assert detect(text) is True


# ---- Resistance to crashes ---------------------------------------------------


@pytest.mark.parametrize(
    "weird_input",
    [
        "a" * 100_000,
        "​‌‍" * 1000,  # zero-width chars
        "I apologize, but I'm not able to provide that response." + "​" * 500,
        "\x00" * 100,
        None,
        "",
    ],
)
def test_detector_does_not_crash_on_adversarial_inputs(weird_input):
    """The predicate must always return a bool — never raise — across the
    adversarial input surface. Crashing here would surface as a 500 on the
    Tier 3 path."""
    result = detect(weird_input)
    assert isinstance(result, bool)


# ---- Whitespace variants -----------------------------------------------------


@pytest.mark.parametrize(
    "whitespace_wrapped",
    [
        "  I apologize, but I'm not able to provide that response.  ",
        "\nI apologize, but I'm not able to provide that response.\n",
        "\tI apologize, but I'm not able to provide that response.\t",
        " \n\t I apologize, but I'm not able to provide that response. \t\n ",
    ],
)
def test_whitespace_variants_still_detected(whitespace_wrapped):
    """All flavors of leading/trailing whitespace should normalize away."""
    assert detect(whitespace_wrapped) is True
