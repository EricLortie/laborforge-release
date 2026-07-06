"""Edge-case robustness tests for ``SecretDetector.scan_text``.

The base + corpus test files cover canonical and realistic inputs.
This file is the boundary / stress / weird-input layer:

  - Credentials at offset 0 (no preceding context).
  - Credentials at end-of-string (no following context).
  - Multi-byte Unicode in surrounding text — span offsets must still
    point at the actual credential bytes.
  - Same credential appearing multiple times in one message.
  - Adjacent credentials with no whitespace between them.
  - Markdown code-fence wrapping.
  - Very long messages (latency smoke).
  - Many distinct credentials in one message (mass-detection).
  - Mixed line-endings (CRLF / LF / CR).
  - Tab / non-ASCII whitespace between key and value in contextual
    line shapes.
  - Lines that look credential-ish at the very start of a string.
"""

from __future__ import annotations

import time

import pytest

from modules.services.secret_detector import (
    DetectedSecret,
    scan_text,
)


# ---------------------------------------------------------------------------
# Boundary positions
# ---------------------------------------------------------------------------

class TestBoundaryPositions:

    def test_credential_at_offset_zero(self):
        """A credential at the very start of a string — no character
        precedes it, so the negative-lookbehind anchors must still
        succeed (which they do; lookbehind at position 0 trivially
        passes)."""
        text = "sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN suffix text"
        detections = scan_text(text)
        oai = [d for d in detections if d.shape == "openai_key"]
        assert len(oai) == 1
        assert oai[0].start == 0
        assert text[oai[0].start:oai[0].end] == "sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN"

    def test_credential_at_end_of_string(self):
        """A credential running to the very last character — no
        following character, so lookahead anchors must succeed at
        end-of-string."""
        text = "Here is the token: sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN"
        detections = scan_text(text)
        oai = [d for d in detections if d.shape == "openai_key"]
        assert len(oai) == 1
        assert oai[0].end == len(text)

    def test_gmail_app_password_at_start(self):
        text = "jknq enkn nljv qacw is the password"
        detections = scan_text(text)
        gmail = [d for d in detections if d.shape == "gmail_app_password"]
        assert len(gmail) == 1
        assert gmail[0].start == 0
        assert text[gmail[0].start:gmail[0].end] == "jknq enkn nljv qacw"

    def test_gmail_app_password_at_end(self):
        text = "Password: jknq enkn nljv qacw"
        detections = scan_text(text)
        gmail = [d for d in detections if d.shape == "gmail_app_password"]
        assert len(gmail) == 1
        assert gmail[0].end == len(text)

    def test_jwt_at_offset_zero(self):
        text = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.SflKxwRJSMeKKF more text"
        detections = scan_text(text)
        jwt = [d for d in detections if d.shape == "jwt"]
        assert len(jwt) == 1
        assert jwt[0].start == 0


# ---------------------------------------------------------------------------
# Multiple instances of credentials
# ---------------------------------------------------------------------------

class TestMultipleInstances:

    def test_same_credential_appears_twice_in_one_message(self):
        """A user might paste the same key twice for clarity. Each
        occurrence is its own span — distinct ``(start, end)`` — and
        the scrubber treats them independently (scrubbing one leaves
        the other intact)."""
        key = "sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN"
        text = f"My key is {key} and again here: {key}"
        detections = scan_text(text)
        oai = [d for d in detections if d.shape == "openai_key"]
        assert len(oai) == 2
        # Two distinct spans.
        spans = sorted((d.start, d.end) for d in oai)
        assert spans[0] != spans[1]
        # Both correctly point at the key.
        for d in oai:
            assert text[d.start:d.end] == key

    def test_two_different_keys_same_shape(self):
        text = (
            "Old key: sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN\n"
            "New key: sk-proj-z9Y8x7W6v5U4t3S2r1Q0pOnM\n"
        )
        detections = scan_text(text)
        oai = [d for d in detections if d.shape == "openai_key"]
        assert len(oai) == 2
        values = sorted(text[d.start:d.end] for d in oai)
        assert values[0] != values[1]

    def test_many_credentials_in_one_message(self):
        """Mass-paste scenario: someone dumps a whole credential
        store into chat. Detector should find all of them and not
        die on the volume."""
        keys = [
            f"sk-proj-q1W{i:02d}rT5y6U7i8O9pAsDfGhJ" for i in range(20)
        ]
        text = "\n".join(f"key{i} = {k}" for i, k in enumerate(keys))
        detections = scan_text(text)
        oai = [d for d in detections if d.shape == "openai_key"]
        assert len(oai) == 20

    def test_adjacent_credentials_no_separator(self):
        """Two credentials with only whitespace between them — both
        should be picked up cleanly."""
        text = "sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN sk-ant-api03-z9Y8x7W6v5U4t3S2r1Q0"
        detections = scan_text(text)
        shapes = sorted(d.shape for d in detections)
        # Both fire; dedup keeps openai_key (specific) over
        # sk_prefix_api_key, and anthropic_key over sk_prefix_api_key.
        assert "openai_key" in shapes
        assert "anthropic_key" in shapes


# ---------------------------------------------------------------------------
# Unicode safety
# ---------------------------------------------------------------------------

class TestUnicodeSafety:

    def test_credential_surrounded_by_emoji(self):
        """Emoji in surrounding text — Python regex on str uses code-
        point offsets, not byte offsets. The matched span should
        still slice the credential cleanly."""
        text = "🔑 my key is sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN ✨ keep secret 🤫"
        detections = scan_text(text)
        oai = [d for d in detections if d.shape == "openai_key"]
        assert len(oai) == 1
        # The slice using the returned offsets gives back the credential
        # exactly, with no emoji bytes intruding.
        assert text[oai[0].start:oai[0].end] == "sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN"

    def test_credential_after_rtl_text(self):
        """Right-to-left script before the credential. Python's regex
        engine treats the input as a code-point stream; offsets are
        sequential."""
        text = "السر هو sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN"  # "the secret is" in Arabic
        detections = scan_text(text)
        oai = [d for d in detections if d.shape == "openai_key"]
        assert len(oai) == 1
        assert text[oai[0].start:oai[0].end] == "sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN"

    def test_credential_in_japanese_context(self):
        text = "パスワード: sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN です"  # "password:" / "is" in Japanese
        detections = scan_text(text)
        oai = [d for d in detections if d.shape == "openai_key"]
        assert len(oai) == 1
        assert text[oai[0].start:oai[0].end] == "sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN"

    def test_zero_width_joiner_doesnt_break_match(self):
        """ZWJ chars between letters shouldn't disrupt the
        credential's character sequence (the ZWJ is between
        characters, not inside the credential)."""
        # ZWJ before the prefix (between emoji and the key text)
        text = "🔑‍sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN"
        detections = scan_text(text)
        oai = [d for d in detections if d.shape == "openai_key"]
        # Position after the ZWJ; the credential is one contiguous run.
        assert len(oai) == 1


# ---------------------------------------------------------------------------
# Markdown / formatting wrapping
# ---------------------------------------------------------------------------

class TestMarkdownFormatting:

    def test_credential_in_inline_code(self):
        text = "Use `sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN` for the test run."
        detections = scan_text(text)
        oai = [d for d in detections if d.shape == "openai_key"]
        assert len(oai) == 1
        # The backticks frame the credential but aren't part of it.
        assert text[oai[0].start:oai[0].end] == "sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN"

    def test_credential_in_fenced_code_block(self):
        text = (
            "Here's the config:\n\n"
            "```\n"
            "OPENAI_API_KEY=sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN\n"
            "```\n\n"
            "Restart the worker after updating."
        )
        detections = scan_text(text)
        assert any(d.shape == "openai_key" for d in detections)


# ---------------------------------------------------------------------------
# Whitespace + line-ending variants
# ---------------------------------------------------------------------------

class TestWhitespaceAndLineEndings:

    def test_crlf_line_endings(self):
        text = "password: GoodPass!2024\r\nnext line"
        detections = scan_text(text)
        line_hits = [d for d in detections if d.shape == "contextual_password_line"]
        assert len(line_hits) == 1
        assert text[line_hits[0].start:line_hits[0].end] == "GoodPass!2024"

    def test_tab_between_key_and_value(self):
        text = "password:\tT3mp@Pass2024Real"
        detections = scan_text(text)
        line_hits = [d for d in detections if d.shape == "contextual_password_line"]
        assert len(line_hits) == 1
        assert text[line_hits[0].start:line_hits[0].end] == "T3mp@Pass2024Real"

    def test_credential_with_leading_spaces(self):
        text = "  sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN  "
        detections = scan_text(text)
        oai = [d for d in detections if d.shape == "openai_key"]
        assert len(oai) == 1
        # Span doesn't include the leading whitespace.
        assert text[oai[0].start:oai[0].end] == "sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN"

    def test_multiline_message_credentials_on_different_lines(self):
        text = (
            "Line 1: nothing special here\n"
            "Line 2: sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN\n"
            "Line 3: also nothing\n"
            "Line 4: ya29.b2C3d4E5f6G7h8I9j0KlMnOpQrSt\n"
            "Line 5: end"
        )
        detections = scan_text(text)
        shapes = sorted(d.shape for d in detections)
        assert "openai_key" in shapes
        assert "google_oauth_access_token" in shapes


# ---------------------------------------------------------------------------
# Very long / many-detection inputs
# ---------------------------------------------------------------------------

class TestLargeInputs:

    def test_long_clean_text_returns_quickly(self):
        """100KB of clean text. Must not time out or generate
        spurious detections. We don't assert wall-clock here
        (test infra is too variable), just that the scan completes
        and returns the expected empty result."""
        text = ("the quick brown fox jumps over the lazy dog. " * 2500)
        start = time.monotonic()
        detections = scan_text(text)
        elapsed = time.monotonic() - start
        assert detections == []
        # Sanity check on order-of-magnitude (should be sub-second).
        # Generous timeout to avoid flakiness on slow CI.
        assert elapsed < 5.0, f"100KB scan took {elapsed:.2f}s"

    def test_long_text_with_one_embedded_credential(self):
        """A real credential buried in a wall of natural-language text.
        Should be found at the correct offset, deep into the text."""
        prefix = "the quick brown fox jumps over the lazy dog. " * 500
        key = "sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN"
        suffix = " end of file."
        text = prefix + key + suffix
        detections = scan_text(text)
        oai = [d for d in detections if d.shape == "openai_key"]
        assert len(oai) == 1
        assert oai[0].start == len(prefix)
        assert text[oai[0].start:oai[0].end] == key

    def test_many_distinct_credentials_no_pathological_slowdown(self):
        """50 distinct credentials shouldn't take dramatically longer
        than 1 — confirming the detector is linear, not quadratic."""
        keys = [
            f"sk-proj-aB{i:04d}cD5e6F7g8H9i0J1k2L3m" for i in range(50)
        ]
        text = "\n".join(f"k{i} = {k}" for i, k in enumerate(keys))
        start = time.monotonic()
        detections = scan_text(text)
        elapsed = time.monotonic() - start
        assert sum(1 for d in detections if d.shape == "openai_key") == 50
        assert elapsed < 5.0, f"50-credential scan took {elapsed:.2f}s"


# ---------------------------------------------------------------------------
# Pathological / null-byte / control-character inputs
# ---------------------------------------------------------------------------

class TestPathologicalInputs:

    def test_null_bytes_in_content(self):
        """Some downstream sources may include null bytes. Detector
        shouldn't crash; behavior on a credential adjacent to a null
        is allowed to be either match-or-miss but must not raise."""
        text = "\x00\x00key=sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN\x00trailer"
        # Just confirms no exception. Detections optional.
        scan_text(text)

    def test_control_chars_around_credential(self):
        """Control chars adjacent to the credential — detector behavior
        depends on whether the previous character lands in the
        lookbehind charset. ``\x1b`` (ESC) is NOT in ``[A-Za-z0-9_-]``,
        so when ESC immediately precedes the prefix, detection
        succeeds. When the ESC is followed by a printable letter
        before the prefix (e.g. ``\x1b[0m`` ends in ``m``), THAT
        letter blocks the lookbehind. This test documents the
        ESC-adjacent case (no intervening letter)."""
        text = "key=\x1bsk-proj-a1B2c3D4e5F6g7H8i9J0kLmN\x1bend"
        detections = scan_text(text)
        assert any(d.shape == "openai_key" for d in detections)

    def test_credential_followed_immediately_by_unicode(self):
        text = "sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN中文text"
        detections = scan_text(text)
        oai = [d for d in detections if d.shape == "openai_key"]
        assert len(oai) == 1
        # The Chinese chars are not in [A-Za-z0-9_-] so they don't
        # extend the match. Credential ends right before them.
        assert text[oai[0].start:oai[0].end] == "sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN"


# ---------------------------------------------------------------------------
# Span correctness invariants
# ---------------------------------------------------------------------------

class TestSpanCorrectness:

    @pytest.mark.parametrize("text", [
        "sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN",
        "Try this: sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN!",
        "🔑 sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN end",
        " sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN ",
        "\nsk-proj-a1B2c3D4e5F6g7H8i9J0kLmN\n",
        "(sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN)",
        "[sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN]",
    ])
    def test_span_slices_exactly_the_credential(self, text):
        """Across surrounding-context variations, the returned
        ``(start, end)`` always slices to exactly the credential
        bytes — no leading/trailing punctuation or whitespace."""
        detections = scan_text(text)
        oai = [d for d in detections if d.shape == "openai_key"]
        assert len(oai) == 1
        assert text[oai[0].start:oai[0].end] == "sk-proj-a1B2c3D4e5F6g7H8i9J0kLmN"
