"""
Unit tests for modules.security.visibility_classifier.

These tests cover the pure logic — ordering, ceiling, deterministic pre-pass,
mode/sampling gating, and end-to-end resolve — and avoid any DB or LLM calls
by passing audit_config explicitly and not exercising the LLM stage.

The LLM-escalation path is tested separately in an integration test that
mocks the provider factory.
"""
from __future__ import annotations

import random

import pytest

from modules.security.visibility_classifier import (
    ACCESS_LEVEL_VISIBILITY_CEILING,
    VISIBILITY_ECOSYSTEM,
    VISIBILITY_PRIVATE,
    VISIBILITY_PUBLIC,
    CeilingDecision,
    ClassifierStage,
    apply_ceiling,
    classify_visibility,
    compute_visibility_ceiling,
    normalize_visibility,
    resolve_visibility,
    sampling_rate_for,
    should_run_classifier,
    summary_visibility,
    summary_visible_in_context,
    visibility_min,
    visibility_within_ceiling,
)


class _StubSummary:
    """Minimal Summary-like duck for visibility helper tests."""
    def __init__(self, extended_data=None):
        self.extended_data = extended_data


# -----------------------------------------------------------------------------
# Ordering primitives
# -----------------------------------------------------------------------------

class TestNormalizeVisibility:
    def test_known_values_pass_through(self):
        assert normalize_visibility("private") == VISIBILITY_PRIVATE
        assert normalize_visibility("ecosystem") == VISIBILITY_ECOSYSTEM
        assert normalize_visibility("public") == VISIBILITY_PUBLIC

    def test_unknown_falls_back_to_private(self):
        assert normalize_visibility("internal") == VISIBILITY_PRIVATE
        assert normalize_visibility("") == VISIBILITY_PRIVATE
        assert normalize_visibility(None) == VISIBILITY_PRIVATE

    def test_case_insensitive(self):
        assert normalize_visibility("PUBLIC") == VISIBILITY_PUBLIC
        assert normalize_visibility(" Ecosystem ") == VISIBILITY_ECOSYSTEM


class TestVisibilityMin:
    def test_takes_most_restrictive(self):
        assert visibility_min("public", "private") == VISIBILITY_PRIVATE
        assert visibility_min("public", "ecosystem") == VISIBILITY_ECOSYSTEM
        assert visibility_min("ecosystem", "public") == VISIBILITY_ECOSYSTEM

    def test_handles_unknown_as_private(self):
        # Unknown values normalize to private (the floor).
        assert visibility_min("public", "internal") == VISIBILITY_PRIVATE

    def test_empty_returns_private(self):
        assert visibility_min() == VISIBILITY_PRIVATE
        assert visibility_min(None, None) == VISIBILITY_PRIVATE


class TestVisibilityWithinCeiling:
    def test_no_ceiling_means_no_filter(self):
        assert visibility_within_ceiling("public", None) is True
        assert visibility_within_ceiling("private", "") is True

    def test_public_ceiling_admits_all(self):
        assert visibility_within_ceiling("public", "public") is True
        assert visibility_within_ceiling("ecosystem", "public") is True
        assert visibility_within_ceiling("private", "public") is True

    def test_ecosystem_ceiling_excludes_public(self):
        assert visibility_within_ceiling("public", "ecosystem") is False
        assert visibility_within_ceiling("ecosystem", "ecosystem") is True
        assert visibility_within_ceiling("private", "ecosystem") is True

    def test_private_ceiling_excludes_others(self):
        assert visibility_within_ceiling("public", "private") is False
        assert visibility_within_ceiling("ecosystem", "private") is False
        assert visibility_within_ceiling("private", "private") is True

    def test_unknown_memory_visibility_treated_private(self):
        # If a row has a corrupted visibility value, it defaults to private —
        # which means it passes any ceiling. That's a known trade-off: we
        # don't drop rows on classification failure, we just treat them as
        # tenant-internal.
        assert visibility_within_ceiling("garbage", "private") is True
        assert visibility_within_ceiling("garbage", "public") is True


# -----------------------------------------------------------------------------
# Conversation-access -> memory-visibility ceiling
# -----------------------------------------------------------------------------

class TestComputeVisibilityCeiling:
    @pytest.mark.parametrize(
        "access_level, expected_ceiling",
        [
            ("private", VISIBILITY_PRIVATE),
            ("participants", VISIBILITY_PRIVATE),
            ("ecosystem", VISIBILITY_ECOSYSTEM),
            ("authenticated", VISIBILITY_ECOSYSTEM),
            ("public", VISIBILITY_PUBLIC),
        ],
    )
    def test_known_access_levels(self, access_level, expected_ceiling):
        assert compute_visibility_ceiling(access_level) == expected_ceiling

    def test_unknown_access_level_is_conservative(self):
        assert compute_visibility_ceiling("some_new_level") == VISIBILITY_PRIVATE

    def test_none_or_empty_is_private(self):
        assert compute_visibility_ceiling(None) == VISIBILITY_PRIVATE
        assert compute_visibility_ceiling("") == VISIBILITY_PRIVATE

    def test_mapping_keys_match_conversation_vocabulary(self):
        # Sanity check: the ceiling table must cover the full Conversation
        # access_level vocabulary so a typo in either place doesn't silently
        # collapse new levels to private.
        assert set(ACCESS_LEVEL_VISIBILITY_CEILING.keys()) == {
            "private", "participants", "ecosystem", "authenticated", "public",
        }


class TestApplyCeiling:
    def test_no_ceiling_returns_declared(self):
        decision = apply_ceiling(declared="public", ceiling=None)
        assert decision.final == VISIBILITY_PUBLIC
        assert decision.was_lowered is False
        assert decision.mode == "soft"

    def test_ceiling_lowers_declared(self):
        decision = apply_ceiling(declared="public", ceiling="ecosystem")
        assert decision.final == VISIBILITY_ECOSYSTEM
        assert decision.declared == VISIBILITY_PUBLIC
        assert decision.ceiling == VISIBILITY_ECOSYSTEM
        assert decision.was_lowered is True

    def test_declared_already_under_ceiling(self):
        decision = apply_ceiling(declared="private", ceiling="ecosystem")
        assert decision.final == VISIBILITY_PRIVATE
        assert decision.was_lowered is False

    def test_hard_mode_recorded(self):
        decision = apply_ceiling(declared="public", ceiling="private", mode="hard")
        assert decision.mode == "hard"
        assert decision.final == VISIBILITY_PRIVATE

    def test_invalid_mode_defaults_to_soft(self):
        decision = apply_ceiling(declared="public", ceiling="ecosystem", mode="bogus")
        assert decision.mode == "soft"


# -----------------------------------------------------------------------------
# Mode + sampling gate
# -----------------------------------------------------------------------------

class TestShouldRunClassifier:
    def test_disabled_mode_returns_false(self):
        assert should_run_classifier(
            mode="disabled", importance=1.0, sampling_rate=1.0,
        ) is False

    def test_background_mode_returns_false(self):
        # Background mode is "deferred to Celery"; the synchronous path
        # should not run it.
        assert should_run_classifier(
            mode="background", importance=1.0, sampling_rate=1.0,
        ) is False

    def test_inline_with_full_sampling(self):
        assert should_run_classifier(
            mode="inline", importance=0.0, sampling_rate=1.0,
        ) is True

    def test_threshold_mode_below_threshold(self):
        assert should_run_classifier(
            mode="threshold:0.6", importance=0.5, sampling_rate=1.0,
        ) is False

    def test_threshold_mode_at_threshold(self):
        assert should_run_classifier(
            mode="threshold:0.6", importance=0.6, sampling_rate=1.0,
        ) is True

    def test_zero_sampling_rate_returns_false(self):
        assert should_run_classifier(
            mode="inline", importance=1.0, sampling_rate=0.0,
        ) is False

    def test_sampling_seeded_rng_deterministic(self):
        # With sampling_rate=0.5 and a seeded RNG, the result should be
        # deterministic. random.Random(0).random() ~= 0.844, so above 0.5
        # → sampling excludes this run (returns False).
        rng = random.Random(0)
        assert should_run_classifier(
            mode="inline", importance=1.0, sampling_rate=0.5, rng=rng,
        ) is False
        # Different seed flips the outcome: random.Random(1).random() ~= 0.134,
        # below 0.5 → sampling includes this run (returns True).
        # The earlier fixture used Random(2), but Random(2).random() ~= 0.956
        # is ALSO above 0.5, so it would have produced the same False outcome
        # as Random(0). Random(1) is the smallest seed that flips it.
        rng2 = random.Random(1)
        assert should_run_classifier(
            mode="inline", importance=1.0, sampling_rate=0.5, rng=rng2,
        ) is True


class TestSamplingRateFor:
    def test_returns_access_level_specific(self):
        cfg = {
            "sampling_rates": {
                "public": 1.0,
                "authenticated": 0.25,
                "default": 0.10,
            }
        }
        assert sampling_rate_for(
            audit_config=cfg, conversation_access_level="public",
        ) == 1.0
        assert sampling_rate_for(
            audit_config=cfg, conversation_access_level="authenticated",
        ) == 0.25

    def test_falls_back_to_default(self):
        cfg = {"sampling_rates": {"default": 0.07}}
        assert sampling_rate_for(
            audit_config=cfg, conversation_access_level="unknown_level",
        ) == 0.07

    def test_no_config_returns_safe_default(self):
        # Hardcoded default in implementation = 0.10.
        assert sampling_rate_for(
            audit_config={}, conversation_access_level="public",
        ) == 0.10


# -----------------------------------------------------------------------------
# Deterministic pre-pass
# -----------------------------------------------------------------------------

class TestPrepassDetectors:
    """
    classify_visibility with llm_escalation_enabled=False exposes pure
    deterministic pre-pass behavior — no DB or LLM calls required.
    """
    _CFG = {
        "classifier_mode": "inline",
        "sampling_rates": {"default": 1.0, "public": 1.0},
        "deterministic_prepass_enabled": True,
        "llm_escalation_enabled": False,
    }

    def test_aws_key_is_private(self):
        result = classify_visibility(
            db=None,  # not used when LLM is disabled and pre-pass fires
            ecosystem_id=1,
            content="Here's the key: AKIAIOSFODNN7EXAMPLE",
            audit_config=self._CFG,
            importance=1.0,
        )
        assert result is not None
        assert result.visibility == VISIBILITY_PRIVATE
        assert result.stage is ClassifierStage.PREPASS_FLAGGED
        assert any(d.startswith("credential:") for d in result.detectors)

    def test_anthropic_key_is_private(self):
        result = classify_visibility(
            db=None,
            ecosystem_id=1,
            content="API key: sk-ant-aaaaaaaaaaaaaaaaaaaaaa-zzzz",
            audit_config=self._CFG,
        )
        assert result is not None
        assert result.visibility == VISIBILITY_PRIVATE
        assert "credential:anthropic_key" in result.detectors

    def test_jwt_is_private(self):
        # JWT prepass requires each of the three dot-separated segments to be
        # at least 10 chars (see _CREDENTIAL_PATTERNS in visibility_classifier).
        # The earlier fixture used a 7-char signature ("SflKxwR") which fell
        # below threshold and the JWT silently flowed through as PUBLIC.
        jwt = (
            "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"
            ".eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkpvaG4gRG9lIn0"
            ".SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
        )
        result = classify_visibility(
            db=None,
            ecosystem_id=1,
            content=f"Authorization: Bearer {jwt}",
            audit_config=self._CFG,
        )
        assert result is not None
        assert result.visibility == VISIBILITY_PRIVATE
        assert "credential:jwt" in result.detectors

    def test_email_is_private_by_default(self):
        result = classify_visibility(
            db=None,
            ecosystem_id=1,
            content="Contact alice@example.com about the rollout.",
            audit_config=self._CFG,
        )
        assert result is not None
        assert result.visibility == VISIBILITY_PRIVATE
        assert "pii:email" in result.detectors

    def test_explicit_marker_is_private(self):
        result = classify_visibility(
            db=None,
            ecosystem_id=1,
            content="This is INTERNAL ONLY. Do not share.",
            audit_config=self._CFG,
        )
        assert result is not None
        assert result.visibility == VISIBILITY_PRIVATE
        assert any(d.startswith("marker:") for d in result.detectors)

    def test_clean_content_returns_no_opinion(self):
        # Pre-pass clean + LLM disabled = explicit "no restriction signal".
        result = classify_visibility(
            db=None,
            ecosystem_id=1,
            content="The platform supports cascading configuration.",
            audit_config=self._CFG,
        )
        assert result is not None
        assert result.stage is ClassifierStage.PREPASS_CLEAN
        # No-opinion means visibility=public (the "do not lower" sentinel).
        # The actual write path treats stage=PREPASS_CLEAN as "no floor".
        assert result.visibility == VISIBILITY_PUBLIC
        assert result.detectors == []

    def test_disabled_mode_returns_none(self):
        result = classify_visibility(
            db=None,
            ecosystem_id=1,
            content="anything",
            audit_config={**self._CFG, "classifier_mode": "disabled"},
        )
        assert result is None


# -----------------------------------------------------------------------------
# End-to-end resolve_visibility
# -----------------------------------------------------------------------------

class TestResolveVisibility:
    """
    Exercises the full chain: declared -> Auditor floor -> conversation
    ceiling -> final. LLM is disabled in the test config so no provider call.
    """
    _CFG = {
        "classifier_mode": "inline",
        "ceiling_mode": "soft",
        "sampling_rates": {"default": 1.0, "public": 1.0, "authenticated": 1.0},
        "deterministic_prepass_enabled": True,
        "llm_escalation_enabled": False,
    }

    def test_public_declared_in_public_conv_with_clean_content(self):
        # Best-case: declared=public, conv=public, content clean -> public.
        result = resolve_visibility(
            db=None,
            ecosystem_id=1,
            content="LaborForge is a multi-tenant agent platform.",
            declared_visibility="public",
            conversation_access_level="public",
            audit_config=self._CFG,
        )
        assert result.final == VISIBILITY_PUBLIC
        assert result.ceiling == VISIBILITY_PUBLIC
        assert result.ceiling_decision.was_lowered is False

    def test_public_declared_in_authenticated_conv_is_ceiling_lowered(self):
        # Conversation ceiling should pull public down to ecosystem.
        result = resolve_visibility(
            db=None,
            ecosystem_id=1,
            content="Generic platform fact, no PII.",
            declared_visibility="public",
            conversation_access_level="authenticated",
            audit_config=self._CFG,
        )
        assert result.final == VISIBILITY_ECOSYSTEM
        assert result.declared == VISIBILITY_PUBLIC
        assert result.ceiling == VISIBILITY_ECOSYSTEM
        assert result.ceiling_decision.was_lowered is True

    def test_public_declared_with_credential_lowered_to_private(self):
        # Auditor floor (credential detected) should override declared.
        result = resolve_visibility(
            db=None,
            ecosystem_id=1,
            content="prod token: ghp_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            declared_visibility="public",
            conversation_access_level="public",
            audit_config=self._CFG,
        )
        assert result.final == VISIBILITY_PRIVATE
        assert result.auditor_floor == VISIBILITY_PRIVATE
        assert result.classifier is not None
        assert result.classifier.stage is ClassifierStage.PREPASS_FLAGGED

    def test_no_conversation_means_no_ceiling(self):
        result = resolve_visibility(
            db=None,
            ecosystem_id=1,
            content="A clean fact.",
            declared_visibility="public",
            conversation_access_level=None,
            audit_config=self._CFG,
        )
        # No conversation context -> only Auditor floor applies; content is
        # clean and LLM disabled -> no floor -> declared wins.
        assert result.final == VISIBILITY_PUBLIC
        assert result.ceiling is None

    def test_private_declared_stays_private(self):
        # Declared visibility is already at the floor; ceiling cannot raise.
        result = resolve_visibility(
            db=None,
            ecosystem_id=1,
            content="Anything",
            declared_visibility="private",
            conversation_access_level="public",
            audit_config=self._CFG,
        )
        assert result.final == VISIBILITY_PRIVATE

    def test_audit_metadata_round_trips(self):
        result = resolve_visibility(
            db=None,
            ecosystem_id=1,
            content="ssh AKIAIOSFODNN7EXAMPLE",
            declared_visibility="public",
            conversation_access_level="authenticated",
            audit_config=self._CFG,
        )
        out = result.to_audit_metadata()
        assert out["final_visibility"] == VISIBILITY_PRIVATE
        assert out["declared_visibility"] == VISIBILITY_PUBLIC
        assert out["ceiling"] == VISIBILITY_ECOSYSTEM
        assert "classifier" in out
        assert out["classifier"]["stage"] == ClassifierStage.PREPASS_FLAGGED.value
        # Ceiling lowering would have been recorded if Auditor hadn't already
        # taken it below the ceiling. In this case Auditor (private) is more
        # restrictive than the ceiling (ecosystem), so the ceiling did not
        # further lower — but the audit trail should still record the chain.
        assert isinstance(out["ceiling_mode"], str)


# -----------------------------------------------------------------------------
# Soft/hard ceiling behavior is observable in metadata
# -----------------------------------------------------------------------------

class TestCeilingMode:
    def test_soft_mode_metadata(self):
        result = resolve_visibility(
            db=None,
            ecosystem_id=1,
            content="Generic public-safe fact.",
            declared_visibility="public",
            conversation_access_level="authenticated",
            audit_config={
                "classifier_mode": "disabled",
                "ceiling_mode": "soft",
                "sampling_rates": {"default": 0.0},
            },
        )
        assert result.ceiling_mode == "soft"
        assert result.final == VISIBILITY_ECOSYSTEM

    def test_hard_mode_metadata(self):
        result = resolve_visibility(
            db=None,
            ecosystem_id=1,
            content="Generic public-safe fact.",
            declared_visibility="public",
            conversation_access_level="authenticated",
            audit_config={
                "classifier_mode": "disabled",
                "ceiling_mode": "hard",
                "sampling_rates": {"default": 0.0},
            },
        )
        assert result.ceiling_mode == "hard"
        assert result.final == VISIBILITY_ECOSYSTEM
        # Both modes produce the same final today — distinction is whether a
        # future override path can lift it. This test pins the contract.


# -----------------------------------------------------------------------------
# Summary helpers (read-side surface)
# -----------------------------------------------------------------------------

class TestSummaryVisibility:
    def test_missing_audit_defaults_private(self):
        s = _StubSummary(extended_data=None)
        assert summary_visibility(s) == VISIBILITY_PRIVATE
        s2 = _StubSummary(extended_data={})
        assert summary_visibility(s2) == VISIBILITY_PRIVATE
        s3 = _StubSummary(extended_data={"unrelated": "value"})
        assert summary_visibility(s3) == VISIBILITY_PRIVATE

    def test_audit_stamp_round_trips(self):
        s = _StubSummary(extended_data={
            "audit": {"final_visibility": "public"}
        })
        assert summary_visibility(s) == VISIBILITY_PUBLIC

    def test_garbage_audit_value_defaults_private(self):
        s = _StubSummary(extended_data={"audit": {"final_visibility": "garbage"}})
        assert summary_visibility(s) == VISIBILITY_PRIVATE

    def test_none_summary_is_private(self):
        assert summary_visibility(None) == VISIBILITY_PRIVATE


class TestSummaryVisibleInContext:
    def test_public_summary_in_public_context(self):
        s = _StubSummary(extended_data={"audit": {"final_visibility": "public"}})
        assert summary_visible_in_context(s, context_visibility="public") is True

    def test_ecosystem_summary_dropped_from_public(self):
        s = _StubSummary(extended_data={"audit": {"final_visibility": "ecosystem"}})
        assert summary_visible_in_context(s, context_visibility="public") is False

    def test_ecosystem_summary_visible_in_ecosystem(self):
        s = _StubSummary(extended_data={"audit": {"final_visibility": "ecosystem"}})
        assert summary_visible_in_context(s, context_visibility="ecosystem") is True

    def test_unstamped_summary_blocked_from_public(self):
        # The conservative default: a legacy summary without an audit stamp
        # does NOT appear on the public discovery surface. Operators can
        # rewrite via Summarizer to restamp.
        s = _StubSummary(extended_data=None)
        assert summary_visible_in_context(s, context_visibility="public") is False

    def test_access_level_context(self):
        # context_access_level="authenticated" translates internally to
        # context_visibility="ecosystem" via compute_visibility_ceiling.
        # The check is read-time: memory's audience must reach AT LEAST the
        # context's audience. A public summary's audience subsumes the
        # ecosystem audience, so it IS shown.
        s = _StubSummary(extended_data={"audit": {"final_visibility": "public"}})
        assert summary_visible_in_context(s, context_access_level="authenticated") is True
        # An ecosystem summary exactly matches the requested context.
        s2 = _StubSummary(extended_data={"audit": {"final_visibility": "ecosystem"}})
        assert summary_visible_in_context(s2, context_access_level="authenticated") is True
        # A private summary is too narrow — does not authorize the ecosystem
        # audience.
        s3 = _StubSummary(extended_data={"audit": {"final_visibility": "private"}})
        assert summary_visible_in_context(s3, context_access_level="authenticated") is False

    def test_no_context_admits_all(self):
        s = _StubSummary(extended_data={"audit": {"final_visibility": "private"}})
        assert summary_visible_in_context(s) is True

    def test_regression_inverted_direction_does_not_return(self):
        """Regression guard for the inverted-direction bug observed live
        in the 2026-05-11 audit.

        ``summary_visible_in_context`` previously reused
        ``visibility_within_ceiling`` (the write-time check), which
        returns ``True`` whenever memory_rank <= ceiling_rank — the
        wrong direction for read-time gating. The visible symptom was
        that private/unstamped summaries appeared on /discover.

        Pin the corrected direction explicitly: a private summary in
        a public context must return False. A flip back to the wrong
        direction will fail this test loudly.
        """
        private = _StubSummary(extended_data={"audit": {"final_visibility": "private"}})
        ecosystem = _StubSummary(extended_data={"audit": {"final_visibility": "ecosystem"}})
        public = _StubSummary(extended_data={"audit": {"final_visibility": "public"}})
        # public surface
        assert summary_visible_in_context(private, context_visibility="public") is False
        assert summary_visible_in_context(ecosystem, context_visibility="public") is False
        assert summary_visible_in_context(public, context_visibility="public") is True
        # ecosystem surface — public subsumes
        assert summary_visible_in_context(private, context_visibility="ecosystem") is False
        assert summary_visible_in_context(ecosystem, context_visibility="ecosystem") is True
        assert summary_visible_in_context(public, context_visibility="ecosystem") is True


class TestVisibilitySatisfiesContext:
    """Direct coverage of the new read-time helper. Symmetrically opposite
    direction to ``visibility_within_ceiling``."""

    def test_no_context_means_no_filter(self):
        from modules.security.visibility_classifier import visibility_satisfies_context
        assert visibility_satisfies_context("public", None) is True
        assert visibility_satisfies_context("private", "") is True

    def test_public_surface_admits_only_public(self):
        from modules.security.visibility_classifier import visibility_satisfies_context
        assert visibility_satisfies_context("public", "public") is True
        assert visibility_satisfies_context("ecosystem", "public") is False
        assert visibility_satisfies_context("private", "public") is False

    def test_ecosystem_surface_admits_ecosystem_and_public(self):
        from modules.security.visibility_classifier import visibility_satisfies_context
        assert visibility_satisfies_context("public", "ecosystem") is True
        assert visibility_satisfies_context("ecosystem", "ecosystem") is True
        assert visibility_satisfies_context("private", "ecosystem") is False

    def test_private_surface_admits_all(self):
        from modules.security.visibility_classifier import visibility_satisfies_context
        assert visibility_satisfies_context("public", "private") is True
        assert visibility_satisfies_context("ecosystem", "private") is True
        assert visibility_satisfies_context("private", "private") is True

    def test_unknown_memory_visibility_treated_private(self):
        # Conservative: if we can't classify the memory we treat it as
        # private. The unknown row then only shows on the private surface.
        from modules.security.visibility_classifier import visibility_satisfies_context
        assert visibility_satisfies_context("garbage", "public") is False
        assert visibility_satisfies_context("garbage", "ecosystem") is False
        assert visibility_satisfies_context("garbage", "private") is True
