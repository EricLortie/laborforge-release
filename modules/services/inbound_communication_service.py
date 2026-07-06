"""
Inbound Communication Service

Processes inbound chat messages from communication providers and routes them
through the existing conversation pipeline.
"""

from __future__ import annotations

import logging
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any

from sqlalchemy.orm import Session

from modules.models import Agent, Conversation, Message, AgentCommunicationBinding, CommunicationProvider
from modules.communication_providers.base import InboundCommunicationMessage
from modules.services.communication_service import CommunicationService

logger = logging.getLogger(__name__)


class InboundCommunicationService:
    """Service for processing inbound chat messages."""

    # DM pairing-code policy (B-2 / B-3 / B-14 in
    # docs/plans/AGENT_SELF_INTEGRATION_PLAN.md).
    #
    # An unknown sender DMing the bot is asked to echo a one-time code as
    # a low-friction "confirm you intended this" gate. The previous code
    # was 6 digits (10^6 space) with no TTL and could be reused
    # indefinitely once issued; concurrent inbounds from the same sender
    # could also race the binding_config write and clobber each other.
    #
    # New shape stored at binding_config["dm_pending"][sender_id]:
    #   { code, created_at, used_at, failed_attempts }
    #
    # - 10^9 (9-digit) code space.
    # - TTL: after PAIRING_CODE_TTL_SECONDS the code is rejected at
    #   approve time and the next inbound triggers a rotation.
    # - Lockout: after PAIRING_MAX_FAILED_ATTEMPTS wrong guesses the
    #   entry is invalid and the next inbound rotates.
    # - Always-rotate on issue: each call to ``_ensure_pairing_code``
    #   overwrites the prior entry. Stale issued-but-never-used codes
    #   can't be replayed.
    # - Concurrency: pairing writes take a SELECT FOR UPDATE row lock on
    #   the binding so two concurrent same-sender inbounds serialize.
    #
    # Legacy entries from before this change (no used_at /
    # failed_attempts fields, 6-digit codes) are still consumable until
    # their TTL window expires — both ``_extract_pairing_code`` and
    # ``_pairing_entry_is_valid`` accept the older shape.
    PAIRING_CODE_TTL_SECONDS = 3600
    PAIRING_CODE_DIGITS = 9
    PAIRING_MAX_FAILED_ATTEMPTS = 5

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id

    def _llm_breaker_state(self) -> tuple[bool, Dict[str, Any]]:
        """Return whether the ecosystem's configured LLM provider is in
        circuit-breaker-open state.

        Returns ``(is_open, info)``:

        - ``is_open`` is ``True`` only when an ecosystem-configured LLM
          provider is known to be in the ``open`` state. Missing config
          (no ecosystem row, no ``model_config.text_generation.provider``)
          returns ``False`` because the absence of a circuit signal is
          not itself a degraded state — let the call proceed and let the
          actual LLM call surface any real failure.
        - ``info`` carries provider / model / error metadata for log
          lines and the ``LLM_BREAKER_OPEN`` monitoring event.

        Used by ``process_inbound_message`` as the early-exit gate so
        we don't persist Conversation / Message rows that we know we
        can't reply to. See B-7 in
        ``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md``.
        """
        from modules.models import Ecosystem
        from modules.services.provider_health_service import ProviderHealthService

        eco = self.db.query(Ecosystem).filter(
            Ecosystem.id == self.ecosystem_id
        ).first()
        if not eco or not eco.settings:
            return False, {"reason": "no_ecosystem_settings"}

        model_config = eco.settings.get("model_config", {}) or {}
        text_gen = model_config.get("text_generation", {}) or {}
        # text_generation is polymorphic: flat {provider,model} OR cascade
        # {primary,fallbacks}. A raw .get("provider") returns None on the cascade
        # shape (the platform steady state), which would make this gate report
        # no_llm_provider_configured and refuse to persist/reply to inbound mail.
        from modules.services.entity_management.agent_service import resolve_text_generation_provider_model
        llm_provider, llm_model = resolve_text_generation_provider_model(text_gen)

        if not llm_provider:
            return False, {"reason": "no_llm_provider_configured"}

        try:
            health_service = ProviderHealthService(self.db)
            circuit_info = health_service.get_circuit_state(
                provider=llm_provider,
                model=llm_model,
                ecosystem_id=self.ecosystem_id,
            )
        except Exception:  # pragma: no cover — defensive against health service issues
            logger.debug(
                "Could not read circuit state for provider=%s model=%s eco=%s",
                llm_provider,
                llm_model,
                self.ecosystem_id,
                exc_info=True,
            )
            return False, {
                "provider": llm_provider,
                "model": llm_model,
                "reason": "health_service_unavailable",
            }

        if circuit_info.state.value == "open":
            return True, {
                "provider": llm_provider,
                "model": llm_model,
                "error_type": circuit_info.last_error_type or "unknown",
            }
        return False, {
            "provider": llm_provider,
            "model": llm_model,
            "state": circuit_info.state.value,
        }

    def _find_binding(
        self,
        provider: CommunicationProvider,
        inbound: InboundCommunicationMessage,
    ) -> Optional[AgentCommunicationBinding]:
        """Resolve the ``AgentCommunicationBinding`` for an inbound.

        D-2: when ``inbound.workspace_id`` is set, prefer an exact
        workspace-id match. Only fall back to NULL-workspace bindings
        (the wildcard fallback shape) when no exact match exists.
        Without this two-step lookup, a permissive
        ``workspace_id == X OR workspace_id IS NULL`` filter could
        select a NULL-workspace binding ahead of a more-specific
        exact-workspace one when the (is_primary, created_at) ordering
        happened to favor the wildcard row.
        """
        base = self.db.query(AgentCommunicationBinding).filter(
            AgentCommunicationBinding.communication_provider_id == provider.id,
            AgentCommunicationBinding.channel_id == inbound.channel_id,
        )

        def _ordered(q):
            return q.order_by(
                AgentCommunicationBinding.is_primary.desc(),
                AgentCommunicationBinding.created_at.asc(),
            ).first()

        if inbound.workspace_id:
            exact = _ordered(
                base.filter(
                    AgentCommunicationBinding.workspace_id == inbound.workspace_id
                )
            )
            if exact is not None:
                return exact
            return _ordered(
                base.filter(
                    AgentCommunicationBinding.workspace_id == None  # noqa: E711
                )
            )

        return _ordered(base)

    def _get_binding_config_value(
        self,
        binding: AgentCommunicationBinding,
        provider: CommunicationProvider,
        key: str,
        default: Any = None,
    ) -> Any:
        binding_config = binding.binding_config or {}
        if key in binding_config:
            return binding_config.get(key)
        provider_config = provider.provider_config or {}
        return provider_config.get(key, default)

    def _extract_pairing_code(self, text: str) -> Optional[str]:
        """Pull a pairing code out of an inbound DM body.

        Prefers the current ``PAIRING_CODE_DIGITS``-length code; falls
        back to the legacy 6-digit shape so pending entries issued
        before B-3 are still consumable until they age out of the TTL
        window. The fallback eliminates itself naturally once those
        entries expire.
        """
        if not text:
            return None
        m = re.search(rf"\b(\d{{{self.PAIRING_CODE_DIGITS}}})\b", text)
        if m:
            return m.group(1)
        m = re.search(r"\b(\d{6})\b", text)
        return m.group(1) if m else None

    def _generate_pairing_code(self) -> str:
        """Generate a fresh pairing code from cryptographic randomness."""
        bound = 10 ** self.PAIRING_CODE_DIGITS
        return f"{secrets.randbelow(bound):0{self.PAIRING_CODE_DIGITS}d}"

    def _pairing_entry_is_valid(self, entry: Optional[Dict[str, Any]]) -> bool:
        """Whether a ``dm_pending`` entry is still consumable.

        Returns False when the entry is missing, malformed, locked-out
        by failed-attempts count, already marked used, or has aged out
        past the TTL window. Legacy entries (no ``used_at`` /
        ``failed_attempts``) are treated as fresh until they expire.
        """
        if not entry or not isinstance(entry, dict):
            return False
        if not entry.get("code"):
            return False
        if int(entry.get("failed_attempts") or 0) >= self.PAIRING_MAX_FAILED_ATTEMPTS:
            return False
        if entry.get("used_at"):
            return False
        created = entry.get("created_at")
        if not isinstance(created, str):
            return False
        try:
            created_dt = datetime.fromisoformat(created)
        except ValueError:
            return False
        return (
            datetime.now(timezone.utc) - created_dt
            <= timedelta(seconds=self.PAIRING_CODE_TTL_SECONDS)
        )

    def _lock_binding_for_pairing(
        self, binding_id: int
    ) -> Optional[AgentCommunicationBinding]:
        """Re-fetch the binding row with ``SELECT FOR UPDATE``.

        Used by ``_ensure_pairing_code`` and ``_approve_pairing`` so
        concurrent same-sender inbounds serialize on the binding row
        instead of racing the ``binding_config`` JSONB write (B-14).
        The row lock is released by the next ``commit()``. Returns
        ``None`` if the row no longer exists; callers fall back to the
        passed-in (unlocked) binding so a deleted binding still surfaces
        in test environments that don't have a real transactional DB.
        """
        return (
            self.db.query(AgentCommunicationBinding)
            .filter(AgentCommunicationBinding.id == binding_id)
            .with_for_update()
            .first()
        )

    def _ensure_pairing_code(
        self, binding: AgentCommunicationBinding, sender_id: str
    ) -> str:
        """Issue a fresh pairing code for ``sender_id``.

        Always rotates: any prior pending entry is overwritten. Holds a
        row lock on the binding so concurrent calls for the same sender
        serialize instead of racing the ``binding_config`` write.
        """
        locked = self._lock_binding_for_pairing(binding.id) or binding
        binding_config = locked.binding_config or {}
        pending = binding_config.get("dm_pending", {}) or {}
        code = self._generate_pairing_code()
        pending[sender_id] = {
            "code": code,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "used_at": None,
            "failed_attempts": 0,
        }
        binding_config["dm_pending"] = pending
        locked.binding_config = binding_config
        self.db.add(locked)
        self.db.commit()
        return code

    def _approve_pairing(
        self,
        binding: AgentCommunicationBinding,
        sender_id: str,
        code: str,
    ) -> bool:
        """Validate ``code`` for ``sender_id``.

        Returns False (without leaking the failure mode) when:
        - No pending entry exists for the sender.
        - The entry is locked-out by failed attempts.
        - The entry has expired past the TTL window.
        - The entry has already been used.
        - The supplied code doesn't match (and increments
          ``failed_attempts`` so brute-force is bounded).

        On success: drops the pending entry (single-use), adds the
        sender to ``dm_allowlist``, persists both writes in one commit.
        Holds a row lock for the duration so a concurrent guess can't
        race the allowlist write.
        """
        locked = self._lock_binding_for_pairing(binding.id) or binding
        binding_config = locked.binding_config or {}
        pending = binding_config.get("dm_pending", {}) or {}
        entry = pending.get(sender_id)

        if not self._pairing_entry_is_valid(entry):
            return False

        if entry["code"] != code:
            # Bounded brute-force: persist the failure-attempt bump so
            # subsequent guesses see the updated count. Once we hit
            # PAIRING_MAX_FAILED_ATTEMPTS the entry is no longer valid
            # and the next inbound from this sender forces a rotation.
            entry["failed_attempts"] = (
                int(entry.get("failed_attempts") or 0) + 1
            )
            pending[sender_id] = entry
            binding_config["dm_pending"] = pending
            locked.binding_config = binding_config
            self.db.add(locked)
            self.db.commit()
            return False

        # Success: single-use enforced by removing the entry; allowlist
        # write completes the pairing. Both writes commit together.
        allowlist = binding_config.get("dm_allowlist", [])
        if sender_id not in allowlist:
            allowlist.append(sender_id)
        binding_config["dm_allowlist"] = allowlist
        pending.pop(sender_id, None)
        binding_config["dm_pending"] = pending
        locked.binding_config = binding_config
        self.db.add(locked)
        self.db.commit()
        return True

    def _should_accept_message(
        self,
        binding: AgentCommunicationBinding,
        provider: CommunicationProvider,
        inbound: InboundCommunicationMessage,
        has_thread_conversation: bool,
    ) -> bool:
        if not binding.can_read:
            return False

        # DM pairing
        if inbound.is_direct and inbound.sender_id:
            dm_policy = self._get_binding_config_value(binding, provider, "dm_policy", "pairing")
            if dm_policy == "pairing":
                allowlist = (binding.binding_config or {}).get("dm_allowlist", [])
                if inbound.sender_id not in allowlist:
                    return False

        # Mention gating for channel messages
        if not inbound.is_direct:
            require_mentions = self._get_binding_config_value(binding, provider, "require_mentions", True)
            if require_mentions and not inbound.mentions_bot and not has_thread_conversation:
                return False

        return True

    async def process_inbound_message(
        self,
        provider: CommunicationProvider,
        inbound: InboundCommunicationMessage,
    ) -> Optional[Conversation]:
        logger.info(
            "Processing inbound communication message: provider=%s channel=%s sender=%s",
            inbound.provider_name,
            inbound.channel_id,
            inbound.sender_id,
        )

        binding = self._find_binding(provider, inbound)
        if not binding:
            logger.warning("No communication binding found for channel %s", inbound.channel_id)
            return None

        agent = self.db.query(Agent).filter(
            Agent.id == binding.agent_id,
            Agent.ecosystem_id == self.ecosystem_id,
        ).first()
        if not agent:
            logger.warning("Agent not found for communication binding %s", binding.id)
            return None

        existing = self.db.query(Message).filter(
            Message.message_metadata["comm_provider"].astext == inbound.provider_name,
            Message.message_metadata["comm_message_id"].astext == inbound.message_id,
        ).first()
        if existing:
            logger.info("Duplicate inbound message ignored (message_id=%s)", inbound.message_id)
            return None

        # LLM provider health gate (B-7).
        #
        # Before this gate moved here, the breaker check lived inside
        # ``_find_or_create_conversation`` and only fired when a NEW
        # conversation was about to be created. For ongoing conversations
        # the check was skipped, so a Message row was appended and
        # ``_trigger_agent_response`` was invoked even with the breaker
        # open — the LLM call would raise inside, the request would 500,
        # and the provider would retry. That left orphan Message rows
        # whose only reply would arrive after manual intervention.
        #
        # The check now runs once per inbound, AFTER the cheap read-only
        # dedupe but BEFORE any DB mutation (pairing-code write,
        # conversation create, message insert). On open: log, emit a
        # MonitoringEvent, return None gracefully so the webhook responds
        # 200 OK and the provider doesn't retry.
        breaker_open, breaker_info = self._llm_breaker_state()
        if breaker_open:
            logger.warning(
                "[INBOUND] Skipping inbound dispatch: LLM provider %s/%s circuit breaker OPEN (%s) "
                "for eco=%s provider=%s channel=%s",
                breaker_info.get("provider"),
                breaker_info.get("model"),
                breaker_info.get("error_type"),
                self.ecosystem_id,
                inbound.provider_name,
                inbound.channel_id,
            )
            try:
                from modules.monitoring.event_bus import (
                    event_bus,
                    MonitoringEventType,
                )

                event_bus.emit(
                    MonitoringEventType.LLM_BREAKER_OPEN,
                    {
                        "ecosystem_id": self.ecosystem_id,
                        "agent_id": agent.id,
                        "channel": inbound.provider_name,
                        "channel_id": inbound.channel_id,
                        "provider": breaker_info.get("provider"),
                        "model": breaker_info.get("model"),
                        "error_type": breaker_info.get("error_type"),
                        "source": "inbound_communication_service",
                    },
                )
            except Exception:  # pragma: no cover — best-effort observability
                logger.debug(
                    "MonitoringEvent emit failed for LLM_BREAKER_OPEN",
                    exc_info=True,
                )
            return None

        # DM pairing flow
        if inbound.is_direct and inbound.sender_id:
            dm_policy = self._get_binding_config_value(binding, provider, "dm_policy", "pairing")
            if dm_policy == "pairing":
                allowlist = (binding.binding_config or {}).get("dm_allowlist", [])
                if inbound.sender_id not in allowlist:
                    code = self._extract_pairing_code(inbound.text)
                    if code and self._approve_pairing(binding, inbound.sender_id, code):
                        self._send_pairing_confirmation(inbound, provider)
                        return None

                    code = self._ensure_pairing_code(binding, inbound.sender_id)
                    self._send_pairing_prompt(inbound, provider, code)
                    return None

        conversation, has_thread_conversation = self._find_or_create_conversation(agent, inbound)
        if not self._should_accept_message(binding, provider, inbound, has_thread_conversation):
            logger.info("Inbound message rejected by policy gates.")
            return None

        message = self._add_message(conversation, inbound)
        await self._trigger_agent_response(conversation, agent, message, provider, inbound, binding)
        return conversation

    def _find_or_create_conversation(
        self,
        agent: Agent,
        inbound: InboundCommunicationMessage,
    ) -> tuple[Conversation, bool]:
        existing_conversation = None
        has_thread_conversation = False

        if inbound.thread_id:
            existing_message = self.db.query(Message).filter(
                Message.message_metadata["comm_thread_id"].astext == inbound.thread_id,
                Message.message_metadata["comm_provider"].astext == inbound.provider_name,
                Message.message_metadata["comm_channel_id"].astext == inbound.channel_id,
            ).order_by(Message.id.desc()).first()
            if existing_message and existing_message.conversation:
                existing_conversation = existing_message.conversation
                has_thread_conversation = True

        if not existing_conversation and inbound.is_direct and inbound.sender_id:
            cutoff = datetime.now(timezone.utc) - timedelta(days=2)
            recent_conversations = self.db.query(Conversation).filter(
                Conversation.agent_id == agent.id,
                Conversation.created_at >= cutoff,
            ).all()
            for conv in recent_conversations:
                match = self.db.query(Message).filter(
                    Message.conversation_id == conv.id,
                    Message.message_metadata["comm_sender_id"].astext == inbound.sender_id,
                    Message.message_metadata["comm_channel_id"].astext == inbound.channel_id,
                ).first()
                if match:
                    existing_conversation = conv
                    break

        if not existing_conversation:
            # The pre-flight LLM-breaker check that used to live here was
            # moved to ``process_inbound_message`` so it covers BOTH new
            # and existing conversations and short-circuits before any
            # DB mutation (pairing-code write included). See B-7 fix.
            now = datetime.now(timezone.utc)
            conversation = Conversation(
                ecosystem_id=self.ecosystem_id,
                agent_id=agent.id,
                title=inbound.channel_name or f"{inbound.provider_name}:{inbound.channel_id}",
                status="active",
                conversation_type="user-agent",
                langgraph_thread_id=str(uuid.uuid4()),
                conversation_metadata={
                    "channel": "communication",
                    "communication": {
                        "provider": inbound.provider_name,
                        "channel_id": inbound.channel_id,
                        "channel_name": inbound.channel_name,
                        "channel_type": inbound.channel_type,
                        "thread_id": inbound.thread_id,
                        "sender_id": inbound.sender_id,
                        "sender_name": inbound.sender_name,
                        "workspace_id": inbound.workspace_id,
                        "workspace_name": inbound.workspace_name,
                        "is_direct": inbound.is_direct,
                        "created_at": now.isoformat(),
                    },
                },
            )
            self.db.add(conversation)
            self.db.flush()
            return conversation, False

        try:
            existing_conversation.updated_at = datetime.now(timezone.utc)
        except Exception:
            pass
        self.db.add(existing_conversation)
        return existing_conversation, has_thread_conversation

    def _add_message(self, conversation: Conversation, inbound: InboundCommunicationMessage) -> Message:
        metadata = {
            "comm_provider": inbound.provider_name,
            "comm_channel_id": inbound.channel_id,
            "comm_channel_name": inbound.channel_name,
            "comm_channel_type": inbound.channel_type,
            "comm_message_id": inbound.message_id,
            "comm_thread_id": inbound.thread_id,
            "comm_sender_id": inbound.sender_id,
            "comm_sender_name": inbound.sender_name,
            "comm_workspace_id": inbound.workspace_id,
            "comm_workspace_name": inbound.workspace_name,
            "comm_mentions_bot": inbound.mentions_bot,
            "comm_is_direct": inbound.is_direct,
            "comm_is_thread": inbound.is_thread,
            "comm_event": inbound.metadata,
        }

        # Inbound sync-chat channels (Slack/Discord/Teams/etc) — real
        # human turn, no User row. kind="chat" — sender_type is
        # "external_chat".
        from modules.conversations.message_builder import MessageBuilder
        message = MessageBuilder.from_external(
            inbound.provider_name or "slack",
            inbound.text,
            conversation=conversation,
            kind="chat",
            external_address=inbound.sender_id,
            message_metadata=metadata,
            created_at=datetime.now(timezone.utc),
        )
        self.db.add(message)
        # Counter sync is handled by the model trigger.
        try:
            conversation.updated_at = datetime.now(timezone.utc)
        except Exception:
            pass
        self.db.commit()
        return message

    async def _trigger_agent_response(
        self,
        conversation: Conversation,
        agent: Agent,
        user_message: Message,
        provider: CommunicationProvider,
        inbound: InboundCommunicationMessage,
        binding: AgentCommunicationBinding,
    ) -> None:
        try:
            from modules.conversations.graph_executor import ConversationGraphExecutor
            from modules.providers.llm_priority import LLMPriority

            executor = ConversationGraphExecutor(self.db)
            response_text_parts: list[str] = []
            blocked = False

            async for chunk in executor.execute_turn(
                conversation=conversation,
                user_message=user_message.content,
                user=None,
                metadata={
                    "activity_category": "inbound_communication",
                    # Chat-app modality so Slack/Discord replies read like chat, not a web page.
                    "content_type": "messaging",
                    "channel": inbound.provider_name,
                    "communication": {
                        "provider": inbound.provider_name,
                        "channel_id": inbound.channel_id,
                        "thread_id": inbound.thread_id,
                        "message_id": inbound.message_id,
                        "sender_id": inbound.sender_id,
                    },
                },
                priority=LLMPriority.LOW,
            ):
                if not isinstance(chunk, dict):
                    continue
                if chunk.get("type") == "activity_blocked":
                    blocked = True
                if chunk.get("type") in ("message", "content") and isinstance(chunk.get("content"), str):
                    response_text_parts.append(chunk["content"])
                if chunk.get("type") == "streaming_complete":
                    if chunk.get("success") is False:
                        blocked = True
                    break

            if blocked:
                logger.info("Inbound communication response suppressed (blocked or failed).")
                return

            response_text = "".join(response_text_parts).strip()
            if not response_text:
                logger.info("No response generated for inbound message; skipping outbound send.")
                return

            reply_in_thread = self._get_binding_config_value(binding, provider, "reply_in_thread", True)
            thread_id = inbound.thread_id if reply_in_thread else None
            if inbound.is_direct:
                thread_id = None

            outbound_metadata: Dict[str, Any] = {
                "reply_url": inbound.metadata.get("reply_url") if inbound.metadata else None,
            }
            # Discord interaction routing (B-6): when the inbound came
            # from an interaction (slash command / message component /
            # modal submit), the provider's send_message path PATCHes the
            # deferred interaction webhook instead of POSTing a new
            # channel message. Forward the interaction credentials so it
            # can do that.
            if inbound.metadata:
                for key in ("interaction_token", "application_id", "interaction_type"):
                    value = inbound.metadata.get(key)
                    if value is not None:
                        outbound_metadata[key] = value

            CommunicationService(self.db, self.ecosystem_id).send_message(
                channel_id=inbound.channel_id,
                text=response_text,
                thread_id=thread_id,
                provider_id=provider.id,
                metadata=outbound_metadata,
            )
        except Exception as e:
            logger.error("Failed to trigger agent response: %s", e, exc_info=True)

    def _send_pairing_prompt(
        self,
        inbound: InboundCommunicationMessage,
        provider: CommunicationProvider,
        code: str,
    ) -> None:
        try:
            message = (
                "This channel is protected. Reply with the pairing code "
                f"{code} to authorize future messages."
            )
            CommunicationService(self.db, self.ecosystem_id).send_message(
                channel_id=inbound.channel_id,
                text=message,
                provider_id=provider.id,
            )
        except Exception:
            logger.debug("Failed to send pairing prompt", exc_info=True)

    def _send_pairing_confirmation(
        self,
        inbound: InboundCommunicationMessage,
        provider: CommunicationProvider,
    ) -> None:
        """Best-effort: send the "you're paired" DM after a successful
        approval.

        On failure the pairing is NOT rolled back — the sender is
        already in ``dm_allowlist`` and their next inbound will receive
        a real bot reply via the normal dispatch path, which is the
        load-bearing signal that pairing worked. The "Pairing
        confirmed." message is UX-only.

        Before B-10 this failure logged at DEBUG, which made silent
        failures invisible in normal log levels. It's now WARNING with
        structured metadata, plus a best-effort
        ``MonitoringEvent.COMMS_SEND_FAILED`` so operational dashboards
        notice.
        """
        try:
            CommunicationService(self.db, self.ecosystem_id).send_message(
                channel_id=inbound.channel_id,
                text="Pairing confirmed. Messages will now be accepted.",
                provider_id=provider.id,
            )
        except Exception as e:
            logger.warning(
                "Failed to send pairing confirmation for eco=%s provider=%s "
                "channel=%s sender=%s: %s",
                self.ecosystem_id,
                inbound.provider_name,
                inbound.channel_id,
                inbound.sender_id,
                e,
                exc_info=True,
            )
            try:  # pragma: no cover — best-effort observability
                from modules.monitoring.event_bus import (
                    event_bus,
                    MonitoringEventType,
                )

                event_bus.emit(
                    MonitoringEventType.COMMS_SEND_FAILED,
                    {
                        "ecosystem_id": self.ecosystem_id,
                        "channel": inbound.provider_name,
                        "channel_id": inbound.channel_id,
                        "sender_id": inbound.sender_id,
                        "purpose": "pairing_confirmation",
                        "error": str(e),
                    },
                )
            except Exception:
                logger.debug(
                    "MonitoringEvent emit failed for pairing-confirmation send",
                    exc_info=True,
                )

