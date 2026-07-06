"""Unit tests for the Discord communication provider.

Covers:
- Webhook signature verification with real Ed25519 keypair
- Inbound event parsing (slash commands, message components, ignored types)
- Outbound send (success, rate limits, errors, truncation, thread routing)
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_provider(**overrides):
    """Build a DiscordCommunicationProvider with sensible defaults."""
    from modules.communication_providers.discord import DiscordCommunicationProvider

    defaults = {
        "bot_token": "test-bot-token",
        "application_id": "1234567890",
        "public_key": "00" * 32,  # placeholder; tests that verify use real keys
        "bot_user_id": "9999999999",
    }
    defaults.update(overrides)
    return DiscordCommunicationProvider(**defaults)


def _make_signing_keypair():
    """Generate an Ed25519 keypair and return (public_key_hex, sign_fn)."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key()

    from cryptography.hazmat.primitives import serialization

    public_bytes = public_key.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    public_hex = public_bytes.hex()

    def sign(message: bytes) -> str:
        return private_key.sign(message).hex()

    return public_hex, sign


def _ok_response(json_body=None, status_code=200):
    """Build a fake `requests.Response`-shaped object."""
    response = MagicMock()
    response.status_code = status_code
    response.content = b"{}" if json_body is not None else b""
    response.json = MagicMock(return_value=json_body or {})
    return response


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


class TestDiscordRegistration:
    def test_provider_registers_via_factory(self):
        from modules.communication_providers.factory import (
            _register_default_providers,
            _COMMUNICATION_PROVIDERS,
        )

        _register_default_providers()
        assert "discord" in _COMMUNICATION_PROVIDERS

    def test_capabilities_advertised(self):
        from modules.communication_providers.discord import DiscordCommunicationProvider

        # These are the flags the factory's list_available_providers() reads
        # to advertise the channel surface to operators.
        assert DiscordCommunicationProvider.supports_threads is True
        assert DiscordCommunicationProvider.supports_reactions is True
        assert DiscordCommunicationProvider.supports_files is True
        assert DiscordCommunicationProvider.supports_mentions is True
        assert DiscordCommunicationProvider.supports_dms is True
        assert DiscordCommunicationProvider.max_message_length == 2000


# ---------------------------------------------------------------------------
# Webhook signature verification
# ---------------------------------------------------------------------------


class TestVerifyWebhookSignature:
    def test_returns_false_when_public_key_missing(self):
        provider = _make_provider(public_key=None)
        assert provider.verify_webhook_signature(b"body", {}) is False

    def test_returns_false_when_signature_header_missing(self):
        provider = _make_provider()
        result = provider.verify_webhook_signature(
            b"body",
            {"X-Signature-Timestamp": "1700000000"},
        )
        assert result is False

    def test_returns_false_when_timestamp_header_missing(self):
        provider = _make_provider()
        result = provider.verify_webhook_signature(
            b"body",
            {"X-Signature-Ed25519": "00" * 64},
        )
        assert result is False

    def test_valid_signature_returns_true(self):
        public_hex, sign = _make_signing_keypair()
        provider = _make_provider(public_key=public_hex)

        body = b'{"type": 1}'
        timestamp = "1730000000"
        signature_hex = sign(timestamp.encode() + body)

        result = provider.verify_webhook_signature(
            body,
            {
                "X-Signature-Ed25519": signature_hex,
                "X-Signature-Timestamp": timestamp,
            },
        )
        assert result is True

    def test_invalid_signature_returns_false(self):
        public_hex, sign = _make_signing_keypair()
        provider = _make_provider(public_key=public_hex)

        body = b'{"type": 1}'
        timestamp = "1730000000"
        # Sign a different body, then submit the wrong signature.
        signature_hex = sign(timestamp.encode() + b"wrong-body")

        result = provider.verify_webhook_signature(
            body,
            {
                "X-Signature-Ed25519": signature_hex,
                "X-Signature-Timestamp": timestamp,
            },
        )
        assert result is False

    def test_lowercase_headers_accepted(self):
        public_hex, sign = _make_signing_keypair()
        provider = _make_provider(public_key=public_hex)

        body = b'{"type": 1}'
        timestamp = "1730000000"
        signature_hex = sign(timestamp.encode() + body)

        result = provider.verify_webhook_signature(
            body,
            {
                "x-signature-ed25519": signature_hex,
                "x-signature-timestamp": timestamp,
            },
        )
        assert result is True

    def test_malformed_hex_returns_false(self):
        public_hex, _ = _make_signing_keypair()
        provider = _make_provider(public_key=public_hex)

        result = provider.verify_webhook_signature(
            b"body",
            {
                "X-Signature-Ed25519": "not-hex",
                "X-Signature-Timestamp": "1730000000",
            },
        )
        assert result is False


# ---------------------------------------------------------------------------
# Inbound event parsing
# ---------------------------------------------------------------------------


class TestParseInboundEvent:
    def test_ping_returns_none(self):
        provider = _make_provider()
        assert provider.parse_inbound_event({"type": 1}) is None

    def test_autocomplete_returns_none(self):
        provider = _make_provider()
        assert provider.parse_inbound_event({"type": 4, "channel_id": "c", "id": "i"}) is None

    def test_modal_submit_returns_none(self):
        provider = _make_provider()
        assert provider.parse_inbound_event({"type": 5, "channel_id": "c", "id": "i"}) is None

    def test_application_command_renders_text(self):
        provider = _make_provider()
        payload = {
            "type": 2,
            "id": "interaction-1",
            "channel_id": "channel-1",
            "guild_id": "guild-1",
            "application_id": "app-1",
            "token": "tok",
            "data": {
                "name": "ask",
                "options": [
                    {"name": "question", "value": "what is the time"},
                ],
            },
            "member": {
                "user": {"id": "user-1", "username": "alice"},
            },
        }

        msg = provider.parse_inbound_event(payload)
        assert msg is not None
        assert msg.text == "/ask what is the time"
        assert msg.channel_id == "channel-1"
        assert msg.workspace_id == "guild-1"
        assert msg.sender_id == "user-1"
        assert msg.sender_name == "alice"
        assert msg.is_direct is False
        assert msg.channel_type == "channel"
        assert msg.mentions_bot is True
        assert msg.metadata["interaction_type"] == 2
        assert msg.metadata["command_name"] == "ask"
        assert msg.metadata["interaction_token"] == "tok"

    def test_application_command_with_no_options(self):
        provider = _make_provider()
        payload = {
            "type": 2,
            "id": "interaction-1",
            "channel_id": "channel-1",
            "guild_id": "guild-1",
            "data": {"name": "help"},
            "member": {"user": {"id": "user-1", "username": "alice"}},
        }
        msg = provider.parse_inbound_event(payload)
        assert msg is not None
        assert msg.text == "/help"

    def test_subcommand_group_options_flattened(self):
        provider = _make_provider()
        payload = {
            "type": 2,
            "id": "interaction-1",
            "channel_id": "channel-1",
            "guild_id": "guild-1",
            "data": {
                "name": "config",
                "options": [
                    {
                        "name": "set",
                        "options": [
                            {"name": "key", "value": "theme"},
                            {"name": "value", "value": "dark"},
                        ],
                    }
                ],
            },
            "member": {"user": {"id": "user-1"}},
        }
        msg = provider.parse_inbound_event(payload)
        assert msg is not None
        assert msg.text == "/config theme dark"

    def test_dm_marked_as_direct(self):
        provider = _make_provider()
        payload = {
            "type": 2,
            "id": "interaction-1",
            "channel_id": "channel-1",
            # no guild_id → DM
            "data": {"name": "ping"},
            "user": {"id": "user-1", "username": "alice"},
        }
        msg = provider.parse_inbound_event(payload)
        assert msg is not None
        assert msg.is_direct is True
        assert msg.channel_type == "dm"
        assert msg.workspace_id is None

    def test_message_component_renders_custom_id(self):
        provider = _make_provider()
        payload = {
            "type": 3,
            "id": "interaction-2",
            "channel_id": "channel-1",
            "guild_id": "guild-1",
            "data": {"custom_id": "approve_request_42"},
            "member": {"user": {"id": "user-1"}},
        }
        msg = provider.parse_inbound_event(payload)
        assert msg is not None
        assert msg.text == "[component:approve_request_42]"
        assert msg.metadata["interaction_type"] == 3

    # B-5 / D-4: component-interaction mention gate.
    #
    # Before this fix every MESSAGE_COMPONENT was marked
    # ``mentions_bot=True``, which bypassed the inbound mention gate
    # and dispatched as an explicit ask to the agent — including
    # clicks on UI buttons that had nothing to do with the agent. Now
    # ``mentions_bot`` is gated on a ``bot:`` / ``agent:`` custom_id
    # prefix opt-in.

    def test_message_component_non_bot_custom_id_does_not_mention_bot(self):
        provider = _make_provider()
        payload = {
            "type": 3,
            "id": "interaction-2",
            "channel_id": "channel-1",
            "guild_id": "guild-1",
            "data": {"custom_id": "like_post:42"},
            "member": {"user": {"id": "user-1"}},
        }
        msg = provider.parse_inbound_event(payload)
        assert msg is not None
        assert msg.mentions_bot is False

    def test_message_component_bot_prefix_marks_mention(self):
        provider = _make_provider()
        payload = {
            "type": 3,
            "id": "interaction-2",
            "channel_id": "channel-1",
            "guild_id": "guild-1",
            "data": {"custom_id": "bot:summarize-this-thread"},
            "member": {"user": {"id": "user-1"}},
        }
        msg = provider.parse_inbound_event(payload)
        assert msg is not None
        assert msg.mentions_bot is True

    def test_message_component_agent_prefix_marks_mention(self):
        """``agent:`` is an alias for ``bot:`` — pick whichever reads
        better in your custom_id namespace."""
        provider = _make_provider()
        payload = {
            "type": 3,
            "id": "interaction-2",
            "channel_id": "channel-1",
            "guild_id": "guild-1",
            "data": {"custom_id": "agent:respond"},
            "member": {"user": {"id": "user-1"}},
        }
        msg = provider.parse_inbound_event(payload)
        assert msg is not None
        assert msg.mentions_bot is True

    def test_message_component_empty_custom_id_does_not_mention_bot(self):
        provider = _make_provider()
        payload = {
            "type": 3,
            "id": "interaction-2",
            "channel_id": "channel-1",
            "guild_id": "guild-1",
            "data": {},  # no custom_id
            "member": {"user": {"id": "user-1"}},
        }
        msg = provider.parse_inbound_event(payload)
        assert msg is not None
        assert msg.mentions_bot is False

    def test_missing_channel_id_returns_none(self):
        provider = _make_provider()
        payload = {
            "type": 2,
            "id": "interaction-1",
            # no channel_id
            "data": {"name": "ask"},
            "member": {"user": {"id": "user-1"}},
        }
        assert provider.parse_inbound_event(payload) is None

    def test_bot_user_marked_as_bot(self):
        provider = _make_provider()
        payload = {
            "type": 2,
            "id": "i",
            "channel_id": "c",
            "guild_id": "g",
            "data": {"name": "ping"},
            "member": {"user": {"id": "u", "username": "bot", "bot": True}},
        }
        msg = provider.parse_inbound_event(payload)
        assert msg is not None
        assert msg.is_bot is True


# ---------------------------------------------------------------------------
# Outbound send
# ---------------------------------------------------------------------------


class TestSendMessage:
    def _build_message(self, **overrides):
        from modules.communication_providers.base import OutboundCommunicationMessage

        defaults = dict(
            channel_id="channel-1",
            text="hello",
        )
        defaults.update(overrides)
        return OutboundCommunicationMessage(**defaults)

    def test_missing_bot_token_returns_error(self):
        provider = _make_provider(bot_token=None)
        result = provider.send_message(self._build_message())
        assert result.success is False
        assert "bot token" in result.error_message.lower()

    def test_successful_send_returns_message_id(self):
        provider = _make_provider()

        with patch(
            "modules.communication_providers.discord.requests.post"
        ) as post, patch(
            "modules.communication_providers.discord.acquire_service_slot"
        ) as acq, patch(
            "modules.communication_providers.discord.release_service_slot"
        ):
            acq.return_value = MagicMock(allowed=True, reason=None)
            post.return_value = _ok_response(
                {"id": "msg-99", "channel_id": "channel-1", "content": "hello"}
            )

            result = provider.send_message(self._build_message())

        assert result.success is True
        assert result.provider_message_id == "msg-99"

        url = post.call_args.args[0]
        assert url.endswith("/channels/channel-1/messages")
        headers = post.call_args.kwargs["headers"]
        assert headers["Authorization"] == "Bot test-bot-token"

    def test_thread_id_routes_to_thread_channel(self):
        """Discord threads are channels; posting to thread_id targets that channel."""
        provider = _make_provider()

        with patch(
            "modules.communication_providers.discord.requests.post"
        ) as post, patch(
            "modules.communication_providers.discord.acquire_service_slot"
        ) as acq, patch(
            "modules.communication_providers.discord.release_service_slot"
        ):
            acq.return_value = MagicMock(allowed=True, reason=None)
            post.return_value = _ok_response({"id": "msg-99"})

            provider.send_message(
                self._build_message(channel_id="channel-1", thread_id="thread-7")
            )

        url = post.call_args.args[0]
        assert url.endswith("/channels/thread-7/messages")

    def test_reply_to_message_id_sets_message_reference(self):
        provider = _make_provider()

        with patch(
            "modules.communication_providers.discord.requests.post"
        ) as post, patch(
            "modules.communication_providers.discord.acquire_service_slot"
        ) as acq, patch(
            "modules.communication_providers.discord.release_service_slot"
        ):
            acq.return_value = MagicMock(allowed=True, reason=None)
            post.return_value = _ok_response({"id": "msg-99"})

            provider.send_message(
                self._build_message(reply_to_message_id="parent-msg-1")
            )

        import json

        body = json.loads(post.call_args.kwargs["data"])
        assert body["message_reference"] == {
            "message_id": "parent-msg-1",
            "fail_if_not_exists": False,
        }

    def test_truncates_message_over_max_length(self):
        provider = _make_provider()
        long_text = "a" * 3000  # over Discord's 2000 limit

        with patch(
            "modules.communication_providers.discord.requests.post"
        ) as post, patch(
            "modules.communication_providers.discord.acquire_service_slot"
        ) as acq, patch(
            "modules.communication_providers.discord.release_service_slot"
        ):
            acq.return_value = MagicMock(allowed=True, reason=None)
            post.return_value = _ok_response({"id": "msg-99"})

            result = provider.send_message(self._build_message(text=long_text))

        import json

        body = json.loads(post.call_args.kwargs["data"])
        assert len(body["content"]) == 2000
        assert body["content"].endswith("...")
        assert result.success is True
        assert result.provider_response.get("truncated") is True

    def test_rate_limit_response_returns_error(self):
        provider = _make_provider()

        with patch(
            "modules.communication_providers.discord.requests.post"
        ) as post, patch(
            "modules.communication_providers.discord.acquire_service_slot"
        ) as acq, patch(
            "modules.communication_providers.discord.release_service_slot"
        ), patch(
            "modules.communication_providers.discord.record_service_error"
        ) as rec:
            acq.return_value = MagicMock(allowed=True, reason=None)
            post.return_value = _ok_response(
                {"message": "rate limited", "retry_after": 1.5},
                status_code=429,
            )

            result = provider.send_message(self._build_message())

        assert result.success is False
        assert "Rate limited" in result.error_message
        assert "1.5" in result.error_message
        rec.assert_called_once()

    def test_4xx_returns_error_with_message(self):
        provider = _make_provider()

        with patch(
            "modules.communication_providers.discord.requests.post"
        ) as post, patch(
            "modules.communication_providers.discord.acquire_service_slot"
        ) as acq, patch(
            "modules.communication_providers.discord.release_service_slot"
        ):
            acq.return_value = MagicMock(allowed=True, reason=None)
            post.return_value = _ok_response(
                {"message": "Missing Access", "code": 50001},
                status_code=403,
            )

            result = provider.send_message(self._build_message())

        assert result.success is False
        assert result.error_message == "Missing Access"
        assert result.provider_response.get("code") == 50001

    def test_network_exception_returns_error(self):
        provider = _make_provider()

        with patch(
            "modules.communication_providers.discord.requests.post",
            side_effect=ConnectionError("boom"),
        ), patch(
            "modules.communication_providers.discord.acquire_service_slot"
        ) as acq, patch(
            "modules.communication_providers.discord.release_service_slot"
        ):
            acq.return_value = MagicMock(allowed=True, reason=None)

            result = provider.send_message(self._build_message())

        assert result.success is False
        assert "boom" in result.error_message

    def test_rate_limiter_refusal_returns_error(self):
        provider = _make_provider()

        with patch(
            "modules.communication_providers.discord.requests.post"
        ) as post, patch(
            "modules.communication_providers.discord.acquire_service_slot"
        ) as acq, patch(
            "modules.communication_providers.discord.release_service_slot"
        ):
            acq.return_value = MagicMock(allowed=False, reason="cooldown")
            result = provider.send_message(self._build_message())

        post.assert_not_called()
        assert result.success is False
        assert "cooldown" in result.error_message


# ---------------------------------------------------------------------------
# Interaction-response PATCH path (B-6)
# ---------------------------------------------------------------------------


class TestInteractionResponse:
    """Tests for the Discord interaction-deferred-reply PATCH path.

    Discord interaction webhooks (slash commands, message components,
    modal submits) must be ack'd within 3s — see B-6 in
    ``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md``. The webhook handler
    returns ``{"type": 5}`` (deferred) immediately and the agent's
    eventual reply is PATCHed to
    ``/webhooks/{application_id}/{interaction_token}/messages/@original``
    rather than POSTed to ``/channels/{id}/messages``.

    These tests pin the PATCH path: the URL shape, the absence of the
    bot-token Authorization header (the interaction_token is its own
    auth), the application_id fallback to the provider's own
    application_id, and that no bot token is required at all.
    """

    def _build_interaction_message(self, **overrides):
        from modules.communication_providers.base import (
            OutboundCommunicationMessage,
        )

        defaults = dict(
            channel_id="channel-1",
            text="agent reply",
            metadata={
                "interaction_token": "int-token-xyz",
                "application_id": "app-id-123",
                "interaction_type": 2,
            },
        )
        defaults.update(overrides)
        return OutboundCommunicationMessage(**defaults)

    def test_patches_interaction_webhook_url(self):
        provider = _make_provider()

        with patch(
            "modules.communication_providers.discord.requests.patch"
        ) as p, patch(
            "modules.communication_providers.discord.requests.post"
        ) as post, patch(
            "modules.communication_providers.discord.acquire_service_slot"
        ) as acq, patch(
            "modules.communication_providers.discord.release_service_slot"
        ):
            acq.return_value = MagicMock(allowed=True, reason=None)
            p.return_value = _ok_response({"id": "patched-msg-1"})

            result = provider.send_message(self._build_interaction_message())

        # The channel-POST path must NOT be taken.
        post.assert_not_called()
        # The PATCH URL targets the interaction webhook, not the channel.
        url = p.call_args.args[0]
        assert url.endswith(
            "/webhooks/app-id-123/int-token-xyz/messages/@original"
        )
        assert "/channels/" not in url
        assert result.success is True
        assert result.provider_message_id == "patched-msg-1"

    def test_does_not_send_bot_token_authorization(self):
        """Interaction PATCH auth is the token in the URL; no Bot header."""
        provider = _make_provider()

        with patch(
            "modules.communication_providers.discord.requests.patch"
        ) as p, patch(
            "modules.communication_providers.discord.acquire_service_slot"
        ) as acq, patch(
            "modules.communication_providers.discord.release_service_slot"
        ):
            acq.return_value = MagicMock(allowed=True, reason=None)
            p.return_value = _ok_response({"id": "patched-msg-1"})

            provider.send_message(self._build_interaction_message())

        headers = p.call_args.kwargs["headers"]
        assert "Authorization" not in headers
        assert headers["Content-Type"] == "application/json"

    def test_application_id_falls_back_to_provider_app_id(self):
        """Outbound metadata without application_id uses provider's
        ``application_id`` — the inbound parser may surface only the
        interaction_token if the application_id is implied."""
        provider = _make_provider(application_id="provider-app-id")

        with patch(
            "modules.communication_providers.discord.requests.patch"
        ) as p, patch(
            "modules.communication_providers.discord.acquire_service_slot"
        ) as acq, patch(
            "modules.communication_providers.discord.release_service_slot"
        ):
            acq.return_value = MagicMock(allowed=True, reason=None)
            p.return_value = _ok_response({"id": "patched-msg-1"})

            msg = self._build_interaction_message(
                metadata={"interaction_token": "int-token-only"},
            )
            provider.send_message(msg)

        url = p.call_args.args[0]
        assert url.endswith(
            "/webhooks/provider-app-id/int-token-only/messages/@original"
        )

    def test_works_without_bot_token(self):
        """PATCH path doesn't require a bot token at all — the
        interaction_token in the URL IS the auth, so a provider
        instantiated without a bot_token can still respond to
        interactions."""
        provider = _make_provider(bot_token=None)

        with patch(
            "modules.communication_providers.discord.requests.patch"
        ) as p, patch(
            "modules.communication_providers.discord.acquire_service_slot"
        ) as acq, patch(
            "modules.communication_providers.discord.release_service_slot"
        ):
            acq.return_value = MagicMock(allowed=True, reason=None)
            p.return_value = _ok_response({"id": "patched-msg-1"})

            result = provider.send_message(self._build_interaction_message())

        assert result.success is True
        p.assert_called_once()

    def test_skips_message_reference_on_interaction(self):
        """``message_reference`` is meaningful only on channel POSTs.
        Setting it on an interaction reply would be ignored by Discord
        anyway, but we should not even send it."""
        provider = _make_provider()

        with patch(
            "modules.communication_providers.discord.requests.patch"
        ) as p, patch(
            "modules.communication_providers.discord.acquire_service_slot"
        ) as acq, patch(
            "modules.communication_providers.discord.release_service_slot"
        ):
            acq.return_value = MagicMock(allowed=True, reason=None)
            p.return_value = _ok_response({"id": "patched-msg-1"})

            msg = self._build_interaction_message(
                reply_to_message_id="parent-msg-1",
            )
            provider.send_message(msg)

        import json

        body = json.loads(p.call_args.kwargs["data"])
        assert "message_reference" not in body
        assert body["content"] == "agent reply"

    def test_interaction_4xx_returns_error(self):
        provider = _make_provider()

        with patch(
            "modules.communication_providers.discord.requests.patch"
        ) as p, patch(
            "modules.communication_providers.discord.acquire_service_slot"
        ) as acq, patch(
            "modules.communication_providers.discord.release_service_slot"
        ):
            acq.return_value = MagicMock(allowed=True, reason=None)
            p.return_value = _ok_response(
                {"message": "Unknown Webhook", "code": 10015},
                status_code=404,
            )

            result = provider.send_message(self._build_interaction_message())

        assert result.success is False
        assert "Unknown Webhook" in result.error_message

    # B-13: per-(bot, channel) rate-limit scope so a busy channel
    # doesn't starve quiet channels sharing the same bot.

    def test_scope_for_send_distinguishes_channels(self):
        """Two different channels yield two different rate-limit
        scopes — each channel gets its own bucket."""
        provider = _make_provider()
        scope_a = provider._scope_for_send(
            target_channel_id="channel-A", is_interaction_response=False
        )
        scope_b = provider._scope_for_send(
            target_channel_id="channel-B", is_interaction_response=False
        )
        assert scope_a.api_key_id is not None
        assert scope_b.api_key_id is not None
        assert scope_a.api_key_id != scope_b.api_key_id
        # Service-type / provider / ecosystem_id are shared as expected.
        assert scope_a.service_type == "communication"
        assert scope_a.provider == "discord"
        assert scope_b.service_type == "communication"
        assert scope_b.provider == "discord"

    def test_scope_for_send_same_channel_is_stable(self):
        """Repeated sends to the same channel reuse the same scope key
        so they actually share a rate-limit bucket."""
        provider = _make_provider()
        scope1 = provider._scope_for_send(
            target_channel_id="channel-X", is_interaction_response=False
        )
        scope2 = provider._scope_for_send(
            target_channel_id="channel-X", is_interaction_response=False
        )
        assert scope1.api_key_id == scope2.api_key_id

    def test_scope_for_send_interaction_is_channel_independent(self):
        """Interaction PATCHes use the webhook-edit rate-limit family
        on Discord's side; we share the bot-wide bucket for them,
        independent of which channel the original interaction
        originated in."""
        provider = _make_provider()
        scope = provider._scope_for_send(
            target_channel_id="any-channel", is_interaction_response=True
        )
        scope_other_channel = provider._scope_for_send(
            target_channel_id="other-channel", is_interaction_response=True
        )
        # Channel doesn't matter for interactions.
        assert scope.api_key_id == scope_other_channel.api_key_id
        # And it differs from the per-channel send scope.
        send_scope = provider._scope_for_send(
            target_channel_id="any-channel", is_interaction_response=False
        )
        assert scope.api_key_id != send_scope.api_key_id

    def test_scope_carries_ecosystem_id(self):
        provider = _make_provider(ecosystem_id=42)
        scope = provider._scope_for_send(
            target_channel_id="channel-X", is_interaction_response=False
        )
        assert scope.ecosystem_id == 42

    def test_metadata_without_interaction_token_falls_back_to_channel_post(self):
        """Outbound metadata that lacks ``interaction_token`` must NOT
        switch to PATCH — the channel-POST path is the default."""
        provider = _make_provider()

        with patch(
            "modules.communication_providers.discord.requests.post"
        ) as post, patch(
            "modules.communication_providers.discord.requests.patch"
        ) as p, patch(
            "modules.communication_providers.discord.acquire_service_slot"
        ) as acq, patch(
            "modules.communication_providers.discord.release_service_slot"
        ):
            acq.return_value = MagicMock(allowed=True, reason=None)
            post.return_value = _ok_response({"id": "msg-99"})

            from modules.communication_providers.base import (
                OutboundCommunicationMessage,
            )

            provider.send_message(
                OutboundCommunicationMessage(
                    channel_id="channel-1",
                    text="hi",
                    # Metadata present but without interaction_token —
                    # e.g., reply_url for Slack-like providers.
                    metadata={"reply_url": "https://example.com/hook"},
                )
            )

        post.assert_called_once()
        p.assert_not_called()
        url = post.call_args.args[0]
        assert "/channels/channel-1/messages" in url
