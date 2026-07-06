"""Discord Communication Provider.

Inbound: Discord interactions webhook (Ed25519-signed). Slash commands and
component interactions arrive here. Real-time message events on a guild
require the Gateway WebSocket API and are deferred — this provider covers
slash-command-driven agent interactions, which is the standard webhook
pattern for Discord bots.

Outbound: REST POST to ``/channels/{channel_id}/messages`` with the bot
token. For threads, post to the thread's channel id directly (Discord
threads are channels under the hood).
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

import requests

from modules.communication_providers.base import (
    BaseCommunicationProvider,
    CommunicationAttachment,
    CommunicationSendResult,
    InboundCommunicationMessage,
    OutboundCommunicationMessage,
)
from modules.providers.external_service_rate_limiter import (
    ServiceRateLimitScope,
    acquire_service_slot,
    record_service_error,
    release_service_slot,
)

logger = logging.getLogger(__name__)


# Discord interaction types (https://discord.com/developers/docs/interactions/receiving-and-responding#interaction-object-interaction-type)
_INTERACTION_PING = 1
_INTERACTION_APPLICATION_COMMAND = 2
_INTERACTION_MESSAGE_COMPONENT = 3
_INTERACTION_AUTOCOMPLETE = 4
_INTERACTION_MODAL_SUBMIT = 5


class DiscordCommunicationProvider(BaseCommunicationProvider):
    """Discord chat provider via REST API + Ed25519-verified interactions webhooks."""

    provider_name = "discord"
    supports_threads = True
    supports_reactions = True
    supports_files = True
    supports_mentions = True
    supports_dms = True
    supports_typing_indicators = True
    # Discord caps message content at 2000 characters; embeds and components
    # have separate limits we do not address here.
    max_message_length = 2000

    DISPLAY_NAME = "Discord"
    DESCRIPTION = "Discord channel messaging via REST + Ed25519-signed interactions webhooks"

    def __init__(
        self,
        bot_token: Optional[str] = None,
        application_id: Optional[str] = None,
        public_key: Optional[str] = None,
        bot_user_id: Optional[str] = None,
        **config: Any,
    ):
        super().__init__(**config)
        self.bot_token = (
            bot_token or config.get("bot_token") or config.get("access_token")
        )
        self.application_id = application_id or config.get("application_id")
        self.public_key = public_key or config.get("public_key")
        self.bot_user_id = bot_user_id or config.get("bot_user_id")
        self.base_url = config.get("base_url", "https://discord.com/api/v10")
        self.ecosystem_id: Optional[int] = config.get("ecosystem_id")

        # B-13: rate-limit scope is built per send (in ``_scope_for_send``)
        # rather than once per provider instance. Discord enforces limits
        # per-channel for ``/channels/{id}/messages`` and on a separate
        # webhook-edit family for interaction PATCHes; sharing one
        # bot-wide bucket meant a busy channel starved every other
        # channel that used the same bot.

    # ------------------------------------------------------------------ webhook

    def verify_webhook_signature(self, body: bytes, headers: Dict[str, str]) -> bool:
        """Verify the Ed25519 signature on a Discord interactions webhook.

        Discord signs ``timestamp + raw_body`` with the application's Ed25519
        private key. The public key is given in the Discord developer portal
        and stored on the ``CommunicationProvider`` row's ``public_key``
        config field.
        """
        if not self.public_key:
            logger.warning("Discord public key not configured; refusing webhook")
            return False

        signature = headers.get("X-Signature-Ed25519") or headers.get(
            "x-signature-ed25519"
        )
        timestamp = headers.get("X-Signature-Timestamp") or headers.get(
            "x-signature-timestamp"
        )
        if not signature or not timestamp:
            return False

        # Lazy import keeps the module importable in environments without
        # cryptography (factory still loads other providers cleanly).
        try:
            from cryptography.exceptions import InvalidSignature
            from cryptography.hazmat.primitives.asymmetric.ed25519 import (
                Ed25519PublicKey,
            )
        except ImportError:
            logger.error(
                "cryptography package not available; cannot verify Discord signatures"
            )
            return False

        try:
            verify_key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(self.public_key))
            message = timestamp.encode("utf-8") + body
            verify_key.verify(bytes.fromhex(signature), message)
            return True
        except (InvalidSignature, ValueError):
            return False
        except Exception:
            logger.exception("Unexpected error verifying Discord signature")
            return False

    # ------------------------------------------------------------------ inbound

    def parse_inbound_event(
        self, payload: Dict[str, Any]
    ) -> Optional[InboundCommunicationMessage]:
        """Parse a Discord interactions webhook payload into a normalized message.

        Returns ``None`` for events the agent runtime should ignore:
        - PING (type 1): caller's webhook handler must respond with ``{"type": 1}``
          (PONG); no message dispatch.
        - Autocomplete and modal submit (types 4, 5): out of scope for v1.

        Handled:
        - APPLICATION_COMMAND (type 2): slash command invocations. Text is
          rendered as ``/<command> <option_values>`` so the agent sees a
          recognizable form.
        - MESSAGE_COMPONENT (type 3): button/select interactions. Text is
          ``[component:<custom_id>]`` so the agent can route on it.
        """
        interaction_type = payload.get("type")

        if interaction_type == _INTERACTION_PING:
            return None

        component_custom_id: str = ""
        if interaction_type == _INTERACTION_APPLICATION_COMMAND:
            text = self._render_command_text(payload.get("data") or {})
        elif interaction_type == _INTERACTION_MESSAGE_COMPONENT:
            data = payload.get("data") or {}
            component_custom_id = data.get("custom_id") or ""
            text = f"[component:{component_custom_id}]"
        else:
            return None

        channel_id = payload.get("channel_id")
        guild_id = payload.get("guild_id")
        message_id = payload.get("id")

        if not channel_id or not message_id:
            return None

        member = payload.get("member") or {}
        user = member.get("user") or payload.get("user") or {}
        sender_id = user.get("id")
        sender_name = user.get("username") or user.get("global_name")
        is_bot_sender = bool(user.get("bot"))

        is_direct = guild_id is None

        return InboundCommunicationMessage(
            provider_name=self.provider_name,
            channel_id=channel_id,
            channel_name=None,
            channel_type="dm" if is_direct else "channel",
            sender_id=sender_id,
            sender_name=sender_name,
            text=text,
            message_id=message_id,
            thread_id=None,
            is_direct=is_direct,
            is_thread=False,
            is_bot=is_bot_sender,
            # B-5 / D-4: only set ``mentions_bot=True`` for interactions
            # that are unambiguously bot-directed.
            #
            # - APPLICATION_COMMAND (slash commands): always bot-directed —
            #   the user explicitly typed ``/<command>`` against this bot.
            # - MESSAGE_COMPONENT (buttons / selects / modals): may be
            #   bot-directed OR ambient — a button rendered inside a
            #   user-authored embed is clicked for the embed's purpose,
            #   not as a direct ask of the agent. Opt-in by convention:
            #   custom_ids that start with ``bot:`` (or alias ``agent:``)
            #   are treated as explicit asks; everything else is left to
            #   the inbound mention-gate at
            #   ``InboundCommunicationService._should_accept_message``.
            #
            # Without this distinction every component click bypassed the
            # mention gate and was dispatched as a direct ask, even when
            # the user was just navigating UI.
            mentions_bot=self._interaction_is_bot_directed(
                interaction_type, component_custom_id
            ),
            mentioned_user_ids=[],
            workspace_id=guild_id,
            workspace_name=None,
            attachments=[],
            metadata={
                "interaction_type": interaction_type,
                "application_id": payload.get("application_id"),
                "interaction_token": payload.get("token"),
                "command_name": (payload.get("data") or {}).get("name"),
            },
            raw_event=payload,
        )

    # Component-interaction custom_id prefixes that mark a click as an
    # explicit ask of the agent (vs. ambient UI navigation). Author your
    # button / select / modal custom_ids with one of these prefixes when
    # you DO want the agent dispatcher to treat the click as a bot
    # mention. See B-5 / D-4 in
    # docs/plans/AGENT_SELF_INTEGRATION_PLAN.md.
    _BOT_DIRECTED_CUSTOM_ID_PREFIXES = ("bot:", "agent:")

    @classmethod
    def _interaction_is_bot_directed(
        cls, interaction_type: int, component_custom_id: str
    ) -> bool:
        """Whether an interaction is an explicit ask of the bot.

        Slash commands always are; component interactions only when the
        component's ``custom_id`` opts in via the known prefix
        convention.
        """
        if interaction_type == _INTERACTION_APPLICATION_COMMAND:
            return True
        if interaction_type == _INTERACTION_MESSAGE_COMPONENT:
            return any(
                component_custom_id.startswith(prefix)
                for prefix in cls._BOT_DIRECTED_CUSTOM_ID_PREFIXES
            )
        return False

    @staticmethod
    def _render_command_text(data: Dict[str, Any]) -> str:
        """Flatten a slash-command interaction payload into a single text line."""
        command_name = data.get("name") or ""
        rendered_options: List[str] = []
        for opt in data.get("options") or []:
            value = opt.get("value")
            if value is not None:
                rendered_options.append(str(value))
            elif opt.get("options"):
                # Subcommand groups carry their own options list.
                for sub_opt in opt["options"]:
                    sub_value = sub_opt.get("value")
                    if sub_value is not None:
                        rendered_options.append(str(sub_value))
        body = " ".join(rendered_options).strip()
        return f"/{command_name} {body}".strip() if body else f"/{command_name}"

    # ------------------------------------------------------------------ outbound

    def _scope_for_send(
        self,
        *,
        target_channel_id: Optional[str],
        is_interaction_response: bool,
    ) -> ServiceRateLimitScope:
        """Build a per-send rate-limit scope (B-13).

        Discord enforces rate limits per-route + per-channel; sharing a
        single bot-wide bucket meant a busy channel could starve every
        other channel using the same bot. We split into:

        - **Interaction responses** (PATCH ``/webhooks/{app}/{tok}/...``):
          share the bot-wide bucket — Discord rate-limits the
          interaction-webhook family separately from channel sends, but
          we don't have a finer key than the bot itself here.
        - **Channel-message sends**: scope per ``(bot, target_channel)``
          so a busy channel doesn't starve quiet ones sharing the same
          bot.

        The ``api_key_id`` field on ``ServiceRateLimitScope`` is the
        natural place to encode this composite key — the field is
        described as "uniquely identify this rate-limit bucket" and is
        hashed before storage. We feed it ``{bot_token}::ch:{channel_id}``
        (or just the bot_token for interactions) to get distinct buckets
        without adding a new field to the rate-limiter API.
        """
        if is_interaction_response:
            bucket = self.bot_token or "anonymous"
        elif target_channel_id:
            bucket = f"{self.bot_token or ''}::ch:{target_channel_id}"
        else:
            bucket = self.bot_token or "anonymous"
        api_key_hash = (
            ServiceRateLimitScope.hash_api_key(bucket) if bucket else None
        )
        return ServiceRateLimitScope(
            service_type="communication",
            provider="discord",
            api_key_id=api_key_hash,
            ecosystem_id=self.ecosystem_id,
        )

    def send_message(
        self, message: OutboundCommunicationMessage
    ) -> CommunicationSendResult:
        # Route selection: a normal channel message uses bot-token-auth
        # against /channels/{id}/messages. A reply to a deferred
        # interaction (slash command, message component, modal submit)
        # uses the interaction_token as auth against
        # /webhooks/{application_id}/{interaction_token}/messages/@original.
        #
        # The interaction-PATCH path is taken whenever the outbound
        # metadata carries both ``interaction_token`` and ``application_id``
        # — populated by ``InboundCommunicationService._trigger_agent_response``
        # which forwards the Discord parser's metadata (see
        # ``parse_inbound_event`` line ~211). See B-6 in
        # docs/plans/AGENT_SELF_INTEGRATION_PLAN.md.
        outbound_meta = message.metadata or {}
        interaction_token = outbound_meta.get("interaction_token")
        interaction_app_id = (
            outbound_meta.get("application_id") or self.application_id
        )
        is_interaction_response = bool(interaction_token and interaction_app_id)

        if is_interaction_response:
            # PATCHing a deferred interaction doesn't require the bot
            # token — the interaction_token IS the auth (it's a one-shot
            # webhook URL with a 15-minute window from the original
            # interaction).
            pass
        elif not self.bot_token:
            return CommunicationSendResult(
                success=False,
                error_message="Discord bot token not configured",
            )

        # Compute the channel routing first so the rate-limit scope can
        # be per-(bot, channel) for channel sends (B-13).
        target_channel_id = (
            None if is_interaction_response else (message.thread_id or message.channel_id)
        )
        scope = self._scope_for_send(
            target_channel_id=target_channel_id,
            is_interaction_response=is_interaction_response,
        )

        rate_result = acquire_service_slot(scope)
        if not rate_result.allowed:
            logger.warning("Discord rate limited: %s", rate_result.reason)
            return CommunicationSendResult(
                success=False,
                error_message=f"Rate limited: {rate_result.reason}",
            )

        text = message.text or ""
        truncated = False
        if len(text) > self.max_message_length:
            # Leave room for the truncation marker so the result still fits
            # under Discord's 2000-char ceiling.
            text = text[: self.max_message_length - 3] + "..."
            truncated = True

        if is_interaction_response:
            url = (
                f"{self.base_url}/webhooks/{interaction_app_id}"
                f"/{interaction_token}/messages/@original"
            )
            request_headers: Dict[str, str] = {
                "Content-Type": "application/json",
                "User-Agent": "LaborForge-DiscordBot (https://laborforge.io, 1.0)",
            }
        else:
            # Discord threads are channels under the hood; ``target_channel_id``
            # above already resolves thread_id over channel_id.
            url = f"{self.base_url}/channels/{target_channel_id}/messages"
            request_headers = {
                "Authorization": f"Bot {self.bot_token}",
                "Content-Type": "application/json",
                "User-Agent": "LaborForge-DiscordBot (https://laborforge.io, 1.0)",
            }

        body: Dict[str, Any] = {"content": text}
        # message_reference (Discord's threaded reply primitive) is only
        # meaningful for channel-message POSTs. Skip it on the interaction
        # PATCH path — interactions don't reference prior messages.
        if message.reply_to_message_id and not is_interaction_response:
            body["message_reference"] = {
                "message_id": message.reply_to_message_id,
                "fail_if_not_exists": False,
            }

        try:
            if is_interaction_response:
                response = requests.patch(
                    url,
                    headers=request_headers,
                    data=json.dumps(body),
                    timeout=15,
                )
            else:
                response = requests.post(
                    url,
                    headers=request_headers,
                    data=json.dumps(body),
                    timeout=15,
                )
        except Exception as e:
            return CommunicationSendResult(success=False, error_message=str(e))
        finally:
            release_service_slot(scope)

        try:
            data = response.json() if response.content else {}
        except Exception:
            data = {}

        if response.status_code == 429:
            retry_after = (data or {}).get("retry_after")
            record_service_error(scope, "ratelimited")
            return CommunicationSendResult(
                success=False,
                error_message=(
                    f"Rate limited (HTTP 429); retry after {retry_after}s"
                    if retry_after is not None
                    else "Rate limited (HTTP 429)"
                ),
                provider_response=data or {"status_code": 429},
            )

        if response.status_code >= 400:
            error_message = (
                data.get("message")
                or data.get("error")
                or f"Discord API error (HTTP {response.status_code})"
            )
            return CommunicationSendResult(
                success=False,
                error_message=str(error_message),
                provider_response=data or {"status_code": response.status_code},
            )

        result_meta: Dict[str, Any] = {}
        if truncated:
            result_meta["truncated"] = True

        return CommunicationSendResult(
            success=True,
            provider_message_id=data.get("id"),
            provider_response={**data, **result_meta} if result_meta else data,
        )
