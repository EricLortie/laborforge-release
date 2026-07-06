"""
Federation Metrics Collector

Collects metrics from FederatedPeer, FederatedInvocationTrace, and
ActivityPubActor tables for federation network activity tracking.
"""

import logging
from typing import Dict, Any
from datetime import datetime, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from modules.services.metrics.base import BaseMetricsCollector

logger = logging.getLogger(__name__)


class FederationMetricsCollector(BaseMetricsCollector):
    """
    Collector for federation and ActivityPub metrics.

    Tracks:
    - Federated peer counts by status and trust level
    - Cross-instance invocation stats
    - ActivityPub actor counts and relationships
    """

    def collect(self, time_range: str = "24h") -> Dict[str, Any]:
        """
        Collect federation metrics.

        Args:
            time_range: Time window for temporal metrics

        Returns:
            Dictionary with federation and ActivityPub metrics
        """
        from modules.models import (
            ActivityPubActor,
            ActivityPubFollower,
            ActivityPubFollowing,
            ActivityPubRemoteActor,
            FederatedInvocationTrace,
            FederatedPeer,
        )

        cutoff = self._cutoff_for_window(time_range)

        # Federated peer counts
        peers_total = self._safe_count(
            "peers_total",
            lambda: self.db.query(FederatedPeer).count()
        )

        peers_reachable = self._safe_count(
            "peers_reachable",
            lambda: self.db.query(FederatedPeer).filter(
                FederatedPeer.is_reachable == True  # noqa: E712
            ).count()
        )

        peers_blocked = self._safe_count(
            "peers_blocked",
            lambda: self.db.query(FederatedPeer).filter(
                FederatedPeer.trust_level == "blocked"
            ).count()
        )

        peers_trusted = self._safe_count(
            "peers_trusted",
            lambda: self.db.query(FederatedPeer).filter(
                FederatedPeer.trust_level == "trusted"
            ).count()
        )

        peers_verified = self._safe_count(
            "peers_verified",
            lambda: self.db.query(FederatedPeer).filter(
                FederatedPeer.trust_level == "verified"
            ).count()
        )

        # Invocation metrics
        invocations_total = self._safe_count(
            "invocations_total",
            lambda: self.db.query(FederatedInvocationTrace).count()
        )

        invocations_successful = self._safe_count(
            "invocations_successful",
            lambda: self.db.query(FederatedInvocationTrace).filter(
                FederatedInvocationTrace.status == "completed"
            ).count()
        )

        invocations_failed = self._safe_count(
            "invocations_failed",
            lambda: self.db.query(FederatedInvocationTrace).filter(
                FederatedInvocationTrace.status.in_([
                    "failed",
                    "timeout",
                    "rejected",
                    "loop_detected",
                ])
            ).count()
        )

        # Recent invocations
        invocations_recent = self._safe_count(
            "invocations_recent",
            lambda: self.db.query(FederatedInvocationTrace).filter(
                FederatedInvocationTrace.received_at >= cutoff
            ).count()
        )

        # Success rate
        invocations_success_rate = self._calculate_rate(
            invocations_successful, invocations_total
        )

        # Average response time from peers
        avg_response_time_ms = self._safe_float(
            "avg_response_time_ms",
            lambda: self.db.query(func.avg(FederatedPeer.avg_response_time_ms)).filter(
                FederatedPeer.avg_response_time_ms.isnot(None)
            ).scalar(),
            default=0.0
        )

        # Average reputation score
        avg_reputation_score = self._safe_float(
            "avg_reputation_score",
            lambda: self.db.query(func.avg(FederatedPeer.reputation_score)).scalar(),
            default=0.5
        )

        # ActivityPub metrics
        activitypub_actors_total = self._safe_count(
            "activitypub_actors_total",
            lambda: self.db.query(ActivityPubActor).count()
        )

        # Relationship counts are stored in dedicated tables, not denormalized on actors.
        activitypub_followers = self._safe_count(
            "activitypub_followers",
            lambda: self.db.query(ActivityPubFollower).filter(
                ActivityPubFollower.status == "accepted"
            ).count()
        )

        activitypub_following = self._safe_count(
            "activitypub_following",
            lambda: self.db.query(ActivityPubFollowing).filter(
                ActivityPubFollowing.status == "accepted"
            ).count()
        )

        # Local actors live in ActivityPubActor; remote actors are cached separately.
        activitypub_actors_local = self._safe_count(
            "activitypub_actors_local",
            lambda: self.db.query(ActivityPubActor).count()
        )

        activitypub_actors_remote = self._safe_count(
            "activitypub_actors_remote",
            lambda: self.db.query(ActivityPubRemoteActor).count()
        )

        # Seed server count
        seed_servers = self._safe_count(
            "seed_servers",
            lambda: self.db.query(FederatedPeer).filter(
                FederatedPeer.is_seed_server == True  # noqa: E712
            ).count()
        )

        return {
            "peers_total": peers_total,
            "peers_reachable": peers_reachable,
            "peers_blocked": peers_blocked,
            "peers_trusted": peers_trusted,
            "peers_verified": peers_verified,
            "seed_servers": seed_servers,
            "invocations_total": invocations_total,
            "invocations_successful": invocations_successful,
            "invocations_failed": invocations_failed,
            "invocations_recent": invocations_recent,
            "invocations_success_rate": invocations_success_rate,
            "avg_response_time_ms": round(avg_response_time_ms, 1),
            "avg_reputation_score": round(avg_reputation_score, 3),
            "activitypub_actors_total": activitypub_actors_total,
            "activitypub_actors_local": activitypub_actors_local,
            "activitypub_actors_remote": activitypub_actors_remote,
            "activitypub_followers": activitypub_followers,
            "activitypub_following": activitypub_following,
            "time_range": time_range,
            "collected_at": datetime.now(timezone.utc).isoformat(),
        }

    def get_public_metrics(self, full_metrics: Dict[str, Any]) -> Dict[str, Any]:
        """
        Filter to public-safe federation metrics.

        Shows aggregate counts and rates without peer-specific details.
        """
        return {
            "peersTotal": full_metrics.get("peers_total", 0),
            "peersReachable": full_metrics.get("peers_reachable", 0),
            "peersBlocked": full_metrics.get("peers_blocked", 0),
            "invocationsTotal": full_metrics.get("invocations_total", 0),
            "invocationsSuccessRate": full_metrics.get("invocations_success_rate", 0.0),
            "avgResponseTimeMs": full_metrics.get("avg_response_time_ms", 0.0),
            "activityPubActors": full_metrics.get("activitypub_actors_total", 0),
            "activityPubFollowers": full_metrics.get("activitypub_followers", 0),
        }
