# modules/api/public_helpers/stats.py
"""
Stats helper functions for the public API.

Extracted from public.py for better modularity.
These functions compute memory, project, org, and extended metrics.
"""

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session
from sqlalchemy import func, case, and_, or_, desc
from typing import Optional, Dict, Any, List
import logging
from datetime import datetime, timezone, timedelta
from croniter import croniter

from modules.database import get_db
from modules.models import (
    # Memory metrics
    AgentMemory, MemoryExtractionTracking,
    # Project metrics
    InternalProject, InternalIssue, InternalIssueComment, ProjectProvider,
    # Org metrics
    OrgRole, OrgRoleInstall, OrgRoleAssignment,
    # Extended metrics
    VoiceSession, PhoneMessage, FederatedPeer, FederatedInvocationTrace,
    UnifiedCostRecord, DegradationState, ActivityPubActor, ActivityPubFollower,
    EcosystemAPIKey, ProviderCircuitBreaker,
)
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.services.org_structure_service import OrgStructureService
from modules.services.metrics import (
    CostMetricsCollector,
    FederationMetricsCollector,
    HealthMetricsCollector,
    VoiceMetricsCollector,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["public-stats"])


def _mark_metric_status(payload: dict, available: bool, error: Optional[str] = None) -> dict:
    """Attach explicit availability metadata without changing existing keys."""
    payload["available"] = available
    payload["error"] = error
    return payload


# ---------------------------------------------------------------------------
# Stats Helper Functions
# ---------------------------------------------------------------------------

def _get_stats_memory_metrics(db: Session, logger) -> dict:
    """
    Get memory metrics for platform stats.
    Returns memory breakdown by entity type, category, tier, and extraction tracking.
    """
    # Platform-wide cross-tenant aggregate. The request session is the
    # RLS-restricted `laborforge_app` role carrying NO tenant context, so every
    # AgentMemory / MemoryExtractionTracking query below fail-closes to zero rows
    # (the /stats page showed memory.total=0 while the snapshot path saw the real
    # 261). Run against the admin (BYPASSRLS) session so the platform totals are
    # correct, then always close it.
    from modules.database import AdminSessionLocal
    admin_db = AdminSessionLocal()
    db = admin_db
    try:
        # Core memory metrics with conditional aggregation
        memory_metrics = db.query(
            func.count(AgentMemory.id).label('total'),
            # By entity type
            func.count(case((AgentMemory.entity_type == 'user', 1))).label('user_memories'),
            func.count(case((AgentMemory.entity_type == 'agent', 1))).label('agent_memories'),
            func.count(case((AgentMemory.entity_type == 'ecosystem', 1))).label('ecosystem_memories'),
            # By memory category
            func.count(case((AgentMemory.memory_category == 'facts', 1))).label('facts'),
            func.count(case((AgentMemory.memory_category == 'preferences', 1))).label('preferences'),
            func.count(case((AgentMemory.memory_category == 'context', 1))).label('context'),
            func.count(case((AgentMemory.memory_category == 'goals', 1))).label('goals'),
            # By memory tier
            func.count(case((AgentMemory.tier == 'working', 1))).label('tier_working'),
            func.count(case((AgentMemory.tier == 'recent', 1))).label('tier_recent'),
            func.count(case((AgentMemory.tier == 'archival', 1))).label('tier_archival'),
            func.count(case((AgentMemory.tier == 'dormant', 1))).label('tier_dormant'),
            # Importance distribution
            func.count(case((AgentMemory.importance_score >= 0.7, 1))).label('high_importance'),
            func.count(case((AgentMemory.importance_score <= 0.3, 1))).label('low_importance'),
            func.avg(AgentMemory.importance_score).label('avg_importance'),
            # Access patterns
            func.avg(AgentMemory.accessed_count).label('avg_access_count'),
            func.count(case((AgentMemory.accessed_count == 0, 1))).label('never_accessed'),
            # Embedding status
            func.count(case((
                (AgentMemory.embedding != None)
                | (AgentMemory.embedding_1024 != None)
                | (AgentMemory.embedding_1536 != None), 1))).label('with_embeddings'),
        ).first()

        memories_total = int(memory_metrics.total or 0) if memory_metrics else 0
        memories_user = int(memory_metrics.user_memories or 0) if memory_metrics else 0
        memories_agent = int(memory_metrics.agent_memories or 0) if memory_metrics else 0
        memories_ecosystem = int(memory_metrics.ecosystem_memories or 0) if memory_metrics else 0

        # By category
        memories_facts = int(memory_metrics.facts or 0) if memory_metrics else 0
        memories_preferences = int(memory_metrics.preferences or 0) if memory_metrics else 0
        memories_context = int(memory_metrics.context or 0) if memory_metrics else 0
        memories_goals = int(memory_metrics.goals or 0) if memory_metrics else 0

        # Build category dict (only non-zero)
        cat_mapping = {'facts': memories_facts, 'preferences': memories_preferences, 'context': memories_context, 'goals': memories_goals}
        memories_by_category = {k: v for k, v in cat_mapping.items() if v > 0}

        # By tier
        memories_tier_working = int(memory_metrics.tier_working or 0) if memory_metrics else 0
        memories_tier_recent = int(memory_metrics.tier_recent or 0) if memory_metrics else 0
        memories_tier_archival = int(memory_metrics.tier_archival or 0) if memory_metrics else 0
        memories_tier_dormant = int(memory_metrics.tier_dormant or 0) if memory_metrics else 0

        # Build tier dict (only non-zero)
        tier_mapping = {'working': memories_tier_working, 'recent': memories_tier_recent, 'archival': memories_tier_archival, 'dormant': memories_tier_dormant}
        memories_by_tier = {k: v for k, v in tier_mapping.items() if v > 0}

        # Importance metrics
        memories_high_importance = int(memory_metrics.high_importance or 0) if memory_metrics else 0
        memories_low_importance = int(memory_metrics.low_importance or 0) if memory_metrics else 0
        memories_avg_importance = round(float(memory_metrics.avg_importance or 0), 2) if memory_metrics and memory_metrics.avg_importance else 0.0

        # Access patterns
        memories_avg_access_count = round(float(memory_metrics.avg_access_count or 0), 1) if memory_metrics and memory_metrics.avg_access_count else 0.0
        memories_never_accessed = int(memory_metrics.never_accessed or 0) if memory_metrics else 0
        memories_with_embeddings = int(memory_metrics.with_embeddings or 0) if memory_metrics else 0

        # Temporal metrics
        day_ago = datetime.now(timezone.utc) - timedelta(hours=24)
        week_ago = datetime.now(timezone.utc) - timedelta(days=7)

        memory_temporal = db.query(
            func.count(case((AgentMemory.created_at >= day_ago, 1))).label('last_24h'),
            func.count(case((AgentMemory.created_at >= week_ago, 1))).label('last_7d'),
        ).first()

        memories_last_24h = int(memory_temporal.last_24h or 0) if memory_temporal else 0
        memories_last_7d = int(memory_temporal.last_7d or 0) if memory_temporal else 0

        # Memory extraction tracking metrics
        extraction_metrics = db.query(
            func.count(MemoryExtractionTracking.id).label('total'),
            func.count(case((MemoryExtractionTracking.extraction_status == 'pending', 1))).label('pending'),
            func.count(case((MemoryExtractionTracking.extraction_status == 'completed', 1))).label('completed'),
            func.count(case((MemoryExtractionTracking.extraction_status == 'failed', 1))).label('failed'),
            func.sum(MemoryExtractionTracking.messages_since_extraction).label('messages_pending'),
            func.sum(MemoryExtractionTracking.error_count).label('total_errors'),
        ).first()

        extraction_conversations_tracked = int(extraction_metrics.total or 0) if extraction_metrics else 0
        extraction_pending = int(extraction_metrics.pending or 0) if extraction_metrics else 0
        extraction_completed = int(extraction_metrics.completed or 0) if extraction_metrics else 0
        extraction_failed = int(extraction_metrics.failed or 0) if extraction_metrics else 0
        extraction_messages_pending = int(extraction_metrics.messages_pending or 0) if extraction_metrics else 0
        extraction_total_errors = int(extraction_metrics.total_errors or 0) if extraction_metrics else 0

        # Unique agents with memories
        unique_agents_with_memories = db.query(func.count(func.distinct(AgentMemory.entity_id))).filter(
            AgentMemory.entity_type == 'agent'
        ).scalar() or 0

        return {
            "memories_total": memories_total,
            "memories_user": memories_user,
            "memories_agent": memories_agent,
            "memories_ecosystem": memories_ecosystem,
            "memories_by_category": memories_by_category,
            "memories_by_tier": memories_by_tier,
            "memories_high_importance": memories_high_importance,
            "memories_low_importance": memories_low_importance,
            "memories_avg_importance": memories_avg_importance,
            "memories_avg_access_count": memories_avg_access_count,
            "memories_never_accessed": memories_never_accessed,
            "memories_with_embeddings": memories_with_embeddings,
            "memories_last_24h": memories_last_24h,
            "memories_last_7d": memories_last_7d,
            "extraction_conversations_tracked": extraction_conversations_tracked,
            "extraction_pending": extraction_pending,
            "extraction_completed": extraction_completed,
            "extraction_failed": extraction_failed,
            "extraction_messages_pending": extraction_messages_pending,
            "extraction_total_errors": extraction_total_errors,
            "unique_agents_with_memories": unique_agents_with_memories,
            "available": True,
            "error": None,
            "source": "live",
            "memory_metrics_available": True,
            "memory_metrics_error": None,
        }

    except Exception as e:
        logger.warning(f"Failed to compute memory metrics: {e}")
        return {
            "memories_total": 0, "memories_user": 0, "memories_agent": 0, "memories_ecosystem": 0,
            "memories_by_category": {}, "memories_by_tier": {},
            "memories_high_importance": 0, "memories_low_importance": 0, "memories_avg_importance": 0.0,
            "memories_avg_access_count": 0.0, "memories_never_accessed": 0, "memories_with_embeddings": 0,
            "memories_last_24h": 0, "memories_last_7d": 0,
            "extraction_conversations_tracked": 0, "extraction_pending": 0, "extraction_completed": 0,
            "extraction_failed": 0, "extraction_messages_pending": 0, "extraction_total_errors": 0,
            "unique_agents_with_memories": 0,
            "available": False,
            "error": str(e),
            "source": "live",
            "memory_metrics_available": False,
            "memory_metrics_error": str(e),
        }
    finally:
        admin_db.close()


def _get_stats_project_metrics(db: Session, logger) -> dict:
    """
    Get project and issue metrics for platform stats.
    Returns projects, issues breakdown by status/priority, and temporal metrics.
    """
    try:
        # Total active projects
        projects_total = db.query(func.count(InternalProject.id)).filter(
            InternalProject.is_archived == False
        ).scalar() or 0

        # Projects by visibility
        projects_public = db.query(func.count(InternalProject.id)).filter(
            InternalProject.is_archived == False,
            InternalProject.visibility == 'public'
        ).scalar() or 0
        projects_private = db.query(func.count(InternalProject.id)).filter(
            InternalProject.is_archived == False,
            InternalProject.visibility == 'private'
        ).scalar() or 0

        # Issue metrics with conditional aggregation
        issue_metrics = db.query(
            func.count(InternalIssue.id).label('total'),
            # By status
            func.count(case((InternalIssue.status == 'backlog', 1))).label('backlog'),
            func.count(case((InternalIssue.status == 'todo', 1))).label('todo'),
            func.count(case((InternalIssue.status == 'in_progress', 1))).label('in_progress'),
            func.count(case((InternalIssue.status == 'in_review', 1))).label('in_review'),
            func.count(case((InternalIssue.status == 'done', 1))).label('done'),
            func.count(case((InternalIssue.status == 'cancelled', 1))).label('cancelled'),
            # By priority
            func.count(case((InternalIssue.priority == 'urgent', 1))).label('urgent'),
            func.count(case((InternalIssue.priority == 'high', 1))).label('high'),
            func.count(case((InternalIssue.priority == 'medium', 1))).label('medium'),
            func.count(case((InternalIssue.priority == 'low', 1))).label('low'),
            # Overdue issues
            func.count(case((and_(
                InternalIssue.due_date != None,
                InternalIssue.due_date < datetime.now(timezone.utc),
                InternalIssue.status.notin_(['done', 'cancelled'])
            ), 1))).label('overdue'),
        ).first()

        issues_total = int(issue_metrics.total or 0) if issue_metrics else 0
        issues_backlog = int(issue_metrics.backlog or 0) if issue_metrics else 0
        issues_in_progress = (
            int(issue_metrics.todo or 0)
            + int(issue_metrics.in_progress or 0)
            + int(issue_metrics.in_review or 0)
        ) if issue_metrics else 0

        # Build issues by status dict (only non-zero)
        issues_by_status = {}
        if issue_metrics:
            status_mapping = {
                'backlog': int(issue_metrics.backlog or 0),
                'todo': int(issue_metrics.todo or 0),
                'in_progress': int(issue_metrics.in_progress or 0),
                'in_review': int(issue_metrics.in_review or 0),
                'done': int(issue_metrics.done or 0),
                'cancelled': int(issue_metrics.cancelled or 0),
            }
            issues_by_status = {k: v for k, v in status_mapping.items() if v > 0}

        # Open vs closed
        issues_open = sum([
            int(issue_metrics.backlog or 0),
            int(issue_metrics.todo or 0),
            int(issue_metrics.in_progress or 0),
            int(issue_metrics.in_review or 0),
        ]) if issue_metrics else 0
        issues_closed = int(issue_metrics.done or 0) + int(issue_metrics.cancelled or 0) if issue_metrics else 0
        issues_overdue = int(issue_metrics.overdue or 0) if issue_metrics else 0

        # Build issues by priority dict (only non-zero)
        issues_by_priority = {}
        if issue_metrics:
            priority_mapping = {
                'urgent': int(issue_metrics.urgent or 0),
                'high': int(issue_metrics.high or 0),
                'medium': int(issue_metrics.medium or 0),
                'low': int(issue_metrics.low or 0),
            }
            issues_by_priority = {k: v for k, v in priority_mapping.items() if v > 0}

        # Issue comments
        issue_comments = db.query(func.count(InternalIssueComment.id)).scalar() or 0

        # Temporal metrics - issues created in last 24h and 7d
        day_ago = datetime.now(timezone.utc) - timedelta(hours=24)
        week_ago = datetime.now(timezone.utc) - timedelta(days=7)

        issue_temporal = db.query(
            func.count(case((InternalIssue.created_at >= day_ago, 1))).label('last_24h'),
            func.count(case((InternalIssue.created_at >= week_ago, 1))).label('last_7d'),
            func.count(case((and_(InternalIssue.status == 'done', InternalIssue.updated_at >= day_ago), 1))).label('completed_24h'),
            func.count(case((and_(InternalIssue.status == 'done', InternalIssue.updated_at >= week_ago), 1))).label('completed_7d'),
        ).first()

        issues_created_24h = int(issue_temporal.last_24h or 0) if issue_temporal else 0
        issues_created_7d = int(issue_temporal.last_7d or 0) if issue_temporal else 0
        issues_completed_24h = int(issue_temporal.completed_24h or 0) if issue_temporal else 0
        issues_completed_7d = int(issue_temporal.completed_7d or 0) if issue_temporal else 0

        # Project providers (configured integrations)
        providers_total = db.query(func.count(ProjectProvider.id)).filter(
            ProjectProvider.is_active == True
        ).scalar() or 0
        providers_connected = db.query(func.count(ProjectProvider.id)).filter(
            ProjectProvider.is_active == True,
            ProjectProvider.oauth_status.in_(["authenticated", "connected", "not_required"])
        ).scalar() or 0

        return {
            "projects_total": projects_total,
            "projects_public": projects_public,
            "projects_private": projects_private,
            "issues_total": issues_total,
            "issues_backlog": issues_backlog,
            "issues_in_progress": issues_in_progress,
            "issues_by_status": issues_by_status,
            "issues_open": issues_open,
            "issues_closed": issues_closed,
            "issues_overdue": issues_overdue,
            "issues_by_priority": issues_by_priority,
            "issue_comments": issue_comments,
            "issues_created_24h": issues_created_24h,
            "issues_created_7d": issues_created_7d,
            "issues_completed_24h": issues_completed_24h,
            "issues_completed_7d": issues_completed_7d,
            "providers_total": providers_total,
            "providers_connected": providers_connected,
            "available": True,
            "error": None,
            "source": "live",
            "project_metrics_available": True,
            "project_metrics_error": None,
        }

    except Exception as e:
        logger.warning(f"Failed to compute project metrics: {e}")
        return {
            "projects_total": 0, "projects_public": 0, "projects_private": 0,
            "issues_total": 0, "issues_by_status": {}, "issues_open": 0, "issues_closed": 0,
            "issues_backlog": 0, "issues_in_progress": 0, "issues_overdue": 0, "issues_by_priority": {}, "issue_comments": 0,
            "issues_created_24h": 0, "issues_created_7d": 0,
            "issues_completed_24h": 0, "issues_completed_7d": 0,
            "providers_total": 0, "providers_connected": 0,
            "available": False,
            "error": str(e),
            "source": "live",
            "project_metrics_available": False,
            "project_metrics_error": str(e),
        }


def _get_stats_org_metrics(db: Session, logger) -> dict:
    """
    Get organizational structure metrics for platform stats.
    Returns roles by scope/layer, assignments, and coverage metrics.
    """
    try:
        result = OrgStructureService(db).get_platform_org_metrics()
        result["available"] = True
        result["error"] = None
        result["source"] = "live"
        result["org_metrics_available"] = True
        result["org_metrics_error"] = None
        return result

    except Exception as e:
        logger.warning(f"Failed to compute org structure metrics: {e}")
        return {
            "org_roles_total": 0, "org_roles_platform": 0, "org_roles_ecosystem": 0,
            "org_roles_strategic": 0, "org_roles_tactical": 0, "org_roles_reactive": 0,
            "org_role_installs": 0, "org_role_assignments": 0, "org_agents_with_roles": 0,
            "org_primary_assignments": 0, "org_backup_assignments": 0,
            "org_filled_roles": 0, "org_covered_roles": 0, "org_understaffed_roles": 0,
            "org_vacant_roles": 0, "org_coverage_percent": 0.0, "org_fill_percent": 0.0,
            "org_active_delegations": 0,
            "available": False,
            "error": str(e),
            "source": "live",
            "org_metrics_available": False,
            "org_metrics_error": str(e),
        }


def _get_live_public_cost_metrics(db: Session) -> Dict[str, Any]:
    """Canonical UCR-based cost metrics for public /status (always live)."""
    from modules.services.public_cost_metrics_service import (
        build_public_cost_metrics,
        is_platform_public_cost_visible,
        unavailable_public_cost_payload,
    )

    if not is_platform_public_cost_visible(db):
        return unavailable_public_cost_payload()

    try:
        metrics = build_public_cost_metrics(db)
        return _mark_metric_status(metrics, True)
    except Exception as e:
        logger.warning("Failed to compute public cost metrics: %s", e)
        payload = _mark_metric_status({}, False, str(e))
        payload["source"] = "live"
        return payload


def _get_extended_metrics_for_public(db: Session) -> dict:
    """Get extended metrics for public stats; costs always from UCR ledger."""
    collector_specs = {
        "voice": VoiceMetricsCollector(db),
        "federation": FederationMetricsCollector(db),
        "providerHealth": HealthMetricsCollector(db),
    }
    result: Dict[str, Dict[str, Any]] = {}

    for key, collector in collector_specs.items():
        try:
            full_metrics = collector.collect(time_range="24h")
            public_metrics = collector.get_public_metrics(full_metrics)
            result[key] = _mark_metric_status(public_metrics, True)
            result[key]["source"] = "live"
        except Exception as e:
            logger.warning("Failed to compute %s metrics: %s", key, e)
            result[key] = _mark_metric_status({}, False, str(e))
            result[key]["source"] = "live"

    costs = _get_live_public_cost_metrics(db)
    costs["source"] = "live"
    result["costs"] = costs

    return result
