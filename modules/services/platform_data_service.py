"""
Platform Data Service

Unified data service for all platform-level statistics and metrics.
This eliminates code duplication between dashboard endpoints and agent tools.

Single source of truth for:
- Platform overview (ecosystems, users, agents, conversations, messages)
- System health metrics (uptime, response time, error rate)
- Cost tracking (by provider, by ecosystem)
- Recent activity (24h metrics)
- Ecosystem breakdown (per-ecosystem stats)
- Task statistics (scheduled, running, completed, failed)
- Provider model metadata

Usage:
    # In dashboard endpoint
    service = PlatformDataService(db)
    data = service.get_all_stats(time_range="30d", include_details=True)
    
    # In agent tool
    service = PlatformDataService(db)
    overview = service.get_overview()
    health = service.get_system_health()
"""

from typing import Dict, List, Optional, Any
from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session
from sqlalchemy import func

from modules.models import (
    Ecosystem, Agent, User, Conversation, Message, Task,
    EcosystemDocument, UserEcosystemMembership, MCPDiscoveredTool
)
from modules.providers.model_metadata import get_model_stats
from modules.log_handlers_utils import get_logger
from modules.utils import safe_int
from modules.conversations.visibility import real_message_filter

logger = get_logger("platform_data_service")


class PlatformDataService:
    """
    Unified service for all platform-level data queries.
    
    Provides structured data that can be used by:
    - Dashboard endpoints (returns JSON)
    - Agent tools (returns dict for reasoning)
    - CLI tools (returns dict for display)
    - Background jobs (returns dict for processing)
    """
    
    def __init__(self, db: Session):
        """
        Initialize service with database session.
        
        Args:
            db: SQLAlchemy database session
        """
        self.db = db

    def _rollback_safely(self) -> None:
        """
        Roll back the current transaction if it has been marked failed.

        Many of the methods in this service intentionally catch DB errors (e.g., optional
        tables in partially-migrated DBs) and continue. In Postgres, any failed statement
        aborts the transaction and *all subsequent statements will fail* until rollback.
        """
        try:
            self.db.rollback()
        except Exception:
            # If rollback itself fails (e.g., connection issues), keep the original error path.
            pass
    
    def get_overview(self, include_ecosystem_comparison: bool = True) -> Dict[str, Any]:
        """
        Get basic platform overview with entity counts.
        
        Returns:
            Dictionary with:
            - total_ecosystems: Total ecosystem count
            - active_ecosystems: Count of active ecosystems
            - total_users: Total platform users
            - total_agents: Total agents across all ecosystems
            - total_conversations: Total conversation count
            - total_messages: Total message count
            - total_documents: Total documents (RAG content)
            - total_tools: Total registered tools
            - total_tasks: Total tasks
            - ecosystem_comparison: Array of ecosystems ranked by activity
            - timestamp: When data was retrieved
        """
        from modules.models import UserEcosystemMembership

        def _safe_count(label: str, fn) -> int:
            try:
                return safe_int(fn(), 0)
            except Exception as e:
                # Important: don't fail the entire overview if an optional table/count is missing
                self._rollback_safely()
                logger.warning(f"Platform overview: failed to compute '{label}': {e}")
                return 0

        # Core counts (should be stable)
        total_ecosystems = _safe_count("total_ecosystems", lambda: self.db.query(Ecosystem).count())
        active_ecosystems = _safe_count(
            "active_ecosystems",
            lambda: self.db.query(Ecosystem).filter(Ecosystem.is_active == True).count(),
        )
        total_users = _safe_count("total_users", lambda: self.db.query(User).count())
        total_agents = _safe_count("total_agents", lambda: self.db.query(Agent).count())
        total_conversations = _safe_count("total_conversations", lambda: self.db.query(Conversation).count())

        # Messages: count the actual Message rows — the verifiable ground truth.
        #
        # The previous logic was max(sum(Conversation.message_count), count(Message)).
        # Conversation.message_count is a denormalized counter that drifts in BOTH
        # directions (over-increments on error/awaiting turns that bump the counter
        # without persisting a message; missed increments on direct Message inserts),
        # so max() surfaced the inflated denorm and over-reported the platform total
        # — observed 7918 vs 6667 real rows (+19%), contradicting even this service's
        # own per-ecosystem breakdown below.
        #
        # Count REAL messages (real_message_filter) — the single source of truth
        # for "real exchange vs platform debris" (failure-intercept markers,
        # empty content). This matches Conversation.message_count, which the
        # after_insert listener keeps as the debris-excluded real count, so the
        # headline total agrees with every per-conversation count. A plain
        # count(Message) over-reports by the debris rows (observed +118).
        total_messages = _safe_count(
            "total_messages_real",
            lambda: self.db.query(Message).filter(real_message_filter()).count(),
        )

        # Optional counts (may be missing in partially-migrated DBs)
        total_documents = _safe_count("total_documents", lambda: self.db.query(EcosystemDocument).count())
        total_tools = _safe_count("total_tools", lambda: self.db.query(MCPDiscoveredTool).count())
        total_tasks = _safe_count("total_tasks", lambda: self.db.query(Task).count())

        ecosystem_comparison: List[Dict[str, Any]] = []
        if include_ecosystem_comparison:
            try:
                # NOTE: This uses ALL-TIME counts (not time-filtered) since we want overall ecosystem health
                ecosystems = self.db.query(Ecosystem).filter(Ecosystem.is_active == True).all()
                for ecosystem in ecosystems:
                    conversation_count = self.db.query(Conversation).filter(
                        Conversation.ecosystem_id == ecosystem.id
                    ).count()
                    agent_count = self.db.query(Agent).filter(Agent.ecosystem_id == ecosystem.id).count()
                    user_count = self.db.query(UserEcosystemMembership).filter(
                        UserEcosystemMembership.ecosystem_id == ecosystem.id
                    ).count()
                    message_count = self.db.query(Message).join(
                        Conversation, Message.conversation_id == Conversation.id
                    ).filter(
                        Conversation.ecosystem_id == ecosystem.id,
                        real_message_filter(),
                    ).count()

                    ecosystem_comparison.append(
                        {
                            "ecosystem_id": ecosystem.id,
                            "ecosystem_name": ecosystem.name,
                            "ecosystem_slug": ecosystem.slug,
                            "conversation_count": conversation_count,
                            "message_count": message_count,
                            "agent_count": agent_count,
                            "user_count": user_count,
                        }
                    )
                ecosystem_comparison.sort(key=lambda x: x["conversation_count"], reverse=True)
            except Exception as e:
                self._rollback_safely()
                logger.warning(f"Platform overview: failed to compute ecosystem_comparison: {e}")
                ecosystem_comparison = []

        return {
            "total_ecosystems": total_ecosystems,
            "active_ecosystems": active_ecosystems,
            "total_users": total_users,
            "total_agents": total_agents,
            "total_conversations": total_conversations,
            "total_messages": total_messages,
            "total_documents": total_documents,
            "total_tools": total_tools,
            "total_tasks": total_tasks,
            "ecosystem_comparison": ecosystem_comparison,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    
    def get_system_health(self) -> Dict[str, Any]:
        """
        Get system health metrics from LogEntry table.
        
        Returns:
            Dictionary with:
            - status: "healthy" | "degraded" | "critical" | "unknown"
            - average_response_time: Avg response time in ms (from performance logs)
            - error_rate: Error rate percentage (0-100) from LogEntry table
            - last_updated: Timestamp
        """
        try:
            from modules.models import LogEntry
            
            # Query LogEntry table directly for last 24 hours
            cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
            recent_logs = self.db.query(LogEntry).filter(
                LogEntry.timestamp >= cutoff
            )
            
            # Calculate error rate from database
            error_count = recent_logs.filter(LogEntry.level >= 40).count()
            total_logs = recent_logs.count()
            error_rate = (error_count / total_logs * 100) if total_logs > 0 else 0.0
            
            # Performance metrics from performance category logs
            performance_logs = recent_logs.filter(
                LogEntry.category == 'performance',
                LogEntry.duration_ms.isnot(None)
            ).all()
            
            avg_response_time = 0.0
            if performance_logs:
                durations = [log.duration_ms for log in performance_logs if log.duration_ms is not None]
                avg_response_time = sum(durations) / len(durations) if durations else 0.0
            
            # Determine status based on health metrics (removed uptime dependency)
            if error_rate < 1.0 and avg_response_time < 500:
                status = "healthy"
            elif error_rate < 5.0 and avg_response_time < 1000:
                status = "degraded"
            elif error_rate < 10.0:
                status = "critical"
            else:
                status = "unknown"
            
            return {
                "status": status,
                "average_response_time": round(avg_response_time, 2),
                "error_rate": round(error_rate, 2),
                "last_updated": datetime.now(timezone.utc).isoformat()
            }
        except Exception as e:
            self._rollback_safely()
            logger.error(f"Failed to calculate system health: {e}", exc_info=True)
            return {
                "status": "unknown",
                "average_response_time": 0.0,
                "error_rate": 0.0,
                "error": str(e),
                "last_updated": datetime.now(timezone.utc).isoformat()
            }
    
    def get_costs(self, time_range: str = "30d") -> Dict[str, Any]:
        """
        Get cost breakdown by provider and ecosystem.
        
        Args:
            time_range: Time range for cost calculation (1w, 1m, 3m, 30d)
        
        Returns:
            Dictionary with:
            - total_cost: Total platform cost
            - cost_by_provider: Dict of provider -> cost
            - cost_by_ecosystem: Dict of ecosystem -> cost
            - time_range: Time range used
            - timestamp: When data was calculated
        """
        try:
            from modules.services.dashboard_costs_service import DashboardCostsService

            costs = DashboardCostsService(self.db).get_costs(scope="platform", ecosystem_id=None, time_range=time_range)
            return {
                "total_cost": costs.get("total_cost", 0.0),
                "cost_by_provider": costs.get("cost_by_provider", {}),
                "cost_by_ecosystem": costs.get("cost_by_ecosystem", {}),
                "time_range": time_range,
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
        except Exception as e:
            self._rollback_safely()
            logger.error(f"Failed to calculate platform costs: {e}", exc_info=True)
            return {
                "total_cost": 0.0,
                "cost_by_provider": {},
                "cost_by_ecosystem": {},
                "time_range": time_range,
                "error": str(e),
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
    
    def get_recent_activity(self, hours: int = 24) -> Dict[str, Any]:
        """
        Get recent activity metrics.
        
        Args:
            hours: Number of hours to look back (default: 24)
        
        Returns:
            Dictionary with:
            - conversations_created: Conversations created in period
            - messages_sent: Messages sent in period
            - agents_created: Agents created in period
            - users_created: Users created in period
            - period_hours: Hours analyzed
            - timestamp: When data was retrieved
        """
        try:
            cutoff_time = datetime.now(timezone.utc) - timedelta(hours=hours)
            
            return {
                "conversations_created": self.db.query(Conversation).filter(
                    Conversation.created_at >= cutoff_time
                ).count(),
                "messages_sent": self.db.query(Message).filter(
                    Message.created_at >= cutoff_time
                ).count(),
                "agents_created": self.db.query(Agent).filter(
                    Agent.created_at >= cutoff_time
                ).count(),
                "users_created": self.db.query(User).filter(
                    User.created_at >= cutoff_time
                ).count(),
                "period_hours": hours,
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
        except Exception as e:
            self._rollback_safely()
            logger.error(f"Failed to get recent activity: {e}", exc_info=True)
            return {
                "conversations_created": 0,
                "messages_sent": 0,
                "agents_created": 0,
                "users_created": 0,
                "period_hours": hours,
                "error": str(e),
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
    
    def get_ecosystem_breakdown(self, limit: int = 10) -> List[Dict[str, Any]]:
        """
        Get per-ecosystem activity breakdown.
        
        Args:
            limit: Maximum number of ecosystems to return (default: 10)
        
        Returns:
            List of dictionaries, each with:
            - ecosystem_id: Ecosystem ID
            - ecosystem_name: Ecosystem name
            - ecosystem_slug: Ecosystem slug
            - user_count: Users in ecosystem
            - agent_count: Agents in ecosystem
            - conversation_count: Conversations in ecosystem
            - activity_score: Combined activity metric
        """
        try:
            ecosystems = self.db.query(Ecosystem).all()
            breakdown = []
            
            for ecosystem in ecosystems:
                user_count = self.db.query(UserEcosystemMembership).filter(
                    UserEcosystemMembership.ecosystem_id == ecosystem.id
                ).count()
                
                agent_count = self.db.query(Agent).filter(
                    Agent.ecosystem_id == ecosystem.id
                ).count()
                
                conversation_count = self.db.query(Conversation).filter(
                    Conversation.ecosystem_id == ecosystem.id
                ).count()
                
                breakdown.append({
                    "ecosystem_id": ecosystem.id,
                    "ecosystem_name": ecosystem.name,
                    "ecosystem_slug": ecosystem.slug,
                    "user_count": user_count,
                    "agent_count": agent_count,
                    "conversation_count": conversation_count,
                    "activity_score": user_count + agent_count + conversation_count
                })
            
            # Sort by activity score and limit
            breakdown.sort(key=lambda x: x["activity_score"], reverse=True)
            return breakdown[:limit]
            
        except Exception as e:
            self._rollback_safely()
            logger.error(f"Failed to get ecosystem breakdown: {e}", exc_info=True)
            return []
    
    def get_task_statistics(self) -> Dict[str, Any]:
        """
        Get task statistics (scheduled, running, completed, failed).
        
        Returns:
            Dictionary with:
            - total_tasks: Total task count
            - scheduled: Scheduled tasks
            - running: Currently running tasks
            - completed: Completed tasks
            - failed: Failed tasks
            - agent_tasks: Tasks related to agents
            - timestamp: When data was retrieved
        """
        try:
            return {
                "total_tasks": self.db.query(Task).count(),
                "scheduled": self.db.query(Task).filter(Task.status == "scheduled").count(),
                "running": self.db.query(Task).filter(Task.status == "running").count(),
                "completed": self.db.query(Task).filter(Task.status == "completed").count(),
                "failed": self.db.query(Task).filter(Task.status == "failed").count(),
                "agent_tasks": self.db.query(Task).filter(
                    Task.function_name == "execute_agent_task"
                ).count(),
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
        except Exception as e:
            self._rollback_safely()
            logger.error(f"Failed to get task statistics: {e}", exc_info=True)
            return {
                "total_tasks": 0,
                "scheduled": 0,
                "running": 0,
                "completed": 0,
                "failed": 0,
                "agent_tasks": 0,
                "error": str(e),
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
    
    def get_provider_models(self) -> Dict[str, Any]:
        """
        Get provider model metadata statistics.
        
        Returns:
            Dictionary with provider model statistics from the model registry
        """
        try:
            return get_model_stats(self.db)
        except Exception as e:
            self._rollback_safely()
            logger.error(f"Failed to get provider model stats: {e}", exc_info=True)
            return {
                "error": str(e),
                "total_models": 0
            }
    
    def get_performance_metrics(self) -> Dict[str, Any]:
        """
        Get system performance metrics.
        
        Returns:
            Dictionary with:
            - average_response_time: Avg response time in ms (from messages)
            - database_usage: Database usage percentage (placeholder)
            - storage_usage: Storage usage percentage (placeholder)
            - api_call_volume: API call volume (placeholder)
            - timestamp: When data was retrieved
        """
        try:
            # Calculate average response time from messages
            avg_response = self.db.query(func.avg(Message.response_time_ms)).scalar()
            average_response_time = float(avg_response) if avg_response else 0.0
            
            # Calculate storage usage from document file sizes
            total_storage_bytes = self.db.query(func.coalesce(func.sum(EcosystemDocument.file_size_bytes), 0)).scalar()
            storage_gb = float(total_storage_bytes) / (1024 ** 3)  # Convert to GB

            # Calculate database usage approximation from row counts
            # (A rough proxy since actual DB size requires admin privileges)
            total_messages = self.db.query(func.count(Message.id)).scalar() or 0
            total_conversations = self.db.query(func.count(Conversation.id)).scalar() or 0
            total_documents = self.db.query(func.count(EcosystemDocument.id)).scalar() or 0
            # Approximate: avg 1KB per message, 2KB per conversation record, 500B per document record
            estimated_db_mb = (total_messages * 1 + total_conversations * 2 + total_documents * 0.5) / 1024

            # Calculate API call volume from messages in last 24 hours
            yesterday = datetime.now(timezone.utc) - timedelta(hours=24)
            api_call_volume = self.db.query(func.count(Message.id)).filter(
                Message.created_at >= yesterday
            ).scalar() or 0

            return {
                "average_response_time": round(average_response_time, 2),
                "database_usage_mb": round(estimated_db_mb, 2),
                "storage_usage_gb": round(storage_gb, 3),
                "api_call_volume_24h": api_call_volume,
                # Keep backwards compatible keys with zero values
                "database_usage": round(estimated_db_mb, 2),
                "storage_usage": round(storage_gb, 3),
                "api_call_volume": api_call_volume,
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
        except Exception as e:
            self._rollback_safely()
            logger.error(f"Failed to get performance metrics: {e}", exc_info=True)
            return {
                "average_response_time": 0.0,
                "database_usage": 0.0,
                "storage_usage": 0.0,
                "api_call_volume": 0,
                "error": str(e),
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
    
    def get_all_stats(
        self,
        time_range: str = "30d",
        include_ecosystem_breakdown: bool = True,
        include_tasks: bool = True,
        include_models: bool = True,
        ecosystem_limit: int = 10
    ) -> Dict[str, Any]:
        """
        Get comprehensive platform statistics (all data in one call).
        
        This is the primary method for getting all platform data at once.
        Used by dashboard endpoints and comprehensive agent tools.
        
        Args:
            time_range: Time range for cost calculation (1w, 1m, 3m, 30d)
            include_ecosystem_breakdown: Include per-ecosystem stats
            include_tasks: Include task statistics
            include_models: Include provider model statistics
            ecosystem_limit: Max ecosystems in breakdown
        
        Returns:
            Comprehensive dictionary with all platform statistics
        """
        stats = {
            "overview": self.get_overview(),
            "system_health": self.get_system_health(),
            "costs": self.get_costs(time_range),
            "recent_activity": self.get_recent_activity(24),
            "performance": self.get_performance_metrics(),
        }
        
        if include_ecosystem_breakdown:
            stats["ecosystem_breakdown"] = self.get_ecosystem_breakdown(ecosystem_limit)
        
        if include_tasks:
            stats["tasks"] = self.get_task_statistics()
        
        if include_models:
            stats["provider_models"] = self.get_provider_models()
        
        stats["timestamp"] = datetime.now(timezone.utc).isoformat()
        
        return stats

