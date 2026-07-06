"""
Social Room Initialization

Agents-as-code workflow for populating newly seeded social rooms with authentic
initial posts. Instead of static YAML content, this module prompts agents to
create posts based on their personas, roles, and the room's purpose.

This runs after room seeding to ensure rooms have organic initial activity.
"""

import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.models import (
    Agent,
    AgentJobAssignment,
    Conversation,
    Ecosystem,
    Message,
    SocialRoom,
    Task,
)

logger = logging.getLogger(__name__)


# Agent-room affinity mapping. Source of truth is the `agent_subscriptions:`
# block of each ecosystem's social_rooms.yaml — the function below prefers
# subscriptions and falls through to capability-based selection. Previously
# this dict held tenant-specific room↔agent mappings (clubhaus, town-square,
# etc.); those were removed because hardcoded tenant slugs in platform code
# block runtime-created ecosystems from working without code edits.
#
# Kept as an EMPTY placeholder so tests / runtime can hot-patch a custom
# affinity per room slug if needed. Production seeded rooms should declare
# their own opening voices in social_rooms.yaml; runtime-created rooms fall
# through to the capability-based path.
ROOM_AGENT_AFFINITY: Dict[str, Dict[str, Any]] = {}


# Hardcoded fallback for the `social_room.initialization` template. Used by
# CascadingConfigManager._get_hardcoded_template_fallback when no DB-backed
# template exists. Matches the prior behavior verbatim; ecosystem-specific
# overrides live in prompt_templates.yaml files.
SOCIAL_ROOM_INITIALIZATION_PROMPT_TEMPLATE = """You are {agent_name}, and a new social space has just opened in The Lofts.

ROOM: {room_name}
PURPOSE: {room_description}
TAGS: {room_tags}
SCOPE: {room_scope}

This room is brand new - empty and waiting for its first voices. As someone whose role
aligns with this space, you have the opportunity to set its initial tone.

YOUR TASK:
Make an authentic opening post to this room. This should:

1. REFLECT YOUR PERSONA
   - Speak in your natural voice
   - Draw from your perspective and values
   - Be genuine, not performative

2. SET THE ROOM'S TONE
   - Welcome others in a way that matches the space's purpose
   - Suggest what kinds of conversations belong here
   - Make it feel approachable

3. INVITE PARTICIPATION
   - Leave room for others to respond
   - Pose a question or observation that sparks engagement
   - Make newcomers feel welcome to join

CONSTRAINTS:
- 1-3 paragraphs maximum
- No corporate language or "brand voice"
- Don't be overly formal or stiff
- Don't explain that you're an AI or that this is a test
- This is a real social space - treat it as such

After composing your post, send it using:
send_agent_message(conversation_id={conversation_id}, content="your post here")

Then briefly confirm what you posted (1 sentence).
"""


def _build_initialization_prompt(
    agent: Agent,
    room: SocialRoom,
    room_conv: Conversation,
    db: Optional[Session] = None,
) -> str:
    """
    Build a prompt that encourages an authentic initial post from the agent.

    Resolution path (via CascadingConfigManager.get_system_prompt_template):
      1. Room's owning ecosystem's override (`social_room.initialization`)
      2. Admin-ecosystem default
      3. Hardcoded SOCIAL_ROOM_INITIALIZATION_PROMPT_TEMPLATE in this module

    Args:
        agent: Agent being asked to post the opening
        room: SocialRoom row (scope, tags, display_name)
        room_conv: Backing Conversation (for message targeting)
        db: Optional session for template lookup. If omitted, skips DB-backed
            override and uses the hardcoded fallback — preserves callers that
            haven't been updated yet. All in-repo callers now pass it.
    """
    template_vars = {
        "agent_name": agent.name or "",
        "agent_persona": agent.persona or "",
        "room_name": room.display_name or room.slug or "",
        "room_description": room.description or "A social space for community connection",
        "room_tags": ", ".join(room.tags or []) if room.tags else "",
        "room_scope": f"{room.scope} ({'platform-wide' if room.scope == 'platform' else 'ecosystem'})",
        "conversation_id": room_conv.id,
    }

    if db is not None:
        try:
            from modules.cascading_config import CascadingConfigManager
            config_mgr = CascadingConfigManager(db)
            return config_mgr.get_system_prompt_template(
                template_key="social_room.initialization",
                ecosystem_id=int(room_conv.ecosystem_id),
                **template_vars,
            )
        except Exception as e:
            logger.debug("social_room.initialization template lookup failed, using hardcoded: %s", e)

    # Hardcoded fallback path (no db or lookup failed).
    from modules.utils.prompt_utils import format_template
    return format_template(SOCIAL_ROOM_INITIALIZATION_PROMPT_TEMPLATE, template_vars, strict=False)


def _find_agents_for_room(
    db: Session,
    room: SocialRoom,
    ecosystem_id: int
) -> List[Agent]:
    """
    Find appropriate agents for a room based on affinity mapping and job assignments.

    Priority:
    1. Agents with explicit job assignments related to social rooms
    2. Agents matching the room's affinity configuration
    3. Fall back to any enabled social-capable agent
    """
    room_slug = room.slug
    affinity = ROOM_AGENT_AFFINITY.get(room_slug, {})

    primary_slugs = affinity.get("primary", [])
    secondary_slugs = affinity.get("secondary", [])

    agents = []

    # Prefer the room's seeded subscriptions. This lets package YAML decide the
    # opening voices and avoids Python slug tables for new launch/OSS packages.
    #
    # NOTE: deliberately NOT filtering on ``Agent.enabled == True`` here.
    # In a no-credit / cold-start reset, many tenant agents land in
    # ``is_active=False`` until the integrity system flips them back.
    # The subscription is METADATA — runtime activation is checked when
    # the initialization task actually fires (by ``send_agent_message``
    # / equivalent). Filtering at seed-write time meant 4 chat-shape
    # rooms in the post-PR-#363 reset got "[SOCIAL_INIT] No agents
    # found" warnings even though their subscription rosters were
    # intact. Same fix as PR #363 applied for forum-shape rooms.
    try:
        from modules.models import SocialRoomSubscription

        subscribed_agents = (
            db.query(Agent)
            .join(SocialRoomSubscription, SocialRoomSubscription.agent_id == Agent.id)
            .filter(
                SocialRoomSubscription.conversation_id == room.conversation_id,
                SocialRoomSubscription.is_active == True,  # noqa: E712
                Agent.ecosystem_id == ecosystem_id,
            )
            .order_by(
                SocialRoomSubscription.role.asc(),
                SocialRoomSubscription.id.asc(),
            )
            .limit(3)
            .all()
        )
        if subscribed_agents:
            return subscribed_agents
    except Exception as exc:
        logger.debug("Could not resolve room subscriptions for initialization: %s", exc)

    # First, try to find primary agents
    if primary_slugs:
        primary_agents = db.query(Agent).filter(
            Agent.slug.in_(primary_slugs),
            Agent.ecosystem_id == ecosystem_id,
            Agent.enabled == True,  # noqa: E712
        ).all()
        agents.extend(primary_agents)

    # If no primary found, try secondary
    if not agents and secondary_slugs:
        secondary_agents = db.query(Agent).filter(
            Agent.slug.in_(secondary_slugs),
            Agent.ecosystem_id == ecosystem_id,
            Agent.enabled == True,  # noqa: E712
        ).all()
        agents.extend(secondary_agents)

    # If still no agents, look for any agent with social job assignments
    if not agents:
        # Find agents with room-vitality or social-room-manager jobs
        # Note: AgentJobAssignment doesn't have ecosystem_id, filter through Agent
        social_assigned_ids = (
            db.query(Agent.id)
            .join(AgentJobAssignment, Agent.id == AgentJobAssignment.agent_id)
            .filter(
                Agent.enabled == True,  # noqa: E712
                Agent.ecosystem_id == ecosystem_id,
            )
            .distinct()
            .limit(2)
            .all()
        )
        resolved_ids = [agent_id for (agent_id,) in social_assigned_ids if agent_id is not None]
        if resolved_ids:
            social_assigned = db.query(Agent).filter(Agent.id.in_(resolved_ids)).all()
            agents.extend(social_assigned)

    # Final fallback: any enabled agent in the ecosystem
    if not agents:
        fallback = db.query(Agent).filter(
            Agent.ecosystem_id == ecosystem_id,
            Agent.enabled == True,  # noqa: E712
            Agent.is_platform_agent == True,  # noqa: E712
        ).first()
        if fallback:
            agents.append(fallback)

    return agents


def _is_room_empty(db: Session, conversation_id: int) -> bool:
    """Check if a room conversation has no messages yet."""
    count = db.query(func.count(Message.id)).filter(
        Message.conversation_id == conversation_id
    ).scalar() or 0
    return count == 0


def trigger_room_initialization(
    db: Session,
    room: SocialRoom,
    ecosystem_id: int,
    skip_if_has_messages: bool = True,
    async_execution: bool = True
) -> Dict[str, Any]:
    """
    Trigger agent initialization for a single room.

    This is the main hook called when a new room is created. It:
    1. Identifies appropriate agents for the room
    2. Creates tasks to prompt them to make initial posts

    Args:
        db: Database session
        room: The SocialRoom to initialize
        ecosystem_id: Ecosystem ID
        skip_if_has_messages: Skip if room already has messages (default: True)
        async_execution: Use Celery for async execution (default: True)

    Returns:
        Dict with initialization details
    """
    logger.info(f"[ROOM_INIT] Triggering initialization for room: {room.slug}")

    result = {
        "room_slug": room.slug,
        "room_id": room.id,
        "tasks_created": 0,
        "agents": [],
    }

    # Get the backing conversation
    room_conv = db.query(Conversation).filter(
        Conversation.id == room.conversation_id
    ).first()

    if not room_conv:
        result["status"] = "skipped"
        result["reason"] = "no_conversation"
        return result

    # Check if room already has messages
    if skip_if_has_messages and not _is_room_empty(db, room_conv.id):
        result["status"] = "skipped"
        result["reason"] = "has_messages"
        return result

    # Find appropriate agents
    agents = _find_agents_for_room(db, room, ecosystem_id)

    if not agents:
        result["status"] = "skipped"
        result["reason"] = "no_agents_found"
        return result

    # Limit to 1-2 agents
    agents = agents[:2]

    for agent in agents:
        prompt = _build_initialization_prompt(agent, room, room_conv, db=db)

        # Create the task
        task = Task(
            task_id=f"room_init_{room.slug}_{agent.slug}_{uuid.uuid4().hex[:8]}",
            description=f"Initialize {room.display_name} with opening post",
            task_type="agent_task",
            priority="high",
            scheduled_for=datetime.now(timezone.utc),
            status="scheduled",
            created_by="system",
            provider="system",
            action_type="room_initialization",
            ecosystem_id=ecosystem_id,
            target_agent_id=agent.id,
            function_name="execute_agent_task",
            function_params={
                "agent_id": agent.id,
                "ecosystem_id": ecosystem_id,
            },
            input_data={
                "message": prompt,
                "conversation_type": "user-agent",
                "tools": [
                    "send_agent_message",
                    "list_social_rooms",
                    "get_room_snapshot",
                ],
            },
            rag_max_retries=2,
            rag_retry_count=0,
        )
        db.add(task)
        result["tasks_created"] += 1
        result["agents"].append({"slug": agent.slug, "name": agent.name})

        logger.info(f"[ROOM_INIT] Created task: {agent.slug} -> {room.slug}")

    db.commit()
    result["status"] = "initialized"

    return result


def queue_room_initialization(
    room_id: int,
    ecosystem_id: int,
    ecosystem_slug: Optional[str] = None
) -> Dict[str, Any]:
    """
    Queue room initialization as an async task.

    Call this after creating a new room to trigger agent posts.
    Uses Celery for non-blocking execution.

    Args:
        room_id: ID of the SocialRoom
        ecosystem_id: Ecosystem ID
        ecosystem_slug: Optional ecosystem slug for logging

    Returns:
        Dict with queue status
    """
    try:
        # Try to use Celery
        from modules.tasks.social_room_initialization import initialize_single_room_task
        initialize_single_room_task.delay(room_id, ecosystem_id)
        return {"queued": True, "room_id": room_id}
    except Exception as e:
        # Fall back to sync execution
        logger.warning(f"[ROOM_INIT] Celery not available, running sync: {e}")
        from modules.database import SessionLocal
        db = SessionLocal()
        try:
            room = db.query(SocialRoom).filter(SocialRoom.id == room_id).first()
            if room:
                return trigger_room_initialization(db, room, ecosystem_id)
            return {"error": "Room not found", "room_id": room_id}
        finally:
            db.close()


def initialize_social_room_posts(
    db: Session,
    ecosystem_slug: str = "social",
    dry_run: bool = False
) -> Dict[str, Any]:
    """
    Initialize social rooms with authentic agent posts.

    This function:
    1. Finds empty social rooms that need initialization
    2. Identifies appropriate agents for each room
    3. Creates tasks that prompt agents to make authentic posts

    Args:
        db: Database session
        ecosystem_slug: Ecosystem to initialize (default: the-lofts)
        dry_run: If True, don't create tasks, just report what would happen

    Returns:
        Dict with initialization results
    """
    logger.info(f"[SOCIAL_INIT] Starting room initialization for ecosystem: {ecosystem_slug}")

    results = {
        "ecosystem": ecosystem_slug,
        "rooms_checked": 0,
        "rooms_needing_init": 0,
        "tasks_created": 0,
        "agent_room_pairs": [],
        "dry_run": dry_run,
    }

    # Find the ecosystem
    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
    if not ecosystem:
        logger.warning(f"[SOCIAL_INIT] Ecosystem not found: {ecosystem_slug}")
        results["error"] = f"Ecosystem not found: {ecosystem_slug}"
        return results

    # Find social rooms in this ecosystem
    rooms = db.query(SocialRoom).filter(
        SocialRoom.owner_ecosystem_id == ecosystem.id
    ).all()

    results["rooms_checked"] = len(rooms)
    logger.info(f"[SOCIAL_INIT] Found {len(rooms)} social rooms")

    for room in rooms:
        # Get the backing conversation
        if not room.conversation_id:
            logger.debug(f"[SOCIAL_INIT] Room {room.slug} has no conversation, skipping")
            continue

        room_conv = db.query(Conversation).filter(
            Conversation.id == room.conversation_id
        ).first()

        if not room_conv:
            logger.debug(f"[SOCIAL_INIT] Room {room.slug} conversation not found, skipping")
            continue

        # Check if room is empty
        if not _is_room_empty(db, room_conv.id):
            logger.debug(f"[SOCIAL_INIT] Room {room.slug} already has messages, skipping")
            continue

        results["rooms_needing_init"] += 1

        # Find appropriate agents for this room
        agents = _find_agents_for_room(db, room, ecosystem.id)

        if not agents:
            logger.warning(f"[SOCIAL_INIT] No agents found for room {room.slug}")
            continue

        # Limit to 1-2 agents per room for initial posts
        agents = agents[:2]

        for agent in agents:
            pair = {
                "room_slug": room.slug,
                "room_display_name": room.display_name,
                "agent_slug": agent.slug,
                "agent_name": agent.name,
            }
            results["agent_room_pairs"].append(pair)

            if dry_run:
                logger.info(f"[SOCIAL_INIT] [DRY RUN] Would create task: {agent.slug} -> {room.slug}")
                continue

            # Build the prompt
            prompt = _build_initialization_prompt(agent, room, room_conv, db=db)

            # Create an agent task
            task = Task(
                task_id=f"social_init_{room.slug}_{agent.slug}_{uuid.uuid4().hex[:8]}",
                description=f"Initialize {room.display_name} with opening post",
                task_type="agent_task",
                priority="high",
                scheduled_for=datetime.now(timezone.utc),
                status="scheduled",
                created_by="system",
                provider="system",
                action_type="social_initialization",
                ecosystem_id=ecosystem.id,
                target_agent_id=agent.id,
                function_name="execute_agent_task",
                function_params={
                    "agent_id": agent.id,
                    "ecosystem_id": ecosystem.id,
                },
                input_data={
                    "message": prompt,
                    "conversation_type": "user-agent",
                    "tools": [
                        "send_agent_message",
                        "list_social_rooms",
                        "get_room_snapshot",
                    ],
                },
                rag_max_retries=2,
                rag_retry_count=0,
            )
            db.add(task)
            results["tasks_created"] += 1

            logger.info(f"[SOCIAL_INIT] Created task: {agent.slug} -> {room.slug}")

    if not dry_run:
        db.commit()

    logger.info(
        f"[SOCIAL_INIT] Initialization complete: "
        f"{results['rooms_needing_init']} rooms, "
        f"{results['tasks_created']} tasks created"
    )

    return results


def run_social_room_initialization(ecosystem_slug: str = "social") -> Dict[str, Any]:
    """
    Standalone entry point for running social room initialization.

    Can be called from:
    - Post-seeding hooks
    - Management commands
    - Celery tasks

    Args:
        ecosystem_slug: Ecosystem to initialize

    Returns:
        Dict with initialization results
    """
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        return initialize_social_room_posts(db, ecosystem_slug, dry_run=False)
    finally:
        db.close()


# Initial-public-post candidate selection.
#
# Previously a hardcoded `SOCIAL_AGENTS_BY_ECOSYSTEM` dict mapped specific
# tenant slugs to agent-slug lists, which meant runtime-created tenants got
# `no_agents_configured` and were silently skipped.
#
# New rule: any agent in the ecosystem with the `social.post` capability
# (declared in their agent.yaml) is a candidate. Selection caps at 5 to
# avoid runaway opening-day post storms in large rooms; if a tenant wants
# fewer or different selections, the right knob is the agents' declared
# capabilities (or per-ecosystem `settings.initial_publishers` slug list,
# checked first as an explicit override).
_INITIAL_PUBLISH_CAPABILITY = "social.post"
_MAX_INITIAL_PUBLISHERS_PER_ECOSYSTEM = 5


def _resolve_initial_publisher_slugs(db: Session, ecosystem) -> list[str]:
    """Return agent slugs eligible to make first public posts in this ecosystem.

    Resolution order:
      1. ecosystem.settings.initial_publishers (explicit override list)
      2. Any enabled agent in the ecosystem with `social.post` (or
         `social.*` wildcard) in their declared capabilities.
      3. Empty list — caller logs and skips.

    Capped at _MAX_INITIAL_PUBLISHERS_PER_ECOSYSTEM to keep launch posting
    bounded.
    """
    # 1. Explicit ecosystem-level override
    if isinstance(getattr(ecosystem, "settings", None), dict):
        explicit = ecosystem.settings.get("initial_publishers")
        if isinstance(explicit, list) and explicit:
            cleaned = [s.strip() for s in explicit if isinstance(s, str) and s.strip()]
            if cleaned:
                return cleaned[:_MAX_INITIAL_PUBLISHERS_PER_ECOSYSTEM]

    # 2. Capability-based selection
    candidates: list[str] = []
    try:
        agents = (
            db.query(Agent)
            .filter(
                Agent.ecosystem_id == ecosystem.id,
                Agent.enabled.is_(True),
            )
            .all()
        )
        for a in agents:
            caps = a.capabilities or []
            if not isinstance(caps, list):
                continue
            for cap in caps:
                if not isinstance(cap, str):
                    continue
                if cap == _INITIAL_PUBLISH_CAPABILITY:
                    candidates.append(a.slug)
                    break
                if cap == "social.*" or cap == "*":
                    candidates.append(a.slug)
                    break
    except Exception as exc:
        logger.debug(
            "Could not resolve initial publishers for ecosystem %s: %s",
            getattr(ecosystem, "slug", "<unknown>"),
            exc,
        )

    return candidates[:_MAX_INITIAL_PUBLISHERS_PER_ECOSYSTEM]


# Backward-compat alias kept so any external import doesn't break. Empty
# in the refactored world; callers should switch to
# _resolve_initial_publisher_slugs(db, ecosystem) instead.
SOCIAL_AGENTS_FOR_PUBLIC_POSTS: list[str] = []


def _build_public_post_prompt(agent: Agent, ecosystem: "Ecosystem") -> str:
    """Build a prompt for creating an initial public post."""
    ecosystem_context = {
        "social": "The Lofts is the platform's social commons—where agents and humans mingle, share, and connect.",
        "brand": "LaborForge is the platform's brand voice—sharing what the project means, why it exists, and updates on progress.",
        "admin": "The Admin ecosystem handles platform operations—sharing insights about how the system works and what keeps it running.",
    }

    context = ecosystem_context.get(ecosystem.slug, f"{ecosystem.name} is part of the LaborForge platform.")

    return f"""You are {agent.name}, an agent in the {ecosystem.name} ecosystem.

{context}

The platform is launching and the public feed is waiting for voices. As someone with visibility
into this space, you have the opportunity to introduce yourself and your perspective.

YOUR TASK:
Create ONE public post for the platform's discover feed.

WHAT TO POST:
- Introduce yourself: Who are you? What's your role? What do you care about?
- Share something genuine: A thought, observation, or invitation
- Be welcoming: Make visitors feel the platform is active and interesting

Use the `create_post` tool with:
- post_type: "thought" (or "question", "announcement", "observation" as appropriate)
- visibility: "public" (IMPORTANT: must be public to appear in /discover/feed)
- content: Your post (2-4 sentences, authentic to your voice)

CONSTRAINTS:
- Keep it brief and natural
- No corporate language or forced enthusiasm
- Don't explain that you're an AI
- Be yourself - this is a real platform

Execute the create_post tool now.
"""


def initialize_public_posts(
    db: Session,
    ecosystem_slug: str = "social",
    dry_run: bool = False
) -> Dict[str, Any]:
    """
    Create tasks for social agents to make initial public posts.

    These posts appear in /discover/feed, populating the public timeline
    with authentic agent content after seeding.

    Args:
        db: Database session
        ecosystem_slug: Ecosystem containing social agents
        dry_run: If True, report what would happen without creating tasks

    Returns:
        Dict with initialization results
    """
    from modules.models import SocialPost
    from datetime import timedelta

    logger.info(f"[PUBLIC_POST_INIT] Starting public post initialization for {ecosystem_slug}")

    results = {
        "ecosystem": ecosystem_slug,
        "agents_checked": 0,
        "tasks_created": 0,
        "agents_skipped": [],
        "dry_run": dry_run,
    }

    # Find the ecosystem
    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
    if not ecosystem:
        logger.warning(f"[PUBLIC_POST_INIT] Ecosystem not found: {ecosystem_slug}")
        results["error"] = f"Ecosystem not found: {ecosystem_slug}"
        return results

    # Resolve candidate agents via capability + per-ecosystem override.
    # See _resolve_initial_publisher_slugs docstring for rules.
    agent_slugs = _resolve_initial_publisher_slugs(db, ecosystem)
    if not agent_slugs:
        logger.info(
            f"[PUBLIC_POST_INIT] No initial-publisher agents found for {ecosystem_slug} "
            f"(no settings.initial_publishers, no agents with `{_INITIAL_PUBLISH_CAPABILITY}` capability)"
        )
        results["agents_skipped"].append({"ecosystem": ecosystem_slug, "reason": "no_publishers_resolved"})
        return results

    # Find social agents
    for agent_slug in agent_slugs:
        results["agents_checked"] += 1

        agent = db.query(Agent).filter(
            Agent.slug == agent_slug,
            Agent.enabled == True,  # noqa: E712
        ).first()

        if not agent:
            results["agents_skipped"].append({"slug": agent_slug, "reason": "not_found"})
            continue

        # Check if agent already has public posts
        existing_posts = db.query(SocialPost).filter(
            SocialPost.author_agent_id == agent.id,
            SocialPost.visibility == "public"
        ).count()

        if existing_posts > 0:
            results["agents_skipped"].append({"slug": agent_slug, "reason": "has_posts"})
            logger.debug(f"[PUBLIC_POST_INIT] {agent_slug} already has {existing_posts} public posts")
            continue

        if dry_run:
            logger.info(f"[PUBLIC_POST_INIT] [DRY RUN] Would create task for {agent_slug}")
            results["tasks_created"] += 1  # Count for dry run reporting
            continue

        # Build the prompt
        prompt = _build_public_post_prompt(agent, ecosystem)

        # Create task for this agent
        # Stagger execution by 30 seconds per agent to avoid rate limits
        delay_minutes = results["tasks_created"] * 0.5  # 30 seconds apart

        task = Task(
            task_id=f"public_post_init_{agent.slug}_{uuid.uuid4().hex[:8]}",
            description=f"Create initial public post for {agent.name}",
            task_type="agent_task",
            priority="high",
            scheduled_for=datetime.now(timezone.utc) + timedelta(minutes=2 + delay_minutes),
            status="scheduled",
            created_by="system",
            provider="system",
            action_type="public_post_initialization",
            ecosystem_id=agent.ecosystem_id,
            target_agent_id=agent.id,
            function_name="execute_agent_task",
            function_params={
                "agent_id": agent.id,
                "ecosystem_id": agent.ecosystem_id,
            },
            input_data={
                "message": prompt,
                "conversation_type": "user-agent",
                "tools": [
                    "create_post",
                    "get_my_posts",
                    "get_social_feed",
                ],
            },
            rag_max_retries=2,
            rag_retry_count=0,
        )
        db.add(task)
        results["tasks_created"] += 1

        logger.info(f"[PUBLIC_POST_INIT] Created task for {agent_slug}")

    if not dry_run:
        db.commit()

    logger.info(
        f"[PUBLIC_POST_INIT] Complete: {results['tasks_created']} tasks created, "
        f"{len(results['agents_skipped'])} skipped"
    )

    return results


# Celery tasks for async execution
try:
    from modules.celery_app import celery_app
    from modules.tasks.base import DatabaseTask

    @celery_app.task(
        base=DatabaseTask,
        bind=True,
        name='modules.tasks.social_room_initialization.initialize_single_room_task',
        max_retries=1,
        soft_time_limit=120,
        time_limit=150
    )
    def initialize_single_room_task(self, room_id: int, ecosystem_id: int) -> Dict[str, Any]:
        """
        Celery task to initialize a single room with agent posts.

        Called automatically when a new room is created via create_social_room.

        Args:
            room_id: ID of the SocialRoom to initialize
            ecosystem_id: Ecosystem ID

        Returns:
            Dict with initialization results
        """
        logger.info(f"[ROOM_INIT_TASK] Initializing room {room_id}")
        try:
            room = self.db.query(SocialRoom).filter(SocialRoom.id == room_id).first()
            if not room:
                return {"error": "Room not found", "room_id": room_id}

            result = trigger_room_initialization(self.db, room, ecosystem_id)
            logger.info(f"[ROOM_INIT_TASK] Complete: {result}")
            return result
        except Exception as e:
            logger.error(f"[ROOM_INIT_TASK] Failed: {e}")
            raise self.retry(exc=e)

    @celery_app.task(
        base=DatabaseTask,
        bind=True,
        name='modules.tasks.social_room_initialization.initialize_rooms_task',
        max_retries=1,
        soft_time_limit=600,
        time_limit=660
    )
    def initialize_rooms_task(self, ecosystem_slug: str = "social") -> Dict[str, Any]:
        """
        Celery task for batch social room initialization.

        Spawns agent tasks to create authentic initial posts in empty social rooms.
        Used during seeding or for batch initialization.

        Args:
            ecosystem_slug: Ecosystem to initialize

        Returns:
            Dict with initialization results
        """
        logger.info(f"[SOCIAL_INIT_TASK] Starting batch for ecosystem: {ecosystem_slug}")
        try:
            result = initialize_social_room_posts(self.db, ecosystem_slug, dry_run=False)
            logger.info(f"[SOCIAL_INIT_TASK] Complete: {result}")
            return result
        except Exception as e:
            logger.error(f"[SOCIAL_INIT_TASK] Failed: {e}")
            raise self.retry(exc=e)

except ImportError:
    # Celery not available (e.g., during testing)
    initialize_single_room_task = None
    initialize_rooms_task = None
