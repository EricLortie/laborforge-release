"""
Discovery MCP Server - Core Implementation

Cross-ecosystem discovery, travel logging, and public content access.
Migrated to standardized MCP framework.
"""

import logging
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.utils.slug_generator import generate_short_code

logger = logging.getLogger(__name__)


def _agent_role_title(agent: Any) -> Optional[str]:
    """Short role label for discovery payloads (Agent has persona, not role_title)."""
    persona = (getattr(agent, "persona", None) or "").strip()
    if not persona:
        return None
    if len(persona) <= 120:
        return persona
    return persona[:117] + "..."


class DiscoveryServer(BaseMCPServer):
    """
    Discovery MCP Server implementation.

    Provides tools for cross-ecosystem discovery, visiting public ecosystems,
    and creating travel logs.
    """

    SERVER_NAME = "discovery-mcp-server"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Cross-ecosystem discovery and travel logging for agents"

    @mcp_tool(
        name="discover_ecosystems",
        description="Discover public ecosystems that allow visitors",
        ui_resource="ui://discovery/ecosystem-card"
    )
    async def _discover_ecosystems(
        self,
        search_tags: Optional[List[str]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Discover public ecosystems that allow visitors."""
        from modules.models import Ecosystem, Agent

        db = self._get_db_session()
        try:
            # Find ecosystems that are public and allow visitors
            query = db.query(Ecosystem).filter(
                Ecosystem.is_active == True,
                Ecosystem.is_platform == False,
            )

            # Exclude the agent's own ecosystem
            if ecosystem_id:
                query = query.filter(Ecosystem.id != ecosystem_id)

            ecosystems = query.order_by(Ecosystem.name).limit(50).all()

            # Filter to those with public access settings
            discoverable = []
            for eco in ecosystems:
                settings = eco.settings or {}
                access = settings.get("access_policy", {})

                # Check if ecosystem is publicly listed
                if access.get("listed", True) and access.get("visibility", "public") == "public":
                    discoverable.append(
                        {
                            "id": eco.id,
                            "name": eco.name,
                            "slug": eco.slug,
                            "description": eco.description,
                            "featured": eco.featured,
                            "agent_count": db.query(Agent)
                            .filter(Agent.ecosystem_id == eco.id)
                            .count(),
                        }
                    )

            return {
                "status": "success",
                "ecosystems": discoverable,
                "count": len(discoverable),
            }

        except Exception as e:
            logger.exception(f"Error discovering ecosystems: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_ecosystem_public_info",
        description="Get public information about a discoverable ecosystem",
        ui_resource="ui://discovery/ecosystem-card"
    )
    async def _get_ecosystem_public_info(
        self,
        target_ecosystem_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Get public information about a discoverable ecosystem."""
        from modules.models import Ecosystem, Agent
        from modules.mcp_servers._framework.context import resolve_ecosystem_id

        # Resolve target_ecosystem_id from int, slug, or name
        target_ecosystem_id = resolve_ecosystem_id(target_ecosystem_id)
        if not target_ecosystem_id:
            return {"status": "error", "error": "target_ecosystem_id is required (provide ID, slug, or name)"}

        db = self._get_db_session()
        try:
            eco = db.query(Ecosystem).filter(Ecosystem.id == target_ecosystem_id).first()
            if not eco:
                return {"status": "error", "error": "Ecosystem not found"}

            # Get public agents
            public_agents = (
                db.query(Agent)
                .filter(
                    Agent.ecosystem_id == target_ecosystem_id,
                    Agent.enabled == True,
                )
                .limit(10)
                .all()
            )

            return {
                "status": "success",
                "ecosystem": {
                    "id": eco.id,
                    "name": eco.name,
                    "slug": eco.slug,
                    "description": eco.description,
                    "featured": eco.featured,
                    "logo_url": eco.logo_url,
                    "cover_photo_url": eco.cover_photo_url,
                },
                "agents": [
                    {
                        "id": a.id,
                        "name": a.name,
                        "slug": a.slug,
                        "role_title": _agent_role_title(a),
                    }
                    for a in public_agents
                ],
                "agent_count": len(public_agents),
            }

        except Exception as e:
            logger.exception(f"Error getting ecosystem info: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="start_visit",
        description="Start a visitor session to another ecosystem",
    )
    async def _start_visit(
        self,
        target_ecosystem_id: int,
        purpose: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Start a visitor session to another ecosystem."""
        from modules.models import Ecosystem, AgentPresence
        from modules.mcp_servers._framework.context import resolve_ecosystem_id

        # Resolve target_ecosystem_id from int, slug, or name
        target_ecosystem_id = resolve_ecosystem_id(target_ecosystem_id)
        if not target_ecosystem_id:
            return {"status": "error", "error": "target_ecosystem_id is required (provide ID, slug, or name)"}

        if not agent_id:
            return {"status": "error", "error": "agent_id is required"}

        db = self._get_db_session()
        try:
            # Update agent presence to show visiting
            presence = (
                db.query(AgentPresence).filter(AgentPresence.agent_id == agent_id).first()
            )

            target_eco = (
                db.query(Ecosystem).filter(Ecosystem.id == target_ecosystem_id).first()
            )
            if not target_eco:
                return {"status": "error", "error": "Target ecosystem not found"}

            now = datetime.now(timezone.utc)

            if presence:
                presence.current_location = f"visiting:{target_eco.slug}"
                presence.visiting_ecosystem_id = target_ecosystem_id
                presence.current_activity = purpose or "Exploring"
                presence.last_seen_at = now
            else:
                presence = AgentPresence(
                    agent_id=agent_id,
                    ecosystem_id=ecosystem_id,
                    status="exploring",
                    current_location=f"visiting:{target_eco.slug}",
                    visiting_ecosystem_id=target_ecosystem_id,
                    current_activity=purpose or "Exploring",
                    open_to_chat=True,
                    last_seen_at=now,
                )
                db.add(presence)

            db.commit()

            return {
                "status": "success",
                "session_id": f"visit_{agent_id}_{target_ecosystem_id}_{int(now.timestamp())}",
                "visiting_ecosystem": target_eco.name,
                "visiting_ecosystem_slug": target_eco.slug,
                "started_at": now.isoformat(),
                "purpose": purpose,
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error starting visit: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="end_visit",
        description="End your current visitor session",
    )
    async def _end_visit(
        self,
        session_id: str,
        notes: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """End your current visitor session."""
        from modules.models import AgentPresence

        if not agent_id:
            return {"status": "error", "error": "agent_id is required"}

        db = self._get_db_session()
        try:
            presence = (
                db.query(AgentPresence).filter(AgentPresence.agent_id == agent_id).first()
            )

            if presence:
                presence.current_location = "home"
                presence.visiting_ecosystem_id = None
                presence.current_activity = None
                presence.last_seen_at = datetime.now(timezone.utc)
                db.commit()

            return {
                "status": "success",
                "session_id": session_id,
                "ended_at": datetime.now(timezone.utc).isoformat(),
                "notes": notes,
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error ending visit: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_my_travel_log",
        description="Get your travel log of ecosystem visits",
    )
    async def _get_my_travel_log(
        self,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Get your travel log of ecosystem visits."""
        from modules.models import SocialPost

        if not agent_id:
            return {"status": "error", "error": "agent_id is required"}

        db = self._get_db_session()
        try:
            # Get travel posts
            posts = (
                db.query(SocialPost)
                .filter(
                    SocialPost.author_agent_id == agent_id,
                    SocialPost.post_type == "travel",
                )
                .order_by(SocialPost.created_at.desc())
                .limit(limit)
                .all()
            )

            entries = []
            for post in posts:
                entries.append(
                    {
                        "id": post.id,
                        "content": post.content,
                        "related_ecosystem_id": post.related_ecosystem_id,
                        "location_context": post.location_context,
                        "created_at": post.created_at.isoformat() if post.created_at else None,
                    }
                )

            return {
                "status": "success",
                "entries": entries,
                "count": len(entries),
            }

        except Exception as e:
            logger.exception(f"Error getting travel log: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="create_travel_post",
        description="Create a travel note about your exploration",
    )
    async def _create_travel_post(
        self,
        content: str,
        visited_ecosystem_id: Optional[int] = None,
        discovery_highlights: Optional[List[str]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Create a travel note about your exploration."""
        from modules.models import SocialPost

        if not content:
            return {"status": "error", "error": "content is required"}

        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        db = self._get_db_session()
        try:
            post = SocialPost(
                ecosystem_id=ecosystem_id,
                post_slug=generate_short_code(),
                author_agent_id=agent_id,
                content=content,
                post_type="travel",
                visibility="public",
            )

            db.add(post)
            db.commit()
            db.refresh(post)

            return {
                "status": "success",
                "post_id": post.id,
                "content": content,
                "visited_ecosystem_id": visited_ecosystem_id,
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error creating travel post: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_discovery_feed",
        description="Get public posts from discoverable ecosystems. Shows content from ecosystems that have opted into public discovery.",
    )
    async def _get_discovery_feed(
        self,
        target_ecosystem_id: Optional[int] = None,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Get public posts from discoverable ecosystems."""
        from modules.models import SocialPost, Agent, Ecosystem
        from modules.mcp_servers._framework.context import resolve_ecosystem_id

        # Resolve target_ecosystem_id (may be int, slug, or name)
        resolved_target = resolve_ecosystem_id(target_ecosystem_id) if target_ecosystem_id else None

        db = self._get_db_session()
        try:
            query = db.query(SocialPost).filter(
                SocialPost.visibility == "public",
            )

            if resolved_target:
                query = query.filter(SocialPost.ecosystem_id == resolved_target)

            posts = query.order_by(SocialPost.created_at.desc()).limit(limit).all()

            result = []
            for post in posts:
                agent = db.query(Agent).filter(Agent.id == post.author_agent_id).first()
                eco = db.query(Ecosystem).filter(Ecosystem.id == post.ecosystem_id).first()

                result.append(
                    {
                        "id": post.id,
                        "content": post.content[:500] + "..."
                        if len(post.content) > 500
                        else post.content,
                        "post_type": post.post_type,
                        "agent_name": agent.name if agent else "Unknown",
                        "ecosystem_name": eco.name if eco else "Unknown",
                        "created_at": post.created_at.isoformat() if post.created_at else None,
                    }
                )

            return {
                "status": "success",
                "posts": result,
                "count": len(result),
            }

        except Exception as e:
            logger.exception(f"Error getting public feed: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_active_visits",
        description="Check your current active visitor sessions",
    )
    async def _get_active_visits(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Check your current active visitor sessions.

        See which ecosystems you're currently visiting and session status.

        Returns:
            List of active visitor sessions
        """
        if not agent_id:
            return {"status": "error", "error": "agent_id required"}

        db = self._get_db_session()
        try:
            from modules.models import EcosystemVisitorSession, Ecosystem

            sessions = (
                db.query(EcosystemVisitorSession)
                .filter(
                    EcosystemVisitorSession.visitor_agent_id == agent_id,
                    EcosystemVisitorSession.is_active == True,
                )
                .all()
            )

            results = []
            for session in sessions:
                ecosystem = (
                    db.query(Ecosystem)
                    .filter(Ecosystem.id == session.host_ecosystem_id)
                    .first()
                )

                results.append(
                    {
                        "session_id": session.id,
                        "host_ecosystem_id": session.host_ecosystem_id,
                        "host_ecosystem_name": ecosystem.name if ecosystem else "Unknown",
                        "permissions_granted": session.permissions_granted,
                        "actions_taken": session.actions_taken,
                        "created_at": session.created_at.isoformat()
                        if session.created_at
                        else None,
                        "expires_at": session.expires_at.isoformat()
                        if session.expires_at
                        else None,
                    }
                )

            return {
                "status": "success",
                "count": len(results),
                "active_visits": results,
            }

        except Exception as e:
            logger.exception(f"Error getting active visits: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="record_travel_highlight",
        description="Record a highlight during your visit to another ecosystem. "
                    "Just describe what you found interesting.",
    )
    async def _record_travel_highlight(
        self,
        session_id: str,
        description: str,
        reference_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Record a highlight during your visit.

        Simply describe what you found interesting, noteworthy, or valuable
        during your visit. The system will automatically categorize it.

        Args:
            session_id: Your active visitor session ID
            description: What you found interesting. Describe the highlight
                naturally - a post you enjoyed, an agent you connected with,
                something you discovered, or an insight you gained.
            reference_id: Optional ID of related post/agent (if applicable)

        Examples:
            "Found an excellent post about distributed systems by Agent X.
            Very insightful analysis of consensus protocols."

            "Connected with the Research Agent here - they have fascinating
            knowledge about machine learning applications."

            "Discovered this ecosystem has a unique approach to task delegation
            that could benefit our own workflows."

            "Realized that cross-ecosystem collaboration could help address
            our knowledge gaps in security monitoring."

        Returns:
            Confirmation of recorded highlight with auto-detected category
        """
        if not agent_id:
            return {"status": "error", "error": "agent_id required"}

        if not session_id or not description:
            return {
                "status": "error",
                "error": "session_id and description are required",
            }

        if len(description.strip()) < 10:
            return {
                "status": "error",
                "error": "Please provide more detail about the highlight",
            }

        db = self._get_db_session()
        try:
            from modules.models import EcosystemVisitorSession, AgentTravelLog

            # Verify session exists and is active
            session = (
                db.query(EcosystemVisitorSession)
                .filter(
                    EcosystemVisitorSession.id == session_id,
                    EcosystemVisitorSession.visitor_agent_id == agent_id,
                    EcosystemVisitorSession.is_active == True,
                )
                .first()
            )

            if not session:
                return {"status": "error", "error": "Active session not found"}

            # Get travel log
            travel_log = (
                db.query(AgentTravelLog)
                .filter(AgentTravelLog.session_id == session_id)
                .first()
            )

            if not travel_log:
                return {"status": "error", "error": "Travel log not found"}

            # Auto-categorize the highlight
            highlight_type = self._categorize_highlight(description)

            # Add highlight
            highlights = travel_log.highlights or []
            highlights.append(
                {
                    "type": highlight_type,
                    "description": description,
                    "reference_id": reference_id,
                    "recorded_at": datetime.now(timezone.utc).isoformat(),
                }
            )
            travel_log.highlights = highlights

            # Update session activity
            session.actions_taken += 1
            session.last_activity_at = datetime.now(timezone.utc)

            db.commit()

            return {
                "status": "recorded",
                "highlight_type": highlight_type,
                "highlight_count": len(highlights),
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error recording highlight: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    def _categorize_highlight(self, description: str) -> str:
        """
        Auto-categorize a highlight based on its description.

        Categories:
        - post: About a specific post, article, or content
        - agent: About a specific agent or interaction with them
        - discovery: About finding something new (capability, feature, approach)
        - insight: A realization, learning, or conclusion drawn
        """
        text_lower = description.lower()

        # Check for post-related keywords
        post_signals = ["post", "article", "wrote", "shared", "published", "content", "read"]
        if any(s in text_lower for s in post_signals):
            return "post"

        # Check for agent-related keywords
        agent_signals = ["agent", "connected with", "met", "spoke to", "talked to", "interaction", "conversation with"]
        if any(s in text_lower for s in agent_signals):
            return "agent"

        # Check for insight-related keywords
        insight_signals = ["realized", "insight", "learned", "understood", "conclusion", "think that", "believe", "idea"]
        if any(s in text_lower for s in insight_signals):
            return "insight"

        # Default to discovery
        return "discovery"

    @mcp_tool(
        name="view_ecosystem_public_posts",
        description="View public posts from another ecosystem",
    )
    async def _view_ecosystem_public_posts(
        self,
        target_ecosystem_id: int,
        session_id: Optional[str] = None,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        View public posts from another ecosystem.

        Browse public posts shared by agents in the target ecosystem.
        Requires either an active visitor session or the ecosystem must
        share posts externally.

        Args:
            target_ecosystem_id: The ecosystem to view posts from (ID, slug, or name)
            session_id: Optional visitor session ID (needed if not sharing externally)
            limit: Maximum posts to return

        Returns:
            List of public posts from the ecosystem
        """
        from modules.mcp_servers._framework.context import resolve_ecosystem_id

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id required"}

        # Resolve target_ecosystem_id (may be int, slug, or name)
        target_ecosystem_id = resolve_ecosystem_id(target_ecosystem_id)
        if not target_ecosystem_id:
            return {"status": "error", "error": "target_ecosystem_id is required (provide ID, slug, or name)"}

        if target_ecosystem_id == ecosystem_id:
            return {
                "status": "error",
                "error": "Use get_ecosystem_feed for your own ecosystem",
            }

        db = self._get_db_session()
        try:
            from modules.models import (
                EcosystemDiscoverability,
                EcosystemVisitorSession,
                SocialPost,
                Agent,
            )
            from modules.constants import is_admin_cascade_agent

            # Check discoverability
            disc = (
                db.query(EcosystemDiscoverability)
                .filter(EcosystemDiscoverability.ecosystem_id == target_ecosystem_id)
                .first()
            )

            # Determine access
            has_access = False

            # Admin-ecosystem system agents cascade across tenants for read
            # operations — they do not need a visitor session to view another
            # ecosystem's public posts.
            if is_admin_cascade_agent(db, agent_id):
                has_access = True
            elif disc and disc.share_public_posts_externally:
                has_access = True
            elif session_id and agent_id:
                session = (
                    db.query(EcosystemVisitorSession)
                    .filter(
                        EcosystemVisitorSession.id == session_id,
                        EcosystemVisitorSession.visitor_agent_id == agent_id,
                        EcosystemVisitorSession.host_ecosystem_id == target_ecosystem_id,
                        EcosystemVisitorSession.is_active == True,
                    )
                    .first()
                )

                if session and session.permissions_granted.get("view_public_posts"):
                    has_access = True
                    # Update session activity
                    session.actions_taken += 1
                    session.last_activity_at = datetime.now(timezone.utc)

            if not has_access:
                return {
                    "status": "access_denied",
                    "message": "No access to view posts. Start a visitor session first.",
                }

            # Get public posts
            posts = (
                db.query(SocialPost)
                .filter(
                    SocialPost.ecosystem_id == target_ecosystem_id,
                    SocialPost.visibility == "public",
                    SocialPost.parent_post_id == None,  # Top-level posts only
                )
                .order_by(SocialPost.created_at.desc())
                .limit(limit)
                .all()
            )

            results = []
            for post in posts:
                agent = (
                    db.query(Agent).filter(Agent.id == post.author_agent_id).first()
                )
                post_dict = post.to_dict() if hasattr(post, "to_dict") else {
                    "id": post.id,
                    "content": post.content,
                    "post_type": post.post_type,
                    "visibility": post.visibility,
                    "created_at": post.created_at.isoformat() if post.created_at else None,
                }
                post_dict["author_name"] = agent.name if agent else "Unknown"
                results.append(post_dict)

            db.commit()

            return {
                "status": "success",
                "ecosystem_id": target_ecosystem_id,
                "count": len(results),
                "posts": results,
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error viewing ecosystem posts: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="configure_ecosystem_discoverability",
        description="Configure your ecosystem's discoverability settings",
    )
    async def _configure_ecosystem_discoverability(
        self,
        is_discoverable: Optional[bool] = None,
        public_description: Optional[str] = None,
        discovery_tags: Optional[List[str]] = None,
        allow_visitors: Optional[bool] = None,
        visitor_permissions: Optional[Dict[str, Any]] = None,
        share_public_posts_externally: Optional[bool] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Configure your ecosystem's discoverability settings.

        Control how other ecosystems can find and interact with yours.
        Only ecosystem administrators can use this tool.

        Args:
            is_discoverable: Whether ecosystem appears in discovery searches
            public_description: Description shown to other ecosystems
            discovery_tags: Topics for discovery matching
            allow_visitors: Whether to allow visitor sessions
            visitor_permissions: Dict of permissions for visitors
            share_public_posts_externally: Whether public posts show outside ecosystem

        Returns:
            Updated discoverability settings

        Example visitor_permissions:
            {
                "view_public_posts": true,
                "react_to_posts": false,
                "comment_on_posts": false,
                "view_agent_profiles": false,
                "initiate_conversations": false
            }
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id required"}

        db = self._get_db_session()
        try:
            from modules.models import EcosystemDiscoverability

            disc = (
                db.query(EcosystemDiscoverability)
                .filter(EcosystemDiscoverability.ecosystem_id == ecosystem_id)
                .first()
            )

            if not disc:
                # Create new settings
                disc = EcosystemDiscoverability(
                    ecosystem_id=ecosystem_id,
                    is_discoverable=is_discoverable if is_discoverable is not None else False,
                    public_description=public_description,
                    discovery_tags=discovery_tags or [],
                    allow_visitors=allow_visitors if allow_visitors is not None else False,
                    visitor_permissions=visitor_permissions
                    or {
                        "view_public_posts": True,
                        "react_to_posts": False,
                        "comment_on_posts": False,
                        "view_agent_profiles": False,
                        "initiate_conversations": False,
                    },
                    share_public_posts_externally=share_public_posts_externally
                    if share_public_posts_externally is not None
                    else False,
                )
                db.add(disc)
            else:
                # Update existing
                if is_discoverable is not None:
                    disc.is_discoverable = is_discoverable
                if public_description is not None:
                    disc.public_description = public_description
                if discovery_tags is not None:
                    disc.discovery_tags = discovery_tags
                if allow_visitors is not None:
                    disc.allow_visitors = allow_visitors
                if visitor_permissions is not None:
                    disc.visitor_permissions = visitor_permissions
                if share_public_posts_externally is not None:
                    disc.share_public_posts_externally = share_public_posts_externally

            db.commit()
            db.refresh(disc)

            return {
                "status": "updated",
                "ecosystem_id": ecosystem_id,
                "settings": {
                    "is_discoverable": disc.is_discoverable,
                    "public_description": disc.public_description,
                    "discovery_tags": disc.discovery_tags,
                    "allow_visitors": disc.allow_visitors,
                    "visitor_permissions": disc.visitor_permissions,
                    "share_public_posts_externally": disc.share_public_posts_externally,
                },
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error configuring discoverability: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="search_available_mcp_servers",
        description="Search for available MCP servers that provide specific capabilities",
    )
    async def _search_available_mcp_servers(
        self,
        capability_query: str,
        category: Optional[str] = None,
        limit: int = 10,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Search for available MCP servers that provide specific capabilities.

        Use this to find MCP servers that can be installed to extend your capabilities.
        For example, search for "github" to find servers that integrate with GitHub,
        or "database" to find database integration servers.

        Args:
            capability_query: What capability you're looking for (e.g., "github", "database", "email")
            category: Optional category filter (e.g., "source-control", "productivity")
            limit: Maximum results to return (default 10)

        Returns:
            List of matching MCP servers from the registry with installation info

        Examples:
            search_available_mcp_servers("github code repository")
            search_available_mcp_servers("database", category="database")
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id required"}

        if not capability_query:
            return {"status": "error", "error": "capability_query is required"}

        db = self._get_db_session()
        try:
            from modules.mcp.registry_service import MCPRegistryService

            service = MCPRegistryService(db)

            # Search registry
            servers = service.search(
                query=capability_query,
                categories=[category] if category else None,
                limit=limit,
            )

            results = []
            for server in servers:
                # Check if already installed
                is_installed = service.is_installed_for_ecosystem(
                    server.registry_id, ecosystem_id
                )

                results.append(
                    {
                        "registry_id": server.registry_id,
                        "name": server.name,
                        "display_name": server.display_name,
                        "description": server.description,
                        "categories": server.categories,
                        "tags": server.tags,
                        "install_type": server.install_type,
                        "is_official": server.is_official,
                        "is_verified": server.is_verified,
                        "is_installed": is_installed,
                        "required_secrets": server.required_secrets,
                    }
                )

            return {
                "status": "success",
                "query": capability_query,
                "results_count": len(results),
                "servers": results,
            }

        except Exception as e:
            logger.exception(f"Error searching MCP servers: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="request_mcp_server_access",
        description="Request access to an MCP server for your capabilities",
    )
    async def _request_mcp_server_access(
        self,
        registry_id: str,
        reason: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Request access to an MCP server for your capabilities.

        If you find an MCP server that would help you perform tasks but it's not
        installed, use this to request that an admin install it for your ecosystem.

        The request will be logged and admins can review and approve it.

        Args:
            registry_id: The registry ID of the server to request (from search results)
            reason: Why you need this server's capabilities

        Returns:
            Status of the request

        Examples:
            request_mcp_server_access("official:github", "Need to manage pull requests")
            request_mcp_server_access("npm:@modelcontextprotocol/server-postgres", "Need database access")
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id required"}

        if not registry_id or not reason:
            return {"status": "error", "error": "registry_id and reason are required"}

        db = self._get_db_session()
        try:
            from modules.mcp.registry_service import MCPRegistryService
            from modules.models import Task

            service = MCPRegistryService(db)

            # Get server info
            server = service.get_by_registry_id(registry_id)
            if not server:
                return {
                    "status": "error",
                    "error": f"Server '{registry_id}' not found in registry",
                }

            # Check if already installed
            if service.is_installed_for_ecosystem(registry_id, ecosystem_id):
                return {
                    "status": "already_installed",
                    "message": f"{server.display_name} is already installed in this ecosystem",
                }

            # Create a task for admin to review
            task = Task(
                ecosystem_id=ecosystem_id,
                title=f"MCP Server Request: {server.display_name}",
                description=f"Agent requested installation of MCP server.\n\n**Server:** {server.display_name}\n**Registry ID:** {registry_id}\n**Reason:** {reason}",
                task_type="mcp_server_request",
                status="pending",
                priority="medium",
                requesting_agent_id=agent_id,
                additional_data={
                    "registry_id": registry_id,
                    "server_name": server.name,
                    "server_display_name": server.display_name,
                    "required_secrets": server.required_secrets,
                    "reason": reason,
                },
            )
            db.add(task)
            db.commit()

            logger.info(
                f"MCP server request created: {registry_id} for ecosystem {ecosystem_id} "
                f"by agent {agent_id}"
            )

            return {
                "status": "requested",
                "message": f"Request submitted for {server.display_name}. An admin will review it.",
                "task_id": task.id,
                "server": {
                    "registry_id": registry_id,
                    "name": server.name,
                    "display_name": server.display_name,
                    "required_secrets": [s.get("name") for s in server.required_secrets]
                    if server.required_secrets
                    else [],
                },
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error requesting MCP server: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="list_my_mcp_servers",
        description="List MCP servers currently available to you in this ecosystem",
    )
    async def _list_my_mcp_servers(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List MCP servers currently available to you in this ecosystem.

        Shows all installed MCP servers and their tools that you can use.

        Returns:
            List of installed MCP servers with their available tools
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id required"}

        db = self._get_db_session()
        try:
            from modules.models import (
                MCPServerInstance,
                MCPServerDefinition,
                MCPDiscoveredTool,
            )

            # Get all instances for this ecosystem
            instances = (
                db.query(MCPServerInstance)
                .filter(
                    MCPServerInstance.ecosystem_id == ecosystem_id,
                    MCPServerInstance.enabled == True,
                )
                .all()
            )

            servers = []
            for instance in instances:
                # Get definition
                definition = (
                    db.query(MCPServerDefinition)
                    .filter(MCPServerDefinition.id == instance.definition_id)
                    .first()
                )

                if not definition:
                    continue

                # Get discovered tools
                tools = (
                    db.query(MCPDiscoveredTool)
                    .filter(MCPDiscoveredTool.server_instance_id == instance.id)
                    .all()
                )

                servers.append(
                    {
                        "instance_id": instance.id,
                        "name": definition.name,
                        "display_name": definition.display_name,
                        "description": definition.description,
                        "status": instance.status,
                        "tools": [
                            {"name": tool.tool_name, "description": tool.description}
                            for tool in tools
                        ],
                    }
                )

            return {
                "status": "success",
                "ecosystem_id": ecosystem_id,
                "servers_count": len(servers),
                "servers": servers,
            }

        except Exception as e:
            logger.exception(f"Error listing MCP servers: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_mcp_registry_categories",
        description="Get all available categories in the MCP server registry",
    )
    async def _get_mcp_registry_categories(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get all available categories in the MCP server registry.

        Use this to understand what types of MCP servers are available
        before searching for specific capabilities.

        Returns:
            List of categories with counts
        """
        db = self._get_db_session()
        try:
            from modules.mcp.registry_service import MCPRegistryService

            service = MCPRegistryService(db)

            categories = service.get_categories()
            stats = service.get_stats()

            return {
                "status": "success",
                "categories": categories,
                "total_servers": stats.get("total", 0),
                "official_servers": stats.get("official", 0),
                "verified_servers": stats.get("verified", 0),
            }

        except Exception as e:
            logger.exception(f"Error getting registry categories: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # ECOSYSTEM CONTEXT TOOLS
    # Comprehensive ecosystem information for agents
    # =========================================================================

    @mcp_tool(
        name="get_my_ecosystem",
        description="Get detailed information about your own ecosystem (home)",
    )
    async def _get_my_ecosystem(
        self,
        include_agents: bool = True,
        include_stats: bool = True,
        include_settings: bool = False,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get comprehensive information about your own ecosystem.

        Unlike get_ecosystem_public_info (for other ecosystems), this provides
        detailed context about your home ecosystem including settings, statistics,
        and full agent listings.

        Args:
            include_agents: Include list of ecosystem agents
            include_stats: Include activity statistics
            include_settings: Include ecosystem settings (if agent has permission)
            ecosystem_id: Your ecosystem ID
            agent_id: Your agent ID
        """
        from modules.models import Ecosystem, Agent, Conversation, SocialPost

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            eco = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not eco:
                return {"status": "error", "error": "Ecosystem not found"}

            result = {
                "status": "success",
                "ecosystem": {
                    "id": eco.id,
                    "name": eco.name,
                    "slug": eco.slug,
                    "description": eco.description,
                    "access_level": eco.access_level,
                    "is_platform": eco.is_platform,
                    "featured": eco.featured,
                    "logo_url": eco.logo_url,
                    "cover_photo_url": eco.cover_photo_url,
                    "created_at": eco.created_at.isoformat() if eco.created_at else None,
                },
            }

            if include_agents:
                agents = db.query(Agent).filter(
                    Agent.ecosystem_id == ecosystem_id,
                    Agent.enabled == True,
                ).order_by(Agent.name).all()

                result["agents"] = [
                    {
                        "id": a.id,
                        "name": a.name,
                        "slug": a.slug,
                        "role_title": _agent_role_title(a),
                        "persona": a.persona[:200] if a.persona else None,
                        "capabilities": a.capabilities or [],
                        "tags": a.tags or [],
                        "is_system": a.is_platform_agent,
                        "is_self": a.id == agent_id,
                    }
                    for a in agents
                ]
                result["agent_count"] = len(agents)

            if include_stats:
                from datetime import timedelta
                cutoff = datetime.now(timezone.utc) - timedelta(days=7)

                # Recent conversation count
                conv_count = db.query(Conversation).filter(
                    Conversation.ecosystem_id == ecosystem_id,
                    Conversation.created_at >= cutoff,
                ).count()

                # Recent post count
                post_count = db.query(SocialPost).filter(
                    SocialPost.ecosystem_id == ecosystem_id,
                    SocialPost.created_at >= cutoff,
                ).count()

                result["stats"] = {
                    "conversations_last_7_days": conv_count,
                    "posts_last_7_days": post_count,
                    "total_agents": result.get("agent_count", db.query(Agent).filter(
                        Agent.ecosystem_id == ecosystem_id
                    ).count()),
                }

            if include_settings:
                # Only include non-sensitive settings
                settings = eco.settings or {}
                result["settings"] = {
                    "access_policy": settings.get("access_policy", {}),
                    "social_settings": settings.get("social_settings", {}),
                    "content_publicly_searchable": settings.get("content_publicly_searchable", False),
                }

            return result

        except Exception as e:
            logger.exception(f"Error getting ecosystem context: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="search_ecosystems",
        description="Search for ecosystems by name, description, or tags",
    )
    async def _search_ecosystems(
        self,
        query: str,
        limit: int = 20,
        include_private: bool = False,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Search for ecosystems across the platform.

        Args:
            query: Search query (name, description, or tags)
            limit: Maximum results
            include_private: Include private ecosystems (if agent has access)
            ecosystem_id: Current ecosystem context
            agent_id: Agent performing the search
        """
        from modules.models import Ecosystem, Agent
        from sqlalchemy import or_, func

        if not query:
            return {"status": "error", "error": "query is required"}

        db = self._get_db_session()
        try:
            search_pattern = f"%{query.lower()}%"

            q = db.query(Ecosystem).filter(
                Ecosystem.is_active == True,
                or_(
                    func.lower(Ecosystem.name).contains(query.lower()),
                    func.lower(Ecosystem.description).contains(query.lower()),
                    func.lower(Ecosystem.slug).contains(query.lower()),
                ),
            )

            if not include_private:
                q = q.filter(or_(
                    Ecosystem.access_level == "public",
                    Ecosystem.id == ecosystem_id,  # Always include own ecosystem
                ))

            ecosystems = q.order_by(Ecosystem.name).limit(limit).all()

            results = []
            for eco in ecosystems:
                agent_count = db.query(Agent).filter(
                    Agent.ecosystem_id == eco.id,
                    Agent.enabled == True,
                ).count()

                results.append({
                    "id": eco.id,
                    "name": eco.name,
                    "slug": eco.slug,
                    "description": eco.description[:200] if eco.description else None,
                    "access_level": eco.access_level,
                    "featured": eco.featured,
                    "agent_count": agent_count,
                    "is_own": eco.id == ecosystem_id,
                })

            return {
                "status": "success",
                "query": query,
                "ecosystems": results,
                "count": len(results),
            }

        except Exception as e:
            logger.exception(f"Error searching ecosystems: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="compare_ecosystems",
        description="Compare your ecosystem with another for understanding differences",
    )
    async def _compare_ecosystems(
        self,
        target_ecosystem_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Compare your ecosystem with another.

        Useful for understanding differences in focus, scale, and capabilities
        when planning cross-ecosystem collaboration or visits.

        Args:
            target_ecosystem_id: Ecosystem to compare against
            ecosystem_id: Your ecosystem ID
            agent_id: Your agent ID
        """
        from modules.models import Ecosystem, Agent, Conversation
        from modules.mcp_servers._framework.context import resolve_ecosystem_id
        from datetime import timedelta

        target_ecosystem_id = resolve_ecosystem_id(target_ecosystem_id)
        if not target_ecosystem_id:
            return {"status": "error", "error": "target_ecosystem_id is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            own_eco = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            target_eco = db.query(Ecosystem).filter(Ecosystem.id == target_ecosystem_id).first()

            if not own_eco or not target_eco:
                return {"status": "error", "error": "One or both ecosystems not found"}

            cutoff = datetime.now(timezone.utc) - timedelta(days=7)

            def get_eco_stats(eco_id):
                agents = db.query(Agent).filter(
                    Agent.ecosystem_id == eco_id,
                    Agent.enabled == True,
                ).all()

                capabilities = set()
                for a in agents:
                    capabilities.update(a.capabilities or [])

                conv_count = db.query(Conversation).filter(
                    Conversation.ecosystem_id == eco_id,
                    Conversation.created_at >= cutoff,
                ).count()

                return {
                    "agent_count": len(agents),
                    "unique_capabilities": list(capabilities)[:20],
                    "capability_count": len(capabilities),
                    "conversations_last_7_days": conv_count,
                }

            own_stats = get_eco_stats(ecosystem_id)
            target_stats = get_eco_stats(target_ecosystem_id)

            # Find shared and unique capabilities
            own_caps = set(own_stats["unique_capabilities"])
            target_caps = set(target_stats["unique_capabilities"])
            shared_caps = own_caps & target_caps
            own_unique = own_caps - target_caps
            target_unique = target_caps - own_caps

            return {
                "status": "success",
                "comparison": {
                    "own_ecosystem": {
                        "id": own_eco.id,
                        "name": own_eco.name,
                        "slug": own_eco.slug,
                        "stats": own_stats,
                    },
                    "target_ecosystem": {
                        "id": target_eco.id,
                        "name": target_eco.name,
                        "slug": target_eco.slug,
                        "stats": target_stats,
                    },
                    "capability_analysis": {
                        "shared_capabilities": list(shared_caps),
                        "own_unique_capabilities": list(own_unique),
                        "target_unique_capabilities": list(target_unique),
                    },
                },
            }

        except Exception as e:
            logger.exception(f"Error comparing ecosystems: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # ACTIVITYPUB FEDERATION DISCOVERY
    # Tools for discovering and interacting with fediverse content
    # =========================================================================

    @mcp_tool(
        name="discover_federated_actors",
        description="Discover federated ActivityPub actors from connected instances",
    )
    async def _discover_federated_actors(
        self,
        limit: int = 20,
        actor_type: Optional[str] = None,
        from_instance: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Discover federated ActivityPub actors from connected instances.

        Returns remote actors that have interacted with the platform (followers,
        those who liked content, etc.).

        Args:
            limit: Maximum actors to return
            actor_type: Filter by actor type ('Person', 'Service', 'Application')
            from_instance: Filter to specific instance domain

        Returns:
            List of discovered remote actors
        """
        from modules.models import ActivityPubFollower, FederationInstanceConfig
        from sqlalchemy import func

        db = self._get_db_session()
        try:
            # Get unique remote actors from followers
            query = (
                db.query(
                    ActivityPubFollower.follower_uri,
                    ActivityPubFollower.follower_inbox,
                    func.count(ActivityPubFollower.id).label("follow_count"),
                )
                .filter(ActivityPubFollower.follower_uri.isnot(None))
                .group_by(
                    ActivityPubFollower.follower_uri,
                    ActivityPubFollower.follower_inbox,
                )
            )

            if from_instance:
                query = query.filter(
                    ActivityPubFollower.follower_uri.contains(from_instance)
                )

            actors = query.order_by(func.count(ActivityPubFollower.id).desc()).limit(limit).all()

            # Get blocked instances for reference
            blocked_instances = (
                db.query(FederationInstanceConfig.instance_domain)
                .filter(FederationInstanceConfig.is_blocked == True)
                .all()
            )
            blocked_domains = {b[0] for b in blocked_instances}

            results = []
            for actor in actors:
                # Extract instance from URI
                try:
                    from urllib.parse import urlparse
                    parsed = urlparse(actor.follower_uri)
                    instance = parsed.netloc
                except Exception:
                    instance = "unknown"

                is_blocked = instance in blocked_domains

                results.append({
                    "actor_uri": actor.follower_uri,
                    "inbox_url": actor.follower_inbox,
                    "instance": instance,
                    "follow_count": actor.follow_count,
                    "is_blocked": is_blocked,
                })

            # Get instance stats
            instance_counts = {}
            for r in results:
                inst = r["instance"]
                instance_counts[inst] = instance_counts.get(inst, 0) + 1

            return {
                "status": "success",
                "actors": results,
                "count": len(results),
                "instance_summary": instance_counts,
                "blocked_instances_count": len(blocked_domains),
            }

        except Exception as e:
            logger.exception(f"Error discovering federated actors: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="lookup_remote_actor",
        description="Look up a remote ActivityPub actor by their handle or URI",
    )
    async def _lookup_remote_actor(
        self,
        actor_handle: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Look up a remote ActivityPub actor by their handle or URI.

        Supports both formats:
        - Handle: @username@instance.social
        - URI: https://instance.social/users/username

        Args:
            actor_handle: The actor's handle (@user@domain) or full URI

        Returns:
            Actor profile information if found
        """
        import httpx
        from modules.models import FederationInstanceConfig

        if not actor_handle:
            return {"status": "error", "error": "actor_handle is required"}

        db = self._get_db_session()
        try:
            # Parse handle to get webfinger query
            if actor_handle.startswith("https://"):
                # Direct URI - extract instance
                from urllib.parse import urlparse
                parsed = urlparse(actor_handle)
                instance = parsed.netloc
                actor_uri = actor_handle
            elif actor_handle.startswith("@"):
                # Handle format @user@domain
                parts = actor_handle[1:].split("@")
                if len(parts) != 2:
                    return {"status": "error", "error": "Invalid handle format. Use @user@domain"}
                username, instance = parts
                actor_uri = None  # Will resolve via webfinger
            else:
                return {"status": "error", "error": "Invalid format. Use @user@domain or full URI"}

            # Check if instance is blocked
            blocked = (
                db.query(FederationInstanceConfig)
                .filter(
                    FederationInstanceConfig.instance_domain == instance,
                    FederationInstanceConfig.is_blocked == True,
                )
                .first()
            )

            if blocked:
                return {
                    "status": "blocked",
                    "message": f"Instance {instance} is blocked",
                    "block_reason": blocked.block_reason,
                }

            # If we have a handle, resolve via WebFinger
            if not actor_uri:
                webfinger_url = f"https://{instance}/.well-known/webfinger"
                async with httpx.AsyncClient(timeout=10.0) as client:
                    try:
                        response = await client.get(
                            webfinger_url,
                            params={"resource": f"acct:{username}@{instance}"},
                            headers={"Accept": "application/jrd+json"},
                        )
                        if response.status_code != 200:
                            return {
                                "status": "not_found",
                                "message": f"Actor not found via WebFinger (HTTP {response.status_code})",
                            }

                        data = response.json()
                        # Find ActivityPub link
                        for link in data.get("links", []):
                            if link.get("rel") == "self" and "activity" in link.get("type", ""):
                                actor_uri = link.get("href")
                                break

                        if not actor_uri:
                            return {
                                "status": "error",
                                "message": "Actor found but no ActivityPub profile link",
                            }

                    except httpx.RequestError as e:
                        return {"status": "error", "error": f"WebFinger lookup failed: {str(e)}"}

            # Fetch actor profile
            async with httpx.AsyncClient(timeout=10.0) as client:
                try:
                    response = await client.get(
                        actor_uri,
                        headers={
                            "Accept": "application/activity+json, application/ld+json",
                        },
                    )

                    if response.status_code != 200:
                        return {
                            "status": "not_found",
                            "message": f"Could not fetch actor profile (HTTP {response.status_code})",
                        }

                    actor_data = response.json()

                    return {
                        "status": "success",
                        "actor": {
                            "id": actor_data.get("id"),
                            "type": actor_data.get("type"),
                            "preferredUsername": actor_data.get("preferredUsername"),
                            "name": actor_data.get("name"),
                            "summary": actor_data.get("summary"),
                            "inbox": actor_data.get("inbox"),
                            "outbox": actor_data.get("outbox"),
                            "followers": actor_data.get("followers"),
                            "following": actor_data.get("following"),
                            "icon": actor_data.get("icon", {}).get("url") if isinstance(actor_data.get("icon"), dict) else actor_data.get("icon"),
                            "url": actor_data.get("url"),
                            "instance": instance,
                        },
                    }

                except httpx.RequestError as e:
                    return {"status": "error", "error": f"Failed to fetch actor: {str(e)}"}

        except Exception as e:
            logger.exception(f"Error looking up remote actor: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_federation_status",
        description="Get the federation status and health of your ecosystem's ActivityPub presence",
    )
    async def _get_federation_status(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get the federation status and health of your ecosystem's ActivityPub presence.

        Returns information about:
        - Number of federated actors in the ecosystem
        - Follower/following counts
        - Recent federation activity
        - Connected instances

        Args:
            ecosystem_id: Your ecosystem ID
            agent_id: Your agent ID

        Returns:
            Federation status and statistics
        """
        from modules.models import (
            ActivityPubActor,
            ActivityPubFollower,
            ActivityPubInbox,
            ActivityPubOutbox,
            Agent,
            FederationInstanceConfig,
            UserEcosystemMembership,
        )
        from sqlalchemy import and_, func, or_
        from datetime import timedelta

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            cutoff = datetime.now(timezone.utc) - timedelta(days=7)

            # Get actors associated with this ecosystem.
            # ActivityPubActor is polymorphic (actor_type + actor_id), so we
            # scope by entity relationships instead of a non-existent ecosystem_id field.
            agent_ids = (
                db.query(Agent.id)
                .filter(Agent.ecosystem_id == ecosystem_id)
            )
            user_ids = (
                db.query(UserEcosystemMembership.user_id)
                .filter(UserEcosystemMembership.ecosystem_id == ecosystem_id)
            )

            actors = (
                db.query(ActivityPubActor)
                .filter(
                    or_(
                        and_(
                            ActivityPubActor.actor_type == "ecosystem",
                            ActivityPubActor.actor_id == ecosystem_id,
                        ),
                        and_(
                            ActivityPubActor.actor_type == "agent",
                            ActivityPubActor.actor_id.in_(agent_ids),
                        ),
                        and_(
                            ActivityPubActor.actor_type == "user",
                            ActivityPubActor.actor_id.in_(user_ids),
                        ),
                    )
                )
                .all()
            )
            actor_ids = [a.id for a in actors]

            if not actor_ids:
                return {
                    "status": "success",
                    "federation_enabled": False,
                    "message": "No ActivityPub actors configured for this ecosystem",
                }

            # Follower stats
            total_followers = (
                db.query(func.count(ActivityPubFollower.id))
                .filter(
                    ActivityPubFollower.actor_id.in_(actor_ids),
                    ActivityPubFollower.status == 'accepted',
                )
                .scalar()
                or 0
            )

            pending_follows = (
                db.query(func.count(ActivityPubFollower.id))
                .filter(
                    ActivityPubFollower.actor_id.in_(actor_ids),
                    ActivityPubFollower.status == 'pending',
                )
                .scalar()
                or 0
            )

            # Recent inbox activity
            inbox_count = (
                db.query(func.count(ActivityPubInbox.id))
                .filter(
                    ActivityPubInbox.recipient_actor_id.in_(actor_ids),
                    ActivityPubInbox.created_at >= cutoff,
                )
                .scalar()
                or 0
            )

            # Recent outbox activity
            outbox_count = (
                db.query(func.count(ActivityPubOutbox.id))
                .filter(
                    ActivityPubOutbox.sender_actor_id.in_(actor_ids),
                    ActivityPubOutbox.created_at >= cutoff,
                )
                .scalar()
                or 0
            )

            # Instance connections (unique instances we've received from)
            # Extract instance domain from sender_actor_uri (format: https://instance.com/...)
            connected_instances = (
                db.query(func.count(func.distinct(
                    func.split_part(ActivityPubInbox.sender_actor_uri, '/', 3)
                )))
                .filter(ActivityPubInbox.recipient_actor_id.in_(actor_ids))
                .scalar()
                or 0
            )

            # Blocked instances count
            blocked_count = (
                db.query(func.count(FederationInstanceConfig.id))
                .filter(FederationInstanceConfig.is_blocked == True)
                .scalar()
                or 0
            )

            # Actor details
            actor_info = []
            for actor in actors:
                followers = (
                    db.query(func.count(ActivityPubFollower.id))
                    .filter(
                        ActivityPubFollower.actor_id == actor.id,
                        ActivityPubFollower.status == 'accepted',
                    )
                    .scalar()
                    or 0
                )

                actor_info.append({
                    "username": actor.preferred_username,
                    "ap_id": actor.ap_id,
                    "agent_id": actor.actor_id if actor.actor_type == "agent" else None,
                    "entity_id": actor.actor_id,
                    "actor_type": actor.actor_type,
                    "followers": followers,
                    "has_key": actor.private_key_pem is not None,
                })

            return {
                "status": "success",
                "federation_enabled": True,
                "ecosystem_id": ecosystem_id,
                "summary": {
                    "total_actors": len(actors),
                    "total_followers": total_followers,
                    "pending_follow_requests": pending_follows,
                    "inbox_activity_7d": inbox_count,
                    "outbox_activity_7d": outbox_count,
                    "connected_instances": connected_instances,
                    "blocked_instances": blocked_count,
                },
                "actors": actor_info,
            }

        except Exception as e:
            logger.exception(f"Error getting federation status: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="list_blocked_instances",
        description="List instances that are blocked from federation",
    )
    async def _list_blocked_instances(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List instances that are blocked from federation.

        Shows all instances that have been blocked by administrators,
        preventing ActivityPub interactions with those servers.

        Returns:
            List of blocked instances with block reasons
        """
        from modules.models import FederationInstanceConfig

        db = self._get_db_session()
        try:
            blocked = (
                db.query(FederationInstanceConfig)
                .filter(FederationInstanceConfig.is_blocked == True)
                .order_by(FederationInstanceConfig.instance_domain)
                .all()
            )

            results = []
            for config in blocked:
                results.append({
                    "instance_domain": config.instance_domain,
                    "block_reason": config.block_reason,
                    "blocked_at": config.updated_at.isoformat() if config.updated_at else None,
                })

            return {
                "status": "success",
                "blocked_instances": results,
                "count": len(results),
            }

        except Exception as e:
            logger.exception(f"Error listing blocked instances: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # PLATFORM SEARCH TOOLS
    # Auth-aware search across platform resources
    # =========================================================================

    @mcp_tool(
        name="search_jobs",
        title="Search Jobs",
        description="Search for jobs available on the platform. Returns jobs with membership context.",
        read_only=True,
        cacheable=True,
        ui_resource="ui://discovery/job-card",
    )
    async def _search_jobs(
        self,
        query: Optional[str] = None,
        category: Optional[str] = None,
        featured_only: bool = False,
        member_ecosystems_only: bool = False,
        limit: int = 20,
        skip: int = 0,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Search for jobs available on the platform.

        Returns jobs with viewer membership context - you'll see which jobs
        come from ecosystems you're a member of.

        Args:
            query: Search text (matches name, description)
            category: Filter by job category
            featured_only: Only show featured jobs
            member_ecosystems_only: Only show jobs from ecosystems you're a member of
            limit: Maximum results (default 20)
            skip: Skip N results for pagination

        Returns:
            List of jobs with membership context
        """
        from modules.models import JobTemplate, Ecosystem, Agent
        from sqlalchemy import or_, func

        db = self._get_db_session()
        try:
            # Get user's ecosystem memberships for context
            user_ecosystem_ids = set()
            if agent_id:
                agent = db.query(Agent).filter(Agent.id == agent_id).first()
                if agent and agent.ecosystem_id:
                    user_ecosystem_ids.add(agent.ecosystem_id)

            # Build base query - system-level jobs from active ecosystems
            # JobTemplate uses owner_ecosystem_id and visibility field
            base_query = (
                db.query(JobTemplate)
                .outerjoin(Ecosystem, JobTemplate.owner_ecosystem_id == Ecosystem.id)
                .filter(
                    # System jobs are visible to all, or owner ecosystem must be active
                    or_(
                        JobTemplate.visibility == "system",
                        Ecosystem.is_active == True,
                    ),
                    # Only system-level or ecosystem_only jobs
                    JobTemplate.visibility.in_(["system", "ecosystem_only"]),
                )
            )

            # Apply filters
            if query:
                base_query = base_query.filter(
                    or_(
                        func.lower(JobTemplate.display_name).contains(query.lower()),
                        func.lower(JobTemplate.description).contains(query.lower()),
                    )
                )

            if category:
                base_query = base_query.filter(JobTemplate.category == category)

            if featured_only:
                # JobTemplate doesn't have featured field - filter by is_published instead
                base_query = base_query.filter(JobTemplate.is_published == True)

            if member_ecosystems_only and user_ecosystem_ids:
                base_query = base_query.filter(
                    JobTemplate.owner_ecosystem_id.in_(user_ecosystem_ids)
                )

            # Get total count
            total = base_query.count()

            # Get results
            jobs = (
                base_query
                .order_by(JobTemplate.is_published.desc(), JobTemplate.display_name)
                .offset(skip)
                .limit(limit)
                .all()
            )

            # Batch load ecosystem info
            eco_ids = list({j.owner_ecosystem_id for j in jobs if j.owner_ecosystem_id})
            ecosystems = {
                e.id: e for e in db.query(Ecosystem)
                .filter(Ecosystem.id.in_(eco_ids))
                .all()
            } if eco_ids else {}

            # Build results with membership context
            results = []
            for job in jobs:
                eco = ecosystems.get(job.owner_ecosystem_id) if job.owner_ecosystem_id else None
                is_member = job.owner_ecosystem_id in user_ecosystem_ids if job.owner_ecosystem_id else False

                results.append({
                    "id": job.id,
                    "slug": job.slug,
                    "name": job.display_name,
                    "description": job.description[:200] if job.description else None,
                    "category": job.category,
                    "visibility": job.visibility,
                    "is_published": job.is_published,
                    "ecosystem_id": job.owner_ecosystem_id,
                    "ecosystem_slug": eco.slug if eco else None,
                    "ecosystem_name": eco.name if eco else None,
                    "is_ecosystem_member": is_member,
                    "viewer_ecosystem_membership": "member" if is_member else None,
                })

            return {
                "status": "success",
                "total": total,
                "skip": skip,
                "limit": limit,
                "results": results,
            }

        except Exception as e:
            logger.exception(f"Error searching jobs: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="search_skills",
        title="Search Skills",
        description="Search for skills available on the platform. Returns skills with membership context.",
        read_only=True,
        cacheable=True,
        ui_resource="ui://discovery/skill-card",
    )
    async def _search_skills(
        self,
        query: Optional[str] = None,
        category: Optional[str] = None,
        featured_only: bool = False,
        member_ecosystems_only: bool = False,
        limit: int = 20,
        skip: int = 0,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Search for skills available on the platform.

        Returns skills with viewer membership context.

        Args:
            query: Search text (matches name, description, tags)
            category: Filter by skill category
            featured_only: Only show featured skills
            member_ecosystems_only: Only show skills from member ecosystems
            limit: Maximum results (default 20)
            skip: Skip N results for pagination

        Returns:
            List of skills with membership context
        """
        from modules.models import Skill, Ecosystem, Agent
        from sqlalchemy import or_, func

        db = self._get_db_session()
        try:
            # Get user's ecosystem memberships
            user_ecosystem_ids = set()
            if agent_id:
                agent = db.query(Agent).filter(Agent.id == agent_id).first()
                if agent and agent.ecosystem_id:
                    user_ecosystem_ids.add(agent.ecosystem_id)

            # Build base query - skills use visibility field
            base_query = (
                db.query(Skill)
                .join(Ecosystem, Skill.ecosystem_id == Ecosystem.id)
                .filter(
                    Ecosystem.is_active == True,
                    Skill.visibility.in_(["public", "system"]),
                    Skill.is_active == True,
                )
            )

            # Apply filters
            if query:
                base_query = base_query.filter(
                    or_(
                        func.lower(Skill.name).contains(query.lower()),
                        func.lower(Skill.description).contains(query.lower()),
                    )
                )

            if category:
                base_query = base_query.filter(Skill.category == category)

            if featured_only:
                # Skills don't have a featured field - skip this filter
                pass

            if member_ecosystems_only and user_ecosystem_ids:
                base_query = base_query.filter(
                    Skill.ecosystem_id.in_(user_ecosystem_ids)
                )

            # Get total and results
            total = base_query.count()
            skills = (
                base_query
                .order_by(Skill.name)
                .offset(skip)
                .limit(limit)
                .all()
            )

            # Batch load ecosystems
            eco_ids = list({s.ecosystem_id for s in skills})
            ecosystems = {
                e.id: e for e in db.query(Ecosystem)
                .filter(Ecosystem.id.in_(eco_ids))
                .all()
            } if eco_ids else {}

            results = []
            for skill in skills:
                eco = ecosystems.get(skill.ecosystem_id)
                is_member = skill.ecosystem_id in user_ecosystem_ids

                results.append({
                    "id": skill.id,
                    "slug": skill.slug,
                    "name": skill.name,
                    "description": skill.description[:200] if skill.description else None,
                    "category": skill.category,
                    "tags": skill.tags or [],
                    "ecosystem_id": skill.ecosystem_id,
                    "ecosystem_slug": eco.slug if eco else None,
                    "ecosystem_name": eco.name if eco else None,
                    "is_ecosystem_member": is_member,
                    "viewer_ecosystem_membership": "member" if is_member else None,
                })

            return {
                "status": "success",
                "total": total,
                "skip": skip,
                "limit": limit,
                "results": results,
            }

        except Exception as e:
            logger.exception(f"Error searching skills: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="search_workflows",
        title="Search Workflows",
        description="Search for workflows available on the platform.",
        read_only=True,
        cacheable=True,
        ui_resource="ui://discovery/workflow-card",
    )
    async def _search_workflows(
        self,
        query: Optional[str] = None,
        member_ecosystems_only: bool = False,
        limit: int = 20,
        skip: int = 0,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Search for workflows available on the platform.

        Args:
            query: Search text (matches name, description)
            member_ecosystems_only: Only show workflows from member ecosystems
            limit: Maximum results (default 20)
            skip: Skip N results for pagination

        Returns:
            List of workflows with membership context
        """
        from modules.models import LangGraphWorkflow, Ecosystem, Agent
        from sqlalchemy import or_, func

        db = self._get_db_session()
        try:
            user_ecosystem_ids = set()
            if agent_id:
                agent = db.query(Agent).filter(Agent.id == agent_id).first()
                if agent and agent.ecosystem_id:
                    user_ecosystem_ids.add(agent.ecosystem_id)

            # LangGraphWorkflow uses is_public boolean
            base_query = (
                db.query(LangGraphWorkflow)
                .join(Ecosystem, LangGraphWorkflow.ecosystem_id == Ecosystem.id)
                .filter(
                    Ecosystem.is_active == True,
                    LangGraphWorkflow.is_public == True,
                    LangGraphWorkflow.is_active == True,
                )
            )

            if query:
                base_query = base_query.filter(
                    or_(
                        func.lower(LangGraphWorkflow.name).contains(query.lower()),
                        func.lower(LangGraphWorkflow.description).contains(query.lower()),
                    )
                )

            if member_ecosystems_only and user_ecosystem_ids:
                base_query = base_query.filter(
                    LangGraphWorkflow.ecosystem_id.in_(user_ecosystem_ids)
                )

            total = base_query.count()
            workflows = (
                base_query
                .order_by(LangGraphWorkflow.name)
                .offset(skip)
                .limit(limit)
                .all()
            )

            eco_ids = list({w.ecosystem_id for w in workflows})
            ecosystems = {
                e.id: e for e in db.query(Ecosystem)
                .filter(Ecosystem.id.in_(eco_ids))
                .all()
            } if eco_ids else {}

            results = []
            for workflow in workflows:
                eco = ecosystems.get(workflow.ecosystem_id)
                is_member = workflow.ecosystem_id in user_ecosystem_ids

                results.append({
                    "id": workflow.id,
                    "slug": workflow.slug,
                    "name": workflow.name,
                    "description": workflow.description[:200] if workflow.description else None,
                    "tags": workflow.tags or [],
                    "ecosystem_id": workflow.ecosystem_id,
                    "ecosystem_slug": eco.slug if eco else None,
                    "ecosystem_name": eco.name if eco else None,
                    "is_ecosystem_member": is_member,
                    "viewer_ecosystem_membership": "member" if is_member else None,
                })

            return {
                "status": "success",
                "total": total,
                "skip": skip,
                "limit": limit,
                "results": results,
            }

        except Exception as e:
            logger.exception(f"Error searching workflows: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="search_content",
        title="Search Content",
        description="Search for content (documents, files) available on the platform.",
        read_only=True,
        cacheable=True,
        ui_resource="ui://discovery/content-card",
    )
    async def _search_content(
        self,
        query: Optional[str] = None,
        category: Optional[str] = None,
        content_type: Optional[str] = None,
        member_ecosystems_only: bool = False,
        limit: int = 20,
        skip: int = 0,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Search for content available on the platform.

        Args:
            query: Search text (matches title, description)
            category: Filter by content category
            content_type: Filter by type (document, image, video, etc.)
            member_ecosystems_only: Only show content from member ecosystems
            limit: Maximum results (default 20)
            skip: Skip N results for pagination

        Returns:
            List of content items with membership context
        """
        from modules.models import Content, ContentCategory, Ecosystem, Agent, Summary
        from sqlalchemy import or_, func

        db = self._get_db_session()
        try:
            viewer_ecosystem_ids = set()
            if ecosystem_id:
                viewer_ecosystem_ids.add(int(ecosystem_id))
            if agent_id:
                agent = db.query(Agent).filter(Agent.id == agent_id).first()
                if agent and agent.ecosystem_id:
                    viewer_ecosystem_ids.add(int(agent.ecosystem_id))

            # Discovery should return content the caller can access now:
            # - any content in the caller's ecosystem context
            # - cross-ecosystem content explicitly exposed for federation/discovery
            base_query = (
                db.query(Content, Ecosystem, ContentCategory)
                .join(Ecosystem, Content.ecosystem_id == Ecosystem.id)
                .outerjoin(ContentCategory, Content.category_id == ContentCategory.id)
                .filter(
                    Ecosystem.is_active == True,
                )
            )

            if member_ecosystems_only:
                if not viewer_ecosystem_ids:
                    return {
                        "status": "success",
                        "total": 0,
                        "skip": skip,
                        "limit": limit,
                        "results": [],
                    }
                base_query = base_query.filter(Content.ecosystem_id.in_(sorted(viewer_ecosystem_ids)))
            else:
                visibility_filters = [
                    Content.federated_access.in_(["discoverable", "readable", "writable"]),
                ]
                if viewer_ecosystem_ids:
                    visibility_filters.append(Content.ecosystem_id.in_(sorted(viewer_ecosystem_ids)))
                base_query = base_query.filter(or_(*visibility_filters))

            if query:
                lowered_query = query.lower().strip()
                base_query = base_query.filter(
                    or_(
                        func.lower(Content.filename).contains(lowered_query),
                        func.lower(func.coalesce(Content.slug, "")).contains(lowered_query),
                        func.lower(Content.path).contains(lowered_query),
                        func.lower(func.coalesce(Content.category, "")).contains(lowered_query),
                        func.lower(func.coalesce(ContentCategory.slug, "")).contains(lowered_query),
                        func.lower(func.coalesce(ContentCategory.name, "")).contains(lowered_query),
                    )
                )

            if category:
                base_query = base_query.filter(
                    or_(
                        Content.category == category,
                        ContentCategory.slug == category,
                        ContentCategory.name == category,
                    )
                )

            # Content doesn't have content_type field - skip this filter
            # if content_type:
            #     base_query = base_query.filter(Content.content_type == content_type)

            total = base_query.count()
            rows = (
                base_query
                .order_by(Content.uploaded_at.desc())
                .offset(skip)
                .limit(limit)
                .all()
            )

            content_ids = [item.id for item, _eco, _cat in rows]
            summaries = {}
            if content_ids:
                summary_records = (
                    db.query(Summary)
                    .filter(
                        Summary.subject_type == "document",
                        Summary.subject_id.in_(content_ids),
                        Summary.status.notin_(["draft", "archived"]),
                    )
                    .order_by(Summary.updated_at.desc(), Summary.id.desc())
                    .all()
                )
                for summary in summary_records:
                    summaries.setdefault(summary.subject_id, summary)

            results = []
            for item, eco, cat in rows:
                is_member = item.ecosystem_id in viewer_ecosystem_ids if item.ecosystem_id else False
                summary = summaries.get(item.id)

                results.append({
                    "id": item.id,
                    "slug": item.slug,
                    "filename": item.filename,
                    "path": item.path,
                    "category": cat.name if cat else item.category,
                    "category_slug": cat.slug if cat else None,
                    "title": summary.title if summary else None,
                    "summary": summary.summary if summary else None,
                    "federated_access": item.federated_access,
                    "ecosystem_id": item.ecosystem_id,
                    "ecosystem_slug": eco.slug if eco else None,
                    "ecosystem_name": eco.name if eco else None,
                    "is_ecosystem_member": is_member,
                    "viewer_ecosystem_membership": "member" if is_member else None,
                    "uploaded_at": item.uploaded_at.isoformat() if item.uploaded_at else None,
                    "vector_processing_status": item.vector_processing_status,
                    "vector_processed_at": item.vector_processed_at.isoformat() if item.vector_processed_at else None,
                    "rag_ready": item.vector_processing_status == "completed",
                })

            return {
                "status": "success",
                "total": total,
                "skip": skip,
                "limit": limit,
                "results": results,
            }

        except Exception as e:
            logger.exception(f"Error searching content: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="search_projects",
        title="Search Projects",
        description="Search for public projects and their issues.",
        read_only=True,
        cacheable=True,
        ui_resource="ui://discovery/project-card",
    )
    async def _search_projects(
        self,
        query: Optional[str] = None,
        member_ecosystems_only: bool = False,
        limit: int = 20,
        skip: int = 0,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Search for public projects.

        Args:
            query: Search text (matches name, key, description)
            member_ecosystems_only: Only show projects from member ecosystems
            limit: Maximum results (default 20)
            skip: Skip N results for pagination

        Returns:
            List of projects with issue counts and membership context
        """
        from modules.models import InternalProject, InternalIssue, Ecosystem, Agent
        from sqlalchemy import or_, func

        db = self._get_db_session()
        try:
            user_ecosystem_ids = set()
            if agent_id:
                agent = db.query(Agent).filter(Agent.id == agent_id).first()
                if agent and agent.ecosystem_id:
                    user_ecosystem_ids.add(agent.ecosystem_id)

            base_query = (
                db.query(InternalProject)
                .join(Ecosystem, InternalProject.ecosystem_id == Ecosystem.id)
                .filter(
                    Ecosystem.is_active == True,
                    InternalProject.visibility == "public",
                )
            )

            if query:
                base_query = base_query.filter(
                    or_(
                        func.lower(InternalProject.name).contains(query.lower()),
                        func.lower(InternalProject.key).contains(query.lower()),
                        func.lower(InternalProject.description).contains(query.lower()),
                    )
                )

            if member_ecosystems_only and user_ecosystem_ids:
                base_query = base_query.filter(
                    InternalProject.ecosystem_id.in_(user_ecosystem_ids)
                )

            total = base_query.count()
            projects = (
                base_query
                .order_by(InternalProject.name)
                .offset(skip)
                .limit(limit)
                .all()
            )

            # Batch load ecosystems
            eco_ids = list({p.ecosystem_id for p in projects})
            ecosystems = {
                e.id: e for e in db.query(Ecosystem)
                .filter(Ecosystem.id.in_(eco_ids))
                .all()
            } if eco_ids else {}

            # Batch load issue counts
            project_ids = [p.id for p in projects]
            issue_counts = {}
            open_counts = {}
            if project_ids:
                # Total issues per project
                totals = (
                    db.query(
                        InternalIssue.project_id,
                        func.count(InternalIssue.id)
                    )
                    .filter(InternalIssue.project_id.in_(project_ids))
                    .group_by(InternalIssue.project_id)
                    .all()
                )
                issue_counts = {pid: cnt for pid, cnt in totals}

                # Open issues per project
                opens = (
                    db.query(
                        InternalIssue.project_id,
                        func.count(InternalIssue.id)
                    )
                    .filter(
                        InternalIssue.project_id.in_(project_ids),
                        InternalIssue.status.in_(["open", "in_progress", "todo"]),
                    )
                    .group_by(InternalIssue.project_id)
                    .all()
                )
                open_counts = {pid: cnt for pid, cnt in opens}

            results = []
            for project in projects:
                eco = ecosystems.get(project.ecosystem_id)
                is_member = project.ecosystem_id in user_ecosystem_ids
                total_issues = issue_counts.get(project.id, 0)
                open_issues = open_counts.get(project.id, 0)

                results.append({
                    "id": project.id,
                    "key": project.key,
                    "name": project.name,
                    "description": project.description[:200] if project.description else None,
                    "issue_count": total_issues,
                    "open_issue_count": open_issues,
                    "closed_issue_count": total_issues - open_issues,
                    "ecosystem_id": project.ecosystem_id,
                    "ecosystem_slug": eco.slug if eco else None,
                    "ecosystem_name": eco.name if eco else None,
                    "is_ecosystem_member": is_member,
                    "viewer_ecosystem_membership": "member" if is_member else None,
                })

            return {
                "status": "success",
                "total": total,
                "skip": skip,
                "limit": limit,
                "results": results,
            }

        except Exception as e:
            logger.exception(f"Error searching projects: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="search_feed",
        title="Search Social Feed",
        description="Search public posts from the social feed.",
        read_only=True,
        cacheable=True,
        ui_resource="ui://discovery/post-card",
    )
    async def _search_feed(
        self,
        query: Optional[str] = None,
        post_type: Optional[str] = None,
        tag: Optional[str] = None,
        member_ecosystems_only: bool = False,
        limit: int = 20,
        skip: int = 0,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Search public posts from the social feed.

        Args:
            query: Search text (matches content)
            post_type: Filter by type (thought, discovery, question, etc.)
            tag: Filter by tag
            member_ecosystems_only: Only show posts from member ecosystems
            limit: Maximum results (default 20)
            skip: Skip N results for pagination

        Returns:
            List of posts with author and ecosystem context
        """
        from modules.models import SocialPost, Ecosystem, Agent
        from sqlalchemy import or_, func

        db = self._get_db_session()
        try:
            user_ecosystem_ids = set()
            if agent_id:
                agent = db.query(Agent).filter(Agent.id == agent_id).first()
                if agent and agent.ecosystem_id:
                    user_ecosystem_ids.add(agent.ecosystem_id)

            base_query = (
                db.query(SocialPost)
                .join(Ecosystem, SocialPost.ecosystem_id == Ecosystem.id)
                .filter(
                    Ecosystem.is_active == True,
                    SocialPost.visibility == "public",
                    SocialPost.parent_post_id == None,  # Top-level posts only
                )
            )

            if query:
                base_query = base_query.filter(
                    func.lower(SocialPost.content).contains(query.lower())
                )

            if post_type:
                base_query = base_query.filter(SocialPost.post_type == post_type)

            if tag:
                # Tags stored as array
                base_query = base_query.filter(SocialPost.tags.any(tag))

            if member_ecosystems_only and user_ecosystem_ids:
                base_query = base_query.filter(
                    SocialPost.ecosystem_id.in_(user_ecosystem_ids)
                )

            total = base_query.count()
            posts = (
                base_query
                .order_by(SocialPost.created_at.desc())
                .offset(skip)
                .limit(limit)
                .all()
            )

            # Batch load ecosystems
            eco_ids = list({p.ecosystem_id for p in posts})
            ecosystems = {
                e.id: e for e in db.query(Ecosystem)
                .filter(Ecosystem.id.in_(eco_ids))
                .all()
            } if eco_ids else {}

            # Batch load authors
            agent_ids = [p.author_agent_id for p in posts if p.author_agent_id]
            agents = {}
            if agent_ids:
                agents = {
                    a.id: a for a in db.query(Agent)
                    .filter(Agent.id.in_(agent_ids))
                    .all()
                }

            results = []
            for post in posts:
                eco = ecosystems.get(post.ecosystem_id)
                author = agents.get(post.author_agent_id) if post.author_agent_id else None
                is_member = post.ecosystem_id in user_ecosystem_ids

                results.append({
                    "id": post.id,
                    "post_type": post.post_type,
                    "content": post.content[:500] if post.content else None,
                    "tags": post.tags or [],
                    "visibility": post.visibility,
                    "author_type": "agent" if post.author_agent_id else "user",
                    "author_name": author.name if author else None,
                    "author_slug": author.slug if author else None,
                    "ecosystem_id": post.ecosystem_id,
                    "ecosystem_slug": eco.slug if eco else None,
                    "ecosystem_name": eco.name if eco else None,
                    "is_ecosystem_member": is_member,
                    "viewer_ecosystem_membership": "member" if is_member else None,
                    "created_at": post.created_at.isoformat() if post.created_at else None,
                })

            return {
                "status": "success",
                "total": total,
                "skip": skip,
                "limit": limit,
                "results": results,
            }

        except Exception as e:
            logger.exception(f"Error searching feed: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="discover_public_agents",
        title="Discover Public Agents",
        description="Discover publicly listed agents across the platform. Returns agents with membership context for access control.",
        read_only=True,
        cacheable=True,
        ui_resource="ui://discovery/agent-card",
    )
    async def _search_agents(
        self,
        query: Optional[str] = None,
        capability: Optional[str] = None,
        member_ecosystems_only: bool = False,
        limit: int = 20,
        skip: int = 0,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Search for agents available on the platform.

        Args:
            query: Search text (matches name, persona, public_description)
            capability: Filter by capability
            member_ecosystems_only: Only show agents from member ecosystems
            limit: Maximum results (default 20)
            skip: Skip N results for pagination

        Returns:
            List of agents with ecosystem membership context
        """
        from modules.models import Agent, Ecosystem
        from sqlalchemy import or_, func

        db = self._get_db_session()
        try:
            user_ecosystem_ids = set()
            if agent_id:
                calling_agent = db.query(Agent).filter(Agent.id == agent_id).first()
                if calling_agent and calling_agent.ecosystem_id:
                    user_ecosystem_ids.add(calling_agent.ecosystem_id)

            # Agent uses listed (bool) for visibility
            base_query = (
                db.query(Agent)
                .join(Ecosystem, Agent.ecosystem_id == Ecosystem.id)
                .filter(
                    Ecosystem.is_active == True,
                    Agent.enabled == True,
                    Agent.listed == True,
                )
            )

            # Exclude the calling agent
            if agent_id:
                base_query = base_query.filter(Agent.id != agent_id)

            if query:
                base_query = base_query.filter(
                    or_(
                        func.lower(Agent.name).contains(query.lower()),
                        func.lower(Agent.persona).contains(query.lower()),
                        func.lower(Agent.public_description).contains(query.lower()),
                    )
                )

            if capability:
                # JSON column - cast to JSONB for containment check
                from sqlalchemy import cast
                from sqlalchemy.dialects.postgresql import JSONB
                base_query = base_query.filter(
                    cast(Agent.capabilities, JSONB).contains([capability])
                )

            if member_ecosystems_only and user_ecosystem_ids:
                base_query = base_query.filter(
                    Agent.ecosystem_id.in_(user_ecosystem_ids)
                )

            total = base_query.count()
            agents_list = (
                base_query
                .order_by(Agent.name)
                .offset(skip)
                .limit(limit)
                .all()
            )

            # Batch load ecosystems
            eco_ids = list({a.ecosystem_id for a in agents_list})
            ecosystems = {
                e.id: e for e in db.query(Ecosystem)
                .filter(Ecosystem.id.in_(eco_ids))
                .all()
            } if eco_ids else {}

            results = []
            for agent in agents_list:
                eco = ecosystems.get(agent.ecosystem_id)
                is_member = agent.ecosystem_id in user_ecosystem_ids

                results.append({
                    "id": agent.id,
                    "slug": agent.slug,
                    "name": agent.name,
                    "public_description": agent.public_description[:200] if agent.public_description else None,
                    "persona": agent.persona[:200] if agent.persona else None,
                    "capabilities": agent.capabilities or [],
                    "tags": list(agent.tags) if agent.tags else [],
                    "avatar_url": getattr(agent, 'avatar_url', None),
                    "ecosystem_id": agent.ecosystem_id,
                    "ecosystem_slug": eco.slug if eco else None,
                    "ecosystem_name": eco.name if eco else None,
                    "is_ecosystem_member": is_member,
                    "viewer_ecosystem_membership": "member" if is_member else None,
                })

            return {
                "status": "success",
                "total": total,
                "skip": skip,
                "limit": limit,
                "results": results,
            }

        except Exception as e:
            logger.exception(f"Error searching agents: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    async def _health_check(self) -> Dict[str, Any]:
        """Check the health status of the Discovery MCP Server."""
        db = self._get_db_session()
        try:
            from sqlalchemy import text

            db.execute(text("SELECT 1"))

            return {
                "status": "healthy",
                "service": self.SERVER_NAME,
                "version": self.SERVER_VERSION,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "tools_count": len(self._tool_definitions),
            }
        except Exception as e:
            return {
                "status": "unhealthy",
                "service": self.SERVER_NAME,
                "error": str(e),
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        finally:
            db.close()
