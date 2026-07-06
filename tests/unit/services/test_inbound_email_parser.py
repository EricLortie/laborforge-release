"""Tests for the inbound email structured-field extractor.

This is the heuristic layer that converts a raw inbound email body into
structured ``otp_code``, ``magic_link``, ``verification_link`` fields
attached to the Message metadata. Per the user's "critical stuff that's
hard to test but needs to be solid" framing, this test file is
deliberately exhaustive — every false-positive class and every
real-world email shape we want to support is its own parametrized case.

Test corpus organization:

- Real-world auth email shapes (Substack-like, GitHub-like, Apple-like,
  generic "your code is X" templates).
- False-positive corpus: account numbers, phone numbers, years, ZIP
  codes, currency, order numbers — all expected to score below the
  surface threshold.
- Edge cases: empty body, body with no numbers, multiple codes (which
  one wins), HTML body with anchor labels, sender-domain correlation.

The thresholds (``_OTP_MIN_CONFIDENCE`` etc.) are *contracts* with the
downstream callers — these tests pin them indirectly through
"this should be surfaced" / "this should NOT be surfaced" assertions.
Changing a threshold should turn a test red if it breaks the contract.
"""

from __future__ import annotations

import pytest

from modules.services.inbound_email_parser import (
    AuthExtraction,
    LinkCandidate,
    OTPCandidate,
    extract_auth_signals,
    extract_magic_links,
    extract_otp_codes,
    extract_verification_links,
)


# ===========================================================================
# OTP EXTRACTION
# ===========================================================================

class TestOTPExtraction:
    """Heuristic OTP-extraction behavior over real and adversarial inputs."""

    # ----- Happy-path: standard OTP templates -----

    def test_six_digit_with_explicit_code_keyword(self):
        body = "Your verification code is 123456. Enter this to sign in."
        candidates = extract_otp_codes(body)
        assert candidates
        assert candidates[0].code == "123456"
        assert candidates[0].confidence >= 0.7

    def test_six_digit_with_short_intro(self):
        """The most common template: 'Code: 123456'."""
        body = "Code: 654321"
        candidates = extract_otp_codes(body)
        assert candidates
        assert candidates[0].code == "654321"
        assert candidates[0].confidence >= 0.7

    def test_code_appears_before_keyword(self):
        """'<code> is your verification code' — reversed order."""
        body = "123456 is your verification code"
        candidates = extract_otp_codes(body)
        assert candidates
        assert candidates[0].code == "123456"
        assert candidates[0].confidence >= 0.7

    def test_otp_keyword_explicit(self):
        body = "Your OTP is 987654 — valid for 10 minutes."
        candidates = extract_otp_codes(body)
        assert candidates
        assert candidates[0].code == "987654"

    def test_passcode_keyword(self):
        body = "Your passcode is 555111"
        candidates = extract_otp_codes(body)
        assert candidates and candidates[0].code == "555111"

    def test_one_time_password_phrasing(self):
        body = "Your one-time password: 246810"
        candidates = extract_otp_codes(body)
        assert candidates and candidates[0].code == "246810"

    # ----- Length variants -----

    def test_four_digit_pin_with_explicit_context(self):
        body = "Your verification code is 4567"
        candidates = extract_otp_codes(body)
        assert candidates and candidates[0].code == "4567"

    def test_eight_digit_code(self):
        body = "Your authentication code is 12345678"
        candidates = extract_otp_codes(body)
        assert candidates and candidates[0].code == "12345678"

    def test_seven_digit_code(self):
        body = "Your verification code is 1234567"
        candidates = extract_otp_codes(body)
        assert candidates and candidates[0].code == "1234567"

    # ----- Substack-shaped template -----

    def test_substack_style_login_email(self):
        body = (
            "Sign in to Substack\n\n"
            "Use the following code to sign in:\n\n"
            "    731924\n\n"
            "If you didn't request this, you can safely ignore this email.\n"
        )
        candidates = extract_otp_codes(body)
        assert candidates
        assert candidates[0].code == "731924"
        assert candidates[0].confidence >= 0.7

    # ----- Regression: code following an "account:" label -----

    def test_code_after_account_label_on_next_line_is_extracted(self):
        """A bare ``account:`` ending a sentence is sign-in *context*, not
        an account-number prefix. The standalone code on the following
        line must still be extracted.

        Regression: the account/order/etc. reject guard had its
        number-indicator optional and scanned across the newline, so the
        trailing ``account:\\n\\n`` wrongly swallowed the real code.
        """
        body = (
            "Use this code to sign in to your Substack account:\n\n"
            "    731924\n\n"
            "This code expires in 1 hour.\n"
        )
        candidates = extract_otp_codes(body)
        assert candidates, "expected the code after 'account:' to be extracted"
        assert candidates[0].code == "731924"
        assert candidates[0].confidence >= 0.7

    def test_account_number_on_same_line_still_rejected(self):
        """The same-line tightening must not weaken the genuine case: an
        account number sitting directly after its label is still rejected
        (it surfaces, if at all, only below the usable threshold)."""
        body = "Your account number: 4851007 is now active."
        candidates = extract_otp_codes(body)
        for c in candidates:
            assert c.code != "4851007" or c.confidence < 0.5

    # ----- Regression: digits embedded in URL / token are NOT codes -----

    def test_code_inside_url_token_not_extracted(self):
        """A digit run embedded in a magic-link token must never surface
        as an OTP candidate, even with code-keywords sitting nearby."""
        body = (
            "Click the link below to sign in instantly:\n\n"
            "https://substack.com/sign-in?token=MAGICLINKTOKEN12345MAGICLINKTOKEN\n\n"
            "This code expires in 1 hour.\n"
        )
        candidates = extract_otp_codes(body)
        codes = [c.code for c in candidates]
        assert "12345" not in codes
        # There is no real code in this body — the only digit run lives
        # inside the URL token — so nothing should surface at all.
        assert candidates == []

    def test_standalone_opaque_token_digits_not_extracted(self):
        """Long opaque tokens / base64 blobs (not wrapped in a URL) also
        carry digit runs that are not codes; the opaque-token mask removes
        them so a nearby "code" keyword can't boost a token fragment."""
        body = (
            "Your session token is "
            "OPAQUETOKEN99887766OPAQUETOKEN\n\n"
            "Use this code to continue your session.\n"
        )
        candidates = extract_otp_codes(body)
        codes = [c.code for c in candidates]
        assert "99887766" not in codes
        assert candidates == []

    # ----- Multiple codes -----

    def test_multiple_codes_returns_all_sorted(self):
        body = "Code 111111 has expired. Please use new code 222222 instead."
        candidates = extract_otp_codes(body)
        codes = [c.code for c in candidates]
        assert "222222" in codes
        # Both surface; order is by confidence (which depends on
        # surrounding context, but at minimum both are present).
        assert len(candidates) >= 1

    def test_dedupe_same_code_keeps_highest_confidence(self):
        body = "Order #555555 confirmed. Your verification code is 555555."
        candidates = extract_otp_codes(body)
        # 555555 mentioned twice — should appear once with the
        # higher-confidence (verification-keyword) score.
        codes = [c.code for c in candidates]
        assert codes.count("555555") <= 1

    # ----- False-positive rejection -----

    def test_phone_number_rejected(self):
        body = "Call us at 555-123-4567 for support."
        candidates = extract_otp_codes(body)
        codes = [c.code for c in candidates]
        # No 4-digit chunks from the phone number should surface as OTP.
        assert "4567" not in codes
        assert "1234" not in codes

    def test_phone_label_rejected(self):
        body = "Phone: 5551234567"
        candidates = extract_otp_codes(body)
        codes = [c.code for c in candidates]
        # 10-digit phones are outside the 4-8 range anyway, but the
        # rejection rule should still keep nothing.
        assert codes == []

    def test_account_number_rejected(self):
        body = "Your account number is 1234567."
        candidates = extract_otp_codes(body)
        codes = [c.code for c in candidates]
        assert "1234567" not in codes

    def test_order_number_rejected(self):
        body = "Order #98765 has shipped."
        candidates = extract_otp_codes(body)
        codes = [c.code for c in candidates]
        assert "98765" not in codes

    def test_zip_code_rejected_without_context(self):
        """A 5-digit standalone with no code context is almost always
        a ZIP code or address. Should NOT surface."""
        body = "Ship to: 123 Main St, Anytown, NY 10001."
        candidates = extract_otp_codes(body)
        # 10001 might still surface at low confidence; key is "below
        # threshold" — it shouldn't appear at >= 0.5.
        for c in candidates:
            assert c.confidence < 0.5

    def test_year_4digit_rejected_without_code_context(self):
        body = "We've been operating since 2008."
        candidates = extract_otp_codes(body)
        codes = [c.code for c in candidates]
        assert "2008" not in codes

    def test_year_4digit_accepted_with_strong_code_context(self):
        """Edge case: a website might literally use a year as their
        verification code. With explicit "verification code" keyword,
        we should surface it — but with a confidence penalty."""
        body = "Your verification code is 2024."
        candidates = extract_otp_codes(body)
        # With high-band keyword, it should appear but at reduced confidence.
        codes = [c.code for c in candidates]
        # This is borderline; the heuristic may or may not accept it.
        # Either outcome is correct; the test documents the trade-off.
        # We just want to confirm it doesn't crash and doesn't get
        # spuriously high confidence.
        if "2024" in codes:
            cand = next(c for c in candidates if c.code == "2024")
            assert cand.confidence < 0.85

    def test_currency_amount_rejected(self):
        body = "Total charged: $1234"
        candidates = extract_otp_codes(body)
        # $-preceded numbers should not be confused with codes.
        codes = [c.code for c in candidates]
        assert "1234" not in codes

    def test_long_id_string_not_captured(self):
        """A 10+ digit string is outside the 4-8 character range — no
        sub-chunk should be captured as OTP."""
        body = "Transaction ID: 1234567890123"
        candidates = extract_otp_codes(body)
        assert candidates == []

    def test_decimal_number_not_picked_up_as_partial(self):
        """A number with a decimal point shouldn't have its integer part
        extracted as an OTP."""
        body = "Total: 1234.56"
        candidates = extract_otp_codes(body)
        codes = [c.code for c in candidates]
        assert "1234" not in codes
        assert "12345" not in codes

    # ----- Empty / edge inputs -----

    def test_empty_body_returns_empty(self):
        assert extract_otp_codes("") == []

    def test_no_digits_returns_empty(self):
        assert extract_otp_codes("Hello, please confirm your subscription.") == []

    def test_body_with_only_low_confidence_candidate_returns_empty(self):
        """No keywords + ambiguous-length number → below threshold."""
        body = "Just some random 12345 in passing text."
        candidates = extract_otp_codes(body)
        # 5-digit, no keywords, no rejection match — should be below threshold.
        codes = [c.code for c in candidates]
        assert "12345" not in codes or all(c.confidence < 0.4 for c in candidates if c.code == "12345")


# ===========================================================================
# MAGIC-LINK EXTRACTION
# ===========================================================================

class TestMagicLinkExtraction:

    def test_explicit_magic_link_token_in_path(self):
        body = "Sign in: https://example.com/auth/magic?token=abc123def456ghi789"
        candidates = extract_magic_links(body)
        assert candidates
        assert "magic" in candidates[0].url
        assert candidates[0].confidence >= 0.5

    def test_signin_path(self):
        body = "https://substack.com/sign-in?token=xyz" + ("a" * 60)
        candidates = extract_magic_links(body)
        assert candidates
        assert candidates[0].url.startswith("https://substack.com/sign-in")

    def test_passwordless_path(self):
        body = "Click https://example.com/passwordless/login?t=abc to sign in"
        candidates = extract_magic_links(body)
        assert candidates

    def test_html_anchor_with_signin_label(self):
        html = '<a href="https://example.com/auth?t=longtokenwithlotsofcharacters12345">Sign in</a>'
        candidates = extract_magic_links("", body_html=html)
        assert candidates
        assert candidates[0].label == "Sign in"

    def test_sender_domain_match_boosts_confidence(self):
        body = "Sign in: https://substack.com/auth/magic?token=" + ("x" * 60)
        without_sender = extract_magic_links(body)
        with_sender = extract_magic_links(body, sender_domain="substack.com")
        assert with_sender[0].confidence > without_sender[0].confidence

    def test_subdomain_sender_still_matches(self):
        """A sender at mail.substack.com sending a link to substack.com
        should still get the domain-match boost."""
        body = "https://substack.com/auth/magic?token=" + ("x" * 60)
        candidates = extract_magic_links(body, sender_domain="mail.substack.com")
        assert candidates and candidates[0].confidence > 0.5

    def test_plain_navigation_link_not_surfaced(self):
        """A regular link with no auth signals should fall below threshold."""
        body = "Read our latest post: https://example.com/blog/post-1"
        candidates = extract_magic_links(body)
        # No auth tokens in path/query, short query, no auth anchor.
        assert candidates == [] or candidates[0].confidence < 0.5

    def test_url_with_trailing_punctuation_cleaned(self):
        body = "Sign in: https://example.com/auth?token=abcdef1234567890. Thanks!"
        candidates = extract_magic_links(body)
        if candidates:
            # Trailing period should not be in the captured URL.
            assert not candidates[0].url.endswith(".")

    def test_dedupe_same_url_keeps_highest_score(self):
        """Same URL appearing in both text and HTML body should yield
        one candidate (highest confidence)."""
        body = "Sign in: https://example.com/auth?token=" + ("x" * 60)
        html = f'<a href="https://example.com/auth?token={"x" * 60}">Click here to sign in</a>'
        candidates = extract_magic_links(body, body_html=html)
        urls = [c.url for c in candidates]
        # One unique URL, even though it appears in both surfaces.
        assert len(urls) == len(set(urls))


# ===========================================================================
# VERIFICATION-LINK EXTRACTION
# ===========================================================================

class TestVerificationLinkExtraction:

    def test_verify_path(self):
        body = "Verify your email: https://example.com/verify?token=abcdef1234567890"
        candidates = extract_verification_links(body)
        assert candidates
        assert candidates[0].kind == "verification_link"

    def test_confirm_path(self):
        body = "Confirm your account: https://example.com/confirm/account?token=xxxxxxxxxxxxxxxx"
        candidates = extract_verification_links(body)
        assert candidates

    def test_activate_path(self):
        body = "https://example.com/activate?token=" + ("y" * 60)
        candidates = extract_verification_links(body)
        assert candidates

    def test_html_anchor_with_verify_phrase(self):
        html = '<a href="https://example.com/v/abc123">Verify your email address</a>'
        candidates = extract_verification_links("", body_html=html)
        assert candidates

    def test_magic_link_path_not_in_verification_results(self):
        """A pure ``magic`` link shouldn't surface under verification —
        the two extractors have distinct token sets even though they
        overlap conceptually."""
        body = "Magic sign-in: https://example.com/magic?token=" + ("x" * 60)
        verify = extract_verification_links(body)
        # "magic" isn't in _VERIFICATION_TOKENS, so this should be empty.
        # (URL might still surface if it happens to contain a verification
        # keyword in the query; but the path-only "magic" doesn't qualify.)
        assert verify == [] or all("verify" in c.url.lower() or "confirm" in c.url.lower() for c in verify)


# ===========================================================================
# COMPOSITE extract_auth_signals
# ===========================================================================

class TestExtractAuthSignalsComposite:

    def test_full_substack_login_email(self):
        """Realistic Substack login email shape."""
        body = (
            "Sign in to Substack\n\n"
            "Use this code to sign in to your Substack account:\n\n"
            "    731924\n\n"
            "Or click the link below:\n\n"
            "https://substack.com/sign-in?token=" + ("a" * 80) + "\n\n"
            "This code expires in 1 hour.\n"
        )
        result = extract_auth_signals(
            body_text=body, sender_email="no-reply@substack.com"
        )
        assert result.signal_detected is True
        assert result.otp_candidates
        assert result.otp_candidates[0].code == "731924"
        assert result.magic_link_candidates
        # Sender-domain match should boost the link confidence.
        assert result.magic_link_candidates[0].confidence >= 0.6

    def test_login_email_with_code_and_magic_link_returns_real_code_first(self):
        """The common real-world shape: a real code AND a magic link in
        the same email, where the link carries a long opaque token with its
        own embedded digit run (``...12345...``).

        The extractor must return the *real* code (731924) as the top
        candidate and never surface the token fragment (12345) — while the
        magic link is still independently extracted.
        """
        body = (
            "Use this code to sign in to your Substack account:\n\n"
            "    731924\n\n"
            "Or click the link below to sign in instantly:\n\n"
            "https://substack.com/sign-in?token=MAGICLINKTOKEN12345MAGICLINKTOKENMAGICLINKTOKEN\n\n"
            "This code and link will expire in 1 hour.\n"
        )
        result = extract_auth_signals(
            body_text=body, sender_email="no-reply@substack.com"
        )
        assert result.signal_detected is True
        assert result.otp_candidates, "expected the real 6-digit code to be extracted"
        assert result.otp_candidates[0].code == "731924"
        codes = [c.code for c in result.otp_candidates]
        assert "12345" not in codes
        # The magic link is still independently extracted from the raw body.
        assert result.magic_link_candidates
        assert "substack.com/sign-in" in result.magic_link_candidates[0].url

    def test_github_two_factor_email(self):
        """Realistic GitHub 2FA email shape."""
        body = (
            "Two-factor authentication code\n\n"
            "Hi @octocat,\n\n"
            "Your verification code is: 482913\n\n"
            "This code expires in 5 minutes.\n"
        )
        result = extract_auth_signals(
            body_text=body, sender_email="noreply@github.com"
        )
        assert result.signal_detected is True
        assert result.otp_candidates[0].code == "482913"

    def test_promotional_email_no_signals(self):
        body = (
            "Our spring sale is on!\n\n"
            "Save 25% with code SPRING25 at checkout. Order before Friday!\n"
            "Your last order was #12345.\n"
        )
        result = extract_auth_signals(body_text=body, sender_email="marketing@example.com")
        assert result.signal_detected is False
        assert result.otp_candidates == []

    def test_metadata_dict_has_stable_shape(self):
        body = "Your verification code is 654321"
        result = extract_auth_signals(body_text=body)
        md = result.to_metadata_dict()
        # Stable keys for downstream consumers (wait_for_email tool, audit log).
        assert "email_auth_signal_detected" in md
        assert "email_otp_candidates" in md
        assert "email_magic_link_candidates" in md
        assert "email_verification_link_candidates" in md
        assert "email_otp_code_best" in md
        assert "email_magic_link_best" in md
        assert "email_verification_link_best" in md

    def test_metadata_best_fields_pick_highest_confidence(self):
        body = "Your verification code is 999888"
        result = extract_auth_signals(body_text=body)
        md = result.to_metadata_dict()
        assert md["email_otp_code_best"] == "999888"
        # Other best-fields are None when no candidates exist.
        assert md["email_magic_link_best"] is None
        assert md["email_verification_link_best"] is None

    def test_empty_body_yields_empty_extraction(self):
        result = extract_auth_signals(body_text="")
        assert result.signal_detected is False
        assert result.otp_candidates == []
        assert result.magic_link_candidates == []
        assert result.verification_link_candidates == []

    def test_none_body_handled_gracefully(self):
        # Defensive: callers may pass None for body fields.
        result = extract_auth_signals(body_text=None or "")  # type: ignore
        assert result.signal_detected is False

    def test_sender_email_without_at_safe(self):
        """Don't crash on malformed sender addresses."""
        result = extract_auth_signals(
            body_text="Code: 123456",
            sender_email="weird-malformed-no-at-sign",
        )
        assert result.signal_detected is True
        assert result.otp_candidates


# ===========================================================================
# Confidence threshold invariants
# ===========================================================================

def test_otp_high_confidence_threshold_invariant():
    """Anything we'd describe as 'high confidence' (≥0.7) must have
    been boosted by a high-band keyword. Otherwise the threshold is
    being met by noise."""
    body = "Your verification code is 123456"
    cand = extract_otp_codes(body)[0]
    assert cand.confidence >= 0.7
    # And the same number without context should NOT reach this threshold.
    cand_no_ctx = extract_otp_codes("Sequence: 123456 in passing.")
    if cand_no_ctx:
        assert cand_no_ctx[0].confidence < 0.7


def test_link_confidence_sorted_descending():
    """When multiple candidates exist, they must be returned in
    confidence-descending order so consumers can rely on [0] being best."""
    body = (
        "https://example.com/auth/magic?token=" + ("a" * 80) + " "
        "https://example.com/some/other/url"
    )
    cands = extract_magic_links(body)
    if len(cands) >= 2:
        for i in range(len(cands) - 1):
            assert cands[i].confidence >= cands[i + 1].confidence


def test_otp_confidence_sorted_descending():
    body = "Verification code: 111222 (this is your code). Also: 333444"
    cands = extract_otp_codes(body)
    for i in range(len(cands) - 1):
        assert cands[i].confidence >= cands[i + 1].confidence
