"""
Conversation Metrics Collector

Collects analytics about conversation depth, duration, outcomes,
and engagement patterns across the platform.
"""

import logging
from typing import Dict, Any, List
from datetime import datetime, timezone

from sqlalchemy import func, and_, case
from sqlalchemy.orm import Session

from modules.services.metrics.base import BaseMetricsCollector

logger = logging.getLogger(__name__)


class ConversationMetricsCollector(BaseMetricsCollector):
    """
    Collector for conversation analytics.

    Tracks:
    - Conversation depth (message counts)
    - Duration (start to end time)
    - Outcomes (success/partial/failure rates)
    - Engagement patterns by conversation type
    - Cross-ecosystem participation
    """

    def collect(self, time_range: str = "24h") -> Dict[str, Any]:
        """
        Collect conversation analytics.

        Args:
            time_range: Time window for temporal metrics

        Returns:
            Dictionary with conversation analytics
        """
        from modules.models import Conversation, Message

        cutoff = self._cutoff_for_window(time_range)

        # Total conversations
        total_conversations = self._safe_count(
            "total_conversations",
            lambda: self.db.query(Conversation).count()
        )

        # Conversations in time window
        recent_conversations = self._safe_count(
            "recent_conversations",
            lambda: self.db.query(Conversation).filter(
                Conversation.created_at >= cutoff
            ).count()
        )

        # Conversations by status
        status_counts = self._get_status_breakdown()

        # Conversations by type
        type_counts = self._get_type_breakdown()

        # Outcome tracking
        outcomes = self._get_outcome_breakdown()

        # Depth analytics (message count distributions)
        depth_stats = self._get_depth_statistics()

        # Duration analytics
        duration_stats = self._get_duration_statistics(cutoff)

        # Cross-ecosystem participation
        cross_ecosystem = self._get_cross_ecosystem_stats()

        # Recent activity
        active_sessions = self._safe_count(
            "active_sessions",
            lambda: self.db.query(Conversation).filter(
                Conversation.session_status == "active"
            ).count()
        )

        # Engagement rates
        engaged_conversations = self._safe_count(
            "engaged_conversations",
            lambda: self.db.query(Conversation).filter(
                Conversation.message_count >= 4,
                Conversation.created_at >= cutoff
            ).count()
        )

        engagement_rate = self._calculate_rate(
            engaged_conversations,
            recent_conversations
        )

        return {
            "total_conversations": total_conversations,
            "recent_conversations": recent_conversations,
            "active_sessions": active_sessions,
            "by_status": status_counts,
            "by_type": type_counts,
            "outcomes": outcomes,
            "depth": depth_stats,
            "duration": duration_stats,
            "cross_ecosystem": cross_ecosystem,
            "engagement_rate": engagement_rate,
            "time_range": time_range,
            "collected_at": datetime.now(timezone.utc).isoformat(),
        }

    def _get_status_breakdown(self) -> Dict[str, int]:
        """Get conversation counts by session status."""
        from modules.models import Conversation

        try:
            results = self.db.query(
                Conversation.session_status,
                func.count(Conversation.id)
            ).group_by(Conversation.session_status).all()

            return {status or "unknown": count for status, count in results}
        except Exception as e:
            logger.warning(f"Error getting status breakdown: {e}")
            return {}

    def _get_type_breakdown(self) -> Dict[str, int]:
        """Get conversation counts by type."""
        from modules.models import Conversation

        try:
            results = self.db.query(
                Conversation.conversation_type,
                func.count(Conversation.id)
            ).group_by(Conversation.conversation_type).all()

            return {conv_type or "unknown": count for conv_type, count in results}
        except Exception as e:
            logger.warning(f"Error getting type breakdown: {e}")
            return {}

    def _get_outcome_breakdown(self) -> Dict[str, Any]:
        """Get outcome statistics for completed conversations."""
        from modules.models import Conversation

        try:
            # Count by outcome
            outcome_counts = self.db.query(
                Conversation.outcome,
                func.count(Conversation.id)
            ).filter(
                Conversation.outcome.isnot(None)
            ).group_by(Conversation.outcome).all()

            outcome_dict = {outcome or "unknown": count for outcome, count in outcome_counts}

            # Calculate rates
            total_with_outcomes = sum(outcome_dict.values())
            success_count = outcome_dict.get("success", 0)
            partial_count = outcome_dict.get("partial", 0)
            failure_count = outcome_dict.get("failure", 0)

            return {
                "by_outcome": outcome_dict,
                "total_assessed": total_with_outcomes,
                "success_rate": self._calculate_rate(success_count, total_with_outcomes),
                "partial_rate": self._calculate_rate(partial_count, total_with_outcomes),
                "failure_rate": self._calculate_rate(failure_count, total_with_outcomes),
            }
        except Exception as e:
            logger.warning(f"Error getting outcome breakdown: {e}")
            return {
                "by_outcome": {},
                "total_assessed": 0,
                "success_rate": 0.0,
                "partial_rate": 0.0,
                "failure_rate": 0.0,
            }

    def _get_depth_statistics(self) -> Dict[str, Any]:
        """Get conversation depth (message count) statistics."""
        from modules.models import Conversation

        try:
            # Average message count
            avg_messages = self.db.query(
                func.avg(Conversation.message_count)
            ).filter(
                Conversation.message_count > 0
            ).scalar() or 0.0

            # Message count distribution buckets
            buckets = {
                "1_message": self._safe_count(
                    "depth_1",
                    lambda: self.db.query(Conversation).filter(
                        Conversation.message_count == 1
                    ).count()
                ),
                "2_3_messages": self._safe_count(
                    "depth_2_3",
                    lambda: self.db.query(Conversation).filter(
                        Conversation.message_count.between(2, 3)
                    ).count()
                ),
                "4_10_messages": self._safe_count(
                    "depth_4_10",
                    lambda: self.db.query(Conversation).filter(
                        Conversation.message_count.between(4, 10)
                    ).count()
                ),
                "11_25_messages": self._safe_count(
                    "depth_11_25",
                    lambda: self.db.query(Conversation).filter(
                        Conversation.message_count.between(11, 25)
                    ).count()
                ),
                "26_plus_messages": self._safe_count(
                    "depth_26_plus",
                    lambda: self.db.query(Conversation).filter(
                        Conversation.message_count > 25
                    ).count()
                ),
            }

            # Max message count
            max_messages = self.db.query(
                func.max(Conversation.message_count)
            ).scalar() or 0

            return {
                "avg_message_count": round(avg_messages, 1),
                "max_message_count": max_messages,
                "distribution": buckets,
            }
        except Exception as e:
            logger.warning(f"Error getting depth statistics: {e}")
            return {
                "avg_message_count": 0.0,
                "max_message_count": 0,
                "distribution": {},
            }

    def _get_duration_statistics(self, cutoff: datetime) -> Dict[str, Any]:
        """Get conversation duration statistics for ended conversations."""
        from modules.models import Conversation

        try:
            # Get completed conversations with ended_at in time window
            # Calculate duration from outcome_metrics if available
            durations = []
            conversations = self.db.query(Conversation).filter(
                and_(
                    Conversation.ended_at.isnot(None),
                    Conversation.ended_at >= cutoff,
                    Conversation.outcome_metrics.isnot(None)
                )
            ).all()

            for conv in conversations:
                if conv.outcome_metrics and "duration_seconds" in conv.outcome_metrics:
                    durations.append(conv.outcome_metrics["duration_seconds"])

            if not durations:
                return {
                    "avg_duration_seconds": 0.0,
                    "avg_duration_minutes": 0.0,
                    "max_duration_seconds": 0.0,
                    "min_duration_seconds": 0.0,
                    "sample_size": 0,
                }

            avg_duration = sum(durations) / len(durations)
            max_duration = max(durations)
            min_duration = min(durations)

            # Duration buckets
            buckets = {
                "under_1_min": sum(1 for d in durations if d < 60),
                "1_5_min": sum(1 for d in durations if 60 <= d < 300),
                "5_15_min": sum(1 for d in durations if 300 <= d < 900),
                "15_30_min": sum(1 for d in durations if 900 <= d < 1800),
                "over_30_min": sum(1 for d in durations if d >= 1800),
            }

            return {
                "avg_duration_seconds": round(avg_duration, 1),
                "avg_duration_minutes": round(avg_duration / 60, 2),
                "max_duration_seconds": round(max_duration, 1),
                "min_duration_seconds": round(min_duration, 1),
                "sample_size": len(durations),
                "distribution": buckets,
            }
        except Exception as e:
            logger.warning(f"Error getting duration statistics: {e}")
            return {
                "avg_duration_seconds": 0.0,
                "avg_duration_minutes": 0.0,
                "max_duration_seconds": 0.0,
                "min_duration_seconds": 0.0,
                "sample_size": 0,
            }

    def _get_cross_ecosystem_stats(self) -> Dict[str, Any]:
        """Get statistics about cross-ecosystem participation."""
        from modules.models import Conversation

        try:
            # Conversations with federated access
            federated_conversations = self._safe_count(
                "federated_conversations",
                lambda: self.db.query(Conversation).filter(
                    Conversation.federated_access != "none"
                ).count()
            )

            # Conversations with remote participants
            remote_participation = self._safe_count(
                "remote_participation",
                lambda: self.db.query(Conversation).filter(
                    Conversation.federated_message_count > 0
                ).count()
            )

            # Total federated messages
            total_federated_messages = self.db.query(
                func.sum(Conversation.federated_message_count)
            ).scalar() or 0

            return {
                "federated_conversations": federated_conversations,
                "conversations_with_remote_participants": remote_participation,
                "total_federated_messages": total_federated_messages,
            }
        except Exception as e:
            logger.warning(f"Error getting cross-ecosystem stats: {e}")
            return {
                "federated_conversations": 0,
                "conversations_with_remote_participants": 0,
                "total_federated_messages": 0,
            }

    def get_public_metrics(self, full_metrics: Dict[str, Any]) -> Dict[str, Any]:
        """
        Filter to public-safe conversation metrics.

        All conversation analytics are aggregate counts and rates,
        safe for public display.
        """
        return {
            "totalConversations": full_metrics.get("total_conversations", 0),
            "recentConversations": full_metrics.get("recent_conversations", 0),
            "activeSessions": full_metrics.get("active_sessions", 0),
            "byType": full_metrics.get("by_type", {}),
            "outcomes": {
                "successRate": full_metrics.get("outcomes", {}).get("success_rate", 0.0),
                "partialRate": full_metrics.get("outcomes", {}).get("partial_rate", 0.0),
                "failureRate": full_metrics.get("outcomes", {}).get("failure_rate", 0.0),
            },
            "depth": {
                "avgMessageCount": full_metrics.get("depth", {}).get("avg_message_count", 0.0),
            },
            "duration": {
                "avgMinutes": full_metrics.get("duration", {}).get("avg_duration_minutes", 0.0),
            },
            "engagementRate": full_metrics.get("engagement_rate", 0.0),
        }
