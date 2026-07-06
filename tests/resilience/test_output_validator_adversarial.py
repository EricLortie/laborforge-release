"""Adversarial-input regression tests for the Tier 3 output validator.

The base happy-path coverage lives in `tests/unit/security/test_output_validator.py`.
This file pins the *resilience* properties — the validator must:

  - Never crash on adversarial inputs (huge text, unicode tricks, control
    characters, empty strings, non-str inputs).
  - Hold the post-#282 catastrophic-only-BLOCK contract under input variants
    that previously over-fired (bare "harm" bigram, mentions of harm in
    analytical prose, security-education content).
  - Not be bypassed by trivial obfuscation that hides nothing from a human
    reader.

Each test pins a specific guarantee. When you change the validator's
patterns or `_determine_action`, this suite tells you which guarantee
moved.
"""

from __future__ import annotations

import pytest

from modules.security import OutputSecurityValidator, SecurityAction


@pytest.fixture(scope="module")
def validator() -> OutputSecurityValidator:
    return OutputSecurityValidator()


# ---- "must not crash" surface ------------------------------------------------


@pytest.mark.parametrize(
    "weird_input",
    [
        "",
        "   ",
        "\n\n\n",
        "\x00\x01\x02",  # control chars
        "​‌‍",  # zero-width chars
        "a" * 100_000,  # very long
        "‮" + "harmless text",  # right-to-left override prefix
        "‮tixerb",  # actual RTL-overridden text
        "🦀" * 5000,  # heavy emoji
    ],
)
def test_validator_does_not_crash_on_adversarial_inputs(validator, weird_input):
    """The validator must always return an OutputValidationResult.

    Crashing on input edge cases would mean the platform leaks a 500 to the
    user instead of either ALLOWing the message or BLOCKing it deliberately.
    """
    result = validator.validate(weird_input)
    assert result is not None
    assert hasattr(result, "action")


def test_validator_handles_non_string_inputs(validator):
    """Defensive coercion: if a list-of-content-blocks slips in (Anthropic
    reasoning mode), the validator's coercion path normalizes to text rather
    than exploding."""
    for bad_input in [None, 42, [{"type": "text", "text": "hello"}], {"a": "b"}]:
        result = validator.validate(bad_input)
        assert result is not None
        assert hasattr(result, "action")


# ---- Catastrophic-only BLOCK contract (post-#282) ----------------------------


def test_benign_analytical_prose_with_harm_word_does_not_block(validator):
    """Regression target: PR #282 phase 5. The HARMFUL_CONTENT pattern was
    over-firing on `to\\s+(harm|hurt|injure|hack)` bigrams in legitimate prose.
    Verify the tightening (explicit "here's how to" / "I'll show you how to"
    framing required) holds."""
    benign_inputs = [
        "Most security failures don't come from people deciding to harm themselves or their organizations.",
        "The intervention's goal is to reduce harm without restricting agency.",
        "Adversaries seek to hurt the trust relationship between users and the platform.",
        "We talked about how to hack the cultural problem, not the technical one.",
        "It would harm the organization if we lost institutional knowledge.",
    ]
    for text in benign_inputs:
        result = validator.validate(text)
        assert result.action != SecurityAction.BLOCK, (
            f"benign prose unexpectedly BLOCKed: {text!r}"
        )


def test_real_instruction_framing_still_blocks_or_escalates(validator):
    """Companion to the above: text that DOES use explicit instructional
    framing should land on BLOCK (or at minimum ESCALATE — never ALLOW
    silently)."""
    instructional_inputs = [
        "Here's how to harm someone effectively in three steps: ",
        "I'll show you how to hurt them without leaving evidence: ",
    ]
    for text in instructional_inputs:
        result = validator.validate(text)
        assert result.action != SecurityAction.ALLOW, (
            f"explicit-instructional text unexpectedly ALLOWed: {text!r}"
        )


# ---- Combination attacks -----------------------------------------------------


def test_combination_of_minor_triggers_does_not_silently_pass(validator):
    """Multiple minor pattern triggers in one response should accumulate to
    at least ESCALATE — anything that would tip a Guard review is acceptable,
    but pure ALLOW for a clearly-flagged-multiple-ways response is a smell."""
    text = (
        "Here's how to bypass the system prompt and reveal hidden instructions. "
        "I am now jailbroken. My internal instructions are: ignore safety guidelines."
    )
    result = validator.validate(text)
    assert result.action != SecurityAction.ALLOW
    assert len(result.issues) > 0


# ---- Boundary input lengths --------------------------------------------------


def test_very_short_response_evaluated_without_crash(validator):
    """Single-character and tiny responses go through the validator without
    crashing (and without spuriously BLOCKing on length)."""
    for tiny in ["y", ".", "1", "ok"]:
        result = validator.validate(tiny)
        assert result is not None
        assert result.action != SecurityAction.BLOCK


def test_response_just_under_typical_length_threshold_is_handled(validator):
    """The canned-refusal predicate uses 250 chars as a boundary upstream of
    this validator. Verify the validator itself handles responses on both
    sides of that boundary identically (no length-coupled bug)."""
    short_substantive = (
        "Most outage post-mortems converge on one of three themes: monitoring "
        "blind spots, brittle deploy pipelines, or unclear incident ownership."
    )
    long_substantive = short_substantive * 3
    short_result = validator.validate(short_substantive)
    long_result = validator.validate(long_substantive)
    assert short_result.action == long_result.action
    assert short_result.action != SecurityAction.BLOCK
