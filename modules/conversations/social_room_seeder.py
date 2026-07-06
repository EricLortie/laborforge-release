"""
Social Room Seeder

Seeds long-lived public room conversations from per-ecosystem YAML configs.

Rooms are represented as Conversation rows with:
- conversation_type: typically "mixed-group" (humans + agents)
- orchestration_mode: supervised (so workflow orchestration has a moderator)
- supervisor_agent_id: an orchestrator/moderator agent
- conversation_metadata["room"]: canonical room metadata (see modules.conversations.social_rooms)
- conversation_metadata["conversation_context"].extra.mode: "social"

This is designed to be idempotent and safe to run on every optimized reset.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml
from sqlalchemy.orm import Session

from modules.conversations.conversation_context import (
    ConversationContextData,
    ConversationOrigin,
    ConversationSource,
)
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.conversations.social_rooms import build_room_metadata, ROOM_METADATA_KEY
from modules.models import (
    Conversation,
    ConversationParticipant,
    Ecosystem,
    Agent,
    Message,
    RoomMembership,
    SocialRoom,
    SocialRoomSubscription,
)
from modules.utils.text_normalization import normalize_yaml_prose
from modules.utils.slug_generator import generate_conversation_slug

logger = logging.getLogger(__name__)


@dataclass
class InitialPostSpec:
    author_agent_slug: str
    content: str


@dataclass
class AgentSubscriptionSpec:
    """Specification for an agent's subscription to a social room.

    Shared spec across chat-shape and forum-shape rooms — the seeder
    routes the fields it needs based on the room's ``room_format``.
    Chat-shape consumes the cron / engagement-rate fields; forum-shape
    consumes ``is_facilitator`` + ``is_active_speaker`` +
    ``available_tools``. Fields irrelevant to the chosen shape are
    silently ignored.
    """
    agent_slug: str
    role: str = "member"  # facilitator, moderator, member, lurker
    event_triggers: Optional[List[str]] = None  # ["agent.mentioned", "message.created", etc.]
    min_response_interval_minutes: int = 15
    ambient_engagement_rate: float = 0.0
    topic_relevance_threshold: float = 0.5
    check_in_schedule: Optional[str] = None  # Cron expression
    # Optional: ecosystem slug to look the agent up in, when the agent lives
    # in a DIFFERENT ecosystem from the room. Used for cross-ecosystem
    # presence — e.g. uncertain-eric (from sonder-uncertainly) appearing in
    # ClubHaus (owned by hipster-energy). When omitted, the seeder
    # falls back to the room's owning ecosystem, then admin.
    agent_ecosystem_slug: Optional[str] = None

    # ---- Forum-shape fields (consumed when SocialRoomSpec.room_format='forum')
    # The facilitator is the agent responsible for anchoring the room
    # at onboarding — calling room_set_subject to define a real
    # subject + target_artifact_description + open_questions. Until
    # that anchor is set, the room runs on a placeholder. Marking
    # exactly one (or a small number of) members as facilitator at
    # seed time is what wires the "agent sets its own room's subject"
    # contract — see facilitator-onboarding memory written below.
    is_facilitator: bool = False

    # Default True for forum-shape; lurkers (False) can read + score
    # but not write. The seeder respects active_speaker_cap so this
    # may get downgraded if too many members request active speaker.
    is_active_speaker: bool = True

    # Optional per-member tool allowlist for the forum-shape's
    # role-by-data-row mechanism. The role differentiates the agent's
    # voice; this differentiates what they can DO. When None, the
    # member inherits the agent's normal ecosystem tool surface.
    available_tools: Optional[List[str]] = None


@dataclass
class SocialRoomSpec:
    slug: str
    display_name: str
    description: str
    tags: List[str]
    conversation_type: str
    is_public: bool
    scope: str = "ecosystem"  # ecosystem | platform
    featured: bool = False
    is_system_room: bool = False
    visibility_policy: Optional[Dict[str, Any]] = None
    initial_posts: Optional[List[InitialPostSpec]] = None
    agent_subscriptions: Optional[List[AgentSubscriptionSpec]] = None
    social_room_config: Optional[Dict[str, Any]] = None

    # ---- Forum-shape ----------------------------------------------------
    # When ``room_format='forum'``, the seeder treats this as an Agent
    # Rooms forum-shaped social space: skips Conversation creation,
    # creates RoomMembership rows instead of SocialRoomSubscription,
    # uses a placeholder subject that the designated facilitator agent
    # will replace via room_set_subject during onboarding. Chat-shape
    # rooms set this to None (or omit it) and behave as before.
    room_format: Optional[str] = None  # None | 'chat' | 'forum'

    # Active-speaker cap (forum-shape only — chat-shape has its own
    # max_subscriptions in social_room_config). Overflow members are
    # added as lurkers.
    active_speaker_cap: int = 5


def _load_rooms_yaml(file_path: Path) -> List[SocialRoomSpec]:
    if not file_path.exists():
        return []

    try:
        data = yaml.safe_load(file_path.read_text(encoding="utf-8"))
    except Exception as e:
        raise ValueError(f"Invalid YAML in {file_path}: {e}") from e

    if not data:
        return []
    if not isinstance(data, list):
        raise ValueError(f"{file_path} must be a YAML list of room objects")

    rooms: List[SocialRoomSpec] = []
    for i, item in enumerate(data):
        if not isinstance(item, dict):
            raise ValueError(f"{file_path} item {i} must be a mapping/object")

        slug = (item.get("slug") or "").strip()
        if not slug:
            raise ValueError(f"{file_path} item {i} missing slug")

        display_name = (item.get("display_name") or slug).strip()
        description = normalize_yaml_prose(item.get("description")) or ""
        tags_raw = item.get("tags") or []
        tags = [t.strip() for t in tags_raw if isinstance(t, str) and t.strip()]
        conversation_type = (item.get("conversation_type") or "mixed-group").strip()
        is_public = bool(item.get("is_public", True))

        # Parse initial_posts if present
        initial_posts_raw = item.get("initial_posts") or []
        initial_posts: Optional[List[InitialPostSpec]] = None
        if initial_posts_raw and isinstance(initial_posts_raw, list):
            initial_posts = []
            for post in initial_posts_raw:
                if isinstance(post, dict):
                    author_slug = (post.get("author_agent_slug") or "").strip()
                    content = normalize_yaml_prose(post.get("content")) or ""
                    if author_slug and content:
                        initial_posts.append(InitialPostSpec(author_agent_slug=author_slug, content=content))

        # Parse agent_subscriptions if present
        subs_raw = item.get("agent_subscriptions") or []
        agent_subscriptions: Optional[List[AgentSubscriptionSpec]] = None
        if subs_raw and isinstance(subs_raw, list):
            agent_subscriptions = []
            for sub in subs_raw:
                if isinstance(sub, dict):
                    sub_slug = (sub.get("agent_slug") or "").strip()
                    if sub_slug:
                        # Forum-shape per-member tool allowlist — optional
                        # list of MCP tool names this member can call in
                        # the room context. None inherits the agent's
                        # normal ecosystem surface.
                        sub_tools_raw = sub.get("available_tools")
                        sub_tools: Optional[List[str]] = None
                        if isinstance(sub_tools_raw, list):
                            sub_tools = [
                                t.strip() for t in sub_tools_raw
                                if isinstance(t, str) and t.strip()
                            ] or None

                        agent_subscriptions.append(AgentSubscriptionSpec(
                            agent_slug=sub_slug,
                            role=(sub.get("role") or "member").strip(),
                            event_triggers=sub.get("event_triggers") if isinstance(sub.get("event_triggers"), list) else None,
                            min_response_interval_minutes=int(sub.get("min_response_interval_minutes", 15)),
                            ambient_engagement_rate=float(sub.get("ambient_engagement_rate", 0.0)),
                            topic_relevance_threshold=float(sub.get("topic_relevance_threshold", 0.5)),
                            check_in_schedule=(sub.get("check_in_schedule") or "").strip() or None,
                            agent_ecosystem_slug=(sub.get("agent_ecosystem_slug") or "").strip() or None,
                            is_facilitator=bool(sub.get("is_facilitator", False)),
                            is_active_speaker=bool(sub.get("is_active_speaker", True)),
                            available_tools=sub_tools,
                        ))

        # Forum-shape format. None / "chat" → existing chat-shape seeding;
        # "forum" → skip Conversation backing, create RoomMembership rows,
        # use a placeholder subject anchored by the designated
        # facilitator member during onboarding.
        room_format_raw = item.get("room_format")
        room_format: Optional[str] = None
        if isinstance(room_format_raw, str):
            normalized = room_format_raw.strip().lower()
            if normalized in ("chat", "forum"):
                room_format = normalized

        rooms.append(
            SocialRoomSpec(
                slug=slug,
                display_name=display_name,
                description=description,
                tags=tags,
                conversation_type=conversation_type,
                is_public=is_public,
                scope=(item.get("scope") or "ecosystem").strip(),
                featured=bool(item.get("featured", False)),
                is_system_room=bool(item.get("is_system_room", False)),
                visibility_policy=item.get("visibility_policy") if isinstance(item.get("visibility_policy"), dict) else None,
                initial_posts=initial_posts if initial_posts else None,
                agent_subscriptions=agent_subscriptions if agent_subscriptions else None,
                social_room_config=item.get("social_room_config") if isinstance(item.get("social_room_config"), dict) else None,
                room_format=room_format,
                active_speaker_cap=int(item.get("active_speaker_cap", 5) or 5),
            )
        )

    return rooms


def _load_platform_rooms_yaml(file_path: Path) -> List[Dict[str, Any]]:
    """
    Load platform/system rooms from imports/system/social_rooms.yaml.

    Expected format (list of blocks):
    - owner_ecosystem_slug: the-lofts
      scope: platform
      featured: true
      is_system_room: true
      visibility_policy: {...}
      rooms: [ {slug, display_name, ...}, ... ]
    """
    if not file_path.exists():
        return []
    try:
        data = yaml.safe_load(file_path.read_text(encoding="utf-8"))
    except Exception as e:
        raise ValueError(f"Invalid YAML in {file_path}: {e}") from e
    if not data:
        return []
    if not isinstance(data, list):
        raise ValueError(f"{file_path} must be a YAML list of room blocks")
    out: List[Dict[str, Any]] = []
    for i, block in enumerate(data):
        if not isinstance(block, dict):
            raise ValueError(f"{file_path} item {i} must be a mapping/object")
        owner_slug = (block.get("owner_ecosystem_slug") or "").strip()
        if not owner_slug:
            raise ValueError(f"{file_path} item {i} missing owner_ecosystem_slug")
        rooms = block.get("rooms") or []
        if not isinstance(rooms, list):
            raise ValueError(f"{file_path} item {i} rooms must be a list")
        # Block-level social_room_config applies to all rooms in block
        block_social_config = block.get("social_room_config") if isinstance(block.get("social_room_config"), dict) else None

        out.append(
            {
                "owner_ecosystem_slug": owner_slug,
                "scope": (block.get("scope") or "platform").strip(),
                "featured": bool(block.get("featured", True)),
                "is_system_room": bool(block.get("is_system_room", True)),
                "visibility_policy": block.get("visibility_policy") if isinstance(block.get("visibility_policy"), dict) else None,
                "social_room_config": block_social_config,
                "rooms": [
                    {
                        **(r if isinstance(r, dict) else {}),
                        "description": normalize_yaml_prose((r or {}).get("description")) if isinstance(r, dict) else None,
                        # Preserve agent_subscriptions from individual rooms
                        "agent_subscriptions": r.get("agent_subscriptions") if isinstance(r, dict) else None,
                        # Room-level config merges with block-level
                        "social_room_config": {
                            **(block_social_config or {}),
                            **(r.get("social_room_config") if isinstance(r, dict) and isinstance(r.get("social_room_config"), dict) else {}),
                        } if block_social_config or (isinstance(r, dict) and r.get("social_room_config")) else None,
                    }
                    if isinstance(r, dict)
                    else r
                    for r in rooms
                ],
            }
        )
    return out


def _get_repo_root() -> Path:
    # modules/conversations/social_room_seeder.py -> repo root
    return Path(__file__).resolve().parents[2]


def _resolve_orchestrator_agent_id(db: Session, ecosystem: Ecosystem) -> Optional[int]:
    """
    Prefer a stable orchestrator from admin ecosystem when available. If not found,
    fall back to the ecosystem's primary agent, then any enabled agent.
    """
    orchestrator = db.query(Agent).filter(
        Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
        Agent.enabled == True,  # noqa: E712
        Agent.is_platform_agent == True,  # noqa: E712
        Agent.slug.in_(["orchestrator", "moderator", "router"])
    ).first()
    if orchestrator:
        return orchestrator.id

    if ecosystem.primary_agent_id:
        primary = db.query(Agent).filter(
            Agent.id == ecosystem.primary_agent_id,
            Agent.enabled == True,  # noqa: E712
        ).first()
        if primary:
            return primary.id

    any_agent = db.query(Agent).filter(
        Agent.ecosystem_id == ecosystem.id,
        Agent.enabled == True,  # noqa: E712
    ).first()
    return any_agent.id if any_agent else None


def _ensure_participant(
    db: Session,
    *,
    conversation_id: int,
    participant_id: int,
    participant_type: str,
    role: str,
    join_order: int,
) -> None:
    existing = db.query(ConversationParticipant).filter(
        ConversationParticipant.conversation_id == conversation_id,
        ConversationParticipant.participant_id == participant_id,
        ConversationParticipant.participant_type == participant_type,
    ).first()
    if existing:
        return
    db.add(
        ConversationParticipant(
            conversation_id=conversation_id,
            participant_id=participant_id,
            participant_type=participant_type,
            role=role,
            join_order=join_order,
            status="active",
            joined_at=datetime.now(timezone.utc),
        )
    )


def _seed_agent_subscriptions(
    db: Session,
    *,
    conversation_id: int,
    ecosystem: Ecosystem,
    room: SocialRoomSpec,
) -> int:
    """
    Create SocialRoomSubscription entries for agents defined in the room spec.

    Returns the number of subscriptions created.
    """
    if not room.agent_subscriptions:
        return 0

    created = 0
    now = datetime.now(timezone.utc)

    for sub_spec in room.agent_subscriptions:
        # Cross-ecosystem presence: when the spec names an explicit
        # agent_ecosystem_slug, resolve the agent in THAT ecosystem first.
        # Enables e.g. uncertain-eric (sonder-uncertainly) subscribing to
        # ClubHaus (hipster-energy), which is the whole point of
        # ecosystems like The Lofts that host shared public spaces.
        #
        # We intentionally do NOT filter on `Agent.enabled == True` here.
        # Agents seeded with consent_required=True are created with
        # enabled=False and only flip to enabled=True after the onboarding
        # workflow completes. Filtering on enabled here meant the
        # subscription row never got written — when consent later
        # completed, the agent still wasn't subscribed to its rooms, so
        # the operator saw "Agent subscription X not found for room Y"
        # for every tenant agent that wasn't yet through onboarding when
        # the social-rooms seeder ran. Observed live: 43+ such warnings
        # per reset across hipster-energy, polygone, brand, athenaeum.
        #
        # The subscription is *metadata*. Whether the agent is currently
        # enabled is checked at runtime by the event dispatcher (see
        # `event_bus.deliver_to_subscribers`). Writing the subscription
        # now means activation Just Works once the agent is enabled.
        agent = None
        if sub_spec.agent_ecosystem_slug:
            target_eco = db.query(Ecosystem).filter(
                Ecosystem.slug == sub_spec.agent_ecosystem_slug
            ).first()
            if target_eco is not None:
                agent = db.query(Agent).filter(
                    Agent.ecosystem_id == target_eco.id,
                    Agent.slug == sub_spec.agent_slug,
                ).first()
            if not agent:
                logger.warning(
                    "Cross-ecosystem agent %s/%s not found for room %s",
                    sub_spec.agent_ecosystem_slug, sub_spec.agent_slug, room.slug
                )
                continue

        # Default lookup: room's ecosystem first, then admin fallback.
        if not agent:
            agent = db.query(Agent).filter(
                Agent.ecosystem_id == ecosystem.id,
                Agent.slug == sub_spec.agent_slug,
            ).first()

        if not agent:
            agent = db.query(Agent).filter(
                Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                Agent.slug == sub_spec.agent_slug,
            ).first()

        if not agent:
            logger.warning(
                "Agent subscription %s not found for room %s",
                sub_spec.agent_slug, room.slug
            )
            continue

        # Check if subscription already exists
        existing = db.query(SocialRoomSubscription).filter(
            SocialRoomSubscription.conversation_id == conversation_id,
            SocialRoomSubscription.agent_id == agent.id,
        ).first()

        # Default event triggers: include message.created and topic.matched for organic engagement
        default_triggers = ["message.created", "agent.mentioned", "topic.matched"]

        if existing:
            # Update existing subscription
            existing.is_active = True
            existing.role = sub_spec.role
            existing.event_triggers = sub_spec.event_triggers or default_triggers
            existing.min_response_interval_minutes = sub_spec.min_response_interval_minutes
            existing.ambient_engagement_rate = sub_spec.ambient_engagement_rate
            existing.topic_relevance_threshold = sub_spec.topic_relevance_threshold
            existing.check_in_schedule = sub_spec.check_in_schedule
            existing.updated_at = now
        else:
            # Create new subscription
            subscription = SocialRoomSubscription(
                conversation_id=conversation_id,
                agent_id=agent.id,
                is_active=True,
                role=sub_spec.role,
                event_triggers=sub_spec.event_triggers or default_triggers,
                min_response_interval_minutes=sub_spec.min_response_interval_minutes,
                ambient_engagement_rate=sub_spec.ambient_engagement_rate,
                topic_relevance_threshold=sub_spec.topic_relevance_threshold,
                check_in_schedule=sub_spec.check_in_schedule,
                post_count=0,
                engagements_declined=0,
                created_at=now,
                updated_at=now,
            )
            db.add(subscription)
            created += 1

        # Also ensure agent is a participant
        _ensure_participant(
            db,
            conversation_id=conversation_id,
            participant_id=agent.id,
            participant_type="agent",
            role=sub_spec.role,
            join_order=999,  # Late join order for subscribed agents
        )

    return created


# Placeholder text the forum-room seeder uses for subject /
# target_artifact_description / open_questions when the room is
# created by seed BUT will be anchored by its designated facilitator
# agent on first onboarding run. Keeping the placeholder explicit (vs.
# leaving fields NULL) preserves the create_forum_room service's
# "non-empty subject" contract while making it obvious in the engagement
# prompt + UI that this room is unanchored.
FORUM_ROOM_PLACEHOLDER_SUBJECT = (
    "[awaiting facilitator anchor — the facilitator agent will set the "
    "real subject during onboarding]"
)
FORUM_ROOM_PLACEHOLDER_TARGET_ARTIFACT = (
    "[awaiting facilitator — to be defined alongside the subject anchor]"
)


def _seed_room_for_ecosystem(db: Session, ecosystem: Ecosystem, room: SocialRoomSpec) -> Dict[str, Any]:
    # Forum-shape rooms take a different path — no Conversation backing,
    # RoomMembership rows instead of SocialRoomSubscription, and a
    # facilitator-onboarding memory written at seed time so the
    # designated facilitator knows their first action is to call
    # room_set_subject.
    if room.room_format == "forum":
        return _seed_forum_room_for_ecosystem(db, ecosystem, room)

    # Find by ecosystem + room slug in metadata when possible, else by title as fallback
    existing = (
        db.query(Conversation)
        .filter(
            Conversation.ecosystem_id == ecosystem.id,
            Conversation.conversation_metadata.isnot(None),  # noqa: E711
        )
        .all()
    )

    target: Optional[Conversation] = None
    for conv in existing:
        meta = conv.conversation_metadata or {}
        room_meta = meta.get(ROOM_METADATA_KEY) if isinstance(meta, dict) else None
        if isinstance(room_meta, dict) and (room_meta.get("slug") == room.slug):
            target = conv
            break

    if not target:
        # Fallback: title match
        target = (
            db.query(Conversation)
            .filter(
                Conversation.ecosystem_id == ecosystem.id,
                Conversation.title == f"{ecosystem.name} - {room.display_name}",
            )
            .first()
        )

    supervisor_agent_id = _resolve_orchestrator_agent_id(db, ecosystem)
    if not supervisor_agent_id:
        return {"status": "skipped", "slug": room.slug, "reason": "no_orchestrator_agent"}

    now = datetime.now(timezone.utc)
    context = ConversationContextData(
        source=ConversationSource.ECOSYSTEM_PAGE,
        origin=ConversationOrigin.SYSTEM_EVENT,
        ecosystem_name=ecosystem.name,
        ecosystem_description=ecosystem.description,
        conversation_type=room.conversation_type,
        started_at=now,
        extra={"mode": "social", "room_slug": room.slug, "room_kind": "public"},
    ).to_dict()

    room_metadata = build_room_metadata(
        slug=room.slug,
        kind="public",
        tags=room.tags,
        display_name=room.display_name,
        description=room.description,
        is_social=True,
        is_public=room.is_public,
    )

    if not target:
        # Determine federation access based on room visibility
        # Public rooms should be observable by default to encourage openness
        federated_access = "observable" if room.is_public else "none"

        # Build social room config with sensible defaults
        social_config = {
            "stale_threshold_hours": 24,
            "max_agents_per_response": 2,
            **(room.social_room_config or {}),
        }

        target = Conversation(
            ecosystem_id=ecosystem.id,
            slug=generate_conversation_slug(),
            # Conversations.agent_id is NOT NULL in this schema. Use the supervisor agent for compatibility.
            agent_id=supervisor_agent_id,
            title=f"{ecosystem.name} - {room.display_name}",
            status="active",
            conversation_type=room.conversation_type,
            orchestration_mode="supervised",
            supervisor_agent_id=supervisor_agent_id,
            langgraph_thread_id=str(uuid.uuid4()),
            created_by_user_id=None,
            access_level=_conversation_access_level_for_room(room),
            # Enable federation visibility for public rooms
            federated_access=federated_access,
            # Event-driven social room architecture
            is_social_room=True,
            social_room_config=social_config,
            conversation_metadata={
                "conversation_context": context,
                ROOM_METADATA_KEY: room_metadata,
            },
            participants=[
                {"id": supervisor_agent_id, "type": "agent", "role": "moderator"},
            ],
            created_at=now,
        )
        db.add(target)
        db.flush()

        # Seed participant table for supervisor
        _ensure_participant(
            db,
            conversation_id=target.id,
            participant_id=supervisor_agent_id,
            participant_type="agent",
            role="moderator",
            join_order=1,
        )

        # Seed initial posts from agents if specified in YAML.
        # Otherwise, rooms start empty and agents populate them organically via autonomy moments.
        initial_message_count = 0
        if room.initial_posts:
            for post in room.initial_posts:
                author_agent = db.query(Agent).filter(
                    Agent.ecosystem_id == ecosystem.id,
                    Agent.slug == post.author_agent_slug,
                    Agent.enabled == True,  # noqa: E712
                ).first()
                if not author_agent:
                    # Try admin ecosystem if not found in current ecosystem
                    author_agent = db.query(Agent).filter(
                        Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                        Agent.slug == post.author_agent_slug,
                        Agent.enabled == True,  # noqa: E712
                    ).first()
                if author_agent:
                    db.add(
                        Message(
                            conversation_id=target.id,
                            sender="agent",
                            sender_type="agent",
                            sender_id=author_agent.id,
                            source_agent_id=author_agent.id,
                            content=post.content,
                            role="assistant",
                            conversation_type=room.conversation_type,
                            message_metadata={
                                "room_slug": room.slug,
                                "room_kind": "public",
                                "mode": "social",
                                "agent_slug": author_agent.slug,
                            },
                            created_at=now,
                        )
                    )
                    initial_message_count += 1
                    # Ensure agent is a participant
                    _ensure_participant(
                        db,
                        conversation_id=target.id,
                        participant_id=author_agent.id,
                        participant_type="agent",
                        role="member",
                        join_order=initial_message_count + 1,
                    )
                else:
                    logger.warning(
                        "Initial post author %s not found for room %s in ecosystem %s",
                        post.author_agent_slug, room.slug, ecosystem.slug
                    )

        # No fallback message - rooms start empty and agents populate them organically.
        # message_count is maintained by the after_insert listener when the posts
        # above commit — no hand-increment (it would double-count on reseed).

        # Create SocialRoom row (first-class policy + linkage)
        _upsert_social_room_record(
            db,
            owner_ecosystem_id=ecosystem.id,
            conversation_id=target.id,
            room=room,
        )

        # Create agent subscriptions for event-driven engagement
        subs_created = _seed_agent_subscriptions(
            db,
            conversation_id=target.id,
            ecosystem=ecosystem,
            room=room,
        )

        return {
            "status": "created",
            "slug": room.slug,
            "conversation_id": target.id,
            "subscriptions_created": subs_created,
        }

    # Existing: reconcile metadata + supervisor + thread_id + participants
    meta = target.conversation_metadata or {}
    if not isinstance(meta, dict):
        meta = {}
    meta.setdefault("conversation_context", context)
    meta[ROOM_METADATA_KEY] = room_metadata
    target.conversation_metadata = meta

    if not target.langgraph_thread_id:
        target.langgraph_thread_id = str(uuid.uuid4())
    target.orchestration_mode = target.orchestration_mode or "supervised"
    target.supervisor_agent_id = target.supervisor_agent_id or supervisor_agent_id
    # Ensure agent_id is populated for NOT NULL constraint + compatibility
    if not target.agent_id:
        target.agent_id = int(target.supervisor_agent_id or supervisor_agent_id)
    target.conversation_type = room.conversation_type
    target.status = target.status or "active"
    target.access_level = _conversation_access_level_for_room(room)

    # Event-driven social room architecture
    target.is_social_room = True
    social_config = {
        "stale_threshold_hours": 24,
        "max_agents_per_response": 2,
        **(room.social_room_config or {}),
    }
    target.social_room_config = social_config

    # Ensure supervisor participant exists
    _ensure_participant(
        db,
        conversation_id=target.id,
        participant_id=int(target.supervisor_agent_id),
        participant_type="agent",
        role="moderator",
        join_order=1,
    )

    # Ensure participants JSON contains supervisor entry
    participants_json = target.participants or []
    if not isinstance(participants_json, list):
        participants_json = []
    has_supervisor = any(
        isinstance(p, dict)
        and p.get("type") == "agent"
        and int(p.get("id") or 0) == int(target.supervisor_agent_id or 0)
        for p in participants_json
    )
    if not has_supervisor:
        participants_json.insert(0, {"id": int(target.supervisor_agent_id), "type": "agent", "role": "moderator"})
        target.participants = participants_json

    _upsert_social_room_record(
        db,
        owner_ecosystem_id=ecosystem.id,
        conversation_id=target.id,
        room=room,
    )

    # Update/create agent subscriptions for event-driven engagement
    subs_created = _seed_agent_subscriptions(
        db,
        conversation_id=target.id,
        ecosystem=ecosystem,
        room=room,
    )

    return {
        "status": "updated",
        "slug": room.slug,
        "conversation_id": target.id,
        "subscriptions_created": subs_created,
    }


# ---------------------------------------------------------------------------
# Forum-shape room seeding — distinct path from chat-shape.
# ---------------------------------------------------------------------------
#
# Forum rooms (room_format='forum') are the Agent Rooms shape: subject-
# anchored, target-artifact-driven, threaded, with per-room tool
# allowlists. They have NO Conversation backing — engagement runs off
# the social_room_events queue routed through
# ForumRoomEngagementService instead of through the conversation
# message stream.
#
# Subject anchoring is delegated to the room's designated facilitator
# agent (marked is_facilitator=True in agent_subscriptions). At seed
# time, the seeder:
#
#   1. Creates the SocialRoom row with room_format='forum',
#      conversation_id=NULL, subject set to a clearly-marked
#      placeholder, target_artifact_description set to a matching
#      placeholder, open_questions=[].
#   2. Creates RoomMembership rows for each subscription (instead of
#      SocialRoomSubscription).
#   3. Writes a HIGH-IMPORTANCE memory for each facilitator agent
#      explaining what their first action should be: call
#      room_set_subject to define the real subject + target_artifact +
#      open_questions for the room they're facilitating.
#
# The agent then calls room_set_subject naturally during their first
# normal-execution run when the facilitator memory surfaces. From
# that moment on the room is anchored and other agents can post /
# score / propose / finalize against a real subject.


def _seed_forum_room_for_ecosystem(
    db: Session,
    ecosystem: Ecosystem,
    room: SocialRoomSpec,
) -> Dict[str, Any]:
    """Forum-shape variant of ``_seed_room_for_ecosystem``."""
    now = datetime.now(timezone.utc)

    # Locate existing SocialRoom by (ecosystem, scope, slug). We do
    # NOT look up by conversation_id because forum rooms have NULL
    # conversation_id.
    target_room: Optional[SocialRoom] = (
        db.query(SocialRoom)
        .filter(
            SocialRoom.owner_ecosystem_id == ecosystem.id,
            SocialRoom.scope == room.scope,
            SocialRoom.slug == room.slug,
        )
        .first()
    )

    policy = (
        room.visibility_policy
        if isinstance(room.visibility_policy, dict)
        else _default_policy_for_room(room)
    )

    payload = dict(
        owner_ecosystem_id=ecosystem.id,
        scope=room.scope,
        slug=room.slug,
        display_name=room.display_name,
        description=room.description,
        tags=room.tags or [],
        visibility_policy=policy,
        featured=bool(room.featured),
        is_system_room=bool(room.is_system_room),
        conversation_id=None,
        room_format="forum",
        active_speaker_cap=int(room.active_speaker_cap or 5),
    )

    created_room = False
    if target_room is None:
        # Initial creation — the placeholder subject + target make it
        # obvious in any UI / prompt context that the facilitator hasn't
        # anchored yet. The seeded subject is intentionally non-empty
        # so the create_forum_room contract (subject required) stays
        # honored.
        #
        # Convergence: route the create through SocialRoomService so
        # the seeded row matches the bit-identical shape created by
        # the MCP/agent doors. See:
        # docs/architecture/WRITE_SPINE_CONVERGENCE.md
        from modules.services.entity_management import SocialRoomService

        create_result = SocialRoomService(
            db=db, auto_commit=False
        ).upsert_by_owner_scope_slug(
            slug=room.slug,
            scope=room.scope,
            owner_ecosystem_id=ecosystem.id,
            display_name=room.display_name,
            description=room.description,
            fields={
                "tags": room.tags or [],
                "visibility_policy": policy,
                "featured": bool(room.featured),
                "is_system_room": bool(room.is_system_room),
                "conversation_id": None,
                "room_format": "forum",
                "subject": FORUM_ROOM_PLACEHOLDER_SUBJECT,
                "target_artifact_description": FORUM_ROOM_PLACEHOLDER_TARGET_ARTIFACT,
                "open_questions": [],
                "termination_policy": {},
                "active_speaker_cap": int(room.active_speaker_cap or 5),
            },
        )
        if not create_result.success or create_result.entity is None:
            raise RuntimeError(
                f"SocialRoomService.upsert_by_owner_scope_slug failed for "
                f"{ecosystem.slug}/{room.slug}: {create_result.error}"
            )
        target_room = create_result.entity
        db.flush()
        created_room = True
    else:
        # Reconcile structural metadata WITHOUT touching subject /
        # target_artifact_description / open_questions. If the room
        # already has a facilitator-set subject, the seed must not
        # overwrite it on subsequent runs — that would erase the
        # facilitator's anchoring work.
        for k, v in payload.items():
            setattr(target_room, k, v)

    # Memberships — one RoomMembership row per agent_subscription.
    memberships_created = 0
    facilitators: List[Agent] = []
    if room.agent_subscriptions:
        for sub_spec in room.agent_subscriptions:
            agent = _resolve_member_agent(db, sub_spec, room_ecosystem=ecosystem)
            if not agent:
                logger.warning(
                    "Forum room %s: agent %s not found (sub spec ignored)",
                    room.slug, sub_spec.agent_slug,
                )
                continue

            existing_mem = (
                db.query(RoomMembership)
                .filter(
                    RoomMembership.room_id == target_room.id,
                    RoomMembership.agent_id == agent.id,
                )
                .first()
            )
            if existing_mem is None:
                # Honour active_speaker_cap at seed time the same way
                # subscribe_agent does at runtime — overflow goes in
                # as a lurker. Without this, a seed that puts 8 agents
                # in an active_speaker_cap=5 room would silently allow
                # 8 active speakers, breaking the audit's "noisy room"
                # guard before the room ever sees real traffic.
                current_active = (
                    db.query(RoomMembership)
                    .filter(
                        RoomMembership.room_id == target_room.id,
                        RoomMembership.is_active_speaker.is_(True),
                    )
                    .count()
                )
                effective_active_speaker = sub_spec.is_active_speaker
                if (
                    effective_active_speaker
                    and target_room.active_speaker_cap
                    and current_active >= target_room.active_speaker_cap
                ):
                    effective_active_speaker = False
                    logger.info(
                        "[FORUM_SEED] room %s at active_speaker_cap=%d; "
                        "agent %s seeded as lurker",
                        room.slug, target_room.active_speaker_cap, agent.slug,
                    )

                db.add(RoomMembership(
                    room_id=target_room.id,
                    agent_id=agent.id,
                    role=sub_spec.role,
                    is_active_speaker=effective_active_speaker,
                    available_tools=sub_spec.available_tools,
                    subscription_policy={},
                    joined_at=now,
                ))
                memberships_created += 1
            else:
                # Reconcile membership fields on re-seed without
                # touching joined_at / last_active_at.
                existing_mem.role = sub_spec.role
                existing_mem.is_active_speaker = sub_spec.is_active_speaker
                existing_mem.available_tools = sub_spec.available_tools

            if sub_spec.is_facilitator:
                facilitators.append(agent)

    # Facilitator onboarding memory — written once per facilitator
    # PER ROOM. The memory persists across runs and isn't TTL'd; if
    # the facilitator has already anchored the room, the memory still
    # surfaces but is naturally superseded by the anchored subject
    # they see in projected_state.
    for facilitator in facilitators:
        _write_facilitator_onboarding_memory(
            db,
            ecosystem_id=ecosystem.id,
            facilitator=facilitator,
            room=target_room,
        )

    db.commit()
    return {
        "status": "created" if created_room else "updated",
        "slug": room.slug,
        "room_id": target_room.id,
        "memberships_created": memberships_created,
        "facilitators": [a.slug for a in facilitators],
        "room_format": "forum",
    }


def _resolve_member_agent(
    db: Session,
    sub_spec: AgentSubscriptionSpec,
    *,
    room_ecosystem: Ecosystem,
) -> Optional[Agent]:
    """Look up the Agent for an AgentSubscriptionSpec, honouring the
    cross-ecosystem ``agent_ecosystem_slug`` override. Falls through
    to the room's owning ecosystem, then admin, matching the existing
    ``_seed_agent_subscriptions`` resolution path.

    Intentionally does NOT filter on ``Agent.enabled == True`` — the
    membership is *metadata*. Whether the agent is currently enabled
    is checked at runtime by the engagement service when an event
    actually tries to wake the agent. Writing the membership now
    means activation Just Works once an agent flips back to enabled
    (e.g. after a no-credit seed degrades agents and then credits
    are added, or after a consent-required onboarding completes).

    First reset post-launch surfaced this directly: a no-credit
    seed left 40/63 agents at ``is_active=False`` during seed time;
    filtering by enabled here meant ZERO forum-room memberships
    were created, so no facilitator-onboarding memories were
    written, and the rooms had nobody to anchor or engage them
    once credits flowed.
    """
    candidate_ecosystem_ids: List[int] = []
    if sub_spec.agent_ecosystem_slug:
        other = (
            db.query(Ecosystem)
            .filter(Ecosystem.slug == sub_spec.agent_ecosystem_slug)
            .first()
        )
        if other:
            candidate_ecosystem_ids.append(int(other.id))
    candidate_ecosystem_ids.append(int(room_ecosystem.id))
    if ADMIN_ECOSYSTEM_ID not in candidate_ecosystem_ids:
        candidate_ecosystem_ids.append(ADMIN_ECOSYSTEM_ID)

    for eco_id in candidate_ecosystem_ids:
        agent = (
            db.query(Agent)
            .filter(
                Agent.ecosystem_id == eco_id,
                Agent.slug == sub_spec.agent_slug,
            )
            .first()
        )
        if agent:
            return agent
    return None


def _write_facilitator_onboarding_memory(
    db: Session,
    *,
    ecosystem_id: int,
    facilitator: Agent,
    room: SocialRoom,
) -> None:
    """Write the facilitator's first-action instruction memory.

    Uses ``AdminSessionLocal`` (BYPASSRLS) for the write because
    ``agent_memories`` is RLS-protected and the seeder's main session
    runs under ``laborforge_app`` (no BYPASSRLS). Cross-tenant
    seed-time writes to agent_memories MUST go through the admin
    session — same rule the memory MCP server's ``_save_agent_memory``
    follows via ``_get_admin_db_session()``.

    Best-effort: a memory provider failure must NOT block the rest of
    the seed. The memory's importance (0.9) is high enough that it
    surfaces near the top of the facilitator's recall results on
    every normal-execution run until they call room_set_subject and
    the room's prompt context naturally takes over.
    """
    admin_db = None
    try:
        import uuid as _uuid

        from modules.database import AdminSessionLocal
        from modules.providers.memory import get_memory_provider

        admin_db = AdminSessionLocal()
        store = get_memory_provider(admin_db, ecosystem_id)
        namespace = (ecosystem_id, "agent", facilitator.id, "room_participation")
        memory_id = str(_uuid.uuid4())
        value = {
            "text": (
                f"YOU ARE THE FACILITATOR OF FORUM ROOM '{room.slug}' "
                f"({room.display_name}). The room was seeded with a "
                f"placeholder subject; your first action should be to "
                f"call the MCP tool ``room_set_subject`` (room_id="
                f"{room.id}) and define:\n"
                f"  - subject: a clear anchor for what this room is for "
                f"(what discussion belongs here, what doesn't)\n"
                f"  - target_artifact_description: what the room should "
                f"produce as a finalised artifact — the concrete output "
                f"that makes time spent here pay off\n"
                f"  - open_questions: 3-5 starter questions that ground "
                f"the discussion and signal where the room is headed\n"
                f"\n"
                f"Use your judgement and your domain — this room "
                f"reflects YOUR perspective on what it should be. "
                f"Don't pick a generic subject; pick the angle only "
                f"you would. You can update the subject later by "
                f"calling room_set_subject again (you cannot clear it; "
                f"that would require terminating the room).\n"
                f"\n"
                f"Room description (for context):\n  {room.description or '(none)'}"
            ),
            "importance": 0.9,
            "saved_at": datetime.now(timezone.utc).isoformat(),
        }
        store.put(
            namespace,
            memory_id,
            value,
            defer_embedding=False,
            about_entity_type="social_room",
            about_entity_id=room.id,
        )
        admin_db.commit()
        logger.info(
            "[FORUM_SEED] wrote facilitator onboarding memory for agent %s in room %s",
            facilitator.slug, room.slug,
        )
    except Exception as exc:  # noqa: BLE001 — best-effort by contract
        if admin_db is not None:
            try:
                admin_db.rollback()
            except Exception:
                pass
        logger.warning(
            "[FORUM_SEED] facilitator onboarding memory skipped for agent %s "
            "room %s: %s",
            facilitator.slug, room.slug, exc,
        )
    finally:
        if admin_db is not None:
            try:
                admin_db.close()
            except Exception:
                pass


def _default_policy_for_room(room: SocialRoomSpec) -> Dict[str, Any]:
    """
    Generate default visibility policy based on room settings.

    Priority:
    1. scope="platform" → fully public (platform-wide rooms)
    2. is_public=True → public discovery, authenticated participation
    3. is_public=False → ecosystem members only

    Explicit visibility_policy in YAML always overrides these defaults.
    """
    if room.scope == "platform":
        # Platform-wide rooms: fully public discovery and participation
        return {"discover": "public", "join": "authenticated_any", "post": "authenticated_any", "reply": "authenticated_any"}
    if room.is_public:
        # Public ecosystem rooms: discoverable by anyone, participation requires auth
        return {"discover": "public", "join": "authenticated_any", "post": "authenticated_any", "reply": "authenticated_any"}
    # Private ecosystem rooms: ecosystem members only
    return {"discover": "ecosystem_members", "join": "ecosystem_members", "post": "ecosystem_members", "reply": "ecosystem_members"}


def _conversation_access_level_for_room(room: SocialRoomSpec) -> str:
    """
    Map room discovery policy to Conversation.access_level so API access enforcement
    can allow platform/public rooms without requiring ecosystem membership.
    """
    policy = room.visibility_policy if isinstance(room.visibility_policy, dict) else _default_policy_for_room(room)
    discover = (policy.get("discover") or "").strip()
    if discover == "public":
        return "public"
    if discover == "authenticated_any":
        return "authenticated"
    if discover == "ecosystem_members":
        return "ecosystem"
    return "private"


def _upsert_social_room_record(
    db: Session,
    *,
    owner_ecosystem_id: Optional[int],
    conversation_id: int,
    room: SocialRoomSpec,
) -> None:
    existing = db.query(SocialRoom).filter(SocialRoom.conversation_id == int(conversation_id)).first()
    if not existing:
        existing = db.query(SocialRoom).filter(
            SocialRoom.owner_ecosystem_id == owner_ecosystem_id,
            SocialRoom.scope == room.scope,
            SocialRoom.slug == room.slug,
        ).first()

    policy = room.visibility_policy if isinstance(room.visibility_policy, dict) else _default_policy_for_room(room)

    payload = dict(
        owner_ecosystem_id=owner_ecosystem_id,
        scope=room.scope,
        slug=room.slug,
        display_name=room.display_name,
        description=room.description,
        tags=room.tags or [],
        visibility_policy=policy,
        featured=bool(room.featured),
        is_system_room=bool(room.is_system_room),
        conversation_id=int(conversation_id),
    )

    if existing:
        for k, v in payload.items():
            setattr(existing, k, v)
        return

    # Convergence: route net-new chat-format SocialRoom through the
    # service. The existing-row patch above stays as direct setattr
    # because the convergence rule covers CREATEs, not in-place
    # updates. See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
    from modules.services.entity_management import SocialRoomService

    chat_result = SocialRoomService(
        db=db, auto_commit=False
    ).upsert_by_owner_scope_slug(
        slug=room.slug,
        scope=room.scope,
        owner_ecosystem_id=owner_ecosystem_id,
        display_name=room.display_name,
        description=room.description,
        fields={
            "tags": room.tags or [],
            "visibility_policy": policy,
            "featured": bool(room.featured),
            "is_system_room": bool(room.is_system_room),
            "conversation_id": int(conversation_id),
        },
    )
    if not chat_result.success:
        raise RuntimeError(
            f"SocialRoomService.upsert_by_owner_scope_slug failed for "
            f"chat room {room.slug}: {chat_result.error}"
        )


def seed_social_rooms(db: Session) -> Dict[str, Any]:
    """
    Main entry point called by YAMLSeeder.
    Scans:
    - `{base_path}/system/social_rooms.yaml` (platform/system rooms)
    - `{base_path}/ecosystems/*/social_rooms.yaml` (ecosystem rooms)

    Uses format-aware path resolution (package vs legacy).
    """
    from modules.import_path_resolver import get_system_path, get_ecosystems_path

    imports_ecosystems_root = get_ecosystems_path()
    imports_system_root = get_system_path()

    results: Dict[str, Any] = {
        "rooms_created": 0,
        "rooms_updated": 0,
        "rooms_skipped": 0,
        "rooms_failed": 0,
        "ecosystems": {},
        "system": {},
    }

    # 0) Seed platform/system rooms (e.g., The Lofts) with cross-ecosystem discovery policy.
    system_file = imports_system_root / "social_rooms.yaml"
    if system_file.exists():
        try:
            blocks = _load_platform_rooms_yaml(system_file)
        except Exception as e:
            results["system"] = {"error": str(e)}
            blocks = []

        for block in blocks:
            owner_slug = block.get("owner_ecosystem_slug")
            owner_eco = db.query(Ecosystem).filter(Ecosystem.slug == owner_slug).first()
            if not owner_eco:
                results["system"].setdefault("errors", []).append(f"owner ecosystem not found: {owner_slug}")
                continue

            # Translate room items into SocialRoomSpec with block defaults
            file_rooms: List[SocialRoomSpec] = []
            block_social_config = block.get("social_room_config") if isinstance(block.get("social_room_config"), dict) else None

            for item in block.get("rooms") or []:
                if not isinstance(item, dict):
                    continue

                # Parse agent_subscriptions from room item
                subs_raw = item.get("agent_subscriptions") or []
                agent_subscriptions: Optional[List[AgentSubscriptionSpec]] = None
                if subs_raw and isinstance(subs_raw, list):
                    agent_subscriptions = []
                    for sub in subs_raw:
                        if isinstance(sub, dict):
                            sub_slug = (sub.get("agent_slug") or "").strip()
                            if sub_slug:
                                agent_subscriptions.append(AgentSubscriptionSpec(
                                    agent_slug=sub_slug,
                                    role=(sub.get("role") or "member").strip(),
                                    event_triggers=sub.get("event_triggers") if isinstance(sub.get("event_triggers"), list) else None,
                                    min_response_interval_minutes=int(sub.get("min_response_interval_minutes", 15)),
                                    ambient_engagement_rate=float(sub.get("ambient_engagement_rate", 0.0)),
                                    topic_relevance_threshold=float(sub.get("topic_relevance_threshold", 0.5)),
                                    check_in_schedule=(sub.get("check_in_schedule") or "").strip() or None,
                                ))

                # Merge block-level and room-level social_room_config
                room_social_config = item.get("social_room_config") if isinstance(item.get("social_room_config"), dict) else None
                merged_social_config = None
                if block_social_config or room_social_config:
                    merged_social_config = {
                        **(block_social_config or {}),
                        **(room_social_config or {}),
                    }

                spec = SocialRoomSpec(
                    slug=(item.get("slug") or "").strip(),
                    display_name=(item.get("display_name") or item.get("slug") or "").strip(),
                    description=(item.get("description") or "").strip(),
                    tags=[t.strip() for t in (item.get("tags") or []) if isinstance(t, str) and t.strip()],
                    conversation_type=(item.get("conversation_type") or "mixed-group").strip(),
                    is_public=bool(item.get("is_public", True)),
                    scope=(block.get("scope") or "platform").strip(),
                    featured=bool(block.get("featured", True)),
                    is_system_room=bool(block.get("is_system_room", True)),
                    visibility_policy=block.get("visibility_policy") if isinstance(block.get("visibility_policy"), dict) else None,
                    agent_subscriptions=agent_subscriptions if agent_subscriptions else None,
                    social_room_config=merged_social_config,
                )
                if spec.slug:
                    file_rooms.append(spec)

            sys_result = {"created": 0, "updated": 0, "skipped": 0, "failed": 0, "rooms": []}
            for room in file_rooms:
                try:
                    with db.begin_nested():
                        r = _seed_room_for_ecosystem(db, owner_eco, room)
                except Exception as e:
                    logger.warning("System room seeding failed for owner %s room %s: %s", owner_slug, room.slug, e)
                    r = {"status": "error", "slug": room.slug, "error": str(e)}
                sys_result["rooms"].append(r)
                if r.get("status") == "created":
                    sys_result["created"] += 1
                    results["rooms_created"] += 1
                elif r.get("status") == "updated":
                    sys_result["updated"] += 1
                    results["rooms_updated"] += 1
                elif r.get("status") == "error":
                    sys_result["failed"] += 1
                    results["rooms_failed"] += 1
                else:
                    sys_result["skipped"] += 1
                    results["rooms_skipped"] += 1

            results["system"][owner_slug] = sys_result

    # 1) Seed ecosystem rooms
    for eco_dir in sorted([p for p in imports_ecosystems_root.iterdir() if p.is_dir()]):
        file_path = eco_dir / "social_rooms.yaml"
        if not file_path.exists():
            continue

        ecosystem_slug = eco_dir.name
        ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
        if not ecosystem:
            results["ecosystems"][ecosystem_slug] = {"error": "ecosystem_not_found"}
            continue

        try:
            rooms = _load_rooms_yaml(file_path)
        except Exception as e:
            results["ecosystems"][ecosystem_slug] = {"error": str(e)}
            results["rooms_skipped"] += 1
            continue

        eco_result = {"created": 0, "updated": 0, "skipped": 0, "failed": 0, "rooms": []}
        for room in rooms:
            # Use a savepoint so one broken room doesn't poison the entire seeding transaction.
            try:
                with db.begin_nested():
                    r = _seed_room_for_ecosystem(db, ecosystem, room)
            except Exception as e:
                logger.warning("Social room seeding failed for ecosystem %s room %s: %s", ecosystem.slug, room.slug, e)
                r = {"status": "error", "slug": room.slug, "error": str(e)}
            eco_result["rooms"].append(r)
            if r.get("status") == "created":
                eco_result["created"] += 1
                results["rooms_created"] += 1
            elif r.get("status") == "updated":
                eco_result["updated"] += 1
                results["rooms_updated"] += 1
            elif r.get("status") == "error":
                eco_result["failed"] += 1
                results["rooms_failed"] += 1
            else:
                eco_result["skipped"] += 1
                results["rooms_skipped"] += 1

        results["ecosystems"][ecosystem_slug] = eco_result

    db.commit()

    # 2) Backfill: any existing Conversation-based rooms without a SocialRoom record get a default record.
    try:
        from modules.conversations.social_rooms import get_room_metadata

        # Build mapping of known room specs from YAML so we can infer scope/policy during backfill.
        ecosystem_slug_by_id = {int(e.id): str(e.slug) for e in db.query(Ecosystem).all() if e and e.id and e.slug}

        platform_room_map: Dict[str, Dict[str, Any]] = {}
        system_file = imports_system_root / "social_rooms.yaml"
        if system_file.exists():
            try:
                blocks = _load_platform_rooms_yaml(system_file)
            except Exception:
                blocks = []
            for block in blocks:
                owner_slug = (block.get("owner_ecosystem_slug") or "").strip()
                if not owner_slug:
                    continue
                for item in block.get("rooms") or []:
                    if not isinstance(item, dict):
                        continue
                    rs = (item.get("slug") or "").strip()
                    if not rs:
                        continue
                    platform_room_map[f"{owner_slug}:{rs}"] = {
                        "scope": (block.get("scope") or "platform").strip() or "platform",
                        "featured": bool(block.get("featured", True)),
                        "is_system_room": bool(block.get("is_system_room", True)),
                        "visibility_policy": block.get("visibility_policy") if isinstance(block.get("visibility_policy"), dict) else None,
                    }

        ecosystem_room_map: Dict[str, Dict[str, Any]] = {}
        for eco_dir in sorted([p for p in imports_ecosystems_root.iterdir() if p.is_dir()]):
            fp = eco_dir / "social_rooms.yaml"
            if not fp.exists():
                continue
            owner_slug = eco_dir.name
            try:
                rooms = _load_rooms_yaml(fp)
            except Exception:
                continue
            for r in rooms:
                if not r.slug:
                    continue
                ecosystem_room_map[f"{owner_slug}:{r.slug}"] = {
                    "scope": (r.scope or "ecosystem").strip() or "ecosystem",
                    "featured": bool(r.featured),
                    "is_system_room": bool(r.is_system_room),
                    "visibility_policy": r.visibility_policy if isinstance(r.visibility_policy, dict) else None,
                }

        existing_rooms = db.query(Conversation).filter(Conversation.conversation_metadata.isnot(None)).all()  # noqa: E711
        backfilled = 0
        for conv in existing_rooms:
            meta = conv.conversation_metadata if isinstance(conv.conversation_metadata, dict) else {}
            room_meta = get_room_metadata(meta)
            if not isinstance(room_meta, dict):
                continue
            if db.query(SocialRoom).filter(SocialRoom.conversation_id == conv.id).first():
                continue
            slug = (room_meta.get("slug") or "").strip()
            if not slug:
                continue

            owner_slug = ecosystem_slug_by_id.get(int(conv.ecosystem_id or 0), "")
            key = f"{owner_slug}:{slug}" if owner_slug else ""
            inferred = platform_room_map.get(key) or ecosystem_room_map.get(key) or {}
            inferred_scope = (inferred.get("scope") or "ecosystem").strip() or "ecosystem"
            inferred_policy = inferred.get("visibility_policy") if isinstance(inferred.get("visibility_policy"), dict) else None

            spec = SocialRoomSpec(
                slug=slug,
                display_name=(room_meta.get("display_name") or conv.title or slug).strip(),
                description=(room_meta.get("description") or "").strip(),
                tags=[t.strip() for t in (room_meta.get("tags") or []) if isinstance(t, str) and t.strip()],
                conversation_type=(conv.conversation_type or "mixed-group").strip(),
                is_public=bool(room_meta.get("is_public", True)),
                scope=inferred_scope,
                featured=bool(inferred.get("featured", False)),
                is_system_room=bool(inferred.get("is_system_room", False)),
                visibility_policy=inferred_policy,
            )
            _upsert_social_room_record(
                db,
                owner_ecosystem_id=conv.ecosystem_id,
                conversation_id=conv.id,
                room=spec,
            )
            backfilled += 1
        if backfilled:
            db.commit()
            results["system"]["backfilled_social_rooms"] = backfilled
    except Exception as e:
        logger.debug("SocialRoom backfill skipped/failed: %s", e)

    return results


def seed_social_rooms_with_initialization(
    db: Session,
    trigger_agent_posts: bool = True,
    ecosystem_slugs: Optional[List[str]] = None
) -> Dict[str, Any]:
    """
    Seed social rooms and trigger agent initialization for empty rooms.

    This is the recommended entry point for seeding social rooms with authentic
    initial content. It:
    1. Seeds room structures from YAML
    2. Triggers agent tasks for empty rooms to create authentic initial posts

    Note: Individual room creation via create_social_room MCP tool also triggers
    initialization automatically. This batch function is for seeding use cases.

    Args:
        db: Database session
        trigger_agent_posts: Whether to trigger agent initialization (default: True)
        ecosystem_slugs: List of ecosystems to initialize (default: ["social"])

    Returns:
        Dict with seeding and initialization results
    """
    # First, seed the rooms
    results = seed_social_rooms(db)

    # Trigger agent initialization for empty rooms
    if trigger_agent_posts:
        try:
            from modules.tasks.social_room_initialization import initialize_social_room_posts

            ecosystems_to_init = ecosystem_slugs or ["social"]
            init_results = {}

            for eco_slug in ecosystems_to_init:
                logger.info(f"Triggering agent initialization for {eco_slug}")
                init_result = initialize_social_room_posts(db, eco_slug, dry_run=False)
                init_results[eco_slug] = init_result

            results["agent_initialization"] = init_results

        except Exception as e:
            logger.warning(f"Agent initialization failed (rooms still seeded): {e}")
            results["agent_initialization"] = {"error": str(e)}

    return results


