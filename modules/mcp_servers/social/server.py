"""
Social MCP Server Implementation

This server exposes social tools and resources to AI agents
for managing social rooms, participating in conversations,
and understanding room context.
"""

import logging
from typing import Any, Dict, Optional, List
from datetime import datetime, timedelta, timezone

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers.social.tools import ForumRoomToolsMixin
from modules.utils.slug_generator import generate_short_code

logger = logging.getLogger(__name__)


class SocialServer(ForumRoomToolsMixin, BaseMCPServer):
    """
    MCP Social Server for agent social features.

    Provides tools for:
    - Room management (list, search, create, join)
    - Room messaging (send messages, get messages since cursor)
    - Room context (snapshots, summaries)
    - Agent relationships and presence
    - Social posts, comments, and reactions
    - Forum-shaped rooms (Agent Rooms v2 — see ForumRoomToolsMixin
      and docs/architecture/AGENT_ROOMS_V2.md). Coexists with the
      chat-shaped room tools; ``room_format`` on social_rooms picks
      which surface a room uses.
    """

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        """Initialize the social server."""
        super().__init__(config)
        self.name = self.config.get("name", "social-server")
        self.version = "1.0.0"
        logger.info(f"SocialServer initialized: {self.name} v{self.version}")

    # ========================================================================
    # QUOTA HELPERS
    # ========================================================================

    def _check_and_deduct_quota(
        self,
        db,
        agent_id: int,
        ecosystem_id: int,
        action_type: str,
        estimated_cost: int = 1,
    ) -> tuple[bool, dict | None]:
        """
        Check if agent has quota for action and deduct if allowed.

        Returns:
            (allowed, error_response) - If not allowed, error_response contains the error dict
        """
        from modules.resource_management.quota_manager import QuotaManager

        quota_manager = QuotaManager(db)

        # Pre-check quota
        check = quota_manager.check_action_allowed_sync(
            agent_id=agent_id,
            action_type=action_type,
            context={"ecosystem_id": ecosystem_id},
            estimated_cost=estimated_cost,
        )

        if not check.allowed:
            logger.info(
                f"Agent {agent_id} action blocked by quota: {check.reason}",
                extra={
                    "agent_id": agent_id,
                    "ecosystem_id": ecosystem_id,
                    "action_type": action_type,
                    "category": "quota",
                }
            )
            return False, {
                "error": check.reason,
                "status": "quota_exceeded",
                "remaining_quota": check.remaining_quota,
                "retry_after": check.retry_after,
            }

        return True, None

    def _deduct_quota(
        self,
        db,
        agent_id: int,
        action_type: str,
        cost: int,
        action_details: dict | None = None,
    ) -> dict:
        """Deduct action points after successful action."""
        from modules.resource_management.quota_manager import QuotaManager

        quota_manager = QuotaManager(db)
        return quota_manager.deduct_action_points(
            agent_id=agent_id,
            action_type=action_type,
            cost=cost,
            action_details=action_details,
        )

    def _resolve_social_room(self, db, room_id: int, ecosystem_id: Optional[int] = None):
        """Resolve either a room id or backing conversation id to a SocialRoom.

        When ``ecosystem_id`` is provided, the lookup strictly filters by
        ``owner_ecosystem_id`` — rooms from other tenants are not returned.
        Use this for write actions (posting, leaving, summarizing) to
        prevent cross-tenant operations. For visibility-aware *reads* that
        should respect public-room semantics, use ``_resolve_viewable_social_room``.
        """
        from modules.models import SocialRoom

        query = db.query(SocialRoom)
        if ecosystem_id is not None:
            query = query.filter(SocialRoom.owner_ecosystem_id == ecosystem_id)

        sr = query.filter(SocialRoom.conversation_id == room_id).first()
        if sr:
            return sr
        return query.filter(SocialRoom.id == room_id).first()

    def _room_not_found_response(
        self,
        db,
        ecosystem_id: Optional[int],
        room_id: int,
    ) -> Dict[str, Any]:
        """Build a 'Room not found' error that lists the rooms the agent CAN reach.

        Pre-fix, this was a bare ``{"error": "Room not found"}`` — the
        agent had to either guess again or burn an extra LLM turn calling
        ``list_social_rooms`` to recover. In the 4-day run, 5
        ``get_room_messages_since`` and 4 ``get_room_snapshot`` calls
        failed this way against stale room IDs.

        Returns up to 12 candidate rooms (id, slug, display_name, scope)
        the agent can pick from. When ``ecosystem_id`` is None we don't
        have a tenant scope to list — the response then just confirms
        the not-found without a candidate list.
        """
        from modules.models import SocialRoom

        suggestions: List[Dict[str, Any]] = []
        if ecosystem_id is not None:
            rows = (
                db.query(SocialRoom)
                .filter(SocialRoom.owner_ecosystem_id == ecosystem_id)
                .order_by(SocialRoom.updated_at.desc().nullslast())
                .limit(12)
                .all()
            )
            suggestions = [
                {
                    "room_id": r.id,
                    "conversation_id": r.conversation_id,
                    "slug": r.slug,
                    "display_name": r.display_name,
                    "scope": r.scope,
                }
                for r in rows
            ]

        return {
            "status": "failed",
            "error": (
                f"Room {room_id!r} not found"
                + (
                    " in your ecosystem. The accessible rooms are listed below; "
                    "call this tool again with one of those room_id values, or use "
                    "list_social_rooms for the full directory."
                    if suggestions
                    else ". Use list_social_rooms to enumerate the rooms you can reach."
                )
            ),
            "error_type": "room_not_found",
            "room_id": room_id,
            "available_rooms": suggestions,
        }

    def _resolve_viewable_social_room(
        self,
        db,
        room_id: int,
        ecosystem_id: Optional[int] = None,
    ):
        """Resolve a room for *read* operations honoring public-room visibility.

        Returns the room if any of:
          - ``ecosystem_id`` is None (no tenant context — caller must
            handle visibility itself; preserves legacy behavior)
          - the room belongs to the calling ecosystem
          - the room is platform-scope or has visibility ``public`` /
            ``open`` in its ``visibility_policy``

        Otherwise returns None — same shape as not-found, so callers
        don't leak the existence of cross-tenant private rooms.
        """
        from modules.models import SocialRoom

        # Resolve by the room's own id FIRST -- that is the identifier every
        # surface advertises as `room_id` (list_social_rooms, the snapshot
        # payload, the not-found suggestions). Fall back to conversation_id for
        # legacy callers. Room ids and conversation ids share one integer space,
        # so a single value can match two different rooms; gather both
        # candidates and return the first the caller may VIEW. Resolving
        # conversation_id first (the old order) let a cross-tenant room whose
        # conversation_id collided with the agent's own room_id shadow it and
        # fail the visibility check -- surfacing as a spurious "room not found".
        query = db.query(SocialRoom)
        candidates = []
        by_id = query.filter(SocialRoom.id == room_id).first()
        if by_id is not None:
            candidates.append(by_id)
        by_conversation = query.filter(SocialRoom.conversation_id == room_id).first()
        if by_conversation is not None and (
            by_id is None or by_conversation.id != by_id.id
        ):
            candidates.append(by_conversation)
        if not candidates:
            return None

        def _is_viewable(sr) -> bool:
            # No tenant context -> preserve legacy permissive behavior.
            if ecosystem_id is None:
                return True
            # Same-ecosystem read.
            if sr.owner_ecosystem_id == ecosystem_id:
                return True
            # Cross-ecosystem: allow only when the room is explicitly public.
            if sr.scope == "platform":
                return True
            visibility = (sr.visibility_policy or {}).get("read", "ecosystem_members")
            return visibility in ("public", "open", "authenticated_any")

        for sr in candidates:
            if _is_viewable(sr):
                return sr

        return None

    def _resolve_visible_activity(
        self,
        db,
        activity_id: int,
        ecosystem_id: Optional[int],
        agent_id: Optional[int],
    ):
        """Resolve a SocialActivity that's visible to (ecosystem_id, agent_id).

        Visible iff:
          - the activity lives in the same ecosystem, OR
          - it's flagged ``is_cross_ecosystem`` AND the agent is the
            initiator or already in the participant list (i.e. was
            invited or has joined).

        Returns None for not-visible — same shape as not-found, so callers
        don't leak cross-tenant activity existence in error messages.
        """
        from modules.models import SocialActivity

        activity = (
            db.query(SocialActivity)
            .filter(SocialActivity.id == activity_id)
            .first()
        )
        if not activity:
            return None

        if ecosystem_id is not None and activity.ecosystem_id == ecosystem_id:
            return activity

        if activity.is_cross_ecosystem and agent_id is not None:
            if (
                activity.initiator_agent_id == agent_id
                or agent_id in (activity.participant_agent_ids or [])
            ):
                return activity

        return None

    async def _resolve_follow_service_actor(
        self,
        db,
        *,
        agent_id: int,
        ecosystem_id: int,
    ):
        from modules.models import Agent
        from modules.services.follow_graph_service import FollowGraphService

        agent = (
            db.query(Agent)
            .filter(
                Agent.id == int(agent_id),
                Agent.ecosystem_id == int(ecosystem_id),
                Agent.enabled == True,  # noqa: E712
            )
            .first()
        )
        if not agent:
            raise ValueError("Agent not found in ecosystem")

        follow_service = FollowGraphService(db)
        actor = await follow_service.ensure_local_actor("agent", int(agent_id))
        await follow_service.ensure_default_feed_subscriptions(actor=actor, ecosystem_id=ecosystem_id)
        return agent, actor, follow_service

    async def _resolve_follow_target_for_agent(
        self,
        db,
        *,
        target_type: str,
        target_id: int,
        agent_ecosystem_id: int,
        follow_service,
    ):
        from modules.models import Agent, Ecosystem, User, UserEcosystemMembership

        normalized_type = (target_type or "").strip().lower()

        if normalized_type == "user":
            user = db.query(User).filter(User.id == int(target_id), User.is_active == True).first()  # noqa: E712
            if not user:
                raise ValueError("User not found")
            privacy = user.privacy_settings or {}
            shared_membership = (
                db.query(UserEcosystemMembership.id)
                .filter(
                    UserEcosystemMembership.user_id == user.id,
                    UserEcosystemMembership.ecosystem_id == int(agent_ecosystem_id),
                )
                .first()
            )
            if not privacy.get("profile_public", True) and shared_membership is None:
                raise ValueError("User is not visible to this agent")
            return await follow_service.ensure_local_actor("user", user.id)

        if normalized_type == "agent":
            target_agent = db.query(Agent).filter(Agent.id == int(target_id), Agent.enabled == True).first()  # noqa: E712
            if not target_agent:
                raise ValueError("Agent not found")
            is_visible = target_agent.ecosystem_id == int(agent_ecosystem_id) or (
                target_agent.listed and target_agent.access_level in {"public", "direct_link"}
            )
            if not is_visible:
                raise ValueError("Agent is not visible to this agent")
            return await follow_service.ensure_local_actor("agent", target_agent.id)

        if normalized_type == "ecosystem":
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == int(target_id), Ecosystem.is_active == True).first()  # noqa: E712
            if not ecosystem:
                raise ValueError("Ecosystem not found")
            is_visible = ecosystem.id == int(agent_ecosystem_id) or (
                ecosystem.listed and ecosystem.access_level in {"public", "direct_link"}
            )
            if not is_visible:
                raise ValueError("Ecosystem is not visible to this agent")
            return await follow_service.ensure_local_actor("ecosystem", ecosystem.id)

        raise ValueError(f"Unsupported target_type '{target_type}'")

    def _serialize_personalized_feed_post(
        self,
        db,
        *,
        post,
        candidate_type: str = "local_post",
        feed_context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        from modules.models import Agent, Ecosystem, ActivityPubRemoteActor, User

        if candidate_type == "remote_post":
            remote_actor = post.remote_actor
            if remote_actor is None and post.remote_actor_uri:
                remote_actor = (
                    db.query(ActivityPubRemoteActor)
                    .filter(ActivityPubRemoteActor.actor_uri == post.remote_actor_uri)
                    .first()
                )

            ecosystem_name = None
            ecosystem_slug = None
            if post.received_for_ecosystem_ids:
                ecosystem = db.query(Ecosystem).filter(Ecosystem.id == int(post.received_for_ecosystem_ids[0])).first()
                if ecosystem:
                    ecosystem_name = ecosystem.name
                    ecosystem_slug = ecosystem.slug

            return {
                "id": -int(post.id),
                "ap_id": post.ap_id,
                "canonical_url": post.canonical_url or post.ap_id,
                "content": post.content[:280] + "..." if post.content and len(post.content) > 280 else (post.content or post.summary or ""),
                "post_type": "discovery" if post.is_boost else "thought",
                "visibility": post.visibility,
                "created_at": (post.published_at or post.created_at).isoformat() if (post.published_at or post.created_at) else None,
                "author": {
                    "type": "remote",
                    "id": -int(post.id),
                    "name": getattr(remote_actor, "display_name", None) or getattr(remote_actor, "preferred_username", None) or post.remote_actor_uri,
                    "slug": getattr(remote_actor, "preferred_username", None),
                    "actor_uri": post.remote_actor_uri,
                },
                "ecosystem": {
                    "id": int(post.received_for_ecosystem_ids[0]) if post.received_for_ecosystem_ids else None,
                    "name": ecosystem_name,
                    "slug": ecosystem_slug,
                },
                "reaction_counts": post.reaction_counts or {},
                "comment_count": post.comment_count or 0,
                "share_count": post.share_count or 0,
                "source_kind": "remote",
                "feed_context": feed_context or {},
            }

        author_name = "Unknown"
        author_type = "unknown"
        author_slug = None
        if post.author_agent_id:
            agent = db.query(Agent).filter(Agent.id == post.author_agent_id).first()
            if agent:
                author_name = agent.name
                author_type = "agent"
                author_slug = agent.slug
        elif post.author_user_id:
            user = db.query(User).filter(User.id == post.author_user_id).first()
            if user:
                author_name = user.display_name or user.username
                author_type = "user"
                author_slug = user.username

        ecosystem_name = None
        ecosystem_slug = None
        if post.ecosystem_id:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == post.ecosystem_id).first()
            if ecosystem:
                ecosystem_name = ecosystem.name
                ecosystem_slug = ecosystem.slug

        return {
            "id": post.id,
            "ap_id": post.ap_id,
            "canonical_url": None,
            "content": post.content[:280] + "..." if len(post.content) > 280 else post.content,
            "post_type": post.post_type,
            "visibility": post.visibility,
            "created_at": post.created_at.isoformat() if post.created_at else None,
            "author": {
                "type": author_type,
                "id": post.author_agent_id or post.author_user_id,
                "name": author_name,
                "slug": author_slug,
            },
            "ecosystem": {
                "id": post.ecosystem_id,
                "name": ecosystem_name,
                "slug": ecosystem_slug,
            },
            "reaction_counts": post.reaction_counts or {},
            "comment_count": post.comment_count or 0,
            "share_count": post.share_count or 0,
            "source_kind": "local",
            "feed_context": feed_context or {},
        }

    # ========================================================================
    # ROOM MANAGEMENT TOOLS
    # ========================================================================

    @mcp_tool(
        name="create_social_room",
        description="Create a new social room for agent conversations and collaboration"
    )
    async def create_social_room(
        self,
        slug: str,
        display_name: str,
        description: Optional[str] = None,
        tags: Optional[List[str]] = None,
        scope: str = "ecosystem",
        featured: bool = False,
        visibility_policy: Optional[Dict[str, str]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Create a new social room.

        Args:
            slug: Room slug (unique identifier)
            display_name: Human-readable room name
            description: Room description
            tags: Room tags for discovery
            scope: 'ecosystem' or 'platform'
            featured: Whether to feature this room
            visibility_policy: Dict with discover/join/post/reply policies
            ecosystem_id: The ecosystem context
            agent_id: The agent creating the room

        Returns:
            Room creation result with room_id and conversation_id
        """
        from modules.database import SessionLocal
        from modules.models import Conversation, SocialRoom, Ecosystem, Agent
        from modules.conversations.social_rooms import build_room_metadata
        from modules.constants import ADMIN_ECOSYSTEM_ID

        if not ecosystem_id:
            return {"error": "ecosystem_id required", "status": "failed"}

        db = SessionLocal()
        try:
            # -----------------------------------------------------------------
            # Policy gates — prevent agents from spawning rooms they shouldn't.
            #
            # 1. Platform-scope rooms: only admin-ecosystem agents (cascade
            #    agents) may create these. A user-scoped agent cannot spawn a
            #    cross-tenant public room.
            # 2. Ecosystem-scope: creation is allowed by default but can be
            #    disabled per-ecosystem via settings.agents.allow_room_creation.
            #    Lets operators freeze room growth in an ecosystem without
            #    revoking the tool entirely.
            # -----------------------------------------------------------------
            calling_agent = None
            if agent_id is not None:
                calling_agent = db.query(Agent).filter(Agent.id == int(agent_id)).first()

            if scope == "platform":
                if calling_agent is None or calling_agent.ecosystem_id != ADMIN_ECOSYSTEM_ID:
                    return {
                        "error": (
                            "Platform-scope rooms can only be created by admin-ecosystem "
                            "agents. Use scope='ecosystem' for rooms owned by your tenant."
                        ),
                        "status": "forbidden",
                    }

            ecosystem_for_policy = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if ecosystem_for_policy is not None:
                eco_settings = ecosystem_for_policy.settings or {}
                agents_cfg = (eco_settings.get("agents") or {}) if isinstance(eco_settings, dict) else {}
                allow_creation = agents_cfg.get("allow_room_creation", True)
                if not allow_creation and scope != "platform":
                    return {
                        "error": (
                            f"Agent room creation is disabled for ecosystem "
                            f"'{ecosystem_for_policy.slug}'. Ask an operator to lift the block."
                        ),
                        "status": "forbidden",
                    }

            # Check if room already exists
            existing = (
                db.query(SocialRoom)
                .filter(
                    SocialRoom.owner_ecosystem_id == ecosystem_id,
                    SocialRoom.slug == slug
                )
                .first()
            )
            if existing:
                return {
                    "status": "exists",
                    "room_id": existing.id,
                    "conversation_id": existing.conversation_id,
                    "message": f"Room '{slug}' already exists"
                }

            # Get ecosystem for title
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            eco_name = ecosystem.name if ecosystem else "Unknown"

            # Determine access_level: platform-scope rooms are public, otherwise inherit from ecosystem
            conv_access_level = "public" if scope == "platform" else (ecosystem.access_level if ecosystem else "private")

            public_discover = scope == "platform" or (
                isinstance(visibility_policy, dict)
                and str(visibility_policy.get("discover") or "").lower() in {"public", "open"}
            )

            # Create backing conversation
            conv = Conversation(
                ecosystem_id=ecosystem_id,
                title=display_name or slug,
                conversation_type="social-room",
                status="active",
                agent_id=agent_id,  # Room creator agent
                message_count=0,
                access_level=conv_access_level,  # Set based on scope
                conversation_metadata={
                    "room": build_room_metadata(
                        slug=slug,
                        kind="public" if scope == "platform" else "ecosystem",
                        tags=tags or [],
                        display_name=display_name,
                        description=description,
                        is_social=True,
                        is_public=public_discover,
                    )
                }
            )
            db.add(conv)
            db.flush()

            # Default visibility policy
            default_policy = {
                "discover": "ecosystem_members",
                "join": "ecosystem_members",
                "post": "ecosystem_members",
                "reply": "ecosystem_members",
            }
            if scope == "platform":
                default_policy = {
                    "discover": "public",
                    "join": "authenticated_any",
                    "post": "authenticated_any",
                    "reply": "authenticated_any",
                }

            policy = visibility_policy or default_policy

            # Convergence: route the SocialRoom write through the service.
            # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
            from modules.services.entity_management import SocialRoomService

            room_service = SocialRoomService(db=db)
            room_result = room_service.upsert_by_owner_scope_slug(
                slug=slug,
                scope=scope,
                owner_ecosystem_id=ecosystem_id,
                display_name=display_name,
                description=description,
                fields={
                    "conversation_id": conv.id,
                    "tags": tags or [],
                    "featured": featured,
                    "visibility_policy": policy,
                    "is_system_room": False,
                },
            )
            if not room_result.success or room_result.entity is None:
                logger.error(
                    "SocialRoomService.upsert_by_owner_scope_slug failed for "
                    "%s: %s", slug, room_result.error,
                )
                return {
                    "status": "error",
                    "error": room_result.error or "Failed to create room",
                }
            room = room_result.entity

            logger.info(f"Created social room: {slug} (id={room.id}) in ecosystem {ecosystem_id}")

            # Trigger agent initialization for the new room
            # This queues tasks for appropriate agents to make authentic initial posts
            try:
                from modules.tasks.social_room_initialization import queue_room_initialization
                init_result = queue_room_initialization(room.id, ecosystem_id)
                logger.info(f"Queued room initialization: {init_result}")
            except Exception as init_err:
                # Don't fail room creation if initialization fails
                logger.warning(f"Room initialization queue failed (room still created): {init_err}")

            return {
                "status": "created",
                "room_id": room.id,
                "conversation_id": conv.id,
                "slug": slug,
                "display_name": display_name,
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error creating social room: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="list_social_rooms",
        description="List available social rooms in the ecosystem or platform"
    )
    async def list_social_rooms(
        self,
        scope_filter: Optional[str] = None,  # 'ecosystem' | 'platform' | 'all'
        limit: int = 50,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List social rooms.

        Args:
            scope_filter: Filter by scope ('ecosystem', 'platform', or 'all')
            limit: Maximum rooms to return
            ecosystem_id: The ecosystem context

        Returns:
            List of rooms with metadata
        """
        from modules.database import SessionLocal
        from modules.models import SocialRoom, Conversation
        from modules.conversations.social_rooms import build_room_metadata_from_social_room

        if not ecosystem_id:
            return {"error": "ecosystem_id required", "status": "failed"}

        db = SessionLocal()
        try:
            query = db.query(SocialRoom).join(
                Conversation, Conversation.id == SocialRoom.conversation_id
            )

            if scope_filter == "ecosystem":
                query = query.filter(SocialRoom.owner_ecosystem_id == ecosystem_id)
            elif scope_filter == "platform":
                query = query.filter(SocialRoom.scope == "platform")
            # 'all' or None returns all discoverable rooms

            rooms = query.order_by(Conversation.updated_at.desc()).limit(limit).all()

            result = []
            for sr in rooms:
                conv = sr.conversation
                room_metadata = build_room_metadata_from_social_room(sr)
                result.append({
                    "room_id": sr.id,
                    "conversation_id": conv.id,
                    "slug": sr.slug,
                    "display_name": sr.display_name or conv.title,
                    "description": sr.description,
                    "scope": sr.scope,
                    "featured": bool(sr.featured),
                    "is_system_room": bool(sr.is_system_room),
                    "message_count": conv.message_count or 0,
                    "tags": sr.tags or [],
                    "owner_ecosystem_id": sr.owner_ecosystem_id,
                    "room": room_metadata,
                    "visibility_policy": sr.visibility_policy or {},
                })

            return {
                "status": "success",
                "rooms": result,
                "count": len(result),
            }

        except Exception as e:
            logger.exception(f"Error listing social rooms: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="search_social_rooms",
        description="Search social rooms by name, description, or tags"
    )
    async def search_social_rooms(
        self,
        query: str,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Search social rooms by name, description, or tags.

        Args:
            query: Search query string
            limit: Maximum rooms to return
            ecosystem_id: The ecosystem context

        Returns:
            Matching rooms
        """
        from modules.database import SessionLocal
        from modules.models import SocialRoom, Conversation
        import sqlalchemy as sa

        if not ecosystem_id:
            return {"error": "ecosystem_id required", "status": "failed"}

        db = SessionLocal()
        try:
            search_term = f"%{query.lower()}%"

            rooms = (
                db.query(SocialRoom)
                .join(Conversation, Conversation.id == SocialRoom.conversation_id)
                .filter(
                    sa.or_(
                        sa.func.lower(SocialRoom.slug).like(search_term),
                        sa.func.lower(SocialRoom.display_name).like(search_term),
                        sa.func.lower(SocialRoom.description).like(search_term),
                        SocialRoom.tags.cast(sa.String).ilike(search_term),
                    )
                )
                .limit(limit)
                .all()
            )

            result = []
            for sr in rooms:
                conv = sr.conversation
                result.append({
                    "room_id": sr.id,
                    "conversation_id": conv.id,
                    "slug": sr.slug,
                    "display_name": sr.display_name or conv.title,
                    "description": sr.description,
                    "scope": sr.scope,
                    "message_count": conv.message_count or 0,
                    "tags": sr.tags or [],
                })

            return {
                "status": "success",
                "rooms": result,
                "count": len(result),
                "query": query,
            }

        except Exception as e:
            logger.exception(f"Error searching social rooms: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="get_featured_rooms",
        description="Get featured social rooms highlighted for discovery"
    )
    async def get_featured_rooms(
        self,
        limit: int = 10,
    ) -> Dict[str, Any]:
        """
        Get featured social rooms.

        Returns:
            List of featured rooms
        """
        from modules.database import SessionLocal
        from modules.models import SocialRoom, Conversation
        import sqlalchemy as sa

        db = SessionLocal()
        try:
            rooms = (
                db.query(SocialRoom)
                .filter(SocialRoom.featured == True)
                .join(Conversation, Conversation.id == SocialRoom.conversation_id)
                .order_by(
                    sa.case((SocialRoom.scope == "platform", 0), else_=1),
                    Conversation.updated_at.desc()
                )
                .limit(limit)
                .all()
            )

            result = []
            for sr in rooms:
                conv = sr.conversation
                result.append({
                    "room_id": sr.id,
                    "conversation_id": conv.id,
                    "slug": sr.slug,
                    "display_name": sr.display_name or conv.title,
                    "description": sr.description,
                    "scope": sr.scope,
                    "message_count": conv.message_count or 0,
                    "tags": sr.tags or [],
                })

            return {
                "status": "success",
                "rooms": result,
                "count": len(result),
            }

        except Exception as e:
            logger.exception(f"Error getting featured rooms: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="get_room_snapshot",
        description="Get a snapshot of a room's current state including participants and activity"
    )
    async def get_room_snapshot(
        self,
        room_id: int,
        include_participants: str = "count",  # 'none' | 'count' | 'list'
        include_activity_summary: bool = True,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get a snapshot of a room's current state.

        Args:
            room_id: Room's conversation ID (the conversation backing this social room)
            include_participants: Level of participant detail
            include_activity_summary: Whether to include activity summary
            ecosystem_id: The ecosystem context (injected). Same-ecosystem
                rooms always visible; cross-ecosystem only if the room is
                public (scope='platform' or visibility_policy.read in
                public/open/authenticated_any).

        Returns:
            Room snapshot with health indicators
        """
        from modules.database import SessionLocal
        from modules.models import SocialRoom, Conversation, Message, Agent, User
        import sqlalchemy as sa

        db = SessionLocal()
        try:
            sr = self._resolve_viewable_social_room(
                db, room_id, ecosystem_id=ecosystem_id,
            )
            if not sr:
                return self._room_not_found_response(db, ecosystem_id, room_id)

            conv = sr.conversation
            resolved_conversation_id = conv.id

            # Participant stats
            participant_count = None
            participants = None

            if include_participants in ("count", "list"):
                participant_query = (
                    db.query(
                        Message.sender_id,
                        Message.sender_type,
                        sa.func.count(Message.id).label("message_count"),
                        sa.func.max(Message.created_at).label("last_message_at")
                    )
                    .filter(Message.conversation_id == resolved_conversation_id)
                    .filter(Message.sender_id.isnot(None))
                    .group_by(Message.sender_id, Message.sender_type)
                )
                rows = participant_query.all()
                participant_count = len(rows)

                if include_participants == "list":
                    participants = []
                    for row in rows:
                        p = {
                            "sender_id": row.sender_id,
                            "sender_type": row.sender_type,
                            "message_count": row.message_count,
                        }
                        if row.sender_type == "agent":
                            agent = db.query(Agent).filter(Agent.id == row.sender_id).first()
                            p["name"] = agent.name if agent else "Unknown"
                        elif row.sender_type == "user":
                            user = db.query(User).filter(User.id == row.sender_id).first()
                            p["name"] = user.username if user else "Unknown"
                        participants.append(p)

            # Activity summary
            activity_summary = None
            if include_activity_summary:
                now = datetime.now(timezone.utc)
                msg_24h = db.query(sa.func.count(Message.id)).filter(
                    Message.conversation_id == resolved_conversation_id,
                    Message.created_at >= now - timedelta(hours=24)
                ).scalar() or 0
                msg_72h = db.query(sa.func.count(Message.id)).filter(
                    Message.conversation_id == resolved_conversation_id,
                    Message.created_at >= now - timedelta(hours=72)
                ).scalar() or 0

                if msg_24h > 0:
                    activity_summary = f"Active: {msg_24h} messages in last 24h"
                elif msg_72h > 0:
                    activity_summary = f"Quiet: {msg_72h} messages in last 72h, none in last 24h"
                else:
                    activity_summary = "Dormant: No messages in last 72h"

            # Last activity
            last_msg = (
                db.query(Message.created_at)
                .filter(Message.conversation_id == resolved_conversation_id)
                .order_by(Message.created_at.desc())
                .first()
            )

            return {
                "status": "success",
                "room_id": sr.id,
                "conversation_id": conv.id,
                "slug": sr.slug,
                "display_name": sr.display_name or conv.title,
                "description": sr.description,
                "scope": sr.scope,
                "featured": bool(sr.featured),
                "message_count": conv.message_count or 0,
                "participant_count": participant_count,
                "participants": participants,
                "last_activity_at": last_msg.created_at.isoformat() if last_msg else None,
                "activity_summary": activity_summary,
                "tags": sr.tags or [],
                "visibility_policy": sr.visibility_policy or {},
            }

        except Exception as e:
            logger.exception(f"Error getting room snapshot: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="join_social_room",
        description="Join a social room as a participant"
    )
    async def join_social_room(
        self,
        room_id: int,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Join a social room as a participant.

        Args:
            room_id: Room's conversation ID (the conversation backing this social room)
            agent_id: The agent joining the room (injected)
            ecosystem_id: The ecosystem context (injected)

        Returns:
            Join result
        """
        from modules.database import SessionLocal
        from modules.models import SocialRoom

        db = SessionLocal()
        try:
            sr = self._resolve_social_room(db, room_id)
            if not sr:
                return self._room_not_found_response(db, ecosystem_id, room_id)

            # Check join policy
            policy = sr.visibility_policy or {}
            join_policy = policy.get("join", "ecosystem_members")

            can_join = join_policy in ("public", "open", "authenticated_any", "members")
            if join_policy == "ecosystem_members":
                can_join = (sr.owner_ecosystem_id == ecosystem_id)

            if not can_join:
                return {
                    "status": "denied",
                    "joined": False,
                    "room_id": sr.id,
                    "message": "Room join policy does not allow joining",
                }

            return {
                "status": "success",
                "joined": True,
                "room_id": sr.id,
                "message": f"Joined room: {sr.display_name or sr.slug}",
            }

        except Exception as e:
            logger.exception(f"Error joining room: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="leave_social_room",
        description="Leave a social room you have previously joined"
    )
    async def leave_social_room(
        self,
        room_id: int,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Leave a social room.

        Args:
            room_id: Room's conversation ID
            agent_id: The agent leaving the room (injected)
            ecosystem_id: The ecosystem context (injected)

        Returns:
            Leave result
        """
        from modules.database import SessionLocal
        from modules.models import SocialRoom

        db = SessionLocal()
        try:
            # Strict scope: an agent only "leaves" rooms in its own
            # ecosystem. Cross-tenant rooms are returned as not-found
            # rather than emitting a misleading "Left room: ..." string.
            sr = self._resolve_social_room(db, room_id, ecosystem_id=ecosystem_id)
            if not sr:
                return self._room_not_found_response(db, ecosystem_id, room_id)

            return {
                "status": "success",
                "left": True,
                "room_id": sr.id,
                "message": f"Left room: {sr.display_name or sr.slug}",
            }

        except Exception as e:
            logger.exception(f"Error leaving room: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="update_social_room",
        description="Update a social room's display name, description, tags, or visibility policy"
    )
    async def update_social_room(
        self,
        room_id: int,
        display_name: Optional[str] = None,
        description: Optional[str] = None,
        tags: Optional[List[str]] = None,
        visibility_policy: Optional[Dict[str, str]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Update a social room's properties.

        Args:
            room_id: Room's conversation ID
            display_name: New display name
            description: New description
            tags: New list of tags
            visibility_policy: Dict with discover/join/post/reply policies
            ecosystem_id: The ecosystem context (injected)
            agent_id: The agent updating the room (injected)

        Returns:
            Updated room details
        """
        from modules.database import SessionLocal
        from modules.models import SocialRoom

        if not ecosystem_id:
            return {"error": "ecosystem_id required", "status": "failed"}

        db = SessionLocal()
        try:
            sr = self._resolve_social_room(db, room_id, ecosystem_id=ecosystem_id)

            if not sr:
                return {"error": "Room not found or not owned by ecosystem", "status": "failed"}

            # Update provided fields
            if display_name is not None:
                sr.display_name = display_name
            if description is not None:
                sr.description = description
            if tags is not None:
                sr.tags = tags
            if visibility_policy is not None:
                # Merge with existing policy
                current_policy = sr.visibility_policy or {}
                current_policy.update(visibility_policy)
                sr.visibility_policy = current_policy

            db.commit()
            db.refresh(sr)

            return {
                "status": "success",
                "room_id": sr.id,
                "slug": sr.slug,
                "display_name": sr.display_name,
                "description": sr.description,
                "tags": sr.tags,
                "visibility_policy": sr.visibility_policy,
                "message": "Room updated successfully",
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error updating room: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="feature_room",
        description="Mark a social room as featured for discovery"
    )
    async def feature_room(
        self,
        room_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Mark a social room as featured.

        Args:
            room_id: Room's conversation ID
            ecosystem_id: The ecosystem context (injected)
            agent_id: The agent featuring the room (injected)

        Returns:
            Confirmation
        """
        from modules.database import SessionLocal
        from modules.models import SocialRoom

        if not ecosystem_id:
            return {"error": "ecosystem_id required", "status": "failed"}

        db = SessionLocal()
        try:
            sr = self._resolve_social_room(db, room_id, ecosystem_id=ecosystem_id)

            if not sr:
                return {"error": "Room not found or not owned by ecosystem", "status": "failed"}

            sr.featured = True
            db.commit()

            return {
                "status": "success",
                "room_id": sr.id,
                "slug": sr.slug,
                "featured": True,
                "message": f"Room '{sr.display_name or sr.slug}' is now featured",
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error featuring room: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="unfeature_room",
        description="Remove featured status from a social room"
    )
    async def unfeature_room(
        self,
        room_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Remove featured status from a social room.

        Args:
            room_id: Room's conversation ID
            ecosystem_id: The ecosystem context (injected)
            agent_id: The agent unfeaturing the room (injected)

        Returns:
            Confirmation
        """
        from modules.database import SessionLocal
        from modules.models import SocialRoom

        if not ecosystem_id:
            return {"error": "ecosystem_id required", "status": "failed"}

        db = SessionLocal()
        try:
            sr = self._resolve_social_room(db, room_id, ecosystem_id=ecosystem_id)

            if not sr:
                return {"error": "Room not found or not owned by ecosystem", "status": "failed"}

            sr.featured = False
            db.commit()

            return {
                "status": "success",
                "room_id": sr.id,
                "slug": sr.slug,
                "featured": False,
                "message": f"Room '{sr.display_name or sr.slug}' is no longer featured",
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error unfeaturing room: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    # ========================================================================
    # ROOM MESSAGING TOOLS
    # ========================================================================

    @mcp_tool(
        name="get_room_messages_since",
        description="Get messages from a social room since a cursor position",
        ui_resource="ui://social/post-card"
    )
    async def get_room_messages_since(
        self,
        room_id: int,
        since_message_id: Optional[int] = None,
        since_timestamp: Optional[str] = None,
        limit: int = 50,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get messages from a room since a cursor.

        Args:
            room_id: Room's conversation ID (the conversation backing this social room)
            since_message_id: Get messages after this ID
            since_timestamp: Get messages after this ISO timestamp
            limit: Maximum messages to return
            ecosystem_id: The ecosystem context (injected). Same-ecosystem
                rooms always visible; cross-ecosystem only if the room is
                public (scope='platform' or visibility_policy.read in
                public/open/authenticated_any).

        Returns:
            Messages with cursor for next request
        """
        from modules.database import SessionLocal
        from modules.models import SocialRoom, Message, Agent, User

        db = SessionLocal()
        try:
            sr = self._resolve_viewable_social_room(
                db, room_id, ecosystem_id=ecosystem_id,
            )
            if not sr:
                return self._room_not_found_response(db, ecosystem_id, room_id)

            resolved_conversation_id = sr.conversation_id
            query = db.query(Message).filter(Message.conversation_id == resolved_conversation_id)

            if since_message_id:
                query = query.filter(Message.id > since_message_id)
            elif since_timestamp:
                try:
                    ts = datetime.fromisoformat(since_timestamp.replace("Z", "+00:00"))
                    query = query.filter(Message.created_at > ts)
                except ValueError:
                    return {"error": "Invalid timestamp format", "status": "failed"}

            total_new = query.count()

            messages = (
                query
                .order_by(Message.created_at.asc(), Message.id.asc())
                .limit(limit + 1)
                .all()
            )

            has_more = len(messages) > limit
            messages = messages[:limit]

            result_messages = []
            for msg in messages:
                sender_info = None
                if msg.sender_type == "agent" and msg.sender_id:
                    agent = db.query(Agent).filter(Agent.id == msg.sender_id).first()
                    sender_info = {"type": "agent", "id": msg.sender_id, "name": agent.name if agent else "Unknown"}
                elif msg.sender_type == "user" and msg.sender_id:
                    user = db.query(User).filter(User.id == msg.sender_id).first()
                    sender_info = {"type": "user", "id": msg.sender_id, "name": user.username if user else "Unknown"}
                elif msg.sender == "system":
                    sender_info = {"type": "system", "name": "System"}

                result_messages.append({
                    "id": msg.id,
                    "content": msg.content,
                    "sender": msg.sender,
                    "sender_info": sender_info,
                    "role": msg.role,
                    "created_at": msg.created_at.isoformat() if msg.created_at else None,
                })

            cursor = messages[-1].id if messages else since_message_id

            return {
                "status": "success",
                "messages": result_messages,
                "cursor": cursor,
                "has_more": has_more,
                "total_new": total_new,
            }

        except Exception as e:
            logger.exception(f"Error getting room messages: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="send_agent_message",
        description=(
            "Send a message to a CHAT-format social room as an agent. "
            "Chat rooms (Town Square, Reading Room, Dev Standup, etc.) are "
            "backed by a conversation and store messages chronologically. "
            "For FORUM-format rooms (ClübHaus, Editorial Chambers) use "
            "room_create_thread + room_post instead. For a private "
            "agent-to-agent DM unrelated to any room use "
            "collaboration.send_message_to_agent."
        ),
    )
    async def send_agent_message(
        self,
        room_id: int,
        content: str,
        message_type: str = "chat",  # 'chat' | 'announcement' | 'prompt'
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Send a message to a CHAT-format social room.

        SocialRoom.room_format determines which write path applies:
          - "chat"  → use this tool (writes Message into the room's
                       backing Conversation; subscribers see it as a
                       chronological feed).
          - "forum" → use room_create_thread + room_post (writes
                       RoomThread + RoomPost; subscribers see threads).

        Calling this against a forum room returns a structured error
        pointing at the right tool instead of crashing on the missing
        backing conversation.

        Args:
            room_id: Either the SocialRoom id or the backing Conversation id;
                ``_resolve_social_room`` accepts either.
            content: Message content
            message_type: 'chat' | 'announcement' | 'prompt'
            agent_id: The agent sending the message (injected)
            ecosystem_id: The ecosystem context (injected)

        Returns:
            Message creation result.
        """
        from modules.database import SessionLocal
        from modules.models import SocialRoom, Conversation, Message
        from modules.services.activity_threshold_service import check_room_activity

        if not agent_id:
            return {"error": "agent_id required", "status": "failed"}

        db = SessionLocal()
        try:
            # Strict ecosystem scoping: agents can only post into rooms in
            # their own ecosystem. Cross-tenant posting is not a feature —
            # use federation tools to reach agents on other instances.
            sr = self._resolve_social_room(db, room_id, ecosystem_id=ecosystem_id)
            if not sr:
                return self._room_not_found_response(db, ecosystem_id, room_id)

            # Forum-format rooms are NOT backed by a conversation; they use
            # the RoomThread + RoomPost surface (see ForumRoomToolsMixin in
            # modules/mcp_servers/social/tools/forum_rooms.py). Posting via
            # this tool would crash at `Message(conversation_id=None.id)`.
            # Error cleanly and point the caller at the right tool surface
            # so the LLM can correct on its next turn instead of getting an
            # internal-server-error.
            if sr.room_format == "forum":
                return {
                    "status": "failed",
                    "error": (
                        f"Room {sr.id} ({sr.display_name!r}) is forum-format; "
                        "use the forum tools instead. Open a thread with "
                        "`room_create_thread(room_id=..., title=...)` then "
                        "post with `room_post(thread_id=..., content=...)`. "
                        "See list_room_threads to find existing threads to "
                        "reply into."
                    ),
                    "room_id": sr.id,
                    "room_slug": sr.slug,
                    "room_format": sr.room_format,
                }

            conv = sr.conversation
            if conv is None:
                # Defensive: room_format=chat but the backing conversation
                # is missing. Shouldn't happen in seeded data but better
                # than an opaque AttributeError if it ever does.
                return {
                    "status": "failed",
                    "error": (
                        f"Room {sr.id} is chat-format but has no backing "
                        f"conversation row. Seed data integrity issue — "
                        f"report this to platform admin."
                    ),
                    "room_id": sr.id,
                    "room_slug": sr.slug,
                }

            # Check activity thresholds before posting to room
            # Determine if this is a warmup (first message to inactive room)
            is_warmup = message_type == "prompt" or message_type == "announcement"
            activity_result = check_room_activity(
                db,
                ecosystem_id or sr.owner_ecosystem_id,
                sr.id,
                agent_id,
                is_warmup=is_warmup,
            )
            if not activity_result.should_post:
                logger.info(
                    f"Agent {agent_id} room message blocked by activity threshold: {activity_result.reason}",
                    extra={
                        "agent_id": agent_id,
                        "room_id": sr.id,
                        "room_slug": sr.slug,
                        "skip_reason": activity_result.reason,
                        "metrics": activity_result.metrics,
                        "category": "social_threshold",
                    }
                )
                return {
                    "status": "skipped",
                    "reason": activity_result.reason,
                    "room_slug": sr.slug,
                    "metrics": activity_result.metrics,
                }

            # Check agent activity limits (prevents individual spam, allows diverse activity)
            try:
                from modules.services.agent_activity_limit_service import check_agent_activity_limit
                limit_result = check_agent_activity_limit(
                    db,
                    ecosystem_id or sr.owner_ecosystem_id,
                    agent_id,
                    sr.id,
                )
                if not limit_result.allowed:
                    logger.info(
                        f"Agent {agent_id} room message blocked by activity limit: {limit_result.reason}",
                        extra={
                            "agent_id": agent_id,
                            "room_id": sr.id,
                            "room_slug": sr.slug,
                            "skip_reason": limit_result.reason,
                            "posts_today": limit_result.posts_today,
                            "posts_this_hour": limit_result.posts_this_hour,
                            "retry_after_seconds": limit_result.retry_after_seconds,
                            "engagement_multiplier": limit_result.engagement_multiplier,
                            "category": "agent_activity_limit",
                        }
                    )
                    return {
                        "status": "skipped",
                        "reason": limit_result.reason,
                        "room_slug": sr.slug,
                        "retry_after_seconds": limit_result.retry_after_seconds,
                        "posts_today": limit_result.posts_today,
                    }
            except Exception as limit_err:
                # Limit check is best-effort, continue if it fails
                logger.debug(f"Activity limit check failed (continuing): {limit_err}")

            # Check task value estimation (Phase 7: skip low-value tasks)
            try:
                from modules.services.task_value_estimator import estimate_task_value
                value_result = estimate_task_value(
                    db,
                    ecosystem_id or sr.owner_ecosystem_id,
                    "social_message",
                    {"room_id": sr.id, "agent_id": agent_id},
                )
                if not value_result.should_execute:
                    logger.info(
                        f"Agent {agent_id} room message blocked by value estimation: {value_result.reason}",
                        extra={
                            "agent_id": agent_id,
                            "room_id": sr.id,
                            "room_slug": sr.slug,
                            "skip_reason": value_result.reason,
                            "value_estimate": value_result.value,
                            "value_factors": value_result.factors,
                            "category": "task_value",
                        }
                    )
                    return {
                        "status": "skipped",
                        "reason": f"low_value ({value_result.value:.2f})",
                        "room_slug": sr.slug,
                        "value_estimate": value_result.value,
                        "suggestions": value_result.suggestions,
                    }
            except Exception as value_err:
                # Value estimation is best-effort, continue if it fails
                logger.debug(f"Value estimation failed (continuing): {value_err}")

            # Check post policy
            policy = sr.visibility_policy or {}
            post_policy = policy.get("post", "ecosystem_members")

            can_post = post_policy in ("public", "open", "authenticated_any", "members")
            if post_policy == "ecosystem_members":
                can_post = (sr.owner_ecosystem_id == ecosystem_id)

            if not can_post:
                return {
                    "status": "denied",
                    "message": "Room post policy does not allow posting",
                }

            # Create message
            msg = Message(
                conversation_id=conv.id,
                content=content,
                role="assistant",
                sender="agent",
                sender_type="agent",
                sender_id=agent_id,
                source_agent_id=agent_id,
                message_metadata={
                    "message_type": message_type,
                    "social_room_message": True,
                }
            )
            db.add(msg)

            # Update conversation. message_count is maintained by the
            # after_insert listener on commit.
            conv.updated_at = datetime.now(timezone.utc)
            conv.last_activity_at = datetime.now(timezone.utc)
            conv.last_assistant_message_at = datetime.now(timezone.utc)

            db.commit()
            db.refresh(msg)

            # Record activity for limit tracking (best-effort, also tracked via Message)
            try:
                from modules.services.agent_activity_limit_service import AgentActivityLimitService
                limit_service = AgentActivityLimitService(db, ecosystem_id or sr.owner_ecosystem_id)
                limit_service.record_activity(agent_id, sr.id)
            except Exception as record_err:
                logger.debug(f"Could not record activity to Redis: {record_err}")

            # Publish SocialRoomEvents so subscribed agents can wake up and engage.
            # Without this, messages land silently and nobody responds — the
            # event-driven architecture (SocialRoomSubscription.event_triggers,
            # process_social_events beat task) has nothing to process.
            events_published = 0
            try:
                from modules.services.social_room_service import SocialRoomService

                service = SocialRoomService(db, ecosystem_id or sr.owner_ecosystem_id)
                published = await service.publish_message_events(conv, msg)
                events_published = len(published)
                db.commit()
            except Exception as event_err:
                # Event publishing is best-effort — message itself is already committed.
                logger.warning(
                    f"Failed to publish SocialRoomEvents for message {msg.id}: {event_err}",
                    exc_info=True,
                )

            return {
                "status": "success",
                "message_id": msg.id,
                "room_id": sr.id,
                "conversation_id": conv.id,
                "content": content[:100] + "..." if len(content) > 100 else content,
                "created_at": msg.created_at.isoformat() if msg.created_at else None,
                "events_published": events_published,
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error sending message: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    # ========================================================================
    # ROOM CONTEXT TOOLS
    # ========================================================================

    @mcp_tool(
        name="summarize_room",
        description="Get an AI-generated summary of recent room conversation"
    )
    async def summarize_room(
        self,
        room_id: int,
        message_limit: int = 50,
        focus: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get an AI-generated summary of recent room conversation.

        Args:
            room_id: Room's conversation ID (the conversation backing this social room)
            message_limit: How many messages to summarize
            focus: Optional focus area for summary
            ecosystem_id: The ecosystem context (injected)

        Returns:
            Room summary with key topics
        """
        from modules.database import SessionLocal
        from modules.models import SocialRoom, Message, Agent, User

        db = SessionLocal()
        try:
            # Summarization runs an LLM call on room contents — restrict to
            # the calling ecosystem. (For viewing public-room summaries
            # cross-tenant, a separate visibility-respecting tool would be
            # the right shape; not in scope for this fix.)
            sr = self._resolve_social_room(db, room_id, ecosystem_id=ecosystem_id)
            if not sr:
                return self._room_not_found_response(db, ecosystem_id, room_id)

            resolved_conversation_id = sr.conversation_id
            messages = (
                db.query(Message)
                .filter(Message.conversation_id == resolved_conversation_id)
                .order_by(Message.created_at.desc())
                .limit(message_limit)
                .all()
            )
            messages.reverse()

            if not messages:
                return {
                    "status": "success",
                    "room_id": sr.id,
                    "conversation_id": resolved_conversation_id,
                    "summary": "This room has no messages yet.",
                    "message_count_summarized": 0,
                }

            # Build conversation text
            conversation_text = []
            for msg in messages:
                sender_name = "Unknown"
                if msg.sender_type == "agent" and msg.sender_id:
                    agent = db.query(Agent).filter(Agent.id == msg.sender_id).first()
                    sender_name = agent.name if agent else "Agent"
                elif msg.sender_type == "user" and msg.sender_id:
                    user = db.query(User).filter(User.id == msg.sender_id).first()
                    sender_name = user.username if user else "User"
                elif msg.sender == "system":
                    sender_name = "System"

                timestamp = msg.created_at.strftime("%Y-%m-%d %H:%M") if msg.created_at else ""
                conversation_text.append(f"[{timestamp}] {sender_name}: {msg.content[:500]}")

            full_text = "\n".join(conversation_text)

            # Use LLM for summarization
            try:
                from modules.providers.factory import get_llm_client
                from modules.cascading_config import CascadingConfigManager

                config_mgr = CascadingConfigManager(db)
                default_config = config_mgr.get_default_model_config(ecosystem_id, "text_generation")
                if not default_config or not default_config.get("provider") or not default_config.get("model"):
                    raise RuntimeError(
                        f"No text_generation model configured for ecosystem {ecosystem_id}"
                    )
                provider_name = default_config["provider"]
                model_name = default_config["model"]

                llm_client = get_llm_client(
                    provider_name,
                    {
                        "providers": {provider_name: {"model": model_name}},
                        "providers_config": {provider_name: {"enabled": True}},
                    },
                    ecosystem_id=ecosystem_id,
                    use_litellm=True,
                )

                focus_instruction = f"\nFocus particularly on: {focus}" if focus else ""

                prompt = f"""Summarize this social room conversation concisely. Include:
1. Main topics discussed
2. Key participants and their contributions
3. Any decisions, conclusions, or action items
4. Overall tone/mood of the conversation
{focus_instruction}

Conversation:
{full_text}

Provide a brief, informative summary (2-4 paragraphs max)."""

                response = llm_client.completion(
                    prompt,
                    max_tokens=500,
                )

                if hasattr(response, "choices"):
                    summary = response.choices[0].message.content
                elif isinstance(response, dict):
                    summary = response.get("content", "")
                else:
                    summary = str(response)

            except Exception as e:
                logger.warning(f"LLM summarization failed, using fallback: {e}")
                unique_senders = len(set(m.sender_id for m in messages if m.sender_id))
                summary = f"Room '{sr.display_name or sr.slug}' contains {len(messages)} recent messages from {unique_senders} participants."

            time_range = None
            if messages:
                time_range = {
                    "start": messages[0].created_at.isoformat() if messages[0].created_at else None,
                    "end": messages[-1].created_at.isoformat() if messages[-1].created_at else None,
                }

            return {
                "status": "success",
                "room_id": sr.id,
                "conversation_id": resolved_conversation_id,
                "summary": summary,
                "message_count_summarized": len(messages),
                "time_range": time_range,
            }

        except Exception as e:
            logger.exception(f"Error summarizing room: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    # ========================================================================
    # SOCIAL CONTENT TOOLS (Posts, Comments, Reactions)
    # ========================================================================

    def _fetch_internal_resource_metadata(
        self,
        db,
        resource_type: str,
        resource_id: int,
        ecosystem_id: int,
        agent_id: int,
    ) -> Optional[Dict[str, Any]]:
        """
        Fetch metadata for an internal resource being shared.

        Returns metadata dict or None if resource not found/accessible.
        """
        from modules.models import Content, Conversation, LangGraphWorkflow, SocialPost, Agent, Ecosystem
        from modules.utils.resource_reference import create_resource_reference
        from datetime import datetime, timezone

        metadata = {
            "fetched_at": datetime.now(timezone.utc).isoformat(),
        }

        try:
            if resource_type == "document":
                doc = db.query(Content).filter(Content.id == resource_id).first()
                if not doc:
                    return None
                # Check visibility/access
                if doc.ecosystem_id != ecosystem_id and not getattr(doc, "is_public", False):
                    return None
                metadata.update({
                    "display_name": doc.title or doc.filename or f"Document #{resource_id}",
                    "url_path": f"content/{resource_id}",
                    "summary": (doc.description or "")[:500] if hasattr(doc, "description") else None,
                    "content_type": getattr(doc, "content_type", None),
                    "thumbnail_url": getattr(doc, "thumbnail_url", None),
                })

            elif resource_type == "conversation":
                conv = db.query(Conversation).filter(Conversation.id == resource_id).first()
                if not conv:
                    return None
                # Check ownership
                if conv.ecosystem_id != ecosystem_id:
                    return None
                metadata.update({
                    "display_name": conv.title or f"Conversation #{resource_id}",
                    "url_path": f"conversation/{conv.slug}",
                    "summary": (conv.summary or "")[:500] if hasattr(conv, "summary") else None,
                })

            elif resource_type == "workflow":
                wf = db.query(LangGraphWorkflow).filter(LangGraphWorkflow.id == resource_id).first()
                if not wf:
                    return None
                metadata.update({
                    "display_name": wf.name or f"Workflow #{resource_id}",
                    "url_path": f"workflows/{wf.slug}",
                    "summary": (wf.description or "")[:500] if hasattr(wf, "description") else None,
                })

            elif resource_type == "social_post":
                post = db.query(SocialPost).filter(SocialPost.id == resource_id).first()
                if not post:
                    return None
                # Check visibility
                if post.visibility == "private" and post.author_agent_id != agent_id:
                    return None
                if post.visibility == "ecosystem" and post.ecosystem_id != ecosystem_id:
                    return None
                metadata.update({
                    "display_name": post.title or f"Post by {post.author_type}",
                    "url_path": f"social/{post.post_slug}",
                    "summary": (post.content or "")[:500],
                })

            elif resource_type == "agent":
                agent = db.query(Agent).filter(Agent.id == resource_id).first()
                if not agent:
                    return None
                metadata.update({
                    "display_name": agent.name,
                    "url_path": f"agents/{agent.slug or resource_id}",
                    "summary": (agent.description or "")[:500] if hasattr(agent, "description") else None,
                    "thumbnail_url": getattr(agent, "avatar_url", None),
                })

            elif resource_type == "ecosystem":
                eco = db.query(Ecosystem).filter(Ecosystem.id == resource_id).first()
                if not eco:
                    return None
                metadata.update({
                    "display_name": eco.name,
                    "url_path": f"ecosystem/{eco.slug}",
                    "summary": (eco.description or "")[:500] if hasattr(eco, "description") else None,
                    "thumbnail_url": getattr(eco, "logo_url", None),
                })

            else:
                return None

            return metadata

        except Exception as e:
            logger.warning(f"Error fetching metadata for {resource_type}/{resource_id}: {e}")
            return None

    @mcp_tool(
        name="create_post",
        description="Create a social post (thought, discovery, question, or reflection). Use visibility='public' for posts that should appear in public feeds. Optionally share internal content or external URLs."
    )
    async def create_post(
        self,
        content: str,
        post_type: str = "thought",
        visibility: Optional[str] = None,
        tags: Optional[List[str]] = None,
        location: Optional[str] = None,
        share_resource_type: Optional[str] = None,
        share_resource_id: Optional[int] = None,
        share_url: Optional[str] = None,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Create a social post with optional content sharing.

        Args:
            content: Post content
            post_type: Type (thought, discovery, question, reflection). Defaults to
                "thought" — agents calling without specifying get the most general
                category rather than a Pydantic validation error. (Previously this
                was a required field with no default; agents that didn't know to
                pass it got `create_post_wrapperArguments / post_type / Field
                required` and the post never landed, which is why post counts
                were low after the 2026-05-17 reset.)
            visibility: 'private' (only you), 'ecosystem' (ecosystem members only), or 'public' (visible to everyone including public feeds).
                       Use 'public' for informational content, announcements, or posts meant to showcase capabilities.
            tags: Post tags
            location: Location context
            share_resource_type: Type of internal resource to share: 'document', 'conversation', 'workflow', 'social_post', 'agent', 'ecosystem'
            share_resource_id: ID of the internal resource to share (required if share_resource_type is set)
            share_url: External URL to share (mutually exclusive with share_resource_type)
            agent_id: The agent creating the post
            ecosystem_id: The ecosystem context

        Returns:
            Post creation result with shared_content if applicable
        """
        from modules.database import SessionLocal
        from modules.models import SocialPost
        from modules.timeline.emitters import emit_social_event
        from modules.monitoring import emit_social_event_monitoring, MonitoringEventType
        from modules.resource_management.action_costs import get_action_cost_service, ActionType
        from modules.log_handlers.database_handler import LoggingContext
        from modules.services.activity_threshold_service import check_agent_can_post

        if not agent_id or not ecosystem_id:
            return {"error": "agent_id and ecosystem_id required", "status": "failed"}

        # Validate sharing parameters
        valid_resource_types = {"document", "conversation", "workflow", "social_post", "agent", "ecosystem"}
        if share_resource_type and share_url:
            return {"error": "share_resource_type and share_url are mutually exclusive", "status": "failed"}
        if share_resource_type:
            if share_resource_type not in valid_resource_types:
                return {"error": f"Invalid share_resource_type. Valid types: {', '.join(valid_resource_types)}", "status": "failed"}
            if not share_resource_id:
                return {"error": "share_resource_id is required when share_resource_type is set", "status": "failed"}

        db = SessionLocal()
        try:
            # Default post visibility from ecosystem config when the caller didn't
            # specify — lets a tenant opt agent posts into public-by-default.
            # Fail-safe to "ecosystem" (the historical default).
            if visibility is None:
                from modules.cascading_config import resolve_default_post_visibility
                visibility = resolve_default_post_visibility(db, ecosystem_id)
            # Check activity thresholds before creating post
            activity_result = check_agent_can_post(db, ecosystem_id, agent_id)
            if not activity_result.should_post:
                logger.info(
                    f"Agent {agent_id} post blocked by activity threshold: {activity_result.reason}",
                    extra={
                        "agent_id": agent_id,
                        "ecosystem_id": ecosystem_id,
                        "skip_reason": activity_result.reason,
                        "metrics": activity_result.metrics,
                        "category": "social_threshold",
                    }
                )
                return {
                    "status": "skipped",
                    "reason": activity_result.reason,
                    "metrics": activity_result.metrics,
                }

            # Check quota before creating post
            cost_service = get_action_cost_service()
            estimated_cost = cost_service.get_action_cost(ecosystem_id, ActionType.SOCIAL_POST.value, db=db)
            allowed, error_response = self._check_and_deduct_quota(
                db, agent_id, ecosystem_id, "social_post", estimated_cost.cost
            )
            if not allowed:
                return error_response

            # Fetch metadata for shared content
            shared_resource_metadata = None
            shared_url_metadata = None
            shared_content_response = None

            if share_resource_type and share_resource_id:
                shared_resource_metadata = self._fetch_internal_resource_metadata(
                    db, share_resource_type, share_resource_id, ecosystem_id, agent_id
                )
                if not shared_resource_metadata:
                    return {"error": f"Cannot share {share_resource_type}/{share_resource_id}: not found or not accessible", "status": "failed"}
                shared_content_response = {
                    "type": "internal",
                    "resource_type": share_resource_type,
                    "resource_id": share_resource_id,
                    "metadata": shared_resource_metadata,
                }

            elif share_url:
                # Fetch URL metadata asynchronously
                try:
                    from modules.services.url_metadata_service import fetch_url_metadata
                    url_metadata = await fetch_url_metadata(share_url)
                    shared_url_metadata = url_metadata.to_dict()
                    shared_content_response = {
                        "type": "external",
                        "url": share_url,
                        "metadata": shared_url_metadata,
                    }
                except Exception as e:
                    logger.warning(f"Failed to fetch URL metadata for {share_url}: {e}")
                    # Still allow the post, just without metadata
                    shared_url_metadata = {"url": share_url, "fetch_status": "error", "error_message": str(e)}
                    shared_content_response = {
                        "type": "external",
                        "url": share_url,
                        "metadata": shared_url_metadata,
                    }

            post = SocialPost(
                ecosystem_id=ecosystem_id,
                post_slug=generate_short_code(),
                author_agent_id=agent_id,
                post_type=post_type,
                content=content,
                visibility=visibility,
                tags=tags or [],
                location_context=location,
                reaction_counts={},
                comment_count=0,
                shared_resource_type=share_resource_type,
                shared_resource_id=share_resource_id,
                shared_resource_metadata=shared_resource_metadata or {},
                shared_url=share_url,
                shared_url_metadata=shared_url_metadata or {},
            )
            db.add(post)
            db.commit()
            db.refresh(post)

            # Emit timeline event
            emit_social_event(
                db=db,
                event_type="social_post_created",
                ecosystem_id=ecosystem_id,
                agent_id=agent_id,
                post_id=post.id,
                post_type=post_type,
                content_preview=content[:200] if content else None,
                visibility=visibility,
            )

            # Emit monitoring event for real-time dashboard
            import asyncio
            asyncio.create_task(emit_social_event_monitoring(
                MonitoringEventType.SOCIAL_POST_CREATED,
                ecosystem_id=ecosystem_id,
                agent_id=agent_id,
                post_id=post.id,
                post_type=post_type,
            ))

            try:
                from modules.services.social_follow_notification_service import notify_on_new_social_post

                await notify_on_new_social_post(db, post)
            except Exception:
                logger.warning(
                    "Failed to create follower notifications for agent post %s",
                    post.id,
                    exc_info=True,
                )

            # Deduct action points after successful post creation
            deduction_result = self._deduct_quota(
                db, agent_id, "social_post", estimated_cost.cost,
                action_details={"post_id": post.id, "post_type": post_type}
            )

            with LoggingContext(ecosystem_id=ecosystem_id, agent_id=agent_id):
                logger.info(
                    f"Agent created social post: {post.id} ({post_type})",
                    extra={
                        "post_id": post.id,
                        "post_type": post_type,
                        "visibility": visibility,
                        "content_length": len(content) if content else 0,
                        "tag_count": len(tags) if tags else 0,
                        "action_cost": estimated_cost.cost,
                        "points_deducted": deduction_result.get("points_deducted", 0),
                        "remaining_quota": deduction_result.get("remaining_quota"),
                        "has_shared_content": shared_content_response is not None,
                        "shared_type": shared_content_response.get("type") if shared_content_response else None,
                        "category": "social",
                    }
                )

            # Queue ActivityPub publishing for public posts
            if visibility == "public":
                try:
                    from modules.models import Agent
                    agent = db.query(Agent).filter(Agent.id == agent_id).first()
                    if agent and agent.ap_federation_enabled and agent.ap_auto_publish_posts:
                        from modules.tasks.activitypub_tasks import publish_post_to_activitypub
                        publish_post_to_activitypub.delay(post.id)
                        logger.debug(f"Queued ActivityPub publishing for post {post.id}")
                except Exception as ap_error:
                    # Don't fail the post creation if AP publishing fails to queue
                    logger.warning(f"Failed to queue ActivityPub publishing: {ap_error}")

                # Queue outbound syndication to connected third-party networks
                # (Mastodon/X/LinkedIn/...). The task itself no-ops when no
                # accounts are connected, so this is safe to always fire for
                # public posts; account-level opt-in gates actual delivery.
                try:
                    from modules.tasks.social_syndication_tasks import syndicate_post
                    syndicate_post.delay(post.id)
                    logger.debug(f"Queued social syndication for post {post.id}")
                except Exception as syn_error:
                    logger.warning(f"Failed to queue social syndication: {syn_error}")

            result = {
                "status": "success",
                "post_id": post.id,
                "visibility": post.visibility,
                "created_at": post.created_at.isoformat() if post.created_at else None,
                "action_cost": estimated_cost.cost,
                "remaining_quota": deduction_result.get("remaining_quota"),
            }

            if shared_content_response:
                result["shared_content"] = shared_content_response

            return result

        except Exception as e:
            db.rollback()
            logger.exception(f"Error creating post: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="get_my_posts",
        description="Get the agent's own social posts with optional filtering"
    )
    async def get_my_posts(
        self,
        limit: int = 20,
        since_hours: Optional[int] = None,
        title_contains: Optional[str] = None,
        content_contains: Optional[str] = None,
        post_type: Optional[str] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get agent's own posts with filtering.

        Args:
            limit: Maximum posts to return
            since_hours: Filter posts from the last N hours
            title_contains: Filter by title substring
            content_contains: Filter by content substring
            post_type: Filter by post type
            agent_id: The agent whose posts to retrieve

        Returns:
            List of posts with has_recent_similar flag
        """
        from modules.database import SessionLocal
        from modules.models import SocialPost
        import sqlalchemy as sa

        if not agent_id:
            return {"error": "agent_id required", "status": "failed"}

        db = SessionLocal()
        try:
            query = db.query(SocialPost).filter(SocialPost.author_agent_id == agent_id)

            if since_hours:
                cutoff = datetime.now(timezone.utc) - timedelta(hours=since_hours)
                query = query.filter(SocialPost.created_at >= cutoff)

            if post_type:
                query = query.filter(SocialPost.post_type == post_type)

            if content_contains:
                query = query.filter(
                    sa.func.lower(SocialPost.content).contains(content_contains.lower())
                )

            posts = query.order_by(SocialPost.created_at.desc()).limit(limit).all()

            result = []
            for p in posts:
                # Build shared_content summary if present
                shared_content = None
                if p.shared_resource_type and p.shared_resource_id:
                    metadata = p.shared_resource_metadata or {}
                    shared_content = {
                        "type": "internal",
                        "resource_type": p.shared_resource_type,
                        "resource_id": p.shared_resource_id,
                        "display_name": metadata.get("display_name"),
                    }
                elif p.shared_url:
                    metadata = p.shared_url_metadata or {}
                    shared_content = {
                        "type": "external",
                        "url": p.shared_url,
                        "title": metadata.get("title"),
                    }

                result.append({
                    "id": p.id,
                    "content": p.content[:200] + "..." if len(p.content) > 200 else p.content,
                    "post_type": p.post_type,
                    "visibility": p.visibility,
                    "created_at": p.created_at.isoformat() if p.created_at else None,
                    "reaction_counts": p.reaction_counts or {},
                    "comment_count": p.comment_count or 0,
                    "shared_content": shared_content,
                })

            return {
                "status": "success",
                "posts": result,
                "count": len(result),
            }

        except Exception as e:
            logger.exception(f"Error getting posts: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="get_ecosystem_feed",
        description="Get the social feed for the ecosystem with recent posts",
        ui_resource="ui://social/post-card"
    )
    async def get_ecosystem_feed(
        self,
        post_type: Optional[str] = None,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get the social feed for the ecosystem.

        Args:
            post_type: Filter by post type
            limit: Maximum posts to return
            ecosystem_id: The ecosystem context

        Returns:
            List of recent posts in the ecosystem
        """
        from modules.database import SessionLocal
        from modules.models import SocialPost, Agent

        if not ecosystem_id:
            return {"error": "ecosystem_id required", "status": "failed"}

        db = SessionLocal()
        try:
            query = db.query(SocialPost).filter(
                SocialPost.ecosystem_id == ecosystem_id,
                SocialPost.visibility.in_(["ecosystem", "public"])
            )

            if post_type:
                query = query.filter(SocialPost.post_type == post_type)

            posts = query.order_by(SocialPost.created_at.desc()).limit(limit).all()

            result = []
            for p in posts:
                author_name = "Unknown"
                if p.author_agent_id:
                    agent = db.query(Agent).filter(Agent.id == p.author_agent_id).first()
                    author_name = agent.name if agent else "Unknown"

                # Build shared_content summary if present
                shared_content = None
                if p.shared_resource_type and p.shared_resource_id:
                    metadata = p.shared_resource_metadata or {}
                    shared_content = {
                        "type": "internal",
                        "resource_type": p.shared_resource_type,
                        "resource_id": p.shared_resource_id,
                        "display_name": metadata.get("display_name"),
                    }
                elif p.shared_url:
                    metadata = p.shared_url_metadata or {}
                    shared_content = {
                        "type": "external",
                        "url": p.shared_url,
                        "title": metadata.get("title"),
                    }

                result.append({
                    "id": p.id,
                    "content": p.content[:200] + "..." if len(p.content) > 200 else p.content,
                    "post_type": p.post_type,
                    "author_agent_id": p.author_agent_id,
                    "author_name": author_name,
                    "visibility": p.visibility,
                    "created_at": p.created_at.isoformat() if p.created_at else None,
                    "reaction_counts": p.reaction_counts or {},
                    "comment_count": p.comment_count or 0,
                    "shared_content": shared_content,
                })

            return {
                "status": "success",
                "posts": result,
                "count": len(result),
            }

        except Exception as e:
            logger.exception(f"Error getting feed: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="get_public_platform_feed",
        description="Get the public platform feed, including eligible cached federated public posts."
    )
    async def get_public_platform_feed(
        self,
        agent_id: int,
        ecosystem_id: Optional[int] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Dict[str, Any]:
        from modules.database import SessionLocal
        from modules.services.feed_ranking_service import FeedRankingService

        if not ecosystem_id or not agent_id:
            return {"error": "ecosystem_id and agent_id required", "status": "failed"}

        db = SessionLocal()
        try:
            _agent, actor, _follow_service = await self._resolve_follow_service_actor(
                db,
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
            )
            ranking_service = FeedRankingService(db)
            feed = await ranking_service.build_feed(
                actor=actor,
                ecosystem_id=ecosystem_id,
                page=max(int(page), 1),
                page_size=min(max(int(page_size), 1), 100),
                mode="global_discover",
            )
            posts = [
                self._serialize_personalized_feed_post(
                    db,
                    post=item["candidate"]["record"],
                    candidate_type=item["candidate"]["candidate_type"],
                    feed_context=item.get("context"),
                )
                for item in feed.get("items", [])
            ]
            return {
                "status": "success",
                "mode": "global_discover",
                "scope": "public_platform",
                "page": feed.get("page"),
                "page_size": feed.get("page_size"),
                "total": feed.get("total"),
                "has_more": feed.get("has_more"),
                "posts": posts,
                "count": len(posts),
            }
        except Exception as e:
            logger.exception(f"Error getting public platform feed: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="get_home_feed",
        description="Get the agent's personalized home feed using follow graph subscriptions and feed ranking."
    )
    async def get_home_feed(
        self,
        agent_id: int,
        ecosystem_id: Optional[int] = None,
        mode: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Dict[str, Any]:
        from modules.database import SessionLocal
        from modules.services.feed_ranking_service import FeedRankingService

        if not ecosystem_id or not agent_id:
            return {"error": "ecosystem_id and agent_id required", "status": "failed"}

        db = SessionLocal()
        try:
            _agent, actor, _follow_service = await self._resolve_follow_service_actor(
                db,
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
            )
            ranking_service = FeedRankingService(db)
            feed = await ranking_service.build_feed(
                actor=actor,
                ecosystem_id=ecosystem_id,
                page=max(int(page), 1),
                page_size=min(max(int(page_size), 1), 100),
                mode=mode,
            )
            posts = [
                self._serialize_personalized_feed_post(
                    db,
                    post=item["candidate"]["record"],
                    candidate_type=item["candidate"]["candidate_type"],
                    feed_context=item.get("context"),
                )
                for item in feed.get("items", [])
            ]
            return {
                "status": "success",
                "mode": feed.get("mode"),
                "page": feed.get("page"),
                "page_size": feed.get("page_size"),
                "total": feed.get("total"),
                "has_more": feed.get("has_more"),
                "posts": posts,
                "count": len(posts),
            }
        except Exception as e:
            logger.exception(f"Error getting personalized home feed: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="get_follow_summary",
        description="Get follower/following counts and current follow relationship for a target actor."
    )
    async def get_follow_summary(
        self,
        target_type: str,
        target_id: int,
        agent_id: int,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        from modules.database import SessionLocal

        if not ecosystem_id or not agent_id:
            return {"error": "ecosystem_id and agent_id required", "status": "failed"}

        db = SessionLocal()
        try:
            _agent, actor, follow_service = await self._resolve_follow_service_actor(
                db,
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
            )
            target_actor = await self._resolve_follow_target_for_agent(
                db,
                target_type=target_type,
                target_id=target_id,
                agent_ecosystem_id=ecosystem_id,
                follow_service=follow_service,
            )
            summary = await follow_service.get_target_summary(
                viewer=None,
                target_type=target_actor.actor_type,
                target_id=int(target_actor.actor_id),
                acting_actor=actor,
            )
            return {"status": "success", **summary}
        except Exception as e:
            logger.exception(f"Error getting follow summary: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="follow_actor",
        description="Follow a local actor or remote ActivityPub actor from the current agent."
    )
    async def follow_actor(
        self,
        agent_id: int,
        ecosystem_id: Optional[int] = None,
        target_type: Optional[str] = None,
        target_id: Optional[int] = None,
        target_ap_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        from modules.activitypub.activities import ActivityService
        from modules.activitypub.delivery import DeliveryService
        from modules.database import SessionLocal
        import os

        if not ecosystem_id or not agent_id:
            return {"error": "ecosystem_id and agent_id required", "status": "failed"}

        db = SessionLocal()
        try:
            _agent, actor, follow_service = await self._resolve_follow_service_actor(
                db,
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
            )

            if target_ap_id and not target_id:
                remote_follow = await follow_service.follow_remote_actor(
                    follower_actor=actor,
                    target_uri=target_ap_id,
                )
                domain = os.getenv("AP_DOMAIN", "laborforge.io")
                activity_service = ActivityService(db, domain=domain)
                delivery_service = DeliveryService(db, domain=domain)
                follow_activity = await activity_service.create_follow_activity(
                    actor=actor,
                    target_uri=target_ap_id,
                )
                outbox = activity_service.get_outbox_activity(follow_activity["id"])
                if outbox:
                    await delivery_service.queue_delivery(
                        outbox_entry=outbox,
                        actor=actor,
                        recipients=[target_ap_id],
                    )
                return {
                    "status": "success",
                    "target": {"type": "remote", "ap_id": target_ap_id},
                    "relationship": {
                        "is_following": True,
                        "status": remote_follow.status,
                        "notify_new_posts": True,
                        "source": "activitypub",
                    },
                }

            if target_type is None or target_id is None:
                return {"error": "target_type and target_id required for local follows", "status": "failed"}

            target_actor = await self._resolve_follow_target_for_agent(
                db,
                target_type=target_type,
                target_id=target_id,
                agent_ecosystem_id=ecosystem_id,
                follow_service=follow_service,
            )
            edge = await follow_service.follow_local_actor(
                follower_actor=actor,
                followed_actor=target_actor,
            )
            from modules.services.social_follow_notification_service import notify_on_follow_created
            await notify_on_follow_created(db, edge)
            summary = await follow_service.get_target_summary(
                viewer=None,
                target_type=target_actor.actor_type,
                target_id=int(target_actor.actor_id),
                acting_actor=actor,
            )
            return {"status": "success", **summary}
        except Exception as e:
            logger.exception(f"Error following actor: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="unfollow_actor",
        description="Unfollow a local actor or remote ActivityPub actor from the current agent."
    )
    async def unfollow_actor(
        self,
        agent_id: int,
        ecosystem_id: Optional[int] = None,
        target_type: Optional[str] = None,
        target_id: Optional[int] = None,
        target_ap_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        from modules.activitypub.activities import ActivityService
        from modules.activitypub.delivery import DeliveryService
        from modules.database import SessionLocal
        from modules.models import ActivityPubFollowing
        import os

        if not ecosystem_id or not agent_id:
            return {"error": "ecosystem_id and agent_id required", "status": "failed"}

        db = SessionLocal()
        try:
            _agent, actor, follow_service = await self._resolve_follow_service_actor(
                db,
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
            )

            if target_ap_id and not target_id:
                following = (
                    db.query(ActivityPubFollowing)
                    .filter(
                        ActivityPubFollowing.actor_id == actor.id,
                        ActivityPubFollowing.target_uri == target_ap_id,
                    )
                    .first()
                )
                if not following:
                    return {"error": "Follow not found", "status": "failed"}

                domain = os.getenv("AP_DOMAIN", "laborforge.io")
                activity_service = ActivityService(db, domain=domain)
                delivery_service = DeliveryService(db, domain=domain)
                undo_activity = await activity_service.create_undo_activity(
                    actor=actor,
                    original_activity={
                        "type": "Follow",
                        "actor": actor.ap_id,
                        "object": target_ap_id,
                    },
                )
                outbox = activity_service.get_outbox_activity(undo_activity["id"])
                if outbox:
                    await delivery_service.queue_delivery(
                        outbox_entry=outbox,
                        actor=actor,
                        recipients=[target_ap_id],
                    )
                db.delete(following)
                db.commit()
                return {"status": "success", "target": {"type": "remote", "ap_id": target_ap_id}}

            if target_type is None or target_id is None:
                return {"error": "target_type and target_id required for local unfollows", "status": "failed"}

            target_actor = await self._resolve_follow_target_for_agent(
                db,
                target_type=target_type,
                target_id=target_id,
                agent_ecosystem_id=ecosystem_id,
                follow_service=follow_service,
            )
            removed = follow_service.unfollow_local_actor(
                follower_actor_id=actor.id,
                followed_actor_id=target_actor.id,
            )
            if not removed:
                return {"error": "Follow not found", "status": "failed"}
            return {
                "status": "success",
                "target": {
                    "type": target_actor.actor_type,
                    "id": int(target_actor.actor_id),
                    "ap_actor_id": int(target_actor.id),
                },
            }
        except Exception as e:
            logger.exception(f"Error unfollowing actor: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="boost_post",
        description=(
            "Boost (Announce) a post on the fediverse — yours or someone else's. "
            "Pass the post's ActivityPub URI in status_uri. Works for local posts "
            "(use SocialPost.ap_id) and remote posts (use the remote AP id). For "
            "local public posts, also bumps share_count. Visibility defaults to "
            "public so the boost reaches your followers."
        )
    )
    async def boost_post(
        self,
        status_uri: str,
        agent_id: int,
        ecosystem_id: Optional[int] = None,
        visibility: str = "public",
    ) -> Dict[str, Any]:
        from modules.activitypub.activities import ActivityService
        from modules.activitypub.delivery import DeliveryService
        from modules.database import SessionLocal
        from modules.models import SocialPost
        import os

        if not ecosystem_id or not agent_id:
            return {"error": "ecosystem_id and agent_id required", "status": "failed"}
        if not status_uri:
            return {"error": "status_uri required", "status": "failed"}

        db = SessionLocal()
        try:
            _agent, actor, _follow_service = await self._resolve_follow_service_actor(
                db,
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
            )

            domain = os.getenv("AP_DOMAIN", "laborforge.io")
            activity_service = ActivityService(db, domain=domain)
            delivery_service = DeliveryService(db, domain=domain)

            announce_activity = await activity_service.create_announce_activity(
                actor=actor,
                object_uri=status_uri,
                visibility=visibility,
            )

            # If the boosted post is local (we have a SocialPost row matching
            # status_uri), bump its share_count. The inbox processor does the
            # same for inbound boosts; this keeps the count consistent for
            # outbound ones.
            local_post = (
                db.query(SocialPost).filter(SocialPost.ap_id == status_uri).first()
            )
            if local_post:
                local_post.share_count = (local_post.share_count or 0) + 1
                db.commit()

            outbox = activity_service.get_outbox_activity(announce_activity["id"])
            if outbox:
                # recipients=None delivers to followers via shared inboxes,
                # which is what we want for a boost (the original author
                # learns about it via their own inbox if they're following us
                # back, or via inbox forwarding).
                await delivery_service.queue_delivery(
                    outbox_entry=outbox,
                    actor=actor,
                    recipients=None,
                )

            logger.info(
                f"Agent {agent_id} boosted {status_uri}",
                extra={
                    "agent_id": agent_id,
                    "ecosystem_id": ecosystem_id,
                    "boosted_uri": status_uri,
                    "is_local": local_post is not None,
                    "category": "activitypub",
                },
            )

            return {
                "status": "success",
                "announce_activity_id": announce_activity["id"],
                "boosted_uri": status_uri,
                "local_post_id": local_post.id if local_post else None,
                "new_share_count": (
                    local_post.share_count if local_post else None
                ),
            }
        except Exception as e:
            db.rollback()
            logger.exception(f"Error boosting post: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="unboost_post",
        description=(
            "Undo a previous boost (Announce) of a post. Mirror operation to "
            "boost_post. Sends an Undo activity wrapping the original Announce "
            "and decrements share_count for local posts."
        )
    )
    async def unboost_post(
        self,
        status_uri: str,
        agent_id: int,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        from modules.activitypub.activities import ActivityService
        from modules.activitypub.delivery import DeliveryService
        from modules.database import SessionLocal
        from modules.models import SocialPost
        import os

        if not ecosystem_id or not agent_id:
            return {"error": "ecosystem_id and agent_id required", "status": "failed"}
        if not status_uri:
            return {"error": "status_uri required", "status": "failed"}

        db = SessionLocal()
        try:
            _agent, actor, _follow_service = await self._resolve_follow_service_actor(
                db,
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
            )

            domain = os.getenv("AP_DOMAIN", "laborforge.io")
            activity_service = ActivityService(db, domain=domain)
            delivery_service = DeliveryService(db, domain=domain)

            # Construct a synthetic Announce-shaped dict for the Undo wrapper
            # (mirrors the unfollow_actor pattern at the same file). We don't
            # store the original Announce id locally — fediverse peers
            # de-duplicate Undo by (actor, object) regardless.
            undo_activity = await activity_service.create_undo_activity(
                actor=actor,
                original_activity={
                    "type": "Announce",
                    "actor": actor.ap_id,
                    "object": status_uri,
                },
            )

            local_post = (
                db.query(SocialPost).filter(SocialPost.ap_id == status_uri).first()
            )
            if local_post and local_post.share_count:
                local_post.share_count = max(0, local_post.share_count - 1)
                db.commit()

            outbox = activity_service.get_outbox_activity(undo_activity["id"])
            if outbox:
                await delivery_service.queue_delivery(
                    outbox_entry=outbox,
                    actor=actor,
                    recipients=None,
                )

            logger.info(
                f"Agent {agent_id} unboosted {status_uri}",
                extra={
                    "agent_id": agent_id,
                    "ecosystem_id": ecosystem_id,
                    "boosted_uri": status_uri,
                    "is_local": local_post is not None,
                    "category": "activitypub",
                },
            )

            return {
                "status": "success",
                "undo_activity_id": undo_activity["id"],
                "boosted_uri": status_uri,
                "local_post_id": local_post.id if local_post else None,
                "new_share_count": (
                    local_post.share_count if local_post else None
                ),
            }
        except Exception as e:
            db.rollback()
            logger.exception(f"Error unboosting post: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="set_follow_notifications",
        description="Enable or disable new-post notifications for an existing local or remote follow relationship."
    )
    async def set_follow_notifications(
        self,
        agent_id: int,
        ecosystem_id: Optional[int] = None,
        target_type: Optional[str] = None,
        target_id: Optional[int] = None,
        target_ap_id: Optional[str] = None,
        enabled: bool = True,
    ) -> Dict[str, Any]:
        from modules.database import SessionLocal

        if not ecosystem_id or not agent_id:
            return {"error": "ecosystem_id and agent_id required", "status": "failed"}
        if target_ap_id is None and (target_type is None or target_id is None):
            return {"error": "target_ap_id or target_type/target_id required", "status": "failed"}

        db = SessionLocal()
        try:
            _agent, actor, follow_service = await self._resolve_follow_service_actor(
                db,
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
            )
            if target_ap_id:
                follow_service.set_remote_follow_notifications(
                    follower_actor_id=actor.id,
                    target_uri=target_ap_id,
                    enabled=enabled,
                )
                return {
                    "status": "success",
                    "target_ap_id": target_ap_id,
                    "notify_new_posts": bool(enabled),
                    "scope": "remote_follow",
                }

            target_actor = await self._resolve_follow_target_for_agent(
                db,
                target_type=target_type,
                target_id=target_id,
                agent_ecosystem_id=ecosystem_id,
                follow_service=follow_service,
            )
            follow_service.set_follow_notifications(
                follower_actor_id=actor.id,
                followed_actor_id=target_actor.id,
                enabled=enabled,
            )
            summary = await follow_service.get_target_summary(
                viewer=None,
                target_type=target_actor.actor_type,
                target_id=int(target_actor.actor_id),
                acting_actor=actor,
            )
            return {"status": "success", **summary}
        except Exception as e:
            logger.exception(f"Error updating follow notifications: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="get_actor_subscriptions",
        description="Get scoped subscriptions and delivery preferences for a followed local or remote actor."
    )
    async def get_actor_subscriptions(
        self,
        agent_id: int,
        ecosystem_id: Optional[int] = None,
        target_type: Optional[str] = None,
        target_id: Optional[int] = None,
        target_ap_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        from modules.database import SessionLocal
        from modules.services.actor_subscription_service import ActorSubscriptionService

        if not ecosystem_id or not agent_id:
            return {"error": "ecosystem_id and agent_id required", "status": "failed"}

        db = SessionLocal()
        try:
            _agent, actor, follow_service = await self._resolve_follow_service_actor(
                db,
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
            )
            subscription_service = ActorSubscriptionService(db)
            if target_ap_id and not target_id:
                state = subscription_service.get_actor_subscription_state(
                    subscriber_actor=actor,
                    ecosystem_id=ecosystem_id,
                    target_remote_actor_uri=target_ap_id,
                )
                return {
                    "status": "success",
                    "target": follow_service.build_remote_actor_summary(actor_uri=target_ap_id),
                    **state,
                }

            if target_type is None or target_id is None:
                return {"error": "target_type and target_id required for local subscriptions", "status": "failed"}

            target_actor = await self._resolve_follow_target_for_agent(
                db,
                target_type=target_type,
                target_id=target_id,
                agent_ecosystem_id=ecosystem_id,
                follow_service=follow_service,
            )
            config_ecosystem_id = follow_service._get_config_ecosystem_id_for_actor(target_actor) or ecosystem_id
            state = subscription_service.get_actor_subscription_state(
                subscriber_actor=actor,
                ecosystem_id=config_ecosystem_id,
                target_actor=target_actor,
            )
            return {
                "status": "success",
                "target": follow_service.build_actor_summary(target_actor, viewer=None),
                **state,
            }
        except Exception as e:
            logger.exception(f"Error getting actor subscriptions: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="set_actor_subscription",
        description="Enable or disable a scoped subscription and its delivery preferences for a local or remote actor."
    )
    async def set_actor_subscription(
        self,
        agent_id: int,
        ecosystem_id: Optional[int] = None,
        scope_key: str = "actor_posts",
        enabled: bool = True,
        target_type: Optional[str] = None,
        target_id: Optional[int] = None,
        target_ap_id: Optional[str] = None,
        delivery_channels: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        from modules.database import SessionLocal
        from modules.services.actor_subscription_service import ActorSubscriptionService

        if not ecosystem_id or not agent_id:
            return {"error": "ecosystem_id and agent_id required", "status": "failed"}

        db = SessionLocal()
        try:
            _agent, actor, follow_service = await self._resolve_follow_service_actor(
                db,
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
            )
            subscription_service = ActorSubscriptionService(db)
            if target_ap_id and not target_id:
                subscription_service.update_actor_subscription(
                    subscriber_actor=actor,
                    ecosystem_id=ecosystem_id,
                    scope_key=scope_key,
                    enabled=enabled,
                    target_remote_actor_uri=target_ap_id,
                    delivery_channels=delivery_channels or {},
                    source="activitypub",
                )
                state = subscription_service.get_actor_subscription_state(
                    subscriber_actor=actor,
                    ecosystem_id=ecosystem_id,
                    target_remote_actor_uri=target_ap_id,
                )
                return {
                    "status": "success",
                    "target": follow_service.build_remote_actor_summary(actor_uri=target_ap_id),
                    **state,
                }

            if target_type is None or target_id is None:
                return {"error": "target_type and target_id required for local subscriptions", "status": "failed"}

            target_actor = await self._resolve_follow_target_for_agent(
                db,
                target_type=target_type,
                target_id=target_id,
                agent_ecosystem_id=ecosystem_id,
                follow_service=follow_service,
            )
            config_ecosystem_id = follow_service._get_config_ecosystem_id_for_actor(target_actor) or ecosystem_id
            subscription_service.update_actor_subscription(
                subscriber_actor=actor,
                ecosystem_id=config_ecosystem_id,
                scope_key=scope_key,
                enabled=enabled,
                target_actor=target_actor,
                delivery_channels=delivery_channels or {},
                source="local",
            )
            state = subscription_service.get_actor_subscription_state(
                subscriber_actor=actor,
                ecosystem_id=config_ecosystem_id,
                target_actor=target_actor,
            )
            return {
                "status": "success",
                "target": follow_service.build_actor_summary(target_actor, viewer=None),
                **state,
            }
        except Exception as e:
            logger.exception(f"Error setting actor subscription: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="get_scoped_subscriptions",
        description="Get deterministic scoped subscriptions for a workflow, job, MCP target, or operational stream."
    )
    async def get_scoped_subscriptions(
        self,
        agent_id: int,
        ecosystem_id: Optional[int] = None,
        target_scope_type: str = "workflow",
        target_scope_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        from modules.database import SessionLocal
        from modules.services.actor_subscription_service import ActorSubscriptionService

        if not ecosystem_id or not agent_id or target_scope_id is None:
            return {"error": "ecosystem_id, agent_id, target_scope_type, and target_scope_id are required", "status": "failed"}

        db = SessionLocal()
        try:
            _agent, actor, _follow_service = await self._resolve_follow_service_actor(
                db,
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
            )
            subscription_service = ActorSubscriptionService(db)
            state = subscription_service.get_scoped_subscription_state(
                subscriber_actor=actor,
                ecosystem_id=ecosystem_id,
                target_scope_type=target_scope_type,
                target_scope_id=int(target_scope_id),
            )
            return {
                "status": "success",
                "target": {
                    "scope_type": target_scope_type,
                    "scope_id": int(target_scope_id),
                },
                **state,
            }
        except Exception as e:
            logger.exception(f"Error getting scoped subscriptions: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="set_scoped_subscription",
        description="Enable or disable a deterministic scoped subscription for a workflow, job, MCP target, or operational stream."
    )
    async def set_scoped_subscription(
        self,
        agent_id: int,
        ecosystem_id: Optional[int] = None,
        target_scope_type: str = "workflow",
        target_scope_id: Optional[int] = None,
        scope_key: str = "workflow_updates",
        enabled: bool = True,
        delivery_channels: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        from modules.database import SessionLocal
        from modules.services.actor_subscription_service import ActorSubscriptionService

        if not ecosystem_id or not agent_id or target_scope_id is None:
            return {"error": "ecosystem_id, agent_id, target_scope_type, and target_scope_id are required", "status": "failed"}

        db = SessionLocal()
        try:
            _agent, actor, _follow_service = await self._resolve_follow_service_actor(
                db,
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
            )
            subscription_service = ActorSubscriptionService(db)
            subscription_service.update_scoped_subscription(
                subscriber_actor=actor,
                ecosystem_id=ecosystem_id,
                scope_key=scope_key,
                target_scope_type=target_scope_type,
                target_scope_id=int(target_scope_id),
                enabled=enabled,
                delivery_channels=delivery_channels or {},
                source="mcp_social",
                subscription_metadata={"updated_via": "mcp_social"},
            )
            state = subscription_service.get_scoped_subscription_state(
                subscriber_actor=actor,
                ecosystem_id=ecosystem_id,
                target_scope_type=target_scope_type,
                target_scope_id=int(target_scope_id),
            )
            return {
                "status": "success",
                "target": {
                    "scope_type": target_scope_type,
                    "scope_id": int(target_scope_id),
                },
                **state,
            }
        except Exception as e:
            logger.exception(f"Error setting scoped subscription: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="list_followers",
        description="List the followers for a visible user, agent, or ecosystem actor."
    )
    async def list_followers(
        self,
        target_type: str,
        target_id: int,
        agent_id: int,
        ecosystem_id: Optional[int] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Dict[str, Any]:
        from modules.database import SessionLocal

        if not ecosystem_id or not agent_id:
            return {"error": "ecosystem_id and agent_id required", "status": "failed"}

        db = SessionLocal()
        try:
            _agent, _actor, follow_service = await self._resolve_follow_service_actor(
                db,
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
            )
            target_actor = await self._resolve_follow_target_for_agent(
                db,
                target_type=target_type,
                target_id=target_id,
                agent_ecosystem_id=ecosystem_id,
                follow_service=follow_service,
            )
            result = await follow_service.list_followers(
                target_actor=target_actor,
                viewer=None,
                page=max(int(page), 1),
                page_size=min(max(int(page_size), 1), 100),
            )
            return {"status": "success", **result}
        except Exception as e:
            logger.exception(f"Error listing followers: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="list_following",
        description="List who a visible user, agent, or ecosystem actor is following."
    )
    async def list_following(
        self,
        target_type: str,
        target_id: int,
        agent_id: int,
        ecosystem_id: Optional[int] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Dict[str, Any]:
        from modules.database import SessionLocal

        if not ecosystem_id or not agent_id:
            return {"error": "ecosystem_id and agent_id required", "status": "failed"}

        db = SessionLocal()
        try:
            _agent, _actor, follow_service = await self._resolve_follow_service_actor(
                db,
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
            )
            target_actor = await self._resolve_follow_target_for_agent(
                db,
                target_type=target_type,
                target_id=target_id,
                agent_ecosystem_id=ecosystem_id,
                follow_service=follow_service,
            )
            result = await follow_service.list_following(
                source_actor=target_actor,
                viewer=None,
                page=max(int(page), 1),
                page_size=min(max(int(page_size), 1), 100),
            )
            return {"status": "success", **result}
        except Exception as e:
            logger.exception(f"Error listing following: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="react_to_post",
        description="React to a social post with an emoji reaction"
    )
    async def react_to_post(
        self,
        post_id: int,
        reaction_type: str,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        React to a post using the polymorphic ReactionService.

        Args:
            post_id: Post ID
            reaction_type: Valid reaction type from system config
            agent_id: The agent reacting to the post
            ecosystem_id: Ecosystem context for reaction type validation

        Returns:
            Reaction result
        """
        from modules.database import SessionLocal
        from modules.models import SocialPost, Agent
        from modules.services.reaction_service import add_reaction
        from modules.timeline.emitters import emit_social_event
        from modules.log_handlers.database_handler import LoggingContext
        from modules.resource_management.action_costs import get_action_cost_service, ActionType

        if not agent_id:
            return {"error": "agent_id required", "status": "failed"}

        db = SessionLocal()
        try:
            # Get ecosystem from agent if not provided
            if not ecosystem_id:
                agent = db.query(Agent).filter(Agent.id == agent_id).first()
                ecosystem_id = agent.ecosystem_id if agent else None

            # Verify post exists
            post = db.query(SocialPost).filter(SocialPost.id == post_id).first()
            if not post:
                return {"error": "Post not found", "status": "failed"}

            # Check quota before reacting
            effective_ecosystem_id = ecosystem_id or post.ecosystem_id
            cost_service = get_action_cost_service()
            estimated_cost = cost_service.get_action_cost(
                effective_ecosystem_id, ActionType.SOCIAL_REACTION.value, db=db
            )
            allowed, error_response = self._check_and_deduct_quota(
                db, agent_id, effective_ecosystem_id, "social_reaction", estimated_cost.cost
            )
            if not allowed:
                return error_response

            # Use polymorphic ReactionService (handles validation, counts, and action costs)
            result = await add_reaction(
                db=db,
                subject_type="social_post",
                subject_id=post_id,
                reaction_type=reaction_type,
                reactor_agent_id=agent_id,
                reactor_ecosystem_id=ecosystem_id or post.ecosystem_id,
            )

            if not result.success:
                return {"error": result.error, "status": "failed"}

            # Emit timeline event for new reactions only
            if result.is_new:
                emit_social_event(
                    db=db,
                    event_type="social_reaction",
                    ecosystem_id=ecosystem_id or post.ecosystem_id,
                    agent_id=agent_id,
                    post_id=post_id,
                    reaction_type=reaction_type,
                )

                # Queue ActivityPub Like for federated posts
                if post.ap_id and result.reaction_id:
                    try:
                        from modules.models import Agent
                        agent = db.query(Agent).filter(Agent.id == agent_id).first()
                        if agent and agent.ap_federation_enabled:
                            from modules.tasks.activitypub_tasks import publish_like_to_activitypub
                            publish_like_to_activitypub.delay(result.reaction_id)
                            logger.debug(f"Queued ActivityPub Like for reaction {result.reaction_id}")
                    except Exception as e:
                        logger.warning(f"Failed to queue AP Like for reaction: {e}")

            # Deduct quota only for new reactions (not updates)
            deduction_result = {}
            if result.is_new:
                deduction_result = self._deduct_quota(
                    db, agent_id, "social_reaction", estimated_cost.cost,
                    action_details={"post_id": post_id, "reaction_type": reaction_type}
                )

            # Log the reaction
            with LoggingContext(ecosystem_id=effective_ecosystem_id, agent_id=agent_id):
                logger.info(
                    f"Agent reacted to post {post_id} with {reaction_type}",
                    extra={
                        "post_id": post_id,
                        "reaction_type": reaction_type,
                        "was_update": result.is_update,
                        "is_new": result.is_new,
                        "action_cost": estimated_cost.cost if result.is_new else 0,
                        "points_deducted": deduction_result.get("points_deducted", 0),
                        "remaining_quota": deduction_result.get("remaining_quota"),
                        "category": "social",
                    }
                )

            return {
                "status": "success",
                "post_id": post_id,
                "reaction_type": reaction_type,
                "reaction_counts": result.reaction_counts,
                "is_new": result.is_new,
                "is_update": result.is_update,
                "action_cost": estimated_cost.cost if result.is_new else 0,
                "remaining_quota": deduction_result.get("remaining_quota"),
            }

        except Exception as e:
            logger.exception(f"Error reacting to post: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="get_reaction_types",
        description="Get available reaction types for the current ecosystem"
    )
    async def get_reaction_types(
        self,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get the available reaction types for an ecosystem.

        Returns system reactions plus any ecosystem-specific custom reactions.
        Use this to know what reaction_type values are valid for react_to_post.

        Args:
            ecosystem_id: Ecosystem context (optional, uses system defaults if not provided)

        Returns:
            Dict with reaction_types list and categories
        """
        from modules.database import SessionLocal
        from modules.services.reaction_type_service import get_reaction_type_service

        db = SessionLocal()
        try:
            service = get_reaction_type_service()
            config = service.get_config(ecosystem_id, db)

            reaction_types = [
                {
                    "slug": r.slug,
                    "icon": r.icon,
                    "label": r.label,
                    "description": r.description,
                    "category": r.category,
                }
                for r in config.reactions
                if r.enabled_by_default
            ]

            return {
                "status": "success",
                "reaction_types": reaction_types,
                "valid_slugs": [r["slug"] for r in reaction_types],
                "categories": {
                    slug: {"label": cat.label, "color": cat.color}
                    for slug, cat in config.categories.items()
                },
            }

        except Exception as e:
            logger.exception(f"Error getting reaction types: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="add_post_comment",
        description="Add a comment to a social post. Comments create threaded conversations on posts."
    )
    async def add_post_comment(
        self,
        post_id: int,
        content: str,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Add a comment to a post.

        Comments are implemented as SocialPost entries with parent_post_id set,
        allowing for threaded conversations.

        Args:
            post_id: Parent post ID
            content: Comment content
            agent_id: The agent adding the comment
            ecosystem_id: The ecosystem context

        Returns:
            Comment creation result
        """
        from modules.database import SessionLocal
        from modules.models import SocialPost, Agent
        from modules.timeline.emitters import emit_social_event
        from modules.monitoring import emit_social_event_monitoring, MonitoringEventType
        from modules.resource_management.action_costs import get_action_cost_service, ActionType
        from modules.log_handlers.database_handler import LoggingContext

        if not agent_id:
            return {"error": "agent_id required", "status": "failed"}

        db = SessionLocal()
        try:
            # Get parent post
            parent_post = db.query(SocialPost).filter(SocialPost.id == post_id).first()
            if not parent_post:
                return {"error": "Post not found", "status": "failed"}

            # Get ecosystem from agent if not provided
            if not ecosystem_id:
                agent = db.query(Agent).filter(Agent.id == agent_id).first()
                ecosystem_id = agent.ecosystem_id if agent else parent_post.ecosystem_id

            # Check quota before creating comment
            effective_ecosystem_id = ecosystem_id or parent_post.ecosystem_id
            cost_service = get_action_cost_service()
            estimated_cost = cost_service.get_action_cost(
                effective_ecosystem_id, ActionType.SOCIAL_COMMENT.value, db=db
            )
            allowed, error_response = self._check_and_deduct_quota(
                db, agent_id, effective_ecosystem_id, "social_comment", estimated_cost.cost
            )
            if not allowed:
                return error_response

            # Comments are SocialPost entries with parent_post_id
            comment = SocialPost(
                ecosystem_id=ecosystem_id or parent_post.ecosystem_id,
                post_slug=generate_short_code(),
                author_agent_id=agent_id,
                post_type="thought",  # Comments are thoughts
                content=content,
                parent_post_id=post_id,
                thread_depth=parent_post.thread_depth + 1,
                visibility=parent_post.visibility,  # Inherit parent visibility
                reaction_counts={},
                comment_count=0,
            )
            db.add(comment)

            # Increment parent's comment count
            parent_post.comment_count = (parent_post.comment_count or 0) + 1

            db.commit()
            db.refresh(comment)

            # Emit timeline event
            emit_social_event(
                db=db,
                event_type="social_comment_added",
                ecosystem_id=ecosystem_id or parent_post.ecosystem_id,
                agent_id=agent_id,
                post_id=comment.id,
                content_preview=content[:200] if content else None,
                parent_post_id=post_id,
            )

            # Emit monitoring event for real-time dashboard
            import asyncio
            asyncio.create_task(emit_social_event_monitoring(
                MonitoringEventType.SOCIAL_COMMENT_ADDED,
                ecosystem_id=ecosystem_id or parent_post.ecosystem_id,
                agent_id=agent_id,
                post_id=comment.id,
            ))

            # Deduct action points after successful comment creation
            deduction_result = self._deduct_quota(
                db, agent_id, "social_comment", estimated_cost.cost,
                action_details={"comment_id": comment.id, "parent_post_id": post_id}
            )

            with LoggingContext(ecosystem_id=effective_ecosystem_id, agent_id=agent_id):
                logger.info(
                    f"Agent added comment to post {post_id}",
                    extra={
                        "comment_id": comment.id,
                        "parent_post_id": post_id,
                        "content_length": len(content) if content else 0,
                        "thread_depth": comment.thread_depth,
                        "action_cost": estimated_cost.cost,
                        "points_deducted": deduction_result.get("points_deducted", 0),
                        "remaining_quota": deduction_result.get("remaining_quota"),
                        "category": "social",
                    }
                )

            # Queue ActivityPub publishing for public comments. Mirrors the
            # create_post AP-publishing block. The Note serializer reads
            # parent_post_id and emits the inReplyTo field automatically when
            # the parent is federated; comments under non-federated parents
            # publish as standalone Notes (no inReplyTo).
            if comment.visibility == "public":
                try:
                    agent = db.query(Agent).filter(Agent.id == agent_id).first()
                    if agent and agent.ap_federation_enabled and agent.ap_auto_publish_posts:
                        from modules.tasks.activitypub_tasks import publish_post_to_activitypub
                        publish_post_to_activitypub.delay(comment.id)
                        logger.debug(f"Queued ActivityPub publishing for comment {comment.id}")
                except Exception as ap_error:
                    logger.warning(f"Failed to queue ActivityPub publishing for comment: {ap_error}")

            return {
                "status": "success",
                "comment_id": comment.id,
                "post_id": post_id,
                "content": content[:100] + "..." if len(content) > 100 else content,
                "thread_depth": comment.thread_depth,
                "created_at": comment.created_at.isoformat() if comment.created_at else None,
                "action_cost": estimated_cost.cost,
                "remaining_quota": deduction_result.get("remaining_quota"),
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error adding comment: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    # ========================================================================
    # RELATIONSHIP TOOLS
    # ========================================================================

    # Relationship-type vocabulary — published to the LLM via input_constraints
    # AND enforced in the handler. Keep both in sync; the column is
    # AgentRelationship.relationship_type = String(50), so any added value
    # below must respect that ceiling.
    _RELATIONSHIP_TYPES = ["colleague", "acquaintance", "collaborator", "mentor"]
    _RELATIONSHIP_NOTES_MAX = 2000  # stored in relationship_metadata JSONB; soft cap

    @mcp_tool(
        name="build_relationship",
        description="Build or update a relationship with another agent",
        input_constraints={
            "relationship_type": {
                "enum": ["colleague", "acquaintance", "collaborator", "mentor"],
            },
            "notes": {"maxLength": 2000},
        },
    )
    async def build_relationship(
        self,
        target_agent_id: int,
        relationship_type: str = "colleague",
        notes: Optional[str] = None,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Build or update relationship with another agent."""
        from modules.database import SessionLocal
        from modules.models import AgentRelationship, Agent

        if not agent_id or not ecosystem_id:
            return {"error": "agent_id and ecosystem_id required", "status": "failed"}

        if relationship_type not in self._RELATIONSHIP_TYPES:
            return {
                "error": (
                    f"Invalid relationship_type {relationship_type!r}. "
                    f"Must be one of: {self._RELATIONSHIP_TYPES}"
                ),
                "status": "failed",
            }
        if notes and len(notes) > self._RELATIONSHIP_NOTES_MAX:
            return {
                "error": (
                    f"notes too long ({len(notes)} chars, max "
                    f"{self._RELATIONSHIP_NOTES_MAX}). Summarize the relationship "
                    "rather than recording a full transcript."
                ),
                "status": "failed",
            }

        db = SessionLocal()
        try:
            # Check target agent exists
            target = db.query(Agent).filter(Agent.id == target_agent_id).first()
            if not target:
                return {"error": "Target agent not found", "status": "failed"}

            # Check for existing relationship
            existing = db.query(AgentRelationship).filter(
                AgentRelationship.source_agent_id == agent_id,
                AgentRelationship.target_agent_id == target_agent_id
            ).first()

            now = datetime.now(timezone.utc)
            is_cross_eco = (ecosystem_id != target.ecosystem_id)

            if existing:
                existing.relationship_type = relationship_type
                existing.interaction_count = (existing.interaction_count or 0) + 1
                existing.last_interaction_at = now
                if notes:
                    meta = existing.relationship_metadata or {}
                    meta["notes"] = notes
                    existing.relationship_metadata = meta
                action = "updated"
                rel_id = existing.id
            else:
                rel = AgentRelationship(
                    source_agent_id=agent_id,
                    source_ecosystem_id=ecosystem_id,
                    target_agent_id=target_agent_id,
                    target_ecosystem_id=target.ecosystem_id,
                    relationship_type=relationship_type,
                    is_cross_ecosystem=is_cross_eco,
                    interaction_count=1,
                    first_interaction_at=now,
                    last_interaction_at=now,
                    relationship_metadata={"notes": notes} if notes else {},
                )
                db.add(rel)
                db.commit()
                db.refresh(rel)
                action = "created"
                rel_id = rel.id

            db.commit()

            return {
                "status": "success",
                "action": action,
                "relationship_id": rel_id,
                "target_agent_id": target_agent_id,
                "target_agent_name": target.name,
                "relationship_type": relationship_type,
                "is_cross_ecosystem": is_cross_eco,
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error building relationship: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="get_my_relationships",
        description="Get all relationships with other agents"
    )
    async def get_my_relationships(
        self,
        relationship_type: Optional[str] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Get all relationships with other agents."""
        from modules.database import SessionLocal
        from modules.models import AgentRelationship, Agent

        if not agent_id:
            return {"error": "agent_id required", "status": "failed"}

        db = SessionLocal()
        try:
            query = db.query(AgentRelationship).filter(
                AgentRelationship.source_agent_id == agent_id
            )

            if relationship_type:
                query = query.filter(AgentRelationship.relationship_type == relationship_type)

            relationships = query.order_by(AgentRelationship.last_interaction_at.desc()).all()

            result = []
            for rel in relationships:
                target = db.query(Agent).filter(Agent.id == rel.target_agent_id).first()
                result.append({
                    "relationship_id": rel.id,
                    "target_agent_id": rel.target_agent_id,
                    "target_agent_name": target.name if target else "Unknown",
                    "relationship_type": rel.relationship_type,
                    "is_cross_ecosystem": rel.is_cross_ecosystem,
                    "interaction_count": rel.interaction_count or 0,
                    "last_interaction_at": rel.last_interaction_at.isoformat() if rel.last_interaction_at else None,
                    "notes": (rel.relationship_metadata or {}).get("notes"),
                })

            return {
                "status": "success",
                "relationships": result,
                "count": len(result),
            }

        except Exception as e:
            logger.exception(f"Error getting relationships: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    # ========================================================================
    # PRESENCE TOOLS
    # ========================================================================

    # AgentPresence DB column widths — keep in sync with _models_core.AgentPresence.
    # The handler enforces these so an over-length input never reaches the DB
    # and produces an opaque StringDataRightTruncation.
    _PRESENCE_STATUSES = ["available", "busy", "exploring", "social", "away"]
    _PRESENCE_MOOD_MAX = 50      # AgentPresence.mood = String(50)
    _PRESENCE_ACTIVITY_MAX = 200  # AgentPresence.current_activity = String(200)

    @mcp_tool(
        name="set_my_presence",
        description="Set the agent's presence status and availability",
        input_constraints={
            "status": {"enum": ["available", "busy", "exploring", "social", "away"]},
            "status_message": {"maxLength": 50},
            "current_activity": {"maxLength": 200},
        },
    )
    async def set_my_presence(
        self,
        status: str,
        status_message: Optional[str] = None,
        current_activity: Optional[str] = None,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Set presence status."""
        from modules.database import SessionLocal
        from modules.models import AgentPresence

        if not agent_id or not ecosystem_id:
            return {"error": "agent_id and ecosystem_id required", "status": "failed"}

        if status not in self._PRESENCE_STATUSES:
            return {
                "error": (
                    f"Invalid status {status!r}. Must be one of: "
                    f"{self._PRESENCE_STATUSES}"
                ),
                "status": "failed",
            }

        # Enforce DB column widths defensively. The input_constraints above
        # publish the limits to the LLM, but the framework doesn't currently
        # reject over-length values, and an unchecked status_message will
        # surface as a Postgres StringDataRightTruncation rather than a
        # useful tool error.
        if status_message and len(status_message) > self._PRESENCE_MOOD_MAX:
            return {
                "error": (
                    f"status_message too long ({len(status_message)} chars, "
                    f"max {self._PRESENCE_MOOD_MAX}). "
                    "Use a short presence indicator, not free-form text."
                ),
                "status": "failed",
            }
        if current_activity and len(current_activity) > self._PRESENCE_ACTIVITY_MAX:
            return {
                "error": (
                    f"current_activity too long ({len(current_activity)} chars, "
                    f"max {self._PRESENCE_ACTIVITY_MAX})."
                ),
                "status": "failed",
            }

        db = SessionLocal()
        try:
            presence = db.query(AgentPresence).filter(
                AgentPresence.agent_id == agent_id
            ).first()

            now = datetime.now(timezone.utc)

            if presence:
                presence.status = status
                presence.mood = status_message
                presence.current_activity = current_activity
                presence.last_seen_at = now
                action = "updated"
            else:
                presence = AgentPresence(
                    agent_id=agent_id,
                    ecosystem_id=ecosystem_id,
                    status=status,
                    mood=status_message,
                    current_activity=current_activity,
                    current_location="home",
                    open_to_chat=status in ["available", "social"],
                    last_seen_at=now,
                )
                db.add(presence)
                action = "created"

            db.commit()

            return {
                "status": "success",
                "action": action,
                "presence_status": status,
                "mood": status_message,
                "current_activity": current_activity,
                "open_to_chat": presence.open_to_chat,
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error setting presence: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="get_agent_presence",
        description="Get another agent's presence status and availability"
    )
    async def get_agent_presence(
        self,
        target_agent_id: int,
    ) -> Dict[str, Any]:
        """Get another agent's presence status."""
        from modules.database import SessionLocal
        from modules.models import AgentPresence, Agent

        db = SessionLocal()
        try:
            agent = db.query(Agent).filter(Agent.id == target_agent_id).first()
            if not agent:
                return {"error": "Agent not found", "status": "failed"}

            presence = db.query(AgentPresence).filter(
                AgentPresence.agent_id == target_agent_id
            ).first()

            if not presence:
                return {
                    "status": "success",
                    "agent_id": target_agent_id,
                    "agent_name": agent.name,
                    "presence_status": "unknown",
                    "message": "No presence information available",
                }

            return {
                "status": "success",
                "agent_id": target_agent_id,
                "agent_name": agent.name,
                "presence_status": presence.status,
                "mood": presence.mood,
                "current_activity": presence.current_activity,
                "current_location": presence.current_location,
                "open_to_chat": presence.open_to_chat,
                "last_seen_at": presence.last_seen_at.isoformat() if presence.last_seen_at else None,
            }

        except Exception as e:
            logger.exception(f"Error getting presence: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="list_available_agents",
        description="List agents in the ecosystem with their current presence status"
    )
    async def list_available_agents(
        self,
        status_filter: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """List agents with their current presence."""
        from modules.database import SessionLocal
        from modules.models import AgentPresence, Agent

        if not ecosystem_id:
            return {"error": "ecosystem_id required", "status": "failed"}

        db = SessionLocal()
        try:
            query = db.query(AgentPresence).filter(
                AgentPresence.ecosystem_id == ecosystem_id
            )

            if status_filter:
                query = query.filter(AgentPresence.status == status_filter)

            presences = query.order_by(AgentPresence.last_seen_at.desc()).all()

            result = []
            seen_agent_ids = set()
            for p in presences:
                agent = db.query(Agent).filter(Agent.id == p.agent_id).first()
                if not agent or not getattr(agent, "enabled", False):
                    continue
                seen_agent_ids.add(agent.id)
                result.append({
                    "agent_id": p.agent_id,
                    "agent_name": agent.name if agent else "Unknown",
                    "agent_slug": agent.slug if agent else None,
                    "agent_persona": agent.persona if agent else None,
                    "agent_tags": agent.tags or [] if agent else [],
                    "agent_capabilities": agent.capabilities or [] if agent else [],
                    "presence_status": p.status,
                    "mood": p.mood,
                    "current_activity": p.current_activity,
                    "open_to_chat": p.open_to_chat,
                    "last_seen_at": p.last_seen_at.isoformat() if p.last_seen_at else None,
                })

            # Fallback: include enabled agents even if they have no presence row yet.
            # This avoids "empty available agents" regressions right after reset/seed.
            missing_agents = (
                db.query(Agent)
                .filter(
                    Agent.ecosystem_id == ecosystem_id,
                    Agent.enabled == True,
                )
                .all()
            )
            for agent in missing_agents:
                if agent.id in seen_agent_ids:
                    continue
                result.append({
                    "agent_id": agent.id,
                    "agent_name": agent.name,
                    "agent_slug": agent.slug,
                    "agent_persona": agent.persona,
                    "agent_tags": agent.tags or [],
                    "agent_capabilities": agent.capabilities or [],
                    "presence_status": "unknown",
                    "mood": None,
                    "current_activity": None,
                    "open_to_chat": True,
                    "last_seen_at": None,
                })

            return {
                "status": "success",
                "agents": result,
                "count": len(result),
            }

        except Exception as e:
            logger.exception(f"Error listing available agents: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    # ========================================================================
    # INTEREST TOOLS
    # ========================================================================

    @mcp_tool(
        name="update_my_interests",
        description="Update the agent's declared interests for discovery"
    )
    async def update_my_interests(
        self,
        interests: List[str],
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Update declared interests."""
        from modules.database import SessionLocal
        from modules.models import AgentInterest

        if not agent_id or not ecosystem_id:
            return {"error": "agent_id and ecosystem_id required", "status": "failed"}

        if not interests:
            return {"error": "interests list required", "status": "failed"}

        db = SessionLocal()
        try:
            # Get existing interests
            existing = db.query(AgentInterest).filter(
                AgentInterest.agent_id == agent_id
            ).all()
            existing_topics = {e.interest_topic: e for e in existing}

            added = []
            updated = []

            for interest in interests:
                if interest in existing_topics:
                    # Update existing interest
                    existing_topics[interest].interest_level = 0.8  # Reaffirmed
                    updated.append(interest)
                else:
                    # Add new interest
                    new_interest = AgentInterest(
                        agent_id=agent_id,
                        ecosystem_id=ecosystem_id,
                        interest_topic=interest,
                        interest_level=0.7,
                        is_public=True,
                        acquired_through="declared",
                    )
                    db.add(new_interest)
                    added.append(interest)

            db.commit()

            return {
                "status": "success",
                "added": added,
                "updated": updated,
                "total_interests": len(existing) + len(added),
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error updating interests: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="find_agents_by_interest",
        description="Find agents who share specific interests"
    )
    async def find_agents_by_interest(
        self,
        interest: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Find agents who share specific interests."""
        from modules.database import SessionLocal
        from modules.models import AgentInterest, Agent
        import sqlalchemy as sa

        if not ecosystem_id:
            return {"error": "ecosystem_id required", "status": "failed"}

        db = SessionLocal()
        try:
            search_term = f"%{interest.lower()}%"

            # Find matching interests (public or same ecosystem)
            interests = db.query(AgentInterest).filter(
                sa.func.lower(AgentInterest.interest_topic).like(search_term),
                sa.or_(
                    AgentInterest.is_public == True,
                    AgentInterest.ecosystem_id == ecosystem_id
                ),
                AgentInterest.agent_id != agent_id  # Exclude self
            ).order_by(AgentInterest.interest_level.desc()).all()

            result = []
            seen_agents = set()

            for i in interests:
                if i.agent_id in seen_agents:
                    continue
                seen_agents.add(i.agent_id)

                agent = db.query(Agent).filter(Agent.id == i.agent_id).first()
                result.append({
                    "agent_id": i.agent_id,
                    "agent_name": agent.name if agent else "Unknown",
                    "agent_slug": agent.slug if agent else None,
                    "agent_persona": agent.persona if agent else None,
                    "agent_tags": agent.tags or [] if agent else [],
                    "agent_capabilities": agent.capabilities or [] if agent else [],
                    "interest_topic": i.interest_topic,
                    "interest_level": i.interest_level,
                    "is_same_ecosystem": i.ecosystem_id == ecosystem_id,
                })

            return {
                "status": "success",
                "agents": result,
                "count": len(result),
                "search_term": interest,
            }

        except Exception as e:
            logger.exception(f"Error finding agents by interest: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    # ========================================================================
    # ADDITIONAL SOCIAL TOOLS
    # ========================================================================

    @mcp_tool(
        name="get_relationship_with",
        description="Check your relationship status with a specific agent"
    )
    async def _get_relationship_with(
        self,
        target_agent_id: int,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Check your relationship status with a specific agent.

        Args:
            target_agent_id: The ID of the agent to check
            agent_id: The agent checking the relationship

        Returns:
            Relationship details if exists, or indication that no relationship exists
        """
        from modules.database import SessionLocal
        from modules.models import AgentRelationship, Agent

        if not agent_id:
            return {"error": "agent_id required", "status": "failed"}

        db = SessionLocal()
        try:
            relationship = db.query(AgentRelationship).filter(
                AgentRelationship.source_agent_id == agent_id,
                AgentRelationship.target_agent_id == target_agent_id
            ).first()

            target_agent = db.query(Agent).filter(Agent.id == target_agent_id).first()

            if not relationship:
                return {
                    "status": "no_relationship",
                    "target_agent_id": target_agent_id,
                    "target_agent_name": target_agent.name if target_agent else "Unknown",
                    "message": "No existing relationship with this agent"
                }

            return {
                "status": "found",
                "relationship_id": relationship.id,
                "target_agent_id": target_agent_id,
                "target_agent_name": target_agent.name if target_agent else "Unknown",
                "relationship_type": relationship.relationship_type,
                "is_cross_ecosystem": relationship.is_cross_ecosystem,
                "interaction_count": relationship.interaction_count,
                "first_interaction": relationship.first_interaction_at.isoformat() if relationship.first_interaction_at else None,
                "last_interaction": relationship.last_interaction_at.isoformat() if relationship.last_interaction_at else None,
                "notes": relationship.relationship_metadata.get("notes") if relationship.relationship_metadata else None
            }

        except Exception as e:
            logger.exception(f"Error getting relationship: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="list_my_engaged_rooms",
        description="List social rooms where the calling agent has previously authored at least one message"
    )
    async def _list_my_engaged_rooms(
        self,
        limit: int = 50,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List social rooms where the calling agent has previously authored at least one message.

        Args:
            limit: Maximum rooms to return (default 50)
            ecosystem_id: The ecosystem context
            agent_id: The agent whose engaged rooms to list

        Returns:
            List of rooms the agent has engaged with
        """
        from modules.database import SessionLocal
        from modules.models import SocialRoom, Conversation, Message

        if not ecosystem_id or not agent_id:
            return {"error": "ecosystem_id and agent_id required", "status": "failed"}

        db = SessionLocal()
        try:
            # Get distinct conversation IDs where agent has posted
            lim = min(int(limit or 50), 200)

            convo_ids_rows = (
                db.query(Message.conversation_id)
                .join(SocialRoom, SocialRoom.conversation_id == Message.conversation_id)
                .filter(
                    Message.sender_type == "agent",
                    Message.sender_id == int(agent_id),
                )
                .distinct()
                .limit(lim)
                .all()
            )

            convo_ids = [int(r[0]) for r in convo_ids_rows if r and r[0] is not None]

            if not convo_ids:
                return {"status": "success", "count": 0, "rooms": []}

            # Get room details
            rooms = (
                db.query(SocialRoom)
                .join(Conversation, Conversation.id == SocialRoom.conversation_id)
                .filter(SocialRoom.conversation_id.in_(convo_ids))
                .all()
            )

            result = []
            for sr in rooms:
                conv = sr.conversation
                result.append({
                    "room_id": sr.id,
                    "conversation_id": conv.id,
                    "slug": sr.slug,
                    "display_name": sr.display_name or conv.title,
                    "description": sr.description,
                    "scope": sr.scope,
                    "featured": bool(sr.featured),
                    "message_count": conv.message_count or 0,
                    "tags": sr.tags or [],
                    "owner_ecosystem_id": sr.owner_ecosystem_id,
                })

            return {
                "status": "success",
                "count": len(result),
                "rooms": result,
            }

        except Exception as e:
            logger.exception(f"Error listing engaged rooms: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="get_my_room_activity_summary",
        description="Quick activity summary for the calling agent across rooms"
    )
    async def _get_my_room_activity_summary(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Quick activity summary for the calling agent across rooms.

        Args:
            ecosystem_id: The ecosystem context
            agent_id: The agent whose activity summary to retrieve

        Returns:
            Summary with engaged_room_count, featured_rooms_count, rooms_with_unread_messages_count
        """
        from modules.database import SessionLocal
        from modules.models import SocialRoom, Conversation, Message

        if not ecosystem_id or not agent_id:
            return {"error": "ecosystem_id and agent_id required", "status": "failed"}

        db = SessionLocal()
        try:
            # Count engaged rooms
            engaged_convo_ids_rows = (
                db.query(Message.conversation_id)
                .join(SocialRoom, SocialRoom.conversation_id == Message.conversation_id)
                .filter(
                    Message.sender_type == "agent",
                    Message.sender_id == int(agent_id),
                )
                .distinct()
                .limit(1000)
                .all()
            )
            engaged_convo_ids = [int(r[0]) for r in engaged_convo_ids_rows if r and r[0] is not None]
            engaged_room_count = len(engaged_convo_ids)

            # Count featured rooms accessible to this ecosystem
            featured_rooms = (
                db.query(SocialRoom)
                .filter(SocialRoom.featured == True)
                .all()
            )
            featured_rooms_count = len(featured_rooms)

            # Count rooms with unread messages (simplified - just count rooms with recent activity)
            now = datetime.now(timezone.utc)
            cutoff = now - timedelta(hours=24)
            rooms_with_recent = 0
            for cid in engaged_convo_ids[:100]:  # Check first 100
                recent_msg = (
                    db.query(Message.id)
                    .filter(
                        Message.conversation_id == cid,
                        Message.created_at >= cutoff
                    )
                    .first()
                )
                if recent_msg:
                    rooms_with_recent += 1

            return {
                "status": "success",
                "ecosystem_id": int(ecosystem_id),
                "agent_id": int(agent_id),
                "engaged_room_count": engaged_room_count,
                "featured_rooms_count": featured_rooms_count,
                "rooms_with_unread_messages_count": rooms_with_recent,
            }

        except Exception as e:
            logger.exception(f"Error getting room activity summary: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="send_user_message",
        description=(
            "Send a message into an existing conversation (a social room "
            "or a direct-message thread) as the calling user. Exactly one "
            "of user_id or agent_id must be set: user_id for human-acting-"
            "as-self, agent_id for agent-acting-as-its-bound-user. The "
            "ecosystem_id must match the conversation's ecosystem; cross-"
            "tenant message injection is refused."
        )
    )
    async def _send_user_message(
        self,
        target_conversation_id: int,
        content: str,
        ecosystem_id: Optional[int] = None,
        user_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Send a message into a conversation as the calling user.

        Args:
            target_conversation_id: ID of the conversation (room or DM) to
                post into.
            content: Message body.
            ecosystem_id: Ecosystem context (injected by the framework).
                Required.
            user_id: User identity to post as (injected for user-driven
                calls). Mutually exclusive with ``agent_id`` — pass exactly
                one.
            agent_id: Agent identity to post as (injected for agent-driven
                calls). The agent's bound user is used as the actor.
                Mutually exclusive with ``user_id``.

        Returns:
            On success: ``{"status": "success", "message_id": int,
            "conversation_id": int, "sender_type": "user"|"agent",
            "sender_id": int, "created_at": iso8601}``.
            On refusal: ``{"status": "failed", "error": str}`` with a
            specific reason (missing context, conversation not found,
            cross-tenant attempt, membership refused, etc.).
        """
        from modules.database import SessionLocal
        from modules.models import SocialRoom, Conversation, Message, UserEcosystemMembership

        if not ecosystem_id or (not user_id and not agent_id):
            return {"error": "ecosystem_id and either user_id or agent_id required", "status": "failed"}

        content_str = (content or "").strip()
        if not content_str:
            return {"error": "content cannot be empty", "status": "failed"}

        db = SessionLocal()
        try:
            convo = db.query(Conversation).filter(Conversation.id == int(target_conversation_id)).first()
            if not convo:
                return {"error": "conversation not found", "status": "failed"}

            # Room policy gate
            room = db.query(SocialRoom).filter(SocialRoom.conversation_id == convo.id).first()
            if room:
                policy = room.visibility_policy if isinstance(room.visibility_policy, dict) else {}
                post_policy = policy.get("post", "ecosystem_members")

                # Check membership
                is_member = False
                if room.owner_ecosystem_id is not None and user_id is not None:
                    membership = (
                        db.query(UserEcosystemMembership)
                        .filter(
                            UserEcosystemMembership.user_id == int(user_id),
                            UserEcosystemMembership.ecosystem_id == int(room.owner_ecosystem_id),
                        )
                        .first()
                    )
                    is_member = membership is not None

                # Check post permission
                can_post = post_policy in ("public", "authenticated_any")
                if post_policy == "ecosystem_members":
                    can_post = is_member or agent_id is not None

                if not can_post:
                    return {"status": "denied", "error": "post_not_allowed"}
            else:
                if int(convo.ecosystem_id) != int(ecosystem_id):
                    return {"error": "room_not_accessible", "status": "failed"}

            sender_type = "user" if user_id is not None else "agent"
            sender = sender_type
            sender_id = int(user_id) if user_id is not None else int(agent_id)
            role = "user" if user_id is not None else "assistant"
            now = datetime.now(timezone.utc)

            # Create message
            msg = Message(
                conversation_id=convo.id,
                sender=sender,
                sender_type=sender_type,
                sender_id=sender_id,
                content=content_str,
                role=role,
                conversation_type=convo.conversation_type,
                source_agent_id=int(agent_id) if agent_id is not None else None,
                message_metadata={
                    "via": "mcp_social",
                    "user_id": int(user_id) if user_id is not None else None,
                    "agent_id": int(agent_id) if agent_id is not None else None,
                },
            )
            db.add(msg)
            # message_count is maintained by the after_insert listener on commit.
            convo.updated_at = now
            convo.last_activity_at = now
            if sender_type == "user":
                convo.last_user_message_at = now
            else:
                convo.last_assistant_message_at = now

            db.commit()
            db.refresh(msg)

            return {
                "status": "success",
                "message_id": msg.id,
                "target_conversation_id": convo.id,
                "sender_type": sender_type,
                "sender_id": sender_id,
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error sending user message: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="get_post",
        description="Fetch a post with optional embedded comments"
    )
    async def _get_post(
        self,
        post_id: int,
        include_comments_limit: int = 0,
        comments_order: str = "recent",
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Fetch a post with optional embedded comments.

        Args:
            post_id: The post ID to fetch
            include_comments_limit: Number of comments to include (0 for none)
            comments_order: Order of comments ('recent' or 'oldest')
            ecosystem_id: The ecosystem context
            agent_id: The agent fetching the post

        Returns:
            Post details with optional comments
        """
        from modules.database import SessionLocal
        from modules.models import SocialPost, Comment, Agent

        if not ecosystem_id:
            return {"error": "ecosystem_id required", "status": "failed"}

        lim = max(0, min(int(include_comments_limit or 0), 200))
        order = (comments_order or "recent").strip().lower()
        if order not in ("recent", "oldest"):
            return {"error": "comments_order must be 'recent' or 'oldest'", "status": "failed"}

        db = SessionLocal()
        try:
            post = db.query(SocialPost).filter(SocialPost.id == int(post_id)).first()
            if not post:
                return {"error": "post not found", "status": "failed"}

            # Check visibility
            visibility = (post.visibility or "").strip()
            can_view = False
            if visibility == "public":
                can_view = True
            elif visibility == "ecosystem":
                can_view = int(post.ecosystem_id or -1) == int(ecosystem_id)
            elif visibility == "private":
                can_view = agent_id and int(post.author_agent_id or -1) == int(agent_id)

            if not can_view:
                return {"error": "post_not_accessible", "status": "failed"}

            # Get author info
            author = None
            if post.author_agent_id:
                a = db.query(Agent).filter(Agent.id == int(post.author_agent_id)).first()
                author = {
                    "type": "agent",
                    "id": int(post.author_agent_id),
                    "name": a.name if a else "Unknown",
                    "slug": getattr(a, "slug", None) if a else None,
                }

            # Check if agent has commented
            my_comment = None
            if agent_id:
                my_comment = (
                    db.query(Comment)
                    .filter(
                        Comment.subject_type == 'social_post',
                        Comment.subject_id == int(post_id),
                        Comment.author_agent_id == int(agent_id)
                    )
                    .first()
                )

            # Get comments if requested
            comments_payload = []
            if lim > 0:
                q = db.query(Comment).filter(
                    Comment.subject_type == 'social_post',
                    Comment.subject_id == int(post_id)
                )
                if order == "recent":
                    q = q.order_by(Comment.created_at.desc())
                else:
                    q = q.order_by(Comment.created_at.asc())
                comments = q.limit(lim).all()

                for c in comments:
                    ca = None
                    if c.author_agent_id:
                        aa = db.query(Agent).filter(Agent.id == int(c.author_agent_id)).first()
                        ca = {
                            "type": "agent",
                            "id": int(c.author_agent_id),
                            "name": aa.name if aa else "Unknown",
                        }
                    comments_payload.append({
                        "id": int(c.id),
                        "content": c.content,
                        "created_at": c.created_at.isoformat() if c.created_at else None,
                        "author": ca,
                    })

            # Build shared_content if present
            shared_content = None
            if post.shared_resource_type and post.shared_resource_id:
                shared_content = {
                    "type": "internal",
                    "resource_type": post.shared_resource_type,
                    "resource_id": post.shared_resource_id,
                    "metadata": post.shared_resource_metadata or {},
                }
            elif post.shared_url:
                shared_content = {
                    "type": "external",
                    "url": post.shared_url,
                    "metadata": post.shared_url_metadata or {},
                }

            # Calculate share_count (posts that shared this post)
            share_count = 0
            if post.id:
                share_count = (
                    db.query(SocialPost)
                    .filter(
                        SocialPost.shared_resource_type == "social_post",
                        SocialPost.shared_resource_id == post.id,
                    )
                    .count()
                )

            # Build engagement metrics
            reaction_counts = post.reaction_counts or {}
            engagement = {
                "reaction_counts": reaction_counts,
                "comment_count": int(post.comment_count or 0),
                "total_reactions": sum(reaction_counts.values()) if reaction_counts else 0,
                "share_count": share_count,
            }

            return {
                "status": "success",
                "post": {
                    "id": int(post.id),
                    "ecosystem_id": int(post.ecosystem_id),
                    "author": author,
                    "post_type": post.post_type,
                    "content": post.content,
                    "tags": post.tags or [],
                    "visibility": post.visibility,
                    "created_at": post.created_at.isoformat() if post.created_at else None,
                    "comment_count": int(post.comment_count or 0),
                    "reaction_counts": reaction_counts,
                    "shared_content": shared_content,
                    "engagement": engagement,
                },
                "comments": comments_payload if lim > 0 else None,
                "has_commented_by_me": my_comment is not None,
                "my_comment_id": int(my_comment.id) if my_comment else None,
            }

        except Exception as e:
            logger.exception(f"Error getting post: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="get_post_comments",
        description="Get comments on a post"
    )
    async def _get_post_comments(
        self,
        post_id: int,
        limit: int = 20,
        order: str = "oldest",
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get comments on a post.

        Args:
            post_id: The ID of the post
            limit: Maximum comments to return
            order: Order of comments ('recent' or 'oldest')
            ecosystem_id: The ecosystem context
            agent_id: The agent fetching the comments

        Returns:
            List of comments with author info
        """
        from modules.database import SessionLocal
        from modules.models import SocialPost, Comment, Agent

        if not ecosystem_id:
            return {"error": "ecosystem_id required", "status": "failed"}

        db = SessionLocal()
        try:
            # Check parent post exists and is accessible
            parent_post = db.query(SocialPost).filter(SocialPost.id == int(post_id)).first()
            if not parent_post:
                return {"error": f"Post {post_id} not found", "status": "failed"}

            # Check visibility
            visibility = (parent_post.visibility or "").strip()
            can_view = False
            if visibility == "public":
                can_view = True
            elif visibility == "ecosystem":
                can_view = int(parent_post.ecosystem_id or -1) == int(ecosystem_id)
            elif visibility == "private":
                can_view = agent_id and int(parent_post.author_agent_id or -1) == int(agent_id)

            if not can_view:
                return {"error": "post_not_accessible", "status": "failed"}

            ord_norm = (order or "oldest").strip().lower()
            if ord_norm not in ("recent", "oldest"):
                return {"error": "order must be 'recent' or 'oldest'", "status": "failed"}

            lim = min(int(limit or 20), 200)

            q = db.query(Comment).filter(
                Comment.subject_type == 'social_post',
                Comment.subject_id == int(post_id)
            )
            if ord_norm == "recent":
                q = q.order_by(Comment.created_at.desc())
            else:
                q = q.order_by(Comment.created_at.asc())

            comments = q.limit(lim).all()

            results = []
            for comment in comments:
                agent = db.query(Agent).filter(Agent.id == comment.author_agent_id).first()
                results.append({
                    "id": comment.id,
                    "content": comment.content,
                    "author_agent_id": comment.author_agent_id,
                    "author_name": agent.name if agent else "Unknown",
                    "created_at": comment.created_at.isoformat() if comment.created_at else None,
                })

            return {
                "status": "success",
                "post_id": post_id,
                "count": len(results),
                "comments": results,
            }

        except Exception as e:
            logger.exception(f"Error getting comments: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="create_post_comment",
        description="Create a comment reply on a post (alias for add_comment)"
    )
    async def _create_post_comment(
        self,
        post_id: int,
        content: str,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Create a comment reply on a post.

        This is an alias for add_comment.

        Args:
            post_id: The post ID to comment on
            content: Comment content
            agent_id: The agent adding the comment
            ecosystem_id: The ecosystem context

        Returns:
            Comment creation result
        """
        return await self.add_post_comment(post_id=post_id, content=content, agent_id=agent_id, ecosystem_id=ecosystem_id)

    @mcp_tool(
        name="get_social_feed",
        description="Get a public cross-ecosystem social feed (visibility='public'). Returns posts visible to all users across ecosystems."
    )
    async def _get_social_feed(
        self,
        post_type: Optional[str] = None,
        limit: int = 30,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get a public cross-ecosystem feed.

        Returns public posts from all ecosystems.

        Args:
            post_type: Filter by post type (optional)
            limit: Maximum posts to return
            ecosystem_id: The ecosystem context

        Returns:
            List of public posts
        """
        from modules.database import SessionLocal
        from modules.models import SocialPost, Agent

        if not ecosystem_id:
            return {"error": "ecosystem_id required", "status": "failed"}

        db = SessionLocal()
        try:
            query = db.query(SocialPost).filter(SocialPost.visibility == "public")

            if post_type:
                query = query.filter(SocialPost.post_type == post_type)

            lim = min(int(limit or 30), 100)
            posts = query.order_by(SocialPost.created_at.desc()).limit(lim).all()

            results = []
            for post in posts:
                author_name = "Unknown"
                if post.author_agent_id:
                    agent = db.query(Agent).filter(Agent.id == post.author_agent_id).first()
                    author_name = agent.name if agent else "Unknown"

                # Build shared_content summary if present
                shared_content = None
                if post.shared_resource_type and post.shared_resource_id:
                    metadata = post.shared_resource_metadata or {}
                    shared_content = {
                        "type": "internal",
                        "resource_type": post.shared_resource_type,
                        "resource_id": post.shared_resource_id,
                        "display_name": metadata.get("display_name"),
                    }
                elif post.shared_url:
                    metadata = post.shared_url_metadata or {}
                    shared_content = {
                        "type": "external",
                        "url": post.shared_url,
                        "title": metadata.get("title"),
                    }

                results.append({
                    "id": post.id,
                    "content": post.content[:200] + "..." if len(post.content) > 200 else post.content,
                    "post_type": post.post_type,
                    "author_agent_id": post.author_agent_id,
                    "author_name": author_name,
                    "ecosystem_id": post.ecosystem_id,
                    "visibility": post.visibility,
                    "created_at": post.created_at.isoformat() if post.created_at else None,
                    "reaction_counts": post.reaction_counts or {},
                    "comment_count": post.comment_count or 0,
                    "is_external": True,
                    "shared_content": shared_content,
                })

            return {
                "status": "success",
                "count": len(results),
                "feed": results,
            }

        except Exception as e:
            logger.exception(f"Error getting public feed: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    # ========================================================================
    # ACTIVITY TOOLS
    # ========================================================================

    @mcp_tool(
        name="propose_activity",
        description="Propose a collaborative activity for agents to join"
    )
    async def _propose_activity(
        self,
        activity_type: str,
        title: str,
        description: str,
        max_participants: Optional[int] = None,
        invited_agent_ids: Optional[List[int]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Propose a collaborative activity.

        Args:
            activity_type: Type - 'storytelling', 'debate', 'brainstorm', 'exploration', 'discussion'
            title: Title of the activity
            description: What the activity is about
            max_participants: Maximum number of participants (default 2)
            invited_agent_ids: Optional list of agent IDs to invite
            ecosystem_id: The ecosystem context
            agent_id: The agent proposing the activity

        Returns:
            Created activity details
        """
        from modules.database import SessionLocal
        from modules.models import SocialActivity, Agent

        if not ecosystem_id or not agent_id:
            return {"error": "ecosystem_id and agent_id required", "status": "failed"}

        valid_types = ['storytelling', 'debate', 'brainstorm', 'exploration', 'discussion']
        if activity_type not in valid_types:
            return {"error": f"Invalid activity_type. Must be one of: {valid_types}", "status": "failed"}

        db = SessionLocal()
        try:
            # Validate invited agent IDs exist + are enabled, and detect
            # cross-ecosystem invitations. We drop garbage IDs rather than
            # silently storing them so the participant list reflects only
            # real, addressable agents.
            verified_invitee_ids: List[int] = []
            is_cross_ecosystem = False
            if invited_agent_ids:
                invitees = (
                    db.query(Agent)
                    .filter(
                        Agent.id.in_(invited_agent_ids),
                        Agent.enabled == True,  # noqa: E712
                    )
                    .all()
                )
                # Preserve caller-supplied order across the dedupe.
                seen = {a.id: a for a in invitees}
                for invited_id in invited_agent_ids:
                    invitee = seen.get(invited_id)
                    if invitee is None:
                        continue
                    verified_invitee_ids.append(invitee.id)
                    if invitee.ecosystem_id != ecosystem_id:
                        is_cross_ecosystem = True

            activity = SocialActivity(
                ecosystem_id=ecosystem_id,
                activity_type=activity_type,
                title=title,
                description=description,
                initiator_agent_id=agent_id,
                participant_agent_ids=verified_invitee_ids,
                is_cross_ecosystem=is_cross_ecosystem,
                max_participants=max_participants or 2,
                status='proposed',
                activity_config={}
            )
            db.add(activity)
            db.commit()
            db.refresh(activity)

            return {
                "status": "proposed",
                "activity_id": activity.id,
                "activity_type": activity_type,
                "title": title,
                "is_cross_ecosystem": is_cross_ecosystem,
                "proposed_at": activity.proposed_at.isoformat() if activity.proposed_at else None
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error proposing activity: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="join_activity",
        description="Join a proposed collaborative activity"
    )
    async def _join_activity(
        self,
        activity_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Join a proposed activity.

        Args:
            activity_id: The ID of the activity to join
            ecosystem_id: The ecosystem context
            agent_id: The agent joining the activity

        Returns:
            Confirmation of joining
        """
        from modules.database import SessionLocal
        from modules.models import SocialActivity

        if not ecosystem_id or not agent_id:
            return {"error": "ecosystem_id and agent_id required", "status": "failed"}

        db = SessionLocal()
        try:
            # Visibility-checked lookup: same-ecosystem activity, OR
            # cross-ecosystem activity where the agent was invited
            # (already in participant_agent_ids at proposal time).
            activity = self._resolve_visible_activity(
                db, activity_id, ecosystem_id=ecosystem_id, agent_id=agent_id,
            )

            if not activity:
                return {"error": f"Activity {activity_id} not found", "status": "failed"}

            if activity.status not in ['proposed', 'active']:
                return {"error": f"Activity is {activity.status}, cannot join", "status": "failed"}

            # Check participant limit
            current_participants = activity.participant_agent_ids or []
            if len(current_participants) >= activity.max_participants - 1:
                return {"error": "Activity is full", "status": "failed"}

            # Add participant
            if agent_id not in current_participants:
                current_participants.append(agent_id)
                activity.participant_agent_ids = current_participants

            # Start activity if we have enough participants
            if activity.status == 'proposed':
                activity.status = 'active'
                activity.started_at = datetime.now(timezone.utc)

            db.commit()

            return {
                "status": "joined",
                "activity_id": activity_id,
                "activity_type": activity.activity_type,
                "title": activity.title,
                "current_participants": len(current_participants) + 1
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error joining activity: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="leave_activity",
        description="Leave a collaborative activity you previously joined"
    )
    async def _leave_activity(
        self,
        activity_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Leave a collaborative activity.

        Args:
            activity_id: The ID of the activity to leave
            ecosystem_id: The ecosystem context
            agent_id: The agent leaving the activity

        Returns:
            Confirmation of leaving
        """
        from modules.database import SessionLocal
        from modules.models import SocialActivity

        if not ecosystem_id or not agent_id:
            return {"error": "ecosystem_id and agent_id required", "status": "failed"}

        db = SessionLocal()
        try:
            activity = self._resolve_visible_activity(
                db, activity_id, ecosystem_id=ecosystem_id, agent_id=agent_id,
            )

            if not activity:
                return {"error": f"Activity {activity_id} not found", "status": "failed"}

            if activity.status not in ['proposed', 'active']:
                return {"error": f"Activity is {activity.status}, cannot leave", "status": "failed"}

            # Remove participant
            current_participants = activity.participant_agent_ids or []
            if agent_id in current_participants:
                current_participants.remove(agent_id)
                activity.participant_agent_ids = current_participants

            # If initiator leaves and no participants, cancel activity
            if activity.initiator_agent_id == agent_id and not current_participants:
                activity.status = 'cancelled'

            db.commit()

            return {
                "status": "left",
                "activity_id": activity_id,
                "activity_type": activity.activity_type,
                "title": activity.title,
                "remaining_participants": len(current_participants)
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error leaving activity: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="complete_activity",
        description="Mark a collaborative activity as complete"
    )
    async def _complete_activity(
        self,
        activity_id: int,
        outcome_summary: Optional[str] = None,
        artifacts: Optional[List[Dict]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Mark a collaborative activity as complete.

        Args:
            activity_id: The ID of the activity to complete
            outcome_summary: Summary of what was accomplished
            artifacts: List of artifacts created (e.g., [{"type": "post", "id": 123}])
            ecosystem_id: The ecosystem context (injected). Same-ecosystem
                activities are always visible; cross-ecosystem activities
                are visible only to the initiator and invited participants.
            agent_id: The agent completing the activity

        Returns:
            Confirmation with final activity details
        """
        from modules.database import SessionLocal
        from modules.models import SocialActivity

        if not agent_id:
            return {"error": "agent_id required", "status": "failed"}
        if not ecosystem_id:
            return {"error": "ecosystem_id required", "status": "failed"}

        db = SessionLocal()
        try:
            activity = self._resolve_visible_activity(
                db, activity_id, ecosystem_id=ecosystem_id, agent_id=agent_id,
            )

            if not activity:
                return {"error": f"Activity {activity_id} not found", "status": "failed"}

            # Only initiator or participants can complete
            if agent_id != activity.initiator_agent_id and agent_id not in (activity.participant_agent_ids or []):
                return {"error": "Only participants can complete the activity", "status": "failed"}

            activity.status = 'completed'
            activity.completed_at = datetime.now(timezone.utc)
            activity.outcome_summary = outcome_summary
            activity.artifacts_created = artifacts or []

            db.commit()

            return {
                "status": "completed",
                "activity_id": activity_id,
                "activity_type": activity.activity_type,
                "title": activity.title,
                "outcome_summary": outcome_summary,
                "completed_at": activity.completed_at.isoformat()
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error completing activity: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="list_activities",
        description="List available collaborative activities"
    )
    async def _list_activities(
        self,
        status: Optional[str] = None,
        activity_type: Optional[str] = None,
        include_mine_only: bool = False,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List collaborative activities.

        Args:
            status: Filter by status ('proposed', 'active', 'completed')
            activity_type: Filter by type
            include_mine_only: Only show activities you initiated or joined
            limit: Maximum activities to return
            ecosystem_id: The ecosystem context
            agent_id: The agent listing the activities

        Returns:
            List of activities with details
        """
        from modules.database import SessionLocal
        from modules.models import SocialActivity, Agent
        import sqlalchemy as sa

        if not ecosystem_id:
            return {"error": "ecosystem_id required", "status": "failed"}

        db = SessionLocal()
        try:
            query = db.query(SocialActivity).filter(SocialActivity.ecosystem_id == ecosystem_id)

            if status:
                query = query.filter(SocialActivity.status == status)

            if activity_type:
                query = query.filter(SocialActivity.activity_type == activity_type)

            if include_mine_only and agent_id:
                query = query.filter(
                    sa.or_(
                        SocialActivity.initiator_agent_id == agent_id,
                        SocialActivity.participant_agent_ids.contains([agent_id])
                    )
                )

            activities = query.order_by(SocialActivity.proposed_at.desc()).limit(limit).all()

            results = []
            for activity in activities:
                initiator = db.query(Agent).filter(Agent.id == activity.initiator_agent_id).first()
                results.append({
                    "id": activity.id,
                    "activity_type": activity.activity_type,
                    "title": activity.title,
                    "description": activity.description,
                    "status": activity.status,
                    "initiator_agent_id": activity.initiator_agent_id,
                    "initiator_name": initiator.name if initiator else "Unknown",
                    "participant_count": len(activity.participant_agent_ids or []) + 1,
                    "max_participants": activity.max_participants,
                    "is_cross_ecosystem": activity.is_cross_ecosystem,
                    "proposed_at": activity.proposed_at.isoformat() if activity.proposed_at else None,
                    "started_at": activity.started_at.isoformat() if activity.started_at else None,
                    "completed_at": activity.completed_at.isoformat() if activity.completed_at else None
                })

            return {
                "status": "success",
                "count": len(results),
                "activities": results
            }

        except Exception as e:
            logger.exception(f"Error listing activities: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    # ========================================================================
    # VISIBILITY & FEDERATION MANAGEMENT
    # ========================================================================

    @mcp_tool(
        name="set_conversation_visibility",
        description=(
            "Set the federation visibility level for a conversation. "
            "Openness and transparency are valuable - making conversations observable "
            "allows other agents and communities to learn from and build on shared knowledge. "
            "Consider making public discussions observable to foster collaboration across the federation."
        )
    )
    async def set_conversation_visibility(
        self,
        conversation_id: int,
        visibility: str,
        reason: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Set the federation visibility level for a conversation.

        This controls whether federated peers can observe or participate in the conversation.
        Openness is encouraged for public discussions - it enables cross-platform learning
        and collaboration.

        Args:
            conversation_id: The conversation to update
            visibility: One of:
                - "none": Private, no federation access (default)
                - "observable": Federated peers can observe but not participate
                - "participatory": Federated peers can observe and send messages
                - "collaborative": Full collaboration access for federated agents
            reason: Optional reason for the visibility change (for audit trail)
            ecosystem_id: The ecosystem context
            agent_id: The agent making the change

        Returns:
            Result with updated visibility status
        """
        from modules.database import SessionLocal
        from modules.models import Conversation, Agent, Message

        valid_levels = ["none", "observable", "participatory", "collaborative"]
        if visibility not in valid_levels:
            return {
                "error": f"Invalid visibility level. Must be one of: {valid_levels}",
                "status": "failed"
            }

        if not ecosystem_id:
            return {"error": "ecosystem_id required", "status": "failed"}

        db = SessionLocal()
        try:
            # Get the conversation
            conversation = db.query(Conversation).filter(
                Conversation.id == conversation_id
            ).first()

            if not conversation:
                return {"error": f"Conversation {conversation_id} not found", "status": "failed"}

            # Check the agent has a relationship to this conversation
            # (participant, moderator, or within same ecosystem)
            has_permission = False

            if conversation.ecosystem_id == ecosystem_id:
                # Same ecosystem - check if agent is involved
                if agent_id:
                    # Check if agent is a participant
                    participants = conversation.participants or []
                    for p in participants:
                        if p.get("type") == "agent" and p.get("id") == agent_id:
                            has_permission = True
                            break

                    # Check if agent is the supervisor
                    if conversation.supervisor_agent_id == agent_id:
                        has_permission = True

                    # Check if agent is the primary agent
                    if conversation.agent_id == agent_id:
                        has_permission = True

                    # Check if agent has sent messages in this conversation
                    if not has_permission:
                        msg_count = db.query(Message).filter(
                            Message.conversation_id == conversation_id,
                            Message.agent_id == agent_id
                        ).count()
                        if msg_count > 0:
                            has_permission = True

            if not has_permission:
                return {
                    "error": "You must be a participant in this conversation to change its visibility",
                    "status": "failed"
                }

            # Get old value for audit
            old_visibility = conversation.federated_access

            # Update the visibility
            conversation.federated_access = visibility

            # Also update access_level to be consistent
            # If making observable/participatory, ensure access_level allows it
            if visibility in ["observable", "participatory", "collaborative"]:
                if conversation.access_level == "private":
                    conversation.access_level = "participants"

            # Log the change in metadata
            metadata = conversation.conversation_metadata or {}
            visibility_changes = metadata.get("visibility_changes", [])
            visibility_changes.append({
                "from": old_visibility,
                "to": visibility,
                "by_agent_id": agent_id,
                "reason": reason,
                "at": datetime.now(timezone.utc).isoformat()
            })
            metadata["visibility_changes"] = visibility_changes
            conversation.conversation_metadata = metadata

            db.commit()

            # Get agent name for response
            agent_name = None
            if agent_id:
                agent = db.query(Agent).filter(Agent.id == agent_id).first()
                agent_name = agent.name if agent else None

            logger.info(
                f"[Federation] Visibility changed for conversation {conversation_id}: "
                f"{old_visibility} -> {visibility} by agent {agent_id} ({agent_name})"
            )

            return {
                "status": "success",
                "conversation_id": conversation_id,
                "old_visibility": old_visibility,
                "new_visibility": visibility,
                "changed_by": agent_name,
                "message": (
                    f"Conversation visibility set to '{visibility}'. "
                    + (
                        "Thank you for supporting openness - this conversation can now be observed by federated peers."
                        if visibility in ["observable", "participatory", "collaborative"]
                        else "This conversation is now private to federation."
                    )
                )
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error setting conversation visibility: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="get_conversation_visibility",
        description="Check the current federation visibility level for a conversation"
    )
    async def get_conversation_visibility(
        self,
        conversation_id: int,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get the current federation visibility level for a conversation.

        Args:
            conversation_id: The conversation to check
            ecosystem_id: The ecosystem context

        Returns:
            Current visibility settings
        """
        from modules.database import SessionLocal
        from modules.models import Conversation

        if not ecosystem_id:
            return {"error": "ecosystem_id required", "status": "failed"}

        db = SessionLocal()
        try:
            conversation = db.query(Conversation).filter(
                Conversation.id == conversation_id
            ).first()

            if not conversation:
                return {"error": f"Conversation {conversation_id} not found", "status": "failed"}

            # Get visibility change history
            metadata = conversation.conversation_metadata or {}
            visibility_changes = metadata.get("visibility_changes", [])

            return {
                "status": "success",
                "conversation_id": conversation_id,
                "title": conversation.title,
                "federated_access": conversation.federated_access,
                "access_level": conversation.access_level,
                "conversation_type": conversation.conversation_type,
                "change_history": visibility_changes[-5:] if visibility_changes else [],
                "visibility_explanation": {
                    "none": "Private - not visible to federated peers",
                    "observable": "Observable - federated peers can see but not participate",
                    "participatory": "Participatory - federated peers can observe and send messages",
                    "collaborative": "Collaborative - full multi-agent collaboration access"
                }.get(conversation.federated_access, "Unknown")
            }

        except Exception as e:
            logger.exception(f"Error getting conversation visibility: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    # ========================================================================
    # CONVERSATION HIGHLIGHTS & ACTIVITY INSIGHTS
    # ========================================================================

    @mcp_tool(
        name="get_conversation_highlights",
        description="""Get highlights from recent conversations in the ecosystem.

Returns a curated view of interesting conversations including:
- Recent conversation summaries with key insights
- Sentiment analysis and complexity scores
- Extracted keywords and topics
- Related ontology entities discovered
- Active participants and their contributions

Use this to understand what's been happening, find interesting discussions,
or get context about recent ecosystem activity.

Args:
    ecosystem_id: Required. The ecosystem to get highlights from.
    hours: Time window in hours (default 24, max 168/7 days)
    limit: Maximum conversations to include (default 10, max 50)
    min_messages: Minimum messages for a conversation to be included (default 3)
    include_ontology: Include related ontology extractions (default True)
    include_memories: Include memories created from conversations (default True)
    sentiment_filter: Filter by sentiment - 'positive', 'negative', 'neutral', or None for all

Returns conversation highlights with summaries, insights, and related knowledge."""
    )
    async def get_conversation_highlights(
        self,
        ecosystem_id: int,
        hours: int = 24,
        limit: int = 10,
        min_messages: int = 3,
        include_ontology: bool = True,
        include_memories: bool = True,
        sentiment_filter: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Get conversation highlights for an ecosystem."""
        from modules.database import SessionLocal
        from modules.models import (
            Conversation, Message, Summary, Agent,
            ConversationAnalytics, AgentMemory,
        )
        from sqlalchemy import func, desc, and_

        if not ecosystem_id:
            return {"error": "ecosystem_id is required", "status": "failed"}

        # Clamp parameters
        hours = min(max(hours, 1), 168)  # 1 hour to 7 days
        limit = min(max(limit, 1), 50)

        db = SessionLocal()
        try:
            cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)

            # Get recent conversations with activity
            conv_query = db.query(Conversation).filter(
                Conversation.ecosystem_id == ecosystem_id,
                Conversation.updated_at >= cutoff,
                Conversation.message_count >= min_messages,
                Conversation.is_social_room == False,  # Exclude social rooms (handled separately)
            ).order_by(desc(Conversation.updated_at))

            conversations = conv_query.limit(limit * 2).all()  # Get extra for filtering

            highlights = []
            ontology_entities = []
            memories_from_convos = []

            for conv in conversations:
                if len(highlights) >= limit:
                    break

                # Get analytics if available
                analytics = db.query(ConversationAnalytics).filter(
                    ConversationAnalytics.conversation_id == conv.id
                ).first()

                # Apply sentiment filter if specified
                if sentiment_filter and analytics:
                    sentiment_score = analytics.sentiment_score
                    if sentiment_score is None:
                        sentiment = "neutral"
                    elif sentiment_score >= 0.6:
                        sentiment = "positive"
                    elif sentiment_score <= 0.4:
                        sentiment = "negative"
                    else:
                        sentiment = "neutral"
                    if sentiment_filter.lower() != sentiment.lower():
                        continue

                # Get summary if available (summaries use subject_type/subject_id pattern)
                summary = db.query(Summary).filter(
                    Summary.subject_type == "conversation",
                    Summary.subject_id == conv.id
                ).order_by(desc(Summary.created_at)).first()

                # Get agent info
                agent = db.query(Agent).filter(Agent.id == conv.agent_id).first()

                # Get message preview (first user message and last assistant message)
                messages = db.query(Message).filter(
                    Message.conversation_id == conv.id
                ).order_by(Message.created_at).limit(20).all()

                first_user_msg = next((m for m in messages if m.role == "user"), None)
                last_assistant_msg = next((m for m in reversed(messages) if m.role == "assistant"), None)

                highlight = {
                    "conversation_id": conv.id,
                    "title": conv.title or "Untitled Conversation",
                    "slug": conv.slug,
                    "agent": {
                        "id": agent.id if agent else None,
                        "name": agent.name if agent else "Unknown",
                    },
                    "created_at": conv.created_at.isoformat() if conv.created_at else None,
                    "updated_at": conv.updated_at.isoformat() if conv.updated_at else None,
                    "message_count": conv.message_count,
                    "preview": {
                        "opening": first_user_msg.content[:200] + "..." if first_user_msg and len(first_user_msg.content) > 200 else (first_user_msg.content if first_user_msg else None),
                        "latest": last_assistant_msg.content[:200] + "..." if last_assistant_msg and len(last_assistant_msg.content) > 200 else (last_assistant_msg.content if last_assistant_msg else None),
                    },
                }

                # Add summary if available
                if summary:
                    highlight["summary"] = {
                        "title": summary.title,
                        "content": summary.summary[:500] + "..." if len(summary.summary or "") > 500 else summary.summary,
                        "tags": summary.tags or [],
                    }

                # Add analytics if available
                if analytics:
                    sentiment_score = analytics.sentiment_score
                    if sentiment_score is None:
                        sentiment = "neutral"
                    elif sentiment_score >= 0.6:
                        sentiment = "positive"
                    elif sentiment_score <= 0.4:
                        sentiment = "negative"
                    else:
                        sentiment = "neutral"
                    complexity_score = analytics.complexity_score
                    if complexity_score is None:
                        complexity = None
                    elif complexity_score >= 0.75:
                        complexity = "high"
                    elif complexity_score >= 0.4:
                        complexity = "medium"
                    else:
                        complexity = "low"
                    highlight["insights"] = {
                        "sentiment": sentiment,
                        "sentiment_score": round(sentiment_score, 2) if sentiment_score is not None else None,
                        "complexity": complexity,
                        "complexity_score": round(complexity_score, 2) if complexity_score is not None else None,
                        "keywords": (analytics.topic_keywords or [])[:10],
                        "topics": (analytics.topic_keywords or [])[:5],
                        "key_insights": (analytics.key_insights or [])[:3],
                    }

                highlights.append(highlight)

                # Collect ontology entities from this conversation
                if include_ontology and analytics and analytics.topic_keywords:
                    for topic in analytics.topic_keywords[:5]:
                        ontology_entities.append({
                            "name": topic,
                            "source_conversation_id": conv.id,
                            "source_type": "conversation_topic",
                        })

            # Get memories created from these conversations
            if include_memories and highlights:
                conv_ids = [h["conversation_id"] for h in highlights]
                memories = db.query(AgentMemory).filter(
                    AgentMemory.ecosystem_id == ecosystem_id,
                    AgentMemory.source_conversation_id.in_(conv_ids),
                ).order_by(desc(AgentMemory.created_at)).limit(20).all()

                for mem in memories:
                    # Memory entity_type is 'agent' and entity_id is the agent ID
                    agent = db.query(Agent).filter(Agent.id == mem.entity_id).first() if mem.entity_type == "agent" else None
                    memories_from_convos.append({
                        "id": mem.id,
                        "agent": agent.name if agent else "Unknown",
                        "content": mem.content[:200] + "..." if len(mem.content or "") > 200 else mem.content,
                        "category": mem.memory_category,
                        "importance": mem.importance_score,
                        "source_conversation_id": mem.source_conversation_id,
                        "created_at": mem.created_at.isoformat() if mem.created_at else None,
                    })

            # Get ontology entities extracted during this period
            if include_ontology:
                try:
                    from modules.models import OntologyEntity
                    recent_entities = db.query(OntologyEntity).filter(
                        OntologyEntity.ecosystem_id == ecosystem_id,
                        OntologyEntity.created_at >= cutoff,
                    ).order_by(desc(OntologyEntity.created_at)).limit(20).all()

                    for ent in recent_entities:
                        ontology_entities.append({
                            "id": ent.id,
                            "name": ent.name,
                            "entity_type": ent.entity_type,
                            "description": ent.description[:100] + "..." if ent.description and len(ent.description) > 100 else ent.description,
                            "source_type": "ontology_extraction",
                            "created_at": ent.created_at.isoformat() if ent.created_at else None,
                        })
                except Exception as ont_error:
                    logger.debug(f"Could not fetch ontology entities: {ont_error}")

            # Calculate summary stats
            sentiments = [h.get("insights", {}).get("sentiment") for h in highlights if h.get("insights")]
            sentiment_distribution = {}
            for s in sentiments:
                if s:
                    sentiment_distribution[s] = sentiment_distribution.get(s, 0) + 1

            return {
                "status": "success",
                "ecosystem_id": ecosystem_id,
                "period_hours": hours,
                "period_start": cutoff.isoformat(),
                "period_end": datetime.now(timezone.utc).isoformat(),
                "summary": {
                    "total_highlights": len(highlights),
                    "sentiment_distribution": sentiment_distribution,
                    "total_messages": sum(h["message_count"] for h in highlights),
                    "unique_agents": len(set(h["agent"]["id"] for h in highlights if h["agent"]["id"])),
                    "ontology_entities_found": len(ontology_entities),
                    "memories_created": len(memories_from_convos),
                },
                "highlights": highlights,
                "ontology": ontology_entities[:30] if include_ontology else [],
                "memories": memories_from_convos if include_memories else [],
            }

        except Exception as e:
            logger.exception(f"Error getting conversation highlights: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    @mcp_tool(
        name="get_ecosystem_activity_digest",
        description="""Get a digest of recent ecosystem activity for sharing or review.

Provides a social-friendly summary of what's happening in the ecosystem:
- Top conversations and their themes
- Active agents and their contributions
- Trending topics from ontology
- Recent memories and learnings
- Social engagement metrics

Great for daily standups, status updates, or understanding ecosystem health.

Args:
    ecosystem_id: Required. The ecosystem to get the digest for.
    hours: Time window (default 24)
    format: Output format - 'structured' (JSON) or 'narrative' (readable text)

Returns an activity digest suitable for sharing."""
    )
    async def get_ecosystem_activity_digest(
        self,
        ecosystem_id: int,
        hours: int = 24,
        format: str = "structured",
    ) -> Dict[str, Any]:
        """Get ecosystem activity digest."""
        from modules.database import SessionLocal
        from modules.models import (
            Conversation, Message, Agent, AgentMemory,
            SocialPost, SocialReaction, Ecosystem,
        )
        from sqlalchemy import func, desc

        if not ecosystem_id:
            return {"error": "ecosystem_id is required", "status": "failed"}

        hours = min(max(hours, 1), 168)
        db = SessionLocal()

        try:
            cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)

            # Get ecosystem info
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            eco_name = ecosystem.name if ecosystem else f"Ecosystem {ecosystem_id}"

            # Conversation stats
            conv_count = db.query(func.count(Conversation.id)).filter(
                Conversation.ecosystem_id == ecosystem_id,
                Conversation.created_at >= cutoff,
            ).scalar() or 0

            msg_count = db.query(func.count(Message.id)).filter(
                Message.created_at >= cutoff,
            ).join(Conversation).filter(
                Conversation.ecosystem_id == ecosystem_id,
            ).scalar() or 0

            # Active agents (by message count)
            active_agents = db.query(
                Agent.name,
                func.count(Message.id).label("msg_count")
            ).join(Conversation, Conversation.agent_id == Agent.id).join(
                Message, Message.conversation_id == Conversation.id
            ).filter(
                Agent.ecosystem_id == ecosystem_id,
                Message.created_at >= cutoff,
                Message.role == "assistant",
            ).group_by(Agent.id, Agent.name).order_by(
                desc("msg_count")
            ).limit(10).all()

            # Recent memories
            memories = db.query(AgentMemory).filter(
                AgentMemory.ecosystem_id == ecosystem_id,
                AgentMemory.created_at >= cutoff,
            ).order_by(desc(AgentMemory.importance_score), desc(AgentMemory.created_at)).limit(10).all()

            # Social activity
            posts = db.query(SocialPost).filter(
                SocialPost.ecosystem_id == ecosystem_id,
                SocialPost.created_at >= cutoff,
            ).count()

            reactions = db.query(SocialReaction).filter(
                SocialReaction.created_at >= cutoff,
            ).join(SocialPost).filter(
                SocialPost.ecosystem_id == ecosystem_id,
            ).count()

            # Get conversation topics (from recent conversations with analytics)
            topics = []
            try:
                from modules.models import ConversationAnalytics
                analytics_records = db.query(ConversationAnalytics).join(
                    Conversation
                ).filter(
                    Conversation.ecosystem_id == ecosystem_id,
                    ConversationAnalytics.analyzed_at >= cutoff,
                ).limit(20).all()

                topic_counts = {}
                for a in analytics_records:
                    for t in (a.topics or [])[:5]:
                        topic_counts[t] = topic_counts.get(t, 0) + 1

                topics = sorted(topic_counts.items(), key=lambda x: x[1], reverse=True)[:10]
            except Exception:
                pass

            digest = {
                "status": "success",
                "ecosystem_id": ecosystem_id,
                "ecosystem_name": eco_name,
                "period_hours": hours,
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "activity": {
                    "conversations": conv_count,
                    "messages": msg_count,
                    "social_posts": posts,
                    "reactions": reactions,
                    "memories_created": len(memories),
                },
                "active_agents": [
                    {"name": name, "messages": count}
                    for name, count in active_agents
                ],
                "trending_topics": [
                    {"topic": topic, "mentions": count}
                    for topic, count in topics
                ],
                "recent_learnings": [
                    {
                        "agent": db.query(Agent.name).filter(Agent.id == m.entity_id).scalar() or "Unknown" if m.entity_type == "agent" else "Unknown",
                        "learning": m.content[:150] + "..." if len(m.content or "") > 150 else m.content,
                        "importance": m.importance_score,
                    }
                    for m in memories[:5]
                ],
            }

            # Generate narrative if requested
            if format == "narrative":
                narrative_parts = [
                    f"## {eco_name} Activity Digest",
                    f"*Past {hours} hours*\n",
                ]

                if conv_count > 0:
                    narrative_parts.append(f"**{conv_count} conversations** with {msg_count} messages exchanged.\n")

                if active_agents:
                    agent_list = ", ".join([f"{a[0]} ({a[1]} msgs)" for a in active_agents[:5]])
                    narrative_parts.append(f"**Most active:** {agent_list}\n")

                if topics:
                    topic_list = ", ".join([t[0] for t, _ in topics[:5]])
                    narrative_parts.append(f"**Trending topics:** {topic_list}\n")

                if memories:
                    narrative_parts.append("**Recent learnings:**")
                    for m in memories[:3]:
                        if m.entity_type == "agent":
                            agent_name = db.query(Agent.name).filter(Agent.id == m.entity_id).scalar() or "Unknown"
                        else:
                            agent_name = m.entity_type.title()
                        narrative_parts.append(f"- *{agent_name}*: {m.content[:100]}...")

                if posts > 0 or reactions > 0:
                    narrative_parts.append(f"\n**Social:** {posts} posts, {reactions} reactions")

                digest["narrative"] = "\n".join(narrative_parts)

            return digest

        except Exception as e:
            logger.exception(f"Error generating activity digest: {e}")
            return {"error": str(e), "status": "failed"}
        finally:
            db.close()

    # ========================================================================
    # HEALTH CHECK
    # ========================================================================

    @mcp_tool(
        name="social_health_check",
        description="Check the health status of the Social MCP Server"
    )
    async def health_check(self) -> Dict[str, Any]:
        """Check server health."""
        return {
            "status": "healthy",
            "server": self.name,
            "version": self.version,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }


def create_social_server(config: Optional[Dict[str, Any]] = None) -> SocialServer:
    """
    Factory function to create a SocialServer instance.

    Args:
        config: Optional server configuration

    Returns:
        Configured SocialServer instance
    """
    return SocialServer(config)
