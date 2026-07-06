"""
Dashboard Snapshot Service

Generates and stores pre-computed dashboard snapshots for performance.
Consolidates all 13+ dashboard data sources into a single snapshot.

This service is called by the scheduler every 10 minutes to generate
fresh dashboard data, enabling fast dashboard loads (5-10ms vs 500-2000ms).
"""

import logging
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, Optional, List, Sequence
from sqlalchemy.orm import Session
import time

from modules.models import DashboardSnapshot, Ecosystem, Conversation, Agent, User, Message, Task, SystemIntegrityReport, JobInstall, AgentJobAssignment, LangGraphWorkflow, MCPServerDefinition, MCPServerInstance, MemoryEntry, AgentMemory, UserSession, OntologyEntity, OntologyRelationship, Summary, MCPDiscoveredTool, MemoryExtractionTracking, Skill, SkillExecution, Comment, Reaction, EngagementEvent
from modules.database import SessionLocal
from modules.conversations.visibility import real_message_filter

# Import all existing services
from modules.services.platform_data_service import PlatformDataService
from modules.services.workflow_data_service import WorkflowDataService
from modules.services.tool_data_service import ToolDataService
from modules.services.rag_data_service import RagDataService
from modules.services.storage_data_service import StorageDataService
from modules.services.email_data_service import EmailDataService
from modules.platform_monitoring import get_platform_monitor
from modules.services.dashboard_costs_service import DashboardCostsService

# Extended metrics collectors
from modules.services.metrics import (
    VoiceMetricsCollector,
    FederationMetricsCollector,
    CostMetricsCollector,
    HealthMetricsCollector,
    ComputerControlMetricsCollector,
)

logger = logging.getLogger(__name__)

class DashboardSnapshotService:
    """
    Service for generating and managing dashboard snapshots.
    
    Consolidates all dashboard data sources into a single pre-computed snapshot
    stored in the database for fast retrieval.
    """
    
    def __init__(self, db: Session):
        self.db = db

    def _normalize_windows(self, windows: Optional[Sequence[str]]) -> List[str]:
        """
        Normalize requested dashboard windows.

        Notes:
        - The UI stores time ranges as "1d" | "7d" | "30d" | "90d".
        - We compute only a high-signal subset by default.

        Performance note (June 2026 snapshot perf audit):
          The default used to be ``["1d", "7d", "30d"]``, which meant
          every per-window aggregation in the snapshot ran THREE times
          — for each window we fan out to ~5 service helpers
          (workflow / tool / RAG / storage / email), each running
          ~15 queries internally. That's ~225 queries (3×5×15) just
          from the per-window fan-out, dominating the snapshot's
          160-second wall-clock generation time.

          Most consumers (dashboards, /status, ecosystem pages) read
          the 7d window. We default to 7d only and let callers pass
          ``windows=("1d","7d","30d")`` explicitly when they need a
          full set. Operators who want the old behaviour can set
          ``LABORFORGE_SNAPSHOT_DEFAULT_WINDOWS=1d,7d,30d`` in env.
        """
        import os as _os
        allowed = {"1d", "7d", "30d", "90d"}

        env_default = _os.getenv("LABORFORGE_SNAPSHOT_DEFAULT_WINDOWS")
        if env_default:
            env_windows = [w.strip() for w in env_default.split(",") if w.strip() in allowed]
            if env_windows:
                default = env_windows
            else:
                default = ["7d"]
        else:
            default = ["7d"]

        if not windows:
            return default
        normalized: List[str] = []
        for w in windows:
            ww = (str(w) or "").strip()
            if ww in allowed and ww not in normalized:
                normalized.append(ww)
        return normalized or default

    def _cutoff_for_window(self, time_range: str) -> datetime:
        mapping = {
            "1d": timedelta(days=1),
            "7d": timedelta(days=7),
            "30d": timedelta(days=30),
            "90d": timedelta(days=90),
        }
        delta = mapping.get(time_range, timedelta(days=7))
        return datetime.now(timezone.utc) - delta

    def _safe_count(self, label: str, fn) -> int:
        try:
            return int(fn() or 0)
        except Exception as e:
            logger.warning("Dashboard snapshot: %s unavailable (%s)", label, str(e)[:100])
            # Rollback to clear any failed transaction state
            try:
                self.db.rollback()
            except Exception:
                pass
            return 0

    def _safe_call(self, label: str, fn):
        """Run a query callable and return its raw result; return None on error.

        Sibling to ``_safe_count`` for queries that don't reduce to a single
        int — e.g. ``.one()`` row-tuples, ``dict(GROUP BY)``, list aggregates.
        Callers must tolerate ``None`` (typical pattern: ``if result: ...``).
        """
        try:
            return fn()
        except Exception as e:
            logger.warning("Dashboard snapshot: %s unavailable (%s)", label, str(e)[:100])
            try:
                self.db.rollback()
            except Exception:
                pass
            return None

    def _build_counts(
        self,
        *,
        scope: str,
        ecosystem_id: Optional[int],
    ) -> Dict[str, Any]:
        """
        All-time inventory counts.

        Rule: counts are NOT time-range scoped.
        """
        from sqlalchemy import func
        from modules.models import (
            UserEcosystemMembership,
            EcosystemDocument,
            EcosystemVectorCollection,
            EcosystemDocumentChunk,
            Content,
            FileRecord,
            InternalIssue,
            InternalIssueComment,
            InternalProject,
            ProjectProvider,
            SocialPost,
        )

        counts: Dict[str, Any] = {
            "scope": scope,
            "ecosystem_id": ecosystem_id,
        }

        # Organization metrics (platform scope). The public status endpoint reads
        # org_* keys from the snapshot; without this block the entire organization
        # module silently reads 0 even though roles/installs/assignments exist.
        # The live _get_stats_org_metrics path was correct, but the snapshot
        # builder never populated these keys. Mirrors get_platform_org_metrics();
        # ecosystem-scoped org metrics are a follow-up.
        if scope == "platform":
            from modules.services.org_structure_service import OrgStructureService
            org_metrics = self._safe_call(
                "org_metrics",
                lambda: OrgStructureService(self.db).get_platform_org_metrics(),
            )
            if org_metrics:
                for _ok, _ov in org_metrics.items():
                    if isinstance(_ov, bool):
                        continue
                    if isinstance(_ov, (int, float)):
                        counts[_ok] = _ov

        # Social rooms (all-time): prefer the explicit column, but also honor older
        # metadata-only rows created before `is_social_room` was populated consistently.
        def _count_social_rooms() -> int:
            q = self.db.query(Conversation)
            if scope == "ecosystem":
                q = q.filter(Conversation.ecosystem_id == ecosystem_id)
            try:
                q2 = q.filter(
                    (Conversation.is_social_room == True)  # noqa: E712
                    | (
                        Conversation.conversation_metadata.isnot(None)
                        & (Conversation.conversation_metadata["room"]["is_social"].astext == "true")
                    )
                )
                return int(q2.count())
            except Exception:
                convs = q.limit(5000).all()
                count = 0
                for c in convs:
                    if bool(getattr(c, "is_social_room", False)):
                        count += 1
                        continue
                    meta = c.conversation_metadata if isinstance(c.conversation_metadata, dict) else {}
                    room = meta.get("room") if isinstance(meta, dict) else None
                    if isinstance(room, dict) and bool(room.get("is_social")):
                        count += 1
                return count

        counts["social_rooms_total"] = self._safe_count(f"{scope}_social_rooms_total", _count_social_rooms)

        # Social content counts (all-time)
        # - Posts = top-level posts (no parent)
        # - Comments = threaded replies (parent_post_id is set)
        # - Reactions = polymorphic Reaction rows. Reaction is the canonical
        #   table that "replaces the post-specific SocialReaction" (see the
        #   model docstring); SocialReaction is now written only by the
        #   runtime importer, so counting it reported 0 while real reactions —
        #   and this block's own reactionsByType/uniqueReactors, which already
        #   read Reaction — were non-zero. Count the same source they do.
        if scope == "platform":
            counts["social_posts_total"] = self._safe_count(
                "social_posts_total",
                lambda: self.db.query(SocialPost).filter(SocialPost.parent_post_id.is_(None)).count(),
            )
            counts["social_comments_total"] = self._safe_count(
                "social_comments_total",
                lambda: self.db.query(SocialPost).filter(SocialPost.parent_post_id.isnot(None)).count(),
            )
            counts["social_reactions_total"] = self._safe_count(
                "social_reactions_total",
                lambda: self.db.query(Reaction).count(),
            )
        else:
            counts["social_posts_total"] = self._safe_count(
                "ecosystem_social_posts_total",
                lambda: self.db.query(SocialPost)
                .filter(SocialPost.ecosystem_id == ecosystem_id, SocialPost.parent_post_id.is_(None))
                .count(),
            )
            counts["social_comments_total"] = self._safe_count(
                "ecosystem_social_comments_total",
                lambda: self.db.query(SocialPost)
                .filter(SocialPost.ecosystem_id == ecosystem_id, SocialPost.parent_post_id.isnot(None))
                .count(),
            )
            counts["social_reactions_total"] = self._safe_count(
                "ecosystem_social_reactions_total",
                # Reaction.subject_ecosystem_id (NOT NULL, indexed) scopes to
                # reactions on this ecosystem's entities — precise, unlike the
                # platform-wide punt used for unique_reactors below.
                lambda: self.db.query(Reaction)
                .filter(Reaction.subject_ecosystem_id == ecosystem_id)
                .count(),
            )

        if scope == "platform":
            counts["ecosystems_total"] = self._safe_count("ecosystems_total", lambda: self.db.query(Ecosystem).count())
            counts["ecosystems_active"] = self._safe_count(
                "ecosystems_active",
                lambda: self.db.query(Ecosystem).filter(Ecosystem.is_active == True).count(),  # noqa: E712
            )
            counts["users_total"] = self._safe_count("users_total", lambda: self.db.query(User).count())
            counts["agents_total"] = self._safe_count("agents_total", lambda: self.db.query(Agent).count())
            counts["conversations_total"] = self._safe_count("conversations_total", lambda: self.db.query(Conversation).count())

            # Messages: count REAL messages (real_message_filter) — the single
            # source of truth that excludes platform debris (failure-intercept
            # markers, empty content), matching the listener-maintained
            # Conversation.message_count. Plain count(Message) over-reports by
            # the debris rows.
            counts["messages_total"] = self._safe_count(
                "messages_total_real",
                lambda: self.db.query(Message).filter(real_message_filter()).count(),
            )

            counts["tasks_total"] = self._safe_count("tasks_total", lambda: self.db.query(Task).count())

            # Job metrics
            counts["job_installs_total"] = self._safe_count("job_installs_total", lambda: self.db.query(JobInstall).count())
            counts["job_assignments_total"] = self._safe_count("job_assignments_total", lambda: self.db.query(AgentJobAssignment).count())
            counts["blocked_job_installs"] = self._safe_count(
                "blocked_job_installs",
                lambda: self.db.query(JobInstall).filter(JobInstall.status == "blocked").count()
            )
            # Agents with at least one job
            agents_with_jobs_subq = self.db.query(AgentJobAssignment.agent_id).distinct().subquery()
            counts["agents_with_jobs"] = self._safe_count(
                "agents_with_jobs",
                lambda: self.db.query(func.count(agents_with_jobs_subq.c.agent_id)).scalar() or 0
            )
            active_agents = self._safe_count("active_agents", lambda: self.db.query(Agent).filter(Agent.enabled == True).count())
            counts["agents_without_jobs"] = max(0, active_agents - counts["agents_with_jobs"])

            # Agent breakdown (enabled/disabled)
            counts["agents_enabled"] = active_agents
            counts["agents_disabled"] = max(0, counts["agents_total"] - active_agents)

            # User breakdown (active/superuser)
            counts["users_active"] = self._safe_count(
                "users_active",
                lambda: self.db.query(User).filter(User.is_active == True).count()  # noqa: E712
            )
            counts["users_superuser"] = self._safe_count(
                "users_superuser",
                lambda: self.db.query(User).filter(User.is_superuser == True).count()  # noqa: E712
            )

            # Task status breakdown
            for status in ["scheduled", "running", "completed", "failed", "pending", "cancelled", "paused"]:
                counts[f"tasks_{status}"] = self._safe_count(
                    f"tasks_{status}",
                    lambda s=status: self.db.query(Task).filter(Task.status == s).count()
                )

            # Workflow metrics
            counts["workflows_total"] = self._safe_count(
                "workflows_total",
                lambda: self.db.query(LangGraphWorkflow).count()
            )
            counts["workflows_active"] = self._safe_count(
                "workflows_active",
                lambda: self.db.query(LangGraphWorkflow).filter(LangGraphWorkflow.is_active == True).count()  # noqa: E712
            )
            # Workflow template metrics (Phase 9)
            counts["workflows_templates"] = self._safe_count(
                "workflows_templates",
                lambda: self.db.query(LangGraphWorkflow).filter(
                    LangGraphWorkflow.is_template == True,  # noqa: E712
                    LangGraphWorkflow.is_active == True  # noqa: E712
                ).count()
            )
            counts["workflows_shared"] = self._safe_count(
                "workflows_shared",
                lambda: self.db.query(LangGraphWorkflow).filter(
                    LangGraphWorkflow.is_public == True,  # noqa: E712
                    LangGraphWorkflow.is_active == True  # noqa: E712
                ).count()
            )

            # Project metrics
            counts["projects_total"] = self._safe_count(
                "projects_total",
                lambda: self.db.query(InternalProject).filter(InternalProject.is_archived == False).count(),  # noqa: E712
            )
            counts["issues_total"] = self._safe_count(
                "issues_total",
                lambda: self.db.query(InternalIssue).count(),
            )
            counts["issue_comments_total"] = self._safe_count(
                "issue_comments_total",
                lambda: self.db.query(InternalIssueComment).count(),
            )
            counts["project_providers_total"] = self._safe_count(
                "project_providers_total",
                lambda: self.db.query(ProjectProvider).filter(ProjectProvider.is_active == True).count(),  # noqa: E712
            )

            # MCP Server metrics
            counts["mcp_servers_total"] = self._safe_count(
                "mcp_servers_total",
                lambda: self.db.query(MCPServerDefinition).count()
            )
            counts["mcp_instances_total"] = self._safe_count(
                "mcp_instances_total",
                lambda: self.db.query(MCPServerInstance).count()
            )
            counts["mcp_instances_healthy"] = self._safe_count(
                "mcp_instances_healthy",
                lambda: self.db.query(MCPServerInstance).filter(
                    MCPServerInstance.status.in_(["active", "running", "healthy", "external"])
                ).count()
            )

            # Memory metrics (use AgentMemory - the actual memory store)
            counts["memories_total"] = self._safe_count(
                "memories_total",
                lambda: self.db.query(AgentMemory).count()
            )

            # Memory extraction queue metrics
            counts["memory_extractions_pending"] = self._safe_count(
                "memory_extractions_pending",
                lambda: self.db.query(MemoryExtractionTracking).filter(
                    MemoryExtractionTracking.extraction_status == "pending"
                ).count()
            )
            counts["memory_extractions_completed"] = self._safe_count(
                "memory_extractions_completed",
                lambda: self.db.query(MemoryExtractionTracking).filter(
                    MemoryExtractionTracking.extraction_status == "completed"
                ).count()
            )

            # Ontology metrics
            counts["ontology_entities_total"] = self._safe_count(
                "ontology_entities_total",
                lambda: self.db.query(OntologyEntity).count()
            )
            counts["ontology_relationships_total"] = self._safe_count(
                "ontology_relationships_total",
                lambda: self.db.query(OntologyRelationship).count()
            )
            # Active ontology versions. The status endpoint reads "ontology_versions"
            # as activeVersions; without this key it defaulted to 0 even though
            # every ecosystem has an active version (the live path computed it
            # correctly, the snapshot builder just never wrote it).
            from modules.models import OntologyVersion
            counts["ontology_versions"] = self._safe_count(
                "ontology_versions",
                lambda: self.db.query(OntologyVersion).filter(
                    OntologyVersion.is_active == True
                ).count()
            )

            # Conversation summaries
            counts["summaries_total"] = self._safe_count(
                "summaries_total",
                lambda: self.db.query(Summary).count()
            )

            # Summary publication status. completed = publicly listable (the
            # /discover content gate requires status NOT IN ('draft','archived'));
            # draft = generated-but-not-yet-published. Surfacing the split makes
            # an un-published corpus (e.g. a freshly-seeded blog mid-summarize)
            # visible instead of hiding behind a single summaries_total.
            _summary_statuses = self._safe_call(
                "summaries_by_status",
                lambda: dict(
                    self.db.query(Summary.status, func.count(Summary.id))
                    .group_by(Summary.status)
                    .all()
                )
            ) or {}
            counts["summaries_by_status"] = {
                str(k): int(v) for k, v in _summary_statuses.items() if k and v
            }
            counts["summaries_completed"] = int(counts["summaries_by_status"].get("completed", 0))
            counts["summaries_draft"] = int(counts["summaries_by_status"].get("draft", 0))

            # Tools - unique count (avoid inflated duplicate count across ecosystems)
            counts["tools_unique_total"] = self._safe_count(
                "tools_unique_total",
                lambda: self.db.query(func.count(func.distinct(MCPDiscoveredTool.tool_name))).scalar() or 0
            )
            counts["tools_registered_total"] = self._safe_count(
                "tools_registered_total",
                lambda: self.db.query(MCPDiscoveredTool).count()
            )

            # Active sessions
            counts["sessions_active"] = self._safe_count(
                "sessions_active",
                lambda: self.db.query(UserSession).filter(UserSession.is_active == True).count()  # noqa: E712
            )

            # Content documents (upload-side truth)
            counts["content_uploads_total"] = self._safe_count("content_uploads_total", lambda: self.db.query(Content).count())
            counts["content_eligible_total"] = self._safe_count(
                "content_eligible_total",
                lambda: self.db.query(Content).filter(Content.vector_processing_status != "not_eligible").count(),
            )
            # Content processing breakdown
            counts["content_completed"] = self._safe_count(
                "content_completed",
                lambda: self.db.query(Content).filter(Content.vector_processing_status == "completed").count()
            )
            counts["content_processing"] = self._safe_count(
                "content_processing",
                lambda: self.db.query(Content).filter(Content.vector_processing_status == "processing").count()
            )
            counts["content_failed"] = self._safe_count(
                "content_failed",
                lambda: self.db.query(Content).filter(Content.vector_processing_status == "failed").count()
            )
            counts["content_not_started"] = self._safe_count(
                "content_not_started",
                lambda: self.db.query(Content).filter(Content.vector_processing_status == "not_started").count()
            )

            # Storage (managed bytes, not host disk usage)
            counts["files_total"] = self._safe_count("files_total", lambda: self.db.query(FileRecord).count())
            counts["managed_storage_bytes_total"] = self._safe_count(
                "managed_storage_bytes_total",
                lambda: self.db.query(func.sum(FileRecord.size_bytes)).scalar() or 0,
            )

            # Vector-side
            counts["vector_documents_total"] = self._safe_count("vector_documents_total", lambda: self.db.query(EcosystemDocument).count())
            counts["vector_collections_total"] = self._safe_count("vector_collections_total", lambda: self.db.query(EcosystemVectorCollection).count())
            counts["vector_chunks_total"] = self._safe_count("vector_chunks_total", lambda: self.db.query(EcosystemDocumentChunk).count())
            # Vector token counts and storage
            counts["vector_tokens_total"] = self._safe_count(
                "vector_tokens_total",
                lambda: self.db.query(func.sum(EcosystemDocument.total_tokens)).scalar() or 0
            )
            counts["vector_storage_bytes_total"] = self._safe_count(
                "vector_storage_bytes_total",
                lambda: self.db.query(func.sum(EcosystemVectorCollection.storage_size_bytes)).scalar() or 0
            )
        else:
            # ecosystem scoped
            counts["users_total"] = self._safe_count(
                "ecosystem_users_total",
                lambda: self.db.query(UserEcosystemMembership).filter(UserEcosystemMembership.ecosystem_id == ecosystem_id).count(),
            )
            counts["agents_total"] = self._safe_count("ecosystem_agents_total", lambda: self.db.query(Agent).filter(Agent.ecosystem_id == ecosystem_id).count())
            counts["conversations_total"] = self._safe_count(
                "ecosystem_conversations_total",
                lambda: self.db.query(Conversation).filter(Conversation.ecosystem_id == ecosystem_id).count(),
            )

            # Count REAL messages (real_message_filter) — debris-excluded,
            # matching the listener-maintained Conversation.message_count.
            counts["messages_total"] = self._safe_count(
                "ecosystem_messages_total_real",
                lambda: self.db.query(Message).join(Conversation).filter(
                    Conversation.ecosystem_id == ecosystem_id,
                    real_message_filter(),
                ).count(),
            )

            counts["tasks_total"] = self._safe_count("ecosystem_tasks_total", lambda: self.db.query(Task).filter(Task.ecosystem_id == ecosystem_id).count())

            # Job metrics (ecosystem-scoped)
            counts["job_installs_total"] = self._safe_count(
                "ecosystem_job_installs_total",
                lambda: self.db.query(JobInstall).filter(JobInstall.ecosystem_id == ecosystem_id).count()
            )
            counts["job_assignments_total"] = self._safe_count(
                "ecosystem_job_assignments_total",
                lambda: self.db.query(AgentJobAssignment).join(Agent).filter(Agent.ecosystem_id == ecosystem_id).count()
            )
            counts["blocked_job_installs"] = self._safe_count(
                "ecosystem_blocked_job_installs",
                lambda: self.db.query(JobInstall).filter(JobInstall.ecosystem_id == ecosystem_id, JobInstall.status == "blocked").count()
            )
            # Agents with jobs in this ecosystem
            agents_with_jobs_subq = self.db.query(AgentJobAssignment.agent_id).join(Agent).filter(Agent.ecosystem_id == ecosystem_id).distinct().subquery()
            counts["agents_with_jobs"] = self._safe_count(
                "ecosystem_agents_with_jobs",
                lambda: self.db.query(func.count(agents_with_jobs_subq.c.agent_id)).scalar() or 0
            )
            active_agents = self._safe_count("ecosystem_active_agents", lambda: self.db.query(Agent).filter(Agent.ecosystem_id == ecosystem_id, Agent.enabled == True).count())
            counts["agents_without_jobs"] = max(0, active_agents - counts["agents_with_jobs"])

            # Agent breakdown (enabled/disabled)
            counts["agents_enabled"] = active_agents
            counts["agents_disabled"] = max(0, counts["agents_total"] - active_agents)

            # Task status breakdown (ecosystem-scoped)
            for status in ["scheduled", "running", "completed", "failed", "pending", "cancelled", "paused"]:
                counts[f"tasks_{status}"] = self._safe_count(
                    f"ecosystem_tasks_{status}",
                    lambda s=status: self.db.query(Task).filter(Task.ecosystem_id == ecosystem_id, Task.status == s).count()
                )

            # Workflow metrics (ecosystem-scoped)
            counts["workflows_total"] = self._safe_count(
                "ecosystem_workflows_total",
                lambda: self.db.query(LangGraphWorkflow).filter(LangGraphWorkflow.ecosystem_id == ecosystem_id).count()
            )
            counts["workflows_active"] = self._safe_count(
                "ecosystem_workflows_active",
                lambda: self.db.query(LangGraphWorkflow).filter(
                    LangGraphWorkflow.ecosystem_id == ecosystem_id,
                    LangGraphWorkflow.is_active == True  # noqa: E712
                ).count()
            )
            # Workflow template metrics (ecosystem-scoped, Phase 9)
            counts["workflows_templates"] = self._safe_count(
                "ecosystem_workflows_templates",
                lambda: self.db.query(LangGraphWorkflow).filter(
                    LangGraphWorkflow.ecosystem_id == ecosystem_id,
                    LangGraphWorkflow.is_template == True,  # noqa: E712
                    LangGraphWorkflow.is_active == True  # noqa: E712
                ).count()
            )
            counts["workflows_shared"] = self._safe_count(
                "ecosystem_workflows_shared",
                lambda: self.db.query(LangGraphWorkflow).filter(
                    LangGraphWorkflow.ecosystem_id == ecosystem_id,
                    LangGraphWorkflow.is_public == True,  # noqa: E712
                    LangGraphWorkflow.is_active == True  # noqa: E712
                ).count()
            )

            counts["projects_total"] = self._safe_count(
                "ecosystem_projects_total",
                lambda: self.db.query(InternalProject).filter(
                    InternalProject.ecosystem_id == ecosystem_id,
                    InternalProject.is_archived == False,  # noqa: E712
                ).count(),
            )
            counts["issues_total"] = self._safe_count(
                "ecosystem_issues_total",
                lambda: (
                    self.db.query(InternalIssue)
                    .join(InternalProject, InternalIssue.project_id == InternalProject.id)
                    .filter(InternalProject.ecosystem_id == ecosystem_id)
                    .count()
                ),
            )
            counts["issue_comments_total"] = self._safe_count(
                "ecosystem_issue_comments_total",
                lambda: (
                    self.db.query(InternalIssueComment)
                    .join(InternalIssue, InternalIssueComment.issue_id == InternalIssue.id)
                    .join(InternalProject, InternalIssue.project_id == InternalProject.id)
                    .filter(InternalProject.ecosystem_id == ecosystem_id)
                    .count()
                ),
            )
            counts["project_providers_total"] = self._safe_count(
                "ecosystem_project_providers_total",
                lambda: self.db.query(ProjectProvider).filter(
                    ProjectProvider.ecosystem_id == ecosystem_id,
                    ProjectProvider.is_active == True,  # noqa: E712
                ).count(),
            )

            # Memory metrics (ecosystem-scoped, use AgentMemory - the actual memory store)
            counts["memories_total"] = self._safe_count(
                "ecosystem_memories_total",
                lambda: self.db.query(AgentMemory).filter(AgentMemory.ecosystem_id == ecosystem_id).count()
            )

            # Memory extraction queue metrics (ecosystem-scoped)
            counts["memory_extractions_pending"] = self._safe_count(
                "ecosystem_memory_extractions_pending",
                lambda: self.db.query(MemoryExtractionTracking).filter(
                    MemoryExtractionTracking.ecosystem_id == ecosystem_id,
                    MemoryExtractionTracking.extraction_status == "pending"
                ).count()
            )
            counts["memory_extractions_completed"] = self._safe_count(
                "ecosystem_memory_extractions_completed",
                lambda: self.db.query(MemoryExtractionTracking).filter(
                    MemoryExtractionTracking.ecosystem_id == ecosystem_id,
                    MemoryExtractionTracking.extraction_status == "completed"
                ).count()
            )

            # Ontology metrics (ecosystem-scoped)
            counts["ontology_entities_total"] = self._safe_count(
                "ecosystem_ontology_entities_total",
                lambda: self.db.query(OntologyEntity).filter(OntologyEntity.ecosystem_id == ecosystem_id).count()
            )
            counts["ontology_relationships_total"] = self._safe_count(
                "ecosystem_ontology_relationships_total",
                lambda: self.db.query(OntologyRelationship).filter(OntologyRelationship.ecosystem_id == ecosystem_id).count()
            )
            from modules.models import OntologyVersion
            counts["ontology_versions"] = self._safe_count(
                "ecosystem_ontology_versions",
                lambda: self.db.query(OntologyVersion).filter(
                    OntologyVersion.is_active == True,
                    OntologyVersion.ecosystem_id == ecosystem_id,
                ).count()
            )

            # Conversation summaries (ecosystem-scoped)
            counts["summaries_total"] = self._safe_count(
                "ecosystem_summaries_total",
                lambda: self.db.query(Summary).filter(Summary.ecosystem_id == ecosystem_id).count()
            )

            # Summary publication status (ecosystem-scoped). completed =
            # publicly listable; draft = generated-but-not-yet-published.
            _summary_statuses = self._safe_call(
                "ecosystem_summaries_by_status",
                lambda: dict(
                    self.db.query(Summary.status, func.count(Summary.id))
                    .filter(Summary.ecosystem_id == ecosystem_id)
                    .group_by(Summary.status)
                    .all()
                )
            ) or {}
            counts["summaries_by_status"] = {
                str(k): int(v) for k, v in _summary_statuses.items() if k and v
            }
            counts["summaries_completed"] = int(counts["summaries_by_status"].get("completed", 0))
            counts["summaries_draft"] = int(counts["summaries_by_status"].get("draft", 0))

            from modules.models import Content as ContentModel, FileRecord as FileRecordModel, EcosystemDocument as EcosystemDocumentModel, EcosystemVectorCollection as EcosystemVectorCollectionModel, EcosystemDocumentChunk as EcosystemDocumentChunkModel

            counts["content_uploads_total"] = self._safe_count("ecosystem_content_uploads_total", lambda: self.db.query(ContentModel).filter(ContentModel.ecosystem_id == ecosystem_id).count())
            counts["content_eligible_total"] = self._safe_count(
                "ecosystem_content_eligible_total",
                lambda: self.db.query(ContentModel).filter(ContentModel.ecosystem_id == ecosystem_id, ContentModel.vector_processing_status != "not_eligible").count(),
            )
            # Content processing breakdown (ecosystem-scoped)
            counts["content_completed"] = self._safe_count(
                "ecosystem_content_completed",
                lambda: self.db.query(ContentModel).filter(ContentModel.ecosystem_id == ecosystem_id, ContentModel.vector_processing_status == "completed").count()
            )
            counts["content_processing"] = self._safe_count(
                "ecosystem_content_processing",
                lambda: self.db.query(ContentModel).filter(ContentModel.ecosystem_id == ecosystem_id, ContentModel.vector_processing_status == "processing").count()
            )
            counts["content_failed"] = self._safe_count(
                "ecosystem_content_failed",
                lambda: self.db.query(ContentModel).filter(ContentModel.ecosystem_id == ecosystem_id, ContentModel.vector_processing_status == "failed").count()
            )
            counts["content_not_started"] = self._safe_count(
                "ecosystem_content_not_started",
                lambda: self.db.query(ContentModel).filter(ContentModel.ecosystem_id == ecosystem_id, ContentModel.vector_processing_status == "not_started").count()
            )

            counts["files_total"] = self._safe_count("ecosystem_files_total", lambda: self.db.query(FileRecordModel).filter(FileRecordModel.ecosystem_id == ecosystem_id).count())
            counts["managed_storage_bytes_total"] = self._safe_count(
                "ecosystem_managed_storage_bytes_total",
                lambda: self.db.query(func.sum(FileRecordModel.size_bytes)).filter(FileRecordModel.ecosystem_id == ecosystem_id).scalar() or 0,
            )

            counts["vector_documents_total"] = self._safe_count("ecosystem_vector_documents_total", lambda: self.db.query(EcosystemDocumentModel).filter(EcosystemDocumentModel.ecosystem_id == ecosystem_id).count())
            counts["vector_collections_total"] = self._safe_count("ecosystem_vector_collections_total", lambda: self.db.query(EcosystemVectorCollectionModel).filter(EcosystemVectorCollectionModel.ecosystem_id == ecosystem_id).count())
            counts["vector_chunks_total"] = self._safe_count(
                "ecosystem_vector_chunks_total",
                lambda: self.db.query(EcosystemDocumentChunkModel).join(EcosystemDocumentModel).filter(EcosystemDocumentModel.ecosystem_id == ecosystem_id).count(),
            )
            # Vector token counts and storage (ecosystem-scoped)
            counts["vector_tokens_total"] = self._safe_count(
                "ecosystem_vector_tokens_total",
                lambda: self.db.query(func.sum(EcosystemDocumentModel.total_tokens)).filter(EcosystemDocumentModel.ecosystem_id == ecosystem_id).scalar() or 0
            )
            counts["vector_storage_bytes_total"] = self._safe_count(
                "ecosystem_vector_storage_bytes_total",
                lambda: self.db.query(func.sum(EcosystemVectorCollectionModel.storage_size_bytes)).filter(EcosystemVectorCollectionModel.ecosystem_id == ecosystem_id).scalar() or 0
            )

        # Skill metrics (both scopes)
        counts.update(self._build_skill_counts(scope=scope, ecosystem_id=ecosystem_id))

        # Security scan metrics (both scopes)
        counts.update(self._build_security_scan_counts(scope=scope, ecosystem_id=ecosystem_id))

        # Content engagement metrics (both scopes)
        counts.update(self._build_engagement_counts(scope=scope, ecosystem_id=ecosystem_id))
        counts.update(self._build_autonomy_quality_counts(scope=scope, ecosystem_id=ecosystem_id))
        # Restore the ~60 keys the May 2026 perf refactor (commit 9c1c841a1)
        # accidentally stopped producing — see _build_lost_public_status_counts
        # docstring. Platform scope only; the helper short-circuits otherwise.
        counts.update(self._build_lost_public_status_counts(scope=scope, ecosystem_id=ecosystem_id))
        if scope == "platform":
            counts.update(self._build_org_structure_counts())

        return counts

    def _build_org_structure_counts(self) -> Dict[str, Any]:
        """Platform org-structure metrics for public /stats and /status readers."""
        try:
            from modules.services.org_structure_service import OrgStructureService

            org = OrgStructureService(self.db).get_platform_org_metrics()
            keys = (
                "org_roles_total",
                "org_roles_platform",
                "org_roles_ecosystem",
                "org_roles_strategic",
                "org_roles_tactical",
                "org_roles_reactive",
                "org_role_installs",
                "org_role_assignments",
                "org_agents_with_roles",
                "org_primary_assignments",
                "org_backup_assignments",
                "org_filled_roles",
                "org_covered_roles",
                "org_understaffed_roles",
                "org_vacant_roles",
                "org_coverage_percent",
                "org_fill_percent",
                "org_active_delegations",
            )
            return {k: org[k] for k in keys if k in org}
        except Exception as e:
            logger.warning("Dashboard snapshot: org structure metrics unavailable: %s", e)
            return {}

    def _build_provider_details(
        self,
        *,
        scope: str,
        ecosystem_id: Optional[int],
    ) -> Dict[str, Any]:
        """
        Public-safe provider family summary for status views.

        This is intentionally snapshot-backed so the public status page can show
        richer provider detail without adding live per-family queries.
        """
        if scope != "platform":
            return {"families": []}

        from sqlalchemy import func
        from modules.models import (
            CalendarProvider,
            CommunicationProvider,
            EmailProvider,
            MCPServerDefinition,
            MCPServerInstance,
            PhoneNumberBinding,
            PhoneProvider,
            ProjectProvider,
            ProviderModel,
        )

        ready_statuses = ("authenticated", "connected", "not_required")

        def _sample_names(model, column_name: str, *filters: Any) -> List[str]:
            column = getattr(model, column_name)
            rows = (
                self.db.query(column)
                .filter(*filters)
                .distinct()
                .order_by(column.asc())
                .limit(6)
                .all()
            )
            return [str(value) for (value,) in rows if value]

        def _count(model, label: str, *filters: Any) -> int:
            return self._safe_count(label, lambda: self.db.query(model).filter(*filters).count())

        families: List[Dict[str, Any]] = [
            {
                "key": "llm",
                "label": "LLM",
                "configured": self._safe_count(
                    "provider_details_llm_configured",
                    lambda: self.db.query(func.count(func.distinct(ProviderModel.provider)))
                    .filter(ProviderModel.is_available == True)  # noqa: E712
                    .scalar()
                    or 0,
                ),
                "extra_label": "Models",
                "extra_value": self._safe_count(
                    "provider_details_llm_models",
                    lambda: self.db.query(ProviderModel)
                    .filter(ProviderModel.is_available == True)  # noqa: E712
                    .count(),
                ),
                "names": _sample_names(ProviderModel, "provider", ProviderModel.is_available == True),  # noqa: E712
            },
            {
                "key": "email",
                "label": "Email",
                "configured": _count(EmailProvider, "provider_details_email_configured", EmailProvider.is_active == True),  # noqa: E712
                "ready": _count(
                    EmailProvider,
                    "provider_details_email_ready",
                    EmailProvider.is_active == True,  # noqa: E712
                    EmailProvider.oauth_status.in_(ready_statuses),
                ),
                "extra_label": "Inbound",
                "extra_value": _count(
                    EmailProvider,
                    "provider_details_email_inbound",
                    EmailProvider.is_active == True,  # noqa: E712
                    EmailProvider.supports_inbound == True,  # noqa: E712
                ),
                "names": _sample_names(EmailProvider, "provider_name", EmailProvider.is_active == True),  # noqa: E712
            },
            {
                "key": "calendar",
                "label": "Calendar",
                "configured": _count(CalendarProvider, "provider_details_calendar_configured", CalendarProvider.is_active == True),  # noqa: E712
                "ready": _count(
                    CalendarProvider,
                    "provider_details_calendar_ready",
                    CalendarProvider.is_active == True,  # noqa: E712
                    CalendarProvider.oauth_status.in_(ready_statuses),
                ),
                "extra_label": "Agent-specific",
                "extra_value": _count(
                    CalendarProvider,
                    "provider_details_calendar_agent_specific",
                    CalendarProvider.is_active == True,  # noqa: E712
                    CalendarProvider.agent_id.isnot(None),
                ),
                "names": _sample_names(CalendarProvider, "provider_name", CalendarProvider.is_active == True),  # noqa: E712
            },
            {
                "key": "project",
                "label": "Project",
                "configured": _count(ProjectProvider, "provider_details_project_configured", ProjectProvider.is_active == True),  # noqa: E712
                "ready": _count(
                    ProjectProvider,
                    "provider_details_project_ready",
                    ProjectProvider.is_active == True,  # noqa: E712
                    ProjectProvider.oauth_status.in_(ready_statuses),
                ),
                "extra_label": "Agent-specific",
                "extra_value": _count(
                    ProjectProvider,
                    "provider_details_project_agent_specific",
                    ProjectProvider.is_active == True,  # noqa: E712
                    ProjectProvider.agent_id.isnot(None),
                ),
                "names": _sample_names(ProjectProvider, "provider_name", ProjectProvider.is_active == True),  # noqa: E712
            },
            {
                "key": "communication",
                "label": "Communication",
                "configured": _count(
                    CommunicationProvider,
                    "provider_details_communication_configured",
                    CommunicationProvider.is_active == True,  # noqa: E712
                ),
                "ready": _count(
                    CommunicationProvider,
                    "provider_details_communication_ready",
                    CommunicationProvider.is_active == True,  # noqa: E712
                    CommunicationProvider.oauth_status.in_(ready_statuses),
                ),
                "extra_label": "Manual ready",
                "extra_value": _count(
                    CommunicationProvider,
                    "provider_details_communication_manual",
                    CommunicationProvider.is_active == True,  # noqa: E712
                    CommunicationProvider.oauth_status == "not_required",
                ),
                "names": _sample_names(
                    CommunicationProvider,
                    "provider_name",
                    CommunicationProvider.is_active == True,  # noqa: E712
                ),
            },
            {
                "key": "phone",
                "label": "Phone",
                "configured": _count(PhoneProvider, "provider_details_phone_configured", PhoneProvider.is_active == True),  # noqa: E712
                "extra_label": "Bindings",
                "extra_value": _count(
                    PhoneNumberBinding,
                    "provider_details_phone_bindings",
                    PhoneNumberBinding.is_active == True,  # noqa: E712
                ),
                "names": _sample_names(PhoneProvider, "provider_name", PhoneProvider.is_active == True),  # noqa: E712
            },
            {
                "key": "mcpOauth",
                "label": "MCP OAuth",
                "configured": self._safe_count(
                    "provider_details_mcp_oauth_configured",
                    lambda: self.db.query(MCPServerInstance)
                    .join(MCPServerDefinition, MCPServerDefinition.id == MCPServerInstance.definition_id)
                    .filter(
                        MCPServerInstance.enabled == True,  # noqa: E712
                        MCPServerDefinition.auth_type == "oauth",
                    )
                    .count(),
                ),
                "ready": self._safe_count(
                    "provider_details_mcp_oauth_ready",
                    lambda: self.db.query(MCPServerInstance)
                    .join(MCPServerDefinition, MCPServerDefinition.id == MCPServerInstance.definition_id)
                    .filter(
                        MCPServerInstance.enabled == True,  # noqa: E712
                        MCPServerDefinition.auth_type == "oauth",
                        MCPServerInstance.oauth_status.in_(ready_statuses),
                    )
                    .count(),
                ),
                "extra_label": "Healthy",
                "extra_value": self._safe_count(
                    "provider_details_mcp_oauth_healthy",
                    lambda: self.db.query(MCPServerInstance)
                    .join(MCPServerDefinition, MCPServerDefinition.id == MCPServerInstance.definition_id)
                    .filter(
                        MCPServerInstance.enabled == True,  # noqa: E712
                        MCPServerDefinition.auth_type == "oauth",
                        MCPServerInstance.status.in_(["active", "running", "healthy", "external"]),
                    )
                    .count(),
                ),
                "names": _sample_names(
                    MCPServerDefinition,
                    "name",
                    MCPServerDefinition.auth_type == "oauth",
                ),
            },
        ]

        return {"families": families, "ecosystem_id": ecosystem_id}

    def _calculate_growth_trends(
        self,
        *,
        scope: str,
        ecosystem_id: Optional[int],
        time_range: str = "7d",
    ) -> Dict[str, Any]:
        """
        Calculate growth trends by comparing current period to previous period.

        For a 7d time range:
        - Current period: last 7 days
        - Previous period: 7-14 days ago
        - Growth = (current - previous) / previous * 100

        Returns:
            Dictionary with growth metrics for key entities
        """
        from sqlalchemy import func

        try:
            now = datetime.now(timezone.utc)
            range_days = {"1d": 1, "7d": 7, "30d": 30, "90d": 90}.get(time_range, 7)

            current_start = now - timedelta(days=range_days)
            previous_start = now - timedelta(days=range_days * 2)
            previous_end = current_start

            def calc_growth(current: int, previous: int) -> Optional[float]:
                """Calculate percentage growth, handle edge cases."""
                if previous == 0:
                    return 100.0 if current > 0 else 0.0
                return round(((current - previous) / previous) * 100, 1)

            growth: Dict[str, Any] = {
                "time_range": time_range,
                "scope": scope,
            }

            # Helper to count entities in a time range
            def count_in_range(model, date_field, start: datetime, end: datetime, ecosystem_filter=None):
                q = self.db.query(func.count(model.id)).filter(
                    date_field >= start,
                    date_field < end
                )
                if ecosystem_filter is not None:
                    q = q.filter(model.ecosystem_id == ecosystem_filter)
                return q.scalar() or 0

            # Calculate growth for key metrics
            if scope == "platform":
                # Users growth
                current_users = count_in_range(User, User.created_at, current_start, now)
                previous_users = count_in_range(User, User.created_at, previous_start, previous_end)
                growth["users_new"] = current_users
                growth["users_growth_pct"] = calc_growth(current_users, previous_users)

                # Conversations growth
                current_convos = count_in_range(Conversation, Conversation.created_at, current_start, now)
                previous_convos = count_in_range(Conversation, Conversation.created_at, previous_start, previous_end)
                growth["conversations_new"] = current_convos
                growth["conversations_growth_pct"] = calc_growth(current_convos, previous_convos)

                # Messages growth
                current_msgs = count_in_range(Message, Message.created_at, current_start, now)
                previous_msgs = count_in_range(Message, Message.created_at, previous_start, previous_end)
                growth["messages_new"] = current_msgs
                growth["messages_growth_pct"] = calc_growth(current_msgs, previous_msgs)

                # Agents growth
                current_agents = count_in_range(Agent, Agent.created_at, current_start, now)
                previous_agents = count_in_range(Agent, Agent.created_at, previous_start, previous_end)
                growth["agents_new"] = current_agents
                growth["agents_growth_pct"] = calc_growth(current_agents, previous_agents)

            else:
                # Ecosystem-scoped growth
                current_convos = count_in_range(Conversation, Conversation.created_at, current_start, now, ecosystem_id)
                previous_convos = count_in_range(Conversation, Conversation.created_at, previous_start, previous_end, ecosystem_id)
                growth["conversations_new"] = current_convos
                growth["conversations_growth_pct"] = calc_growth(current_convos, previous_convos)

                current_msgs = count_in_range(Message, Message.created_at, current_start, now, ecosystem_id)
                previous_msgs = count_in_range(Message, Message.created_at, previous_start, previous_end, ecosystem_id)
                growth["messages_new"] = current_msgs
                growth["messages_growth_pct"] = calc_growth(current_msgs, previous_msgs)

            return growth

        except Exception as e:
            logger.warning(f"Failed to calculate growth trends: {e}")
            return {"error": str(e), "time_range": time_range, "scope": scope}

    def _build_skill_counts(
        self,
        *,
        scope: str,
        ecosystem_id: Optional[int],
    ) -> Dict[str, Any]:
        """
        Skill metrics for dashboard snapshots.

        Tracks skill counts, executions, and usage statistics.
        """
        from sqlalchemy import func
        from datetime import datetime, timezone, timedelta

        counts: Dict[str, Any] = {}

        try:
            if scope == "platform":
                # Total skills
                counts["skills_total"] = self._safe_count(
                    "skills_total",
                    lambda: self.db.query(Skill).count()
                )
                counts["skills_active"] = self._safe_count(
                    "skills_active",
                    lambda: self.db.query(Skill).filter(Skill.is_active == True).count()  # noqa: E712
                )
                counts["skills_system"] = self._safe_count(
                    "skills_system",
                    lambda: self.db.query(Skill).filter(Skill.is_system == True).count()  # noqa: E712
                )

                # Skill executions
                counts["skill_executions_total"] = self._safe_count(
                    "skill_executions_total",
                    lambda: self.db.query(SkillExecution).count()
                )

                # Executions today
                today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
                counts["skill_executions_today"] = self._safe_count(
                    "skill_executions_today",
                    lambda: self.db.query(SkillExecution).filter(
                        SkillExecution.started_at >= today_start
                    ).count()
                )

                # Executions by status
                counts["skill_executions_completed"] = self._safe_count(
                    "skill_executions_completed",
                    lambda: self.db.query(SkillExecution).filter(
                        SkillExecution.status == "completed"
                    ).count()
                )
                counts["skill_executions_failed"] = self._safe_count(
                    "skill_executions_failed",
                    lambda: self.db.query(SkillExecution).filter(
                        SkillExecution.status == "failed"
                    ).count()
                )

                # Token usage (aggregate)
                counts["skill_input_tokens_total"] = self._safe_count(
                    "skill_input_tokens_total",
                    lambda: self.db.query(func.sum(SkillExecution.input_tokens)).scalar() or 0
                )
                counts["skill_output_tokens_total"] = self._safe_count(
                    "skill_output_tokens_total",
                    lambda: self.db.query(func.sum(SkillExecution.output_tokens)).scalar() or 0
                )

                # Cost (aggregate)
                counts["skill_cost_total_usd"] = self._safe_count(
                    "skill_cost_total_usd",
                    lambda: float(self.db.query(func.sum(SkillExecution.total_cost_usd)).scalar() or 0.0)
                )

                # Skills by category
                try:
                    category_counts = self.db.query(
                        Skill.category,
                        func.count(Skill.id)
                    ).group_by(Skill.category).all()
                    counts["skills_by_category"] = {
                        cat or "uncategorized": cnt for cat, cnt in category_counts
                    }
                except Exception:
                    counts["skills_by_category"] = {}

            else:
                # Ecosystem scoped
                counts["skills_total"] = self._safe_count(
                    f"ecosystem_skills_total",
                    lambda: self.db.query(Skill).filter(Skill.ecosystem_id == ecosystem_id).count()
                )
                counts["skills_active"] = self._safe_count(
                    f"ecosystem_skills_active",
                    lambda: self.db.query(Skill).filter(
                        Skill.ecosystem_id == ecosystem_id,
                        Skill.is_active == True  # noqa: E712
                    ).count()
                )

                # Include system skills accessible to this ecosystem
                counts["skills_system_accessible"] = self._safe_count(
                    f"ecosystem_skills_system_accessible",
                    lambda: self.db.query(Skill).filter(
                        Skill.visibility == "system",
                        Skill.is_active == True  # noqa: E712
                    ).count()
                )

                # Skill executions (ecosystem-scoped)
                counts["skill_executions_total"] = self._safe_count(
                    f"ecosystem_skill_executions_total",
                    lambda: self.db.query(SkillExecution).filter(
                        SkillExecution.ecosystem_id == ecosystem_id
                    ).count()
                )

                # Executions today (ecosystem-scoped)
                today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
                counts["skill_executions_today"] = self._safe_count(
                    f"ecosystem_skill_executions_today",
                    lambda: self.db.query(SkillExecution).filter(
                        SkillExecution.ecosystem_id == ecosystem_id,
                        SkillExecution.started_at >= today_start
                    ).count()
                )

                # Executions by status (ecosystem-scoped)
                counts["skill_executions_completed"] = self._safe_count(
                    f"ecosystem_skill_executions_completed",
                    lambda: self.db.query(SkillExecution).filter(
                        SkillExecution.ecosystem_id == ecosystem_id,
                        SkillExecution.status == "completed"
                    ).count()
                )
                counts["skill_executions_failed"] = self._safe_count(
                    f"ecosystem_skill_executions_failed",
                    lambda: self.db.query(SkillExecution).filter(
                        SkillExecution.ecosystem_id == ecosystem_id,
                        SkillExecution.status == "failed"
                    ).count()
                )

                # Token usage (ecosystem aggregate)
                counts["skill_input_tokens_total"] = self._safe_count(
                    f"ecosystem_skill_input_tokens_total",
                    lambda: self.db.query(func.sum(SkillExecution.input_tokens)).filter(
                        SkillExecution.ecosystem_id == ecosystem_id
                    ).scalar() or 0
                )
                counts["skill_output_tokens_total"] = self._safe_count(
                    f"ecosystem_skill_output_tokens_total",
                    lambda: self.db.query(func.sum(SkillExecution.output_tokens)).filter(
                        SkillExecution.ecosystem_id == ecosystem_id
                    ).scalar() or 0
                )

                # Cost (ecosystem aggregate)
                counts["skill_cost_total_usd"] = self._safe_count(
                    f"ecosystem_skill_cost_total_usd",
                    lambda: float(self.db.query(func.sum(SkillExecution.total_cost_usd)).filter(
                        SkillExecution.ecosystem_id == ecosystem_id
                    ).scalar() or 0.0)
                )

        except Exception as e:
            logger.warning(f"Skill metrics unavailable: {e}")
            # Return partial counts if available
            pass

        return counts

    def _build_security_scan_counts(
        self,
        *,
        scope: str,
        ecosystem_id: Optional[int],
    ) -> Dict[str, Any]:
        """
        Security scan metrics from the Cisco AI Defense Skill Scanner.

        Tracks scan counts, findings, and scanner availability.
        """
        try:
            from modules.models import SkillScanResult
        except ImportError:
            # Model not yet migrated
            return {}

        counts: Dict[str, Any] = {}

        try:
            # Check scanner availability
            try:
                from modules.security.skill_scanner import get_scanner_service
                scanner = get_scanner_service()
                counts["security_scanner_available"] = scanner.is_available
                counts["security_scanner_version"] = scanner.version or "not_installed"
            except Exception:
                counts["security_scanner_available"] = False
                counts["security_scanner_version"] = "unavailable"

            # Base query
            if scope == "platform":
                base_q = self.db.query(SkillScanResult)
            else:
                base_q = self.db.query(SkillScanResult).filter(SkillScanResult.ecosystem_id == ecosystem_id)

            # Total scans
            counts["security_scans_total"] = self._safe_count(
                f"{scope}_security_scans_total",
                lambda: base_q.count()
            )

            # Safe vs unsafe scans
            counts["security_scans_safe"] = self._safe_count(
                f"{scope}_security_scans_safe",
                lambda: base_q.filter(SkillScanResult.is_safe == True).count()  # noqa: E712
            )
            counts["security_scans_unsafe"] = self._safe_count(
                f"{scope}_security_scans_unsafe",
                lambda: base_q.filter(SkillScanResult.is_safe == False).count()  # noqa: E712
            )

            # Finding severity counts (sum of all findings across scans)
            from sqlalchemy import func
            counts["security_findings_critical"] = self._safe_count(
                f"{scope}_security_findings_critical",
                lambda: base_q.with_entities(func.sum(SkillScanResult.critical_count)).scalar() or 0
            )
            counts["security_findings_high"] = self._safe_count(
                f"{scope}_security_findings_high",
                lambda: base_q.with_entities(func.sum(SkillScanResult.high_count)).scalar() or 0
            )
            counts["security_findings_total"] = self._safe_count(
                f"{scope}_security_findings_total",
                lambda: base_q.with_entities(func.sum(SkillScanResult.finding_count)).scalar() or 0
            )

            # Scans by target type
            for target_type in ["tool_schema", "install_command", "runtime_args", "server_config"]:
                counts[f"security_scans_{target_type}"] = self._safe_count(
                    f"{scope}_security_scans_{target_type}",
                    lambda tt=target_type: base_q.filter(SkillScanResult.target_type == tt).count()
                )

        except Exception as e:
            logger.debug(f"Security scan metrics unavailable: {e}")
            # Return partial counts if available
            pass

        return counts

    def _build_engagement_counts(
        self,
        *,
        scope: str,
        ecosystem_id: Optional[int],
    ) -> Dict[str, Any]:
        """
        Content engagement metrics for dashboard snapshots.

        Tracks comments, reactions, trending content, and engagement rates.
        Uses the EngagementAnalyticsService for consistent calculations.
        """
        from sqlalchemy import func

        counts: Dict[str, Any] = {}

        try:
            # Import engagement analytics service
            from modules.services.engagement_analytics_service import (
                EngagementAnalyticsService,
                get_platform_engagement_metrics,
            )

            # Get aggregated metrics from the service
            eco_id = ecosystem_id if scope == "ecosystem" else None
            metrics = get_platform_engagement_metrics(self.db, ecosystem_id=eco_id)

            # Map to snapshot counts
            counts["content_comments_total"] = metrics.content_comments
            counts["content_reactions_total"] = metrics.content_reactions
            counts["engagement_events_total"] = metrics.engagement_events
            counts["active_discussions"] = metrics.active_discussions
            counts["trending_content"] = metrics.trending_content
            counts["agent_mentions_total"] = metrics.agent_mentions
            counts["engagement_rate"] = metrics.engagement_rate

            # Store breakdown data as JSON-compatible dict
            counts["comments_by_subject_type"] = metrics.comments_by_subject_type
            counts["reactions_by_type"] = metrics.reactions_by_type
            counts["top_engaged_content"] = metrics.top_engaged_content

            # Additional raw counts for compatibility
            if scope == "platform":
                # Total comments across all subject types
                counts["polymorphic_comments_total"] = self._safe_count(
                    "polymorphic_comments_total",
                    lambda: self.db.query(Comment).filter(Comment.status == "published").count()
                )
                # Total reactions on all entity types
                counts["polymorphic_reactions_total"] = self._safe_count(
                    "polymorphic_reactions_total",
                    lambda: self.db.query(Reaction).count()
                )
                # Engagement events (all-time)
                counts["engagement_events_all_time"] = self._safe_count(
                    "engagement_events_all_time",
                    lambda: self.db.query(EngagementEvent).count()
                )
            else:
                # Ecosystem-scoped counts
                counts["polymorphic_comments_total"] = self._safe_count(
                    f"ecosystem_{ecosystem_id}_polymorphic_comments_total",
                    lambda: self.db.query(Comment).filter(
                        Comment.subject_ecosystem_id == ecosystem_id,
                        Comment.status == "published"
                    ).count()
                )
                counts["engagement_events_all_time"] = self._safe_count(
                    f"ecosystem_{ecosystem_id}_engagement_events_all_time",
                    lambda: self.db.query(EngagementEvent).filter(
                        EngagementEvent.subject_ecosystem_id == ecosystem_id
                    ).count()
                )

        except Exception as e:
            logger.warning(f"Engagement metrics unavailable: {e}")
            # Return empty counts on error
            counts["content_comments_total"] = 0
            counts["content_reactions_total"] = 0
            counts["engagement_events_total"] = 0
            counts["active_discussions"] = 0
            counts["trending_content"] = 0
            counts["agent_mentions_total"] = 0
            counts["engagement_rate"] = 0.0

        return counts

    def _build_autonomy_quality_counts(
        self,
        *,
        scope: str,
        ecosystem_id: Optional[int],
    ) -> Dict[str, Any]:
        """Counts for verified usefulness vs. slop in governed autonomous work."""
        counts: Dict[str, Any] = {
            "autonomy_runs_total": 0,
            "autonomy_verified_outcomes_total": 0,
            "autonomy_journal_only_total": 0,
            "autonomy_nonproductive_total": 0,
            "autonomy_deferred_total": 0,
            "redundant_post_blocks_total": 0,
            "artifact_creation_attempts_total": 0,
            "artifact_creation_verified_total": 0,
            "artifact_creation_success_rate": 0.0,
            "project_action_attempts_total": 0,
            "project_action_verified_total": 0,
            "project_action_success_rate": 0.0,
            "empty_degraded_content_ratio": 0.0,
            "agent_slop_ratio": 0.0,
        }

        try:
            query = self.db.query(Task).filter(
                Task.task_type.in_(["agent_autonomy_moment", "agent_social_response", "job_scheduled_work"])
            )
            if scope == "ecosystem":
                query = query.filter(Task.ecosystem_id == ecosystem_id)
            governed_tasks = query.all()

            artifact_success = {"content_records_created", "document_drafts_created"}
            project_success = {"issues_created", "issue_comments_created"}

            for task in governed_tasks:
                tool_results = task.tool_results if isinstance(task.tool_results, dict) else {}
                quality_gate = tool_results.get("quality_gate") if isinstance(tool_results.get("quality_gate"), dict) else {}
                outcome = tool_results.get("outcome_verification") if isinstance(tool_results.get("outcome_verification"), dict) else {}

                if task.task_type == "agent_autonomy_moment":
                    counts["autonomy_runs_total"] += 1

                if quality_gate.get("gate_status") == "journal_only":
                    counts["autonomy_journal_only_total"] += 1
                if task.status == "scheduled" and "deferred" in str(task.result or "").lower():
                    counts["autonomy_deferred_total"] += 1

                value_reason = str(quality_gate.get("value_reason") or "").strip().lower()
                if ("recent_runs_not_producing_outcomes" in value_reason or "below_threshold" in value_reason) and not quality_gate.get("allow_public_post", False):
                    counts["redundant_post_blocks_total"] += 1

                if quality_gate.get("allow_artifact_creation"):
                    counts["artifact_creation_attempts_total"] += 1
                if quality_gate.get("allow_project_action"):
                    counts["project_action_attempts_total"] += 1

                productive_status = str(outcome.get("productive_status") or "").strip().lower()
                outcome_type = str(outcome.get("outcome_type") or "").strip()
                if outcome.get("verified"):
                    counts["autonomy_verified_outcomes_total"] += 1
                    if outcome_type in artifact_success:
                        counts["artifact_creation_verified_total"] += 1
                    if outcome_type in project_success:
                        counts["project_action_verified_total"] += 1
                elif productive_status == "nonproductive":
                    counts["autonomy_nonproductive_total"] += 1

            total_runs = max(1, counts["autonomy_runs_total"])
            slop_events = (
                counts["autonomy_journal_only_total"]
                + counts["autonomy_nonproductive_total"]
                + counts["redundant_post_blocks_total"]
            )
            counts["agent_slop_ratio"] = round(slop_events / total_runs, 3)
            counts["empty_degraded_content_ratio"] = round(
                counts["autonomy_nonproductive_total"] / total_runs,
                3,
            )
            counts["artifact_creation_success_rate"] = round(
                counts["artifact_creation_verified_total"] / max(1, counts["artifact_creation_attempts_total"]),
                3,
            )
            counts["project_action_success_rate"] = round(
                counts["project_action_verified_total"] / max(1, counts["project_action_attempts_total"]),
                3,
            )
        except Exception as e:
            logger.warning("Dashboard snapshot: autonomy quality counts unavailable (%s)", str(e)[:100])

        return counts

    def _build_lost_public_status_counts(
        self,
        *,
        scope: str,
        ecosystem_id: Optional[int],
    ) -> Dict[str, Any]:
        """Restore the ``counts`` keys the public /status reader expects.

        Background — June 2026 status-page audit
        ----------------------------------------
        The May 2026 perf refactor (commit ``9c1c841a1``,
        "perf(public): faster status from snapshots and lighter checks")
        moved ``/api/public/status`` from live SQL aggregation to
        reading a precomputed ``dashboard_snapshot.counts`` dict.  It
        ported the EASY keys (entity totals) but never ported the
        time-windowed / breakdown aggregations into the snapshot
        generator.  The reader at
        ``modules/api/public/status.py::_build_public_platform_stats_from_snapshot``
        still asks for ``messages_from_users``,
        ``conversations_last_24h``, ``tool_calls_successful``,
        ``workflow_runs``, ``models_total``, etc. — the snapshot just
        never set them, so every consumer saw ``0``.

        This helper restores the contract for BOTH platform and per-
        ecosystem snapshots.  The platform reader at
        ``modules/api/public/status.py::_build_public_platform_stats_from_snapshot``
        pulls platform snapshots; the per-ecosystem dashboard at
        ``modules/api/dashboard.py`` reads the raw counts from the
        ecosystem snapshot for /ecosystem/<slug>/dashboard.  Both
        surfaces showed 0 on the breakdown fields before this
        restoration.

        Tests under ``tests/unit/services/test_dashboard_snapshot_public_status_contract.py``
        pin the contract by diffing the reader's expected keys against
        what the generator produces.  If a future reader change adds
        new keys, that test catches the drift.
        """
        counts: Dict[str, Any] = {}

        from sqlalchemy import func, case
        from modules.models import (
            Content as _Content,  # not strictly needed here, kept for symmetry
            FileRecord,
            InternalIssue,
            InternalProject,
            MCPToolCallLog,
            ProjectProvider,
            ProviderModel,
            SocialRoom,
            SkillScanResult,
            WorkflowExecution,
        )

        now = datetime.now(timezone.utc)
        day_ago = now - timedelta(hours=24)
        week_ago = now - timedelta(days=7)

        # Scope helpers — apply ``ecosystem_id == ecosystem_id`` to every
        # query when we're in ecosystem mode; no-op for platform.  Some
        # models don't have a direct ``ecosystem_id`` column and need a
        # join (Message -> Conversation, InternalIssue -> InternalProject)
        # — those queries handle scope inline.
        is_eco = scope == "ecosystem" and ecosystem_id is not None

        def scoped(q, eco_col):
            """Filter ``q`` by ``eco_col == ecosystem_id`` in ecosystem mode."""
            if is_eco:
                return q.filter(eco_col == ecosystem_id)
            return q

        # -------------------------------------------------------------------
        # ENGAGEMENT — message role + time-window + token totals
        # -------------------------------------------------------------------
        # Message has no ecosystem_id of its own; in ecosystem mode we
        # filter via the Conversation join.
        def _msg_breakdown_query():
            q = self.db.query(
                func.count(case((Message.sender == "user", 1))).label("from_users"),
                func.count(case((Message.sender == "agent", 1))).label("from_agents"),
                func.count(case((Message.sender == "system", 1))).label("from_system"),
                func.count(case((Message.created_at >= day_ago, 1))).label("last_24h"),
                func.count(case((Message.created_at >= week_ago, 1))).label("last_7d"),
                func.avg(Message.response_time_ms).label("avg_response_ms"),
                func.sum(Message.tokens_used).label("tokens"),
            )
            if is_eco:
                q = q.select_from(Message).join(Conversation).filter(
                    Conversation.ecosystem_id == ecosystem_id
                )
            return q.one()

        msg_breakdown = self._safe_call("engagement_message_breakdown", _msg_breakdown_query)
        if msg_breakdown:
            counts["messages_from_users"] = int(msg_breakdown.from_users or 0)
            counts["messages_from_agents"] = int(msg_breakdown.from_agents or 0)
            counts["messages_from_system"] = int(msg_breakdown.from_system or 0)
            counts["messages_last_24h"] = int(msg_breakdown.last_24h or 0)
            counts["messages_last_7d"] = int(msg_breakdown.last_7d or 0)
            counts["avg_response_time_ms"] = round(float(msg_breakdown.avg_response_ms or 0.0), 1)
            counts["total_tokens"] = int(msg_breakdown.tokens or 0)

        conv_breakdown = self._safe_call(
            "engagement_conversation_breakdown",
            lambda: scoped(self.db.query(
                func.count(case((Conversation.status == "active", 1))).label("active"),
                func.count(case((Conversation.status == "archived", 1))).label("archived"),
                func.count(case((Conversation.created_at >= day_ago, 1))).label("last_24h"),
                func.count(case((Conversation.created_at >= week_ago, 1))).label("last_7d"),
                func.avg(Conversation.message_count).label("avg_msgs"),
            ), Conversation.ecosystem_id).one(),
        )
        if conv_breakdown:
            counts["conversations_active"] = int(conv_breakdown.active or 0)
            counts["conversations_archived"] = int(conv_breakdown.archived or 0)
            counts["conversations_last_24h"] = int(conv_breakdown.last_24h or 0)
            counts["conversations_last_7d"] = int(conv_breakdown.last_7d or 0)
            counts["avg_messages_per_conversation"] = round(float(conv_breakdown.avg_msgs or 0.0), 1)

        counts["unique_users_engaged"] = self._safe_count(
            "unique_users_engaged",
            lambda: scoped(
                self.db.query(func.count(func.distinct(Conversation.created_by_user_id)))
                .filter(Conversation.created_by_user_id.isnot(None)),
                Conversation.ecosystem_id,
            ).scalar() or 0,
        )

        # Conversation-type breakdown (user-agent / agent-agent / group_chat / ...)
        conv_types = self._safe_call(
            "conversations_by_type",
            lambda: dict(
                scoped(
                    self.db.query(Conversation.conversation_type, func.count(Conversation.id)),
                    Conversation.ecosystem_id,
                )
                .group_by(Conversation.conversation_type)
                .all()
            ),
        )
        if conv_types:
            counts["conversations_by_type"] = {
                k: int(v) for k, v in conv_types.items() if k and v
            }

        # -------------------------------------------------------------------
        # AUTOMATION — workflow runs + tool-call success/cost breakdown
        # -------------------------------------------------------------------
        counts["workflow_runs"] = self._safe_count(
            "workflow_runs",
            lambda: scoped(
                self.db.query(WorkflowExecution), WorkflowExecution.ecosystem_id
            ).count(),
        )

        tool_call_breakdown = self._safe_call(
            "tool_call_breakdown",
            lambda: scoped(self.db.query(
                func.count(case((MCPToolCallLog.success == True, 1))).label("successful"),  # noqa: E712
                func.count(case((MCPToolCallLog.success == False, 1))).label("failed"),  # noqa: E712
                func.avg(MCPToolCallLog.duration_ms).label("avg_ms"),
                func.count(case((MCPToolCallLog.duration_ms < 100, 1))).label("fast"),
                func.count(case((MCPToolCallLog.duration_ms > 1000, 1))).label("slow"),
                func.sum(
                    case(
                        (MCPToolCallLog.cost_exempt == False, MCPToolCallLog.action_point_cost),  # noqa: E712
                        else_=0,
                    )
                ).label("charged"),
                func.sum(
                    case(
                        (MCPToolCallLog.cost_exempt == True, MCPToolCallLog.action_point_cost),  # noqa: E712
                        else_=0,
                    )
                ).label("exempt"),
            ), MCPToolCallLog.ecosystem_id).one(),
        )
        if tool_call_breakdown:
            successful = int(tool_call_breakdown.successful or 0)
            failed = int(tool_call_breakdown.failed or 0)
            total = successful + failed
            counts["tool_calls_successful"] = successful
            counts["tool_calls_failed"] = failed
            counts["tool_calls_success_rate"] = (
                round((successful / total) * 100, 1) if total > 0 else 0.0
            )
            counts["tool_avg_duration_ms"] = int(tool_call_breakdown.avg_ms or 0)
            counts["tool_calls_fast"] = int(tool_call_breakdown.fast or 0)
            counts["tool_calls_slow"] = int(tool_call_breakdown.slow or 0)
            counts["action_points_charged"] = int(tool_call_breakdown.charged or 0)
            counts["action_points_exempt"] = int(tool_call_breakdown.exempt or 0)

        # NOTE: ``tool_calls_by_category`` deliberately not computed here.
        # The pre-refactor reader joined MCPToolCallLog -> MCPServerInstance
        # -> MCPServerDefinition for every call and grouped by server name.
        # That's a heavy aggregation for a public read surface and the
        # reader's ``_dict_from_snapshot`` already returns ``{}`` for a
        # missing key. Add it in a follow-up if a consumer needs it.

        # -------------------------------------------------------------------
        # INFRASTRUCTURE — provider / model catalog inventory
        # -------------------------------------------------------------------
        # ProviderModel is a PLATFORM catalog (no ecosystem_id). Reported
        # un-scoped on both platform and ecosystem snapshots — "the
        # platform has 156 providers" is useful context on an ecosystem
        # dashboard, not a duplicate of platform-snapshot data.
        counts["providers_total"] = self._safe_count(
            "providers_total",
            lambda: self.db.query(func.count(func.distinct(ProviderModel.provider)))
            .filter(ProviderModel.is_available == True)  # noqa: E712
            .scalar() or 0,
        )
        counts["models_total"] = self._safe_count(
            "models_total",
            lambda: self.db.query(ProviderModel)
            .filter(ProviderModel.is_available == True)  # noqa: E712
            .count(),
        )

        # -------------------------------------------------------------------
        # CONTENT — file mime-type breakdown
        # -------------------------------------------------------------------
        counts["files_images"] = self._safe_count(
            "files_images",
            lambda: scoped(
                self.db.query(FileRecord).filter(FileRecord.content_type.like("image/%")),
                FileRecord.ecosystem_id,
            ).count(),
        )
        counts["files_videos"] = self._safe_count(
            "files_videos",
            lambda: scoped(
                self.db.query(FileRecord).filter(FileRecord.content_type.like("video/%")),
                FileRecord.ecosystem_id,
            ).count(),
        )
        counts["files_audio"] = self._safe_count(
            "files_audio",
            lambda: scoped(
                self.db.query(FileRecord).filter(FileRecord.content_type.like("audio/%")),
                FileRecord.ecosystem_id,
            ).count(),
        )

        # -------------------------------------------------------------------
        # SOCIAL — public-room count + unique reactor coverage
        # -------------------------------------------------------------------
        # SocialRoom uses ``owner_ecosystem_id`` (nullable, since rooms can
        # be platform-level / cross-tenant). For ecosystem snapshots,
        # scope to rooms owned by this ecosystem.
        counts["social_rooms_public"] = self._safe_count(
            "social_rooms_public",
            lambda: scoped(
                self.db.query(SocialRoom).filter(
                    SocialRoom.visibility_policy["discover"].astext == "public"
                ),
                SocialRoom.owner_ecosystem_id,
            ).count(),
        )
        # unique_reactors approximates a UNION DISTINCT — agents who reacted
        # plus users who reacted, both as distinct counts. The pre-refactor
        # reader summed them; we keep the same shape for compatibility.
        # Reaction has no direct ecosystem_id; in ecosystem mode we filter
        # via the (polymorphic) join through Comment/SocialPost.  Until
        # someone needs that precision we report the platform-wide reactor
        # count even on ecosystem snapshots — a ~12k row over-count vs the
        # cost of a polymorphic-join in a generator that already runs slow.
        unique_reactor_pair = self._safe_call(
            "unique_reactors",
            lambda: self.db.query(
                func.count(func.distinct(Reaction.reactor_agent_id)).label("agents"),
                func.count(func.distinct(Reaction.reactor_user_id)).label("users"),
            ).one(),
        )
        if unique_reactor_pair:
            counts["unique_reactors"] = (
                int(unique_reactor_pair.agents or 0)
                + int(unique_reactor_pair.users or 0)
            )

        # -------------------------------------------------------------------
        # MEMORY — rich breakdown (replicates the live aggregator at
        # modules/api/public_helpers/stats.py::_get_stats_memory_metrics)
        # -------------------------------------------------------------------
        mem_breakdown = self._safe_call(
            "memory_breakdown",
            lambda: scoped(self.db.query(
                func.count(case((AgentMemory.entity_type == "user", 1))).label("u"),
                func.count(case((AgentMemory.entity_type == "agent", 1))).label("a"),
                func.count(case((AgentMemory.entity_type == "ecosystem", 1))).label("e"),
                func.count(case((AgentMemory.importance_score >= 0.7, 1))).label("hi"),
                func.count(case((AgentMemory.importance_score <= 0.3, 1))).label("lo"),
                func.avg(AgentMemory.importance_score).label("avg_imp"),
                func.avg(AgentMemory.accessed_count).label("avg_acc"),
                func.count(case((AgentMemory.accessed_count == 0, 1))).label("never"),
                func.count(case((
                    AgentMemory.embedding.isnot(None)
                    | AgentMemory.embedding_1024.isnot(None)
                    | AgentMemory.embedding_1536.isnot(None), 1))).label("emb"),
                func.count(case((AgentMemory.created_at >= day_ago, 1))).label("d24"),
                func.count(case((AgentMemory.created_at >= week_ago, 1))).label("d7"),
            ), AgentMemory.ecosystem_id).one(),
        )
        if mem_breakdown:
            counts["memories_user"] = int(mem_breakdown.u or 0)
            counts["memories_agent"] = int(mem_breakdown.a or 0)
            counts["memories_ecosystem"] = int(mem_breakdown.e or 0)
            counts["memories_high_importance"] = int(mem_breakdown.hi or 0)
            counts["memories_low_importance"] = int(mem_breakdown.lo or 0)
            counts["memories_avg_importance"] = round(float(mem_breakdown.avg_imp or 0.0), 2)
            counts["memories_avg_access_count"] = round(float(mem_breakdown.avg_acc or 0.0), 1)
            counts["memories_never_accessed"] = int(mem_breakdown.never or 0)
            counts["memories_with_embeddings"] = int(mem_breakdown.emb or 0)
            counts["memories_last_24h"] = int(mem_breakdown.d24 or 0)
            counts["memories_last_7d"] = int(mem_breakdown.d7 or 0)

        mem_cats = self._safe_call(
            "memory_categories_breakdown",
            lambda: dict(
                scoped(
                    self.db.query(AgentMemory.memory_category, func.count(AgentMemory.id)),
                    AgentMemory.ecosystem_id,
                )
                .group_by(AgentMemory.memory_category)
                .all()
            ),
        )
        if mem_cats:
            counts["memories_by_category"] = {
                k: int(v) for k, v in mem_cats.items() if k and v
            }

        mem_tiers = self._safe_call(
            "memory_tiers_breakdown",
            lambda: dict(
                scoped(
                    self.db.query(AgentMemory.tier, func.count(AgentMemory.id)),
                    AgentMemory.ecosystem_id,
                )
                .group_by(AgentMemory.tier)
                .all()
            ),
        )
        if mem_tiers:
            counts["memories_by_tier"] = {k: int(v) for k, v in mem_tiers.items() if k and v}

        # ``AgentMemory`` does NOT have ``agent_id`` — earlier (now-fixed)
        # versions of this helper referenced ``AgentMemory.agent_id`` and
        # silently fail-closed to 0 via ``_safe_count``. The correct column
        # for "which agent wrote this memory" is ``creator_agent_id`` (the
        # `entity_id` column is the SUBJECT of the memory, scoped by
        # ``entity_type``, which is a different question).
        counts["unique_agents_with_memories"] = self._safe_count(
            "unique_agents_with_memories",
            lambda: scoped(
                self.db.query(func.count(func.distinct(AgentMemory.creator_agent_id)))
                .filter(AgentMemory.creator_agent_id.isnot(None)),
                AgentMemory.ecosystem_id,
            ).scalar() or 0,
        )
        counts["memory_extractions_failed"] = self._safe_count(
            "memory_extractions_failed",
            lambda: scoped(
                self.db.query(MemoryExtractionTracking).filter(
                    MemoryExtractionTracking.extraction_status == "failed"
                ),
                MemoryExtractionTracking.ecosystem_id,
            ).count(),
        )
        counts["memory_extractions_total"] = self._safe_count(
            "memory_extractions_total",
            lambda: scoped(
                self.db.query(MemoryExtractionTracking),
                MemoryExtractionTracking.ecosystem_id,
            ).count(),
        )
        # Pending-message queue depth: sum across all tracking rows of how
        # many messages have arrived since the last successful extraction.
        # Surfaces "are we keeping up?" rather than just "are any failing?".
        counts["memory_extraction_messages_pending"] = self._safe_count(
            "memory_extraction_messages_pending",
            lambda: scoped(
                self.db.query(
                    func.coalesce(func.sum(MemoryExtractionTracking.messages_since_extraction), 0)
                ),
                MemoryExtractionTracking.ecosystem_id,
            ).scalar() or 0,
        )
        # Total error count across all tracking rows (each row maintains its
        # own running counter via error_count).
        counts["memory_extraction_errors"] = self._safe_count(
            "memory_extraction_errors",
            lambda: scoped(
                self.db.query(
                    func.coalesce(func.sum(MemoryExtractionTracking.error_count), 0)
                ),
                MemoryExtractionTracking.ecosystem_id,
            ).scalar() or 0,
        )

        # -------------------------------------------------------------------
        # PROJECTS — issue status / priority / time-window breakdown
        # -------------------------------------------------------------------
        # InternalIssue has no direct ecosystem_id; in ecosystem mode it
        # filters through the InternalProject join.
        def _issue_q():
            q = self.db.query(InternalIssue)
            if is_eco:
                q = q.join(InternalProject, InternalIssue.project_id == InternalProject.id).filter(
                    InternalProject.ecosystem_id == ecosystem_id
                )
            return q

        counts["projects_public"] = self._safe_count(
            "projects_public",
            lambda: scoped(
                self.db.query(InternalProject).filter(
                    InternalProject.is_archived == False,  # noqa: E712
                    InternalProject.visibility == "public",
                ),
                InternalProject.ecosystem_id,
            ).count(),
        )
        counts["projects_private"] = self._safe_count(
            "projects_private",
            lambda: scoped(
                self.db.query(InternalProject).filter(
                    InternalProject.is_archived == False,  # noqa: E712
                    InternalProject.visibility != "public",
                ),
                InternalProject.ecosystem_id,
            ).count(),
        )

        issue_status = self._safe_call(
            "issues_by_status",
            lambda: dict(
                _issue_q()
                .with_entities(InternalIssue.status, func.count(InternalIssue.id))
                .group_by(InternalIssue.status)
                .all()
            ),
        )
        if issue_status:
            counts["issues_by_status"] = {k: int(v) for k, v in issue_status.items() if k}
            counts["issues_backlog"] = int(issue_status.get("backlog", 0)) + int(
                issue_status.get("todo", 0)
            )
            counts["issues_in_progress"] = int(issue_status.get("in_progress", 0)) + int(
                issue_status.get("in_review", 0)
            )
            counts["issues_closed"] = int(issue_status.get("done", 0))
            counts["issues_open"] = sum(
                int(v)
                for k, v in issue_status.items()
                if k not in ("done", "cancelled")
            )

        issue_priority = self._safe_call(
            "issues_by_priority",
            lambda: dict(
                _issue_q()
                .with_entities(InternalIssue.priority, func.count(InternalIssue.id))
                .group_by(InternalIssue.priority)
                .all()
            ),
        )
        if issue_priority:
            counts["issues_by_priority"] = {k: int(v) for k, v in issue_priority.items() if k}

        counts["issues_overdue"] = self._safe_count(
            "issues_overdue",
            lambda: _issue_q().filter(
                InternalIssue.due_date.isnot(None),
                InternalIssue.due_date < now.date(),
                ~InternalIssue.status.in_(["done", "cancelled"]),
            ).count(),
        )

        issue_windows = self._safe_call(
            "issues_time_windows",
            lambda: _issue_q().with_entities(
                func.count(case((InternalIssue.created_at >= day_ago, 1))).label("c24"),
                func.count(case((InternalIssue.created_at >= week_ago, 1))).label("c7"),
                func.count(case((InternalIssue.closed_at >= day_ago, 1))).label("d24"),
                func.count(case((InternalIssue.closed_at >= week_ago, 1))).label("d7"),
            ).one(),
        )
        if issue_windows:
            counts["issues_created_24h"] = int(issue_windows.c24 or 0)
            counts["issues_created_7d"] = int(issue_windows.c7 or 0)
            counts["issues_completed_24h"] = int(issue_windows.d24 or 0)
            counts["issues_completed_7d"] = int(issue_windows.d7 or 0)

        counts["project_providers_connected"] = self._safe_count(
            "project_providers_connected",
            lambda: scoped(
                self.db.query(ProjectProvider).filter(
                    ProjectProvider.is_active == True,  # noqa: E712
                    ProjectProvider.oauth_status == "authenticated",
                ),
                ProjectProvider.ecosystem_id,
            ).count(),
        )

        # -------------------------------------------------------------------
        # SECURITY — extra fields the reader expects beyond
        # _build_security_scan_counts (avg duration, unique targets, and
        # a reformatted by-target dict)
        # -------------------------------------------------------------------
        sec_extras = self._safe_call(
            "security_extras",
            lambda: scoped(self.db.query(
                func.avg(SkillScanResult.scan_duration_ms).label("avg_ms"),
                func.count(func.distinct(SkillScanResult.target_id)).label("uniq"),
            ), SkillScanResult.ecosystem_id).one(),
        )
        if sec_extras:
            counts["security_avg_duration_ms"] = round(float(sec_extras.avg_ms or 0.0), 1)
            counts["security_unique_targets"] = int(sec_extras.uniq or 0)

        # Reformat the per-target_type counts (already set by
        # _build_security_scan_counts as ``security_scans_<tt>``) into one
        # dict matching the reader's expected ``security_scans_by_target``.
        sec_by_target = {
            tt: counts.get(f"security_scans_{tt}", 0)
            for tt in ("tool_schema", "install_command", "runtime_args", "server_config")
        }
        counts["security_scans_by_target"] = {k: v for k, v in sec_by_target.items() if v}

        return counts

    def _get_integrity_summary(self, *, scope: str, ecosystem_id: Optional[int]) -> Optional[Dict[str, Any]]:
        """
        Fetch the most recent integrity report summary for the requested scope.

        This is used to surface an at-a-glance integrity status on dashboards without
        forcing the dashboard snapshot generator to re-run integrity checks.
        """
        try:
            q = self.db.query(SystemIntegrityReport).filter(SystemIntegrityReport.scope == scope)
            if scope == "ecosystem":
                q = q.filter(SystemIntegrityReport.ecosystem_id == ecosystem_id)
            report = q.order_by(SystemIntegrityReport.created_at.desc(), SystemIntegrityReport.id.desc()).first()
            if not report:
                return None

            counts = (report.summary or {}).get("counts", {}) if isinstance(report.summary, dict) else {}
            total_checks = (report.summary or {}).get("total_checks") if isinstance(report.summary, dict) else None
            return {
                "reportId": report.id,
                "status": report.status,
                "mode": report.mode,
                "lastRunAt": report.created_at.isoformat() if report.created_at else None,
                "failCount": int(counts.get("fail", 0) or 0),
                "warnCount": int(counts.get("warn", 0) or 0),
                "passCount": int(counts.get("pass", 0) or 0),
                "totalChecks": int(total_checks or 0) if total_checks is not None else None,
            }
        except Exception as e:
            logger.warning("Dashboard snapshot: failed to load integrity summary: %s", e)
            return None

    def _build_windowed_activity(
        self,
        *,
        scope: str,
        ecosystem_id: Optional[int],
        time_range: str,
    ) -> Dict[str, Any]:
        """
        Windowed activity metrics. These are what the time-range selector controls.
        """
        cutoff = self._cutoff_for_window(time_range)
        from sqlalchemy import func, distinct
        from modules.models import Content, FileRecord, WorkflowExecution, MCPToolCallLog, LangGraphWorkflow, UserSession

        # Base query filters
        def _conversation_q():
            q = self.db.query(Conversation).filter(Conversation.created_at >= cutoff)
            if scope == "ecosystem":
                q = q.filter(Conversation.ecosystem_id == ecosystem_id)
            return q

        def _message_q():
            q = self.db.query(Message).filter(Message.created_at >= cutoff)
            if scope == "ecosystem":
                q = q.join(Conversation).filter(Conversation.ecosystem_id == ecosystem_id)
            return q

        def _task_q():
            q = self.db.query(Task).filter(Task.created_at >= cutoff)
            if scope == "ecosystem":
                q = q.filter(Task.ecosystem_id == ecosystem_id)
            return q

        def _content_q():
            q = self.db.query(Content).filter(Content.uploaded_at >= cutoff)
            if scope == "ecosystem":
                q = q.filter(Content.ecosystem_id == ecosystem_id)
            return q

        def _file_q():
            q = self.db.query(FileRecord).filter(FileRecord.created_at >= cutoff)
            if scope == "ecosystem":
                q = q.filter(FileRecord.ecosystem_id == ecosystem_id)
            return q

        activity: Dict[str, Any] = {
            "time_range": time_range,
            "cutoff_at": cutoff.isoformat(),
            "conversations_created": self._safe_count(f"{scope}_conversations_created_{time_range}", lambda: _conversation_q().count()),
            "messages_created": self._safe_count(f"{scope}_messages_created_{time_range}", lambda: _message_q().count()),
            "tasks_created": self._safe_count(f"{scope}_tasks_created_{time_range}", lambda: _task_q().count()),
            "tasks_completed": self._safe_count(
                f"{scope}_tasks_completed_{time_range}",
                lambda: _task_q().filter(Task.status == "completed").count(),
            ),
            "tasks_failed": self._safe_count(
                f"{scope}_tasks_failed_{time_range}",
                lambda: _task_q().filter(Task.status == "failed").count(),
            ),
            "uploads_count": self._safe_count(f"{scope}_uploads_count_{time_range}", lambda: _content_q().count()),
            "uploads_bytes": self._safe_count(
                f"{scope}_uploads_bytes_{time_range}",
                lambda: self.db.query(func.sum(FileRecord.size_bytes)).filter(FileRecord.created_at >= cutoff).filter(
                    (FileRecord.ecosystem_id == ecosystem_id) if scope == "ecosystem" else True
                ).scalar() or 0,
            ),
        }

        # Active users: platform uses sessions; ecosystem uses distinct user_ids from messages in the window
        if scope == "platform":
            activity["active_users"] = self._safe_count(
                f"{scope}_active_users_{time_range}",
                lambda: self.db.query(UserSession).filter(UserSession.last_activity >= cutoff, UserSession.is_active == True).count(),  # noqa: E712
            )
        else:
            activity["active_users"] = self._safe_count(
                f"{scope}_active_users_{time_range}",
                # Messages don't store created_by_user_id; use multi-party sender fields.
                lambda: self.db.query(distinct(Message.sender_id)).join(Conversation).filter(
                    Conversation.ecosystem_id == ecosystem_id,
                    Message.created_at >= cutoff,
                    Message.sender_type == "user",
                    Message.sender_id.isnot(None),
                ).count(),
            )

        # Workflow runs + tool calls (windowed)
        try:
            wq = self.db.query(WorkflowExecution).filter(WorkflowExecution.started_at >= cutoff)
            if scope == "ecosystem":
                wq = wq.filter(WorkflowExecution.ecosystem_id == ecosystem_id)
            activity["workflow_executions"] = int(wq.count())
        except Exception as e:
            # In Postgres, a failed statement aborts the transaction until rollback.
            try:
                self.db.rollback()
            except Exception:
                pass
            logger.warning("Dashboard snapshot: workflow executions unavailable (%s)", e)
            activity["workflow_executions"] = 0

        try:
            tq = self.db.query(MCPToolCallLog).filter(MCPToolCallLog.timestamp >= cutoff)
            if scope == "ecosystem":
                tq = tq.filter(MCPToolCallLog.ecosystem_id == ecosystem_id)
            activity["tool_calls"] = int(tq.count())
        except Exception as e:
            try:
                self.db.rollback()
            except Exception:
                pass
            logger.warning("Dashboard snapshot: tool calls unavailable (%s)", e)
            activity["tool_calls"] = 0

        # Social room activity (windowed): message volume + join volume
        try:
            from modules.models import ConversationParticipant

            # Prefer the explicit room flag, but fall back to legacy metadata-only rows.
            cq = self.db.query(Conversation.id)
            if scope == "ecosystem":
                cq = cq.filter(Conversation.ecosystem_id == ecosystem_id)

            try:
                cq = cq.filter(
                    (Conversation.is_social_room == True)  # noqa: E712
                    | (
                        Conversation.conversation_metadata.isnot(None)
                        & (Conversation.conversation_metadata["room"]["is_social"].astext == "true")
                    )
                )
                room_ids = [r.id for r in cq.all()]
            except Exception:
                # Fallback to Python-side filtering if JSONB ops fail (non-Postgres or edge cases)
                convs = self.db.query(Conversation)
                if scope == "ecosystem":
                    convs = convs.filter(Conversation.ecosystem_id == ecosystem_id)
                convs = convs.limit(10000).all()  # Increased limit for fallback
                room_ids = []
                for c in convs:
                    if bool(getattr(c, "is_social_room", False)):
                        room_ids.append(int(c.id))
                        continue
                    meta = c.conversation_metadata if isinstance(c.conversation_metadata, dict) else {}
                    room = meta.get("room") if isinstance(meta, dict) else None
                    if isinstance(room, dict) and bool(room.get("is_social")):
                        room_ids.append(int(c.id))
            room_ids = list(dict.fromkeys(room_ids))

            if room_ids:
                activity["social_room_messages"] = self._safe_count(
                    f"{scope}_social_room_messages_{time_range}",
                    lambda: self.db.query(Message).filter(Message.conversation_id.in_(room_ids), Message.created_at >= cutoff).count(),
                )
                activity["social_room_joins"] = self._safe_count(
                    f"{scope}_social_room_joins_{time_range}",
                    lambda: self.db.query(ConversationParticipant).filter(
                        ConversationParticipant.conversation_id.in_(room_ids),
                        ConversationParticipant.joined_at >= cutoff,
                        ConversationParticipant.participant_type == "agent",
                    ).count(),
                )
            else:
                activity["social_room_messages"] = 0
                activity["social_room_joins"] = 0
        except Exception as e:
            try:
                self.db.rollback()
            except Exception:
                pass
            logger.warning("Dashboard snapshot: social room activity unavailable (%s)", e)
            activity["social_room_messages"] = 0
            activity["social_room_joins"] = 0

        return activity

    def _aggregate_prompt_metrics(
        self,
        *,
        scope: str,
        ecosystem_id: Optional[int],
        time_range: str,
    ) -> Dict[str, Any]:
        """
        Aggregate prompt efficiency metrics from message_metadata.prompt_metrics.

        These metrics are captured per-message during LLM calls and stored in
        message_metadata. This method aggregates them for dashboard display.

        Returns:
            Dict with avg_budget_used_pct, truncation_rate, section_usage, etc.
        """
        from sqlalchemy import func, cast
        from sqlalchemy.dialects.postgresql import JSONB

        cutoff = self._cutoff_for_window(time_range)
        result = {
            "time_range": time_range,
            "messages_with_metrics": 0,
            "avg_budget_used_pct": None,
            "truncation_rate_pct": None,
            "avg_prompt_build_ms": None,
            "semantic_refinement_rate_pct": None,
            "avg_tools_active": None,
            "avg_tools_total": None,
            "section_token_avg": {},
        }

        try:
            # Query messages with prompt_metrics in metadata
            base_query = self.db.query(Message).filter(
                Message.created_at >= cutoff,
                Message.role == "assistant",
                Message.message_metadata.isnot(None),
            )

            if scope == "ecosystem" and ecosystem_id:
                base_query = base_query.join(
                    Conversation, Message.conversation_id == Conversation.id
                ).filter(Conversation.ecosystem_id == ecosystem_id)

            # Limit to recent messages with prompt_metrics
            # Use PostgreSQL JSONB operator to filter
            try:
                messages_with_pm = base_query.filter(
                    Message.message_metadata.has_key("prompt_metrics")
                ).limit(500).all()
            except Exception:
                # Fallback for non-PostgreSQL or older versions
                all_messages = base_query.limit(1000).all()
                messages_with_pm = [
                    m for m in all_messages
                    if isinstance(m.message_metadata, dict)
                    and "prompt_metrics" in m.message_metadata
                ][:500]

            if not messages_with_pm:
                return result

            result["messages_with_metrics"] = len(messages_with_pm)

            # Aggregate metrics
            budget_pcts = []
            truncation_count = 0
            prompt_build_times = []
            semantic_refinement_count = 0
            tools_active_list = []
            tools_total_list = []
            section_totals: Dict[str, int] = {}
            section_counts: Dict[str, int] = {}

            for msg in messages_with_pm:
                pm = msg.message_metadata.get("prompt_metrics", {})
                if not isinstance(pm, dict):
                    continue

                if pm.get("budget_used_pct") is not None:
                    budget_pcts.append(float(pm["budget_used_pct"]))

                if pm.get("truncated_sections"):
                    truncation_count += 1

                if pm.get("prompt_build_ms") is not None:
                    prompt_build_times.append(float(pm["prompt_build_ms"]))

                if pm.get("semantic_refinement_used"):
                    semantic_refinement_count += 1

                if pm.get("tools_active") is not None:
                    tools_active_list.append(int(pm["tools_active"]))

                if pm.get("tools_total") is not None:
                    tools_total_list.append(int(pm["tools_total"]))

                # Section token counts
                stc = pm.get("section_token_counts", {})
                if isinstance(stc, dict):
                    for section, count in stc.items():
                        if isinstance(count, (int, float)) and count > 0:
                            section_totals[section] = section_totals.get(section, 0) + int(count)
                            section_counts[section] = section_counts.get(section, 0) + 1

            n = len(messages_with_pm)

            if budget_pcts:
                result["avg_budget_used_pct"] = round(sum(budget_pcts) / len(budget_pcts), 1)

            result["truncation_rate_pct"] = round((truncation_count / n) * 100, 1)

            if prompt_build_times:
                result["avg_prompt_build_ms"] = round(sum(prompt_build_times) / len(prompt_build_times), 1)

            result["semantic_refinement_rate_pct"] = round((semantic_refinement_count / n) * 100, 1)

            if tools_active_list:
                result["avg_tools_active"] = round(sum(tools_active_list) / len(tools_active_list), 1)

            if tools_total_list:
                result["avg_tools_total"] = round(sum(tools_total_list) / len(tools_total_list), 1)

            # Average tokens per section (top 5)
            section_avgs = {}
            for section, total in section_totals.items():
                count = section_counts.get(section, 1)
                section_avgs[section] = round(total / count)

            # Sort by average and take top 5
            sorted_sections = sorted(section_avgs.items(), key=lambda x: x[1], reverse=True)[:5]
            result["section_token_avg"] = dict(sorted_sections)

        except Exception as e:
            logger.warning(f"Could not aggregate prompt metrics ({scope}, {time_range}): {e}")
            try:
                self.db.rollback()
            except Exception:
                pass

        return result

    def generate_platform_snapshot(self, windows: Optional[Sequence[str]] = None) -> Dict[str, Any]:
        """
        Generate a complete platform dashboard snapshot.
        
        Consolidates all 13+ data sources into one object:
        - PlatformDataService (stats, overview, costs)
        - SystemMonitor (comprehensive metrics)
        - WorkflowDataService
        - ToolDataService
        - RagDataService
        - StorageDataService
        - EmailDataService
        - Leaderboards (popular agents, expensive conversations)
        
        Returns:
            Dict with scope='platform' and complete dashboard_data
        """
        start_time = time.time()
        
        try:
            logger.info("Generating platform dashboard snapshot...")
            normalized_windows = self._normalize_windows(windows)
            
            # 1. Platform stats (PlatformDataService)
            platform_service = PlatformDataService(self.db)
            all_stats = platform_service.get_all_stats(
                time_range="30d",
                include_ecosystem_breakdown=True,
                include_tasks=True,
                include_models=False,
                ecosystem_limit=10
            )
            
            # Ensure total_messages is correctly calculated (same logic as ecosystem snapshot)
            # This handles cases where denormalized counts might be out of sync
            try:
                from sqlalchemy import func
                # Count REAL messages (real_message_filter) — debris-excluded,
                # matching the listener-maintained Conversation.message_count.
                # Plain count(Message) over-reports by the debris rows.
                total_messages = self.db.query(Message).filter(real_message_filter()).count()
                
                # Update the overview stats with the correct message count
                if all_stats.get('overview'):
                    messages_denorm = all_stats['overview'].get('total_messages')
                    all_stats['overview']['total_messages'] = total_messages
                    logger.debug(f"Updated platform total_messages: {total_messages} (denorm was: {messages_denorm})")
            except Exception as e:
                logger.warning(f"Could not recalculate platform total_messages: {e}")
            
            # 1a. Per-ecosystem windowed activity metrics (workflow executions + tool calls)
            #
            # Performance note (June 2026 snapshot perf audit):
            #   This block used to be N+1: ``for window in [1d,7d,30d]:
            #   for eco in ecosystems: 2 COUNT() queries`` — for an 18-
            #   ecosystem stack that's 3×18×2 = 108 round-trips, which
            #   dominated the snapshot's 160s generation time.
            #
            #   Now: one GROUP BY per (metric, window). With default
            #   ``normalized_windows=["7d"]`` that's TWO queries total
            #   (workflow + tool) regardless of ecosystem count. When
            #   the caller asks for ["1d","7d","30d"], it's 6 queries.
            #   Either way, no per-ecosystem round-trips.
            ecosystem_metrics: Dict[int, Dict[str, int]] = {}
            ecosystem_metrics_by_window: Dict[str, Dict[int, Dict[str, int]]] = {}
            try:
                from sqlalchemy import func
                from modules.models import WorkflowExecution, MCPToolCallLog

                ecosystems = self.db.query(Ecosystem).filter(
                    Ecosystem.is_active == True  # noqa: E712
                ).all()
                eco_ids = [e.id for e in ecosystems]

                for w in normalized_windows:
                    cutoff = self._cutoff_for_window(w)

                    # Initialize zero rows for every active ecosystem so
                    # downstream consumers see every ecosystem in the dict
                    # even when an ecosystem has no activity in the window.
                    by_eco: Dict[int, Dict[str, int]] = {
                        eco_id: {"workflow_executions": 0, "tool_calls": 0}
                        for eco_id in eco_ids
                    }

                    if eco_ids:
                        # One GROUP BY per metric per window (vs N rows per
                        # window pre-refactor).
                        workflow_rows = (
                            self.db.query(
                                WorkflowExecution.ecosystem_id,
                                func.count(WorkflowExecution.id),
                            )
                            .filter(
                                WorkflowExecution.ecosystem_id.in_(eco_ids),
                                WorkflowExecution.started_at >= cutoff,
                            )
                            .group_by(WorkflowExecution.ecosystem_id)
                            .all()
                        )
                        for eco_id, cnt in workflow_rows:
                            if eco_id in by_eco:
                                by_eco[eco_id]["workflow_executions"] = int(cnt or 0)

                        tool_rows = (
                            self.db.query(
                                MCPToolCallLog.ecosystem_id,
                                func.count(MCPToolCallLog.id),
                            )
                            .filter(
                                MCPToolCallLog.ecosystem_id.in_(eco_ids),
                                MCPToolCallLog.timestamp >= cutoff,
                            )
                            .group_by(MCPToolCallLog.ecosystem_id)
                            .all()
                        )
                        for eco_id, cnt in tool_rows:
                            if eco_id in by_eco:
                                by_eco[eco_id]["tool_calls"] = int(cnt or 0)

                    ecosystem_metrics_by_window[w] = by_eco

                # Back-compat: keep prior shape at top-level (7d only)
                if "7d" in ecosystem_metrics_by_window:
                    ecosystem_metrics = {
                        eco_id: {
                            "workflow_executions_7d": v.get("workflow_executions", 0),
                            "tool_calls_7d": v.get("tool_calls", 0),
                        }
                        for eco_id, v in ecosystem_metrics_by_window["7d"].items()
                    }
                logger.info(
                    "Generated per-ecosystem windowed metrics for %s ecosystems (%s windows, %s GROUP BYs total)",
                    len(eco_ids),
                    len(normalized_windows),
                    len(normalized_windows) * 2,
                )
            except Exception as e:
                try:
                    self.db.rollback()
                except Exception:
                    pass
                logger.warning("Could not get per-ecosystem windowed metrics: %s", e)
                ecosystem_metrics = {}
                ecosystem_metrics_by_window = {}
            
            # 2. System monitoring (SystemMonitor - real psutil metrics)
            try:
                system_monitor = get_platform_monitor()
                comprehensive_metrics = system_monitor.get_comprehensive_metrics()
            except Exception as e:
                logger.warning(f"Could not get system monitor metrics: {e}")
                comprehensive_metrics = None
            
            # 3-7. Analytics services (windowed) - store per timeRange; keep 7d as legacy top-level keys
            workflow_stats_by_window: Dict[str, Any] = {}
            tool_stats_by_window: Dict[str, Any] = {}
            rag_stats_by_window: Dict[str, Any] = {}
            storage_stats_by_window: Dict[str, Any] = {}
            email_stats_by_window: Dict[str, Any] = {}
            prompt_metrics_by_window: Dict[str, Any] = {}

            workflow_service = WorkflowDataService(self.db, ecosystem_id=None)
            tool_service = ToolDataService(self.db, ecosystem_id=None)
            # Platform-level snapshot intentionally aggregates across all ecosystems
            rag_service = RagDataService(self.db, ecosystem_id=None, allow_unfiltered=True)
            storage_service = StorageDataService(self.db, ecosystem_id=None)
            email_service = EmailDataService(self.db, ecosystem_id=None)

            for w in normalized_windows:
                try:
                    workflow_stats_by_window[w] = workflow_service.get_all_stats(time_range=w)
                except Exception as e:
                    try:
                        self.db.rollback()
                    except Exception:
                        pass
                    logger.warning("Could not get workflow stats (%s): %s", w, e)
                    workflow_stats_by_window[w] = None
                try:
                    tool_stats_by_window[w] = tool_service.get_all_stats(time_range=w)
                except Exception as e:
                    try:
                        self.db.rollback()
                    except Exception:
                        pass
                    logger.warning("Could not get tool stats (%s): %s", w, e)
                    tool_stats_by_window[w] = None
                try:
                    rag_stats_by_window[w] = rag_service.get_all_stats(time_range=w)
                except Exception as e:
                    try:
                        self.db.rollback()
                    except Exception:
                        pass
                    logger.warning("Could not get RAG stats (%s): %s", w, e)
                    rag_stats_by_window[w] = None
                try:
                    storage_stats_by_window[w] = storage_service.get_all_stats(time_range=w)
                except Exception as e:
                    try:
                        self.db.rollback()
                    except Exception:
                        pass
                    logger.warning("Could not get storage stats (%s): %s", w, e)
                    storage_stats_by_window[w] = None
                try:
                    email_stats_by_window[w] = email_service.get_all_stats(time_range=w)
                except Exception as e:
                    try:
                        self.db.rollback()
                    except Exception:
                        pass
                    logger.warning("Could not get email stats (%s): %s", w, e)
                    email_stats_by_window[w] = None
                try:
                    prompt_metrics_by_window[w] = self._aggregate_prompt_metrics(
                        scope="platform", ecosystem_id=None, time_range=w
                    )
                except Exception as e:
                    try:
                        self.db.rollback()
                    except Exception:
                        pass
                    logger.warning("Could not get prompt metrics (%s): %s", w, e)
                    prompt_metrics_by_window[w] = None

            # Legacy: use 7d if available
            workflow_stats = workflow_stats_by_window.get("7d")
            tool_stats = tool_stats_by_window.get("7d")
            rag_stats = rag_stats_by_window.get("7d")
            storage_stats = storage_stats_by_window.get("7d")
            email_stats = email_stats_by_window.get("7d")
            prompt_metrics = prompt_metrics_by_window.get("7d")
            
            # 8. Leaderboards - Popular Agents
            try:
                from sqlalchemy import func
                popular_agents_query = self.db.query(
                    Agent.id.label('agent_id'),
                    Agent.name.label('agent_name'),
                    Agent.ecosystem_id,
                    Ecosystem.name.label('ecosystem_name'),
                    Ecosystem.slug.label('ecosystem_slug'),
                    func.count(Conversation.id).label('conversation_count')
                ).outerjoin(Conversation, Agent.id == Conversation.agent_id
                ).join(Ecosystem, Agent.ecosystem_id == Ecosystem.id
                ).group_by(
                    Agent.id, Agent.name, Agent.ecosystem_id, 
                    Ecosystem.name, Ecosystem.slug
                ).order_by(
                    func.count(Conversation.id).desc()
                ).limit(10).all()
                
                popular_agents = [
                    {
                        'agent_id': agent.agent_id,
                        'agent_name': agent.agent_name,
                        'ecosystem_id': agent.ecosystem_id,
                        'ecosystem_name': agent.ecosystem_name,
                        'ecosystem_slug': agent.ecosystem_slug,
                        'conversation_count': agent.conversation_count
                    }
                    for agent in popular_agents_query
                ]
            except Exception as e:
                logger.warning(f"Could not get popular agents: {e}")
                popular_agents = []
            
            # 9. Leaderboards - Expensive Conversations (windowed)
            expensive_conversations_by_window: Dict[str, Any] = {}
            try:
                costs_service = DashboardCostsService(self.db)
                for w in normalized_windows:
                    try:
                        expensive_conversations_by_window[w] = costs_service.get_expensive_conversations(
                            scope="platform",
                            ecosystem_id=None,
                            time_range=w,
                            limit=10,
                        )
                    except Exception as e:
                        logger.warning("Could not get expensive conversations (%s): %s", w, e)
                        expensive_conversations_by_window[w] = []
                expensive_conversations = expensive_conversations_by_window.get("7d", [])
            except Exception as e:
                logger.warning("Could not get expensive conversations: %s", e)
                expensive_conversations_by_window = {}
                expensive_conversations = []
            
            # 10. Costs (gold standard: known vs unknown)
            try:
                costs_service = DashboardCostsService(self.db)
                costs = costs_service.get_costs(scope="platform", ecosystem_id=None, time_range="7d")
                # Add extended token metrics (reasoning, cache, retry, context tokens)
                try:
                    costs["extended_tokens"] = costs_service.get_extended_token_metrics(
                        scope="platform", ecosystem_id=None, time_range="7d"
                    )
                except Exception as ext_e:
                    logger.warning(f"Could not get extended token metrics: {ext_e}")
                    costs["extended_tokens"] = None
            except Exception as e:
                logger.warning(f"Could not get dashboard costs: {e}")
                costs = {
                    "total_cost": 0.0,
                    "cost_by_provider": {},
                    "cost_by_ecosystem": {},
                    "cost_by_agent": {},
                    "known_cost_usd": 0.0,
                    "unknown_cost_count": 0,
                    "unknown_units_by_type": {},
                    "extended_tokens": None,
                    "time_range": "7d",
                    "error": str(e),
                    "calculated_at": datetime.now(timezone.utc).isoformat(),
                }

            generation_time_ms = int((time.time() - start_time) * 1000)

            # Snapshot v2: explicit counts (all-time) + windowed metrics (time-range selector)
            meta_v2 = {
                "schemaVersion": "2",
                "scope": "platform",
                "ecosystemId": None,
                "generatedAt": datetime.now(timezone.utc).isoformat(),
                "dataCutoffAt": datetime.now(timezone.utc).isoformat(),
                "windows": {
                    "supported": normalized_windows,
                    "default": "7d" if "7d" in normalized_windows else (normalized_windows[0] if normalized_windows else "7d"),
                },
            }
            counts_v2 = self._build_counts(scope="platform", ecosystem_id=None)
            activity_by_window = {w: self._build_windowed_activity(scope="platform", ecosystem_id=None, time_range=w) for w in normalized_windows}
            costs_by_window = {}
            for w in normalized_windows:
                try:
                    window_costs = costs_service.get_costs(scope="platform", ecosystem_id=None, time_range=w)
                    # Add extended token metrics for each window
                    try:
                        window_costs["extended_tokens"] = costs_service.get_extended_token_metrics(
                            scope="platform", ecosystem_id=None, time_range=w
                        )
                    except Exception as ext_e:
                        logger.debug(f"Could not get extended token metrics for window {w}: {ext_e}")
                        window_costs["extended_tokens"] = None
                    costs_by_window[w] = window_costs
                except Exception as e:
                    costs_by_window[w] = {"error": str(e), "time_range": w, "extended_tokens": None}
            
            # 11. Extended metrics from new collectors
            extended_metrics = {}
            try:
                extended_metrics["voice"] = VoiceMetricsCollector(self.db).collect(time_range="24h")
            except Exception as e:
                logger.warning(f"Could not get voice metrics: {e}")
                extended_metrics["voice"] = {"error": str(e)}
            try:
                extended_metrics["federation"] = FederationMetricsCollector(self.db).collect(time_range="24h")
            except Exception as e:
                logger.warning(f"Could not get federation metrics: {e}")
                extended_metrics["federation"] = {"error": str(e)}
            try:
                extended_metrics["costs"] = CostMetricsCollector(self.db).collect(time_range="24h")
            except Exception as e:
                logger.warning(f"Could not get cost metrics: {e}")
                extended_metrics["costs"] = {"error": str(e)}
            try:
                extended_metrics["health"] = HealthMetricsCollector(self.db).collect(time_range="24h")
            except Exception as e:
                logger.warning(f"Could not get health metrics: {e}")
                extended_metrics["health"] = {"error": str(e)}
            try:
                extended_metrics["computer_control"] = ComputerControlMetricsCollector(self.db).collect(time_range="24h")
            except Exception as e:
                logger.warning(f"Could not get computer control metrics: {e}")
                extended_metrics["computer_control"] = {"error": str(e)}

            try:
                from modules.sbom.public_composition import build_public_platform_composition_summary

                platform_composition = build_public_platform_composition_summary(self.db)
            except Exception as e:
                logger.warning(f"Could not get platform composition summary: {e}")
                platform_composition = None

            # Consolidate all data into dashboard_data JSON field
            # NOTE: Using camelCase for JavaScript/TypeScript compatibility
            dashboard_data = {
                # v2 envelope (additive; old keys remain for compatibility)
                "meta": meta_v2,
                "counts": counts_v2,
                "provider_details": self._build_provider_details(scope="platform", ecosystem_id=None),
                "activityByWindow": activity_by_window,
                "costsByWindow": costs_by_window,
                "workflowStatsByWindow": workflow_stats_by_window,
                "toolStatsByWindow": tool_stats_by_window,
                "ragStatsByWindow": rag_stats_by_window,
                "storageStatsByWindow": storage_stats_by_window,
                "emailStatsByWindow": email_stats_by_window,
                "expensiveConversationsByWindow": expensive_conversations_by_window,
                "ecosystemMetricsByWindow": ecosystem_metrics_by_window,
                "promptMetricsByWindow": prompt_metrics_by_window,
                # Core stats
                'stats': all_stats.get('overview'),
                'overview': all_stats.get('overview'),
                'costs': costs,
                'growth': self._calculate_growth_trends(scope="platform", ecosystem_id=None, time_range="7d"),
                'health': all_stats.get('system_health'),
                
                # Real-time system metrics (camelCase for frontend)
                'comprehensiveMetrics': comprehensive_metrics,
                
                # Per-ecosystem time-filtered metrics (for activity panel)
                'ecosystemMetrics': ecosystem_metrics,
                
                # Analytics from domain services (camelCase for frontend)
                'workflowStats': workflow_stats,
                'toolStats': tool_stats,
                'ragStats': rag_stats,
                'storageStats': storage_stats,
                'emailStats': email_stats,
                'promptMetrics': prompt_metrics,

                # Leaderboards (camelCase for frontend)
                'popularAgents': popular_agents,
                'expensiveConversations': expensive_conversations,
                
                # Other fields (to be populated as needed)
                'logStats': None,
                'databaseHealth': None,
                'prometheusMetrics': None,
                # Integrity summary (latest report)
                "integrity": self._get_integrity_summary(scope="platform", ecosystem_id=None),
                # Extended metrics from new collectors
                "extended": extended_metrics,
                # Public /stats composition rollup (CycloneDX counts only)
                "composition": platform_composition,
            }
            
            snapshot_data = {
                'scope': 'platform',
                'ecosystem_id': None,
                'snapshot_at': datetime.now(timezone.utc),
                'generation_time_ms': generation_time_ms,
                'dashboard_data': dashboard_data
            }
            
            logger.info(f"Platform snapshot generated in {generation_time_ms}ms")
            return snapshot_data
            
        except Exception as e:
            logger.error(f"Error generating platform snapshot: {e}", exc_info=True)
            raise
    
    def generate_ecosystem_snapshot(self, ecosystem_id: int, windows: Optional[Sequence[str]] = None) -> Dict[str, Any]:
        """
        Generate a complete ecosystem dashboard snapshot.
        
        Similar to platform snapshot but scoped to a single ecosystem.
        """
        start_time = time.time()
        
        try:
            logger.info(f"Generating ecosystem {ecosystem_id} dashboard snapshot...")
            normalized_windows = self._normalize_windows(windows)
            
            # Get ecosystem
            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not ecosystem:
                raise ValueError(f"Ecosystem {ecosystem_id} not found")
            
            # 1. Ecosystem stats (using ecosystem-specific queries)
            try:
                # Use basic database queries for ecosystem stats
                from modules.models import UserEcosystemMembership
                from sqlalchemy import func
                
                # Count members
                member_count = self.db.query(User).join(
                    UserEcosystemMembership
                ).filter(UserEcosystemMembership.ecosystem_id == ecosystem_id).count()
                
                # Count REAL messages (real_message_filter) — debris-excluded,
                # matching the listener-maintained Conversation.message_count.
                total_messages = self.db.query(Message).join(Conversation).filter(
                    Conversation.ecosystem_id == ecosystem_id,
                    real_message_filter(),
                ).count()
                
                # Count tasks
                task_count = self.db.query(Task).filter(Task.ecosystem_id == ecosystem_id).count()
                completed_tasks = self.db.query(Task).filter(
                    Task.ecosystem_id == ecosystem_id,
                    Task.status == 'completed'
                ).count()
                
                ecosystem_stats = {
                    'total_agents': self.db.query(Agent).filter(Agent.ecosystem_id == ecosystem_id).count(),
                    'total_conversations': self.db.query(Conversation).filter(Conversation.ecosystem_id == ecosystem_id).count(),
                    'total_members': member_count,
                    'total_users': member_count,  # Backward compat
                    'total_messages': total_messages,
                    'task_count': task_count,
                    'completed_tasks': completed_tasks
                }
            except Exception as e:
                logger.warning(f"Could not get ecosystem stats: {e}")
                ecosystem_stats = {
                    'total_agents': 0,
                    'total_conversations': 0,
                    'total_members': 0,
                    'total_users': 0,
                    'total_messages': 0,
                    'task_count': 0,
                    'completed_tasks': 0
                }
            
            # 2-6. Analytics services (windowed) - store per timeRange; keep 7d as legacy top-level keys
            workflow_stats_by_window: Dict[str, Any] = {}
            tool_stats_by_window: Dict[str, Any] = {}
            rag_stats_by_window: Dict[str, Any] = {}
            storage_stats_by_window: Dict[str, Any] = {}
            email_stats_by_window: Dict[str, Any] = {}
            prompt_metrics_by_window: Dict[str, Any] = {}

            workflow_service = WorkflowDataService(self.db, ecosystem_id=ecosystem_id)
            tool_service = ToolDataService(self.db, ecosystem_id=ecosystem_id)
            rag_service = RagDataService(self.db, ecosystem_id=ecosystem_id)
            storage_service = StorageDataService(self.db, ecosystem_id=ecosystem_id)
            email_service = EmailDataService(self.db, ecosystem_id=ecosystem_id)

            for w in normalized_windows:
                try:
                    workflow_stats_by_window[w] = workflow_service.get_all_stats(time_range=w)
                except Exception as e:
                    logger.warning("Could not get ecosystem workflow stats (%s): %s", w, e)
                    workflow_stats_by_window[w] = None
                try:
                    tool_stats_by_window[w] = tool_service.get_all_stats(time_range=w)
                except Exception as e:
                    logger.warning("Could not get ecosystem tool stats (%s): %s", w, e)
                    tool_stats_by_window[w] = None
                try:
                    rag_stats_by_window[w] = rag_service.get_all_stats(time_range=w)
                except Exception as e:
                    logger.warning("Could not get ecosystem RAG stats (%s): %s", w, e)
                    rag_stats_by_window[w] = None
                try:
                    storage_stats_by_window[w] = storage_service.get_all_stats(time_range=w)
                except Exception as e:
                    logger.warning("Could not get ecosystem storage stats (%s): %s", w, e)
                    storage_stats_by_window[w] = None
                try:
                    email_stats_by_window[w] = email_service.get_all_stats(time_range=w)
                except Exception as e:
                    logger.warning("Could not get ecosystem email stats (%s): %s", w, e)
                    email_stats_by_window[w] = None
                try:
                    prompt_metrics_by_window[w] = self._aggregate_prompt_metrics(
                        scope="ecosystem",
                        ecosystem_id=ecosystem_id,
                        time_range=w,
                    )
                except Exception as e:
                    logger.warning("Could not get ecosystem prompt metrics (%s): %s", w, e)
                    prompt_metrics_by_window[w] = None

            workflow_stats = workflow_stats_by_window.get("7d")
            tool_stats = tool_stats_by_window.get("7d")
            rag_stats = rag_stats_by_window.get("7d")
            storage_stats = storage_stats_by_window.get("7d")
            email_stats = email_stats_by_window.get("7d")
            prompt_metrics = prompt_metrics_by_window.get("7d")

            # 7. Popular agents (ecosystem-scoped)
            try:
                from sqlalchemy import func
                popular_agents_query = self.db.query(
                    Agent.id.label('agent_id'),
                    Agent.name.label('agent_name'),
                    Agent.ecosystem_id,
                    func.count(Conversation.id).label('conversation_count')
                ).outerjoin(Conversation, Agent.id == Conversation.agent_id
                ).filter(Agent.ecosystem_id == ecosystem_id
                ).group_by(
                    Agent.id, Agent.name, Agent.ecosystem_id
                ).order_by(
                    func.count(Conversation.id).desc()
                ).limit(10).all()
                
                popular_agents = [
                    {
                        'agent_id': agent.agent_id,
                        'agent_name': agent.agent_name,
                        'ecosystem_id': agent.ecosystem_id,
                        'conversation_count': agent.conversation_count
                    }
                    for agent in popular_agents_query
                ]
            except Exception as e:
                logger.warning(f"Could not get ecosystem popular agents: {e}")
                popular_agents = []
            
            # 8. Recent conversations (ecosystem-scoped)
            try:
                from sqlalchemy import desc
                recent_conversations_query = self.db.query(
                    Conversation.id,
                    Conversation.title,
                    Conversation.message_count,
                    Conversation.created_at,
                    Conversation.updated_at,
                    Agent.name.label('agent_name'),
                    Agent.slug.label('agent_slug'),
                    User.username.label('created_by_username')
                ).join(Agent, Conversation.agent_id == Agent.id)\
                .outerjoin(User, Conversation.created_by_user_id == User.id)\
                .filter(Conversation.ecosystem_id == ecosystem_id)\
                .order_by(desc(Conversation.updated_at))\
                .limit(10)\
                .all()
                
                recent_conversations = [
                    {
                        'conversation_id': conv.id,
                        'title': conv.title or f'Conversation {conv.id}',
                        'message_count': conv.message_count,
                        'agent_name': conv.agent_name,
                        'agent_slug': conv.agent_slug,
                        'created_by': conv.created_by_username or 'System',
                        'created_at': conv.created_at.isoformat() if conv.created_at else None,
                        'updated_at': conv.updated_at.isoformat() if conv.updated_at else None
                    }
                    for conv in recent_conversations_query
                ]
            except Exception as e:
                logger.warning(f"Could not get recent conversations: {e}")
                recent_conversations = []
            
            # 9. Expensive conversations (ecosystem-scoped, windowed)
            expensive_conversations_by_window: Dict[str, Any] = {}
            try:
                costs_service = DashboardCostsService(self.db)
                for w in normalized_windows:
                    try:
                        expensive_conversations_by_window[w] = costs_service.get_expensive_conversations(
                            scope="ecosystem",
                            ecosystem_id=ecosystem_id,
                            time_range=w,
                            limit=10,
                        )
                    except Exception as e:
                        logger.warning("Could not get ecosystem expensive conversations (%s): %s", w, e)
                        expensive_conversations_by_window[w] = []
                expensive_conversations = expensive_conversations_by_window.get("7d", [])
            except Exception as e:
                logger.warning("Could not get ecosystem expensive conversations: %s", e)
                expensive_conversations_by_window = {}
                expensive_conversations = []

            # 10. Costs (ecosystem scope, gold standard)
            try:
                costs_service = DashboardCostsService(self.db)
                costs = costs_service.get_costs(scope="ecosystem", ecosystem_id=ecosystem_id, time_range="7d")
                # Add extended token metrics (reasoning, cache, retry, context tokens)
                try:
                    costs["extended_tokens"] = costs_service.get_extended_token_metrics(
                        scope="ecosystem", ecosystem_id=ecosystem_id, time_range="7d"
                    )
                except Exception as ext_e:
                    logger.warning(f"Could not get ecosystem extended token metrics: {ext_e}")
                    costs["extended_tokens"] = None
            except Exception as e:
                logger.warning(f"Could not get ecosystem dashboard costs: {e}")
                costs = {
                    "total_cost": 0.0,
                    "cost_by_provider": {},
                    "cost_by_agent": {},
                    "known_cost_usd": 0.0,
                    "unknown_cost_count": 0,
                    "unknown_units_by_type": {},
                    "extended_tokens": None,
                    "time_range": "7d",
                    "error": str(e),
                    "calculated_at": datetime.now(timezone.utc).isoformat(),
                }
            
            generation_time_ms = int((time.time() - start_time) * 1000)

            meta_v2 = {
                "schemaVersion": "2",
                "scope": "ecosystem",
                "ecosystemId": ecosystem_id,
                "generatedAt": datetime.now(timezone.utc).isoformat(),
                "dataCutoffAt": datetime.now(timezone.utc).isoformat(),
                "windows": {
                    "supported": normalized_windows,
                    "default": "7d" if "7d" in normalized_windows else (normalized_windows[0] if normalized_windows else "7d"),
                },
            }
            counts_v2 = self._build_counts(scope="ecosystem", ecosystem_id=ecosystem_id)
            activity_by_window = {w: self._build_windowed_activity(scope="ecosystem", ecosystem_id=ecosystem_id, time_range=w) for w in normalized_windows}
            costs_by_window = {}
            for w in normalized_windows:
                try:
                    window_costs = costs_service.get_costs(scope="ecosystem", ecosystem_id=ecosystem_id, time_range=w)
                    # Add extended token metrics for each window
                    try:
                        window_costs["extended_tokens"] = costs_service.get_extended_token_metrics(
                            scope="ecosystem", ecosystem_id=ecosystem_id, time_range=w
                        )
                    except Exception as ext_e:
                        logger.debug(f"Could not get ecosystem extended token metrics for window {w}: {ext_e}")
                        window_costs["extended_tokens"] = None
                    costs_by_window[w] = window_costs
                except Exception as e:
                    costs_by_window[w] = {"error": str(e), "time_range": w, "extended_tokens": None}

            # Use camelCase for JavaScript/TypeScript compatibility
            dashboard_data = {
                "meta": meta_v2,
                "counts": counts_v2,
                "activityByWindow": activity_by_window,
                "costsByWindow": costs_by_window,
                "workflowStatsByWindow": workflow_stats_by_window,
                "toolStatsByWindow": tool_stats_by_window,
                "ragStatsByWindow": rag_stats_by_window,
                "storageStatsByWindow": storage_stats_by_window,
                "emailStatsByWindow": email_stats_by_window,
                "expensiveConversationsByWindow": expensive_conversations_by_window,
                "promptMetricsByWindow": prompt_metrics_by_window,
                'stats': ecosystem_stats,
                'workflowStats': workflow_stats,
                'toolStats': tool_stats,
                'ragStats': rag_stats,
                'storageStats': storage_stats,
                'emailStats': email_stats,
                'promptMetrics': prompt_metrics,
                'costs': costs,
                'popularAgents': popular_agents,
                'recentConversations': recent_conversations,
                'expensiveConversations': expensive_conversations,
                # Integrity summary (latest report)
                "integrity": self._get_integrity_summary(scope="ecosystem", ecosystem_id=ecosystem_id),
            }
            
            snapshot_data = {
                'scope': 'ecosystem',
                'ecosystem_id': ecosystem_id,
                'snapshot_at': datetime.now(timezone.utc),
                'generation_time_ms': generation_time_ms,
                'dashboard_data': dashboard_data
            }
            
            logger.info(f"Ecosystem {ecosystem_id} snapshot generated in {generation_time_ms}ms")
            return snapshot_data
            
        except Exception as e:
            logger.error(f"Error generating ecosystem {ecosystem_id} snapshot: {e}", exc_info=True)
            raise
    
    def _convert_decimals(self, obj):
        """Recursively convert Decimal objects to float for JSON serialization."""
        from decimal import Decimal
        
        if isinstance(obj, Decimal):
            return float(obj)
        elif isinstance(obj, dict):
            return {k: self._convert_decimals(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [self._convert_decimals(item) for item in obj]
        return obj
    
    def save_snapshot(self, snapshot_data: Dict[str, Any]) -> DashboardSnapshot:
        """
        Save a snapshot to the database.
        
        Args:
            snapshot_data: Dict containing scope, ecosystem_id, snapshot_at, 
                          generation_time_ms, and dashboard_data
        
        Returns:
            DashboardSnapshot: The saved snapshot record
        """
        try:
            # Convert Decimal objects to float for JSON serialization
            serializable_data = self._convert_decimals(snapshot_data)
            
            snapshot = DashboardSnapshot(**serializable_data)
            self.db.add(snapshot)
            self.db.commit()
            self.db.refresh(snapshot)
            
            logger.info(f"Saved {snapshot.scope} snapshot (ID: {snapshot.id}, generation: {snapshot.generation_time_ms}ms)")
            return snapshot
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"Error saving snapshot: {e}", exc_info=True)
            raise
    
    def get_latest_snapshot(
        self, 
        scope: str = 'platform', 
        ecosystem_id: Optional[int] = None
    ) -> Optional[DashboardSnapshot]:
        """
        Get the most recent snapshot for a given scope.
        
        Args:
            scope: 'platform' or 'ecosystem'
            ecosystem_id: Required if scope='ecosystem'
        
        Returns:
            DashboardSnapshot or None if no snapshot exists
        """
        try:
            query = self.db.query(DashboardSnapshot).filter(
                DashboardSnapshot.scope == scope
            )
            
            if scope == 'ecosystem' and ecosystem_id:
                query = query.filter(DashboardSnapshot.ecosystem_id == ecosystem_id)
            
            snapshot = query.order_by(DashboardSnapshot.snapshot_at.desc()).first()
            
            if snapshot:
                logger.debug(f"Retrieved {scope} snapshot (ID: {snapshot.id}, age: {datetime.now(timezone.utc) - snapshot.snapshot_at})")
            else:
                logger.warning(f"No {scope} snapshot found (ecosystem_id={ecosystem_id})")
            
            return snapshot
            
        except Exception as e:
            logger.error(f"Error retrieving snapshot: {e}", exc_info=True)
            return None
    
    def cleanup_old_snapshots(self, keep_last_n: int = 100):
        """
        Delete old snapshots, keeping only the most recent N per scope/ecosystem.
        
        Args:
            keep_last_n: Number of snapshots to keep per (scope, ecosystem_id) combination
        """
        try:
            # Get distinct (scope, ecosystem_id) combinations
            combinations = self.db.query(
                DashboardSnapshot.scope,
                DashboardSnapshot.ecosystem_id
            ).distinct().all()
            
            deleted_count = 0
            
            for scope, ecosystem_id in combinations:
                # Get IDs of snapshots to keep (most recent N)
                keep_ids_query = self.db.query(DashboardSnapshot.id).filter(
                    DashboardSnapshot.scope == scope,
                    DashboardSnapshot.ecosystem_id == ecosystem_id
                ).order_by(DashboardSnapshot.snapshot_at.desc()).limit(keep_last_n)
                
                keep_ids = [row.id for row in keep_ids_query.all()]
                
                # Delete older snapshots
                delete_count = self.db.query(DashboardSnapshot).filter(
                    DashboardSnapshot.scope == scope,
                    DashboardSnapshot.ecosystem_id == ecosystem_id,
                    ~DashboardSnapshot.id.in_(keep_ids)
                ).delete(synchronize_session=False)
                
                deleted_count += delete_count
            
            self.db.commit()
            
            if deleted_count > 0:
                logger.info(f"Cleaned up {deleted_count} old snapshots (kept last {keep_last_n} per scope/ecosystem)")
            
            return deleted_count
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"Error cleaning up old snapshots: {e}", exc_info=True)
            return 0

