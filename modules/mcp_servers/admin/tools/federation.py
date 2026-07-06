"""
Federation Tools Mixin

Provides MCP tools for federation management including:
- Platform federation status and configuration
- Peer management and discovery
- ActivityPub instance management
- Federation metrics and monitoring

Extracted from AdminServer for maintainability.
"""

import logging
from typing import Any, Dict, Optional, List
from datetime import datetime, timezone

from modules.mcp_servers._framework import mcp_tool
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


class FederationToolsMixin:
    """
    Mixin providing federation management tools.
    
    Tools:
        - get_platform_federation_status
        - get_federation_rate_stats
        - get_peer_summary, add_peer, update_peer, get_peer_details
        - set_federation_state, reset_federation_cache, refresh_config
        - block_federation_instance, unblock_federation_instance
        - list_federation_instances, get_federation_metrics
        - approve/reject_follow_request
    """

    # ========================================================================
    # FEDERATION ADMIN TOOLS
    # ========================================================================

    @mcp_tool(name="get_audit_feed_scope")
    async def get_audit_feed_scope(
        self,
        ecosystem_id: int = ADMIN_ECOSYSTEM_ID,
    ) -> Dict[str, Any]:
        """
        Describe what the privileged audit feed is allowed to include.

        This explicitly separates public platform visibility from admin-only
        audit visibility so agents can explain their own access boundaries.
        """
        try:
            from modules.database import SessionLocal
            from modules.cascading_config import CascadingConfigManager

            db = SessionLocal()
            try:
                config_manager = CascadingConfigManager(db)
                social_config, source, inherited = config_manager.get_social_config(ecosystem_id)
                feed_config = (social_config or {}).get("feed") or {}
                audit_config = feed_config.get("audit") or {}
                sources = feed_config.get("sources") or {}
                return {
                    "status": "success",
                    "ecosystem_id": ecosystem_id,
                    "scope": "admin_audit",
                    "source": source,
                    "is_inherited": inherited,
                    "public_platform_surface": {
                        "includes_public_local_posts": True,
                        "includes_public_federated_cached_posts": bool(
                            sources.get("include_remote_public_discover_fallback", False)
                            or sources.get("merge_local_and_remote", True)
                        ),
                        "includes_private_cross_ecosystem_social": False,
                    },
                    "admin_audit_surface": {
                        "includes_admin_ecosystem_private_posts": bool(
                            audit_config.get("include_admin_ecosystem_private_posts", True)
                        ),
                        "includes_cross_ecosystem_private_social": bool(
                            audit_config.get("include_cross_ecosystem_private_social", False)
                        ),
                        "includes_remote_cached_posts": bool(
                            audit_config.get("include_remote_cached_posts", True)
                        ),
                        "allowed_remote_visibilities": audit_config.get(
                            "allowed_remote_visibilities",
                            ["public", "followers", "unknown"],
                        ),
                        "allowed_trust_states": audit_config.get(
                            "allowed_trust_states",
                            ["normal", "trusted"],
                        ),
                    },
                }
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error getting audit feed scope: {e}")
            return {"error": str(e)}

    @mcp_tool(name="get_audit_feed")
    async def get_audit_feed(
        self,
        ecosystem_id: int = ADMIN_ECOSYSTEM_ID,
        page: int = 1,
        page_size: int = 20,
    ) -> Dict[str, Any]:
        """
        Get the privileged admin audit feed.

        Returns a conservative audit-oriented feed plus recent high-signal
        admin notifications so governance and federation oversight stay
        separate from the public collaboration surface.
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Notification
            from modules.services.feed_ranking_service import FeedRankingService
            from modules.services.follow_graph_service import FollowGraphService

            db = SessionLocal()
            try:
                follow_service = FollowGraphService(db)
                actor = await follow_service.ensure_local_actor("ecosystem", ecosystem_id)
                ranking_service = FeedRankingService(db)
                feed = await ranking_service.build_feed(
                    actor=actor,
                    ecosystem_id=ecosystem_id,
                    page=max(int(page), 1),
                    page_size=min(max(int(page_size), 1), 100),
                    mode="admin_audit",
                )
                posts = []
                for item in feed.get("items", []):
                    record = item["candidate"]["record"]
                    context = item.get("context") or {}
                    if item["candidate"]["candidate_type"] == "remote_post":
                        posts.append(
                            {
                                "id": -int(record.id),
                                "source_kind": "remote",
                                "ap_id": record.ap_id,
                                "canonical_url": record.canonical_url or record.ap_id,
                                "created_at": (record.published_at or record.created_at).isoformat()
                                if (record.published_at or record.created_at)
                                else None,
                                "visibility": record.visibility,
                                "content_preview": (record.content or record.summary or "")[:280],
                                "remote_actor_uri": record.remote_actor_uri,
                                "trust_state": record.trust_state,
                                "feed_context": context,
                            }
                        )
                    else:
                        posts.append(
                            {
                                "id": int(record.id),
                                "source_kind": "local",
                                "post_slug": record.post_slug,
                                "created_at": record.created_at.isoformat() if record.created_at else None,
                                "visibility": record.visibility,
                                "content_preview": (record.content or "")[:280],
                                "ecosystem_id": record.ecosystem_id,
                                "feed_context": context,
                            }
                        )

                notifications = (
                    db.query(Notification)
                    .filter(
                        Notification.ecosystem_id == ecosystem_id,
                        Notification.priority.in_(("critical", "high")),
                    )
                    .order_by(Notification.created_at.desc(), Notification.id.desc())
                    .limit(10)
                    .all()
                )
                events = [
                    {
                        "id": int(notification.id),
                        "type": notification.type,
                        "category": notification.category,
                        "priority": notification.priority,
                        "title": notification.title,
                        "message": notification.message,
                        "created_at": notification.created_at.isoformat() if notification.created_at else None,
                    }
                    for notification in notifications
                ]

                return {
                    "status": "success",
                    "scope": "admin_audit",
                    "mode": feed.get("mode"),
                    "page": feed.get("page"),
                    "page_size": feed.get("page_size"),
                    "total": feed.get("total"),
                    "has_more": feed.get("has_more"),
                    "posts": posts,
                    "recent_events": events,
                    "count": len(posts),
                }
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error getting audit feed: {e}")
            return {"error": str(e)}

    @mcp_tool(name="get_follow_graph_health")
    async def get_follow_graph_health(
        self,
        ecosystem_id: int = ADMIN_ECOSYSTEM_ID,
    ) -> Dict[str, Any]:
        """
        Get high-level health metrics for the local and federated follow graph.

        Helps governance agents understand how much of the social graph is local
        vs remote, how many follows remain pending, and how many scoped
        subscriptions are active.
        """
        try:
            from sqlalchemy import func
            from modules.database import SessionLocal
            from modules.models import (
                ActivityPubActorFollow,
                ActivityPubActorSubscription,
                ActivityPubFollower,
                ActivityPubFollowing,
            )

            db = SessionLocal()
            try:
                local_edges = (
                    db.query(
                        ActivityPubActorFollow.status,
                        func.count(ActivityPubActorFollow.id).label("count"),
                    )
                    .group_by(ActivityPubActorFollow.status)
                    .all()
                )
                remote_followers = (
                    db.query(
                        ActivityPubFollower.status,
                        func.count(ActivityPubFollower.id).label("count"),
                    )
                    .group_by(ActivityPubFollower.status)
                    .all()
                )
                remote_following = (
                    db.query(
                        ActivityPubFollowing.status,
                        func.count(ActivityPubFollowing.id).label("count"),
                    )
                    .group_by(ActivityPubFollowing.status)
                    .all()
                )
                subscriptions = (
                    db.query(
                        ActivityPubActorSubscription.target_kind,
                        func.count(ActivityPubActorSubscription.id).label("count"),
                    )
                    .filter(ActivityPubActorSubscription.enabled == True)  # noqa: E712
                    .group_by(ActivityPubActorSubscription.target_kind)
                    .all()
                )
                return {
                    "status": "success",
                    "ecosystem_id": ecosystem_id,
                    "local_follow_edges": {row.status: int(row.count) for row in local_edges},
                    "remote_followers": {row.status: int(row.count) for row in remote_followers},
                    "remote_following": {row.status: int(row.count) for row in remote_following},
                    "active_subscriptions_by_kind": {
                        row.target_kind: int(row.count) for row in subscriptions
                    },
                }
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error getting follow graph health: {e}")
            return {"error": str(e)}

    @mcp_tool(name="get_deterministic_subscription_health")
    async def get_deterministic_subscription_health(
        self,
        ecosystem_id: int = ADMIN_ECOSYSTEM_ID,
    ) -> Dict[str, Any]:
        """Summarize deterministic scoped subscriptions, issue watchers, and recent routed event activity."""
        try:
            from datetime import timedelta
            from sqlalchemy import func
            from modules.database import SessionLocal
            from modules.models import ActivityPubActorSubscription, AgentEvent, InternalIssueWatcher

            db = SessionLocal()
            try:
                scoped_counts = (
                    db.query(
                        ActivityPubActorSubscription.target_kind,
                        ActivityPubActorSubscription.target_scope_type,
                        func.count(ActivityPubActorSubscription.id).label("count"),
                    )
                    .filter(
                        ActivityPubActorSubscription.enabled == True,  # noqa: E712
                        ActivityPubActorSubscription.target_scope_type.isnot(None),
                    )
                    .group_by(
                        ActivityPubActorSubscription.target_kind,
                        ActivityPubActorSubscription.target_scope_type,
                    )
                    .all()
                )
                issue_watchers = (
                    db.query(
                        InternalIssueWatcher.issue_id,
                        func.count(InternalIssueWatcher.id).label("count"),
                    )
                    .group_by(InternalIssueWatcher.issue_id)
                    .all()
                )
                recent_cutoff = datetime.now(timezone.utc) - timedelta(days=7)
                recent_events = (
                    db.query(
                        AgentEvent.source_type,
                        func.count(AgentEvent.id).label("count"),
                    )
                    .filter(
                        AgentEvent.timestamp >= recent_cutoff,
                        AgentEvent.source_type.in_(
                            (
                                "workflow_execution",
                                "workflow_approval",
                                "job_template",
                                "job_install",
                                "internal_issue",
                                "mcp_server_definition",
                                "mcp_server_instance",
                                "degradation_event",
                            )
                        ),
                    )
                    .group_by(AgentEvent.source_type)
                    .all()
                )
                return {
                    "status": "success",
                    "ecosystem_id": ecosystem_id,
                    "scoped_subscriptions": [
                        {
                            "target_kind": row.target_kind,
                            "target_scope_type": row.target_scope_type,
                            "count": int(row.count),
                        }
                        for row in scoped_counts
                    ],
                    "issue_watcher_counts": [
                        {"issue_id": int(row.issue_id), "count": int(row.count)}
                        for row in issue_watchers
                    ],
                    "recent_deterministic_events": {
                        row.source_type: int(row.count) for row in recent_events
                    },
                }
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error getting deterministic subscription health: {e}")
            return {"error": str(e)}

    @mcp_tool(name="get_platform_federation_status")
    async def get_platform_federation_status(self) -> Dict[str, Any]:
        """
        Get comprehensive platform-wide federation status. Admin view of all federation systems.

        Returns federation state including:
        - Kill switch status
        - Maintenance mode
        - Peer statistics
        - Abuse reports
        - Active A2A tasks
        """
        try:
            from modules.database import SessionLocal
            from modules.federation.trust_service import get_trust_service

            db = SessionLocal()
            try:
                service = get_trust_service(db)
                return service.get_federation_status()
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error getting federation status: {e}")
            return {"error": str(e)}

    @mcp_tool(name="get_federation_rate_stats")
    async def get_federation_rate_stats(
        self,
        group_by: str = "agent",
        hours_back: int = 24,
        include_rejected: bool = True,
    ) -> Dict[str, Any]:
        """
        Get federation request rate statistics grouped by dimension.

        Helps identify which agents/instances are consuming rate limits
        and detect potential abuse patterns.

        Args:
            group_by: Dimension to group by - "agent", "instance", or "ecosystem"
            hours_back: How many hours back to analyze (default: 24)
            include_rejected: Include rejected tasks in stats (default: True)

        Returns:
            Rate statistics including:
            - Total requests by dimension
            - Rejection rates
            - Top consumers
            - Rate limit utilization
        """
        try:
            from modules.database import SessionLocal
            from modules.models import A2ATask, FederationConfig
            from sqlalchemy import func
            from datetime import datetime, timedelta, timezone

            db = SessionLocal()
            try:
                # Get time cutoff
                cutoff = datetime.now(timezone.utc) - timedelta(hours=hours_back)

                # Build base query
                query = db.query(A2ATask).filter(
                    A2ATask.created_at >= cutoff,
                )

                if not include_rejected:
                    query = query.filter(A2ATask.status != "rejected")

                # Get all tasks for analysis
                tasks = query.all()

                # Group by dimension
                stats_by_dimension: Dict[str, Dict[str, Any]] = {}

                for task in tasks:
                    if group_by == "agent":
                        key = f"{task.skill_id or 'unknown'}"
                    elif group_by == "instance":
                        key = task.caller_instance_id[:16] if task.caller_instance_id else "local"
                    elif group_by == "ecosystem":
                        key = str(task.ecosystem_id) if task.ecosystem_id else "unknown"
                    else:
                        key = "all"

                    if key not in stats_by_dimension:
                        stats_by_dimension[key] = {
                            "total": 0,
                            "completed": 0,
                            "rejected": 0,
                            "failed": 0,
                            "working": 0,
                        }

                    stats_by_dimension[key]["total"] += 1
                    status = task.status or "unknown"
                    if status in stats_by_dimension[key]:
                        stats_by_dimension[key][status] += 1

                # Calculate rejection rates and sort by total
                for key, stats in stats_by_dimension.items():
                    total = stats["total"]
                    stats["rejection_rate"] = (
                        round(stats["rejected"] / total * 100, 1)
                        if total > 0 else 0
                    )

                # Sort by total descending
                sorted_stats = dict(
                    sorted(
                        stats_by_dimension.items(),
                        key=lambda x: x[1]["total"],
                        reverse=True,
                    )[:20]  # Top 20
                )

                # Get current rate limit config
                config = db.query(FederationConfig).filter(
                    FederationConfig.is_active == True
                ).first()

                rate_limits = {
                    "per_agent_hour": 100,
                    "per_agent_day": 1000,
                }
                if config and config.inbound_settings:
                    a2a_settings = config.inbound_settings.get("a2a", {})
                    rate_limits["per_agent_hour"] = a2a_settings.get(
                        "per_agent_hour_limit", 100
                    )
                    rate_limits["per_agent_day"] = a2a_settings.get(
                        "per_agent_day_limit", 1000
                    )

                return {
                    "group_by": group_by,
                    "hours_analyzed": hours_back,
                    "total_tasks": len(tasks),
                    "unique_dimensions": len(stats_by_dimension),
                    "rate_limits": rate_limits,
                    "stats": sorted_stats,
                    "summary": {
                        "total_rejected": sum(
                            s["rejected"] for s in stats_by_dimension.values()
                        ),
                        "overall_rejection_rate": round(
                            sum(s["rejected"] for s in stats_by_dimension.values())
                            / len(tasks) * 100, 1
                        ) if tasks else 0,
                    },
                }
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error getting federation rate stats: {e}")
            return {"error": str(e)}

    @mcp_tool()
    async def activate_federation_kill_switch(
        self,
        reason: str,
        user_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        EMERGENCY: Activate the federation kill switch.

        This immediately disables ALL external federation activity:
        - Inbound A2A requests
        - Outbound agent invocations
        - Federated search
        - Gossip protocol

        Use this if detecting abuse, security issues, or system misbehavior.

        Args:
            reason: Why federation is being disabled (required)
            user_id: ID of user activating (or None for system)

        Returns:
            Updated configuration status
        """
        try:
            from modules.database import SessionLocal
            from modules.federation.trust_service import get_trust_service

            db = SessionLocal()
            try:
                service = get_trust_service(db)
                config = service.activate_kill_switch(reason, user_id)
                return {
                    "success": True,
                    "federation_enabled": config.federation_enabled,
                    "kill_switch_reason": config.kill_switch_reason,
                    "kill_switch_at": config.kill_switch_at.isoformat() if config.kill_switch_at else None,
                    "message": "Federation kill switch ACTIVATED. All external connections disabled.",
                }
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error activating kill switch: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def deactivate_federation_kill_switch(
        self,
        user_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Deactivate the federation kill switch and re-enable federation.

        Args:
            user_id: ID of user deactivating

        Returns:
            Updated configuration status
        """
        try:
            from modules.database import SessionLocal
            from modules.federation.trust_service import get_trust_service

            db = SessionLocal()
            try:
                service = get_trust_service(db)
                config = service.deactivate_kill_switch(user_id)
                return {
                    "success": True,
                    "federation_enabled": config.federation_enabled,
                    "message": "Federation kill switch deactivated. External connections re-enabled.",
                }
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error deactivating kill switch: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def enable_federation_maintenance(
        self,
        message: str,
        end_time_iso: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Enable federation maintenance mode.

        Temporarily disables federation with a user-friendly message.
        External callers will receive the maintenance message.

        Args:
            message: Maintenance message to show
            end_time_iso: Optional ISO timestamp when maintenance should end

        Returns:
            Updated configuration status
        """
        try:
            from modules.database import SessionLocal
            from modules.federation.trust_service import get_trust_service

            db = SessionLocal()
            try:
                service = get_trust_service(db)

                end_time = None
                if end_time_iso:
                    end_time = datetime.fromisoformat(end_time_iso.replace("Z", "+00:00"))

                config = service.enable_maintenance_mode(message, end_time)
                return {
                    "success": True,
                    "maintenance_mode": config.maintenance_mode,
                    "maintenance_message": config.maintenance_message,
                    "maintenance_end_at": config.maintenance_end_at.isoformat() if config.maintenance_end_at else None,
                }
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error enabling maintenance: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def disable_federation_maintenance(self) -> Dict[str, Any]:
        """
        Disable federation maintenance mode.

        Returns:
            Updated configuration status
        """
        try:
            from modules.database import SessionLocal
            from modules.federation.trust_service import get_trust_service

            db = SessionLocal()
            try:
                service = get_trust_service(db)
                config = service.disable_maintenance_mode()
                return {
                    "success": True,
                    "maintenance_mode": config.maintenance_mode,
                    "message": "Maintenance mode disabled.",
                }
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error disabling maintenance: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def set_peer_trust_level(
        self,
        peer_id: int,
        trust_level: str,
        notes: Optional[str] = None,
        user_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Set trust level for a federated peer.

        Args:
            peer_id: Peer database ID
            trust_level: New trust level (unknown, verified, trusted, blocked)
            notes: Optional notes explaining the change
            user_id: ID of user making the change

        Returns:
            Updated peer info
        """
        try:
            from modules.database import SessionLocal
            from modules.federation.trust_service import get_trust_service

            if trust_level not in ("unknown", "verified", "trusted", "blocked"):
                return {"success": False, "error": f"Invalid trust level: {trust_level}"}

            db = SessionLocal()
            try:
                service = get_trust_service(db)
                peer = service.set_trust_level(peer_id, trust_level, notes, user_id)

                if not peer:
                    return {"success": False, "error": f"Peer not found: {peer_id}"}

                return {
                    "success": True,
                    "peer_id": peer.id,
                    "instance_id": peer.instance_id,
                    "display_name": peer.display_name,
                    "trust_level": peer.trust_level,
                    "trust_notes": peer.trust_notes,
                }
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error setting trust level: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def block_peer(
        self,
        peer_id: int,
        reason: str,
        user_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Block a federated peer.

        Blocked peers cannot send or receive any federation requests.

        Args:
            peer_id: Peer database ID
            reason: Why the peer is being blocked
            user_id: ID of user blocking

        Returns:
            Updated peer info
        """
        return await self.set_peer_trust_level(peer_id, "blocked", reason, user_id)

    @mcp_tool()
    async def unblock_peer(
        self,
        peer_id: int,
        notes: Optional[str] = None,
        user_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Unblock a federated peer (sets to 'unknown' trust level).

        Args:
            peer_id: Peer database ID
            notes: Optional notes
            user_id: ID of user unblocking

        Returns:
            Updated peer info
        """
        return await self.set_peer_trust_level(peer_id, "unknown", notes, user_id)

    @mcp_tool()
    async def report_peer_abuse(
        self,
        instance_id: str,
        category: str,
        description: Optional[str] = None,
        severity: str = "medium",
        evidence: Optional[Dict] = None,
    ) -> Dict[str, Any]:
        """
        File an abuse report against a federated peer.

        Categories: spam, harassment, malicious_content, unauthorized_access,
                   rate_limit_abuse, signature_forgery, other

        Args:
            instance_id: Remote instance ID
            category: Abuse category
            description: Details of the abuse
            severity: low, medium, high, critical
            evidence: Optional evidence dict

        Returns:
            Created report info
        """
        try:
            from modules.database import SessionLocal
            from modules.federation.trust_service import get_trust_service

            db = SessionLocal()
            try:
                service = get_trust_service(db)
                report = service.report_abuse(
                    instance_id=instance_id,
                    category=category,
                    description=description,
                    severity=severity,
                    evidence=evidence,
                    reported_by_system=True,
                )
                return {
                    "success": True,
                    "report_id": report.id,
                    "instance_id": report.instance_id,
                    "category": report.category,
                    "severity": report.severity,
                    "status": report.status,
                }
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error filing abuse report: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def resolve_abuse_report(
        self,
        report_id: int,
        resolution: str,
        notes: Optional[str] = None,
        action: Optional[str] = None,
        user_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Resolve an abuse report.

        Args:
            report_id: Report ID
            resolution: Resolution type (blocked, warned, dismissed, no_action)
            notes: Resolution notes
            action: Action taken (none, trust_demoted, blocked, rate_limited)
            user_id: ID of user resolving

        Returns:
            Updated report info
        """
        try:
            from modules.database import SessionLocal
            from modules.federation.trust_service import get_trust_service

            db = SessionLocal()
            try:
                service = get_trust_service(db)
                report = service.resolve_abuse_report(report_id, resolution, notes, action, user_id)

                if not report:
                    return {"success": False, "error": f"Report not found: {report_id}"}

                return {
                    "success": True,
                    "report_id": report.id,
                    "status": report.status,
                    "resolution": report.resolution,
                    "action_taken": report.action_taken,
                }
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error resolving abuse report: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def list_abuse_reports(
        self,
        status: Optional[str] = None,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """
        List abuse reports.

        Args:
            status: Filter by status (open, investigating, resolved, dismissed)
            limit: Max reports to return

        Returns:
            List of abuse reports
        """
        try:
            from modules.database import SessionLocal
            from modules.models import FederationAbuseReport

            db = SessionLocal()
            try:
                query = db.query(FederationAbuseReport)
                if status:
                    query = query.filter(FederationAbuseReport.status == status)

                reports = query.order_by(FederationAbuseReport.created_at.desc()).limit(limit).all()

                return {
                    "success": True,
                    "count": len(reports),
                    "reports": [
                        {
                            "id": r.id,
                            "instance_id": r.instance_id,
                            "category": r.category,
                            "severity": r.severity,
                            "status": r.status,
                            "resolution": r.resolution,
                            "created_at": r.created_at.isoformat() if r.created_at else None,
                        }
                        for r in reports
                    ],
                }
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error listing abuse reports: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def list_federation_peers(
        self,
        trust_level: Optional[str] = None,
        include_stats: bool = False,
        limit: int = 100,
    ) -> Dict[str, Any]:
        """
        List federated peers.

        Args:
            trust_level: Filter by trust level
            include_stats: Include request/invocation stats
            limit: Max peers to return

        Returns:
            List of peers
        """
        try:
            from modules.database import SessionLocal
            from modules.models import FederatedPeer

            db = SessionLocal()
            try:
                query = db.query(FederatedPeer)
                if trust_level:
                    query = query.filter(FederatedPeer.trust_level == trust_level)

                peers = query.order_by(FederatedPeer.last_seen.desc().nullslast()).limit(limit).all()

                return {
                    "success": True,
                    "count": len(peers),
                    "peers": [p.to_dict(include_stats=include_stats) for p in peers],
                }
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error listing peers: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def refresh_federation_config(self) -> Dict[str, Any]:
        """
        Reload federation configuration from database.

        Forces a fresh read of FederationConfig, useful after manual DB changes.

        Returns:
            Current config status
        """
        try:
            from modules.database import SessionLocal
            from modules.federation.trust_service import get_trust_service

            db = SessionLocal()
            try:
                service = get_trust_service(db)
                config = service.get_config(force_refresh=True)
                return {
                    "success": True,
                    "federation_enabled": config.federation_enabled,
                    "maintenance_mode": config.maintenance_mode,
                    "updated_at": config.updated_at.isoformat() if config.updated_at else None,
                }
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error refreshing config: {e}")
            return {"success": False, "error": str(e)}

    # =========================================================================
    # ACTIVITYPUB FEDERATION MANAGEMENT
    # Admin tools for managing ActivityPub federation
    # =========================================================================

    @mcp_tool(
        name="block_federation_instance",
        description="Block a remote instance from federation (admin only)",
    )
    async def block_federation_instance(
        self,
        instance_domain: str,
        reason: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Block a remote instance from ActivityPub federation.

        Prevents all incoming and outgoing ActivityPub communication with
        the specified instance. Existing followers from that instance will
        be soft-removed.

        Args:
            instance_domain: Domain of the instance to block (e.g., 'spam.social')
            reason: Reason for blocking (for audit trail)

        Returns:
            Confirmation of block action
        """
        from modules.models import FederationInstanceConfig, ActivityPubFollower
        from modules.database import SessionLocal

        if not instance_domain:
            return {"status": "error", "error": "instance_domain is required"}
        if not reason:
            return {"status": "error", "error": "reason is required"}

        # Normalize domain
        instance_domain = instance_domain.lower().strip()
        if instance_domain.startswith("https://"):
            instance_domain = instance_domain[8:]
        if instance_domain.startswith("http://"):
            instance_domain = instance_domain[7:]
        instance_domain = instance_domain.rstrip("/")

        db = SessionLocal()
        try:
            # Check if already exists
            config = (
                db.query(FederationInstanceConfig)
                .filter(FederationInstanceConfig.instance_domain == instance_domain)
                .first()
            )

            if config:
                if config.is_blocked:
                    return {
                        "status": "already_blocked",
                        "message": f"Instance {instance_domain} is already blocked",
                    }
                # Update existing config
                config.is_blocked = True
                config.block_reason = reason
                config.trust_level = 0
            else:
                # Create new config
                config = FederationInstanceConfig(
                    instance_domain=instance_domain,
                    is_blocked=True,
                    block_reason=reason,
                    trust_level=0,
                )
                db.add(config)

            # Count affected followers (those from the blocked instance)
            affected_followers = (
                db.query(ActivityPubFollower)
                .filter(ActivityPubFollower.follower_uri.contains(instance_domain))
                .count()
            )

            db.commit()

            logger.warning(
                f"Federation instance blocked: {instance_domain} - Reason: {reason} "
                f"- Affected followers: {affected_followers}"
            )

            return {
                "status": "blocked",
                "instance_domain": instance_domain,
                "reason": reason,
                "affected_followers": affected_followers,
                "message": f"Instance {instance_domain} has been blocked from federation",
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error blocking instance: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="unblock_federation_instance",
        description="Unblock a previously blocked instance (admin only)",
    )
    async def unblock_federation_instance(
        self,
        instance_domain: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Unblock a previously blocked instance.

        Restores ActivityPub communication with the specified instance.

        Args:
            instance_domain: Domain of the instance to unblock

        Returns:
            Confirmation of unblock action
        """
        from modules.models import FederationInstanceConfig
        from modules.database import SessionLocal

        if not instance_domain:
            return {"status": "error", "error": "instance_domain is required"}

        instance_domain = instance_domain.lower().strip()

        db = SessionLocal()
        try:
            config = (
                db.query(FederationInstanceConfig)
                .filter(FederationInstanceConfig.instance_domain == instance_domain)
                .first()
            )

            if not config:
                return {
                    "status": "not_found",
                    "message": f"No configuration found for {instance_domain}",
                }

            if not config.is_blocked:
                return {
                    "status": "not_blocked",
                    "message": f"Instance {instance_domain} is not blocked",
                }

            old_reason = config.block_reason
            config.is_blocked = False
            config.block_reason = None
            config.trust_level = 2  # Reset to normal trust

            db.commit()

            logger.info(f"Federation instance unblocked: {instance_domain}")

            return {
                "status": "unblocked",
                "instance_domain": instance_domain,
                "previous_reason": old_reason,
                "message": f"Instance {instance_domain} has been unblocked",
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error unblocking instance: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="set_instance_trust_level",
        description="Set the trust level for a remote instance (admin only)",
    )
    async def set_instance_trust_level(
        self,
        instance_domain: str,
        trust_level: int,
        notes: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Set the trust level for a remote instance.

        Trust levels affect how incoming activities are processed:
        - 0: Untrusted (blocked)
        - 1: Low trust (rate limited, manual review)
        - 2: Normal trust (standard processing)
        - 3: High trust (priority processing)
        - 4: Fully trusted (skip rate limits)

        Args:
            instance_domain: Domain of the instance
            trust_level: Trust level (0-4)
            notes: Optional notes about the trust decision

        Returns:
            Updated configuration
        """
        from modules.models import FederationInstanceConfig
        from modules.database import SessionLocal

        if not instance_domain:
            return {"status": "error", "error": "instance_domain is required"}
        if trust_level < 0 or trust_level > 4:
            return {"status": "error", "error": "trust_level must be between 0 and 4"}

        instance_domain = instance_domain.lower().strip()

        db = SessionLocal()
        try:
            config = (
                db.query(FederationInstanceConfig)
                .filter(FederationInstanceConfig.instance_domain == instance_domain)
                .first()
            )

            if config:
                old_level = config.trust_level
                config.trust_level = trust_level
                config.notes = notes
                # If trust_level is 0, also mark as blocked
                if trust_level == 0:
                    config.is_blocked = True
                elif config.is_blocked and trust_level > 0:
                    config.is_blocked = False
                    config.block_reason = None
            else:
                old_level = None
                config = FederationInstanceConfig(
                    instance_domain=instance_domain,
                    trust_level=trust_level,
                    is_blocked=(trust_level == 0),
                    notes=notes,
                )
                db.add(config)

            db.commit()

            logger.info(
                f"Instance trust level updated: {instance_domain} "
                f"({old_level} -> {trust_level})"
            )

            return {
                "status": "updated",
                "instance_domain": instance_domain,
                "trust_level": trust_level,
                "previous_level": old_level,
                "notes": notes,
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error setting trust level: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_federation_overview",
        description="Get a comprehensive overview of federation status (admin only)",
    )
    async def get_federation_overview(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get a comprehensive overview of ActivityPub federation status.

        Returns detailed information about:
        - Total actors and followers
        - Inbox/outbox activity
        - Delivery success rates
        - Instance health and trust levels
        - Recent errors

        Returns:
            Comprehensive federation overview
        """
        from modules.models import (
            ActivityPubActor,
            ActivityPubFollower,
            ActivityPubInbox,
            ActivityPubOutbox,
            ActivityPubDelivery,
            FederationInstanceConfig,
        )
        from modules.database import SessionLocal
        from sqlalchemy import func

        db = SessionLocal()
        try:
            cutoff_7d = datetime.now(timezone.utc) - timedelta(days=7)
            cutoff_24h = datetime.now(timezone.utc) - timedelta(hours=24)

            # Actor counts
            total_actors = db.query(func.count(ActivityPubActor.id)).scalar() or 0
            active_actors = (
                db.query(func.count(ActivityPubActor.id))
                .filter(ActivityPubActor.private_key_pem.isnot(None))
                .scalar()
                or 0
            )

            # Follower counts
            total_followers = (
                db.query(func.count(ActivityPubFollower.id))
                .filter(ActivityPubFollower.status == 'accepted')
                .scalar()
                or 0
            )
            pending_follows = (
                db.query(func.count(ActivityPubFollower.id))
                .filter(ActivityPubFollower.status == 'pending')
                .scalar()
                or 0
            )

            # Inbox activity
            inbox_24h = (
                db.query(func.count(ActivityPubInbox.id))
                .filter(ActivityPubInbox.created_at >= cutoff_24h)
                .scalar()
                or 0
            )
            inbox_7d = (
                db.query(func.count(ActivityPubInbox.id))
                .filter(ActivityPubInbox.created_at >= cutoff_7d)
                .scalar()
                or 0
            )

            # Inbox by status
            inbox_status = dict(
                db.query(ActivityPubInbox.status, func.count(ActivityPubInbox.id))
                .filter(ActivityPubInbox.created_at >= cutoff_7d)
                .group_by(ActivityPubInbox.status)
                .all()
            )

            # Outbox activity
            outbox_24h = (
                db.query(func.count(ActivityPubOutbox.id))
                .filter(ActivityPubOutbox.created_at >= cutoff_24h)
                .scalar()
                or 0
            )
            outbox_7d = (
                db.query(func.count(ActivityPubOutbox.id))
                .filter(ActivityPubOutbox.created_at >= cutoff_7d)
                .scalar()
                or 0
            )

            # Delivery stats
            delivery_stats = dict(
                db.query(ActivityPubDelivery.status, func.count(ActivityPubDelivery.id))
                .filter(ActivityPubDelivery.created_at >= cutoff_7d)
                .group_by(ActivityPubDelivery.status)
                .all()
            )
            total_deliveries = sum(delivery_stats.values())
            successful = delivery_stats.get("delivered", 0)
            failed = delivery_stats.get("failed", 0)
            delivery_rate = (
                round(successful / total_deliveries * 100, 1)
                if total_deliveries > 0
                else 0.0
            )

            # Instance configs from FederationInstanceConfig
            blocked_instances = (
                db.query(func.count(FederationInstanceConfig.id))
                .filter(FederationInstanceConfig.is_blocked == True)
                .scalar()
                or 0
            )

            trust_distribution = dict(
                db.query(FederationInstanceConfig.trust_level, func.count(FederationInstanceConfig.id))
                .group_by(FederationInstanceConfig.trust_level)
                .all()
            )

            # Top remote instances by activity
            # Extract instance domain from sender_actor_uri (format: https://instance.com/...)
            sender_instance = func.split_part(ActivityPubInbox.sender_actor_uri, '/', 3)
            top_instances = (
                db.query(
                    sender_instance.label("sender_instance"),
                    func.count(ActivityPubInbox.id).label("activity_count"),
                )
                .filter(
                    ActivityPubInbox.created_at >= cutoff_7d,
                    ActivityPubInbox.sender_actor_uri.isnot(None),
                )
                .group_by(sender_instance)
                .order_by(func.count(ActivityPubInbox.id).desc())
                .limit(10)
                .all()
            )

            return {
                "status": "success",
                "overview": {
                    "actors": {
                        "total": total_actors,
                        "active": active_actors,
                    },
                    "followers": {
                        "total": total_followers,
                        "pending": pending_follows,
                    },
                    "inbox": {
                        "last_24h": inbox_24h,
                        "last_7d": inbox_7d,
                        "by_status": inbox_status,
                    },
                    "outbox": {
                        "last_24h": outbox_24h,
                        "last_7d": outbox_7d,
                    },
                    "delivery": {
                        "total_7d": total_deliveries,
                        "successful": successful,
                        "failed": failed,
                        "success_rate_percent": delivery_rate,
                        "by_status": delivery_stats,
                    },
                    "instances": {
                        "blocked_count": blocked_instances,
                        "trust_distribution": trust_distribution,
                        "top_active": [
                            {"instance": inst, "activity_count": count}
                            for inst, count in top_instances
                        ],
                    },
                },
                "collected_at": datetime.now(timezone.utc).isoformat(),
            }

        except Exception as e:
            logger.exception(f"Error getting federation overview: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="retry_failed_deliveries",
        description="Retry failed ActivityPub deliveries (admin only)",
    )
    async def retry_failed_deliveries(
        self,
        max_retries: int = 100,
        target_instance: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Retry failed ActivityPub deliveries.

        Queues failed deliveries for retry. Useful after fixing
        network issues or unblocking instances.

        Args:
            max_retries: Maximum number of deliveries to retry (default 100)
            target_instance: Optional - only retry for specific instance

        Returns:
            Number of deliveries queued for retry
        """
        from modules.models import ActivityPubDelivery
        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            query = db.query(ActivityPubDelivery).filter(
                ActivityPubDelivery.status == "failed",
            )

            if target_instance:
                query = query.filter(
                    ActivityPubDelivery.target_inbox.contains(target_instance)
                )

            deliveries = (
                query.order_by(ActivityPubDelivery.created_at.desc())
                .limit(max_retries)
                .all()
            )

            retried_count = 0
            for delivery in deliveries:
                delivery.status = "pending"
                delivery.retry_count = (delivery.retry_count or 0) + 1
                delivery.last_error = None
                retried_count += 1

            db.commit()

            logger.info(
                f"Retried {retried_count} failed deliveries"
                + (f" for {target_instance}" if target_instance else "")
            )

            return {
                "status": "success",
                "retried_count": retried_count,
                "target_instance": target_instance,
                "message": f"Queued {retried_count} deliveries for retry",
            }

        except Exception as e:
            db.rollback()
            logger.exception(f"Error retrying deliveries: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

