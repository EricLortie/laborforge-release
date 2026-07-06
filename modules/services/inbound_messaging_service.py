"""Inbound messaging dispatcher.

Mirrors :mod:`modules.services.inbound_communication_service` (the chat
dispatcher) for Phase 1 universal-messaging channels — WhatsApp,
Telegram, Signal, RCS, iMessage.

Per inbound webhook:

    1. Find the agent via ``AgentMessagingBinding`` for this provider
       instance + (optionally) channel_address.
    2. Find or create a ``Conversation`` keyed on
       ``(agent_id, channel, remote_address)``. Conversations persist
       across messages from the same person — agents have continuous
       memory of each contact.
    3. Append the inbound as a ``Message`` (sender='user',
       sender_type='external_messaging'), preserving provider metadata
       under the ``msg_*`` prefix.
    4. Trigger ``ConversationGraphExecutor.execute_turn`` and stream
       the response.
    5. Send the agent's reply back via the same provider instance.

The webhook router calls :meth:`process_inbound` once per validated
inbound. Opt-out handling has already happened upstream — by the time
we get here, the message is from a permitted sender.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.messaging_providers import get_messaging_provider
from modules.messaging_providers.base import InboundMessage, MediaAttachment
from modules.models import (
    Agent,
    AgentMessagingBinding,
    CommsProviderInstance,
    Conversation,
    Message,
)

logger = logging.getLogger(__name__)


# Conversations from the same remote address within this window are
# treated as the same conversation. New ones spawn after a long gap so
# unrelated future contact doesn't piggyback on stale history.
_CONVERSATION_RECENCY_DAYS = 30


class InboundMessagingService:
    """Dispatches inbound messaging webhooks into the conversation pipeline."""

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id

    # ----- public entry point ------------------------------------------

    async def process_inbound(
        self,
        *,
        provider_instance: CommsProviderInstance,
        inbound: InboundMessage,
    ) -> Dict[str, Any]:
        """Route one parsed inbound message through the pipeline.

        Returns a small status dict for the webhook router's JSON ack.
        Never raises — failures are logged and surfaced as
        ``status='error'`` so the upstream provider doesn't retry.
        """
        try:
            binding = self._find_binding(provider_instance, inbound)
            if binding is None:
                logger.warning(
                    "[INBOUND_MSG] no agent binding for provider_instance=%s "
                    "channel=%s to=%s — dropping inbound from %s",
                    provider_instance.id, inbound.channel,
                    inbound.to_address, inbound.from_address,
                )
                return {
                    "status": "no_binding",
                    "reason": (
                        f"no agent bound to {inbound.channel} provider "
                        f"{provider_instance.provider_name} for this address"
                    ),
                }

            agent = self.db.get(Agent, int(binding.agent_id))
            if agent is None or not bool(getattr(agent, "enabled", True)):
                logger.warning(
                    "[INBOUND_MSG] binding %s points to missing/disabled agent %s",
                    binding.id, binding.agent_id,
                )
                return {"status": "agent_unavailable"}

            if not binding.can_read:
                return {"status": "blocked", "reason": "binding.can_read=False"}

            # --- Identity & trust gate -------------------------------------
            # Resolve WHO is messaging before the agent (and its tool surface)
            # ever runs. A deep-link "/start <nonce>" claims a pending link;
            # everyone else is gated by verified-contact status.
            # See docs/architecture/EXTERNAL_CONTACT_IDENTITY_AND_TRUST.md.
            from modules.services.contact_service import ContactService
            contacts = ContactService(self.db, self.ecosystem_id)

            nonce = self._extract_start_nonce(inbound.body)
            if nonce:
                linked = contacts.redeem_nonce(
                    channel=inbound.channel, nonce=nonce,
                    address=inbound.from_address,
                )
                self.db.commit()
                await self._send_system_text(
                    provider_instance, inbound,
                    "Linked — your agent can reach you here now."
                    if linked else
                    "That link is invalid or expired. Generate a fresh one in "
                    "LaborForge settings and tap it again.",
                )
                return {"status": "verified_linked" if linked else "link_failed"}

            decision = contacts.resolve_inbound(inbound.channel, inbound.from_address)
            self.db.commit()
            if decision.status == "blocked":
                return {"status": "blocked_contact"}
            if not decision.allow_agent:
                # Unverified sender: greet + challenge once, then stay quiet for
                # repeats. The agent is never invoked — no LLM spend, no tool
                # surface exposed to an unverified stranger.
                if decision.first_contact:
                    await self._send_system_text(
                        provider_instance, inbound, self._unverified_greeting(),
                    )
                return {
                    "status": "unverified",
                    "trust_tier": decision.trust_tier,
                    "greeted": bool(decision.first_contact),
                }

            conversation, is_new = self._find_or_create_conversation(
                agent=agent, inbound=inbound,
            )
            user_message = self._add_inbound_message(conversation, inbound)
            self.db.commit()

            await self._trigger_agent_response(
                conversation=conversation,
                agent=agent,
                user_message=user_message,
                inbound=inbound,
                provider_instance=provider_instance,
                binding=binding,
            )
            return {
                "status": "dispatched",
                "agent_id": agent.id,
                "conversation_id": conversation.id,
                "conversation_was_new": is_new,
            }
        except Exception as exc:
            logger.exception(
                "[INBOUND_MSG] dispatch failed for provider_instance=%s",
                provider_instance.id,
            )
            return {"status": "error", "error": str(exc)}

    # ----- binding lookup ----------------------------------------------

    def _find_binding(
        self,
        provider_instance: CommsProviderInstance,
        inbound: InboundMessage,
    ) -> Optional[AgentMessagingBinding]:
        """Resolve binding for this inbound.

        Lookup order: exact ``channel_address`` match first (per-address
        binding wins over default), then NULL ``channel_address``
        (the catch-all), then ``is_primary`` as final tiebreak.
        """
        q = self.db.query(AgentMessagingBinding).filter(
            AgentMessagingBinding.comms_provider_instance_id == provider_instance.id,
        )
        if inbound.to_address:
            q = q.filter(
                (AgentMessagingBinding.channel_address == inbound.to_address)
                | (AgentMessagingBinding.channel_address.is_(None))
            )
        else:
            q = q.filter(AgentMessagingBinding.channel_address.is_(None))
        # Address-specific row sorts first; primary breaks ties; oldest wins.
        return q.order_by(
            AgentMessagingBinding.channel_address.is_(None).asc(),  # False (specific) first
            AgentMessagingBinding.is_primary.desc(),
            AgentMessagingBinding.created_at.asc(),
        ).first()

    # ----- conversation upsert -----------------------------------------

    def _find_or_create_conversation(
        self,
        *,
        agent: Agent,
        inbound: InboundMessage,
    ) -> tuple[Conversation, bool]:
        """Find an existing conversation for this contact or create one.

        Match key: ``conversation_metadata.messaging.channel`` +
        ``messaging.remote_address``, scoped to the agent and recent
        within :data:`_CONVERSATION_RECENCY_DAYS`. Older conversations
        from the same contact get a new conversation row so the agent
        sees fresh context rather than reviving a months-old thread.
        """
        cutoff = datetime.now(timezone.utc) - timedelta(days=_CONVERSATION_RECENCY_DAYS)

        # Single-level JSONB keys — matches the convention in
        # inbound_communication_service.py and inbound_email_service.py.
        # Indexing goes against the JSONB ``->>`` operator which is fast
        # for top-level keys but awkward for nested paths.
        existing = (
            self.db.query(Conversation)
            .filter(
                Conversation.agent_id == agent.id,
                Conversation.ecosystem_id == self.ecosystem_id,
                Conversation.updated_at >= cutoff,
                Conversation.conversation_metadata["msg_channel"].astext == inbound.channel,
                Conversation.conversation_metadata["msg_remote_address"].astext == inbound.from_address,
            )
            .order_by(Conversation.updated_at.desc())
            .first()
        )
        if existing is not None:
            now = datetime.now(timezone.utc)
            try:
                existing.updated_at = now
                # Messaging is a continuous thread from the contact's side: a new
                # inbound after an idle timeout should RESUME the conversation, not
                # hit the executor's web-style "conversation expired" block and get
                # silently dropped. Reactivate an idled-out thread and refresh the
                # activity clock so the idle check (SessionManager.check_session_limits,
                # keyed on last_activity_at) doesn't immediately re-expire it.
                from modules.services.session_manager import SessionStatus
                if existing.session_status == SessionStatus.EXPIRED.value:
                    existing.session_status = SessionStatus.ACTIVE.value
                    if hasattr(existing, "execution_paused"):
                        existing.execution_paused = False
                        existing.execution_paused_reason = None
                if hasattr(existing, "last_activity_at"):
                    existing.last_activity_at = now
            except Exception:
                logger.debug("[INBOUND_MSG] conversation reactivate best-effort failed", exc_info=True)
            self.db.add(existing)
            return existing, False

        title = (
            f"{inbound.channel.capitalize()} from {inbound.from_address}"
        )[:200]
        conversation = Conversation(
            agent_id=agent.id,
            ecosystem_id=self.ecosystem_id,
            conversation_type="user-agent",
            title=title,
            conversation_metadata={
                "channel": "messaging",
                "msg_provider": inbound.provider_name,
                "msg_channel": inbound.channel,
                "msg_remote_address": inbound.from_address,
                "msg_our_address": inbound.to_address,
                "msg_first_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        self.db.add(conversation)
        self.db.flush()
        return conversation, True

    # ----- message append ----------------------------------------------

    def _add_inbound_message(
        self, conversation: Conversation, inbound: InboundMessage,
    ) -> Message:
        metadata: Dict[str, Any] = {
            "msg_provider": inbound.provider_name,
            "msg_channel": inbound.channel,
            "msg_from": inbound.from_address,
            "msg_to": inbound.to_address,
            "msg_provider_message_id": inbound.provider_message_id,
            "msg_in_reply_to": inbound.in_reply_to,
            "msg_received_at": inbound.received_at,
        }
        if inbound.media:
            metadata["msg_media"] = [
                {
                    "kind": m.kind,
                    "mime_type": m.mime_type,
                    "url": m.url,
                    "filename": m.filename,
                    "caption": m.caption,
                }
                for m in inbound.media
            ]
        # Inbound async-messaging channels (SMS/Telegram/WhatsApp/etc).
        # kind="messaging" — sender_type is "external_messaging".
        from modules.conversations.message_builder import MessageBuilder
        message = MessageBuilder.from_external(
            inbound.channel,
            inbound.body or "",
            conversation=conversation,
            kind="messaging",
            external_address=inbound.from_address,
            message_metadata=metadata,
            created_at=datetime.now(timezone.utc),
        )
        self.db.add(message)
        # Counter sync is handled by the model trigger; updated_at is
        # touched here for the listing's "recently updated" sort.
        try:
            conversation.updated_at = datetime.now(timezone.utc)
        except Exception:
            pass
        self.db.flush()
        return message

    # ----- agent trigger + reply send-back -----------------------------

    async def _trigger_agent_response(
        self,
        *,
        conversation: Conversation,
        agent: Agent,
        user_message: Message,
        inbound: InboundMessage,
        provider_instance: CommsProviderInstance,
        binding: AgentMessagingBinding,
    ) -> None:
        """Run the agent against the inbound message and send the reply back.

        Wrapped in a broad try/except — webhook responses must remain
        2xx unless the upstream provider should retry. A failure here
        is an internal bug, not a "please redeliver".
        """
        try:
            from modules.conversations.graph_executor import ConversationGraphExecutor
            from modules.providers.llm_priority import LLMPriority

            executor = ConversationGraphExecutor(self.db)
            response_parts: List[str] = []
            blocked = False

            async for chunk in executor.execute_turn(
                conversation=conversation,
                user_message=user_message.content,
                user=None,
                metadata={
                    "activity_category": "inbound_messaging",
                    # Modality so the agent replies chat-style (brief), not web-app-style.
                    # SMS keeps its hard 160-char modality; other async channels use 'messaging'.
                    "content_type": ("sms" if inbound.channel == "sms" else "messaging"),
                    "channel": inbound.channel,
                    "messaging": {
                        "provider_name": inbound.provider_name,
                        "remote_address": inbound.from_address,
                        "our_address": inbound.to_address,
                        "provider_message_id": inbound.provider_message_id,
                    },
                },
                priority=LLMPriority.LOW,
            ):
                if not isinstance(chunk, dict):
                    continue
                if chunk.get("type") == "activity_blocked":
                    blocked = True
                if chunk.get("type") in ("message", "content") and isinstance(chunk.get("content"), str):
                    response_parts.append(chunk["content"])
                if chunk.get("type") == "streaming_complete":
                    if chunk.get("success") is False:
                        blocked = True
                    break

            if blocked:
                logger.info(
                    "[INBOUND_MSG] agent reply suppressed (blocked or failed) for conv=%s",
                    conversation.id,
                )
                return

            response_text = "".join(response_parts).strip()
            if not response_text:
                logger.info(
                    "[INBOUND_MSG] agent produced no reply text for conv=%s",
                    conversation.id,
                )
                return

            if not binding.can_reply:
                logger.info(
                    "[INBOUND_MSG] binding %s has can_reply=False; skipping send",
                    binding.id,
                )
                return

            await self._send_reply(
                provider_instance=provider_instance,
                inbound=inbound,
                conversation=conversation,
                agent=agent,
                response_text=response_text,
            )
        except Exception:
            logger.exception("[INBOUND_MSG] agent trigger failed")

    # ----- identity gate helpers ---------------------------------------

    @staticmethod
    def _extract_start_nonce(body: Optional[str]) -> Optional[str]:
        """Pull the nonce from a Telegram deep-link ``/start <nonce>`` message."""
        if not body:
            return None
        text = body.strip()
        if not text.lower().startswith("/start"):
            return None
        parts = text.split(maxsplit=1)
        if len(parts) != 2:
            return None
        return parts[1].strip() or None

    def _unverified_greeting(self) -> str:
        """Greeting + verification challenge for an unknown inbound sender.

        TODO(phase2): source from cascading config (ecosystem -> admin ->
        default) per the design doc. Hardcoded default for the launch slice.
        """
        return (
            "Hi! This bot only talks to verified contacts. If you're expecting "
            "to connect, open LaborForge, add this channel under Settings -> "
            "Messaging, and tap the link it gives you."
        )

    async def _send_system_text(
        self,
        provider_instance: CommsProviderInstance,
        inbound: InboundMessage,
        body: str,
    ) -> None:
        """Send a platform system message (greeting / link confirmation) back to
        the inbound sender — no agent, no conversation. Instrumented like any
        send (opt-out / breaker / DLQ honoured).
        """
        try:
            from modules.comms.instrumented_send import instrumented_send
            provider = get_messaging_provider(
                name=str(provider_instance.provider_name),
                ecosystem_id=self.ecosystem_id,
                db=self.db,
                instance_id=int(provider_instance.id),
            )
            idk = (
                f"sys:{inbound.channel}:{inbound.from_address}:"
                f"{inbound.provider_message_id or 'noid'}"
            )
            await instrumented_send(
                db=self.db,
                ecosystem_id=self.ecosystem_id,
                channel=inbound.channel,
                provider_name=str(provider_instance.provider_name),
                idempotency_key=idk,
                payload={
                    "to": inbound.from_address,
                    "body": body,
                    "in_reply_to": inbound.provider_message_id,
                },
                send_coro=lambda: provider.send_message(
                    to=inbound.from_address,
                    body=body,
                    idempotency_key=idk,
                    in_reply_to=inbound.provider_message_id,
                ),
                recipient=inbound.from_address,
            )
        except Exception:
            logger.exception("[INBOUND_MSG] system reply send failed")

    async def _send_reply(
        self,
        *,
        provider_instance: CommsProviderInstance,
        inbound: InboundMessage,
        conversation: Conversation,
        agent: Agent,
        response_text: str,
    ) -> None:
        """Send the agent's reply back via the same provider, instrumented.

        Uses the Phase 0 ``instrumented_send`` wrapper so the reply
        respects opt-out / breaker / DLQ — same protections as agent-
        initiated outbound. The reply ``in_reply_to`` is the inbound's
        provider_message_id when supported by the channel.
        """
        from modules.comms.instrumented_send import instrumented_send

        provider = get_messaging_provider(
            name=str(provider_instance.provider_name),
            ecosystem_id=self.ecosystem_id,
            db=self.db,
            instance_id=int(provider_instance.id),
        )
        idempotency_key = f"reply:{conversation.id}:{inbound.provider_message_id or 'noid'}"

        outcome = await instrumented_send(
            db=self.db,
            ecosystem_id=self.ecosystem_id,
            channel=inbound.channel,
            provider_name=str(provider_instance.provider_name),
            idempotency_key=idempotency_key,
            payload={
                "to": inbound.from_address,
                "body": response_text,
                "in_reply_to": inbound.provider_message_id,
                "conversation_id": conversation.id,
            },
            send_coro=lambda: provider.send_message(
                to=inbound.from_address,
                body=response_text,
                idempotency_key=idempotency_key,
                in_reply_to=inbound.provider_message_id,
            ),
            agent_id=agent.id,
            recipient=inbound.from_address,
        )

        # Persist the agent's reply as a Message regardless of send
        # outcome — the agent did produce a response; the failure shows
        # up as send_status in the metadata so retry semantics + UI can
        # surface "we tried, it didn't go through".
        send_meta: Dict[str, Any] = {
            "msg_provider": provider_instance.provider_name,
            "msg_channel": inbound.channel,
            "msg_to": inbound.from_address,
            "msg_in_reply_to": inbound.provider_message_id,
            "send_status": outcome.status,
            "send_dlq_enqueued": outcome.enqueued_to_dlq,
        }
        if outcome.last_error:
            send_meta["send_error"] = outcome.last_error
        if outcome.result is not None and getattr(outcome.result, "provider_message_id", None):
            send_meta["msg_provider_message_id"] = outcome.result.provider_message_id

        # Outbound agent reply on the same external channel — same
        # canonical agent shape via the factory so the inbound (user
        # row) and outbound (agent row) sides stay symmetric.
        from modules.conversations.message_builder import MessageBuilder
        reply = MessageBuilder.from_agent(
            agent,
            response_text,
            conversation=conversation,
            message_metadata=send_meta,
            created_at=datetime.now(timezone.utc),
        )
        self.db.add(reply)
        # Counter sync handled by the model trigger.
        try:
            conversation.updated_at = datetime.now(timezone.utc)
        except Exception:
            pass
        self.db.commit()
