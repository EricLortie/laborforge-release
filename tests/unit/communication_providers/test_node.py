"""Unit tests for the Node communication provider.

Covers:
- HMAC-SHA256 webhook signature verification
- Inbound event parsing (field fallbacks, thread_id, required fields)
- Outbound send (signed payload POSTed to reply_url, error handling)
"""

from __future__ import annotations

import hashlib
import hmac
import json
from unittest.mock import MagicMock, patch

import pytest


SHARED_SECRET = "node-shared-secret"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_provider(**overrides):
    """Build a NodeCommunicationProvider with sensible defaults."""
    from modules.communication_providers.node import NodeCommunicationProvider

    defaults = {
        "shared_secret": SHARED_SECRET,
        "node_id": "node-alpha",
        "reply_url": "https://node.example.test/reply",
    }
    defaults.update(overrides)
    return NodeCommunicationProvider(**defaults)


def _sign(body: bytes, secret: str = SHARED_SECRET) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _inbound_payload(**overrides) -> dict:
    payload = {
        "text": "hello from node",
        "channel_id": "conv-1",
        "message_id": "msg-1",
        "sender_id": "peer-user",
        "sender_name": "Peer User",
        "node_id": "node-beta",
        "node_name": "Beta Node",
        "reply_url": "https://node-beta.example.test/reply",
    }
    payload.update(overrides)
    return payload


def _ok_response(status_code=200, text=""):
    response = MagicMock()
    response.status_code = status_code
    response.text = text
    return response


# ---------------------------------------------------------------------------
# Registration & capabilities
# ---------------------------------------------------------------------------


class TestNodeRegistration:
    def test_provider_registers_via_factory(self):
        from modules.communication_providers.factory import (
            _register_default_providers,
            _COMMUNICATION_PROVIDERS,
        )

        _register_default_providers()
        assert "node" in _COMMUNICATION_PROVIDERS

    def test_capabilities_advertised(self):
        from modules.communication_providers.node import NodeCommunicationProvider

        assert NodeCommunicationProvider.provider_name == "node"
        assert NodeCommunicationProvider.supports_threads is True
        assert NodeCommunicationProvider.supports_reactions is False
        assert NodeCommunicationProvider.supports_files is False
        assert NodeCommunicationProvider.supports_mentions is False
        assert NodeCommunicationProvider.supports_dms is True
        assert NodeCommunicationProvider.max_message_length == 8000


# ---------------------------------------------------------------------------
# Webhook signature verification
# ---------------------------------------------------------------------------


class TestVerifyWebhookSignature:
    def test_returns_false_when_shared_secret_missing(self):
        provider = _make_provider(shared_secret=None)
        body = b'{"text": "hi"}'
        assert (
            provider.verify_webhook_signature(
                body, {"X-LaborForge-Node-Signature": _sign(body)}
            )
            is False
        )

    def test_returns_false_when_signature_header_missing(self):
        provider = _make_provider()
        assert provider.verify_webhook_signature(b"body", {}) is False

    def test_valid_signature_returns_true(self):
        provider = _make_provider()
        body = b'{"text": "hi"}'
        result = provider.verify_webhook_signature(
            body, {"X-LaborForge-Node-Signature": _sign(body)}
        )
        assert result is True

    def test_lowercase_header_accepted(self):
        provider = _make_provider()
        body = b'{"text": "hi"}'
        result = provider.verify_webhook_signature(
            body, {"x-laborforge-node-signature": _sign(body)}
        )
        assert result is True

    def test_tampered_body_returns_false(self):
        provider = _make_provider()
        result = provider.verify_webhook_signature(
            b'{"text": "tampered"}',
            {"X-LaborForge-Node-Signature": _sign(b'{"text": "hi"}')},
        )
        assert result is False

    def test_signature_from_wrong_secret_returns_false(self):
        provider = _make_provider()
        body = b'{"text": "hi"}'
        result = provider.verify_webhook_signature(
            body,
            {"X-LaborForge-Node-Signature": _sign(body, secret="attacker-secret")},
        )
        assert result is False

    def test_signature_without_sha256_prefix_rejected(self):
        provider = _make_provider()
        body = b'{"text": "hi"}'
        bare_digest = _sign(body).removeprefix("sha256=")
        result = provider.verify_webhook_signature(
            body, {"X-LaborForge-Node-Signature": bare_digest}
        )
        assert result is False


# ---------------------------------------------------------------------------
# Inbound event parsing
# ---------------------------------------------------------------------------


class TestParseInboundEvent:
    def test_full_payload_parsed(self):
        provider = _make_provider()
        payload = _inbound_payload()
        msg = provider.parse_inbound_event(payload)
        assert msg is not None
        assert msg.provider_name == "node"
        assert msg.text == "hello from node"
        assert msg.channel_id == "conv-1"
        assert msg.message_id == "msg-1"
        assert msg.sender_id == "peer-user"
        assert msg.sender_name == "Peer User"
        assert msg.workspace_id == "node-beta"
        assert msg.workspace_name == "Beta Node"
        assert msg.metadata["reply_url"] == "https://node-beta.example.test/reply"
        assert msg.raw_event == payload

    def test_defaults_dm_direct_not_bot(self):
        provider = _make_provider()
        msg = provider.parse_inbound_event(_inbound_payload())
        assert msg.channel_type == "dm"
        assert msg.is_direct is True
        assert msg.is_bot is False
        assert msg.mentions_bot is False

    def test_explicit_flags_respected(self):
        provider = _make_provider()
        msg = provider.parse_inbound_event(
            _inbound_payload(
                is_direct=False,
                is_bot=True,
                mentions_bot=True,
                channel_type="channel",
            )
        )
        assert msg.is_direct is False
        assert msg.is_bot is True
        assert msg.mentions_bot is True
        assert msg.channel_type == "channel"

    def test_thread_id_used_when_present(self):
        provider = _make_provider()
        msg = provider.parse_inbound_event(_inbound_payload(thread_id="thread-9"))
        assert msg.thread_id == "thread-9"
        assert msg.is_thread is True

    def test_thread_ts_fallback(self):
        provider = _make_provider()
        msg = provider.parse_inbound_event(_inbound_payload(thread_ts="1730.42"))
        assert msg.thread_id == "1730.42"

    def test_thread_id_defaults_to_message_id(self):
        provider = _make_provider()
        msg = provider.parse_inbound_event(_inbound_payload())
        assert msg.thread_id == "msg-1"
        assert msg.is_thread is False

    def test_channel_id_falls_back_to_conversation_key_then_node_id(self):
        provider = _make_provider()
        msg = provider.parse_inbound_event(
            _inbound_payload(channel_id=None, conversation_key="ck-7")
        )
        assert msg.channel_id == "ck-7"

        msg = provider.parse_inbound_event(
            _inbound_payload(channel_id=None, node_id="node-beta")
        )
        assert msg.channel_id == "node-beta"

    def test_event_id_fallback_for_message_id(self):
        provider = _make_provider()
        msg = provider.parse_inbound_event(
            _inbound_payload(message_id=None, event_id="ev-3")
        )
        assert msg.message_id == "ev-3"

    def test_missing_text_returns_none(self):
        provider = _make_provider()
        assert provider.parse_inbound_event(_inbound_payload(text=None)) is None

    def test_missing_channel_returns_none(self):
        provider = _make_provider()
        payload = _inbound_payload(channel_id=None, node_id=None)
        assert provider.parse_inbound_event(payload) is None

    def test_missing_message_id_returns_none(self):
        provider = _make_provider()
        payload = _inbound_payload(message_id=None)
        assert provider.parse_inbound_event(payload) is None

    def test_non_string_ids_coerced_to_str(self):
        provider = _make_provider()
        msg = provider.parse_inbound_event(
            _inbound_payload(channel_id=42, message_id=7, text=123)
        )
        assert msg.channel_id == "42"
        assert msg.message_id == "7"
        assert msg.text == "123"


# ---------------------------------------------------------------------------
# Outbound send
# ---------------------------------------------------------------------------


class TestSendMessage:
    def _build_message(self, **overrides):
        from modules.communication_providers.base import OutboundCommunicationMessage

        defaults = dict(channel_id="conv-1", text="reply text")
        defaults.update(overrides)
        return OutboundCommunicationMessage(**defaults)

    def test_missing_reply_url_returns_error_without_http(self):
        provider = _make_provider(reply_url=None)
        with patch("modules.communication_providers.node.requests.post") as post:
            result = provider.send_message(self._build_message())
        post.assert_not_called()
        assert result.success is False
        assert "reply_url" in result.error_message

    def test_successful_send_posts_signed_payload(self):
        provider = _make_provider()

        with patch("modules.communication_providers.node.requests.post") as post:
            post.return_value = _ok_response(200)
            result = provider.send_message(
                self._build_message(thread_id="thread-9")
            )

        assert result.success is True
        assert result.provider_message_id == "thread-9"
        assert result.provider_response == {"status_code": 200}

        url = post.call_args.args[0]
        assert url == "https://node.example.test/reply"

        body = post.call_args.kwargs["data"]
        payload = json.loads(body)
        assert payload["node_id"] == "node-alpha"
        assert payload["channel_id"] == "conv-1"
        assert payload["thread_id"] == "thread-9"
        assert payload["text"] == "reply text"
        assert "sent_at" in payload

        # The signature must verify against the exact bytes sent.
        headers = post.call_args.kwargs["headers"]
        assert headers["Content-Type"] == "application/json"
        expected = hmac.new(
            SHARED_SECRET.encode("utf-8"), body, hashlib.sha256
        ).hexdigest()
        assert headers["X-LaborForge-Node-Signature"] == f"sha256={expected}"

    def test_metadata_reply_url_overrides_configured_default(self):
        provider = _make_provider()

        with patch("modules.communication_providers.node.requests.post") as post:
            post.return_value = _ok_response(200)
            provider.send_message(
                self._build_message(
                    metadata={"reply_url": "https://override.example.test/hook"}
                )
            )

        assert post.call_args.args[0] == "https://override.example.test/hook"

    def test_send_without_shared_secret_omits_signature_header(self):
        provider = _make_provider(shared_secret=None)

        with patch("modules.communication_providers.node.requests.post") as post:
            post.return_value = _ok_response(200)
            result = provider.send_message(self._build_message())

        assert result.success is True
        headers = post.call_args.kwargs["headers"]
        assert "X-LaborForge-Node-Signature" not in headers

    def test_message_id_falls_back_to_channel_id_without_thread(self):
        provider = _make_provider()

        with patch("modules.communication_providers.node.requests.post") as post:
            post.return_value = _ok_response(200)
            result = provider.send_message(self._build_message())

        assert result.provider_message_id == "conv-1"

    def test_http_error_status_returns_error(self):
        provider = _make_provider()

        with patch("modules.communication_providers.node.requests.post") as post:
            post.return_value = _ok_response(500, text="internal error")
            result = provider.send_message(self._build_message())

        assert result.success is False
        assert "500" in result.error_message
        assert result.provider_response == {
            "status_code": 500,
            "body": "internal error",
        }

    def test_redirect_status_treated_as_error(self):
        """>= 300 is failure — a redirect means the reply never landed."""
        provider = _make_provider()

        with patch("modules.communication_providers.node.requests.post") as post:
            post.return_value = _ok_response(302)
            result = provider.send_message(self._build_message())

        assert result.success is False

    def test_network_exception_returns_error(self):
        provider = _make_provider()

        with patch(
            "modules.communication_providers.node.requests.post",
            side_effect=ConnectionError("connection refused"),
        ):
            result = provider.send_message(self._build_message())

        assert result.success is False
        assert "connection refused" in result.error_message
