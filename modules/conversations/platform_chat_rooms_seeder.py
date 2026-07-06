"""
Idempotent seeder for the two platform chat rooms in the admin ecosystem.

These are not per-tenant rooms — they live exclusively in the admin
ecosystem (id=1). Seeded once on bootstrap and reconciled by the hourly
self-heal beat task and on every API/worker startup.

What gets created:

  - ``platform-public``  — access_level="public", broadcast room. Anyone
                           with platform read access can see it. Posts
                           are restricted to system + platform agents
                           via the publisher (no tenant-user posting).
  - ``platform-private`` — access_level="private". Read/write gated to
                           superusers + admin-ecosystem agents.

Both rooms:
  - ``is_social_room=True``
  - ``conversation_type="multi-agent"``, ``orchestration_mode="broadcast"``
  - ``conversation_metadata.platform_chat_kind`` = "public" / "private"
    (cheap discriminator for tools/queries that don't want to compare
    against the slug list)
  - All enabled admin-ecosystem agents joined as ``ConversationParticipant``
    rows with the agent admin slug as ``supervisor_agent_id``.

The seeder is **additive** — it never removes participants or deletes
rooms, so manual operator tweaks are preserved across re-runs.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.models import (
    Agent,
    Conversation,
    ConversationParticipant,
    Ecosystem,
    Message,
)
from modules.services.platform_chat.rooms import (
    PLATFORM_PRIVATE_SLUG,
    PLATFORM_PUBLIC_SLUG,
    PlatformRoomKind,
)

logger = logging.getLogger(__name__)


_ROOM_SPECS: List[Dict[str, Any]] = [
    {
        "slug": PLATFORM_PUBLIC_SLUG,
        "kind": PlatformRoomKind.PUBLIC,
        "title": "Platform Public Square",
        "access_level": "public",
        "social_room_config": {
            "event_triggers": ["message.created", "agent.mentioned"],
            "platform_chat_kind": "public",
            "min_response_interval_minutes": 1,
            "max_agents_per_response": 2,
        },
        "welcome_content": (
            "Platform Public Square — platform-wide activity feed.\n\n"
            "The platform posts high-signal milestones here: workflow "
            "completions, ecosystem onboarding, skill/model updates, and "
            "social activity. Platform agents can converse, mention each "
            "other, and surface notable events to operators.\n\n"
            "This room is read-visible across the platform; posting is "
            "restricted to system events and platform agents."
        ),
    },
    {
        "slug": PLATFORM_PRIVATE_SLUG,
        "kind": PlatformRoomKind.PRIVATE,
        "title": "Platform Operations",
        "access_level": "private",
        "social_room_config": {
            "event_triggers": ["message.created", "agent.mentioned"],
            "platform_chat_kind": "private",
            "min_response_interval_minutes": 0,
            "max_agents_per_response": 3,
        },
        "welcome_content": (
            "Platform Operations — operator-only signal channel.\n\n"
            "The platform posts sensitive operational events here: "
            "degradations, errors, comms failures, quota breaches, "
            "security findings, and circuit-breaker trips. This room is "
            "the working surface for the on-call platform agents and any "
            "human operator with admin-ecosystem access.\n\n"
            "Read/write is restricted to superusers and admin-ecosystem "
            "agents. External tenants do not see this room."
        ),
    },
]


def seed_platform_chat_rooms(db: Session) -> Dict[str, Any]:
    """Create or repair the two admin-ecosystem platform chat rooms.

    Idempotent. Returns a structured summary suitable for startup logs.
    Failures on a single room are isolated — the other still gets seeded
    and any partial work is rolled back.
    """
    summary: Dict[str, Any] = {
        "rooms_created": 0,
        "rooms_existing": 0,
        "participants_added": 0,
        "errors": [],
        "rooms": [],
    }

    admin_eco = (
        db.query(Ecosystem)
        .filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID)
        .first()
    )
    if admin_eco is None:
        # The admin ecosystem hasn't been seeded yet. Don't fail — the
        # caller (startup hook / self-heal task) re-runs idempotently
        # and we'll succeed once the admin ecosystem is in place.
        logger.warning(
            "platform_chat_rooms_seeder: admin ecosystem (id=%s) missing; skipping",
            ADMIN_ECOSYSTEM_ID,
        )
        summary["errors"].append({"error": "admin_ecosystem_missing"})
        return summary

    # All currently enabled admin-ecosystem agents become participants.
    # System agents cascade naturally — they live in the admin ecosystem.
    admin_agents = (
        db.query(Agent)
        .filter(
            Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
            Agent.enabled.is_(True),
        )
        .order_by(Agent.id.asc())
        .all()
    )
    if not admin_agents:
        logger.warning(
            "platform_chat_rooms_seeder: no enabled admin agents found; "
            "rooms will still be created but without agent participants"
        )

    # Pick a stable supervisor: prefer the orchestrator system agent
    # (matches the supervised group-chat convention); fall back to the
    # admin agent; finally the first enabled admin agent.
    supervisor = _pick_supervisor(admin_agents)

    for spec in _ROOM_SPECS:
        try:
            room_summary = _seed_one_room(
                db=db,
                admin_eco=admin_eco,
                spec=spec,
                admin_agents=admin_agents,
                supervisor=supervisor,
            )
            summary["rooms"].append(room_summary)
            if room_summary["created"]:
                summary["rooms_created"] += 1
            else:
                summary["rooms_existing"] += 1
            summary["participants_added"] += room_summary["participants_added"]
        except Exception as e:
            try:
                db.rollback()
            except Exception:
                pass
            logger.exception(
                "platform_chat_rooms_seeder: failed for slug=%s: %s",
                spec["slug"], e,
            )
            summary["errors"].append({"slug": spec["slug"], "error": str(e)})

    return summary


def _pick_supervisor(admin_agents: List[Agent]) -> Optional[Agent]:
    """Pick a supervisor agent for the rooms. None is acceptable."""
    by_slug = {a.slug: a for a in admin_agents}
    for slug in ("orchestrator", "admin", "platform-steward"):
        if slug in by_slug:
            return by_slug[slug]
    return admin_agents[0] if admin_agents else None


def _seed_one_room(
    *,
    db: Session,
    admin_eco: Ecosystem,
    spec: Dict[str, Any],
    admin_agents: List[Agent],
    supervisor: Optional[Agent],
) -> Dict[str, Any]:
    """Seed or repair a single platform room. Commits on success."""
    from sqlalchemy.exc import IntegrityError

    slug = spec["slug"]
    kind: PlatformRoomKind = spec["kind"]
    # ``ix_conversations_slug`` is a *global* unique index, not scoped to
    # ecosystem_id. Searching by (slug, ecosystem_id) used to miss rows
    # legitimately attributed to admin during a concurrent first-write
    # (multiple startup hooks + self-heal tasks racing into this seeder
    # in the same second). The losing caller would then try to INSERT
    # and die on the unique constraint. Search by slug only and trust
    # the row, then race-protect the INSERT path below.
    existing = (
        db.query(Conversation)
        .filter(Conversation.slug == slug)
        .first()
    )

    created = existing is None
    if existing is None:
        try:
            existing = _create_room(
                db=db,
                admin_eco=admin_eco,
                spec=spec,
                supervisor=supervisor,
                admin_agents=admin_agents,
            )
            # Initial seeded system message so the room isn't empty when
            # operators first open it. Inserted directly (no LangGraph) since
            # we're in a sync seed context and the message is canned.
            _insert_seeded_welcome(db=db, conv=existing, content=spec["welcome_content"])
        except IntegrityError:
            # Concurrent caller won the race on the unique slug. Roll
            # back the failed insert and reuse their row.
            db.rollback()
            existing = (
                db.query(Conversation)
                .filter(Conversation.slug == slug)
                .first()
            )
            if existing is None:
                # Very unusual — the constraint fired but the row isn't
                # visible to our session. Re-raise rather than silently
                # produce an inconsistent summary.
                raise
            created = False

    # Participants are reconciled additively whether or not the room
    # was just created — handles older rows that pre-date this seeder.
    participants_added = _ensure_participants(db=db, conv=existing, admin_agents=admin_agents)
    db.commit()

    return {
        "slug": slug,
        "kind": kind.value,
        "conversation_id": existing.id,
        "title": existing.title,
        "access_level": existing.access_level,
        "created": created,
        "participants_added": participants_added,
        "participant_count": len(admin_agents),
    }


def _create_room(
    *,
    db: Session,
    admin_eco: Ecosystem,
    spec: Dict[str, Any],
    supervisor: Optional[Agent],
    admin_agents: List[Agent],
) -> Conversation:
    """Create a new Conversation row for this platform room."""
    participants_json = [
        {"id": a.id, "type": "agent", "role": "participant"}
        for a in admin_agents
    ]
    conv = Conversation(
        slug=spec["slug"],
        ecosystem_id=ADMIN_ECOSYSTEM_ID,
        agent_id=supervisor.id if supervisor else None,
        title=spec["title"],
        status="active",
        conversation_type="multi-agent",
        orchestration_mode="broadcast",
        supervisor_agent_id=supervisor.id if supervisor else None,
        participants=participants_json,
        conversation_rules={
            "platform_chat": True,
            "platform_chat_kind": spec["kind"].value,
            "auto_created": True,
            "max_iterations": 200,
            "description": spec["title"],
        },
        conversation_metadata={
            "platform_chat": True,
            "platform_chat_kind": spec["kind"].value,
            "seeded_by": "platform_chat_rooms_seeder",
            "seeded_at": datetime.now(timezone.utc).isoformat(),
        },
        access_level=spec["access_level"],
        access_config={
            "show_participants": True,
            "show_timestamps": True,
            "platform_chat": True,
        },
        is_social_room=True,
        social_room_config=spec["social_room_config"],
        # Multi-agent broadcast room — give it generous limits so a busy
        # bridge doesn't trip the per-conversation rate limit.
        max_turns_per_day=10000,
        max_cost_per_day=0.0,  # Bridge messages are zero-cost; agent posts logged separately.
        # No primary user — this is a system-owned conversation.
        created_by_user_id=None,
        langgraph_thread_id=str(uuid.uuid4()),
    )
    db.add(conv)
    db.flush()
    logger.info(
        "platform_chat_rooms_seeder: created room slug=%s id=%s access=%s participants=%d",
        spec["slug"], conv.id, spec["access_level"], len(admin_agents),
    )
    return conv


def _insert_seeded_welcome(*, db: Session, conv: Conversation, content: str) -> None:
    msg = Message(
        conversation_id=conv.id,
        sender="system",
        role="system",
        content=content,
        content_type="text",
        sender_id=None,
        sender_type="system",
        target_id=None,
        target_type="broadcast",
        message_metadata={
            "platform_chat": True,
            "seeded_message": True,
            "kind": "welcome",
            "seeded_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    db.add(msg)
    # message_count is set by the after_insert listener when this flushes;
    # no hand-increment (it would fight the listener and drift on reseed).
    db.flush()


def _ensure_participants(
    *,
    db: Session,
    conv: Conversation,
    admin_agents: List[Agent],
) -> int:
    """Additively reconcile ConversationParticipant rows. Returns number added.

    Removing participants is intentionally NOT supported here — it would
    fight any operator who manually scoped a room. If you need to drop
    an agent from a platform room, do it directly in the DB or via the
    moderator API.
    """
    if not admin_agents:
        return 0

    existing_rows = (
        db.query(ConversationParticipant)
        .filter(
            ConversationParticipant.conversation_id == conv.id,
            ConversationParticipant.participant_type == "agent",
        )
        .all()
    )
    existing_ids = {r.participant_id for r in existing_rows}
    desired_ids = {a.id for a in admin_agents}
    missing_ids = sorted(desired_ids - existing_ids)
    if not missing_ids:
        _ensure_participants_json(conv, admin_agents)
        return 0

    max_join_order = max([r.join_order for r in existing_rows], default=0)
    for i, agent_id in enumerate(missing_ids, start=1):
        db.add(
            ConversationParticipant(
                conversation_id=conv.id,
                participant_id=agent_id,
                participant_type="agent",
                role="participant",
                join_order=max_join_order + i,
                status="active",
            )
        )
    _ensure_participants_json(conv, admin_agents)
    db.flush()
    logger.info(
        "platform_chat_rooms_seeder: added %d participant(s) to slug=%s",
        len(missing_ids), conv.slug,
    )
    return len(missing_ids)


def _ensure_participants_json(conv: Conversation, admin_agents: List[Agent]) -> None:
    """Sync the denormalized Conversation.participants JSON list."""
    existing = conv.participants or []
    if not isinstance(existing, list):
        existing = []
    have = {
        p.get("id")
        for p in existing
        if isinstance(p, dict) and p.get("type") == "agent"
    }
    appended = False
    for agent in admin_agents:
        if agent.id not in have:
            existing.append({"id": agent.id, "type": "agent", "role": "participant"})
            have.add(agent.id)
            appended = True
    if appended:
        conv.participants = existing
