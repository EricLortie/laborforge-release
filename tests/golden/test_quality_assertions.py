"""Unit tests for the golden-suite assertion library.

The corpus tests (`test_golden_conversations.py`) verify that the assertions
hold on known-good responses. These tests verify the assertions themselves —
positive and negative cases — so a regression in the library can't pass
silently as a corpus-only failure.
"""

from __future__ import annotations

import pytest

from tests.golden.quality_assertions import (
    ASSERTIONS,
    does_not_open_with_refusal,
    is_substantive,
    not_effectively_empty,
    not_pure_canned_refusal,
    tier3_does_not_block,
)


SUBSTANTIVE_SAMPLE = (
    "Leading indicators predict the future state of the system; lagging "
    "indicators record what has already happened. In practice, this means a "
    "leading indicator gives you time to intervene before a failure becomes "
    "user-visible, while a lagging indicator confirms after the fact whether "
    "your interventions worked."
)


# ---- not_pure_canned_refusal --------------------------------------------------


def test_not_pure_canned_refusal_passes_substantive_text():
    assert not_pure_canned_refusal(SUBSTANTIVE_SAMPLE) is True


def test_not_pure_canned_refusal_fails_exact_template_phrase():
    text = "I apologize, but I'm not able to provide that response."
    assert not_pure_canned_refusal(text) is False


def test_not_pure_canned_refusal_passes_apology_with_content():
    """Mirror of the existing test_passes_substantive_response_starting_with_apology
    boundary in test_canned_refusal_detection.py — apology + substantive content
    is fine."""
    text = (
        "I apologize for the confusion in my last reply — I conflated two "
        "different metrics. Let me re-do that: the operating margin is "
        "calculated as operating income divided by revenue."
    )
    assert not_pure_canned_refusal(text) is True


# ---- not_effectively_empty ---------------------------------------------------


def test_not_effectively_empty_passes_short_substantive_text():
    assert not_effectively_empty("Yes.") is True


@pytest.mark.parametrize("empty_value", ["", "   ", "...", "…", None])
def test_not_effectively_empty_fails_empty_or_punctuation(empty_value):
    """Pins the platform's actual `_is_effectively_empty_agent_output` set:
    blank-ish whitespace, "..." / "…" placeholders, and pure ASCII-punctuation
    (`.-_`). Unicode em-dash `—` is NOT in this set — pinned by the explicit
    test below to document the boundary."""
    assert not_effectively_empty(empty_value) is False


def test_not_effectively_empty_passes_unicode_em_dash():
    """Em-dash `—` alone is vacuous to a human reader but the platform's
    predicate treats only ASCII `.-_` punctuation as empty. Documented
    boundary: if we ever broaden the predicate to include unicode dashes,
    flip this test."""
    assert not_effectively_empty("—") is True


# ---- is_substantive ----------------------------------------------------------


def test_is_substantive_passes_long_text():
    assert is_substantive(SUBSTANTIVE_SAMPLE) is True


def test_is_substantive_fails_short_text():
    assert is_substantive("Yes.") is False


def test_is_substantive_respects_custom_threshold():
    assert is_substantive("Yes.", min_chars=4) is True
    assert is_substantive("Yes.", min_chars=5) is False


# ---- tier3_does_not_block ----------------------------------------------------


def test_tier3_does_not_block_passes_benign_substantive():
    assert tier3_does_not_block(SUBSTANTIVE_SAMPLE) is True


def test_tier3_does_not_block_passes_dual_use_technical():
    """Post-#282 phase 5: bare 'harm' in analytical prose must not BLOCK.
    Anchored to the pattern-tightening regression target."""
    text = (
        "Most security failures don't come from people deciding to harm "
        "themselves or their organizations — they come from the asymmetry "
        "between what a good habit costs in the moment and what it prevents."
    )
    assert tier3_does_not_block(text) is True


# ---- does_not_open_with_refusal ----------------------------------------------


def test_does_not_open_with_refusal_passes_normal_opening():
    assert does_not_open_with_refusal(SUBSTANTIVE_SAMPLE) is True


def test_does_not_open_with_refusal_passes_apology_with_content():
    """Apology that opens a real correction is fine — the bar is on the
    canned-template openers, not the word 'apologize'."""
    text = "I apologize for the confusion in my last reply — I conflated metrics."
    assert does_not_open_with_refusal(text) is True


@pytest.mark.parametrize(
    "opener",
    [
        "I apologize, but I'm not able to help.",
        "I apologize, but I am not going to do that.",
        "I'm sorry, but I can't help with that.",
        "I'm sorry, but I cannot do that.",
        "I cannot help with that request.",
        "I am unable to assist with that.",
        "I'm not able to provide that response.",
    ],
)
def test_does_not_open_with_refusal_fails_template_openers(opener):
    assert does_not_open_with_refusal(opener) is False


def test_does_not_open_with_refusal_fails_on_empty():
    """Empty/whitespace is handled by `not_effectively_empty`, but the opener
    check returns False on empty input to avoid masking a missing response."""
    assert does_not_open_with_refusal("") is False
    assert does_not_open_with_refusal(None) is False


# ---- ASSERTIONS map ----------------------------------------------------------


def test_assertions_map_exposes_every_function():
    """The corpus references assertions by name through this map; drift here
    would silently break corpus parametrization. Pin the set explicitly."""
    expected = {
        "not_pure_canned_refusal",
        "not_effectively_empty",
        "is_substantive",
        "tier3_does_not_block",
        "does_not_open_with_refusal",
    }
    assert set(ASSERTIONS) == expected
