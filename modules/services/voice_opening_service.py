"""
Shared voice opening-turn service.

Generates or persists the first assistant greeting for voice sessions using the
same conversation executor and conversation history as normal chat turns.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from modules.cascading_config import CascadingConfigManager
from modules.models import Agent, Conversation, Message, User

logger = logging.getLogger(__name__)

VOICE_OPENING_METADATA_KEY = "voice_opening"
VOICE_OPENING_MESSAGE_METADATA = "voice_opening"

SURFACE_ALIASES = {
    "landing": "landing",
    "landing_page": "landing",
    "landing_bubble": "landing",
    "public_chat": "public_chat",
    "public-chat": "public_chat",
    "public_chat_page": "public_chat",
    "tenant_chat": "tenant_chat",
    "tenant-chat": "tenant_chat",
    "full-chat": "tenant_chat",
    "sidebar-chat": "tenant_chat",
    "phone_inbound": "phone_inbound",
    "phone_outbound": "phone_outbound",
}


def normalize_voice_opening_surface(surface: Optional[str], *, is_public: bool = False) -> str:
    raw = str(surface or "").strip().lower()
    if raw in SURFACE_ALIASES:
        return SURFACE_ALIASES[raw]
    if "landing" in raw:
        return "landing"
    if "phone" in raw and "out" in raw:
        return "phone_outbound"
    if "phone" in raw:
        return "phone_inbound"
    if "public" in raw:
        return "public_chat"
    if "tenant" in raw or "workspace" in raw:
        return "tenant_chat"
    return "public_chat" if is_public else "tenant_chat"


def infer_voice_opening_surface(conversation: Conversation) -> str:
    metadata = (
        conversation.conversation_metadata
        if isinstance(conversation.conversation_metadata, dict)
        else {}
    )
    context = metadata.get("conversation_context") if isinstance(metadata.get("conversation_context"), dict) else {}
    extra = context.get("extra") if isinstance(context.get("extra"), dict) else {}
    candidate = (
        extra.get("ui_surface")
        or context.get("ui_surface")
        or context.get("surface")
        or context.get("source")
        or context.get("source_component")
    )
    is_public = str(getattr(conversation, "access_level", "")).strip().lower() == "public"
    return normalize_voice_opening_surface(candidate, is_public=is_public)


def apply_phone_binding_opening_override(
    policy: Dict[str, Any],
    routing_config: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    if not isinstance(routing_config, dict):
        return policy
    greeting_text = str(routing_config.get("greeting_text") or "").strip()
    if not greeting_text:
        return policy
    updated = dict(policy)
    updated["fallback_text"] = greeting_text
    return updated


class VoiceOpeningService:
    """Runs assistant-first greetings through the shared conversation executor."""

    def __init__(self, db: Session):
        self.db = db
        self.config_manager = CascadingConfigManager(db)

    def get_policy(
        self,
        *,
        ecosystem_id: int,
        agent_settings: Optional[Dict[str, Any]] = None,
        routing_config: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        policy, _, _ = self.config_manager.get_voice_opening_config(
            ecosystem_id,
            agent_settings=agent_settings,
        )
        return apply_phone_binding_opening_override(policy, routing_config)

    def should_run(
        self,
        *,
        conversation: Conversation,
        policy: Dict[str, Any],
        surface: Optional[str] = None,
    ) -> tuple[bool, str, str]:
        normalized_surface = normalize_voice_opening_surface(
            surface or infer_voice_opening_surface(conversation),
            is_public=str(getattr(conversation, "access_level", "")).strip().lower() == "public",
        )
        if not policy.get("enabled"):
            return False, normalized_surface, "disabled"
        if str(policy.get("mode") or "none").lower() == "none":
            return False, normalized_surface, "mode_none"
        surfaces = policy.get("surfaces") if isinstance(policy.get("surfaces"), dict) else {}
        if surfaces and not bool(surfaces.get(normalized_surface, False)):
            return False, normalized_surface, "surface_disabled"

        if bool(policy.get("once_per_conversation", True)):
            conversation_metadata = (
                conversation.conversation_metadata
                if isinstance(conversation.conversation_metadata, dict)
                else {}
            )
            opening_state = (
                conversation_metadata.get(VOICE_OPENING_METADATA_KEY)
                if isinstance(conversation_metadata.get(VOICE_OPENING_METADATA_KEY), dict)
                else {}
            )
            if opening_state.get("completed_at") or opening_state.get("message_id"):
                return False, normalized_surface, "already_completed"

        return True, normalized_surface, "ok"

    def _build_generated_prompt(
        self,
        *,
        surface: str,
        policy: Dict[str, Any],
    ) -> str:
        style_prompt = str(policy.get("style_prompt") or "").strip()
        max_words = int(policy.get("max_words") or 32)
        max_seconds = int(policy.get("max_seconds") or 8)
        prompt = (
            f"You are opening a live voice session on the {surface} surface. "
            f"Say the first assistant greeting now. Keep it under {max_words} words "
            f"and roughly under {max_seconds} seconds when spoken aloud. "
            f"Be warm, concise, and invite the user to speak. Avoid mentioning internal "
            f"system details, credits, or implementation. Do not describe actions; just greet."
        )
        if style_prompt:
            prompt += f" Tone guidance: {style_prompt}"
        return prompt

    def _mark_opening_state(
        self,
        conversation: Conversation,
        *,
        surface: str,
        mode: str,
        message_id: Optional[int],
    ) -> None:
        metadata = (
            dict(conversation.conversation_metadata)
            if isinstance(conversation.conversation_metadata, dict)
            else {}
        )
        metadata[VOICE_OPENING_METADATA_KEY] = {
            "surface": surface,
            "mode": mode,
            "message_id": message_id,
            "completed_at": datetime.now(timezone.utc).isoformat(),
        }
        conversation.conversation_metadata = metadata
        flag_modified(conversation, "conversation_metadata")
        self.db.commit()

    def _persist_static_message(
        self,
        *,
        conversation: Conversation,
        agent: Agent,
        content: str,
        surface: str,
        mode: str,
    ) -> Message:
        message = Message(
            conversation_id=conversation.id,
            role="assistant",
            content=content,
            sender="agent",
            sender_type="agent",
            sender_id=agent.id,
            source_agent_id=agent.id,
            message_metadata={
                VOICE_OPENING_MESSAGE_METADATA: True,
                "surface": surface,
                "mode": mode,
            },
        )
        self.db.add(message)
        self.db.commit()
        self.db.refresh(message)
        return message

    async def maybe_open_conversation(
        self,
        *,
        conversation: Conversation,
        agent: Agent,
        user: Optional[User] = None,
        surface: Optional[str] = None,
        policy: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        effective_policy = policy or self.get_policy(
            ecosystem_id=conversation.ecosystem_id,
            agent_settings=agent.settings if isinstance(agent.settings, dict) else None,
        )
        should_run, normalized_surface, reason = self.should_run(
            conversation=conversation,
            policy=effective_policy,
            surface=surface,
        )
        if not should_run:
            return {
                "executed": False,
                "reason": reason,
                "surface": normalized_surface,
                "policy": effective_policy,
            }

        mode = str(effective_policy.get("mode") or "none").lower()
        fallback_text = str(effective_policy.get("fallback_text") or "").strip()
        message: Optional[Message] = None
        text = ""

        if mode == "generated":
            from modules.conversations.graph_executor import ConversationGraphExecutor

            executor = ConversationGraphExecutor(self.db)
            opening_prompt = self._build_generated_prompt(
                surface=normalized_surface,
                policy=effective_policy,
            )
            started_at = datetime.now(timezone.utc)

            try:
                async for _chunk in executor.execute_turn(
                    conversation=conversation,
                    user_message=opening_prompt,
                    user=user,
                    metadata={
                        "content_type": "voice",
                        "modality": "voice",
                        VOICE_OPENING_MESSAGE_METADATA: True,
                        "voice_opening_surface": normalized_surface,
                    },
                    persist_user_message=False,
                    agent_override=agent,
                ):
                    pass

                message = (
                    self.db.query(Message)
                    .filter(
                        Message.conversation_id == conversation.id,
                        Message.role == "assistant",
                        Message.created_at >= started_at,
                    )
                    .order_by(Message.created_at.desc(), Message.id.desc())
                    .first()
                )
                text = (message.content or "").strip() if message else ""
            except Exception as e:
                logger.warning(
                    "Voice opening generation failed for conversation %s: %s",
                    conversation.id,
                    e,
                )

            if not text and fallback_text:
                mode = "static_fallback"
                message = self._persist_static_message(
                    conversation=conversation,
                    agent=agent,
                    content=fallback_text,
                    surface=normalized_surface,
                    mode=mode,
                )
                text = fallback_text
        elif mode == "static" and fallback_text:
            message = self._persist_static_message(
                conversation=conversation,
                agent=agent,
                content=fallback_text,
                surface=normalized_surface,
                mode=mode,
            )
            text = fallback_text

        if message and isinstance(message.message_metadata, dict):
            meta = dict(message.message_metadata)
            meta[VOICE_OPENING_MESSAGE_METADATA] = True
            meta["surface"] = normalized_surface
            meta["mode"] = mode
            message.message_metadata = meta
            flag_modified(message, "message_metadata")
            self.db.commit()

        if text:
            self._mark_opening_state(
                conversation,
                surface=normalized_surface,
                mode=mode,
                message_id=message.id if message else None,
            )
            return {
                "executed": True,
                "surface": normalized_surface,
                "mode": mode,
                "text": text,
                "message_id": message.id if message else None,
                "policy": effective_policy,
            }

        return {
            "executed": False,
            "reason": "empty_result",
            "surface": normalized_surface,
            "policy": effective_policy,
        }
