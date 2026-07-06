"""
Federation Report Section Renderer

Provides metrics about federated peers, cross-instance communication,
and A2A protocol activity.
"""

import logging
from datetime import datetime
from typing import Dict, Any
from sqlalchemy.orm import Session
from sqlalchemy import func

from modules.services.report_sections.base import (
    SectionRenderer,
    SectionMetadata,
    SectionResult,
)
from modules.services.report_sections.registry import register_section

logger = logging.getLogger(__name__)


@register_section("federation")
class FederationSectionRenderer(SectionRenderer):
    """Render federation activity and peer status metrics."""

    metadata = SectionMetadata(
        name="federation",
        display_name="Federation",
        description="Cross-instance communication and peer status",
        default_priority=75,
        default_enabled=False,  # Disabled until federation models exist
        tags=["federation", "a2a", "networking"],
        applicable_report_types=["daily", "weekly", "monthly"],
    )

    async def render(
        self,
        db: Session,
        ecosystem_id: int,
        period_start: datetime,
        period_end: datetime,
        config: Dict[str, Any],
    ) -> SectionResult:
        from modules.models import (
            FederationPeer,
            A2AMessage,
            FederationAbuseReport,
        )

        # Peer counts by status
        peer_status_counts = dict(
            db.query(FederationPeer.status, func.count(FederationPeer.id))
            .group_by(FederationPeer.status)
            .all()
        )

        total_peers = sum(peer_status_counts.values())
        active_peers = peer_status_counts.get("active", 0) + peer_status_counts.get("trusted", 0)
        blocked_peers = peer_status_counts.get("blocked", 0)

        # A2A Messages in period
        outbound_messages = (
            db.query(func.count(A2AMessage.id))
            .filter(
                A2AMessage.direction == "outbound",
                A2AMessage.created_at >= period_start,
                A2AMessage.created_at <= period_end,
            )
            .scalar() or 0
        )

        inbound_messages = (
            db.query(func.count(A2AMessage.id))
            .filter(
                A2AMessage.direction == "inbound",
                A2AMessage.created_at >= period_start,
                A2AMessage.created_at <= period_end,
            )
            .scalar() or 0
        )

        # Failed messages
        failed_messages = (
            db.query(func.count(A2AMessage.id))
            .filter(
                A2AMessage.status == "failed",
                A2AMessage.created_at >= period_start,
                A2AMessage.created_at <= period_end,
            )
            .scalar() or 0
        )

        # Abuse reports
        new_abuse_reports = (
            db.query(func.count(FederationAbuseReport.id))
            .filter(
                FederationAbuseReport.created_at >= period_start,
                FederationAbuseReport.created_at <= period_end,
            )
            .scalar() or 0
        )

        unresolved_abuse_reports = (
            db.query(func.count(FederationAbuseReport.id))
            .filter(FederationAbuseReport.resolved_at.is_(None))
            .scalar() or 0
        )

        # Top communicating peers
        top_peers = (
            db.query(
                A2AMessage.peer_instance_id,
                func.count(A2AMessage.id).label("message_count"),
            )
            .filter(
                A2AMessage.created_at >= period_start,
                A2AMessage.created_at <= period_end,
            )
            .group_by(A2AMessage.peer_instance_id)
            .order_by(func.count(A2AMessage.id).desc())
            .limit(5)
            .all()
        )

        data = {
            "total_peers": total_peers,
            "active_peers": active_peers,
            "blocked_peers": blocked_peers,
            "peer_status_counts": peer_status_counts,
            "outbound_messages": outbound_messages,
            "inbound_messages": inbound_messages,
            "total_messages": outbound_messages + inbound_messages,
            "failed_messages": failed_messages,
            "new_abuse_reports": new_abuse_reports,
            "unresolved_abuse_reports": unresolved_abuse_reports,
            "top_peers": [
                {"peer_id": p.peer_instance_id, "messages": p.message_count}
                for p in top_peers
            ],
        }

        markdown = self._render_markdown(data, config)
        metrics = self.extract_metrics(data)

        return SectionResult(name="federation", data=data, markdown=markdown, metrics=metrics)

    def _render_markdown(self, data: Dict[str, Any], config: Dict[str, Any]) -> str:
        lines = [
            "## Federation",
            f"- **Connected Peers:** {data['total_peers']} ({data['active_peers']} active)",
            f"- **Blocked Peers:** {data['blocked_peers']}",
            f"- **A2A Messages:** {data['total_messages']} ({data['outbound_messages']} out, {data['inbound_messages']} in)",
        ]

        if data["failed_messages"] > 0:
            lines.append(f"- **Failed Messages:** {data['failed_messages']}")

        if data["new_abuse_reports"] > 0 or data["unresolved_abuse_reports"] > 0:
            lines.append(f"- **Abuse Reports:** {data['new_abuse_reports']} new, {data['unresolved_abuse_reports']} unresolved")

        if data.get("top_peers"):
            lines.append("\n**Most Active Peers:**")
            for peer in data["top_peers"][:3]:
                lines.append(f"- {peer['peer_id']}: {peer['messages']} messages")

        lines.append("")
        return "\n".join(lines)

    def extract_metrics(self, data: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "federation_peers": data["total_peers"],
            "federation_messages": data["total_messages"],
        }


@register_section("federation_health")
class FederationHealthSectionRenderer(SectionRenderer):
    """Render federation health and connectivity status."""

    metadata = SectionMetadata(
        name="federation_health",
        display_name="Federation Health",
        description="Peer connectivity and protocol health",
        default_priority=76,
        default_enabled=False,  # Optional, enable in weekly/monthly
        tags=["federation", "health"],
        applicable_report_types=["weekly", "monthly"],
    )

    async def render(
        self,
        db: Session,
        ecosystem_id: int,
        period_start: datetime,
        period_end: datetime,
        config: Dict[str, Any],
    ) -> SectionResult:
        from modules.models import FederationPeer

        # Get peer health details
        peers = db.query(FederationPeer).all()

        healthy_count = 0
        degraded_count = 0
        offline_count = 0
        peer_details = []

        for peer in peers:
            health = peer.last_health_status or "unknown"
            if health in ["healthy", "active"]:
                healthy_count += 1
            elif health in ["degraded", "slow"]:
                degraded_count += 1
            else:
                offline_count += 1

            peer_details.append({
                "instance_id": peer.instance_id,
                "instance_url": peer.instance_url,
                "trust_level": peer.trust_level,
                "status": peer.status,
                "health": health,
                "last_seen": peer.last_seen_at.isoformat() if peer.last_seen_at else None,
            })

        data = {
            "healthy_peers": healthy_count,
            "degraded_peers": degraded_count,
            "offline_peers": offline_count,
            "peer_details": peer_details,
        }

        markdown = self._render_markdown(data, config)

        return SectionResult(name="federation_health", data=data, markdown=markdown, metrics={})

    def _render_markdown(self, data: Dict[str, Any], config: Dict[str, Any]) -> str:
        lines = [
            "## Federation Health",
            f"- **Healthy Peers:** {data['healthy_peers']}",
            f"- **Degraded Peers:** {data['degraded_peers']}",
            f"- **Offline Peers:** {data['offline_peers']}",
        ]

        if data.get("peer_details") and config.get("include_peer_details", False):
            lines.append("\n**Peer Details:**")
            for peer in data["peer_details"][:10]:
                lines.append(f"- {peer['instance_id']}: {peer['status']} ({peer['health']})")

        lines.append("")
        return "\n".join(lines)
