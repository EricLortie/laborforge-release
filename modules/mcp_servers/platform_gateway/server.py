"""
Platform Gateway Server (formerly "webmcp_gateway").

Backend cross-ecosystem aggregator. Provides single-call platform
discovery and multi-ecosystem content search so callers — browser
agents, server-side agents, or external clients — can orient
themselves without iterating every MCP server.

Key responsibilities:
1. Aggregates multiple API calls into single tool responses.
2. Includes navigation hints and canonical resource URLs.
3. Surfaces cross-ecosystem content with public-only filtering.
4. Acts as an aggregator endpoint for catalog exploration.

NAMING HISTORY: this server was previously called "platform-gateway".
The name collided with the W3C WebMCP browser-side spec (which is a
different thing entirely — see frontend/src/webmcp/ for that). Renamed
to "platform-gateway" to reflect what it actually does.

References:
- MCP Apps (SEP-1865): https://spec.modelcontextprotocol.io/apps/
"""

from typing import Dict, List, Optional, Any
import logging

from modules.mcp_servers._framework.base_server import BaseMCPServer
from modules.mcp_servers._framework.decorators import mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate
from modules.database import SessionLocal
from modules.models import Ecosystem, Agent, Content, SocialRoom, SocialPost

logger = logging.getLogger(__name__)


class PlatformGatewayServer(BaseMCPServer):
    @staticmethod
    def _is_public_ecosystem(eco: Ecosystem) -> bool:
        access_level = (eco.access_level or "").lower()
        return bool(eco.is_active and eco.listed and access_level in {"public", "open"})

    """Cross-ecosystem aggregator for platform-level discovery and search."""

    SERVER_NAME = "platform-gateway"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = (
        "Cross-ecosystem backend gateway — aggregated platform discovery "
        "and multi-ecosystem content search for agents and clients."
    )

    @mcp_tool(
        name="discover_platform",
        description=(
            "Comprehensive platform discovery - ecosystems, agents, content, and activity "
            "in one call. Optimized for AI agents exploring LaborForge. Returns featured "
            "ecosystems, popular agents, recent content, and platform statistics."
        ),
        read_only=True,
        estimated_duration=DurationEstimate.MODERATE
    )
    async def _discover_platform(
        self,
        include_featured: bool = True,
        include_recent: bool = True,
        include_stats: bool = True,
        limit: int = 10,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Single-call platform discovery for WebMCP agents."""

        db = SessionLocal()
        try:
            result: Dict[str, Any] = {}

            if include_featured:
                result["featured_ecosystems"] = self._get_featured_ecosystems(db, limit=6)
                result["featured_agents"] = self._get_featured_agents(db, limit=8)

            if include_recent:
                result["recent_content"] = self._get_recent_content(db, limit=limit)
                result["recent_social"] = self._get_recent_social(db, limit=5)

            if include_stats:
                result["platform_stats"] = self._get_platform_stats(db)

            # Navigation hints for the agent
            result["_navigation"] = {
                "ecosystems": "/discover",
                "agents": "/discover/agents",
                "content": "/discover/content",
                "social": "/discover/feed",
                "skills": "/discover/skills",
                "jobs": "/discover/jobs",
                "projects": "/discover/projects",
                "media": {
                    "images": "/discover/images",
                    "videos": "/discover/videos",
                    "audio": "/discover/audio"
                }
            }

            result["_webmcp"] = {
                "version": "2026-02",
                "spec": "https://webmachinelearning.github.io/webmcp/"
            }

            return result

        except Exception as e:
            logger.error("Error in discover_platform: %s", e)
            return {"error": "Platform discovery unavailable"}
        finally:
            db.close()

    @mcp_tool(
        name="cross_ecosystem_search",
        description=(
            "Search across all ecosystems with public content indexing enabled. "
            "Returns aggregated results from multiple knowledge bases with source "
            "ecosystem attribution. Useful for finding information across the platform."
        ),
        read_only=True,
        estimated_duration=DurationEstimate.MODERATE
    )
    async def _cross_ecosystem_search(
        self,
        query: str,
        content_types: Optional[List[str]] = None,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Cross-ecosystem search optimized for WebMCP."""

        db = SessionLocal()
        try:
            # Get ecosystems with public content indexing
            all_ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()  # noqa: E712

            # Filter to those with public content
            public_ecosystems = [
                e for e in all_ecosystems
                if self._is_public_ecosystem(e)
                and e.settings
                and e.settings.get("content_publicly_searchable", False)
            ]

            results: Dict[str, Any] = {
                "query": query,
                "results": [],
                "source_ecosystems": [],
                "total": 0
            }

            if not public_ecosystems:
                return results

            # Search each ecosystem's content
            per_eco_limit = max(1, limit // len(public_ecosystems))

            for eco in public_ecosystems:
                # Build content query
                content_query = db.query(Content).filter(
                    Content.ecosystem_id == eco.id
                )

                # Apply search filter on filename and category
                if query:
                    search_filter = (
                        Content.filename.ilike(f"%{query}%") |
                        Content.category.ilike(f"%{query}%")
                    )
                    content_query = content_query.filter(search_filter)

                # Apply category filter
                if content_types:
                    content_query = content_query.filter(
                        Content.category.in_(content_types)
                    )

                eco_content = content_query.limit(per_eco_limit).all()

                for item in eco_content:
                    results["results"].append({
                        "id": item.id,
                        "filename": item.filename,
                        "category": item.category,
                        "url": f"/discover/ecosystem/{eco.slug}/content/{item.category}/{item.slug}" if item.slug else f"/discover/ecosystem/{eco.slug}/content/{item.category}/view/{item.id}",
                        "source_ecosystem": {
                            "id": eco.id,
                            "slug": eco.slug,
                            "name": eco.name
                        }
                    })

                if eco_content:
                    results["source_ecosystems"].append({
                        "slug": eco.slug,
                        "name": eco.name,
                        "result_count": len(eco_content)
                    })

            results["total"] = len(results["results"])

            return results

        except Exception as e:
            logger.error("Error in cross_ecosystem_search: %s", e)
            return {"error": "Search unavailable", "query": query}
        finally:
            db.close()

    @mcp_tool(
        name="get_ecosystem_capabilities",
        description=(
            "Get detailed capabilities of an ecosystem including available agents, "
            "content types, interaction policies, and fork options. Useful for "
            "understanding what an ecosystem offers before interacting."
        ),
        read_only=True,
        estimated_duration=DurationEstimate.FAST
    )
    async def _get_ecosystem_capabilities(
        self,
        ecosystem_slug: str,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Detailed ecosystem capabilities for WebMCP tool registration."""

        db = SessionLocal()
        try:
            eco = db.query(Ecosystem).filter(
                Ecosystem.slug == ecosystem_slug,
                Ecosystem.is_active == True
            ).first()

            if not eco:
                return {"error": "Ecosystem not found", "slug": ecosystem_slug}
            if not self._is_public_ecosystem(eco):
                return {"error": "Ecosystem not publicly accessible", "slug": ecosystem_slug}

            agents = db.query(Agent).filter(
                Agent.ecosystem_id == eco.id,
                Agent.enabled == True,
                Agent.listed == True
            ).all()

            rooms = db.query(SocialRoom).filter(
                SocialRoom.owner_ecosystem_id == eco.id
            ).all()

            return {
                "ecosystem": {
                    "id": eco.id,
                    "slug": eco.slug,
                    "name": eco.name,
                    "description": eco.description,
                    "access_level": eco.access_level,
                    "fork_policy": eco.fork_policy,
                    "interaction_policy": eco.interaction_policy,
                    "logo_url": eco.logo_url,
                    "cover_photo_url": eco.cover_photo_url
                },
                "agents": [
                    {
                        "slug": a.slug,
                        "name": a.name,
                        "description": a.public_description or a.description,
                        "capabilities": a.capabilities or [],
                        "avatar_url": a.avatar_url,
                        "chat_url": f"/discover/agents/{a.slug}"
                    }
                    for a in agents
                ],
                "rooms": [
                    {
                        "slug": r.slug,
                        "name": r.display_name,
                        "scope": r.scope,
                        "url": "/discover/rooms"
                    }
                    for r in rooms
                ],
                "content_publicly_searchable": (
                    eco.settings.get("content_publicly_searchable", False)
                    if eco.settings else False
                ),
                "available_actions": self._get_ecosystem_actions(eco),
                "_navigation": {
                    "detail": f"/discover/ecosystem/{eco.slug}",
                    "content": f"/discover/ecosystem/{eco.slug}/content",
                    "agents": f"/discover/ecosystem/{eco.slug}"
                }
            }

        except Exception as e:
            logger.error("Error in get_ecosystem_capabilities: %s", e)
            return {"error": "Capability lookup unavailable", "slug": ecosystem_slug}
        finally:
            db.close()

    @mcp_tool(
        name="list_public_agents",
        description=(
            "List public AI agents available for conversation across the platform. "
            "Supports filtering by ecosystem and capabilities. Returns agent details "
            "including chat URLs."
        ),
        read_only=True,
        estimated_duration=DurationEstimate.FAST
    )
    async def _list_public_agents(
        self,
        ecosystem_slug: Optional[str] = None,
        capability: Optional[str] = None,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """List public agents for WebMCP discovery."""

        db = SessionLocal()
        try:
            query = (
                db.query(Agent)
                .join(Ecosystem, Ecosystem.id == Agent.ecosystem_id)
                .filter(
                    Agent.enabled == True,
                    Agent.listed == True,
                    Ecosystem.is_active == True,
                    Ecosystem.listed == True,
                    Ecosystem.access_level.in_(["public", "open"]),
                )
            )

            # Filter by ecosystem if specified
            if ecosystem_slug:
                eco = db.query(Ecosystem).filter(
                    Ecosystem.slug == ecosystem_slug
                ).first()
                if eco:
                    if not self._is_public_ecosystem(eco):
                        return {"agents": [], "total": 0, "filters": {"ecosystem_slug": ecosystem_slug, "capability": capability}}
                    query = query.filter(Agent.ecosystem_id == eco.id)

            agents = query.limit(limit).all()

            # Filter by capability if specified
            if capability:
                agents = [
                    a for a in agents
                    if a.capabilities and capability in a.capabilities
                ]

            return {
                "agents": [
                    {
                        "slug": a.slug,
                        "name": a.name,
                        "description": a.public_description or a.description,
                        "ecosystem_slug": a.ecosystem.slug if a.ecosystem else None,
                        "ecosystem_name": a.ecosystem.name if a.ecosystem else None,
                        "capabilities": a.capabilities or [],
                        "avatar_url": a.avatar_url,
                        "chat_url": f"/discover/agents/{a.slug}"
                    }
                    for a in agents
                ],
                "total": len(agents),
                "filters": {
                    "ecosystem_slug": ecosystem_slug,
                    "capability": capability
                }
            }

        except Exception as e:
            logger.error("Error in list_public_agents: %s", e)
            return {"error": "Agent listing unavailable"}
        finally:
            db.close()

    @mcp_tool(
        name="get_social_activity",
        description=(
            "Get recent social activity from public rooms. Shows posts, discussions, "
            "and community engagement across the platform."
        ),
        read_only=True,
        estimated_duration=DurationEstimate.FAST
    )
    async def _get_social_activity(
        self,
        room_slug: Optional[str] = None,
        post_type: Optional[str] = None,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Get social activity for WebMCP agents."""

        db = SessionLocal()
        try:
            # Get public rooms
            rooms_query = db.query(SocialRoom).filter(
                SocialRoom.scope.in_(["public", "community"])
            )

            if room_slug:
                rooms_query = rooms_query.filter(SocialRoom.slug == room_slug)

            rooms = rooms_query.all()
            room_ids = [r.id for r in rooms]

            if not room_ids:
                return {"posts": [], "rooms": [], "total": 0}

            # Get recent posts from these rooms
            posts_query = db.query(SocialPost).filter(
                SocialPost.room_id.in_(room_ids),
                SocialPost.visibility == "public",
            ).order_by(SocialPost.created_at.desc())

            if post_type:
                posts_query = posts_query.filter(SocialPost.post_type == post_type)

            posts = posts_query.limit(limit).all()

            return {
                "posts": [
                    {
                        "id": p.id,
                        "content": p.content[:200] + "..." if len(p.content) > 200 else p.content,
                        "post_type": p.post_type,
                        "room_slug": next((r.slug for r in rooms if r.id == p.room_id), None),
                        "created_at": p.created_at.isoformat() if p.created_at else None,
                        "url": f"/discover/feed/{p.id}"
                    }
                    for p in posts
                ],
                "rooms": [
                    {
                        "slug": r.slug,
                        "name": r.display_name,
                        "scope": r.scope,
                        "url": f"/discover/rooms/{r.slug}"
                    }
                    for r in rooms
                ],
                "total": len(posts)
            }

        except Exception as e:
            logger.error("Error in get_social_activity: %s", e)
            return {"error": "Social activity unavailable"}
        finally:
            db.close()

    # =========================================================================
    # Helper Methods
    # =========================================================================

    def _get_featured_ecosystems(self, db, limit: int = 6) -> List[Dict[str, Any]]:
        """Get featured/popular ecosystems."""
        ecosystems = db.query(Ecosystem).filter(
            Ecosystem.is_active == True,
            Ecosystem.listed == True
        ).order_by(Ecosystem.view_count.desc()).limit(limit).all()

        return [
            {
                "slug": e.slug,
                "name": e.name,
                "description": e.description[:150] + "..." if e.description and len(e.description) > 150 else e.description,
                "logo_url": e.logo_url,
                "view_count": e.view_count or 0,
                "url": f"/discover/ecosystem/{e.slug}"
            }
            for e in ecosystems
            if self._is_public_ecosystem(e)
        ]

    def _get_featured_agents(self, db, limit: int = 8) -> List[Dict[str, Any]]:
        """Get featured/popular agents."""
        agents = db.query(Agent).filter(
            Agent.enabled == True,
            Agent.listed == True
        ).limit(limit).all()

        return [
            {
                "slug": a.slug,
                "name": a.name,
                "description": a.public_description or a.description,
                "ecosystem_slug": a.ecosystem.slug if a.ecosystem else None,
                "avatar_url": a.avatar_url,
                "url": f"/discover/agents/{a.slug}"
            }
            for a in agents
            if a.ecosystem and self._is_public_ecosystem(a.ecosystem)
        ]

    def _get_recent_content(self, db, limit: int = 10) -> List[Dict[str, Any]]:
        """Get recently uploaded content."""
        content = (
            db.query(Content)
            .join(Ecosystem, Ecosystem.id == Content.ecosystem_id)
            .filter(
                Content.ecosystem_id.isnot(None),
                Ecosystem.is_active == True,  # noqa: E712
                Ecosystem.listed == True,  # noqa: E712
            )
            .order_by(Content.uploaded_at.desc())
            .limit(limit * 3)
            .all()
        )

        return [
            {
                "id": c.id,
                "filename": c.filename,
                "category": c.category,
                "ecosystem_slug": c.ecosystem.slug if c.ecosystem else None,
                "url": (
                    f"/discover/ecosystem/{c.ecosystem.slug}/content/{c.category}/{c.slug}"
                    if c.ecosystem and c.slug
                    else f"/discover/ecosystem/{c.ecosystem.slug}/content/{c.category}/view/{c.id}"
                    if c.ecosystem
                    else "/discover/content"
                )
            }
            for c in content
            if c.ecosystem
            and self._is_public_ecosystem(c.ecosystem)
            and c.ecosystem.settings
            and c.ecosystem.settings.get("content_publicly_searchable", False)
        ][:limit]

    def _get_recent_social(self, db, limit: int = 5) -> List[Dict[str, Any]]:
        """Get recent social posts from public rooms."""
        # Get public rooms first
        public_rooms = db.query(SocialRoom).filter(
            SocialRoom.scope.in_(["public", "community"])
        ).all()

        room_ids = [r.id for r in public_rooms]
        if not room_ids:
            return []

        posts = db.query(SocialPost).filter(
            SocialPost.room_id.in_(room_ids),
            SocialPost.visibility == "public",
        ).order_by(SocialPost.created_at.desc()).limit(limit).all()

        return [
            {
                "id": p.id,
                "preview": p.content[:100] + "..." if len(p.content) > 100 else p.content,
                "post_type": p.post_type,
                "url": f"/discover/feed/{p.id}"
            }
            for p in posts
        ]

    def _get_platform_stats(self, db) -> Dict[str, int]:
        """Get platform statistics."""
        return {
            "ecosystems": db.query(Ecosystem).filter(Ecosystem.is_active == True).count(),
            "agents": db.query(Agent).filter(Agent.enabled == True).count(),
            "content": db.query(Content).count(),
            "social_rooms": db.query(SocialRoom).count()
        }

    def _get_ecosystem_actions(self, ecosystem: Ecosystem) -> List[Dict[str, Any]]:
        """Generate available actions based on ecosystem policies."""
        actions = [
            {"action": "browse", "available": True, "requires_auth": False}
        ]

        if ecosystem.settings and ecosystem.settings.get("content_publicly_searchable"):
            actions.append({
                "action": "search_content",
                "available": True,
                "requires_auth": False
            })

        if ecosystem.fork_policy and ecosystem.fork_policy != "none":
            actions.append({
                "action": "fork",
                "available": True,
                "requires_auth": True,
                "policy": ecosystem.fork_policy
            })

        if ecosystem.access_level in ["public", "open"]:
            actions.append({
                "action": "join",
                "available": True,
                "requires_auth": True
            })

        return actions

    def get_tool_handlers(self) -> dict:
        """Return mapping of tool names to handler methods."""
        return {
            "discover_platform": self._discover_platform,
            "cross_ecosystem_search": self._cross_ecosystem_search,
            "get_ecosystem_capabilities": self._get_ecosystem_capabilities,
            "list_public_agents": self._list_public_agents,
            "get_social_activity": self._get_social_activity,
        }
