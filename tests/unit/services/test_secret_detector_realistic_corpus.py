"""Realistic-corpus tests for ``SecretDetector.scan_text``.

The base detector tests in ``test_secret_detector.py`` exercise each
pattern in isolation with minimal context. This file is the
adversarial / realistic counterpart: messages, log lines, emails,
and pasted snippets shaped the way they actually appear in a running
agent platform.

Two halves:

  - **Positive cases** — content that contains a real credential,
    embedded in plausible surrounding text. Each test asserts the
    detector finds the credential and produces an alert-ready
    detection (correct shape, correct span, the matched text is
    actually the secret).

  - **Adversarial / false-positive cases** — content that LOOKS
    credential-shaped but isn't. Documentation placeholders, test
    fixtures, public IDs, UUIDs, hashes, base64 chunks of non-secret
    data, code samples discussing secrets without containing them.
    Each test asserts the detector either skips entirely or only
    fires low-confidence detections that the auditor agent's policy
    will queue for confirmation rather than auto-scrub.

If the detector misbehaves on any of these, the right fix is in
``modules/services/secret_detector.py`` — not in this test file.
The cases here are what we *want* the system to do, not what it
happens to do today.
"""

from __future__ import annotations

import pytest

from modules.services.secret_detector import (
    DetectedSecret,
    scan_text,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _shapes(detections):
    return [d.shape for d in detections]


def _values(text, detections):
    return [text[d.start:d.end] for d in detections]


# ===========================================================================
# POSITIVE CASES — real credentials embedded in plausible message content
# ===========================================================================

class TestRealChatMessages:
    """Content that looks like an actual chat between a user and an agent."""

    def test_user_pastes_app_password_in_setup_conversation(self):
        text = (
            "Hey, I'm trying to wire up the email binding. My 2FA is on. "
            "Here's the app password Google gave me: jknq enkn nljv qacw\n\n"
            "Should I rotate it after we're done testing?"
        )
        detections = scan_text(text)
        gmail = [d for d in detections if d.shape == "gmail_app_password"]
        assert len(gmail) == 1
        assert text[gmail[0].start:gmail[0].end] == "jknq enkn nljv qacw"

    def test_agent_dictates_credential_back_during_debug(self):
        """Common operational shape: agent reports back what it used."""
        text = (
            "I authenticated against the OpenAI API using key "
            "sk-proj-a1b2c3d4e5f6g7h8i9j0klmn and the request succeeded. "
            "The response had 1842 tokens. Want me to retry with a smaller "
            "batch?"
        )
        detections = scan_text(text)
        openai = [d for d in detections if d.shape == "openai_key"]
        assert len(openai) == 1
        assert text[openai[0].start:openai[0].end].startswith("sk-proj-")

    def test_inbound_email_with_temporary_password(self):
        """Some legacy systems email temporary passwords. The email
        body lands in messages.content via the inbound-email flow."""
        text = (
            "From: noreply@old-system.example.com\n"
            "Subject: Your temporary password\n\n"
            "Hi there,\n\n"
            "Your temporary password is: TempPass!2024Welcome\n\n"
            "Please change it after logging in for the first time.\n"
            "If you didn't request this, contact support.\n"
        )
        detections = scan_text(text)
        # Should catch via contextual_password_line.
        line_hits = [d for d in detections if d.shape == "contextual_password_line"]
        assert len(line_hits) >= 1
        assert any(
            text[d.start:d.end] == "TempPass!2024Welcome"
            for d in line_hits
        )

    def test_user_asks_to_decode_jwt(self):
        """Legit use case (decoding for inspection), but the credential
        is still pasted plaintext into the message."""
        text = (
            "Can you decode this JWT for me? I want to see what's in the "
            "payload:\n\n"
            "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NSIsIm5hbWUiOiJK"
            "b2huIERvZSJ9.SflKxwRJSMeKKF2QT4f\n\n"
            "It came from our auth provider."
        )
        detections = scan_text(text)
        jwt = [d for d in detections if d.shape == "jwt"]
        assert len(jwt) == 1


class TestPastedSnippets:
    """User pastes config files, shell commands, code."""

    def test_dotenv_file_paste_finds_multiple_credentials(self):
        text = (
            "Here's my .env file, can you help me debug?\n\n"
            "OPENAI_API_KEY=sk-proj-abc123def456ghi789jkl012mno\n"
            "ANTHROPIC_API_KEY=sk-ant-api03-x7Y8z9A1b2C3d4E5f6G7h8I9j0\n"
            "DATABASE_URL=postgres://app_user:s3cr3tP@ssword@db.internal:5432/laborforge\n"
            "GMAIL_APP_PASSWORD=jknqenknnljvqacw\n"
            "REDIS_PASSWORD=redis_p@ssword_2024\n"
        )
        detections = scan_text(text)
        shapes = set(_shapes(detections))
        assert "openai_key" in shapes
        assert "anthropic_key" in shapes
        assert "url_embedded_credentials" in shapes
        assert "gmail_app_password" in shapes
        # The REDIS_PASSWORD line should be caught contextually.
        # (postgres URL also covered by url_embedded_credentials.)

    def test_curl_command_with_bearer_token(self):
        text = (
            "I ran this curl and it worked:\n"
            "$ curl -X POST https://api.example.com/v1/things \\\n"
            "    -H \"Authorization: Bearer eyJhbGciOiJIUzI1NiJ9."
            "eyJ1c2VyIjoiYWxpY2UifQ.signature_part_here\" \\\n"
            "    -d '{\"name\": \"thing\"}'"
        )
        detections = scan_text(text)
        assert any(d.shape == "jwt" for d in detections)

    def test_bash_export_command(self):
        text = "$ export OPENAI_API_KEY=sk-proj-q1W2e3R4t5Y6u7I8o9P0aSdFgH"
        detections = scan_text(text)
        assert any(d.shape == "openai_key" for d in detections)

    def test_git_https_with_token(self):
        text = (
            "Push it with the token in the URL:\n"
            "$ git push https://oauth:ghp_RealLookingTokenValue1234@github.com/eric/repo"
        )
        detections = scan_text(text)
        assert any(d.shape == "url_embedded_credentials" for d in detections)

    def test_pem_block_pasted_in_chat(self):
        text = (
            "Here's the key, please don't share:\n\n"
            "-----BEGIN RSA PRIVATE KEY-----\n"
            "MIIEowIBAAKCAQEAxYzABCdef\n"
            "p1Q2w3E4r5T6y7U8i9O0aSdFgHjK1l2m3N4b5V6c7X8z9\n"
            "moredata\n"
            "-----END RSA PRIVATE KEY-----\n\n"
            "Let me know if it works."
        )
        detections = scan_text(text)
        assert any(d.shape == "private_key_pem" for d in detections)


class TestErrorMessagesAndLogs:
    """Workflow / agent error messages that include credentials."""

    def test_stack_trace_with_db_url(self):
        text = (
            "Traceback (most recent call last):\n"
            "  File \"/app/modules/db.py\", line 42, in connect\n"
            "    conn = connect(\"postgres://app:hunter2@db.internal/laborforge\")\n"
            "  File \"/usr/lib/python3.11/asyncpg/connection.py\", line 1234, in connect\n"
            "    raise ConnectionError\n"
            "ConnectionError: could not connect to host db.internal\n"
        )
        detections = scan_text(text)
        assert any(d.shape == "url_embedded_credentials" for d in detections)

    def test_provider_response_logged_with_key(self):
        text = (
            "[2026-05-24 13:38:54] WARN agent.openai: rate limit hit using "
            "key sk-proj-RealKeyValueHere1234567890abcdefghij. "
            "Backing off for 30s and retrying."
        )
        detections = scan_text(text)
        assert any(d.shape == "openai_key" for d in detections)


# ===========================================================================
# ADVERSARIAL / FALSE-POSITIVE CASES — looks like credentials but isn't
# ===========================================================================

class TestDocumentationPlaceholders:
    """Documentation, READMEs, tutorial examples. Should NOT fire."""

    def test_your_key_here_placeholder(self):
        text = "Add your OpenAI key to .env: OPENAI_API_KEY=sk-proj-YOUR-KEY-HERE-PLACEHOLDER"
        detections = scan_text(text)
        # The value is a placeholder. We should either skip the
        # detection entirely or flag at low confidence.
        # Hard requirement: no high-confidence detections.
        assert all(d.confidence < 0.9 for d in detections), (
            f"Placeholder detected at high confidence: {detections}"
        )

    def test_xxxx_only_value_is_skipped(self):
        text = "API_KEY=sk-proj-XXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX"
        detections = scan_text(text)
        # All-X repetition is a placeholder convention.
        assert all(d.confidence < 0.9 for d in detections), detections

    def test_repeated_zero_pattern(self):
        text = "Set TOKEN=sk-ant-00000000000000000000000000 in your config"
        detections = scan_text(text)
        assert all(d.confidence < 0.9 for d in detections), detections

    def test_example_keyword_in_value(self):
        text = "Bearer eyJhbGciOiJIUzI1NiJ9.eyJleGFtcGxlIjoidHJ1ZSJ9.EXAMPLE_SIGNATURE_HERE"
        # The JWT contains the word EXAMPLE explicitly; this is most
        # likely documentation content.
        detections = scan_text(text)
        jwt_hits = [d for d in detections if d.shape == "jwt"]
        # Either no JWT alert, or confidence is reduced for placeholder-y values.
        assert all(d.confidence < 0.9 for d in jwt_hits)

    def test_template_marker_curly_braces(self):
        """Template files often use ``{{API_KEY}}`` as the placeholder."""
        text = 'config = {"api_key": "{{API_KEY}}"}'
        detections = scan_text(text)
        # The value ``{{API_KEY}}`` shouldn't fire as a credential —
        # it's clearly a template placeholder.
        assert all(d.confidence < 0.9 for d in detections), detections


class TestTestFixtures:
    """Common test/fixture passwords that show up in unit-test code, demos, etc."""

    @pytest.mark.parametrize("fixture_password", [
        "hunter2",
        "password",
        "password123",
        "admin",
        "changeme",
        "letmein",
        "qwerty",
        "test123",
    ])
    def test_well_known_fixture_passwords_not_flagged(self, fixture_password):
        """These are widely used test/example passwords. Flagging them
        as real leaks creates noise. They're either intentional fixtures
        (the operator knows what they're doing) or someone is using a
        truly terrible password (Guard's job to surface separately)."""
        text = f"password: {fixture_password}"
        detections = scan_text(text)
        # No high-confidence detection on these — they're fixtures.
        assert all(d.confidence < 0.9 for d in detections), (
            f"Fixture password {fixture_password!r} flagged: {detections}"
        )


class TestPublicIdsAndHashes:
    """Things that LOOK key-shaped but are public identifiers."""

    def test_uuid_v4_not_a_secret(self):
        text = "The request id was 550e8400-e29b-41d4-a716-446655440000."
        detections = scan_text(text)
        assert detections == [], (
            f"UUID flagged as credential: {detections}"
        )

    def test_sha256_hex_not_a_secret(self):
        # 64-char hex string — looks high-entropy but is a hash, not a credential.
        text = "Body hash: 3b8c7f9d1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c2d3e4f5a6b7c8d"
        detections = scan_text(text)
        # Should not match any detector (no provider prefix, no JWT
        # shape, no URL-embedded creds, etc.).
        assert detections == [], detections

    def test_git_commit_sha_not_a_secret(self):
        text = "See commit 4f8c1a3b7d2e9f0a1b6c5d4e3f2a1b9c0d8e7f6a for the fix."
        detections = scan_text(text)
        assert detections == [], detections

    def test_stripe_customer_id_not_a_secret(self):
        """``cus_XXXX`` is a public customer ID, not a credential."""
        text = "Stripe customer id: cus_NffrFeUfNV2Hib for invoice INV-2024-0001"
        detections = scan_text(text)
        assert detections == [], detections

    def test_short_alphanumeric_not_flagged_as_gmail_password(self):
        """16-char lowercase strings exist in the wild (hashes, short
        IDs). Without the 4-group spacing OR a contextual ``password:``
        anchor, we should not auto-classify."""
        # 16-char lowercase string embedded in a hash list.
        text = "The dedupe key is aabbccddeeffgghh and the record id is 12345"
        detections = scan_text(text)
        # Currently the detector will match this as a gmail_app_password
        # since the lookaround constraints are satisfied. Document the
        # intended behavior: contextual confidence at most.
        # If the detector tunes to require nearby "password" or "app password"
        # context, this should not fire at all.
        for d in detections:
            if d.shape == "gmail_app_password":
                # If it fires, only at reduced confidence.
                assert d.confidence < 0.9


class TestEmbeddingsAndBinaryChunks:
    """Long base64-ish chunks that aren't credentials."""

    def test_image_data_uri_not_flagged(self):
        # A truncated PNG data URI — common in agent debug output.
        text = "Avatar: data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAUAAAAFCAYAAACNbyblAAAAHElEQVQI12P4//8/w38GIAXDIBKE0DHxgljNBAAO9TXL0Y4OHwAAAABJRU5ErkJggg=="
        detections = scan_text(text)
        # No detections — this is image data.
        assert detections == [], detections

    def test_embedding_vector_chunk_not_flagged(self):
        text = "embedding=" + ",".join(f"{i * 0.001:.3f}" for i in range(200))
        detections = scan_text(text)
        assert detections == [], detections


class TestDiscussionWithoutCredentials:
    """Conversations ABOUT secrets that don't actually contain any."""

    def test_discussion_of_jwt_without_pasting(self):
        text = (
            "I'm worried about JWT expiration. The token has an exp claim "
            "of 3600 seconds. Should I refresh it client-side or wait for "
            "the 401?"
        )
        detections = scan_text(text)
        assert detections == [], detections

    def test_question_about_password_policy(self):
        text = (
            "Our password policy requires 12 chars minimum and at least "
            "one digit. Do we enforce that at the API layer too?"
        )
        detections = scan_text(text)
        assert detections == [], detections

    def test_runbook_describing_key_rotation(self):
        text = (
            "To rotate the OpenAI API key:\n"
            "1. Generate a new key in the dashboard.\n"
            "2. Update OPENAI_API_KEY in your .env.\n"
            "3. Restart the workers.\n"
            "4. Revoke the old key."
        )
        detections = scan_text(text)
        # ``OPENAI_API_KEY`` is mentioned but no value is assigned.
        assert detections == [], detections


class TestRedactedQuotes:
    """Sometimes operators paste content where the secret has already
    been redacted. We shouldn't fire on the redaction."""

    def test_quoted_error_with_redacted_key(self):
        text = (
            "I got this error from the provider: "
            '"Invalid API key: sk-proj-***** (redacted)"'
        )
        detections = scan_text(text)
        # The pattern ``sk-proj-*****`` shouldn't match (stars aren't
        # in the value charset).
        assert all(d.shape != "openai_key" for d in detections)

    def test_log_with_already_masked_value(self):
        text = "Auth: api_key=sk-proj-1234...wxyz (16 chars, redacted middle)"
        detections = scan_text(text)
        # ``sk-proj-1234...wxyz`` has dots in the middle — not a real
        # key shape because the body charset excludes ``.``.
        assert all(d.shape != "openai_key" for d in detections)


class TestNaturalLanguageProseNotFlagged:
    """Regression: ordinary prose flagged en masse as gmail_app_password.

    The original detector allowed each of the three spaces in the
    4-group layout to be present or absent independently, so any
    two-word English phrase whose letters lined up on 4-char boundaries
    matched. A single hourly scan over agent conversation/summary
    messages produced 298 false-positive ``secret_leak_detected``
    alerts to the superuser inbox (observed 2026-06-15). The strings
    below are the actual matched substrings from that incident.

    Real app passwords use consistent spacing (all four groups split,
    or none); these mixed-spacing phrases must not fire.
    """

    # Each is a real false positive from the 2026-06-15 scan: a short
    # word + a longer word (or two 8-letter words) with a single space
    # at a non-canonical boundary.
    PROSE_PHRASES = [
        "this conversation",
        "platform patterns",
        "your capabilities",
        "recalled memories",
        "enforces security",
        "consolidates near",
        "clinical observer",
        "meaningfully with",
    ]

    @pytest.mark.parametrize("phrase", PROSE_PHRASES)
    def test_two_word_prose_not_flagged(self, phrase):
        # As it appears mid-sentence in a message body.
        text = f"The agent {phrase} during the onboarding ritual."
        detections = scan_text(text)
        assert not any(d.shape == "gmail_app_password" for d in detections), (
            f"prose {phrase!r} flagged as gmail_app_password: {detections}"
        )

    def test_summarization_prompt_fragment_no_gmail_alerts(self):
        """A fragment shaped like the summarizer prompt that alone
        generated dozens of alerts in the incident."""
        text = (
            "Analyze this conversation and generate a comprehensive "
            "summary. You must call the create_summary tool to persist "
            "your analysis and update the conversation summarization "
            "status afterwards."
        )
        detections = scan_text(text)
        assert not any(d.shape == "gmail_app_password" for d in detections), detections


class TestGmailAppPasswordRequiresContext:
    """The Gmail app-password shape has no intrinsic structure, so it
    only fires when a password cue sits nearby. A bare lowercase run —
    even in the canonical 4-group spacing — is indistinguishable from
    prose, so without a cue the scanner stays silent.
    """

    def test_canonical_spacing_without_cue_not_flagged(self):
        # Four 4-letter words, single-spaced: matches the canonical
        # layout exactly, but it is prose with no password cue nearby.
        text = "I really wonder when will they come back to the desk."
        detections = scan_text(text)
        assert not any(d.shape == "gmail_app_password" for d in detections), detections

    def test_contiguous_run_without_cue_not_flagged(self):
        # A standalone 16-char lowercase token (a slug / id fragment)
        # with no password context.
        text = "The build artifact is tagged abcdefghijklmnop in the registry."
        detections = scan_text(text)
        assert not any(d.shape == "gmail_app_password" for d in detections), detections

    def test_cue_before_value_fires(self):
        text = "My Gmail app password is wxyz fghj klmn pqrs — store it safely."
        detections = scan_text(text)
        gmail = [d for d in detections if d.shape == "gmail_app_password"]
        assert len(gmail) == 1
        assert text[gmail[0].start:gmail[0].end] == "wxyz fghj klmn pqrs"

    def test_cue_after_value_fires(self):
        # The cue can follow the value too ("<value> is the app password").
        text = "wxyzfghjklmnpqrs is the app password for the email binding."
        detections = scan_text(text)
        assert any(d.shape == "gmail_app_password" for d in detections), detections
