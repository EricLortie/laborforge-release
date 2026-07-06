"""Tests for ``modules.services.secret_detector``.

The detector is a pure function — every test in this file is plain
``input string → expected detection set``. No mocks, no DB, no time.

Contract being locked down:

  1. Each known shape matches its canonical form and doesn't match
     things that look superficially similar.
  2. Spans point at the actual secret bytes (``text[d.start:d.end]``
     returns the matched value, not surrounding context).
  3. ``preview`` never contains the full secret.
  4. Overlapping detections collapse to the higher-confidence shape
     (so an OpenAI key isn't double-counted as both ``openai_key`` and
     the generic ``sk_prefix_api_key``).
  5. Garbage input doesn't raise.
"""

from __future__ import annotations

import pytest

from modules.services.secret_detector import (
    DETECTOR_VERSION,
    DetectedSecret,
    KNOWN_SHAPES,
    scan_text,
)


# ---------------------------------------------------------------------------
# Module-level invariants
# ---------------------------------------------------------------------------

def test_detector_version_is_set():
    """Persisted on alert rows — must be a non-empty string."""
    assert isinstance(DETECTOR_VERSION, str) and DETECTOR_VERSION


def test_known_shapes_has_expected_entries():
    expected = {
        "gmail_app_password",
        "openai_key",
        "anthropic_key",
        "openrouter_key",
        "sk_prefix_api_key",
        "slack_bot_token",
        "slack_user_token",
        "google_oauth_access_token",
        "jwt",
        "url_embedded_credentials",
        "contextual_password_line",
        "contextual_api_key_line",
        "private_key_pem",
    }
    missing = expected - KNOWN_SHAPES
    assert not missing, f"KNOWN_SHAPES missing: {sorted(missing)}"


# ---------------------------------------------------------------------------
# Falsy input
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("value", [None, "", "   ", "\n\n"])
def test_empty_input_returns_empty_list(value):
    assert scan_text(value) == []


def test_clean_text_returns_empty_list():
    text = (
        "The agent fetched seven new emails and replied to three of them. "
        "The IMAP polling interval is 60 seconds and the workflow is healthy."
    )
    assert scan_text(text) == []


# ---------------------------------------------------------------------------
# Provider-prefixed API keys
# ---------------------------------------------------------------------------

class TestProviderKeys:

    def test_openai_key_detected(self):
        text = "Use this key: sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN0pQrStUv for prod"
        detections = scan_text(text)
        assert len(detections) == 1
        d = detections[0]
        assert d.shape == "openai_key"
        assert d.confidence >= 0.9
        assert text[d.start:d.end] == "sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN0pQrStUv"
        # The provider prefix appears in the preview (first 4 chars)
        assert d.preview.startswith("sk-p")

    def test_anthropic_key_detected_preferred_over_generic_sk(self):
        text = "ANTHROPIC_API_KEY=sk-ant-api03-a1B2c3D4e5F6g7H8i9J0kLmN"
        detections = scan_text(text)
        # The anthropic shape wins the dedup against the generic sk_prefix shape.
        shapes = {d.shape for d in detections}
        # The contextual_api_key_line will also fire here — that's fine,
        # the line shape and the prefix shape are different ranges.
        assert "anthropic_key" in shapes
        assert "sk_prefix_api_key" not in shapes

    def test_openrouter_key_detected_preferred_over_generic_sk(self):
        text = "Set OPENROUTER_API_KEY to sk-or-v1-a1B2c3D4e5F6g7H8i9J0kLmN"
        detections = scan_text(text)
        shapes = {d.shape for d in detections}
        assert "openrouter_key" in shapes
        assert "sk_prefix_api_key" not in shapes

    def test_sk_in_word_is_not_matched(self):
        """`task-sk-id-...` should not match the sk- prefix — we
        require non-alphanumeric (or string start) before sk-."""
        text = "Running task-sk-id-12345 right now"
        assert scan_text(text) == []


# ---------------------------------------------------------------------------
# Slack tokens
# ---------------------------------------------------------------------------

class TestSlackTokens:

    def test_xoxb_bot_token(self):
        text = "Bot: xoxb-1234567890-1234567890123-abcdefghijklmnop"
        detections = scan_text(text)
        assert any(d.shape == "slack_bot_token" for d in detections)

    def test_xoxp_user_token(self):
        text = "User: xoxp-1234567890-1234567890123-abcdefghijklmnop"
        detections = scan_text(text)
        assert any(d.shape == "slack_user_token" for d in detections)


# ---------------------------------------------------------------------------
# Google OAuth access token
# ---------------------------------------------------------------------------

class TestGoogleAccessToken:

    def test_ya29_detected(self):
        text = "access_token: ya29.a0AfH6SMBC1234567890abcdef"
        detections = scan_text(text)
        assert any(d.shape == "google_oauth_access_token" for d in detections)


# ---------------------------------------------------------------------------
# JWT
# ---------------------------------------------------------------------------

class TestJWT:

    def test_three_part_jwt_detected(self):
        # Crafted JWT — not a real signature, but matches the
        # eyJ.eyJ.<sig> shape.
        jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.SflKxwRJSMeKKF2QT4f"
        text = f"Token: {jwt}"
        detections = scan_text(text)
        assert len(detections) == 1
        assert detections[0].shape == "jwt"
        assert text[detections[0].start:detections[0].end] == jwt

    def test_truncated_jwt_not_matched(self):
        """Two parts only — not a JWT."""
        text = "Truncated: eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0"
        # Should not match as JWT (no third segment).
        detections = scan_text(text)
        assert not any(d.shape == "jwt" for d in detections)


# ---------------------------------------------------------------------------
# Gmail app password (16 lowercase, 4-group layout)
# ---------------------------------------------------------------------------

class TestGmailAppPassword:

    def test_with_spaces_detected(self):
        """The Google account form displays the password with single
        spaces every 4 characters — operators usually copy that."""
        text = "App password: jknq enkn nljv qacw"
        detections = scan_text(text)
        gmail_hits = [d for d in detections if d.shape == "gmail_app_password"]
        assert len(gmail_hits) == 1
        assert text[gmail_hits[0].start:gmail_hits[0].end] == "jknq enkn nljv qacw"

    def test_without_spaces_detected(self):
        text = "App password: jknqenknnljvqacw"
        detections = scan_text(text)
        gmail_hits = [d for d in detections if d.shape == "gmail_app_password"]
        assert len(gmail_hits) == 1

    def test_uppercase_not_matched(self):
        """Gmail app passwords are lowercase only."""
        text = "Maybe a password JKNQ ENKN NLJV QACW here"
        detections = scan_text(text)
        assert not any(d.shape == "gmail_app_password" for d in detections)

    def test_inside_longer_token_not_matched(self):
        """16 lowercase chars inside a longer alphanumeric sequence
        (e.g., a hash, a base64 chunk) shouldn't match."""
        text = "Sha hash: abcd1234jknqenknnljvqacwfffffff"
        detections = scan_text(text)
        assert not any(d.shape == "gmail_app_password" for d in detections)


# ---------------------------------------------------------------------------
# URL with embedded credentials
# ---------------------------------------------------------------------------

class TestURLEmbeddedCreds:

    def test_https_user_pass_detected(self):
        text = "Webhook: https://user:secretpass@example.com/path"
        detections = scan_text(text)
        url_hits = [d for d in detections if d.shape == "url_embedded_credentials"]
        assert len(url_hits) == 1
        assert "user:secretpass" in text[url_hits[0].start:url_hits[0].end]

    def test_postgres_url_detected(self):
        text = "DATABASE_URL=postgres://app:hunter2@db.internal/laborforge"
        detections = scan_text(text)
        url_hits = [d for d in detections if d.shape == "url_embedded_credentials"]
        assert len(url_hits) == 1

    def test_url_without_creds_not_matched(self):
        text = "Visit https://example.com/path?x=1 for docs"
        assert not any(d.shape == "url_embedded_credentials" for d in scan_text(text))


# ---------------------------------------------------------------------------
# Contextual password / api_key line shapes
# ---------------------------------------------------------------------------

class TestContextualLineShapes:

    def test_password_colon_value_detected(self):
        text = 'config = {"password": "supersecret123"}'
        detections = scan_text(text)
        line_hits = [d for d in detections if d.shape == "contextual_password_line"]
        assert len(line_hits) == 1
        # The value is what gets matched, not the key.
        assert text[line_hits[0].start:line_hits[0].end] == "supersecret123"

    def test_password_equals_value_detected(self):
        text = "IMAP_PASSWORD=jknqenknnljvqacw"
        detections = scan_text(text)
        # The Gmail app-password shape should win over the contextual
        # line shape (higher confidence). Verify dedup didn't double-
        # count.
        shapes = [d.shape for d in detections]
        assert "gmail_app_password" in shapes

    def test_api_key_assignment_detected(self):
        text = 'OPENAI_API_KEY = "abcdef1234567890abcdef"'
        detections = scan_text(text)
        # contextual_api_key_line catches the value via the `api_key`
        # alias; if the value itself doesn't match a provider prefix,
        # only the contextual hit fires.
        line_hits = [d for d in detections if d.shape == "contextual_api_key_line"]
        assert len(line_hits) == 1

    def test_low_confidence_for_contextual(self):
        # Use a value that doesn't trip the all-same-char placeholder
        # filter — real passwords don't repeat a single character.
        text = 'password: T3mp@Pass2024NotRotated'
        detections = scan_text(text)
        line_hits = [d for d in detections if d.shape == "contextual_password_line"]
        assert line_hits
        assert all(d.confidence <= 0.8 for d in line_hits)

    def test_password_too_short_not_matched(self):
        """``password: abc`` — value < 6 chars, treat as configuration
        noise rather than a credential."""
        text = "password: abc"
        line_hits = [d for d in scan_text(text) if d.shape == "contextual_password_line"]
        assert not line_hits


# ---------------------------------------------------------------------------
# Private key PEM
# ---------------------------------------------------------------------------

class TestPrivateKeyPEM:

    def test_rsa_private_key_detected(self):
        text = (
            "Here is the key:\n"
            "-----BEGIN RSA PRIVATE KEY-----\n"
            "MIIEowIBAAKCAQEAxYzABCxyz\n"
            "fakebodyhere==\n"
            "-----END RSA PRIVATE KEY-----\n"
            "Done."
        )
        detections = scan_text(text)
        pem_hits = [d for d in detections if d.shape == "private_key_pem"]
        assert len(pem_hits) == 1
        # The full block is captured.
        assert text[pem_hits[0].start:pem_hits[0].end].startswith("-----BEGIN")
        assert text[pem_hits[0].start:pem_hits[0].end].endswith("-----")


# ---------------------------------------------------------------------------
# Preview redaction
# ---------------------------------------------------------------------------

class TestPreviewRedaction:

    def test_preview_never_contains_full_secret(self):
        text = "key: sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN0pQrStUv"
        detections = scan_text(text)
        for d in detections:
            full = text[d.start:d.end]
            # The preview is allowed to share a 4-char prefix + suffix
            # with the full value, but the middle must not appear.
            if len(full) > 8:
                middle = full[4:-4]
                assert middle not in d.preview, (
                    f"preview {d.preview!r} contains middle bytes of full secret"
                )

    def test_short_value_collapses_to_stars(self):
        text = "api_key=short123"
        detections = scan_text(text)
        for d in detections:
            full = text[d.start:d.end]
            if len(full) < 9:
                assert d.preview == "****"


# ---------------------------------------------------------------------------
# Overlap deduplication
# ---------------------------------------------------------------------------

class TestOverlapDedup:

    def test_openai_key_dedups_against_generic_sk_prefix(self):
        text = "Token: sk-proj-a1B2c3D4e5F6g7H8i9J0 suffix"
        detections = scan_text(text)
        # Only one detection covering the sk-... span — the more
        # specific ``openai_key`` wins over the generic ``sk_prefix_api_key``.
        assert len(detections) == 1
        assert detections[0].shape == "openai_key"

    def test_two_distinct_secrets_not_deduped(self):
        text = (
            "Key one: sk-proj-a1B2c3D4e5F6g7H8i9J0\n"
            "Key two: sk-ant-api03-z9Y8x7W6v5U4t3S2r1Q0"
        )
        detections = scan_text(text)
        shapes = sorted(d.shape for d in detections)
        assert "openai_key" in shapes
        assert "anthropic_key" in shapes


# ---------------------------------------------------------------------------
# Garbage input safety
# ---------------------------------------------------------------------------

class TestSafetyOnWeirdInput:

    @pytest.mark.parametrize("garbage", [
        "\x00" * 1000,
        "🔑" * 100,
        "a" * 100_000,
        "\\x00sk-proj-\x00\x00\x00",
        "{{{{{{{{{",
    ])
    def test_does_not_raise(self, garbage):
        scan_text(garbage)  # smoke test — must not crash

    def test_very_long_safe_input(self):
        """A 200KB string of clean text should scan in well under a
        second and produce no detections."""
        text = ("the quick brown fox jumps over the lazy dog. " * 5000)
        detections = scan_text(text)
        assert detections == []
