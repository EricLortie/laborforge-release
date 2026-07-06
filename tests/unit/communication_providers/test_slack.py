"""Unit tests for the Slack communication provider.

Covers:
- Capability flags and factory registration
- Webhook signature verification (HMAC-SHA256 v0 scheme, replay window)
- Inbound event parsing (app_mention, message, DMs, threads, files,
  subtype filtering, mention extraction)
- Outbound send (chat.postMessage success, threading, ok=false errors,
  rate limits, network failures)
- Credential handling (missing/aliased access token)
"""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest


SIGNING_SECRET = "test-signing-secret"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_provider(**overrides):
    """Build a SlackCommunicationProvider with sensible defaults."""
    from modules.communication_providers.slack import SlackCommunicationProvider

    defaults = {
        "access_token": "xoxb-test-token",
        "signing_secret": SIGNING_SECRET,
        "bot_user_id": "UBOT123",
    }
    defaults.update(overrides)
    return SlackCommunicationProvider(**defaults)


def _sign(body: bytes, timestamp: str, secret: str = SIGNING_SECRET) -> str:
    """Compute a Slack v0 request signature the way Slack's servers do."""
    base_string = f"v0:{timestamp}:{body.decode('utf-8')}"
    digest = hmac.new(
        secret.encode("utf-8"), base_string.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return f"v0={digest}"


def _now_ts(offset_seconds: int = 0) -> str:
    return str(int(datetime.now(timezone.utc).timestamp()) + offset_seconds)


def _event_payload(event: dict, **envelope_overrides) -> dict:
    """Wrap an event dict in a Slack Events API envelope."""
    payload = {
        "type": "event_callback",
        "team_id": "T12345",
        "api_app_id": "A98765",
        "event_id": "Ev0001",
        "event_time": 1730000000,
        "event": event,
    }
    payload.update(envelope_overrides)
    return payload


def _message_event(**overrides) -> dict:
    event = {
        "type": "message",
        "text": "hello world",
        "channel": "C111",
        "user": "U222",
        "ts": "1730000000.000100",
        "channel_type": "channel",
    }
    event.update(overrides)
    return event


def _ok_response(json_body=None, status_code=200):
    """Build a fake `requests.Response`-shaped object."""
    response = MagicMock()
    response.status_code = status_code
    response.json = MagicMock(return_value=json_body or {})
    return response


# ---------------------------------------------------------------------------
# Registration & capabilities
# ---------------------------------------------------------------------------


class TestSlackRegistration:
    def test_provider_registers_via_factory(self):
        from modules.communication_providers.factory import (
            _register_default_providers,
            _COMMUNICATION_PROVIDERS,
        )

        _register_default_providers()
        assert "slack" in _COMMUNICATION_PROVIDERS

    def test_capabilities_advertised(self):
        from modules.communication_providers.slack import SlackCommunicationProvider

        # These are the flags the factory's list_available_providers() reads
        # to advertise the channel surface to operators.
        assert SlackCommunicationProvider.provider_name == "slack"
        assert SlackCommunicationProvider.supports_threads is True
        assert SlackCommunicationProvider.supports_reactions is True
        assert SlackCommunicationProvider.supports_files is True
        assert SlackCommunicationProvider.supports_mentions is True
        assert SlackCommunicationProvider.supports_dms is True
        assert SlackCommunicationProvider.supports_typing_indicators is False
        assert SlackCommunicationProvider.max_message_length == 40000


# ---------------------------------------------------------------------------
# Credential handling
# ---------------------------------------------------------------------------


class TestCredentialHandling:
    def test_bot_token_config_alias_used_as_access_token(self):
        """The factory may pass ``bot_token`` in provider_config; the
        constructor must accept it as the access token."""
        provider = _make_provider(access_token=None, bot_token="xoxb-alias")
        assert provider.access_token == "xoxb-alias"

    def test_access_token_config_alias(self):
        from modules.communication_providers.slack import SlackCommunicationProvider

        provider = SlackCommunicationProvider(
            signing_secret=SIGNING_SECRET,
            **{"access_token": "xoxb-kw"},
        )
        assert provider.access_token == "xoxb-kw"

    def test_missing_access_token_send_returns_error_without_http(self):
        provider = _make_provider(access_token=None)
        from modules.communication_providers.base import OutboundCommunicationMessage

        with patch("modules.communication_providers.slack.requests.post") as post:
            result = provider.send_message(
                OutboundCommunicationMessage(channel_id="C1", text="hi")
            )

        post.assert_not_called()
        assert result.success is False
        assert "access token" in result.error_message.lower()

    def test_rate_limit_scope_hashes_token_and_carries_ecosystem(self):
        provider = _make_provider(ecosystem_id=42)
        scope = provider._rate_limit_scope
        assert scope.service_type == "communication"
        assert scope.provider == "slack"
        assert scope.ecosystem_id == 42
        # The scope must never carry the raw token.
        assert scope.api_key_id is not None
        assert "xoxb-test-token" not in str(scope.api_key_id)

    def test_rate_limit_scope_without_token_has_no_api_key_id(self):
        provider = _make_provider(access_token=None)
        assert provider._rate_limit_scope.api_key_id is None


# ---------------------------------------------------------------------------
# Webhook signature verification
# ---------------------------------------------------------------------------


class TestVerifyWebhookSignature:
    def test_returns_false_when_signing_secret_missing(self):
        provider = _make_provider(signing_secret=None)
        body = b'{"type": "event_callback"}'
        ts = _now_ts()
        assert (
            provider.verify_webhook_signature(
                body,
                {"X-Slack-Request-Timestamp": ts, "X-Slack-Signature": _sign(body, ts)},
            )
            is False
        )

    def test_returns_false_when_signature_header_missing(self):
        provider = _make_provider()
        result = provider.verify_webhook_signature(
            b"body", {"X-Slack-Request-Timestamp": _now_ts()}
        )
        assert result is False

    def test_returns_false_when_timestamp_header_missing(self):
        provider = _make_provider()
        body = b"body"
        result = provider.verify_webhook_signature(
            body, {"X-Slack-Signature": _sign(body, _now_ts())}
        )
        assert result is False

    def test_valid_signature_returns_true(self):
        provider = _make_provider()
        body = b'{"type": "event_callback"}'
        ts = _now_ts()
        result = provider.verify_webhook_signature(
            body,
            {"X-Slack-Request-Timestamp": ts, "X-Slack-Signature": _sign(body, ts)},
        )
        assert result is True

    def test_lowercase_headers_accepted(self):
        provider = _make_provider()
        body = b'{"type": "event_callback"}'
        ts = _now_ts()
        result = provider.verify_webhook_signature(
            body,
            {"x-slack-request-timestamp": ts, "x-slack-signature": _sign(body, ts)},
        )
        assert result is True

    def test_invalid_signature_returns_false(self):
        provider = _make_provider()
        body = b'{"type": "event_callback"}'
        ts = _now_ts()
        # Sign a different body, then submit the wrong signature.
        result = provider.verify_webhook_signature(
            body,
            {
                "X-Slack-Request-Timestamp": ts,
                "X-Slack-Signature": _sign(b"tampered-body", ts),
            },
        )
        assert result is False

    def test_signature_from_wrong_secret_returns_false(self):
        provider = _make_provider()
        body = b'{"type": "event_callback"}'
        ts = _now_ts()
        result = provider.verify_webhook_signature(
            body,
            {
                "X-Slack-Request-Timestamp": ts,
                "X-Slack-Signature": _sign(body, ts, secret="attacker-secret"),
            },
        )
        assert result is False

    def test_replay_older_than_five_minutes_rejected(self):
        """Replay protection: a correctly-signed request whose timestamp is
        stale must be rejected."""
        provider = _make_provider()
        body = b'{"type": "event_callback"}'
        ts = _now_ts(offset_seconds=-(60 * 5 + 30))  # 5.5 min old
        result = provider.verify_webhook_signature(
            body,
            {"X-Slack-Request-Timestamp": ts, "X-Slack-Signature": _sign(body, ts)},
        )
        assert result is False

    def test_future_timestamp_beyond_window_rejected(self):
        """The window is absolute — a far-future timestamp (clock forgery)
        is rejected too."""
        provider = _make_provider()
        body = b'{"type": "event_callback"}'
        ts = _now_ts(offset_seconds=60 * 5 + 30)
        result = provider.verify_webhook_signature(
            body,
            {"X-Slack-Request-Timestamp": ts, "X-Slack-Signature": _sign(body, ts)},
        )
        assert result is False

    def test_recent_timestamp_within_window_accepted(self):
        provider = _make_provider()
        body = b'{"type": "event_callback"}'
        ts = _now_ts(offset_seconds=-60)  # 1 min old — inside window
        result = provider.verify_webhook_signature(
            body,
            {"X-Slack-Request-Timestamp": ts, "X-Slack-Signature": _sign(body, ts)},
        )
        assert result is True

    def test_non_integer_timestamp_rejected(self):
        provider = _make_provider()
        body = b"body"
        result = provider.verify_webhook_signature(
            body,
            {
                "X-Slack-Request-Timestamp": "not-a-number",
                "X-Slack-Signature": _sign(body, "not-a-number"),
            },
        )
        assert result is False


# ---------------------------------------------------------------------------
# Inbound event parsing
# ---------------------------------------------------------------------------


class TestParseInboundEvent:
    def test_url_verification_returns_none(self):
        """The Events API handshake carries no ``event`` key. The provider
        must not treat it as a message — the challenge echo is handled at
        the router layer (modules/api/communication_webhooks.py)."""
        provider = _make_provider()
        payload = {"type": "url_verification", "challenge": "challenge-token-abc"}
        assert provider.parse_inbound_event(payload) is None

    def test_unknown_event_type_returns_none(self):
        provider = _make_provider()
        payload = _event_payload({"type": "reaction_added", "channel": "C1"})
        assert provider.parse_inbound_event(payload) is None

    def test_empty_payload_returns_none(self):
        provider = _make_provider()
        assert provider.parse_inbound_event({}) is None

    def test_message_event_parsed(self):
        provider = _make_provider()
        payload = _event_payload(_message_event())
        msg = provider.parse_inbound_event(payload)
        assert msg is not None
        assert msg.provider_name == "slack"
        assert msg.text == "hello world"
        assert msg.channel_id == "C111"
        assert msg.sender_id == "U222"
        assert msg.message_id == "1730000000.000100"
        assert msg.channel_type == "channel"
        assert msg.is_direct is False
        assert msg.is_thread is False
        assert msg.is_bot is False
        assert msg.mentions_bot is False
        assert msg.workspace_id == "T12345"
        assert msg.raw_event == payload

    def test_metadata_carries_envelope_fields(self):
        provider = _make_provider()
        payload = _event_payload(_message_event())
        msg = provider.parse_inbound_event(payload)
        assert msg.metadata["event_id"] == "Ev0001"
        assert msg.metadata["event_time"] == 1730000000
        assert msg.metadata["api_app_id"] == "A98765"

    def test_app_mention_marks_mentions_bot(self):
        """app_mention events mention the bot by definition, even when the
        provider has no bot_user_id configured to regex-match against."""
        provider = _make_provider(bot_user_id=None)
        payload = _event_payload(
            _message_event(type="app_mention", text="hey <@UBOT123> help")
        )
        msg = provider.parse_inbound_event(payload)
        assert msg is not None
        assert msg.mentions_bot is True

    def test_mention_regex_detects_bot_user_id(self):
        provider = _make_provider(bot_user_id="UBOT123")
        payload = _event_payload(_message_event(text="hi <@UBOT123> and <@U999>"))
        msg = provider.parse_inbound_event(payload)
        assert msg.mentions_bot is True
        assert msg.mentioned_user_ids == ["UBOT123", "U999"]

    def test_mention_of_other_user_does_not_mention_bot(self):
        provider = _make_provider(bot_user_id="UBOT123")
        payload = _event_payload(_message_event(text="hi <@U999>"))
        msg = provider.parse_inbound_event(payload)
        assert msg.mentions_bot is False
        assert msg.mentioned_user_ids == ["U999"]

    def test_bare_bot_id_without_mention_syntax_not_a_mention(self):
        """Only the ``<@ID>`` form is a mention — the raw ID in prose isn't."""
        provider = _make_provider(bot_user_id="UBOT123")
        payload = _event_payload(_message_event(text="ping UBOT123 please"))
        msg = provider.parse_inbound_event(payload)
        assert msg.mentions_bot is False
        assert msg.mentioned_user_ids == []

    def test_mention_without_configured_bot_user_id(self):
        provider = _make_provider(bot_user_id=None)
        payload = _event_payload(_message_event(text="hi <@UBOT123>"))
        msg = provider.parse_inbound_event(payload)
        assert msg.mentions_bot is False
        assert msg.mentioned_user_ids == ["UBOT123"]

    def test_dm_channel_detected_by_prefix(self):
        provider = _make_provider()
        payload = _event_payload(
            _message_event(channel="D555", channel_type="im")
        )
        msg = provider.parse_inbound_event(payload)
        assert msg.is_direct is True
        assert msg.channel_type == "im"

    def test_thread_reply_sets_is_thread_and_thread_id(self):
        provider = _make_provider()
        payload = _event_payload(
            _message_event(ts="1730000010.000200", thread_ts="1730000000.000100")
        )
        msg = provider.parse_inbound_event(payload)
        assert msg.is_thread is True
        assert msg.thread_id == "1730000000.000100"
        assert msg.message_id == "1730000010.000200"

    def test_thread_parent_message_not_marked_as_thread(self):
        """Slack sets thread_ts == ts on the thread's root message; that is
        not a threaded *reply*."""
        provider = _make_provider()
        payload = _event_payload(
            _message_event(ts="1730000000.000100", thread_ts="1730000000.000100")
        )
        msg = provider.parse_inbound_event(payload)
        assert msg.is_thread is False

    def test_non_thread_message_thread_id_defaults_to_ts(self):
        """Without thread_ts, thread_id falls back to the message ts so a
        reply can start a thread rooted on this message."""
        provider = _make_provider()
        payload = _event_payload(_message_event(ts="1730000000.000100"))
        msg = provider.parse_inbound_event(payload)
        assert msg.thread_id == "1730000000.000100"

    def test_bot_message_subtype_filtered(self):
        provider = _make_provider()
        payload = _event_payload(_message_event(subtype="bot_message"))
        assert provider.parse_inbound_event(payload) is None

    def test_message_changed_subtype_filtered(self):
        provider = _make_provider()
        payload = _event_payload(_message_event(subtype="message_changed"))
        assert provider.parse_inbound_event(payload) is None

    def test_message_deleted_subtype_filtered(self):
        provider = _make_provider()
        payload = _event_payload(_message_event(subtype="message_deleted"))
        assert provider.parse_inbound_event(payload) is None

    def test_other_subtype_still_parsed(self):
        """Only the three noisy subtypes are dropped; e.g. file_share
        messages flow through."""
        provider = _make_provider()
        payload = _event_payload(_message_event(subtype="file_share"))
        assert provider.parse_inbound_event(payload) is not None

    def test_self_message_filtered(self):
        """The bot's own chat.postMessage messages arrive as plain 'message'
        events (no bot_message subtype) and must be dropped to prevent an
        echo loop."""
        provider = _make_provider(bot_user_id="UBOT123")
        payload = _event_payload(_message_event(user="UBOT123"))
        assert provider.parse_inbound_event(payload) is None

    def test_message_with_bot_id_marked_as_bot(self):
        """Messages posted by other Slack apps carry bot_id with no
        'bot_message' subtype; they must surface with is_bot=True."""
        provider = _make_provider()
        payload = _event_payload(_message_event(bot_id="B777"))
        msg = provider.parse_inbound_event(payload)
        assert msg is not None
        assert msg.is_bot is True

    def test_missing_channel_returns_none(self):
        provider = _make_provider()
        payload = _event_payload(_message_event(channel=None))
        assert provider.parse_inbound_event(payload) is None

    def test_missing_ts_returns_none(self):
        provider = _make_provider()
        payload = _event_payload(_message_event(ts=None))
        assert provider.parse_inbound_event(payload) is None

    def test_empty_text_still_parses(self):
        """A message with files but no text has text='' — it must still
        parse so attachments reach the agent."""
        provider = _make_provider()
        payload = _event_payload(_message_event(text=None))
        msg = provider.parse_inbound_event(payload)
        assert msg is not None
        assert msg.text == ""

    def test_file_attachments_normalized(self):
        provider = _make_provider()
        payload = _event_payload(
            _message_event(
                files=[
                    {
                        "id": "F001",
                        "name": "report.pdf",
                        "mimetype": "application/pdf",
                        "url_private": "https://files.slack.com/F001",
                        "size": 2048,
                    },
                    {"id": "F002", "name": "notes.txt"},
                ]
            )
        )
        msg = provider.parse_inbound_event(payload)
        assert len(msg.attachments) == 2
        first = msg.attachments[0]
        assert first.filename == "report.pdf"
        assert first.content_type == "application/pdf"
        assert first.url == "https://files.slack.com/F001"
        assert first.size_bytes == 2048
        assert first.metadata["file_id"] == "F001"
        assert msg.attachments[1].filename == "notes.txt"

    def test_no_files_yields_empty_attachments(self):
        provider = _make_provider()
        payload = _event_payload(_message_event())
        msg = provider.parse_inbound_event(payload)
        assert msg.attachments == []


# ---------------------------------------------------------------------------
# Outbound send
# ---------------------------------------------------------------------------


class TestSendMessage:
    def _build_message(self, **overrides):
        from modules.communication_providers.base import OutboundCommunicationMessage

        defaults = dict(channel_id="C111", text="hello")
        defaults.update(overrides)
        return OutboundCommunicationMessage(**defaults)

    def _patched_send(self, provider, message, response=None, side_effect=None):
        """Run send_message with the rate limiter and requests stubbed.

        Returns (result, post_mock, acquire_mock, release_mock, record_mock).
        """
        with patch(
            "modules.communication_providers.slack.requests.post"
        ) as post, patch(
            "modules.communication_providers.slack.acquire_service_slot"
        ) as acq, patch(
            "modules.communication_providers.slack.release_service_slot"
        ) as rel, patch(
            "modules.communication_providers.slack.record_service_error"
        ) as rec:
            acq.return_value = MagicMock(allowed=True, reason=None)
            if side_effect is not None:
                post.side_effect = side_effect
            else:
                post.return_value = response or _ok_response({"ok": True, "ts": "1.1"})

            result = provider.send_message(message)

        return result, post, acq, rel, rec

    def test_successful_send_returns_ts_as_message_id(self):
        provider = _make_provider()
        result, post, _, rel, _ = self._patched_send(
            provider,
            self._build_message(),
            response=_ok_response(
                {"ok": True, "ts": "1730000000.000300", "channel": "C111"}
            ),
        )

        assert result.success is True
        assert result.provider_message_id == "1730000000.000300"
        assert result.provider_response["channel"] == "C111"
        rel.assert_called_once()

        url = post.call_args.args[0]
        assert url == "https://slack.com/api/chat.postMessage"
        headers = post.call_args.kwargs["headers"]
        assert headers["Authorization"] == "Bearer xoxb-test-token"
        assert "application/json" in headers["Content-Type"]

        body = json.loads(post.call_args.kwargs["data"])
        assert body["channel"] == "C111"
        assert body["text"] == "hello"
        assert body["mrkdwn"] is True
        assert "thread_ts" not in body

    def test_custom_base_url_respected(self):
        provider = _make_provider(base_url="https://slack.example.test/api")
        _, post, _, _, _ = self._patched_send(provider, self._build_message())
        assert post.call_args.args[0] == "https://slack.example.test/api/chat.postMessage"

    def test_thread_id_sent_as_thread_ts(self):
        provider = _make_provider()
        _, post, _, _, _ = self._patched_send(
            provider,
            self._build_message(thread_id="1730000000.000100"),
        )
        body = json.loads(post.call_args.kwargs["data"])
        assert body["thread_ts"] == "1730000000.000100"

    def test_slack_api_error_ok_false_returns_error(self):
        provider = _make_provider()
        result, _, _, _, rec = self._patched_send(
            provider,
            self._build_message(),
            response=_ok_response({"ok": False, "error": "channel_not_found"}),
        )
        assert result.success is False
        assert result.error_message == "channel_not_found"
        assert result.provider_response == {"ok": False, "error": "channel_not_found"}
        # Not a rate-limit error — no cooldown recorded.
        rec.assert_not_called()

    def test_ok_false_without_error_field_uses_generic_message(self):
        provider = _make_provider()
        result, _, _, _, _ = self._patched_send(
            provider,
            self._build_message(),
            response=_ok_response({"ok": False}),
        )
        assert result.success is False
        assert result.error_message == "Slack API error"

    def test_ratelimited_error_records_cooldown(self):
        provider = _make_provider()
        result, _, _, _, rec = self._patched_send(
            provider,
            self._build_message(),
            response=_ok_response(
                {"ok": False, "error": "ratelimited"}, status_code=429
            ),
        )
        assert result.success is False
        assert result.error_message == "ratelimited"
        rec.assert_called_once()
        # Cooldown is recorded against this provider instance's scope.
        assert rec.call_args.args[0] is provider._rate_limit_scope

    def test_http_429_without_error_string_still_records_cooldown(self):
        provider = _make_provider()
        result, _, _, _, rec = self._patched_send(
            provider,
            self._build_message(),
            response=_ok_response({"ok": False, "error": "something_else"}, status_code=429),
        )
        assert result.success is False
        rec.assert_called_once()

    def test_rate_limiter_refusal_short_circuits(self):
        provider = _make_provider()

        with patch(
            "modules.communication_providers.slack.requests.post"
        ) as post, patch(
            "modules.communication_providers.slack.acquire_service_slot"
        ) as acq, patch(
            "modules.communication_providers.slack.release_service_slot"
        ) as rel:
            acq.return_value = MagicMock(allowed=False, reason="cooldown")
            result = provider.send_message(self._build_message())

        post.assert_not_called()
        # No slot was acquired, so none is released.
        rel.assert_not_called()
        assert result.success is False
        assert "cooldown" in result.error_message

    def test_network_exception_returns_error_and_releases_slot(self):
        provider = _make_provider()
        result, _, _, rel, _ = self._patched_send(
            provider,
            self._build_message(),
            side_effect=ConnectionError("connection refused"),
        )
        assert result.success is False
        assert "connection refused" in result.error_message
        # The slot must be released even when the request raises.
        rel.assert_called_once()

    def test_non_json_response_returns_error(self):
        provider = _make_provider()
        response = MagicMock()
        response.status_code = 502
        response.json = MagicMock(side_effect=ValueError("not json"))
        result, _, _, _, _ = self._patched_send(
            provider, self._build_message(), response=response
        )
        assert result.success is False
        assert "Invalid JSON response (502)" in result.error_message
