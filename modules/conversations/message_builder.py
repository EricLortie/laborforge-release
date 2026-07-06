"""Canonical Message construction for every code path that adds a chat row.

The conversation system has accumulated 13 distinct places that build
``Message`` rows, and they drift on every detail: which fields they set,
what ``sender_type`` string they use (``"user"``, ``"agent"``, ``"system"``,
``"external_messaging"``, ``"external_chat"``…), whether they remember
``conversation_type`` from the parent conversation, whether they populate
``source_agent_id`` for agent rows. Each drift produces a subtle bug —
A2A display breaks when ``source_agent_id`` is missing, the auth
listing's first-message preview returns a system row when the
``conversation_type`` filter doesn't apply, etc.

This module is the ONE canonical builder. Every Message-creating path
should go through ``MessageBuilder.from_<source>``. The builders:

  - encode the canonical sender/sender_type/role/sender_id mapping per
    source — call sites cannot get them wrong because they don't pass
    those fields directly;
  - inherit ``conversation_type`` from the parent conversation, so
    ``user-agent`` vs ``agent-agent`` vs ``supervised-group`` is never
    set incorrectly;
  - return an unsaved ``Message`` instance — caller decides when to
    ``db.add(...)`` and ``db.commit()``;
  - never write failure-tagging metadata themselves: that's handled at
    the model layer (modules/models/__init__.py:_register_message_failure_tagging)
    so the builder doesn't need to think about it.

Field reference for the canonical ``Message``:

    sender         - "user" | "agent" | "system" | "external_messaging" | "external_chat"
    sender_type    - same set as sender; kept as separate column for legacy reasons
    sender_id      - user.id (user/external) | agent.id (agent) | None (system)
    role           - "user" | "assistant" | "system" (LLM-context role)
    source_agent_id - agent.id when the row originates from an agent's
                       turn; populated for both single- and multi-agent
                       conversations. Always None for user/system rows.
    conversation_type - inherited from the conversation
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, Optional

if TYPE_CHECKING:
    from modules.models import Agent, Conversation, Message, User


# Canonical sender_type values. The DB-level CHECK constraint
# (alembic migration in Phase 5A) enforces this set; new sender types
# need to be added to both this module and the constraint.
SENDER_USER = "user"
SENDER_AGENT = "agent"
SENDER_SYSTEM = "system"
# Inbound external-channel variants. The split between messaging and
# chat is historical — async (SMS/Telegram/WhatsApp/...) vs. sync chat
# (Slack/Discord/Teams/...). Email and watch events get their own
# values because their semantics differ enough that downstream
# rendering and routing want to discriminate them.
SENDER_EXTERNAL_MESSAGING = "external_messaging"
SENDER_EXTERNAL_CHAT = "external_chat"
SENDER_EXTERNAL_EMAIL = "external_email"
SENDER_INTEGRATION_WATCH = "integration_watch"

# Single source of truth for the canonical set. The model-layer event
# hook can validate against this without re-listing the strings, and
# the alembic migration uses the same set in its CHECK constraint.
CANONICAL_SENDER_TYPES = frozenset(
    {
        SENDER_USER,
        SENDER_AGENT,
        SENDER_SYSTEM,
        SENDER_EXTERNAL_MESSAGING,
        SENDER_EXTERNAL_CHAT,
        SENDER_EXTERNAL_EMAIL,
        SENDER_INTEGRATION_WATCH,
    }
)


class MessageBuilder:
    """Build ``Message`` rows with consistent field shapes.

    Every method returns an unsaved ORM instance. The caller is
    responsible for ``db.add(message)`` and ``db.commit()`` (or letting
    a session.flush() implicitly persist it). Pre-insert hooks at the
    model layer apply universally — failure-tagging, counter sync.
    """

    # Avoid circular imports at module load by deferring the Message
    # import to call time.

    @staticmethod
    def from_user(
        user: "User",
        content: str,
        *,
        conversation: "Conversation",
        content_type: str = "text",
        message_metadata: Optional[Dict[str, Any]] = None,
        **extra: Any,
    ) -> "Message":
        """Build a Message for a real authenticated user turn.

        The ``user_id`` is recorded on both ``sender_id`` (canonical) and
        ``message_metadata['user_id']`` (legacy lookup path used by some
        renderers); the ``role`` is ``'user'`` for LLM context.
        """
        from modules.models import Message

        metadata = dict(message_metadata or {})
        # Legacy compatibility: some serializers prefer to find the user
        # id on the metadata blob rather than the column. Set both so
        # neither path falls back to "Unknown User".
        metadata.setdefault("user_id", user.id)

        return Message(
            conversation_id=conversation.id,
            content=content,
            content_type=content_type,
            role="user",
            sender=SENDER_USER,
            sender_type=SENDER_USER,
            sender_id=user.id,
            conversation_type=conversation.conversation_type or "user-agent",
            message_metadata=metadata,
            **extra,
        )

    @staticmethod
    def from_agent(
        agent: "Agent",
        content: str,
        *,
        conversation: "Conversation",
        role: str = "assistant",
        content_type: str = "text",
        provider_used: Optional[str] = None,
        model_used: Optional[str] = None,
        message_metadata: Optional[Dict[str, Any]] = None,
        **extra: Any,
    ) -> "Message":
        """Build a Message for an agent's turn.

        Sets ``source_agent_id`` AND ``sender_id`` to the agent id. Both
        are required: ``source_agent_id`` is the canonical "who spoke"
        for multi-agent conversations; ``sender_id`` is the legacy field
        some surfaces still read for sender attribution.
        """
        from modules.models import Message

        return Message(
            conversation_id=conversation.id,
            content=content,
            content_type=content_type,
            role=role,
            sender=SENDER_AGENT,
            sender_type=SENDER_AGENT,
            sender_id=agent.id,
            source_agent_id=agent.id,
            conversation_type=conversation.conversation_type or "user-agent",
            provider_used=provider_used or getattr(agent, "provider", None),
            model_used=model_used or getattr(agent, "model", None),
            message_metadata=dict(message_metadata or {}),
            **extra,
        )

    @staticmethod
    def from_system(
        content: str,
        *,
        conversation: "Conversation",
        role: str = "system",
        content_type: str = "text",
        message_metadata: Optional[Dict[str, Any]] = None,
        **extra: Any,
    ) -> "Message":
        """Build a Message for a platform-emitted system notice.

        Use this for legitimate system content (moderation notices,
        consent-flow status, scripted instructions). DO NOT use this
        path to write failure markers — those are tagged at the model
        layer when content matches a known failure signature, and the
        onboarding service raises ``OnboardingGenerationFailed`` rather
        than writing a marker row.
        """
        from modules.models import Message

        return Message(
            conversation_id=conversation.id,
            content=content,
            content_type=content_type,
            role=role,
            sender=SENDER_SYSTEM,
            sender_type=SENDER_SYSTEM,
            sender_id=None,
            conversation_type=conversation.conversation_type or "user-agent",
            message_metadata=dict(message_metadata or {}),
            **extra,
        )

    @staticmethod
    def from_external(
        channel: str,
        content: str,
        *,
        conversation: "Conversation",
        kind: str = "messaging",
        external_address: Optional[str] = None,
        content_type: str = "text",
        message_metadata: Optional[Dict[str, Any]] = None,
        **extra: Any,
    ) -> "Message":
        """Build a Message for an inbound external-channel turn.

        Used by webhooks where the sender is a real human but the
        platform does not have a ``User`` row for them. The ``kind``
        argument selects between the two historical sender_type
        buckets — ``"messaging"`` for asynchronous channels (SMS,
        Telegram, WhatsApp, etc.) and ``"chat"`` for synchronous
        chat platforms (Slack, Discord, Teams, Mattermost, etc.).

        Records the channel-specific address in
        ``message_metadata['external_address']`` so admin views can
        surface it.

        Args:
            channel: provider/channel identifier — "sms", "telegram",
                "whatsapp", "slack", "discord", "teams", etc. Recorded
                in metadata; does NOT determine sender_type.
            kind: "messaging" (default) for async messaging channels,
                or "chat" for sync chat platforms. Determines
                sender_type per the historical convention.
        """
        from modules.models import Message

        if kind not in ("messaging", "chat"):
            raise ValueError(
                f"MessageBuilder.from_external: kind must be 'messaging' or 'chat', got {kind!r}"
            )

        sender_type = SENDER_EXTERNAL_CHAT if kind == "chat" else SENDER_EXTERNAL_MESSAGING
        metadata = dict(message_metadata or {})
        metadata.setdefault("channel", channel)
        if external_address:
            metadata.setdefault("external_address", external_address)

        return Message(
            conversation_id=conversation.id,
            content=content,
            content_type=content_type,
            role="user",  # external humans speak as the user role for LLM context
            sender=SENDER_USER,
            sender_type=sender_type,
            sender_id=None,
            conversation_type=conversation.conversation_type or "user-agent",
            message_metadata=metadata,
            **extra,
        )
