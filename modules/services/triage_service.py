"""
Triage Service - Comprehensive System Activity Snapshot

Provides a unified snapshot of recent system activity, errors, and health status
for debugging and monitoring. Designed to be called from:
- Launcher CLI (local triage)
- API endpoints (superuser access)
- MCP servers (AI agent access)

The triage snapshot includes:
- System stats (counts of all major entities)
- Recent errors (from log_entries with tracebacks)
- Recent activity (conversations, messages, content, workflows, tool calls)
- Health status (Celery tasks, vector DB, MCP servers)
- Integrity summary (latest check results)
"""

import logging
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session
from sqlalchemy import func, desc, and_, or_

logger = logging.getLogger(__name__)


class TriageService:
    """
    Service for generating comprehensive system triage snapshots.

    Usage:
        from modules.services.triage_service import TriageService
        from modules.database import SessionLocal

        db = SessionLocal()
        service = TriageService(db)
        snapshot = service.generate_snapshot()
    """

    def __init__(self, db: Session, ecosystem_id: Optional[int] = None):
        """
        Initialize the triage service.

        Args:
            db: Database session
            ecosystem_id: Optional ecosystem filter (None = platform-wide)
        """
        self.db = db
        self.ecosystem_id = ecosystem_id

    def generate_snapshot(
        self,
        include_stats: bool = True,
        include_errors: bool = True,
        include_activity: bool = True,
        include_health: bool = True,
        include_integrity: bool = True,
        error_limit: int = 50,
        activity_limit: int = 20,
        hours_back: int = 24,
    ) -> Dict[str, Any]:
        """
        Generate a comprehensive triage snapshot.

        Args:
            include_stats: Include system statistics
            include_errors: Include recent errors from logs
            include_activity: Include recent activity (conversations, content, etc.)
            include_health: Include health status checks
            include_integrity: Include integrity check summary
            error_limit: Maximum number of errors to include
            activity_limit: Maximum items per activity category
            hours_back: How far back to look for recent activity

        Returns:
            Comprehensive triage snapshot dict
        """
        start_time = datetime.now(timezone.utc)
        cutoff_time = start_time - timedelta(hours=hours_back)

        snapshot = {
            "metadata": {
                "generated_at": start_time.isoformat(),
                "ecosystem_id": self.ecosystem_id,
                "scope": "ecosystem" if self.ecosystem_id else "platform",
                "hours_back": hours_back,
                "error_limit": error_limit,
                "activity_limit": activity_limit,
            },
            "sections": {},
            "summary": {
                "has_critical_errors": False,
                "error_count": 0,
                "warning_count": 0,
                "health_issues": [],
            }
        }

        try:
            if include_stats:
                snapshot["sections"]["stats"] = self._collect_stats()

            if include_errors:
                errors_data = self._collect_errors(cutoff_time, error_limit)
                snapshot["sections"]["errors"] = errors_data
                snapshot["summary"]["error_count"] = errors_data.get("total_count", 0)
                snapshot["summary"]["has_critical_errors"] = errors_data.get("has_critical", False)

            if include_activity:
                snapshot["sections"]["activity"] = self._collect_activity(cutoff_time, activity_limit)

            if include_health:
                health_data = self._collect_health()
                snapshot["sections"]["health"] = health_data
                snapshot["summary"]["health_issues"] = health_data.get("issues", [])

            if include_integrity:
                snapshot["sections"]["integrity"] = self._collect_integrity_summary()

            # Calculate generation time
            end_time = datetime.now(timezone.utc)
            snapshot["metadata"]["generation_time_ms"] = int((end_time - start_time).total_seconds() * 1000)

        except Exception as e:
            logger.error(f"Triage snapshot generation failed: {e}", exc_info=True)
            snapshot["error"] = str(e)
            snapshot["summary"]["health_issues"].append(f"Triage generation error: {e}")

        return snapshot

    def _collect_stats(self) -> Dict[str, Any]:
        """Collect system statistics."""
        from modules.models import (
            Ecosystem, User, Agent, Conversation, Message, Content,
            LangGraphWorkflow, WorkflowExecution, MCPToolCallLog,
            MCPServerInstance, MCPDiscoveredTool, Task,
            OntologyEntity, OntologyRelationship, OntologyVersion, OntologyExtractionLog,
        )

        stats = {
            "entities": {},
            "engagement": {},
            "content": {},
            "automation": {},
            "mcp": {},
        }

        try:
            # Entity counts
            eco_query = self.db.query(func.count(Ecosystem.id))
            user_query = self.db.query(func.count(User.id))
            agent_query = self.db.query(func.count(Agent.id))

            if self.ecosystem_id:
                agent_query = agent_query.filter(Agent.ecosystem_id == self.ecosystem_id)

            stats["entities"] = {
                "ecosystems": eco_query.scalar() or 0,
                "users": user_query.scalar() or 0,
                "agents": agent_query.scalar() or 0,
            }

            # Engagement counts
            conv_query = self.db.query(func.count(Conversation.id))
            msg_query = self.db.query(func.count(Message.id))

            if self.ecosystem_id:
                conv_query = conv_query.filter(Conversation.ecosystem_id == self.ecosystem_id)
                msg_query = msg_query.join(Conversation).filter(
                    Conversation.ecosystem_id == self.ecosystem_id
                )

            stats["engagement"] = {
                "conversations": conv_query.scalar() or 0,
                "messages": msg_query.scalar() or 0,
            }

            # Content counts
            content_query = self.db.query(func.count(Content.id))
            if self.ecosystem_id:
                content_query = content_query.filter(Content.ecosystem_id == self.ecosystem_id)

            stats["content"] = {
                "documents": content_query.scalar() or 0,
            }

            # Automation counts
            workflow_query = self.db.query(func.count(LangGraphWorkflow.id))
            execution_query = self.db.query(func.count(WorkflowExecution.id))
            tool_call_query = self.db.query(func.count(MCPToolCallLog.id))

            if self.ecosystem_id:
                workflow_query = workflow_query.filter(LangGraphWorkflow.ecosystem_id == self.ecosystem_id)
                execution_query = execution_query.filter(WorkflowExecution.ecosystem_id == self.ecosystem_id)
                tool_call_query = tool_call_query.filter(MCPToolCallLog.ecosystem_id == self.ecosystem_id)

            stats["automation"] = {
                "workflows": workflow_query.scalar() or 0,
                "workflow_runs": execution_query.scalar() or 0,
                "tool_calls": tool_call_query.scalar() or 0,
            }

            # MCP counts (platform-wide)
            stats["mcp"] = {
                "server_instances": self.db.query(func.count(MCPServerInstance.id)).scalar() or 0,
                "discovered_tools": self.db.query(func.count(MCPDiscoveredTool.id)).scalar() or 0,
                "scheduled_tasks": self.db.query(func.count(Task.id)).scalar() or 0,
            }

            # Ontology counts
            entity_query = self.db.query(func.count(OntologyEntity.id)).filter(
                OntologyEntity.archived_at == None,  # noqa: E711
                OntologyEntity.valid_to == None,  # noqa: E711
            )
            relationship_query = self.db.query(func.count(OntologyRelationship.id)).filter(
                OntologyRelationship.valid_to == None,  # noqa: E711
            )
            version_query = self.db.query(func.count(OntologyVersion.id)).filter(
                OntologyVersion.is_active == True,  # noqa: E712
            )
            extraction_query = self.db.query(func.count(OntologyExtractionLog.id))

            if self.ecosystem_id:
                entity_query = entity_query.filter(OntologyEntity.ecosystem_id == self.ecosystem_id)
                relationship_query = relationship_query.filter(OntologyRelationship.ecosystem_id == self.ecosystem_id)
                version_query = version_query.filter(OntologyVersion.ecosystem_id == self.ecosystem_id)
                extraction_query = extraction_query.filter(OntologyExtractionLog.ecosystem_id == self.ecosystem_id)

            stats["ontology"] = {
                "entities": entity_query.scalar() or 0,
                "relationships": relationship_query.scalar() or 0,
                "active_versions": version_query.scalar() or 0,
                "total_extractions": extraction_query.scalar() or 0,
            }

        except Exception as e:
            logger.error(f"Failed to collect stats: {e}")
            stats["error"] = str(e)

        return stats

    def _collect_errors(self, cutoff_time: datetime, limit: int) -> Dict[str, Any]:
        """Collect recent errors from log entries."""
        from modules.models import LogEntry

        errors_data = {
            "total_count": 0,
            "has_critical": False,
            "by_category": {},
            "by_error_type": {},
            "by_logger": {},
            "recent_errors": [],
            "errors_with_traceback": [],
        }

        try:
            # Base query for errors
            query = self.db.query(LogEntry).filter(
                LogEntry.level >= 40,  # ERROR and above
                LogEntry.timestamp >= cutoff_time
            )

            if self.ecosystem_id:
                query = query.filter(LogEntry.ecosystem_id == self.ecosystem_id)

            # Total count
            errors_data["total_count"] = query.count()

            # Check for critical errors
            critical_count = query.filter(LogEntry.level >= 50).count()
            errors_data["has_critical"] = critical_count > 0

            # Group by category
            category_counts = self.db.query(
                LogEntry.category,
                func.count(LogEntry.id)
            ).filter(
                LogEntry.level >= 40,
                LogEntry.timestamp >= cutoff_time
            )
            if self.ecosystem_id:
                category_counts = category_counts.filter(LogEntry.ecosystem_id == self.ecosystem_id)
            category_counts = category_counts.group_by(LogEntry.category).all()
            errors_data["by_category"] = {cat or "unknown": count for cat, count in category_counts}

            # Group by error_type
            type_counts = self.db.query(
                LogEntry.error_type,
                func.count(LogEntry.id)
            ).filter(
                LogEntry.level >= 40,
                LogEntry.timestamp >= cutoff_time
            )
            if self.ecosystem_id:
                type_counts = type_counts.filter(LogEntry.ecosystem_id == self.ecosystem_id)
            type_counts = type_counts.group_by(LogEntry.error_type).all()
            errors_data["by_error_type"] = {etype or "unknown": count for etype, count in type_counts}

            # Group by logger
            logger_counts = self.db.query(
                LogEntry.logger,
                func.count(LogEntry.id)
            ).filter(
                LogEntry.level >= 40,
                LogEntry.timestamp >= cutoff_time
            )
            if self.ecosystem_id:
                logger_counts = logger_counts.filter(LogEntry.ecosystem_id == self.ecosystem_id)
            logger_counts = logger_counts.group_by(LogEntry.logger).order_by(
                desc(func.count(LogEntry.id))
            ).limit(10).all()
            errors_data["by_logger"] = {lgr or "unknown": count for lgr, count in logger_counts}

            # Recent errors (without full traceback)
            recent = query.order_by(desc(LogEntry.timestamp)).limit(limit).all()
            errors_data["recent_errors"] = [
                {
                    "timestamp": e.timestamp.isoformat() if e.timestamp else None,
                    "level": self._level_name(e.level),
                    "logger": e.logger,
                    "category": e.category,
                    "error_type": e.error_type,
                    "message": (e.message or "")[:500],  # Truncate long messages
                    "agent_id": e.agent_id,
                    "conversation_id": e.conversation_id,
                }
                for e in recent
            ]

            # Errors with context details (more detailed, fewer)
            # Note: Tracebacks may be stored in the context JSON field
            with_context = query.filter(
                LogEntry.has_details == True
            ).order_by(desc(LogEntry.timestamp)).limit(10).all()

            errors_data["errors_with_context"] = [
                {
                    "timestamp": e.timestamp.isoformat() if e.timestamp else None,
                    "logger": e.logger,
                    "error_type": e.error_type,
                    "message": e.message,
                    "context": e.context if isinstance(e.context, dict) else None,
                }
                for e in with_context
            ]

        except Exception as e:
            logger.error(f"Failed to collect errors: {e}")
            errors_data["error"] = str(e)

        return errors_data

    def _collect_activity(self, cutoff_time: datetime, limit: int) -> Dict[str, Any]:
        """Collect recent activity across all components."""
        from modules.models import (
            Conversation, Message, Content, WorkflowExecution,
            MCPToolCallLog, Task, Agent, OntologyExtractionLog,
        )

        activity = {
            "conversations": [],
            "messages": [],
            "content": [],
            "workflow_runs": [],
            "tool_calls": [],
            "scheduled_tasks": [],
            "ontology_extractions": [],
        }

        try:
            # Recent conversations
            conv_query = self.db.query(Conversation).filter(
                Conversation.created_at >= cutoff_time
            )
            if self.ecosystem_id:
                conv_query = conv_query.filter(Conversation.ecosystem_id == self.ecosystem_id)

            recent_convs = conv_query.order_by(desc(Conversation.created_at)).limit(limit).all()
            activity["conversations"] = [
                {
                    "id": c.id,
                    "created_at": c.created_at.isoformat() if c.created_at else None,
                    "agent_id": c.agent_id,
                    "ecosystem_id": c.ecosystem_id,
                    "conversation_type": getattr(c, "conversation_type", None),
                    "message_count": self.db.query(func.count(Message.id)).filter(
                        Message.conversation_id == c.id
                    ).scalar() or 0,
                }
                for c in recent_convs
            ]

            # Recent messages (just counts by role)
            msg_query = self.db.query(
                Message.role,
                func.count(Message.id)
            ).filter(
                Message.created_at >= cutoff_time
            )
            if self.ecosystem_id:
                msg_query = msg_query.join(Conversation).filter(
                    Conversation.ecosystem_id == self.ecosystem_id
                )
            msg_counts = msg_query.group_by(Message.role).all()
            activity["messages"] = {
                "by_role": {role: count for role, count in msg_counts},
                "total": sum(count for _, count in msg_counts),
            }

            # Recent content
            content_query = self.db.query(Content).filter(
                Content.uploaded_at >= cutoff_time
            )
            if self.ecosystem_id:
                content_query = content_query.filter(Content.ecosystem_id == self.ecosystem_id)

            recent_content = content_query.order_by(desc(Content.uploaded_at)).limit(limit).all()
            activity["content"] = [
                {
                    "id": c.id,
                    "uploaded_at": c.uploaded_at.isoformat() if c.uploaded_at else None,
                    "filename": c.filename,
                    "category": c.category,
                    "ecosystem_id": c.ecosystem_id,
                    "vector_status": getattr(c, "vector_processing_status", None),
                }
                for c in recent_content
            ]

            # Recent workflow runs
            exec_query = self.db.query(WorkflowExecution).filter(
                WorkflowExecution.started_at >= cutoff_time
            )
            if self.ecosystem_id:
                exec_query = exec_query.filter(WorkflowExecution.ecosystem_id == self.ecosystem_id)

            recent_execs = exec_query.order_by(desc(WorkflowExecution.started_at)).limit(limit).all()
            activity["workflow_runs"] = [
                {
                    "id": e.id,
                    "workflow_id": e.workflow_id,
                    "started_at": e.started_at.isoformat() if e.started_at else None,
                    "completed_at": e.completed_at.isoformat() if e.completed_at else None,
                    "status": e.status,
                    "error_message": e.error_message[:200] if e.error_message else None,
                }
                for e in recent_execs
            ]

            # Recent tool calls
            tool_query = self.db.query(MCPToolCallLog).filter(
                MCPToolCallLog.timestamp >= cutoff_time
            )
            if self.ecosystem_id:
                tool_query = tool_query.filter(MCPToolCallLog.ecosystem_id == self.ecosystem_id)

            recent_tools = tool_query.order_by(desc(MCPToolCallLog.timestamp)).limit(limit).all()
            activity["tool_calls"] = [
                {
                    "id": t.id,
                    "tool_name": t.tool_name,
                    "mcp_instance_id": t.mcp_instance_id,
                    "timestamp": t.timestamp.isoformat() if t.timestamp else None,
                    "success": t.success,
                    "duration_ms": t.duration_ms,
                    "error": (t.error_message or "")[:200] if not t.success else None,
                }
                for t in recent_tools
            ]

            # Tool call summary
            tool_summary = self.db.query(
                MCPToolCallLog.success,
                func.count(MCPToolCallLog.id)
            ).filter(
                MCPToolCallLog.timestamp >= cutoff_time
            )
            if self.ecosystem_id:
                tool_summary = tool_summary.filter(MCPToolCallLog.ecosystem_id == self.ecosystem_id)
            tool_summary = tool_summary.group_by(MCPToolCallLog.success).all()

            activity["tool_call_summary"] = {
                "successful": next((c for s, c in tool_summary if s), 0),
                "failed": next((c for s, c in tool_summary if not s), 0),
            }

            # Scheduled task status
            tasks = self.db.query(Task).order_by(
                desc(Task.last_run)
            ).limit(limit).all()
            activity["scheduled_tasks"] = [
                {
                    "id": t.id,
                    "task_id": t.task_id,
                    "description": (t.description or "")[:100],
                    "task_type": t.task_type,
                    "status": t.status,
                    "last_run": t.last_run.isoformat() if t.last_run else None,
                    "next_run": t.next_run.isoformat() if t.next_run else None,
                    "retry_count": t.retry_count,
                }
                for t in tasks
            ]

            # Recent ontology extractions
            extraction_query = self.db.query(OntologyExtractionLog).filter(
                OntologyExtractionLog.started_at >= cutoff_time
            )
            if self.ecosystem_id:
                extraction_query = extraction_query.filter(OntologyExtractionLog.ecosystem_id == self.ecosystem_id)

            recent_extractions = extraction_query.order_by(desc(OntologyExtractionLog.started_at)).limit(limit).all()
            activity["ontology_extractions"] = [
                {
                    "id": e.id,
                    "ecosystem_id": e.ecosystem_id,
                    "trigger_type": e.trigger_type,
                    "source_type": e.source_type,
                    "started_at": e.started_at.isoformat() if e.started_at else None,
                    "completed_at": e.completed_at.isoformat() if e.completed_at else None,
                    "status": e.status,
                    "entities_found": e.entities_found,
                    "entities_created": e.entities_created,
                    "relationships_found": e.relationships_found,
                    "relationships_created": e.relationships_created,
                    "error_message": (e.error_message or "")[:200] if e.status == "failed" else None,
                }
                for e in recent_extractions
            ]

            # Ontology extraction summary
            extraction_summary = self.db.query(
                OntologyExtractionLog.status,
                func.count(OntologyExtractionLog.id)
            ).filter(
                OntologyExtractionLog.started_at >= cutoff_time
            )
            if self.ecosystem_id:
                extraction_summary = extraction_summary.filter(OntologyExtractionLog.ecosystem_id == self.ecosystem_id)
            extraction_summary = extraction_summary.group_by(OntologyExtractionLog.status).all()

            activity["ontology_extraction_summary"] = {
                status or "unknown": count for status, count in extraction_summary
            }

        except Exception as e:
            logger.error(f"Failed to collect activity: {e}")
            activity["error"] = str(e)

        return activity

    def _collect_health(self) -> Dict[str, Any]:
        """Collect health status of various components."""
        from modules.models import (
            PeriodicTaskHealth, MCPServerInstance, EcosystemVectorProvider,
            Ecosystem, OntologyVersion, OntologyExtractionLog,
        )

        health = {
            "celery_tasks": [],
            "mcp_servers": [],
            "vector_providers": [],
            "ontology": {},
            "issues": [],
        }

        try:
            # Celery periodic task health
            task_health = self.db.query(PeriodicTaskHealth).all()
            for t in task_health:
                status = "healthy" if t.last_status == "success" else "unhealthy"
                health["celery_tasks"].append({
                    "task_name": t.task_name,
                    "last_status": t.last_status,
                    "last_success_at": t.last_success_at.isoformat() if t.last_success_at else None,
                    "last_failure_at": t.last_failure_at.isoformat() if t.last_failure_at else None,
                    "last_runtime_ms": t.last_runtime_ms,
                    "last_error": (t.last_error or "")[:200] if t.last_status == "failure" else None,
                })
                if t.last_status == "failure":
                    health["issues"].append(f"Celery task '{t.task_name}' last failed")

            # MCP server health
            mcp_query = self.db.query(MCPServerInstance)
            if self.ecosystem_id:
                mcp_query = mcp_query.filter(MCPServerInstance.ecosystem_id == self.ecosystem_id)

            mcp_servers = mcp_query.all()
            for s in mcp_servers:
                health["mcp_servers"].append({
                    "id": s.id,
                    "instance_name": s.instance_name,
                    "ecosystem_id": s.ecosystem_id,
                    "status": s.status,
                    "enabled": s.enabled,
                    "last_health_check": s.last_health_check.isoformat() if s.last_health_check else None,
                    "last_tool_sync": s.last_tool_sync.isoformat() if s.last_tool_sync else None,
                })
                if s.enabled and s.status not in ["healthy", "running", "connected", "external", "active"]:
                    health["issues"].append(f"MCP server '{s.instance_name}' status: {s.status}")

            # Vector provider health
            vector_query = self.db.query(EcosystemVectorProvider).filter(
                EcosystemVectorProvider.is_active == True
            )
            if self.ecosystem_id:
                vector_query = vector_query.filter(
                    EcosystemVectorProvider.ecosystem_id == self.ecosystem_id
                )

            for v in vector_query.all():
                health["vector_providers"].append({
                    "id": v.id,
                    "ecosystem_id": v.ecosystem_id,
                    "provider_name": v.provider_name,
                    "is_active": v.is_active,
                })

            # Check Chroma connectivity
            try:
                from modules.providers.vector.chroma import ChromaProvider
                # Just check if we can import - actual connectivity would need ecosystem context
                health["chroma_available"] = True
            except Exception as e:
                health["chroma_available"] = False
                health["issues"].append(f"Chroma provider not available: {e}")

            # Ontology health
            from datetime import timedelta
            from modules.utils import utcnow

            # Find ecosystems with ontology enabled
            eco_query = self.db.query(Ecosystem)
            if self.ecosystem_id:
                eco_query = eco_query.filter(Ecosystem.id == self.ecosystem_id)
            ecosystems = eco_query.all()

            ontology_enabled_ecos = []
            missing_active_schema = []
            stuck_extractions = []
            recent_failures = []

            for eco in ecosystems:
                settings = eco.settings or {}
                if not settings.get("ontology", {}).get("enabled", False):
                    continue
                ontology_enabled_ecos.append(eco.id)

                # Check for active schema
                active_version = (
                    self.db.query(OntologyVersion)
                    .filter(
                        OntologyVersion.ecosystem_id == eco.id,
                        OntologyVersion.is_active == True,  # noqa: E712
                    )
                    .first()
                )
                if not active_version:
                    missing_active_schema.append({
                        "ecosystem_id": eco.id,
                        "ecosystem_slug": eco.slug,
                    })

            # Check for stuck extractions (running > 30 min)
            if ontology_enabled_ecos:
                thirty_minutes_ago = utcnow() - timedelta(minutes=30)
                stuck = (
                    self.db.query(OntologyExtractionLog)
                    .filter(
                        OntologyExtractionLog.status == "running",
                        OntologyExtractionLog.started_at < thirty_minutes_ago,
                    )
                )
                if self.ecosystem_id:
                    stuck = stuck.filter(OntologyExtractionLog.ecosystem_id == self.ecosystem_id)
                stuck_extractions = [
                    {"id": e.id, "ecosystem_id": e.ecosystem_id, "started_at": e.started_at.isoformat()}
                    for e in stuck.limit(10).all()
                ]

                # Check for recent failures (last 24h)
                twenty_four_hours_ago = utcnow() - timedelta(hours=24)
                failures = (
                    self.db.query(OntologyExtractionLog)
                    .filter(
                        OntologyExtractionLog.status.in_(["failed", "error"]),
                        OntologyExtractionLog.started_at >= twenty_four_hours_ago,
                    )
                )
                if self.ecosystem_id:
                    failures = failures.filter(OntologyExtractionLog.ecosystem_id == self.ecosystem_id)
                recent_failures = [
                    {
                        "id": e.id,
                        "ecosystem_id": e.ecosystem_id,
                        "error": (e.error_message or "")[:100],
                    }
                    for e in failures.limit(10).all()
                ]

            health["ontology"] = {
                "ecosystems_enabled": len(ontology_enabled_ecos),
                "missing_active_schema": missing_active_schema,
                "stuck_extractions": stuck_extractions,
                "recent_failures_24h": len(recent_failures),
            }

            if missing_active_schema:
                health["issues"].append(
                    f"Ontology: {len(missing_active_schema)} ecosystem(s) missing active schema"
                )
            if stuck_extractions:
                health["issues"].append(
                    f"Ontology: {len(stuck_extractions)} extraction(s) stuck in running state"
                )
            if len(recent_failures) > 5:
                health["issues"].append(
                    f"Ontology: {len(recent_failures)} extraction failures in last 24h"
                )

        except Exception as e:
            logger.error(f"Failed to collect health: {e}")
            health["error"] = str(e)
            health["issues"].append(f"Health check error: {e}")

        return health

    def _collect_integrity_summary(self) -> Dict[str, Any]:
        """Collect latest integrity check summary."""
        from modules.models import SystemIntegrityReport

        integrity = {
            "latest_report": None,
            "summary": None,
        }

        try:
            # Get latest integrity report
            scope_filter = "ecosystem" if self.ecosystem_id else "platform"
            query = self.db.query(SystemIntegrityReport).filter(
                SystemIntegrityReport.scope == scope_filter
            )
            if self.ecosystem_id:
                query = query.filter(SystemIntegrityReport.ecosystem_id == self.ecosystem_id)

            latest = query.order_by(desc(SystemIntegrityReport.created_at)).first()

            if latest:
                integrity["latest_report"] = {
                    "id": latest.id,
                    "created_at": latest.created_at.isoformat() if latest.created_at else None,
                    "scope": latest.scope,
                    "mode": latest.mode,
                    "status": latest.status,
                }

                # Parse summary from report_metadata if available
                if latest.report_metadata and isinstance(latest.report_metadata, dict):
                    summary = latest.report_metadata.get("summary", {})
                    integrity["summary"] = {
                        "total_checks": summary.get("total_checks", 0),
                        "passed": summary.get("passed", 0),
                        "warnings": summary.get("warnings", 0),
                        "failed": summary.get("failed", 0),
                    }
            else:
                integrity["note"] = "No integrity reports found. Run an integrity check."

        except Exception as e:
            logger.error(f"Failed to collect integrity summary: {e}")
            integrity["error"] = str(e)

        return integrity

    def _level_name(self, level: int) -> str:
        """Convert log level int to name."""
        levels = {10: "DEBUG", 20: "INFO", 30: "WARNING", 40: "ERROR", 50: "CRITICAL"}
        return levels.get(level, f"LEVEL_{level}")


def generate_triage_snapshot(
    db: Session,
    ecosystem_id: Optional[int] = None,
    **kwargs
) -> Dict[str, Any]:
    """
    Convenience function to generate a triage snapshot.

    Args:
        db: Database session
        ecosystem_id: Optional ecosystem filter
        **kwargs: Additional options passed to TriageService.generate_snapshot()

    Returns:
        Triage snapshot dict
    """
    service = TriageService(db, ecosystem_id)
    return service.generate_snapshot(**kwargs)
