# modules/api/public/status.py
"""Platform stats, status snapshots, diagnostics, and health endpoints."""

import hashlib
import json
import logging
import os
from modules.redis_url import resolve_redis_url
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import and_, case, func, or_
from sqlalchemy.orm import Session

from modules.api.dependencies import get_current_user_optional
from modules.api.public.utils import (
    GENERIC_PUBLIC_ERROR,
    _build_safe_public_error,
    _utc_now_iso,
    _with_group_meta,
    logger,
)
from modules.services.integrity_check_classification import classify_integrity_check
from modules.cascading_config import CascadingConfigManager
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.database import get_db
from modules.middleware import rate_limit_public_endpoint
from modules.models import (
    Agent,
    Content,
    Conversation,
    DashboardSnapshot,
    Ecosystem,
    Message,
    Summary,
    SystemIntegrityReport,
    User,
)
from modules.services.platform_instance_service import PlatformInstanceService
from modules.utils import safe_image_url, safe_str
from modules.utils.public_base_url import get_public_base_url

from modules.api.public_helpers.stats import (
    _get_stats_memory_metrics,
    _get_stats_org_metrics,
    _get_stats_project_metrics,
    _get_extended_metrics_for_public as _get_live_extended_metrics_for_public,
)

_PUBLIC_STATUS_CACHE: Dict[str, Any] = {"ts": 0.0, "etag": "", "payload": None}
_PUBLIC_INSTANCE_META_CACHE: Dict[str, Any] = {"ts": 0.0, "base_url": None, "payload": None}
_DEPLOYMENT_DIAGNOSTICS_CACHE: Dict[str, Any] = {"ts": 0.0, "payload": None}


def _ecosystem_provider_has_usable_credentials(
    db: Session, ecosystem_id: int, provider: Optional[str]
) -> bool:
    """
    Whether the ecosystem can use this LLM provider (API key and/or custom endpoint in secrets).

    API keys imported from config/api_keys.yaml live in the unified secret store only; the legacy
    EcosystemAPIKey table is not populated by import_api_keys, so diagnostics must not rely on it.
    """
    if not provider:
        return False
    try:
        from modules.services.credential_service import UnifiedCredentialService

        creds = UnifiedCredentialService(db, ecosystem_id).get_provider_credentials(provider)
        if creds.is_configured:
            return True
        if creds.custom_endpoint:
            return True
        return False
    except Exception:
        return False


def _hash_etag(payload: Dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _sanitize_integrity_report(report: Optional[SystemIntegrityReport]) -> Optional[Dict[str, Any]]:
    if not report:
        return None
    try:
        summary = report.summary if isinstance(report.summary, dict) else {}
        checks_raw = report.checks if isinstance(report.checks, list) else []
        checks_out: List[Dict[str, Any]] = []
        for c in checks_raw:
            if c is None:
                continue
            if not isinstance(c, dict):
                if hasattr(c, "__dict__"):
                    c = dict(c.__dict__)
                else:
                    c = {"message": str(c), "status": "error"}
            details = c.get("details") if isinstance(c.get("details"), dict) else {}
            metadata = c.get("metadata") if isinstance(c.get("metadata"), dict) else {}
            classification = metadata.get("classification") if isinstance(metadata.get("classification"), dict) else None
            if not classification:
                classification = classify_integrity_check(
                    check_key=c.get("check_key"),
                    status=c.get("status"),
                    scope=report.scope,
                    details=details,
                    metadata=metadata,
                )
            checks_out.append(
                {
                    "check_key": c.get("check_key"),
                    "status": c.get("status"),
                    "message": c.get("message"),
                    "recommendations": c.get("recommendations") if isinstance(c.get("recommendations"), list) else [],
                    "classification": classification,
                }
            )
        if not summary and checks_out:
            counts = {"pass": 0, "warn": 0, "fail": 0, "error": 0}
            for check in checks_out:
                status = str(check.get("status") or "").lower()
                if status in counts:
                    counts[status] += 1
            summary = {
                "counts": counts,
                "total_checks": len(checks_out),
            }
        return {
            "status": report.status,
            "mode": report.mode,
            "scope": report.scope,
            "created_at": report.created_at.isoformat() if getattr(report, "created_at", None) else None,
            "summary": summary,
            "checks": checks_out,
            "public_status_effect": _summarize_integrity_public_effect(checks_out),
        }
    except Exception:
        return None


def _summarize_integrity_public_effect(checks: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Summarize classified integrity impact for public status derivation."""
    counts = {"unhealthy": 0, "degraded": 0, "attention": 0, "none": 0}
    blocking_checks: List[Dict[str, Any]] = []
    for check in checks or []:
        status = str(check.get("status") or "").lower()
        if status == "pass":
            continue
        classification = check.get("classification") if isinstance(check.get("classification"), dict) else {}
        effect = str(classification.get("status_effect") or "attention").lower()
        if effect not in counts:
            effect = "attention"
        counts[effect] += 1
        if effect in {"unhealthy", "degraded"}:
            blocking_checks.append(
                {
                    "check_key": check.get("check_key"),
                    "status": check.get("status"),
                    "status_effect": effect,
                    "impact": classification.get("impact"),
                    "recovery_mode": classification.get("recovery_mode"),
                    "message": check.get("message"),
                }
            )

    if counts["unhealthy"]:
        overall_effect = "unhealthy"
    elif counts["degraded"]:
        overall_effect = "degraded"
    elif counts["attention"]:
        overall_effect = "attention"
    else:
        overall_effect = "none"

    return {
        "overall_effect": overall_effect,
        "counts": counts,
        "blocking_checks": blocking_checks[:10],
    }


def _extract_public_dashboard_snapshot(snapshot: Optional[DashboardSnapshot]) -> Optional[Dict[str, Any]]:
    if not snapshot:
        return None
    try:
        data = snapshot.dashboard_data if isinstance(snapshot.dashboard_data, dict) else {}
        meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
        counts = data.get("counts") if isinstance(data.get("counts"), dict) else {}
        provider_details = data.get("provider_details") if isinstance(data.get("provider_details"), dict) else None
        integrity = data.get("integrity") if isinstance(data.get("integrity"), dict) else None
        # Keep only a small, public-safe subset (no provider creds, no host-level metrics).
        return {
            "snapshot_at": snapshot.snapshot_at.isoformat() if snapshot.snapshot_at else None,
            "generation_time_ms": snapshot.generation_time_ms,
            "meta": meta,
            "counts": counts,
            "provider_details": provider_details,
            "integrity_summary": integrity,
        }
    except Exception:
        return None


def _count_from_snapshot(counts: Dict[str, Any], key: str, default: int = 0) -> int:
    """Read integer counts from dashboard snapshots without trusting JSON shape."""
    try:
        return int(counts.get(key) or default)
    except Exception:
        return default


def _float_from_snapshot(counts: Dict[str, Any], key: str, default: float = 0.0) -> float:
    try:
        return float(counts.get(key) or default)
    except Exception:
        return default


def _dict_from_snapshot(counts: Dict[str, Any], key: str) -> Dict[str, Any]:
    value = counts.get(key)
    return value if isinstance(value, dict) else {}


def _list_from_snapshot(counts: Dict[str, Any], key: str) -> List[Any]:
    value = counts.get(key)
    return value if isinstance(value, list) else []


def _get_cached_public_instance_metadata(
    db: Session,
    *,
    public_base_url: str,
    ttl_seconds: int,
) -> Dict[str, Any]:
    now_ts = time.time()
    cached_payload = _PUBLIC_INSTANCE_META_CACHE.get("payload")
    cached_base_url = _PUBLIC_INSTANCE_META_CACHE.get("base_url")
    cached_ts = float(_PUBLIC_INSTANCE_META_CACHE.get("ts") or 0.0)
    if cached_payload and cached_base_url == public_base_url and (now_ts - cached_ts) < max(60, ttl_seconds):
        return cached_payload

    payload = PlatformInstanceService(db).get_public_instance_metadata(base_url=public_base_url)
    _PUBLIC_INSTANCE_META_CACHE["ts"] = now_ts
    _PUBLIC_INSTANCE_META_CACHE["base_url"] = public_base_url
    _PUBLIC_INSTANCE_META_CACHE["payload"] = payload
    return payload


def _build_public_platform_stats_from_snapshot(
    db: Session,
    snapshot: Optional[DashboardSnapshot],
) -> Optional[Dict[str, Any]]:
    """
    Build the public status stats payload from the scheduled dashboard snapshot.

    The public status page is meant to be a cheap read surface. Keep live
    aggregation as a fallback, but prefer the scheduled snapshot for /status so
    cold requests do not rescan many tables.
    """
    if not snapshot or not isinstance(snapshot.dashboard_data, dict):
        return None

    data = snapshot.dashboard_data
    counts = data.get("counts") if isinstance(data.get("counts"), dict) else {}
    if not counts:
        return None

    agents_total = _count_from_snapshot(counts, "agents_total")
    agents_enabled = _count_from_snapshot(counts, "agents_enabled")
    agents_disabled = _count_from_snapshot(counts, "agents_disabled", max(0, agents_total - agents_enabled))
    users_total = _count_from_snapshot(counts, "users_total")
    messages_total = _count_from_snapshot(counts, "messages_total")
    content_total = _count_from_snapshot(
        counts,
        "content_uploads_total",
        _count_from_snapshot(counts, "content_eligible_total"),
    )
    # toolCalls = actual executed tool calls (successful + failed), NOT the
    # count of registered tools. Sourcing this from tools_registered_total
    # mislabeled ~1,569 registered tools as "tool calls".
    tool_calls = (
        _count_from_snapshot(counts, "tool_calls_successful")
        + _count_from_snapshot(counts, "tool_calls_failed")
    )
    mcp_instances_total = _count_from_snapshot(counts, "mcp_instances_total")
    mcp_instances_healthy = _count_from_snapshot(counts, "mcp_instances_healthy")
    tasks_total = _count_from_snapshot(counts, "tasks_total")
    projects_total = _count_from_snapshot(counts, "projects_total")
    org_roles_total = _count_from_snapshot(counts, "org_roles_total")

    workflow_count = _count_from_snapshot(counts, "workflows_active", _count_from_snapshot(counts, "workflows_total"))
    memories_total = _count_from_snapshot(counts, "memories_total")
    ontology_entities = _count_from_snapshot(counts, "ontology_entities_total")
    ontology_relationships = _count_from_snapshot(counts, "ontology_relationships_total")

    stats: Dict[str, Any] = {
        "entities": _with_group_meta({
            "ecosystems": _count_from_snapshot(counts, "ecosystems_total"),
            "users": users_total,
            "agents": agents_total,
            "agentsTotal": agents_total,
            "agentsEnabled": agents_enabled,
            "agentsDisabled": agents_disabled,
            "usersTotal": users_total,
            "usersSuperuser": _count_from_snapshot(counts, "users_superuser"),
        }, source="snapshot", scope="platform"),
        "engagement": _with_group_meta({
            "conversations": _count_from_snapshot(counts, "conversations_total"),
            "messages": messages_total,
            "conversationsActive": _count_from_snapshot(counts, "conversations_active"),
            "conversationsArchived": _count_from_snapshot(counts, "conversations_archived"),
            "conversationsByType": _dict_from_snapshot(counts, "conversations_by_type"),
            "messagesFromUsers": _count_from_snapshot(counts, "messages_from_users"),
            "messagesFromAgents": _count_from_snapshot(counts, "messages_from_agents"),
            "messagesFromSystem": _count_from_snapshot(counts, "messages_from_system"),
            "conversationsLast24h": _count_from_snapshot(counts, "conversations_last_24h"),
            "conversationsLast7d": _count_from_snapshot(counts, "conversations_last_7d"),
            "messagesLast24h": _count_from_snapshot(counts, "messages_last_24h"),
            "messagesLast7d": _count_from_snapshot(counts, "messages_last_7d"),
            "uniqueUsersEngaged": _count_from_snapshot(counts, "unique_users_engaged"),
            "avgMessagesPerConversation": _float_from_snapshot(counts, "avg_messages_per_conversation"),
            "avgResponseTimeMs": _float_from_snapshot(counts, "avg_response_time_ms"),
            "totalTokens": _count_from_snapshot(counts, "total_tokens"),
        }, source="snapshot", scope="platform"),
        "content": _with_group_meta({
            "documents": content_total,
            "completed": _count_from_snapshot(counts, "content_completed"),
            "processing": _count_from_snapshot(counts, "content_processing"),
            "failed": _count_from_snapshot(counts, "content_failed"),
            "pending": _count_from_snapshot(counts, "content_not_started"),
            "summaries": _count_from_snapshot(counts, "summaries_total"),
            "summariesCompleted": _count_from_snapshot(counts, "summaries_completed"),
            "summariesDraft": _count_from_snapshot(counts, "summaries_draft"),
            "summariesByStatus": (counts.get("summaries_by_status") or {}) if isinstance(counts, dict) else {},
            "files": _count_from_snapshot(counts, "files_total"),
            "images": _count_from_snapshot(counts, "files_images"),
            "videos": _count_from_snapshot(counts, "files_videos"),
            "audio": _count_from_snapshot(counts, "files_audio"),
        }, source="snapshot", scope="public_accessible"),
        "automation": _with_group_meta({
            "workflows": workflow_count,
            "workflowRuns": _count_from_snapshot(counts, "workflow_runs"),
            "workflowTemplates": _count_from_snapshot(counts, "workflows_templates"),
            "workflowShared": _count_from_snapshot(counts, "workflows_shared"),
            "toolCalls": tool_calls,
            "toolCallsSuccessful": _count_from_snapshot(counts, "tool_calls_successful"),
            "toolCallsFailed": _count_from_snapshot(counts, "tool_calls_failed"),
            "toolCallsSuccessRate": _float_from_snapshot(counts, "tool_calls_success_rate"),
            "toolCallsByCategory": _dict_from_snapshot(counts, "tool_calls_by_category"),
            "toolAvgDurationMs": _count_from_snapshot(counts, "tool_avg_duration_ms"),
            "toolCallsFast": _count_from_snapshot(counts, "tool_calls_fast"),
            "toolCallsSlow": _count_from_snapshot(counts, "tool_calls_slow"),
            "actionPointsCharged": _count_from_snapshot(counts, "action_points_charged"),
            "actionPointsExempt": _count_from_snapshot(counts, "action_points_exempt"),
        }, source="snapshot", scope="platform"),
        "social": _with_group_meta({
            "posts": _count_from_snapshot(counts, "social_posts_total"),
            "comments": _count_from_snapshot(counts, "social_comments_total"),
            "rooms": _count_from_snapshot(counts, "social_rooms_total"),
            "roomsPublic": _count_from_snapshot(counts, "social_rooms_public"),
            "reactions": _count_from_snapshot(counts, "social_reactions_total"),
            "engagementEvents": _count_from_snapshot(counts, "engagement_events_total"),
            "reactionsByType": _dict_from_snapshot(counts, "reactions_by_type"),
            "uniqueReactors": _count_from_snapshot(counts, "unique_reactors"),
        }, source="snapshot", scope="platform"),
        "contentEngagement": _with_group_meta({
            "contentComments": _count_from_snapshot(counts, "content_comments_total"),
            "contentReactions": _count_from_snapshot(counts, "content_reactions_total"),
            "activeDiscussions": _count_from_snapshot(counts, "active_discussions"),
            "trendingContent": _count_from_snapshot(counts, "trending_content"),
            "agentMentions": _count_from_snapshot(counts, "agent_mentions_total"),
            "engagementRate": _float_from_snapshot(counts, "engagement_rate"),
            "commentsBySubjectType": _dict_from_snapshot(counts, "comments_by_subject_type"),
            "reactionsByType": _dict_from_snapshot(counts, "reactions_by_type"),
            "topEngagedContent": _list_from_snapshot(counts, "top_engaged_content"),
        }, source="snapshot", scope="platform"),
        "security": _with_group_meta({
            "scansTotal": _count_from_snapshot(counts, "security_scans_total"),
            "scansSafe": _count_from_snapshot(counts, "security_scans_safe"),
            "scansUnsafe": _count_from_snapshot(counts, "security_scans_unsafe"),
            "criticalFindings": _count_from_snapshot(counts, "security_findings_critical"),
            "highFindings": _count_from_snapshot(counts, "security_findings_high"),
            "totalFindings": _count_from_snapshot(counts, "security_findings_total"),
            "scansByTargetType": _dict_from_snapshot(counts, "security_scans_by_target"),
            "avgScanDurationMs": _float_from_snapshot(counts, "security_avg_duration_ms"),
            "uniqueTargetsScanned": _count_from_snapshot(counts, "security_unique_targets"),
        }, source="snapshot", scope="platform"),
        "infrastructure": _with_group_meta({
            "mcpServers": _count_from_snapshot(counts, "mcp_servers_total"),
            "mcpInstances": mcp_instances_total,
            "mcpInstancesHealthy": mcp_instances_healthy,
            "toolsDiscovered": _count_from_snapshot(counts, "tools_unique_total"),
            "models": _count_from_snapshot(counts, "models_total"),
            "providers": _count_from_snapshot(counts, "providers_total"),
        }, source="snapshot", scope="platform"),
        "tasks": _with_group_meta({
            "total": tasks_total,
            "scheduled": _count_from_snapshot(counts, "tasks_scheduled"),
            "completed": _count_from_snapshot(counts, "tasks_completed"),
            "failed": _count_from_snapshot(counts, "tasks_failed"),
        }, source="snapshot", scope="platform"),
        "jobs": _with_group_meta({
            "installs": _count_from_snapshot(counts, "job_installs_total"),
            "assignments": _count_from_snapshot(counts, "job_assignments_total"),
            "agentsWithJobs": _count_from_snapshot(counts, "agents_with_jobs"),
            "agentsWithoutJobs": _count_from_snapshot(counts, "agents_without_jobs"),
            "blockedInstalls": _count_from_snapshot(counts, "blocked_job_installs"),
            "scheduledTasksEnabled": _count_from_snapshot(counts, "scheduled_tasks_enabled"),
        }, source="snapshot", scope="platform"),
        "memory": _with_group_meta({
            "total": memories_total,
            "userMemories": _count_from_snapshot(counts, "memories_user"),
            "agentMemories": _count_from_snapshot(counts, "memories_agent"),
            "ecosystemMemories": _count_from_snapshot(counts, "memories_ecosystem"),
            "byCategory": _dict_from_snapshot(counts, "memories_by_category"),
            "byTier": _dict_from_snapshot(counts, "memories_by_tier"),
            "highImportance": _count_from_snapshot(counts, "memories_high_importance"),
            "lowImportance": _count_from_snapshot(counts, "memories_low_importance"),
            "avgImportance": _float_from_snapshot(counts, "memories_avg_importance"),
            "avgAccessCount": _float_from_snapshot(counts, "memories_avg_access_count"),
            "neverAccessed": _count_from_snapshot(counts, "memories_never_accessed"),
            "withEmbeddings": _count_from_snapshot(counts, "memories_with_embeddings"),
            "last24h": _count_from_snapshot(counts, "memories_last_24h"),
            "last7d": _count_from_snapshot(counts, "memories_last_7d"),
            "extractionConversationsTracked": _count_from_snapshot(counts, "memory_extractions_total"),
            "extractionPending": _count_from_snapshot(counts, "memory_extractions_pending"),
            "extractionCompleted": _count_from_snapshot(counts, "memory_extractions_completed"),
            "extractionFailed": _count_from_snapshot(counts, "memory_extractions_failed"),
            "extractionMessagesPending": _count_from_snapshot(counts, "memory_extraction_messages_pending"),
            "extractionErrors": _count_from_snapshot(counts, "memory_extraction_errors"),
            "uniqueAgentsWithMemories": _count_from_snapshot(counts, "unique_agents_with_memories"),
        }, source="snapshot", scope="platform"),
        "ontology": _with_group_meta({
            "activeVersions": _count_from_snapshot(counts, "ontology_versions"),
            "entityTypes": ontology_entities,
            "relationshipTypes": ontology_relationships,
        }, source="snapshot", scope="platform"),
        "projects": _with_group_meta({
            "total": projects_total,
            "public": _count_from_snapshot(counts, "projects_public"),
            "private": _count_from_snapshot(counts, "projects_private"),
            "issues": _count_from_snapshot(counts, "issues_total"),
            "issuesBacklog": _count_from_snapshot(counts, "issues_backlog"),
            "issuesInProgress": _count_from_snapshot(counts, "issues_in_progress"),
            "issuesOpen": _count_from_snapshot(counts, "issues_open"),
            "issuesClosed": _count_from_snapshot(counts, "issues_closed"),
            "issuesOverdue": _count_from_snapshot(counts, "issues_overdue"),
            "issuesByStatus": _dict_from_snapshot(counts, "issues_by_status"),
            "issuesByPriority": _dict_from_snapshot(counts, "issues_by_priority"),
            "issueComments": _count_from_snapshot(counts, "issue_comments_total"),
            "issuesCreated24h": _count_from_snapshot(counts, "issues_created_24h"),
            "issuesCreated7d": _count_from_snapshot(counts, "issues_created_7d"),
            "issuesCompleted24h": _count_from_snapshot(counts, "issues_completed_24h"),
            "issuesCompleted7d": _count_from_snapshot(counts, "issues_completed_7d"),
            "providersTotal": _count_from_snapshot(counts, "project_providers_total"),
            "providersConnected": _count_from_snapshot(counts, "project_providers_connected"),
        }, source="snapshot", scope="platform"),
        "organization": _with_group_meta({
            "roles": org_roles_total,
            "rolesPlatform": _count_from_snapshot(counts, "org_roles_platform"),
            "rolesEcosystem": _count_from_snapshot(counts, "org_roles_ecosystem"),
            "rolesStrategic": _count_from_snapshot(counts, "org_roles_strategic"),
            "rolesTactical": _count_from_snapshot(counts, "org_roles_tactical"),
            "rolesReactive": _count_from_snapshot(counts, "org_roles_reactive"),
            "roleInstalls": _count_from_snapshot(counts, "org_role_installs"),
            "roleAssignments": _count_from_snapshot(counts, "org_role_assignments"),
            "agentsWithRoles": _count_from_snapshot(counts, "org_agents_with_roles"),
            "primaryAssignments": _count_from_snapshot(counts, "org_primary_assignments"),
            "backupAssignments": _count_from_snapshot(counts, "org_backup_assignments"),
            "filledRoles": _count_from_snapshot(counts, "org_filled_roles"),
            "coveredRoles": _count_from_snapshot(counts, "org_covered_roles"),
            "understaffedRoles": _count_from_snapshot(counts, "org_understaffed_roles"),
            "vacantRoles": _count_from_snapshot(counts, "org_vacant_roles"),
            "coveragePercent": _float_from_snapshot(counts, "org_coverage_percent"),
            "fillPercent": _float_from_snapshot(counts, "org_fill_percent"),
            "activeDelegations": _count_from_snapshot(counts, "org_active_delegations"),
        }, source="snapshot", scope="platform"),
        **_get_extended_metrics_for_public(db, snapshot=snapshot),
    }

    stats["_flat"] = {
        "ecosystems": _count_from_snapshot(counts, "ecosystems_total"),
        "agents": agents_total,
        "agents_total": agents_total,
        "agents_enabled": agents_enabled,
        "agents_disabled": agents_disabled,
        "conversations": _count_from_snapshot(counts, "conversations_total"),
        "messages": messages_total,
        "content": content_total,
        "content_completed": _count_from_snapshot(counts, "content_completed"),
        "content_processing": _count_from_snapshot(counts, "content_processing"),
        "content_failed": _count_from_snapshot(counts, "content_failed"),
        "content_pending": _count_from_snapshot(counts, "content_not_started"),
        "files_total": _count_from_snapshot(counts, "files_total"),
        "summaries": _count_from_snapshot(counts, "summaries_total"),
        "summaries_completed": _count_from_snapshot(counts, "summaries_completed"),
        "summaries_draft": _count_from_snapshot(counts, "summaries_draft"),
        "users": users_total,
        "users_total": users_total,
        "users_superuser": _count_from_snapshot(counts, "users_superuser"),
        "tool_calls": tool_calls,
        "workflows": workflow_count,
        "workflow_runs": _count_from_snapshot(counts, "workflow_runs"),
        "conversations_last_24h": _count_from_snapshot(counts, "conversations_last_24h"),
        "messages_last_24h": _count_from_snapshot(counts, "messages_last_24h"),
        "social_posts": _count_from_snapshot(counts, "social_posts_total"),
        "social_comments": _count_from_snapshot(counts, "social_comments_total"),
        "social_rooms": _count_from_snapshot(counts, "social_rooms_total"),
        "mcp_servers": _count_from_snapshot(counts, "mcp_servers_total"),
        "mcp_instances": mcp_instances_total,
        "mcp_instances_healthy": mcp_instances_healthy,
        "tools_discovered": _count_from_snapshot(counts, "tools_unique_total"),
        "tasks_total": tasks_total,
        "tasks_scheduled": _count_from_snapshot(counts, "tasks_scheduled"),
        "tasks_completed": _count_from_snapshot(counts, "tasks_completed"),
        "tasks_failed": _count_from_snapshot(counts, "tasks_failed"),
        "job_installs": _count_from_snapshot(counts, "job_installs_total"),
        "job_assignments": _count_from_snapshot(counts, "job_assignments_total"),
        "memories_total": memories_total,
        "ontology_entity_types": ontology_entities,
        "ontology_relationship_types": ontology_relationships,
        "projects_total": projects_total,
        "issues_total": _count_from_snapshot(counts, "issues_total"),
        "org_roles": org_roles_total,
        "org_coverage_percent": _float_from_snapshot(counts, "org_coverage_percent"),
    }
    return stats


_PUBLIC_STATS_CACHE: Dict[str, Any] = {"ts": 0.0, "etag": "", "payload": None}


def _public_status_cache_ttl_seconds() -> int:
    try:
        return int(float((os.getenv("PUBLIC_STATUS_CACHE_SECONDS") or "").strip() or "30"))
    except Exception:
        return 30


def _get_latest_platform_snapshot(db: Session) -> Optional[DashboardSnapshot]:
    return (
        db.query(DashboardSnapshot)
        .filter(DashboardSnapshot.scope == "platform", DashboardSnapshot.ecosystem_id.is_(None))
        .order_by(DashboardSnapshot.snapshot_at.desc())
        .first()
    )


def _compute_capability_maturity_stats(db: Session) -> tuple[Dict[str, Any], Dict[str, Any]]:
    """Platform-wide capability maturity counts — the *proven* axis of the Capability Expression System.

    Live query against ``capability_maturity_records`` (a small table): counts the platform-wide
    rows (``ecosystem_id IS NULL``) by tier. Returns ``(group, flat)`` — the group carries
    normalized metadata for the ``/stats`` page, the flat keys feed the Console Overview's flat map.
    The caller wraps this defensively so a missing table or empty seed never breaks the public
    stats payload. See ``docs/plans/CAPABILITY_EXPRESSION_SYSTEM.md``.
    """
    from modules.models import CapabilityMaturityRecord

    rows = (
        db.query(CapabilityMaturityRecord.tier, func.count())
        .filter(CapabilityMaturityRecord.ecosystem_id.is_(None))
        .group_by(CapabilityMaturityRecord.tier)
        .all()
    )
    by_tier = {str(tier): int(n) for tier, n in rows}
    wired = by_tier.get("wired", 0)
    proven_once = by_tier.get("proven_once", 0)
    proven_reliable = by_tier.get("proven_reliable", 0)
    total = wired + proven_once + proven_reliable

    group = _with_group_meta(
        {
            "total": total,
            "wired": wired,
            # camelCase keys here match the frontend metric-group convention (the group object is
            # passed through to the /stats display as-is); the flat block below stays snake_case
            # for the Console's flat map.
            "provenOnce": proven_once,
            "provenReliable": proven_reliable,
            # "proven" = anything past the wired floor (exercised at least once).
            "proven": proven_once + proven_reliable,
        },
        available=(total > 0),
        source="live",
    )
    flat = {
        "capabilities_total": total,
        "capabilities_wired": wired,
        "capabilities_proven_once": proven_once,
        "capabilities_proven_reliable": proven_reliable,
    }
    return group, flat


#: Task statuses that count as active backlog (work waiting or in flight) — excludes the large
#: recurring-`scheduled` set (future beats, not a finite queue) and terminal completed/failed.
_WORK_QUEUE_ACTIVE_STATUSES = ("queued", "processing", "pending", "retrying", "running")
_WORK_QUEUE_WINDOW_MINUTES = 60


def _work_queue_eta_minutes(pending: int, completed_in_window: int, window_minutes: int):
    """Rough drain ETA = backlog / throughput. Simple by design.

    Returns 0.0 when the queue is empty, and ``None`` when there's a backlog but no recent
    completions (no throughput signal → can't project; the queue is idle or stalled, not "instant").
    """
    if pending <= 0:
        return 0.0
    if completed_in_window <= 0 or window_minutes <= 0:
        return None
    return pending / (completed_in_window / window_minutes)


def _compute_work_queue_stats(db: Session) -> tuple[Dict[str, Any], Dict[str, Any]]:
    """Work-queue depth + a rough 'time to clear' ETA from the task table (live, cheap).

    backlog = active (non-scheduled, non-terminal) tasks; throughput = tasks completed in the last
    hour (via ``updated_at``). ETA is a first-cut projection (backlog ÷ throughput), not a promise —
    it ignores priority, retries, and arrival rate. Better than nothing for "is the queue draining?".
    """
    from modules.models import Task

    now = datetime.now(timezone.utc)
    window_start = now - timedelta(minutes=_WORK_QUEUE_WINDOW_MINUTES)

    pending = (
        db.query(func.count(Task.id))
        .filter(Task.status.in_(_WORK_QUEUE_ACTIVE_STATUSES))
        .scalar()
    ) or 0
    completed_recent = (
        db.query(func.count(Task.id))
        .filter(Task.status == "completed", Task.updated_at >= window_start)
        .scalar()
    ) or 0

    eta = _work_queue_eta_minutes(pending, completed_recent, _WORK_QUEUE_WINDOW_MINUTES)
    eta_rounded = round(eta, 1) if eta is not None else None
    throughput_per_min = round(completed_recent / _WORK_QUEUE_WINDOW_MINUTES, 3)

    group = _with_group_meta(
        {
            "pending": int(pending),
            "completedLastHour": int(completed_recent),
            "throughputPerMin": throughput_per_min,
            "etaMinutes": eta_rounded,
        },
        available=True,
        source="live",
    )
    flat = {
        "work_queue_pending": int(pending),
        "work_queue_completed_1h": int(completed_recent),
        "work_queue_throughput_per_min": throughput_per_min,
        "work_queue_eta_minutes": eta_rounded,
    }
    return group, flat


def resolve_public_platform_stats(
    db: Session,
    snapshot: Optional[DashboardSnapshot] = None,
) -> tuple[Dict[str, Any], Dict[str, Any]]:
    """Resolve public platform metrics from snapshot, with live SQL fallback.

    Returns ``(stats_payload, meta)`` where meta includes source and snapshot
    provenance. Extended groups (voice, federation, costs, providerHealth, capabilities) are
    merged inside the builder / live compute paths.
    """
    if snapshot is None:
        snapshot = _get_latest_platform_snapshot(db)

    stats = _build_public_platform_stats_from_snapshot(db, snapshot)
    source = "snapshot"
    if stats is None:
        stats = _compute_live_public_platform_stats(db)
        source = "live"

    # Capability maturity (live; small table) — the proven axis of the Capability Expression
    # System. Defensive: never let it break the core stats payload.
    try:
        cap_group, cap_flat = _compute_capability_maturity_stats(db)
        stats["capabilities"] = cap_group
        if isinstance(stats.get("_flat"), dict):
            stats["_flat"].update(cap_flat)
    except Exception as exc:  # pragma: no cover - defensive
        logging.getLogger(__name__).warning("capability maturity stats unavailable: %s", exc)
        stats["capabilities"] = _with_group_meta({}, available=False, error=str(exc), source="live")

    # Work-queue depth + drain ETA (live; cheap task-table query). Defensive — never break stats.
    try:
        wq_group, wq_flat = _compute_work_queue_stats(db)
        stats["workQueue"] = wq_group
        if isinstance(stats.get("_flat"), dict):
            stats["_flat"].update(wq_flat)
    except Exception as exc:  # pragma: no cover - defensive
        logging.getLogger(__name__).warning("work queue stats unavailable: %s", exc)
        stats["workQueue"] = _with_group_meta({}, available=False, error=str(exc), source="live")

    snapshot_at = None
    if snapshot and snapshot.snapshot_at:
        snapshot_at = snapshot.snapshot_at.isoformat()

    meta: Dict[str, Any] = {
        "source": source,
        "snapshot_at": snapshot_at,
        "snapshot_id": getattr(snapshot, "id", None),
    }
    return stats, meta


def _summary_one_liner(summary: Summary) -> Optional[str]:
    """
    Back-compat helper: older frontend expects a `one_liner` field, but `Summary`
    does not have a dedicated column for it.
    Prefer:
    - Summary.one_liner (if ever present)
    - Summary.extended_data["one_liner"] (if present)
    - A short derived blurb from Summary.summary
    """
    try:
        direct = getattr(summary, "one_liner", None)
        if isinstance(direct, str) and direct.strip():
            return direct.strip()
    except Exception:
        pass

    try:
        ext = getattr(summary, "extended_data", None) or {}
        if isinstance(ext, dict):
            val = ext.get("one_liner")
            if isinstance(val, str) and val.strip():
                return val.strip()
    except Exception:
        pass

    text = (getattr(summary, "summary", None) or "").strip()
    if not text:
        return None

    # First line / first sentence heuristic, deterministic + safe.
    first_line = text.splitlines()[0].strip()
    candidate = first_line
    if "." in first_line:
        candidate = first_line.split(".", 1)[0].strip() + "."
    if len(candidate) > 160:
        candidate = candidate[:157].rstrip() + "..."
    return candidate or None




def _summary_hero_image_url(summary: Summary) -> Optional[str]:
    """
    Optional "hero/thumbnail" image URL for content cards and magazine/newsletter layouts.

    Convention: store this under Summary.extended_data (public-safe) so it can be used by
    the discovery UI without adding schema to the Content table.
    """
    try:
        ext = getattr(summary, "extended_data", None) or {}
        if not isinstance(ext, dict):
            return None

        # Common keys (in priority order)
        for key in (
            "hero_image_url",
            "cover_image_url",
            "image_url",
            "thumbnail_url",
            "og_image_url",
            "social_image_url",
        ):
            url = safe_image_url(ext.get(key))
            if url:
                return url

        # Structured variants
        images = ext.get("images")
        if isinstance(images, list) and images:
            # allow list of urls or list of dicts
            for item in images:
                if isinstance(item, str):
                    url = safe_image_url(item)
                    if url:
                        return url
                if isinstance(item, dict):
                    for k in ("url", "src", "href"):
                        url = safe_image_url(item.get(k))
                        if url:
                            return url
        if isinstance(images, dict):
            for k in ("hero", "cover", "thumbnail", "default"):
                url = safe_image_url(images.get(k))
                if url:
                    return url

        return None
    except Exception:
        return None


def _get_deployment_diagnostics() -> Dict[str, Any]:
    """
    Collect deployment diagnostics for remote debugging.

    Returns git info, container uptime, and critical health checks.
    Safe for public exposure (no secrets).
    """
    import shutil
    import subprocess

    now_ts = time.time()
    cached_payload = _DEPLOYMENT_DIAGNOSTICS_CACHE.get("payload")
    cached_ts = float(_DEPLOYMENT_DIAGNOSTICS_CACHE.get("ts") or 0.0)
    if cached_payload and (now_ts - cached_ts) < 300:
        return cached_payload

    result: Dict[str, Any] = {
        "git": {
            "commit": None,
            "branch": None,
            "commit_date": None,
            "error": None,
        },
        "runtime": {
            "app_start_time": None,
            "uptime_seconds": None,
            "python_version": None,
        },
        "critical_imports": {
            "all_passed": False,
            "checks": [],
        },
        "celery_workers": {
            "status": "unknown",
            "error": None,
        },
    }

    # Git info
    try:
        if not shutil.which("git"):
            result["git"]["error"] = "git unavailable in current runtime"
        elif not os.path.isdir("/app/.git"):
            result["git"]["error"] = "git metadata unavailable in current runtime"
        else:
            git_commit = subprocess.run(
                ["git", "rev-parse", "--short", "HEAD"],
                capture_output=True, text=True, timeout=1, cwd="/app"
            )
            if git_commit.returncode == 0:
                result["git"]["commit"] = git_commit.stdout.strip()

            git_branch = subprocess.run(
                ["git", "rev-parse", "--abbrev-ref", "HEAD"],
                capture_output=True, text=True, timeout=1, cwd="/app"
            )
            if git_branch.returncode == 0:
                result["git"]["branch"] = git_branch.stdout.strip()

            git_date = subprocess.run(
                ["git", "log", "-1", "--format=%ci"],
                capture_output=True, text=True, timeout=1, cwd="/app"
            )
            if git_date.returncode == 0:
                result["git"]["commit_date"] = git_date.stdout.strip()
    except Exception as e:
        result["git"]["error"] = str(e)

    # Runtime info
    try:
        import sys
        result["runtime"]["python_version"] = sys.version.split()[0]

        # App start time from a module-level timestamp
        if hasattr(_get_deployment_diagnostics, "_app_start_time"):
            start_time = _get_deployment_diagnostics._app_start_time
            result["runtime"]["app_start_time"] = start_time.isoformat()
            result["runtime"]["uptime_seconds"] = int((datetime.now(timezone.utc) - start_time).total_seconds())
    except Exception:
        pass

    # Critical imports are useful for deep diagnostics, but too expensive for
    # the public status endpoint. Keep them opt-in so /status remains a cheap
    # snapshot read.
    if os.getenv("PUBLIC_STATUS_DEEP_DIAGNOSTICS", "").lower() in {"1", "true", "yes"}:
        import_checks = [
            ("modules.models.Task", "Task model for scheduler"),
            ("modules.services.platform_integrity_service.PlatformIntegrityService", "Integrity service"),
            ("modules.tasks.dashboard_tasks.reconcile_llm_costs", "LLM cost reconciliation task"),
            ("modules.services.llm_cost_service.reconcile_recent_llm_cost_records", "LLM cost service"),
            ("modules.conversations.memory_store.LaborForgeMemoryStore", "Memory store"),
        ]

        all_passed = True
        for import_path, description in import_checks:
            check_result = {"path": import_path, "description": description, "status": "pass", "error": None}
            try:
                parts = import_path.rsplit(".", 1)
                if len(parts) == 2:
                    module_path, attr_name = parts
                    module = __import__(module_path, fromlist=[attr_name])
                    getattr(module, attr_name)
                else:
                    __import__(import_path)
            except Exception as e:
                check_result["status"] = "fail"
                check_result["error"] = str(e)
                all_passed = False
            result["critical_imports"]["checks"].append(check_result)

        result["critical_imports"]["all_passed"] = all_passed
    else:
        result["critical_imports"]["all_passed"] = None
        result["critical_imports"]["skipped"] = True

    # Celery worker check via Redis (if available)
    try:
        import redis
        redis_url = resolve_redis_url()
        r = redis.from_url(redis_url, socket_timeout=2)
        r.ping()
        result["celery_workers"]["status"] = "connected"
    except Exception as e:
        result["celery_workers"]["status"] = "error"
        result["celery_workers"]["error"] = str(e)

    _DEPLOYMENT_DIAGNOSTICS_CACHE["ts"] = now_ts
    _DEPLOYMENT_DIAGNOSTICS_CACHE["payload"] = result
    return result

# Record app start time for uptime calculation
_get_deployment_diagnostics._app_start_time = datetime.now(timezone.utc)


def _degradation_severity(status: Optional[str]) -> int:
    """Higher is worse. Used to merge platform + ecosystem discovery health."""
    if not status or status == "healthy":
        return 0
    s = str(status).lower()
    if s in ("disabled", "maintenance"):
        return 3
    if s == "degraded":
        return 2
    return 2


def _normalize_public_health_status(status: str) -> str:
    """Map DB degradation status to discover card tri-state."""
    s = (status or "healthy").lower()
    if s == "maintenance":
        return "disabled"
    if s in ("healthy", "degraded", "disabled"):
        return s
    return "degraded"


def _worst_platform_degradation_state(db: Session):
    """Worst non-healthy platform row (scope=platform, entity_id NULL), if any.

    Only ACTIVE degradations count: ``recovered_at IS NULL`` is the source of
    truth for "still degraded". A recovered row can keep ``status='degraded'``
    (some recovery paths stamp ``recovered_at`` without flipping status), and
    counting those showed phantom degradation banners on the public status page
    long after the platform recovered.
    """
    from modules.models import DegradationState
    from modules.services.degradation_message_service import _NON_OUTAGE_THRESHOLD_KEYS

    rows = (
        db.query(DegradationState)
        .filter(
            DegradationState.scope == "platform",
            DegradationState.entity_id.is_(None),
            DegradationState.recovered_at.is_(None),
            DegradationState.status != "healthy",
            # Internal quality metrics (e.g. memory hit rate) are admin
            # diagnostics, not a user-facing outage — don't drive the banner.
            ~DegradationState.threshold_key.in_(_NON_OUTAGE_THRESHOLD_KEYS),
        )
        .all()
    )
    if not rows:
        return None
    return max(rows, key=lambda r: _degradation_severity(r.status))


def _merge_discovery_degradation(
    ecosystem_state,
    platform_state,
) -> Dict[str, Any]:
    """
    Merge ecosystem-scoped and platform-scoped degradation for public discover cards.

    Platform issues apply to every ecosystem; ecosystem issues are tenant-specific.
    Returns: status, reason, is_degraded, sources (list of 'platform' / 'ecosystem'),
    health_detail (structured evidence per scope when non-healthy).
    """
    from modules.services.degradation_causality import (
        degradation_append_metric_evidence_to_reason,
        degradation_discovery_merged_health_detail,
    )

    eco_status = ecosystem_state.status if ecosystem_state else "healthy"
    if not eco_status:
        eco_status = "healthy"
    plat_status = platform_state.status if platform_state else "healthy"
    if not plat_status:
        plat_status = "healthy"

    eco_sev = _degradation_severity(eco_status)
    plat_sev = _degradation_severity(plat_status)

    sources: List[str] = []
    if plat_sev > 0:
        sources.append("platform")
    if eco_sev > 0:
        sources.append("ecosystem")

    winning = max(eco_sev, plat_sev)
    if winning == 0:
        return {
            "status": "healthy",
            "reason": None,
            "is_degraded": False,
            "sources": [],
            "health_detail": None,
        }

    health_detail = degradation_discovery_merged_health_detail(
        ecosystem_state,
        platform_state,
        plat_sev=plat_sev,
        eco_sev=eco_sev,
    )

    if plat_sev > eco_sev:
        win_status = _normalize_public_health_status(plat_status)
        reason = platform_state.reason if platform_state else None
        if reason:
            reason = f"Platform-wide: {reason}"
        else:
            reason = "Platform-wide limits are in effect (including agent chat and other AI features)."
        reason = degradation_append_metric_evidence_to_reason(
            reason,
            ecosystem_state=ecosystem_state,
            platform_state=platform_state,
            plat_sev=plat_sev,
            eco_sev=eco_sev,
        )
        return {
            "status": win_status,
            "reason": reason,
            "is_degraded": win_status in ("degraded", "disabled"),
            "sources": sources,
            "health_detail": health_detail,
        }

    if eco_sev > plat_sev:
        win_status = _normalize_public_health_status(eco_status)
        reason = degradation_append_metric_evidence_to_reason(
            ecosystem_state.reason if ecosystem_state else None,
            ecosystem_state=ecosystem_state,
            platform_state=platform_state,
            plat_sev=plat_sev,
            eco_sev=eco_sev,
        )
        return {
            "status": win_status,
            "reason": reason,
            "is_degraded": win_status in ("degraded", "disabled"),
            "sources": sources,
            "health_detail": health_detail,
        }

    # Same severity (e.g. both degraded): surface both causes when available.
    win_status = _normalize_public_health_status(eco_status)
    parts: List[str] = []
    if plat_sev > 0 and platform_state and platform_state.reason:
        parts.append(f"Platform-wide: {platform_state.reason}")
    elif plat_sev > 0:
        parts.append("Platform-wide limits are in effect.")
    if eco_sev > 0 and ecosystem_state and ecosystem_state.reason:
        parts.append(str(ecosystem_state.reason))
    reason = " — ".join(parts) if parts else None
    if not reason and winning > 0:
        reason = "Service limits may affect agent chat and other AI features."
    reason = degradation_append_metric_evidence_to_reason(
        reason,
        ecosystem_state=ecosystem_state,
        platform_state=platform_state,
        plat_sev=plat_sev,
        eco_sev=eco_sev,
    )
    return {
        "status": win_status,
        "reason": reason,
        "is_degraded": win_status in ("degraded", "disabled"),
        "sources": sources,
        "health_detail": health_detail,
    }


def get_discovery_ecosystem_health_batch(db: Session, ecosystem_ids: List[int]) -> Dict[int, Dict[str, Any]]:
    """
    Batched merge of platform + ecosystem degradation for discover list endpoints.

    One platform query plus one ecosystem query for the ID set.
    """
    from modules.models import DegradationState

    if not ecosystem_ids:
        return {}
    plat = _worst_platform_degradation_state(db)
    rows = (
        db.query(DegradationState)
        .filter(
            DegradationState.scope == "ecosystem",
            DegradationState.entity_id.in_(ecosystem_ids),
            # Active degradations only — a recovered row can keep
            # status='degraded' (recovered_at is the source of truth), and
            # counting those showed phantom per-ecosystem degradation banners.
            DegradationState.recovered_at.is_(None),
        )
        .all()
    )
    by_id = {int(r.entity_id): r for r in rows if r.entity_id is not None}
    return {
        eid: _merge_discovery_degradation(by_id.get(eid), plat)
        for eid in ecosystem_ids
    }


def _get_ecosystem_degradation_status(
    db: Session,
    ecosystem_id: int,
    *,
    merged_row: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Degradation status for discover / public ecosystem surfaces.

    Merges three signals so the public discovery card stays aligned with
    the chat gate that fires when a visitor clicks:

      1. ``DegradationState`` row scoped to this ecosystem (provider
         health, agent crash signals, etc.)
      2. ``DegradationState`` row scoped to platform (entity_id NULL)
      3. **Activity-control pause** (system or per-ecosystem) blocking
         the ``interactive_chat`` category. The chat-initiate gate at
         ``check_public_discover_chat_availability`` reads this — when
         it would refuse with 503 ``activity_paused``, the discover
         card must NOT show "Operational" because clicking through
         immediately surfaces the contradicting block.

    The earlier version only looked at (1) and (2). When the platform
    was paused via ``activity_control.mode=paused`` but no platform-
    scoped ``DegradationState`` row was written (e.g. operator paused
    via the admin ecosystem's activity_control without also asserting
    a degradation row), every ecosystem-card without its own
    degradation row showed "Operational" while the in-profile gate
    correctly refused chat — a UX inconsistency that was the
    "Sonder Uncertainly looks healthy but chat is paused" report.

    ``merged_row`` is an optional batch-fetch cache for callers that
    iterate over a list of ecosystems — pass the value returned by
    ``get_discovery_ecosystem_health_batch(db, ecosystem_ids)[ecosystem_id]``
    and the per-call DegradationState + platform-state lookups are
    skipped. The activity-control gate still runs per call because it's
    a non-trivial branch (and has its own internal caching). Omit the
    kwarg and the function fetches the row itself, so single-ecosystem
    callers stay unchanged.
    """
    from modules.models import DegradationState

    if merged_row is not None:
        merged = dict(merged_row)
    else:
        eco = (
            db.query(DegradationState)
            .filter(
                DegradationState.scope == "ecosystem",
                DegradationState.entity_id == ecosystem_id,
                # Active only — recovered rows can keep status='degraded'.
                DegradationState.recovered_at.is_(None),
            )
            .first()
        )
        plat = _worst_platform_degradation_state(db)
        merged = _merge_discovery_degradation(eco, plat)

    # If the merge already marks this ecosystem degraded, the activity
    # gate would only confirm the same thing — skip the extra query.
    if merged.get("is_degraded"):
        return merged

    # Run the same gate the chat-initiate endpoint uses. If
    # interactive_chat is paused (system OR per-ecosystem scope), the
    # card must reflect that — otherwise the "Operational" badge
    # contradicts the in-profile "Chat is paused" notice.
    try:
        from modules.activity_control.gates import check_activity_allowed

        decision = check_activity_allowed(
            db,
            ecosystem_id=int(ecosystem_id),
            category="interactive_chat",
            agent_id=None,
            conversation_id=None,
        )
        if not decision.allowed:
            reason = decision.reason or "Interactive chat is paused"
            scope = getattr(decision, "scope", None) or "ecosystem"
            sources = list(merged.get("sources") or [])
            # Translate the activity-gate scope into the same "platform"
            # / "ecosystem" sources vocabulary the discovery card UI reads.
            tag = "platform" if scope in ("system", "platform") else "ecosystem"
            if tag not in sources:
                sources.append(tag)
            return {
                "status": "degraded",
                "reason": (
                    f"Platform-wide: {reason}"
                    if tag == "platform" and not reason.lower().startswith("platform")
                    else reason
                ),
                "is_degraded": True,
                "sources": sources,
                "health_detail": merged.get("health_detail"),
            }
    except Exception as exc:
        # The activity gate import or query failed — fall back to the
        # row-only merge. We don't want a transient activity-gate
        # error to blank out the rest of the public surface.
        import logging
        logging.getLogger(__name__).warning(
            "[discover] activity_control check failed for ecosystem %s: %s",
            ecosystem_id, exc,
        )

    return merged


def _get_agent_degradation_status(db: Session, agent_id: int, ecosystem_id: int) -> Dict[str, Any]:
    """
    Get degradation status for a specific agent.
    Also checks if the parent ecosystem is degraded.
    Returns status and reason if degraded/disabled.
    """
    from modules.models import DegradationState
    from modules.services.degradation_causality import degradation_tool_extras

    # Check agent-specific degradation
    agent_state = db.query(DegradationState).filter(
        DegradationState.scope == "agent",
        DegradationState.entity_id == agent_id,
        # Active only — recovered rows can keep status='degraded'.
        DegradationState.recovered_at.is_(None),
    ).first()

    if agent_state and agent_state.status != "healthy":
        extras = degradation_tool_extras(db, agent_state, timeline_limit=0)
        ev = (extras.get("evidence_line") or "").strip()
        base_reason = agent_state.reason
        if ev:
            base_reason = f"{base_reason} {ev}".strip() if base_reason else ev
        detail = extras.get("detail")
        return {
            "status": agent_state.status,
            "reason": base_reason,
            "is_degraded": agent_state.status in ("degraded", "disabled"),
            "health_detail": {"agent": detail} if detail else None,
        }

    # Check if ecosystem is degraded (agents inherit ecosystem + platform merge)
    eco_status = _get_ecosystem_degradation_status(db, ecosystem_id)
    if eco_status["is_degraded"]:
        return {
            "status": eco_status["status"],
            "reason": eco_status.get("reason") or f"Ecosystem is {eco_status['status']}",
            "is_degraded": True,
            "health_detail": eco_status.get("health_detail"),
            "sources": eco_status.get("sources") or [],
        }

    return {
        "status": "healthy",
        "reason": None,
        "is_degraded": False,
        "health_detail": None,
        "sources": [],
    }


def _get_degradation_health(db: Session) -> Dict[str, Any]:
    """
    Get current degradation states for self-healing UI banners.

    Returns a health summary with:
    - Platform overall status (healthy/degraded/disabled)
    - List of degraded ecosystems with recovery info
    - List of degraded agents
    - Provider circuit breaker states
    - Recent recovery evaluation summary

    This enables the frontend to show appropriate warnings to users.
    Part of Phase 5 (UI Integration) of the self-healing system.
    """
    from modules.models import DegradationState
    from modules.services.degradation_causality import (
        build_state_cause_context,
        get_related_provider_degradation_states,
    )
    from modules.services.degradation_message_service import get_degradation_summary

    def _is_platform_agent(agent_id: Optional[int]) -> bool:
        if not agent_id:
            return False
        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        return bool(agent and agent.is_platform_agent)

    def _ecosystem_state_impacts_platform(state: Any) -> bool:
        if state.scope != "ecosystem":
            return False
        if state.entity_id != ADMIN_ECOSYSTEM_ID:
            return False

        metrics = state.trigger_metrics if isinstance(state.trigger_metrics, dict) else {}
        if metrics.get("admin_ecosystem_stopper"):
            return True

        try:
            admin_settings = (
                db.query(Ecosystem.settings)
                .filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID)
                .scalar()
            ) or {}
            activity_control = (
                admin_settings.get("activity_control")
                if isinstance(admin_settings.get("activity_control"), dict)
                else {}
            )
            # Only count categories the gate is actually enforcing: a block map
            # persisted while mode == "active" is inert (gate never reads it).
            from modules.activity_control.control import blocked_categories

            blocked = set(blocked_categories(activity_control))
            return bool(
                blocked & {"autonomous_tasks", "agent_to_agent", "inbound_email", "mcp_tool_calls"}
            )
        except Exception:
            return False

    result = {
        "platform": "healthy",
        "degraded_ecosystems": [],
        "degraded_agents": [],
        "scoped_degraded_ecosystems": [],
        "scoped_degraded_agents": [],
        "scoped_degraded_mcp_instances": [],
        "mcp_fleet": {},
        "provider_issues": [],
        "scoped_provider_issues": [],
        "summary": {},
        "admin_impacted": False,
        "provider_budget_active": False,
        "blocked_capabilities": [],
        "recovery_summary": {
            "pending_count": 0,
            "blocked_reasons": {},
        },
        "has_issues": False,
    }

    try:
        # Get all non-healthy degradation states
        degradation_states = db.query(DegradationState).filter(
            DegradationState.status != "healthy",
            DegradationState.recovered_at.is_(None),
        ).all()

        for state in degradation_states:
            if state.scope == "platform":
                result["platform"] = state.status
                result["has_issues"] = True
            elif state.scope == "ecosystem":
                eco_info = {
                    "id": state.entity_id,
                    "status": state.status,
                    "reason": state.reason,
                    "recovery_mode": state.recovery_mode,
                    "cause": build_state_cause_context(db, state),
                }
                # Check hysteresis tracking from trigger_metrics
                if state.trigger_metrics:
                    stable_since = state.trigger_metrics.get("provider_recovery_stable_since")
                    if stable_since:
                        eco_info["recovery_tracking"] = True
                        eco_info["recovery_stable_since"] = stable_since
                if _ecosystem_state_impacts_platform(state):
                    result["degraded_ecosystems"].append(eco_info)
                    result["has_issues"] = True
                else:
                    result["scoped_degraded_ecosystems"].append(eco_info)
            elif state.scope == "agent":
                agent_info = {
                    "id": state.entity_id,
                    "status": state.status,
                    "reason": state.reason,
                    "cause": build_state_cause_context(db, state),
                }
                if _is_platform_agent(state.entity_id):
                    result["degraded_agents"].append(agent_info)
                    result["has_issues"] = True
                else:
                    result["scoped_degraded_agents"].append(agent_info)
            elif state.scope == "mcp_instance":
                mcp_info = {
                    "id": state.entity_id,
                    "status": state.status,
                    "reason": state.reason,
                    "cause": build_state_cause_context(db, state),
                    "recovery_mode": state.recovery_mode,
                }
                result["scoped_degraded_mcp_instances"].append(mcp_info)

        if len(result["scoped_degraded_mcp_instances"]) > 25:
            result["scoped_degraded_mcp_instances"] = result[
                "scoped_degraded_mcp_instances"
            ][:25]

        try:
            from modules.services.mcp_fleet_health import (
                PUBLIC_FLEET_ISSUES_RATE_THRESHOLD,
                collect_mcp_fleet_health,
            )

            fleet = collect_mcp_fleet_health(db)
            result["mcp_fleet"] = {
                "enabled_instances": fleet.enabled_instances,
                "healthy_instances": fleet.healthy_instances,
                "unhealthy_instances": fleet.unhealthy_instances,
                "unhealthy_rate": round(fleet.unhealthy_rate, 2),
                "tools_discovered": fleet.tools_discovered,
                "tools_absent": fleet.mcp_tools_absent >= 1.0,
                "status": fleet.fleet_status,
            }
            if (
                not fleet.evaluation_suppressed
                and fleet.enabled_instances >= 5
                and (
                    fleet.unhealthy_rate >= PUBLIC_FLEET_ISSUES_RATE_THRESHOLD
                    or fleet.mcp_tools_absent >= 1.0
                )
            ):
                result["has_issues"] = True
        except Exception:
            pass

        # Get provider circuit breaker states
        try:
            from modules.models import ProviderCircuitBreaker

            open_circuits = db.query(ProviderCircuitBreaker).filter(
                ProviderCircuitBreaker.state.in_(["open", "half_open"])
            ).all()

            for circuit in open_circuits:
                issue = {
                    "provider": circuit.provider,
                    "model": circuit.model,
                    "ecosystem_id": circuit.ecosystem_id,
                    "state": circuit.state,
                    "last_error_type": circuit.last_error_type,
                    "opened_at": circuit.opened_at.isoformat() if circuit.opened_at else None,
                    "related_degradation_incidents": get_related_provider_degradation_states(
                        db,
                        provider=circuit.provider,
                        limit=3,
                    ),
                }
                if circuit.ecosystem_id in (None, ADMIN_ECOSYSTEM_ID):
                    result["provider_issues"].append(issue)
                    result["has_issues"] = True
                else:
                    result["scoped_provider_issues"].append(issue)

        except Exception:
            # Provider health table may not exist yet
            pass

        summary = get_degradation_summary(db)
        result["summary"] = summary
        result["admin_impacted"] = bool(summary.get("admin_impacted"))
        result["provider_budget_active"] = bool(summary.get("provider_budget_active"))
        result["blocked_capabilities"] = list(summary.get("blocked_capabilities") or [])
        if summary.get("active") and (
            summary.get("scope") in ("platform", "provider")
            or bool(summary.get("admin_impacted"))
            or bool(result["blocked_capabilities"])
        ):
            result["has_issues"] = True

        # Get recent recovery evaluation summary (last hour)
        try:
            from modules.models import RecoveryEvaluation
            from datetime import datetime, timezone, timedelta

            one_hour_ago = datetime.now(timezone.utc) - timedelta(hours=1)
            recent_evals = db.query(RecoveryEvaluation).filter(
                RecoveryEvaluation.evaluated_at >= one_hour_ago,
                RecoveryEvaluation.eligible == False,
            ).all()

            result["recovery_summary"]["pending_count"] = len(recent_evals)

            # Group blocking reasons
            for ev in recent_evals:
                if ev.blocking_reason:
                    # Simplify reason for grouping
                    reason_key = ev.blocking_reason.split(":")[0].strip() if ":" in ev.blocking_reason else ev.blocking_reason[:50]
                    result["recovery_summary"]["blocked_reasons"][reason_key] = \
                        result["recovery_summary"]["blocked_reasons"].get(reason_key, 0) + 1

        except Exception:
            # RecoveryEvaluation table may not exist yet
            pass

    except Exception as e:
        result["error"] = str(e)

    return result


def _get_federation_metrics(db: Session) -> Dict[str, Any]:
    """
    Get federation status and metrics for public display.

    Returns federation health data including:
    - Master enable/disable state
    - Kill switch status
    - Maintenance mode
    - Peer counts by trust level
    - A2A/ADP availability
    - Invocation statistics

    Safe for public exposure - no secrets included.
    """
    from modules.models import FederationConfig, FederatedPeer, A2ATask, FederationAbuseReport

    result = {
        "enabled": False,
        "kill_switch_active": False,
        "maintenance_mode": False,
        "maintenance_message": None,
        "maintenance_ends_at": None,
        "peer_count": 0,
        "peers_by_trust": {
            "trusted": 0,
            "verified": 0,
            "unknown": 0,
            "blocked": 0,
        },
        "a2a_enabled": False,
        "a2a_tasks_today": 0,
        "adp_enabled": True,  # ADP is always available if platform is up
        "adp_queries_hour": 0,  # Placeholder - would need request tracking
        "inbound_invocations_today": 0,
        "outbound_invocations_today": 0,
        "warnings": [],
    }

    try:
        # Get active federation config
        config = db.query(FederationConfig).filter(
            FederationConfig.is_active == True
        ).first()

        if config:
            result["enabled"] = config.federation_enabled and not config.maintenance_mode
            result["kill_switch_active"] = not config.federation_enabled
            result["maintenance_mode"] = config.maintenance_mode
            result["maintenance_message"] = config.maintenance_message
            if config.maintenance_end_at:
                result["maintenance_ends_at"] = config.maintenance_end_at.isoformat()

            # A2A enabled from inbound settings
            inbound = config.inbound_settings or {}
            a2a_settings = inbound.get("a2a", {})
            result["a2a_enabled"] = a2a_settings.get("enabled", True) and config.federation_enabled

        # Get peer counts by trust level
        peer_counts = db.query(
            FederatedPeer.trust_level,
            func.count(FederatedPeer.id)
        ).group_by(FederatedPeer.trust_level).all()

        for trust_level, count in peer_counts:
            if trust_level in result["peers_by_trust"]:
                result["peers_by_trust"][trust_level] = count
            result["peer_count"] += count

        # Get today's A2A task count
        today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        try:
            a2a_today = db.query(func.count(A2ATask.id)).filter(
                A2ATask.created_at >= today_start
            ).scalar() or 0
            result["a2a_tasks_today"] = a2a_today
        except Exception as e:
            result["warnings"].append(f"a2a_tasks_today_unavailable: {str(e)[:120]}")

        # Get inbound/outbound invocation counts from peers
        try:
            inbound_total = db.query(func.sum(FederatedPeer.invocations_received)).scalar() or 0
            outbound_total = db.query(func.sum(FederatedPeer.invocations_sent)).scalar() or 0
            # These are lifetime totals, but we can use requests_received_today for daily
            inbound_today = db.query(func.sum(FederatedPeer.requests_received_today)).scalar() or 0
            outbound_today = db.query(func.sum(FederatedPeer.requests_sent_today)).scalar() or 0
            result["inbound_invocations_today"] = inbound_today
            result["outbound_invocations_today"] = outbound_today
        except Exception as e:
            result["warnings"].append(f"peer_invocation_totals_unavailable: {str(e)[:120]}")

    except Exception as e:
        logger.warning(f"Error getting federation metrics: {e}")
        # Return defaults on error

    return result


def _derive_platform_status(
    db_healthy: bool,
    integrity_status: str,
    degradation_health: Dict[str, Any],
    integrity_effect: Optional[Dict[str, Any]] = None,
    error_count: int = 0
) -> str:
    """
    Derive canonical platform status from multiple health indicators.

    Returns: "healthy" | "degraded" | "unhealthy"

    Uses same logic across /status, /diagnostics, and /health endpoints
    to ensure consistency.
    """
    # Critical failures = unhealthy
    if not db_healthy:
        return "unhealthy"
    effect = str((integrity_effect or {}).get("overall_effect") or "none").lower()
    if effect == "unhealthy":
        return "unhealthy"
    if error_count > 5:
        return "unhealthy"

    # Degradation states = degraded
    if degradation_health.get("has_issues"):
        return "degraded"
    if degradation_health.get("platform") not in ("healthy", None):
        return "degraded"
    if effect == "degraded":
        return "degraded"
    if error_count > 0:
        return "degraded"

    return "healthy"


def _get_extended_metrics_for_public(db: Session, snapshot: Optional[DashboardSnapshot] = None) -> dict:
    """
    Get extended metrics for public /status.

    Costs are always computed live from unified_cost_records (never from snapshot).
    Voice, federation, and provider health may use snapshot when available.
    """
    from modules.api.public_helpers.stats import _get_live_public_cost_metrics
    from modules.services.dashboard_snapshot_service import DashboardSnapshotService
    from modules.services.metrics import (
        VoiceMetricsCollector,
        FederationMetricsCollector,
        HealthMetricsCollector,
    )

    try:
        costs_payload = _get_live_public_cost_metrics(db)
        costs_public = {
            k: v for k, v in costs_payload.items()
            if k not in ("available", "error")
        }
        costs_group = _with_group_meta(
            costs_public,
            available=bool(costs_payload.get("available")),
            error=costs_payload.get("error"),
            source="live",
        )

        if snapshot is None:
            service = DashboardSnapshotService(db)
            snapshot = service.get_latest_snapshot(scope="platform")

        if not snapshot or not snapshot.dashboard_data:
            live = _get_live_extended_metrics_for_public(db)
            live["costs"] = costs_group
            return live

        extended = snapshot.dashboard_data.get("extended", {})
        voice_raw = extended.get("voice", {})
        federation_raw = extended.get("federation", {})
        health_raw = extended.get("health", {})

        voice_public = VoiceMetricsCollector(db).get_public_metrics(voice_raw) if voice_raw else {}
        federation_public = FederationMetricsCollector(db).get_public_metrics(federation_raw) if federation_raw else {}
        health_public = HealthMetricsCollector(db).get_public_metrics(health_raw) if health_raw else {}

        return {
            "voice": _with_group_meta(
                voice_public or {},
                available=bool(voice_public),
                error=None if voice_public else "voice metrics unavailable",
                source="snapshot",
            ),
            "federation": _with_group_meta(
                federation_public or {},
                available=bool(federation_public),
                error=None if federation_public else "federation metrics unavailable",
                source="snapshot",
            ),
            "costs": costs_group,
            "providerHealth": _with_group_meta(
                health_public or {},
                available=bool(health_public),
                error=None if health_public else "provider health metrics unavailable",
                source="snapshot",
            ),
        }
    except Exception as e:
        logger.warning("Failed to get extended metrics for public: %s", e)
        return {
            "voice": _with_group_meta({}, available=False, error=str(e), source="snapshot"),
            "federation": _with_group_meta({}, available=False, error=str(e), source="snapshot"),
            "costs": _with_group_meta({}, available=False, error=str(e), source="live"),
            "providerHealth": _with_group_meta({}, available=False, error=str(e), source="snapshot"),
        }


router = APIRouter()

@router.get("/ui-config")
async def get_public_ui_config(
    request: Request,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Public-safe UI configuration for anonymous/public pages.

    Source of truth is the admin ecosystem (id=1), with hardcoded defaults as fallback.
    This is intentionally minimal and safe to expose publicly.
    """
    await rate_limit_public_endpoint(
        request,
        resource_type="public_ui_config",
        resource_id=0,
        interaction_type="view",
        user=viewer,
    )

    try:
        cfg_mgr = CascadingConfigManager(db)
        content_views, source, inherited = cfg_mgr.get_content_views_config(1)
        public_transparency, pt_source, pt_inherited = cfg_mgr.get_public_transparency_config(1)
        return {
            "content_views": content_views,
            "content_views_source": source,
            "content_views_inherited": inherited,
            "public_transparency": public_transparency,
            "public_transparency_source": pt_source,
            "public_transparency_inherited": pt_inherited,
        }
    except Exception:
        return {
            "content_views": None,
            "content_views_source": "defaults",
            "content_views_inherited": False,
            "public_transparency": {"show_cost_metrics": True},
            "public_transparency_source": "defaults",
            "public_transparency_inherited": False,
        }

@router.get("/analytics-config")
async def get_public_analytics_config(
    request: Request,
    ecosystem_slug: Optional[str] = Query(None, description="Ecosystem slug to get ecosystem-specific GA ID"),
    db: Session = Depends(get_db),
):
    """
    Get Google Analytics configuration for frontend tracking.

    Returns measurement IDs plus tracking/privacy settings seeded from
    ``imports/packages/platform/system/gcp_analytics.yaml``. The browser
    should honor ``privacy.respect_dnt`` and only load gtag when a measurement
    ID is present.
    """
    from modules.seed_gcp_analytics import get_ga_config

    result: Dict[str, Any] = {
        "system_ga_measurement_id": None,
        "ecosystem_ga_measurement_id": None,
        "ecosystem_slug": ecosystem_slug,
        "tracking": {},
        "privacy": {},
        "debug_mode": False,
        "browser_tracking_enabled": False,
    }

    system_config = get_ga_config(db)
    result["system_ga_measurement_id"] = system_config.get("measurement_id")
    result["tracking"] = system_config.get("tracking") or {}
    result["privacy"] = system_config.get("privacy") or {}
    result["debug_mode"] = bool(system_config.get("debug_mode"))

    ecosystem_id: Optional[int] = None
    if ecosystem_slug:
        try:
            ecosystem = db.query(Ecosystem).filter(
                Ecosystem.slug == ecosystem_slug,
                Ecosystem.is_active == True,  # noqa: E712
            ).first()
            if ecosystem:
                ecosystem_id = int(ecosystem.id)
                result["ecosystem_ga_measurement_id"] = ecosystem.ga_measurement_id
                eco_config = get_ga_config(db, ecosystem_id=ecosystem_id)
                if eco_config.get("tracking"):
                    result["tracking"] = eco_config.get("tracking") or result["tracking"]
                if eco_config.get("privacy"):
                    result["privacy"] = eco_config.get("privacy") or result["privacy"]
                if eco_config.get("debug_mode"):
                    result["debug_mode"] = bool(eco_config.get("debug_mode"))
        except Exception:
            pass

    result["browser_tracking_enabled"] = bool(
        result.get("system_ga_measurement_id") or result.get("ecosystem_ga_measurement_id")
    )
    return result


def _public_chat_author_from_content(
    *,
    content: Content,
    db: Session,
    viewer: Optional[User],
    request: Request,
) -> Optional[Dict[str, Any]]:
    """
    Return a minimal "author agent" payload for content items, if the content is associated to an agent
    and that agent is visible to the current viewer.
    """
    # Prefer explicit authorship if present; fall back to associated agent_id for legacy content.
    agent_id = getattr(content, "created_by_agent_id", None) or getattr(content, "agent_id", None)
    if not agent_id:
        return None

    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        return None

    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    perms = checker.can_access(agent, viewer, ip_address)
    if not perms.view:
        return None

    payload = checker.build_public_agent_payload(agent, viewer, ip_address, perms)
    return {
        "id": payload.get("id"),
        "slug": payload.get("slug"),
        "name": payload.get("name"),
        "display_name": payload.get("display_name"),
        "avatar_url": payload.get("avatar_url"),
        "chat_policy": payload.get("chat_policy"),
        "chat_rate_limits": payload.get("chat_rate_limits"),
        "chat_enabled": payload.get("chat_enabled"),
        "can_chat": payload.get("can_chat"),
        "chat_unavailable_reason": payload.get("chat_unavailable_reason"),
    }


def _compute_live_public_platform_stats(
    db: Session,
) -> Dict[str, Any]:
    """
    Live SQL aggregation for public platform statistics.

    Fallback when no dashboard snapshot exists or snapshot counts are empty.
    Prefer ``resolve_public_platform_stats`` for request handlers.
    """
    import logging
    from modules.models import (
        LangGraphWorkflow, MCPToolCallLog, WorkflowExecution,
        SocialPost, SocialRoom, SocialReaction, Reaction, MCPServerDefinition, MCPServerInstance, MCPDiscoveredTool, ProviderModel,
        Task, JobInstall, AgentJobAssignment, JobRelease, JobTemplate,
        AgentMemory, MemoryExtractionTracking, OntologyVersion, FileRecord, Summary,
        Skill, SkillScanResult, InternalProject, InternalIssue, InternalIssueComment, ProjectProvider,
    )
    logger = logging.getLogger(__name__)

    try:
        # Platform-wide entity counts for a consistent status denominator.
        ecosystem_count = db.query(func.count(Ecosystem.id)).scalar() or 0
        agents_total = db.query(func.count(Agent.id)).scalar() or 0
        agent_count = agents_total
        agents_enabled = db.query(func.count(Agent.id)).filter(Agent.enabled == True).scalar() or 0
        agents_disabled = max(0, agents_total - agents_enabled)

        # Count total conversations (platform activity metric)
        conversation_count = db.query(func.count(Conversation.id)).scalar() or 0

        # Count total messages
        message_count = db.query(func.count(Message.id)).scalar() or 0

        # Engagement metrics - comprehensive breakdown using efficient conditional aggregation
        try:
            # Conversation metrics by status and type
            conv_metrics = db.query(
                func.count(case((Conversation.status == 'active', 1))).label('active'),
                func.count(case((Conversation.status == 'archived', 1))).label('archived'),
                func.count(case((Conversation.conversation_type == 'user-agent', 1))).label('user_agent'),
                func.count(case((Conversation.conversation_type == 'agent-agent', 1))).label('agent_agent'),
                func.count(case((Conversation.conversation_type == 'mixed-group', 1))).label('mixed_group'),
                func.count(case((Conversation.conversation_type == 'agent-task', 1))).label('agent_task'),
                func.count(case((Conversation.conversation_type == 'journal', 1))).label('journal'),
                func.avg(Conversation.message_count).label('avg_messages'),
                func.sum(Conversation.total_tokens).label('total_tokens'),
            ).first()

            conversations_active = int(conv_metrics.active or 0) if conv_metrics else 0
            conversations_archived = int(conv_metrics.archived or 0) if conv_metrics else 0
            avg_messages_per_conversation = round(float(conv_metrics.avg_messages or 0), 1) if conv_metrics else 0.0
            total_conversation_tokens = int(conv_metrics.total_tokens or 0) if conv_metrics else 0

            # Build conversations by type dict
            conversations_by_type = {}
            if conv_metrics:
                type_mapping = {
                    'user-agent': int(conv_metrics.user_agent or 0),
                    'agent-agent': int(conv_metrics.agent_agent or 0),
                    'mixed-group': int(conv_metrics.mixed_group or 0),
                    'agent_task': int(conv_metrics.agent_task or 0),
                    'journal': int(conv_metrics.journal or 0),
                }
                conversations_by_type = {k: v for k, v in type_mapping.items() if v > 0}

            # Message metrics by sender type
            msg_metrics = db.query(
                func.count(case((Message.sender == 'user', 1))).label('from_users'),
                func.count(case((Message.sender == 'agent', 1))).label('from_agents'),
                func.count(case((Message.sender == 'system', 1))).label('from_system'),
                func.avg(Message.response_time_ms).label('avg_response_time'),
                func.sum(Message.tokens_used).label('total_tokens'),
            ).first()

            messages_from_users = int(msg_metrics.from_users or 0) if msg_metrics else 0
            messages_from_agents = int(msg_metrics.from_agents or 0) if msg_metrics else 0
            messages_from_system = int(msg_metrics.from_system or 0) if msg_metrics else 0
            avg_response_time_ms = round(float(msg_metrics.avg_response_time or 0), 1) if msg_metrics and msg_metrics.avg_response_time else 0.0
            total_message_tokens = int(msg_metrics.total_tokens or 0) if msg_metrics else 0

            # Temporal metrics - activity in last 24h and 7d
            now = datetime.now(timezone.utc)
            day_ago = now - timedelta(hours=24)
            week_ago = now - timedelta(days=7)

            temporal_metrics = db.query(
                func.count(case((Conversation.created_at >= day_ago, 1))).label('convs_24h'),
                func.count(case((Conversation.created_at >= week_ago, 1))).label('convs_7d'),
            ).first()

            conversations_last_24h = int(temporal_metrics.convs_24h or 0) if temporal_metrics else 0
            conversations_last_7d = int(temporal_metrics.convs_7d or 0) if temporal_metrics else 0

            msg_temporal = db.query(
                func.count(case((Message.created_at >= day_ago, 1))).label('msgs_24h'),
                func.count(case((Message.created_at >= week_ago, 1))).label('msgs_7d'),
            ).first()

            messages_last_24h = int(msg_temporal.msgs_24h or 0) if msg_temporal else 0
            messages_last_7d = int(msg_temporal.msgs_7d or 0) if msg_temporal else 0

            # Unique users who have created conversations
            unique_users_engaged = db.query(func.count(func.distinct(Conversation.created_by_user_id))).filter(
                Conversation.created_by_user_id != None
            ).scalar() or 0

        except Exception as e:
            logger.warning(f"Failed to compute engagement metrics: {e}")
            conversations_active = 0
            conversations_archived = 0
            conversations_by_type = {}
            messages_from_users = 0
            messages_from_agents = 0
            messages_from_system = 0
            avg_messages_per_conversation = 0.0
            avg_response_time_ms = 0.0
            total_conversation_tokens = 0
            total_message_tokens = 0
            conversations_last_24h = 0
            conversations_last_7d = 0
            messages_last_24h = 0
            messages_last_7d = 0
            unique_users_engaged = 0

        # Count content items in accessible ecosystems (blogs, whitepapers, research).
        # Keep the vectorization breakdown scoped to the same visible content set so
        # the top-line document count matches the status buckets users see on /status.
        content_status_rows = db.query(
            Content.vector_processing_status,
            func.count(Content.id),
        ).join(
            Ecosystem, Content.ecosystem_id == Ecosystem.id
        ).filter(
            Ecosystem.access_level == 'public'
        ).group_by(Content.vector_processing_status).all()
        content_status_counts = {
            status: int(count or 0)
            for status, count in content_status_rows
        }
        content_count = sum(content_status_counts.values())

        # Count users
        users_total = db.query(func.count(User.id)).scalar() or 0
        user_count = users_total
        users_superuser = db.query(func.count(User.id)).filter(User.is_superuser == True).scalar() or 0

        # Content secondary data: processing status breakdown
        try:
            content_completed = content_status_counts.get('completed', 0)
            content_processing = sum(
                content_status_counts.get(status, 0)
                for status in {'processing', 'queued'}
            )
            content_failed = content_status_counts.get('failed', 0)
            content_pending = sum(
                content_status_counts.get(status, 0)
                for status in {'not_started', 'pending', None}
            )
        except Exception:
            content_completed = 0
            content_processing = 0
            content_failed = 0
            content_pending = 0

        # File/media metrics from FileRecord
        try:
            files_total = db.query(func.count(FileRecord.id)).scalar() or 0
            files_images = db.query(func.count(FileRecord.id)).filter(
                FileRecord.content_type.like('image/%')
            ).scalar() or 0
            files_videos = db.query(func.count(FileRecord.id)).filter(
                FileRecord.content_type.like('video/%')
            ).scalar() or 0
            files_audio = db.query(func.count(FileRecord.id)).filter(
                FileRecord.content_type.like('audio/%')
            ).scalar() or 0
        except Exception:
            files_total = 0
            files_images = 0
            files_videos = 0
            files_audio = 0

        # Tool call metrics (automation activity) - comprehensive breakdown
        # Uses single efficient query with conditional aggregation for production performance
        try:
            # Note: case, and_, datetime, timedelta already imported at module level

            # Single query for all tool call metrics using conditional aggregation
            tool_metrics = db.query(
                func.count(MCPToolCallLog.id).label('total'),
                func.count(case((MCPToolCallLog.success == True, 1))).label('successful'),
                func.count(case((MCPToolCallLog.success == False, 1))).label('failed'),
                func.avg(MCPToolCallLog.duration_ms).label('avg_duration'),
                func.count(case((MCPToolCallLog.duration_ms < 100, 1))).label('fast'),
                func.count(case((MCPToolCallLog.duration_ms > 1000, 1))).label('slow'),
                func.sum(case((MCPToolCallLog.cost_exempt == False, MCPToolCallLog.action_point_cost), else_=0)).label('points_charged'),
                func.sum(case((MCPToolCallLog.cost_exempt == True, MCPToolCallLog.action_point_cost), else_=0)).label('points_exempt'),
            ).first()

            tool_calls = int(tool_metrics.total or 0)
            tool_calls_successful = int(tool_metrics.successful or 0)
            tool_calls_failed = int(tool_metrics.failed or 0)
            tool_calls_success_rate = round((tool_calls_successful / tool_calls * 100), 1) if tool_calls > 0 else 0.0
            tool_avg_duration_ms = int(tool_metrics.avg_duration or 0)
            tool_calls_fast = int(tool_metrics.fast or 0)
            tool_calls_slow = int(tool_metrics.slow or 0)
            tool_action_points_charged = int(tool_metrics.points_charged or 0)
            tool_action_points_exempt = int(tool_metrics.points_exempt or 0)

            # Tool calls by MCP server category - separate query for grouping
            # Groups by server definition name, then normalizes to category in Python
            server_counts = db.query(
                MCPServerDefinition.name.label('server_name'),
                func.count(MCPToolCallLog.id).label('count')
            ).join(
                MCPServerInstance, MCPToolCallLog.mcp_instance_id == MCPServerInstance.id
            ).join(
                MCPServerDefinition, MCPServerInstance.definition_id == MCPServerDefinition.id
            ).group_by(MCPServerDefinition.name).all()

            # Map server names to categories (e.g., "social-server" -> "social")
            tool_calls_by_category = {}
            for row in server_counts:
                server_name = (row.server_name or 'other').lower().strip()
                # Extract category from server name (take first part before hyphen)
                cat = server_name.split('-')[0] if '-' in server_name else server_name
                cat = cat or 'other'
                # Aggregate counts for same category
                tool_calls_by_category[cat] = tool_calls_by_category.get(cat, 0) + int(row.count or 0)

        except Exception as e:
            logger.debug(f"Tool call metrics query failed: {e}")
            tool_calls = 0
            tool_calls_successful = 0
            tool_calls_failed = 0
            tool_calls_success_rate = 0.0
            tool_avg_duration_ms = 0
            tool_calls_fast = 0
            tool_calls_slow = 0
            tool_action_points_charged = 0
            tool_action_points_exempt = 0
            tool_calls_by_category = {}

        # Count active workflows (automation capabilities)
        try:
            workflow_count = db.query(func.count(LangGraphWorkflow.id)).filter(
                LangGraphWorkflow.is_active == True
            ).scalar() or 0
        except Exception:
            workflow_count = 0

        # Count workflow executions (automation runs)
        try:
            workflow_runs = db.query(func.count(WorkflowExecution.id)).scalar() or 0
        except Exception:
            workflow_runs = 0

        # Count workflow templates and shared workflows (Phase 9)
        try:
            workflow_templates = db.query(func.count(LangGraphWorkflow.id)).filter(
                LangGraphWorkflow.is_template == True,
                LangGraphWorkflow.is_active == True
            ).scalar() or 0
            workflow_shared = db.query(func.count(LangGraphWorkflow.id)).filter(
                LangGraphWorkflow.is_public == True,
                LangGraphWorkflow.is_active == True
            ).scalar() or 0
        except Exception:
            workflow_templates = 0
            workflow_shared = 0

        # Count public skills (published and listed)
        try:
            skills_count = db.query(func.count(Skill.id)).filter(
                Skill.is_published == True,
                Skill.listed == True,
                Skill.visibility.in_(['public', 'system'])
            ).scalar() or 0
        except Exception:
            skills_count = 0

        # Social metrics
        try:
            # Posts (top-level, not comments)
            social_posts = db.query(func.count(SocialPost.id)).filter(
                SocialPost.parent_post_id == None
            ).scalar() or 0
            # Comments (replies to posts)
            social_comments = db.query(func.count(SocialPost.id)).filter(
                SocialPost.parent_post_id != None
            ).scalar() or 0
            # Social rooms
            social_rooms_total = db.query(func.count(SocialRoom.id)).scalar() or 0
            social_rooms_public = db.query(func.count(SocialRoom.id)).filter(
                SocialRoom.visibility_policy["discover"].astext == "public"
            ).scalar() or 0
        except Exception:
            social_posts = 0
            social_comments = 0
            social_rooms_total = 0
            social_rooms_public = 0

        # Content engagement metrics (from engagement analytics service)
        try:
            from modules.services.engagement_analytics_service import get_platform_engagement_metrics
            engagement_metrics = get_platform_engagement_metrics(db)
            content_comments = engagement_metrics.content_comments
            content_reactions = engagement_metrics.content_reactions
            engagement_events = engagement_metrics.engagement_events
            active_discussions = engagement_metrics.active_discussions
            trending_content = engagement_metrics.trending_content
            agent_mentions = engagement_metrics.agent_mentions
            engagement_rate = engagement_metrics.engagement_rate
            comments_by_subject_type = engagement_metrics.comments_by_subject_type
            content_reactions_by_type = engagement_metrics.reactions_by_type
            top_engaged_content = engagement_metrics.top_engaged_content
        except Exception as e:
            logger.debug(f"Content engagement metrics unavailable: {e}")
            content_comments = 0
            content_reactions = 0
            engagement_events = 0
            active_discussions = 0
            trending_content = 0
            agent_mentions = 0
            engagement_rate = 0.0
            comments_by_subject_type = {}
            content_reactions_by_type = {}
            top_engaged_content = []

        # Reaction metrics (both legacy SocialReaction and new polymorphic Reaction)
        try:
            # Legacy post reactions
            legacy_reactions = db.query(func.count(SocialReaction.id)).scalar() or 0
            # New polymorphic reactions
            poly_reactions = db.query(func.count(Reaction.id)).scalar() or 0
            social_reactions = legacy_reactions + poly_reactions

            # Reaction type breakdown (from polymorphic Reaction table)
            reaction_type_counts = db.query(
                Reaction.reaction_type,
                func.count(Reaction.id)
            ).group_by(Reaction.reaction_type).all()
            reactions_by_type = {r[0]: r[1] for r in reaction_type_counts}

            # Add legacy reactions by type
            legacy_type_counts = db.query(
                SocialReaction.reaction_type,
                func.count(SocialReaction.id)
            ).group_by(SocialReaction.reaction_type).all()
            for r_type, count in legacy_type_counts:
                reactions_by_type[r_type] = reactions_by_type.get(r_type, 0) + count

            # Unique reactors (agents + users combined)
            unique_reactor_agents = db.query(func.count(func.distinct(Reaction.reactor_agent_id))).filter(
                Reaction.reactor_agent_id != None
            ).scalar() or 0
            unique_reactor_users = db.query(func.count(func.distinct(Reaction.reactor_user_id))).filter(
                Reaction.reactor_user_id != None
            ).scalar() or 0
            unique_reactors = unique_reactor_agents + unique_reactor_users
        except Exception:
            social_reactions = 0
            reactions_by_type = {}
            unique_reactors = 0

        # Security scan metrics
        try:
            # Total scans
            security_scans_total = db.query(func.count(SkillScanResult.id)).scalar() or 0
            # Safe vs unsafe
            security_scans_safe = db.query(func.count(SkillScanResult.id)).filter(
                SkillScanResult.is_safe == True
            ).scalar() or 0
            security_scans_unsafe = db.query(func.count(SkillScanResult.id)).filter(
                SkillScanResult.is_safe == False
            ).scalar() or 0
            # Findings by severity
            security_critical = db.query(func.sum(SkillScanResult.critical_count)).scalar() or 0
            security_high = db.query(func.sum(SkillScanResult.high_count)).scalar() or 0
            security_total_findings = db.query(func.sum(SkillScanResult.finding_count)).scalar() or 0
            # By target type
            scan_by_target = db.query(
                SkillScanResult.target_type,
                func.count(SkillScanResult.id)
            ).group_by(SkillScanResult.target_type).all()
            scans_by_target_type = {t[0]: t[1] for t in scan_by_target}
            # Average scan duration
            security_avg_duration = db.query(func.avg(SkillScanResult.scan_duration_ms)).scalar() or 0.0
            # Unique tools/servers scanned
            unique_targets_scanned = db.query(func.count(func.distinct(SkillScanResult.target_id))).scalar() or 0
        except Exception:
            security_scans_total = 0
            security_scans_safe = 0
            security_scans_unsafe = 0
            security_critical = 0
            security_high = 0
            security_total_findings = 0
            scans_by_target_type = {}
            security_avg_duration = 0.0
            unique_targets_scanned = 0

        # Infrastructure metrics
        try:
            # MCP servers registered
            mcp_servers = db.query(func.count(MCPServerDefinition.id)).scalar() or 0
            # MCP instances (running server instances)
            mcp_instances_total = db.query(func.count(MCPServerInstance.id)).scalar() or 0
            from modules.mcp.constants import HEALTHY_STATUSES
            mcp_instances_healthy = db.query(func.count(MCPServerInstance.id)).filter(
                MCPServerInstance.status.in_(HEALTHY_STATUSES)
            ).scalar() or 0
            # Tools discovered (count DISTINCT tool names to avoid duplicates across instances)
            tools_discovered = db.query(func.count(func.distinct(MCPDiscoveredTool.tool_name))).scalar() or 0
            # AI models available
            models = db.query(func.count(ProviderModel.id)).filter(
                ProviderModel.is_available == True
            ).scalar() or 0
            # Distinct providers with available models
            providers = db.query(func.count(func.distinct(ProviderModel.provider))).filter(
                ProviderModel.is_available == True
            ).scalar() or 0
        except Exception:
            mcp_servers = 0
            mcp_instances_total = 0
            mcp_instances_healthy = 0
            tools_discovered = 0
            models = 0
            providers = 0

        # Memory metrics - using helper from modules/api/public/stats.py
        memory_data = _get_stats_memory_metrics(db, logger)
        memories_total = memory_data["memories_total"]
        memories_user = memory_data["memories_user"]
        memories_agent = memory_data["memories_agent"]
        memories_ecosystem = memory_data["memories_ecosystem"]
        memories_by_category = memory_data["memories_by_category"]
        memories_by_tier = memory_data["memories_by_tier"]
        memories_high_importance = memory_data["memories_high_importance"]
        memories_low_importance = memory_data["memories_low_importance"]
        memories_avg_importance = memory_data["memories_avg_importance"]
        memories_avg_access_count = memory_data["memories_avg_access_count"]
        memories_never_accessed = memory_data["memories_never_accessed"]
        memories_with_embeddings = memory_data["memories_with_embeddings"]
        memories_last_24h = memory_data["memories_last_24h"]
        memories_last_7d = memory_data["memories_last_7d"]
        extraction_conversations_tracked = memory_data["extraction_conversations_tracked"]
        extraction_pending = memory_data["extraction_pending"]
        extraction_completed = memory_data["extraction_completed"]
        extraction_failed = memory_data["extraction_failed"]
        extraction_messages_pending = memory_data["extraction_messages_pending"]
        extraction_total_errors = memory_data["extraction_total_errors"]
        unique_agents_with_memories = memory_data["unique_agents_with_memories"]

        # Summary metrics - AI-generated summaries of conversations and documents
        try:
            summaries_total = db.query(func.count(Summary.id)).scalar() or 0
        except Exception:
            summaries_total = 0

        # Ontology metrics
        try:
            ontology_versions_active = db.query(func.count(OntologyVersion.id)).filter(
                OntologyVersion.is_active == True
            ).scalar() or 0
            # Get UNIQUE entity types and relationship types across all active ontology schemas
            # (avoids counting same types multiple times when ecosystems share templates)
            entity_type_names: set[str] = set()
            relationship_type_names: set[str] = set()
            active_ontologies = db.query(OntologyVersion).filter(OntologyVersion.is_active == True).all()
            for ont in active_ontologies:
                schema = ont.schema_json or {}
                if isinstance(schema, dict):
                    for et in schema.get('entity_types', []):
                        if isinstance(et, dict) and 'name' in et:
                            entity_type_names.add(et['name'])
                    for rt in schema.get('relationship_types', []):
                        if isinstance(rt, dict) and 'name' in rt:
                            relationship_type_names.add(rt['name'])
            ontology_entity_types = len(entity_type_names)
            ontology_relationship_types = len(relationship_type_names)
        except Exception:
            ontology_versions_active = 0
            ontology_entity_types = 0
            ontology_relationship_types = 0

        # Project metrics - using helper from modules/api/public/stats.py
        project_data = _get_stats_project_metrics(db, logger)
        projects_total = project_data["projects_total"]
        projects_public = project_data["projects_public"]
        projects_private = project_data["projects_private"]
        issues_total = project_data["issues_total"]
        issues_by_status = project_data["issues_by_status"]
        issues_open = project_data["issues_open"]
        issues_closed = project_data["issues_closed"]
        issues_overdue = project_data["issues_overdue"]
        issues_by_priority = project_data["issues_by_priority"]
        issue_comments = project_data["issue_comments"]
        issues_created_24h = project_data["issues_created_24h"]
        issues_created_7d = project_data["issues_created_7d"]
        issues_completed_24h = project_data["issues_completed_24h"]
        issues_completed_7d = project_data["issues_completed_7d"]
        issues_backlog = project_data["issues_backlog"]
        issues_in_progress = project_data["issues_in_progress"]
        providers_total = project_data["providers_total"]
        providers_connected = project_data["providers_connected"]

        # Task metrics
        try:
            tasks_total = db.query(func.count(Task.id)).scalar() or 0
            tasks_scheduled = db.query(func.count(Task.id)).filter(
                Task.status == 'scheduled'
            ).scalar() or 0
            tasks_completed = db.query(func.count(Task.id)).filter(
                Task.status == 'completed'
            ).scalar() or 0
            tasks_failed = db.query(func.count(Task.id)).filter(
                Task.status == 'failed'
            ).scalar() or 0
        except Exception:
            tasks_total = 0
            tasks_scheduled = 0
            tasks_completed = 0
            tasks_failed = 0

        # Job metrics
        try:
            # Total job installs
            job_installs = db.query(func.count(JobInstall.id)).scalar() or 0
            # Total agent-job assignments
            job_assignments = db.query(func.count(AgentJobAssignment.id)).scalar() or 0
            # Agents with at least one job
            agents_with_jobs_subq = db.query(AgentJobAssignment.agent_id).distinct().subquery()
            agents_with_jobs = db.query(func.count(agents_with_jobs_subq.c.agent_id)).scalar() or 0
            # Active agents without jobs
            active_agent_count = db.query(func.count(Agent.id)).filter(Agent.enabled == True).scalar() or 0
            agents_without_jobs = max(0, active_agent_count - agents_with_jobs)
            # Blocked job installs
            blocked_job_installs = db.query(func.count(JobInstall.id)).filter(
                JobInstall.status == 'blocked'
            ).scalar() or 0
            # Scheduled tasks enabled - count tasks with cron schedule set
            scheduled_tasks_enabled = db.query(func.count(Task.id)).filter(
                Task.schedule.isnot(None),
                Task.status != 'cancelled'
            ).scalar() or 0
        except Exception:
            job_installs = 0
            job_assignments = 0
            agents_with_jobs = 0
            agents_without_jobs = 0
            blocked_job_installs = 0
            scheduled_tasks_enabled = 0

        # Org structure metrics - using helper from modules/api/public/stats.py
        org_data = _get_stats_org_metrics(db, logger)
        org_roles_total = org_data["org_roles_total"]
        org_roles_platform = org_data["org_roles_platform"]
        org_roles_ecosystem = org_data["org_roles_ecosystem"]
        org_roles_strategic = org_data["org_roles_strategic"]
        org_roles_tactical = org_data["org_roles_tactical"]
        org_roles_reactive = org_data["org_roles_reactive"]
        org_role_installs = org_data["org_role_installs"]
        org_role_assignments = org_data["org_role_assignments"]
        org_agents_with_roles = org_data["org_agents_with_roles"]
        org_primary_assignments = org_data["org_primary_assignments"]
        org_backup_assignments = org_data["org_backup_assignments"]
        org_filled_roles = org_data["org_filled_roles"]
        org_covered_roles = org_data["org_covered_roles"]
        org_understaffed_roles = org_data["org_understaffed_roles"]
        org_vacant_roles = org_data["org_vacant_roles"]
        org_coverage_percent = org_data["org_coverage_percent"]
        org_fill_percent = org_data["org_fill_percent"]
        org_active_delegations = org_data["org_active_delegations"]

        logger.info(
            f"Public stats: ecosystems={ecosystem_count}, agents={agent_count}, conversations={conversation_count}, "
            f"messages={message_count}, content={content_count}, users={user_count}, tool_calls={tool_calls}, "
            f"workflows={workflow_count}, posts={social_posts}, rooms_total={social_rooms_total}, "
            f"rooms_public={social_rooms_public}, mcp_servers={mcp_servers}, models={models}, tasks={tasks_total}, "
            f"job_installs={job_installs}, job_assignments={job_assignments}, projects={projects_total}, "
            f"issues={issues_total}, org_roles={org_roles_total}, org_coverage={org_coverage_percent}%"
        )

        # Return structured format with logical groupings
        return {
            # Structured format - grouped by category
            "entities": _with_group_meta({
                "ecosystems": ecosystem_count,
                "users": user_count,
                "agents": agent_count,
                # Secondary data
                "agentsTotal": agents_total,
                "agentsEnabled": agents_enabled,
                "agentsDisabled": agents_disabled,
                "usersTotal": users_total,
                "usersSuperuser": users_superuser,
            }, source="live", scope="platform"),
            "engagement": _with_group_meta({
                "conversations": conversation_count,
                "messages": message_count,
                # Conversation status breakdown
                "conversationsActive": conversations_active,
                "conversationsArchived": conversations_archived,
                # Conversation type breakdown
                "conversationsByType": conversations_by_type,
                # Message sender breakdown
                "messagesFromUsers": messages_from_users,
                "messagesFromAgents": messages_from_agents,
                "messagesFromSystem": messages_from_system,
                # Temporal metrics
                "conversationsLast24h": conversations_last_24h,
                "conversationsLast7d": conversations_last_7d,
                "messagesLast24h": messages_last_24h,
                "messagesLast7d": messages_last_7d,
                # Participation metrics
                "uniqueUsersEngaged": unique_users_engaged,
                "avgMessagesPerConversation": avg_messages_per_conversation,
                # Performance metrics
                "avgResponseTimeMs": avg_response_time_ms,
                "totalTokens": total_conversation_tokens + total_message_tokens,
            }, source="live", scope="platform"),
            "content": _with_group_meta({
                "documents": content_count,
                # Secondary data - processing status
                "completed": content_completed,
                "processing": content_processing,
                "failed": content_failed,
                "pending": content_pending,
                # Summaries
                "summaries": summaries_total,
                # File/media counts
                "files": files_total,
                "images": files_images,
                "videos": files_videos,
                "audio": files_audio,
            }, source="live", scope="public_accessible"),
            "automation": _with_group_meta({
                "workflows": workflow_count,
                "workflowRuns": workflow_runs,
                "workflowTemplates": workflow_templates,
                "workflowShared": workflow_shared,
                "toolCalls": tool_calls,
                # Tool call outcome breakdown
                "toolCallsSuccessful": tool_calls_successful,
                "toolCallsFailed": tool_calls_failed,
                "toolCallsSuccessRate": tool_calls_success_rate,
                # Tool calls by MCP server category
                "toolCallsByCategory": tool_calls_by_category,
                # Performance metrics
                "toolAvgDurationMs": tool_avg_duration_ms,
                "toolCallsFast": tool_calls_fast,  # <100ms
                "toolCallsSlow": tool_calls_slow,  # >1000ms
                # Cost metrics
                "actionPointsCharged": tool_action_points_charged,
                "actionPointsExempt": tool_action_points_exempt,
            }, source="live", scope="platform"),
            "social": _with_group_meta({
                "posts": social_posts,
                "comments": social_comments,
                "rooms": social_rooms_total,
                "roomsPublic": social_rooms_public,
                "reactions": social_reactions,
                "engagementEvents": engagement_events,
                "reactionsByType": reactions_by_type,
                "uniqueReactors": unique_reactors,
            }, source="live", scope="platform"),
            "contentEngagement": _with_group_meta({
                "contentComments": content_comments,
                "contentReactions": content_reactions,
                "activeDiscussions": active_discussions,
                "trendingContent": trending_content,
                "agentMentions": agent_mentions,
                "engagementRate": engagement_rate,
                "commentsBySubjectType": comments_by_subject_type,
                "reactionsByType": content_reactions_by_type,
                "topEngagedContent": top_engaged_content,
            }, source="live", scope="platform"),
            "security": _with_group_meta({
                "scansTotal": security_scans_total,
                "scansSafe": security_scans_safe,
                "scansUnsafe": security_scans_unsafe,
                "criticalFindings": security_critical,
                "highFindings": security_high,
                "totalFindings": security_total_findings,
                "scansByTargetType": scans_by_target_type,
                "avgScanDurationMs": round(security_avg_duration, 1) if security_avg_duration else 0.0,
                "uniqueTargetsScanned": unique_targets_scanned,
            }, source="live", scope="platform"),
            "infrastructure": _with_group_meta({
                "mcpServers": mcp_servers,
                "mcpInstances": mcp_instances_total,
                "mcpInstancesHealthy": mcp_instances_healthy,
                "toolsDiscovered": tools_discovered,
                "models": models,
                "providers": providers,
            }, source="live", scope="platform"),
            "tasks": _with_group_meta({
                "total": tasks_total,
                "scheduled": tasks_scheduled,
                "completed": tasks_completed,
                "failed": tasks_failed,
            }, source="live", scope="platform"),
            "jobs": _with_group_meta({
                "installs": job_installs,
                "assignments": job_assignments,
                "agentsWithJobs": agents_with_jobs,
                "agentsWithoutJobs": agents_without_jobs,
                "blockedInstalls": blocked_job_installs,
                "scheduledTasksEnabled": scheduled_tasks_enabled,
            }, source="live", scope="platform"),
            # New categories
            "memory": _with_group_meta({
                "total": memories_total,
                # By entity type
                "userMemories": memories_user,
                "agentMemories": memories_agent,
                "ecosystemMemories": memories_ecosystem,
                # By category breakdown
                "byCategory": memories_by_category,
                # By tier breakdown
                "byTier": memories_by_tier,
                # Importance metrics
                "highImportance": memories_high_importance,
                "lowImportance": memories_low_importance,
                "avgImportance": memories_avg_importance,
                # Access patterns
                "avgAccessCount": memories_avg_access_count,
                "neverAccessed": memories_never_accessed,
                "withEmbeddings": memories_with_embeddings,
                # Temporal metrics
                "last24h": memories_last_24h,
                "last7d": memories_last_7d,
                # Extraction tracking
                "extractionConversationsTracked": extraction_conversations_tracked,
                "extractionPending": extraction_pending,
                "extractionCompleted": extraction_completed,
                "extractionFailed": extraction_failed,
                "extractionMessagesPending": extraction_messages_pending,
                "extractionErrors": extraction_total_errors,
                # Participation
                "uniqueAgentsWithMemories": unique_agents_with_memories,
            }, available=memory_data.get("available", True), error=memory_data.get("error"), source=memory_data.get("source", "live"), scope="platform"),
            "ontology": _with_group_meta({
                "activeVersions": ontology_versions_active,
                "entityTypes": ontology_entity_types,
                "relationshipTypes": ontology_relationship_types,
            }, source="live", scope="platform"),
            "projects": _with_group_meta({
                "total": projects_total,
                "public": projects_public,
                "private": projects_private,
                # Issue metrics
                "issues": issues_total,
                "issuesBacklog": issues_backlog,
                "issuesInProgress": issues_in_progress,
                "issuesOpen": issues_open,
                "issuesClosed": issues_closed,
                "issuesOverdue": issues_overdue,
                # Breakdown by status
                "issuesByStatus": issues_by_status,
                # Breakdown by priority
                "issuesByPriority": issues_by_priority,
                # Comments
                "issueComments": issue_comments,
                # Temporal metrics
                "issuesCreated24h": issues_created_24h,
                "issuesCreated7d": issues_created_7d,
                "issuesCompleted24h": issues_completed_24h,
                "issuesCompleted7d": issues_completed_7d,
                # Providers
                "providersTotal": providers_total,
                "providersConnected": providers_connected,
            }, available=project_data.get("available", True), error=project_data.get("error"), source=project_data.get("source", "live"), scope="platform"),
            "organization": _with_group_meta({
                "roles": org_roles_total,
                "rolesPlatform": org_roles_platform,
                "rolesEcosystem": org_roles_ecosystem,
                # By temporal layer
                "rolesStrategic": org_roles_strategic,
                "rolesTactical": org_roles_tactical,
                "rolesReactive": org_roles_reactive,
                # Installs and assignments
                "roleInstalls": org_role_installs,
                "roleAssignments": org_role_assignments,
                "agentsWithRoles": org_agents_with_roles,
                # Assignment types
                "primaryAssignments": org_primary_assignments,
                "backupAssignments": org_backup_assignments,
                # Coverage
                "filledRoles": org_filled_roles,
                "coveredRoles": org_covered_roles,
                "understaffedRoles": org_understaffed_roles,
                "vacantRoles": org_vacant_roles,
                "coveragePercent": org_coverage_percent,
                "fillPercent": org_fill_percent,
                # Delegations
                "activeDelegations": org_active_delegations,
            }, available=org_data.get("available", True), error=org_data.get("error"), source=org_data.get("source", "live"), scope="platform"),
            # Extended metrics from dashboard snapshot (voice, federation, costs, health)
            **_get_extended_metrics_for_public(db),
            # Flat format for backward compatibility
            "_flat": {
                "ecosystems": ecosystem_count,
                "agents": agent_count,
                "agents_total": agents_total,
                "agents_enabled": agents_enabled,
                "agents_disabled": agents_disabled,
                "conversations": conversation_count,
                "messages": message_count,
                "conversations_active": conversations_active,
                "conversations_archived": conversations_archived,
                "conversations_by_type": conversations_by_type,
                "messages_from_users": messages_from_users,
                "messages_from_agents": messages_from_agents,
                "messages_from_system": messages_from_system,
                "conversations_last_24h": conversations_last_24h,
                "conversations_last_7d": conversations_last_7d,
                "messages_last_24h": messages_last_24h,
                "messages_last_7d": messages_last_7d,
                "unique_users_engaged": unique_users_engaged,
                "avg_messages_per_conversation": avg_messages_per_conversation,
                "avg_response_time_ms": avg_response_time_ms,
                "total_tokens": total_conversation_tokens + total_message_tokens,
                "content": content_count,
                "content_completed": content_completed,
                "content_processing": content_processing,
                "content_failed": content_failed,
                "content_pending": content_pending,
                "files_total": files_total,
                "files_images": files_images,
                "files_videos": files_videos,
                "files_audio": files_audio,
                "summaries": summaries_total,
                "users": user_count,
                "users_total": users_total,
                "users_superuser": users_superuser,
                "tool_calls": tool_calls,
                "tool_calls_successful": tool_calls_successful,
                "tool_calls_failed": tool_calls_failed,
                "tool_calls_success_rate": tool_calls_success_rate,
                "tool_calls_by_category": tool_calls_by_category,
                "tool_avg_duration_ms": tool_avg_duration_ms,
                "tool_calls_fast": tool_calls_fast,
                "tool_calls_slow": tool_calls_slow,
                "action_points_charged": tool_action_points_charged,
                "action_points_exempt": tool_action_points_exempt,
                "skills": skills_count,
                "workflows": workflow_count,
                "workflow_runs": workflow_runs,
                "workflow_templates": workflow_templates,
                "workflow_shared": workflow_shared,
                "social_posts": social_posts,
                "social_comments": social_comments,
                "social_rooms": social_rooms_total,
                "social_rooms_public": social_rooms_public,
                "social_reactions": social_reactions,
                "reactions_by_type": reactions_by_type,
                "unique_reactors": unique_reactors,
                "security_scans_total": security_scans_total,
                "security_scans_safe": security_scans_safe,
                "security_scans_unsafe": security_scans_unsafe,
                "security_critical_findings": security_critical,
                "security_high_findings": security_high,
                "security_total_findings": security_total_findings,
                "security_scans_by_target": scans_by_target_type,
                "security_avg_duration_ms": round(security_avg_duration, 1) if security_avg_duration else 0.0,
                "security_unique_targets": unique_targets_scanned,
                "mcp_servers": mcp_servers,
                "mcp_instances": mcp_instances_total,
                "mcp_instances_healthy": mcp_instances_healthy,
                "tools_discovered": tools_discovered,
                "models": models,
                "providers": providers,
                "tasks_total": tasks_total,
                "tasks_scheduled": tasks_scheduled,
                "tasks_completed": tasks_completed,
                "tasks_failed": tasks_failed,
                "job_installs": job_installs,
                "job_assignments": job_assignments,
                "agents_with_jobs": agents_with_jobs,
                "agents_without_jobs": agents_without_jobs,
                "blocked_job_installs": blocked_job_installs,
                "scheduled_tasks_enabled": scheduled_tasks_enabled,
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
                "extraction_errors": extraction_total_errors,
                "unique_agents_with_memories": unique_agents_with_memories,
                "ontology_versions": ontology_versions_active,
                "ontology_entity_types": ontology_entity_types,
                "ontology_relationship_types": ontology_relationship_types,
                "projects_total": projects_total,
                "projects_public": projects_public,
                "projects_private": projects_private,
                "issues_total": issues_total,
                "issues_open": issues_open,
                "issues_closed": issues_closed,
                "issues_overdue": issues_overdue,
                "issues_by_status": issues_by_status,
                "issues_by_priority": issues_by_priority,
                "issue_comments": issue_comments,
                "issues_created_24h": issues_created_24h,
                "issues_created_7d": issues_created_7d,
                "issues_completed_24h": issues_completed_24h,
                "issues_completed_7d": issues_completed_7d,
                "project_providers_total": providers_total,
                "project_providers_connected": providers_connected,
                # Org structure
                "org_roles": org_roles_total,
                "org_roles_platform": org_roles_platform,
                "org_roles_ecosystem": org_roles_ecosystem,
                "org_roles_strategic": org_roles_strategic,
                "org_roles_tactical": org_roles_tactical,
                "org_roles_reactive": org_roles_reactive,
                "org_role_installs": org_role_installs,
                "org_role_assignments": org_role_assignments,
                "org_agents_with_roles": org_agents_with_roles,
                "org_primary_assignments": org_primary_assignments,
                "org_backup_assignments": org_backup_assignments,
                "org_filled_roles": org_filled_roles,
                "org_vacant_roles": org_vacant_roles,
                "org_coverage_percent": org_coverage_percent,
                "org_active_delegations": org_active_delegations,
            }
        }
    except Exception as e:
        logger.error(f"Error getting public stats: {e}", exc_info=True)
        # Return zeros on error rather than failing (structured format)
        return {
            "entities": {"ecosystems": 0, "users": 0, "agents": 0, "agentsTotal": 0, "agentsEnabled": 0, "agentsDisabled": 0, "usersTotal": 0, "usersSuperuser": 0},
            "engagement": {"conversations": 0, "messages": 0, "conversationsActive": 0, "conversationsArchived": 0, "conversationsByType": {}, "messagesFromUsers": 0, "messagesFromAgents": 0, "messagesFromSystem": 0, "conversationsLast24h": 0, "conversationsLast7d": 0, "messagesLast24h": 0, "messagesLast7d": 0, "uniqueUsersEngaged": 0, "avgMessagesPerConversation": 0.0, "avgResponseTimeMs": 0.0, "totalTokens": 0},
            "content": {"documents": 0, "completed": 0, "processing": 0, "failed": 0, "pending": 0, "files": 0, "images": 0, "videos": 0, "audio": 0},
            "automation": {"workflows": 0, "workflowRuns": 0, "workflowTemplates": 0, "workflowShared": 0, "toolCalls": 0, "toolCallsSuccessful": 0, "toolCallsFailed": 0, "toolCallsSuccessRate": 0.0, "toolCallsByCategory": {}, "toolAvgDurationMs": 0, "toolCallsFast": 0, "toolCallsSlow": 0, "actionPointsCharged": 0, "actionPointsExempt": 0},
            "social": {"posts": 0, "comments": 0, "rooms": 0, "reactions": 0, "engagementEvents": 0, "reactionsByType": {}, "uniqueReactors": 0},
            "contentEngagement": {"contentComments": 0, "contentReactions": 0, "activeDiscussions": 0, "trendingContent": 0, "agentMentions": 0, "engagementRate": 0.0, "commentsBySubjectType": {}, "reactionsByType": {}, "topEngagedContent": []},
            "infrastructure": {"mcpServers": 0, "mcpInstances": 0, "mcpInstancesHealthy": 0, "toolsDiscovered": 0, "models": 0, "providers": 0},
            "tasks": {"total": 0, "scheduled": 0, "completed": 0, "failed": 0},
            "jobs": {"installs": 0, "assignments": 0, "agentsWithJobs": 0, "agentsWithoutJobs": 0, "blockedInstalls": 0, "scheduledTasksEnabled": 0},
            "memory": {"total": 0, "userMemories": 0, "agentMemories": 0, "ecosystemMemories": 0, "byCategory": {}, "byTier": {}, "highImportance": 0, "lowImportance": 0, "avgImportance": 0.0, "avgAccessCount": 0.0, "neverAccessed": 0, "withEmbeddings": 0, "last24h": 0, "last7d": 0, "extractionConversationsTracked": 0, "extractionPending": 0, "extractionCompleted": 0, "extractionFailed": 0, "extractionMessagesPending": 0, "extractionErrors": 0, "uniqueAgentsWithMemories": 0},
            "ontology": {"activeVersions": 0, "entityTypes": 0, "relationshipTypes": 0},
            "projects": {"total": 0, "public": 0, "private": 0, "issues": 0, "issuesOpen": 0, "issuesClosed": 0, "issuesOverdue": 0, "issuesByStatus": {}, "issuesByPriority": {}, "issueComments": 0, "issuesCreated24h": 0, "issuesCreated7d": 0, "issuesCompleted24h": 0, "issuesCompleted7d": 0, "providersTotal": 0, "providersConnected": 0},
            "organization": {"roles": 0, "rolesPlatform": 0, "rolesEcosystem": 0, "rolesStrategic": 0, "rolesTactical": 0, "rolesReactive": 0, "roleInstalls": 0, "roleAssignments": 0, "agentsWithRoles": 0, "primaryAssignments": 0, "backupAssignments": 0, "filledRoles": 0, "vacantRoles": 0, "coveragePercent": 0.0, "activeDelegations": 0},
            # Extended metrics (fallback zeros)
            "voice": {"voiceSessions": 0, "voiceSessionsActive": 0, "voiceSessionsEnded": 0, "avgSessionDurationSec": 0.0, "phoneMessages": 0, "phoneMessagesInbound": 0, "phoneMessagesOutbound": 0},
            "federation": {"peersTotal": 0, "peersReachable": 0, "peersBlocked": 0, "invocationsTotal": 0, "invocationsSuccessRate": 0.0, "avgResponseTimeMs": 0.0, "activityPubActors": 0, "activityPubFollowers": 0},
            "costs": {
                "available": False,
                "error": "cost metrics unavailable",
                "source": "live",
                "trackedUsd24h": None,
                "trackedUsd7d": None,
                "providerBalanceStatus": {
                    "overall": "unknown",
                    "summary": "cost metrics unavailable",
                },
            },
            "providerHealth": {"providersTotal": 0, "providersHealthy": 0, "circuitBreakersOpen": 0, "avgSuccessRate": 0.0, "avgLatencyMs": 0.0, "degradedAgents": 0, "degradedEcosystems": 0},
            "_flat": {
                "ecosystems": 0, "agents": 0, "agents_total": 0, "agents_enabled": 0, "agents_disabled": 0,
                "conversations": 0, "messages": 0, "content": 0,
                "content_completed": 0, "content_processing": 0, "content_failed": 0, "content_pending": 0,
                "files_total": 0, "files_images": 0, "files_videos": 0, "files_audio": 0,
                "users": 0, "users_total": 0, "users_superuser": 0,
                "tool_calls": 0, "tool_calls_successful": 0, "tool_calls_failed": 0, "tool_calls_success_rate": 0.0, "tool_calls_by_category": {}, "tool_avg_duration_ms": 0, "tool_calls_fast": 0, "tool_calls_slow": 0, "action_points_charged": 0, "action_points_exempt": 0, "workflows": 0, "workflow_runs": 0, "workflow_templates": 0, "workflow_shared": 0,
                "social_posts": 0, "social_comments": 0, "social_rooms": 0,
                "mcp_servers": 0, "mcp_instances": 0, "mcp_instances_healthy": 0, "tools_discovered": 0,
                "models": 0, "providers": 0,
                "tasks_total": 0, "tasks_scheduled": 0, "tasks_completed": 0, "tasks_failed": 0,
                "job_installs": 0, "job_assignments": 0, "agents_with_jobs": 0, "agents_without_jobs": 0,
                "blocked_job_installs": 0, "scheduled_tasks_enabled": 0,
                "memories_total": 0, "ontology_versions": 0, "ontology_entity_types": 0, "ontology_relationship_types": 0,
                "projects_total": 0, "issues_total": 0, "issues_open": 0, "issues_closed": 0,
                "project_providers_total": 0, "project_providers_connected": 0,
                "org_roles": 0, "org_role_installs": 0, "org_role_assignments": 0, "org_coverage_percent": 0.0,
            }
        }


@router.get("/stats")
async def get_public_platform_stats(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    """
    Public platform statistics for /stats, landing, and footer surfaces.

    Reads the latest platform ``DashboardSnapshot`` when available (same
    contract as ``/api/public/status`` public_stats). Falls back to live SQL
    aggregation only when no snapshot row exists or counts are empty.
    """
    ttl_seconds = _public_status_cache_ttl_seconds()
    now_ts = time.time()
    cached_payload = _PUBLIC_STATS_CACHE.get("payload")
    cached_ts = float(_PUBLIC_STATS_CACHE.get("ts") or 0.0)
    cached_etag = safe_str(_PUBLIC_STATS_CACHE.get("etag") or "")
    if cached_payload and (now_ts - cached_ts) < max(1, ttl_seconds):
        etag = cached_etag or _hash_etag(cached_payload)
        inm = (request.headers.get("if-none-match") or "").strip().strip('"')
        response.headers["Cache-Control"] = f"public, max-age={ttl_seconds}"
        response.headers["ETag"] = f"\"{etag}\""
        if inm and inm == etag:
            response.status_code = 304
            return {}
        return cached_payload

    stats, meta = resolve_public_platform_stats(db)
    payload: Dict[str, Any] = {**stats, "_meta": meta}

    etag = _hash_etag(payload)
    _PUBLIC_STATS_CACHE["ts"] = now_ts
    _PUBLIC_STATS_CACHE["etag"] = etag
    _PUBLIC_STATS_CACHE["payload"] = payload

    inm = (request.headers.get("if-none-match") or "").strip().strip('"')
    response.headers["Cache-Control"] = f"public, max-age={ttl_seconds}"
    response.headers["ETag"] = f"\"{etag}\""
    if inm and inm == etag:
        response.status_code = 304
        return {}
    return payload


@router.get("/status")
async def get_public_status(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Public status dashboard snapshot.

    Goals:
    - Secure: do not leak secrets, credentials, or internal-only endpoints
    - Fast: cached with ETag + Cache-Control
    - Useful: combines public stats + dashboard snapshot freshness + integrity + DB health
    """
    # Rate limit (higher limits for authenticated viewers when present)
    await rate_limit_public_endpoint(
        request,
        resource_type="platform_status",
        resource_id=0,
        interaction_type="view",
        user=viewer,
    )

    # In-process cache (best-effort). Cache TTL is intentionally short; clients also cache via headers.
    try:
        ttl_seconds = int(float((os.getenv("PUBLIC_STATUS_CACHE_SECONDS") or "").strip() or "30"))
    except Exception:
        ttl_seconds = 30

    now_ts = time.time()
    cached_payload = _PUBLIC_STATUS_CACHE.get("payload")
    cached_ts = float(_PUBLIC_STATUS_CACHE.get("ts") or 0.0)
    cached_etag = safe_str(_PUBLIC_STATUS_CACHE.get("etag") or "")
    if cached_payload and (now_ts - cached_ts) < max(1, ttl_seconds):
        etag = cached_etag or _hash_etag(cached_payload)
        inm = (request.headers.get("if-none-match") or "").strip().strip('"')
        response.headers["Cache-Control"] = f"public, max-age={ttl_seconds}"
        response.headers["ETag"] = f"\"{etag}\""
        if inm and inm == etag:
            response.status_code = 304
            return {}
        return cached_payload

    payload = await build_public_status_payload(
        db=db,
        public_base_url=get_public_base_url(request),
        ttl_seconds=ttl_seconds,
    )

    etag = _hash_etag(payload)
    _PUBLIC_STATUS_CACHE["ts"] = now_ts
    _PUBLIC_STATUS_CACHE["etag"] = etag
    _PUBLIC_STATUS_CACHE["payload"] = payload

    inm = (request.headers.get("if-none-match") or "").strip().strip('"')
    response.headers["Cache-Control"] = f"public, max-age={ttl_seconds}"
    response.headers["ETag"] = f"\"{etag}\""
    if inm and inm == etag:
        response.status_code = 304
        return {}
    return payload

async def build_public_status_payload(
    *,
    db: Session,
    public_base_url: Optional[str],
    ttl_seconds: int,
) -> Dict[str, Any]:
    """Build the canonical tracked platform status payload."""
    public_base_url = public_base_url or ""

    # Instance metadata (safe to publish)
    instance_meta = _get_cached_public_instance_metadata(
        db,
        public_base_url=public_base_url,
        ttl_seconds=ttl_seconds,
    )

    snapshot = _get_latest_platform_snapshot(db)
    snapshot_public = _extract_public_dashboard_snapshot(snapshot)
    stats, _stats_meta = resolve_public_platform_stats(db, snapshot=snapshot)

    # Database health (migration + connectivity) - sanitize to avoid leaking connection strings
    db_health_out: Dict[str, Any] = {"healthy": False, "summary": "", "checks": {}}
    try:
        from modules.database_health import DatabaseHealthCheck, MigrationStatus

        engine = db.get_bind()
        checker = DatabaseHealthCheck(engine)  # type: ignore[arg-type]
        connectivity = checker.check_database_connectivity()
        if os.getenv("PUBLIC_STATUS_CHECK_MIGRATIONS", "").lower() in {"1", "true", "yes"}:
            migrations = checker.cached_check_migration_status(ttl_seconds=max(30, ttl_seconds))
        else:
            migrations = {
                "status": MigrationStatus.UP_TO_DATE,
                "message": "Migration check skipped for public status; use readiness/integrity endpoints for deploy gates.",
                "pending_migrations": [],
            }
        db_healthy = bool(connectivity.get("connected")) and migrations.get("status") == MigrationStatus.UP_TO_DATE
        pending_migrations = migrations.get("pending_migrations") if isinstance(migrations.get("pending_migrations"), list) else []
        db_health_out = {
            "healthy": db_healthy,
            "summary": "[OK] Database is healthy and ready" if db_healthy else "Database health issues detected",
            "checks": {
                "connectivity": {
                    "connected": bool(connectivity.get("connected", False)),
                    "message": safe_str(connectivity.get("message") or ""),
                },
                "migrations": {
                    "status": safe_str(getattr(migrations.get("status"), "value", None) or migrations.get("status") or ""),
                    "message": safe_str(migrations.get("message") or ""),
                    "pending_migrations_count": len(pending_migrations),
                },
            },
        }
    except Exception as e:
        db_health_out = {
            "healthy": False,
            "summary": "Database health check error",
            "checks": {"error": {"message": safe_str(e)}},
        }

    integrity = (
        db.query(SystemIntegrityReport)
        .filter(SystemIntegrityReport.scope == "platform", SystemIntegrityReport.ecosystem_id.is_(None))
        .order_by(SystemIntegrityReport.created_at.desc())
        .first()
    )
    integrity_public = _sanitize_integrity_report(integrity)

    deployment_diag = _get_deployment_diagnostics()
    degradation_health = _get_degradation_health(db)
    federation_metrics = _get_federation_metrics(db)

    integrity_status = (integrity_public or {}).get("status", "unknown")
    platform_status = _derive_platform_status(
        db_healthy=db_health_out.get("healthy", False),
        integrity_status=str(integrity_status).lower(),
        degradation_health=degradation_health,
        integrity_effect=(integrity_public or {}).get("public_status_effect") if isinstance(integrity_public, dict) else None,
        error_count=0,
    )

    return {
        "meta": {
            "generated_at": _utc_now_iso(),
            "cache_ttl_seconds": ttl_seconds,
            "public_base_url": public_base_url,
        },
        "platform_status": platform_status,
        "instance": instance_meta,
        "public_stats": stats,
        "health": degradation_health,
        "federation": federation_metrics,
        "checks": {
            "database": db_health_out,
            "dashboard_snapshot": snapshot_public,
            "integrity": integrity_public,
            "deployment": deployment_diag,
        },
    }

@router.get("/status/triage")
async def get_public_status_triage(
    request: Request,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Real-time triage endpoint for remote diagnostics.

    Unlike /status which uses cached snapshots, this computes key metrics live.
    Useful for troubleshooting when snapshots may be stale.

    No authentication required, but rate-limited more strictly.
    """
    from modules.models import MCPServerInstance, ProviderModel, Content, FileRecord, AgentMemory, Ecosystem, Agent
    from sqlalchemy import func

    await rate_limit_public_endpoint(
        request,
        resource_type="platform_triage",
        resource_id=0,
        interaction_type="view",
        user=viewer,
    )

    try:
        # MCP health (real-time)
        mcp_total = db.query(MCPServerInstance).filter(MCPServerInstance.enabled == True).count()
        mcp_healthy = db.query(MCPServerInstance).filter(
            MCPServerInstance.enabled == True,
            MCPServerInstance.status.in_(["active", "running", "healthy", "external"])
        ).count()
        mcp_unhealthy = db.query(MCPServerInstance).filter(
            MCPServerInstance.enabled == True,
            MCPServerInstance.status.in_(["error", "pending", "failed"])
        ).count()

        # Models (real-time)
        models_total = db.query(ProviderModel).filter(ProviderModel.is_available == True).count()

        # Content vectorization (real-time)
        content_total = db.query(Content).count()
        content_indexed = db.query(Content).filter(
            Content.vector_processing_status == "completed"
        ).count()
        content_processing = db.query(Content).filter(
            Content.vector_processing_status.in_(["processing", "queued"])
        ).count()
        content_failed = db.query(Content).filter(
            Content.vector_processing_status == "failed"
        ).count()

        # Files (real-time)
        files_total = db.query(FileRecord).count()

        # Memories (real-time)
        memories_total = db.query(AgentMemory).count()

        # Ecosystems and agents (real-time)
        ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).count()
        agents = db.query(Agent).filter(Agent.enabled == True).count()

        # Database connectivity check (if we got here, queries above succeeded)
        db_ok = True

        return {
            "generated_at": _utc_now_iso(),
            "mode": "live",
            "database": {"connected": db_ok},
            "mcp": {
                "total_active": mcp_total,
                "healthy": mcp_healthy,
                "unhealthy": mcp_unhealthy,
            },
            "models": {"available": models_total},
            "content": {
                "total": content_total,
                "indexed": content_indexed,
                "processing": content_processing,
                "failed": content_failed,
            },
            "files": {"total": files_total},
            "memories": {"total": memories_total},
            "entities": {
                "ecosystems": ecosystems,
                "agents": agents,
            },
        }
    except Exception as e:
        error_id = uuid.uuid4().hex[:12]
        logger.error("Public diagnostics error: ref=%s error=%s", error_id, e)
        return {
            "generated_at": _utc_now_iso(),
            "mode": "live",
            "error": _build_safe_public_error("Diagnostics unavailable", error_id),
        }


@router.get("/status/scheduler")
async def get_public_scheduler_status(
    request: Request,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Public scheduler status for remote debugging.

    Exposes:
    - Configured Celery beat tasks and their schedules
    - Recent task execution health from PeriodicTaskHealth
    - Critical task status (have they run recently?)

    No authentication required, but rate-limited.
    """
    from modules.models import PeriodicTaskHealth
    from modules.celery_app import celery_app
    from datetime import timedelta

    await rate_limit_public_endpoint(
        request,
        resource_type="platform_scheduler",
        resource_id=0,
        interaction_type="view",
        user=viewer,
    )

    now = datetime.now(timezone.utc)
    result = {
        "generated_at": now.isoformat(),
        "beat_schedule": {},
        "recent_executions": [],
        "critical_tasks": {},
        "summary": {},
    }

    try:
        # 1. Beat schedule configuration
        beat_schedule = celery_app.conf.beat_schedule or {}
        for task_name, task_config in beat_schedule.items():
            schedule = task_config.get("schedule")
            schedule_str = "unknown"
            next_run = None

            # Parse schedule to human-readable format
            if hasattr(schedule, "_orig_minute"):
                # crontab schedule
                schedule_str = f"crontab(minute={schedule._orig_minute}, hour={schedule._orig_hour})"
                try:
                    cron_expr = f"{schedule._orig_minute} {schedule._orig_hour} * * *"
                    iter = croniter(cron_expr, now)
                    next_run = iter.get_next(datetime).isoformat()
                except Exception:
                    pass
            elif hasattr(schedule, "total_seconds"):
                # timedelta schedule
                secs = int(schedule.total_seconds())
                schedule_str = f"every {secs}s"

            result["beat_schedule"][task_name] = {
                "task": task_config.get("task"),
                "schedule": schedule_str,
                "queue": task_config.get("options", {}).get("queue", "default"),
                "next_run": next_run,
            }

        # 2. Recent task executions from PeriodicTaskHealth
        recent_threshold = now - timedelta(hours=1)
        recent_health = (
            db.query(PeriodicTaskHealth)
            .filter(PeriodicTaskHealth.updated_at >= recent_threshold)
            .order_by(PeriodicTaskHealth.updated_at.desc())
            .limit(50)
            .all()
        )

        for health in recent_health:
            # Determine status based on last_status field
            status = "healthy" if health.last_status == "success" else "failing"

            result["recent_executions"].append({
                "task_name": health.task_name,
                "updated_at": health.updated_at.isoformat() if health.updated_at else None,
                "last_status": health.last_status,
                "last_success_at": health.last_success_at.isoformat() if health.last_success_at else None,
                "last_failure_at": health.last_failure_at.isoformat() if health.last_failure_at else None,
                "last_runtime_ms": health.last_runtime_ms,
                "last_error": health.last_error[:200] if health.last_error else None,
                "status": status,
            })

        # 3. Critical task health check
        # Map friendly names to actual Celery task names (from beat_schedule)
        critical_tasks = {
            "memory-extraction": {
                "task": "modules.tasks.memory_tasks.extract_memories",
                "expected_interval_minutes": 15,
            },
            "memory-consolidation": {
                "task": "modules.tasks.memory_tasks.consolidate_memories",
                "expected_interval_minutes": 1440,
            },
            "dashboard-snapshot": {
                "task": "modules.tasks.dashboard_tasks.generate_dashboard_snapshot",
                "expected_interval_minutes": 10,
            },
            "llm-cost-reconciliation": {
                "task": "modules.tasks.dashboard_tasks.reconcile_llm_costs",
                "expected_interval_minutes": 30,
            },
            "mcp-tool-discovery": {
                "task": "modules.tasks.mcp_discovery_tasks.discover_tools_periodically",
                "expected_interval_minutes": 5,
            },
            "database-scheduled-tasks": {
                "task": "modules.tasks.scheduled_tasks.check_and_execute_due_tasks",
                "expected_interval_minutes": 1,
            },
        }

        for friendly_name, config in critical_tasks.items():
            task_name = config["task"]
            health = db.query(PeriodicTaskHealth).filter(
                PeriodicTaskHealth.task_name == task_name
            ).first()

            expected_minutes = config["expected_interval_minutes"]
            overdue_threshold = now - timedelta(minutes=expected_minutes * 2)

            if health and health.updated_at:
                last_run = health.updated_at
                if last_run.tzinfo is None:
                    last_run = last_run.replace(tzinfo=timezone.utc)

                minutes_ago = int((now - last_run).total_seconds() / 60)
                is_overdue = last_run < overdue_threshold
                is_failing = health.last_status == "failure"

                result["critical_tasks"][friendly_name] = {
                    "celery_task": task_name,
                    "last_run": health.updated_at.isoformat(),
                    "minutes_ago": minutes_ago,
                    "expected_interval_minutes": expected_minutes,
                    "is_overdue": is_overdue,
                    "last_status": health.last_status,
                    "last_error": health.last_error[:100] if health.last_error else None,
                    "status": "overdue" if is_overdue else ("failing" if is_failing else "ok"),
                }
            else:
                result["critical_tasks"][friendly_name] = {
                    "celery_task": task_name,
                    "last_run": None,
                    "minutes_ago": None,
                    "expected_interval_minutes": expected_minutes,
                    "is_overdue": True,
                    "last_status": None,
                    "last_error": None,
                    "status": "never_run",
                }

        # 4. Summary stats
        healthy_critical = sum(1 for t in result["critical_tasks"].values() if t["status"] == "ok")
        total_critical = len(result["critical_tasks"])
        result["summary"] = {
            "total_beat_tasks": len(result["beat_schedule"]),
            "recent_executions_count": len(result["recent_executions"]),
            "critical_tasks_healthy": healthy_critical,
            "critical_tasks_total": total_critical,
            "all_critical_ok": healthy_critical == total_critical,
        }

    except Exception as e:
        result["error"] = str(e)

    return result


@router.get("/instance")
async def get_public_instance_card(
    request: Request,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Public, signed "Instance Card" describing this installation.

    Notes:
    - No authentication required.
    - Contains no secrets.
    - Identity is DB-backed and rotates on DB reset/reseed.
    """
    await rate_limit_public_endpoint(
        request,
        resource_type="platform_instance",
        resource_id=0,
        interaction_type="view",
        user=viewer,
    )

    base_url = str(request.base_url).rstrip("/")
    svc = PlatformInstanceService(db)
    try:
        return svc.get_instance_card(base_url=base_url)
    except Exception as e:
        # Fail safe: keep the public API stable and return a clear error.
        # Do not leak internal details.
        raise HTTPException(status_code=503, detail="Instance card is not available") from e


@router.get("/posture")
async def get_public_posture(
    request: Request,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Public, node-signed federation "posture document".

    An extensible, signed description of how this installation is configured —
    currently the governance/oversight agents it runs (active, default branch,
    with verifiable platform package provenance). Peers fetch and verify this to
    weigh the node's governance robustness. Discoverable via the Instance Card's
    ``endpoints.posture_url``.

    Notes:
    - No authentication required; contains no secrets.
    - Signed with the same instance key as the Instance Card.
    """
    await rate_limit_public_endpoint(
        request,
        resource_type="platform_posture",
        resource_id=0,
        interaction_type="view",
        user=viewer,
    )

    base_url = str(request.base_url).rstrip("/")
    try:
        from modules.federation.posture.service import PostureService

        return PostureService(db).build_local(base_url=base_url)
    except Exception as e:
        raise HTTPException(status_code=503, detail="Posture document is not available") from e


@router.get("/stats/summary")
async def get_public_stats_summary(db: Session = Depends(get_db)):
    """Get public platform statistics summary."""

    ecosystems_count = db.query(func.count(Ecosystem.id)).filter(
        Ecosystem.listed == True
    ).scalar()

    agents_count = db.query(func.count(Agent.id)).filter(
        Agent.listed == True,
        Agent.access_level.in_(['public', 'authenticated', 'inherit'])
    ).scalar()

    chat_enabled_count = db.query(func.count(Agent.id)).filter(
        Agent.chat_policy != 'disabled',
        Agent.listed == True
    ).scalar()

    return {
        "public_ecosystems": ecosystems_count or 0,
        "public_agents": agents_count or 0,
        "chat_enabled_agents": chat_enabled_count or 0
    }


# ============================================================
# DIAGNOSTICS (Public health check for external monitoring)
# ============================================================

@router.get("/diagnostics")
async def get_public_diagnostics(db: Session = Depends(get_db)):
    """
    Public system diagnostics endpoint.

    Returns non-sensitive health information for external monitoring and debugging.
    No authentication required. Safe to expose publicly.
    """
    import logging
    from modules.models import (
        OAuthProviderConfig, PeriodicTaskHealth, Task
    )

    logger = logging.getLogger(__name__)
    result = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "status": "healthy",
        "checks": {},
        "counts": {},
        "errors": []
    }

    try:
        # Database connectivity
        try:
            from sqlalchemy import text
            db.execute(text("SELECT 1"))
            result["checks"]["database"] = "ok"
        except Exception as e:
            result["checks"]["database"] = "error"
            result["errors"].append(f"database: {str(e)[:100]}")
            result["status"] = "degraded"

        # Core entity counts
        try:
            result["counts"]["ecosystems"] = db.query(func.count(Ecosystem.id)).scalar() or 0
            result["counts"]["agents"] = db.query(func.count(Agent.id)).scalar() or 0
            result["counts"]["users"] = db.query(func.count(User.id)).scalar() or 0
        except Exception as e:
            result["errors"].append(f"counts: {str(e)[:100]}")

        # SSO provider status
        try:
            google_sso = db.query(OAuthProviderConfig).filter(
                OAuthProviderConfig.provider_name == "google",
                OAuthProviderConfig.is_active == True
            ).first()
            result["checks"]["sso_google"] = "configured" if google_sso else "not_configured"
            if google_sso:
                result["checks"]["sso_google_client_id_present"] = bool(google_sso.client_id)
        except Exception as e:
            result["checks"]["sso_google"] = "error"
            result["errors"].append(f"sso: {str(e)[:100]}")

        # Recent task health
        try:
            failed_tasks = db.query(func.count(PeriodicTaskHealth.id)).filter(
                PeriodicTaskHealth.last_status.in_(["failed", "failure"]),
                PeriodicTaskHealth.last_failure_at >= datetime.now(timezone.utc) - timedelta(hours=1)
            ).scalar() or 0
            result["checks"]["recent_task_failures"] = failed_tasks
            if failed_tasks > 5:
                result["status"] = "degraded"
        except Exception:
            pass  # Table might not exist

        # Integrity check summary (if recent report exists)
        try:
            recent_report = db.query(SystemIntegrityReport).order_by(
                SystemIntegrityReport.created_at.desc()
            ).first()
            if recent_report:
                result["checks"]["last_integrity_check"] = recent_report.created_at.isoformat()
                result["checks"]["integrity_status"] = recent_report.status
                # Include details of what's failing (column is 'checks', not 'results')
                if recent_report.checks:
                    failed_checks = [
                        {"key": r.get("check_key"), "message": r.get("message", "")[:100]}
                        for r in recent_report.checks
                        if r.get("status") == "fail"
                    ][:10]  # Limit to 10
                    if failed_checks:
                        result["checks"]["integrity_failures"] = failed_checks
                if recent_report.status == "fail":
                    result["status"] = "unhealthy"
        except Exception:
            pass

        # Federation health details
        try:
            from modules.models import FederationConfig, FederatedPeer, FederationAbuseReport

            federation = {
                "enabled": False,
                "kill_switch_active": False,
                "maintenance_mode": False,
                "peer_summary": {
                    "total": 0,
                    "reachable": 0,
                    "unreachable": 0,
                    "by_trust": {},
                },
                "gossip": {
                    "last_run": None,
                    "peers_discovered": 0,
                },
                "abuse_reports": {
                    "open": 0,
                    "investigating": 0,
                },
                "a2a": {
                    "enabled": False,
                    "tasks_today": 0,
                    "tasks_failed_today": 0,
                },
            }

            # Federation config
            config = db.query(FederationConfig).filter(
                FederationConfig.is_active == True
            ).first()
            if config:
                federation["enabled"] = config.federation_enabled
                federation["kill_switch_active"] = not config.federation_enabled
                federation["maintenance_mode"] = config.maintenance_mode
                inbound = config.inbound_settings or {}
                a2a_settings = inbound.get("a2a", {})
                federation["a2a"]["enabled"] = a2a_settings.get("enabled", True) and config.federation_enabled

            # Peer summary
            peers = db.query(FederatedPeer).all()
            trust_counts = {}
            reachable = 0
            for peer in peers:
                trust_counts[peer.trust_level] = trust_counts.get(peer.trust_level, 0) + 1
                if peer.is_reachable:
                    reachable += 1

            federation["peer_summary"]["total"] = len(peers)
            federation["peer_summary"]["reachable"] = reachable
            federation["peer_summary"]["unreachable"] = len(peers) - reachable
            federation["peer_summary"]["by_trust"] = trust_counts

            # Gossip info from peers
            latest_gossip_peer = db.query(FederatedPeer).filter(
                FederatedPeer.added_by == "gossip"
            ).order_by(FederatedPeer.created_at.desc()).first()
            if latest_gossip_peer and hasattr(latest_gossip_peer, 'created_at'):
                federation["gossip"]["last_run"] = latest_gossip_peer.created_at.isoformat()
            gossip_peers = db.query(func.count(FederatedPeer.id)).filter(
                FederatedPeer.added_by == "gossip"
            ).scalar() or 0
            federation["gossip"]["peers_discovered"] = gossip_peers

            # Abuse reports
            open_reports = db.query(func.count(FederationAbuseReport.id)).filter(
                FederationAbuseReport.status == "open"
            ).scalar() or 0
            investigating = db.query(func.count(FederationAbuseReport.id)).filter(
                FederationAbuseReport.status == "investigating"
            ).scalar() or 0
            federation["abuse_reports"]["open"] = open_reports
            federation["abuse_reports"]["investigating"] = investigating

            # A2A task stats
            from modules.models import A2ATask
            today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
            tasks_today = db.query(func.count(A2ATask.id)).filter(
                A2ATask.created_at >= today_start
            ).scalar() or 0
            tasks_failed = db.query(func.count(A2ATask.id)).filter(
                A2ATask.created_at >= today_start,
                A2ATask.status == "failed"
            ).scalar() or 0
            federation["a2a"]["tasks_today"] = tasks_today
            federation["a2a"]["tasks_failed_today"] = tasks_failed

            result["federation"] = federation

        except Exception as e:
            logger.warning(f"Error getting federation diagnostics: {e}")
            result["federation"] = {"error": str(e)[:100]}

        # Scheduled Tasks diagnostics
        try:
            from modules.models import PeriodicTaskHealth

            now = datetime.now(timezone.utc)
            hour_ago = now - timedelta(hours=1)
            day_ago = now - timedelta(hours=24)

            all_tasks = db.query(PeriodicTaskHealth).all()

            tasks_diag = {
                "total": len(all_tasks),
                "ok": 0,
                "failed_1h": 0,
                "failed_24h": 0,
                "stale_24h": 0,
                "breakdown": [],
                "recommendations": [],
            }

            for task in all_tasks:
                task_info = {
                    "task_name": task.task_name.split(".")[-1] if task.task_name else "unknown",
                    "full_name": task.task_name,
                    "status": "ok",
                    "last_status": task.last_status,
                    "last_run": task.last_success_at.isoformat() if task.last_success_at else None,
                    "last_error": None,
                    "runtime_ms": task.last_runtime_ms,
                }

                # Check failure status
                if task.last_status in ("failed", "failure"):
                    if task.last_failure_at and task.last_failure_at >= hour_ago:
                        tasks_diag["failed_1h"] += 1
                        task_info["status"] = "error"
                    elif task.last_failure_at and task.last_failure_at >= day_ago:
                        tasks_diag["failed_24h"] += 1
                        task_info["status"] = "warning"
                    task_info["last_error"] = (task.last_error or "")[:200]

                # Check for stale tasks (no success in 24h)
                if not task.last_success_at or task.last_success_at < day_ago:
                    if task.last_status not in ("failed", "failure"):  # Don't double-count
                        tasks_diag["stale_24h"] += 1
                        task_info["status"] = "warning" if task_info["status"] == "ok" else task_info["status"]

                if task_info["status"] == "ok":
                    tasks_diag["ok"] += 1

                # Only include tasks with issues in breakdown
                if task_info["status"] != "ok":
                    tasks_diag["breakdown"].append(task_info)

            # Sort breakdown by status (errors first) and limit
            tasks_diag["breakdown"] = sorted(
                tasks_diag["breakdown"],
                key=lambda x: 0 if x["status"] == "error" else 1
            )[:20]

            # Generate recommendations
            if tasks_diag["failed_1h"] > 0:
                tasks_diag["recommendations"].append(
                    f"{tasks_diag['failed_1h']} tasks failed in the last hour - check worker logs"
                )
            if tasks_diag["stale_24h"] > 3:
                tasks_diag["recommendations"].append(
                    f"{tasks_diag['stale_24h']} tasks haven't run in 24h - verify Celery Beat is running"
                )

            result["tasks"] = tasks_diag

        except Exception as e:
            logger.warning(f"Error getting task diagnostics: {e}")
            result["tasks"] = {"error": str(e)[:100]}

        # Workflow Executions diagnostics
        try:
            from modules.models import WorkflowExecution, LangGraphWorkflow

            now = datetime.now(timezone.utc)
            day_ago = now - timedelta(hours=24)
            stuck_threshold = now - timedelta(hours=2)

            workflows_diag = {
                "total_24h": 0,
                "completed_24h": 0,
                "failed_24h": 0,
                "running": 0,
                "stuck": 0,
                "breakdown": [],
                "recommendations": [],
            }

            # Get workflow executions in last 24h
            recent_executions = db.query(WorkflowExecution).filter(
                WorkflowExecution.started_at >= day_ago
            ).all()

            workflows_diag["total_24h"] = len(recent_executions)

            # Group by workflow_id for breakdown
            workflow_stats: Dict[int, Dict] = {}
            workflow_names: Dict[int, str] = {}

            for exec in recent_executions:
                wf_id = exec.workflow_id
                if wf_id not in workflow_stats:
                    workflow_stats[wf_id] = {"completed": 0, "failed": 0, "running": 0, "stuck": 0, "last_error": None}

                if exec.status == "completed":
                    workflow_stats[wf_id]["completed"] += 1
                    workflows_diag["completed_24h"] += 1
                elif exec.status == "failed":
                    workflow_stats[wf_id]["failed"] += 1
                    workflows_diag["failed_24h"] += 1
                    if exec.error_message:
                        workflow_stats[wf_id]["last_error"] = exec.error_message[:200]
                elif exec.status == "running":
                    workflows_diag["running"] += 1
                    workflow_stats[wf_id]["running"] += 1
                    # Check if stuck
                    if exec.started_at < stuck_threshold:
                        workflows_diag["stuck"] += 1
                        workflow_stats[wf_id]["stuck"] += 1

            # Get workflow names
            if workflow_stats:
                workflows = db.query(LangGraphWorkflow).filter(
                    LangGraphWorkflow.id.in_(workflow_stats.keys())
                ).all()
                workflow_names = {w.id: w.name for w in workflows}

            # Build breakdown (only workflows with issues)
            for wf_id, stats in workflow_stats.items():
                if stats["failed"] > 0 or stats["stuck"] > 0:
                    workflows_diag["breakdown"].append({
                        "workflow_id": wf_id,
                        "name": workflow_names.get(wf_id, f"Workflow #{wf_id}"),
                        "completed": stats["completed"],
                        "failed": stats["failed"],
                        "stuck": stats["stuck"],
                        "last_error": stats["last_error"],
                        "status": "error" if stats["failed"] > 0 else "warning",
                    })

            # Sort by failures and limit
            workflows_diag["breakdown"] = sorted(
                workflows_diag["breakdown"],
                key=lambda x: -x["failed"]
            )[:15]

            # Generate recommendations
            if workflows_diag["failed_24h"] > 5:
                workflows_diag["recommendations"].append(
                    f"{workflows_diag['failed_24h']} workflow executions failed in 24h - review workflow configurations"
                )
            if workflows_diag["stuck"] > 0:
                workflows_diag["recommendations"].append(
                    f"{workflows_diag['stuck']} workflows appear stuck (running >2h) - check for infinite loops or blocked nodes"
                )

            result["workflows"] = workflows_diag

        except Exception as e:
            logger.warning(f"Error getting workflow diagnostics: {e}")
            result["workflows"] = {"error": str(e)[:100]}

        # MCP Server diagnostics
        try:
            from modules.models import MCPServerInstance, MCPServerDefinition

            mcp_diag = {
                "total": 0,
                "running": 0,
                "stopped": 0,
                "error": 0,
                "no_tools": 0,
                "oauth_issues": 0,
                "breakdown": [],
                "recommendations": [],
            }

            instances = db.query(MCPServerInstance).filter(
                MCPServerInstance.enabled == True
            ).all()

            mcp_diag["total"] = len(instances)

            for instance in instances:
                status_ok = instance.status in ("running", "external")

                if instance.status == "running" or instance.status == "external":
                    mcp_diag["running"] += 1
                elif instance.status == "stopped":
                    mcp_diag["stopped"] += 1
                elif instance.status == "error":
                    mcp_diag["error"] += 1

                # Check OAuth issues
                has_oauth_issue = instance.oauth_status in ("expired", "needs_auth", "error")
                if has_oauth_issue:
                    mcp_diag["oauth_issues"] += 1

                # Only include instances with issues
                if instance.status == "error" or has_oauth_issue:
                    mcp_diag["breakdown"].append({
                        "instance_id": instance.id,
                        "name": instance.instance_name,
                        "status": instance.status,
                        "oauth_status": instance.oauth_status if has_oauth_issue else None,
                        "last_error": (instance.last_error or instance.oauth_error or "")[:200],
                        "last_health_check": instance.last_health_check.isoformat() if instance.last_health_check else None,
                    })

            # Limit breakdown
            mcp_diag["breakdown"] = mcp_diag["breakdown"][:15]

            # Generate recommendations
            if mcp_diag["error"] > 0:
                mcp_diag["recommendations"].append(
                    f"{mcp_diag['error']} MCP servers in error state - check container logs or connectivity"
                )
            if mcp_diag["oauth_issues"] > 0:
                mcp_diag["recommendations"].append(
                    f"{mcp_diag['oauth_issues']} MCP servers need OAuth re-authorization"
                )
            if mcp_diag["stopped"] > 3:
                mcp_diag["recommendations"].append(
                    f"{mcp_diag['stopped']} MCP servers are stopped - start them or disable if unused"
                )

            result["mcp"] = mcp_diag

        except Exception as e:
            logger.warning(f"Error getting MCP diagnostics: {e}")
            result["mcp"] = {"error": str(e)[:100]}

        # Degradation State diagnostics
        try:
            from modules.models import DegradationState

            degradation_diag = {
                "total_issues": 0,
                "degraded": 0,
                "disabled": 0,
                "maintenance": 0,
                "by_scope": {
                    "agent": [],
                    "ecosystem": [],
                    "platform": [],
                    "mcp_instance": [],
                },
                "recommendations": [],
            }

            degraded_entities = db.query(DegradationState).filter(
                DegradationState.status != "healthy"
            ).all()

            degradation_diag["total_issues"] = len(degraded_entities)

            for state in degraded_entities:
                if state.status == "degraded":
                    degradation_diag["degraded"] += 1
                elif state.status == "disabled":
                    degradation_diag["disabled"] += 1
                elif state.status == "maintenance":
                    degradation_diag["maintenance"] += 1

                # Get entity name
                entity_name = None
                if state.scope == "agent" and state.entity_id:
                    agent = db.query(Agent).filter(Agent.id == state.entity_id).first()
                    entity_name = agent.name if agent else f"Agent #{state.entity_id}"
                elif state.scope == "ecosystem" and state.entity_id:
                    eco = db.query(Ecosystem).filter(Ecosystem.id == state.entity_id).first()
                    entity_name = eco.name if eco else f"Ecosystem #{state.entity_id}"
                elif state.scope == "platform":
                    entity_name = "Platform"
                elif state.scope == "mcp_instance" and state.entity_id:
                    from modules.models import MCPServerInstance

                    inst = (
                        db.query(MCPServerInstance)
                        .filter(MCPServerInstance.id == state.entity_id)
                        .first()
                    )
                    entity_name = (
                        inst.instance_name
                        if inst
                        else f"MCP instance #{state.entity_id}"
                    )

                entry = {
                    "entity_id": state.entity_id,
                    "name": entity_name,
                    "status": state.status,
                    "reason": state.reason,
                    "triggered_by": state.triggered_by,
                    "threshold_key": state.threshold_key,
                    "recovery_mode": state.recovery_mode,
                    "degraded_at": state.degraded_at.isoformat() if state.degraded_at else None,
                }

                if state.scope in degradation_diag["by_scope"]:
                    degradation_diag["by_scope"][state.scope].append(entry)

            # Generate recommendations
            if degradation_diag["disabled"] > 0:
                degradation_diag["recommendations"].append(
                    f"{degradation_diag['disabled']} entities are disabled - investigate and re-enable when fixed"
                )
            if degradation_diag["degraded"] > 0:
                degradation_diag["recommendations"].append(
                    f"{degradation_diag['degraded']} entities are degraded - monitor for further issues"
                )

            result["degradation"] = degradation_diag

        except Exception as e:
            logger.warning(f"Error getting degradation diagnostics: {e}")
            result["degradation"] = {"error": str(e)[:100]}

        # Content/RAG processing diagnostics
        try:
            from modules.models import EcosystemDocument

            content_diag = {
                "total_docs": 0,
                "completed": 0,
                "processing": 0,
                "pending": 0,
                "failed": 0,
                "stuck_count": 0,
                "breakdown": [],
                "sample_failures": [],
                "recommendations": [],
            }

            # Get document processing stats
            stuck_threshold = datetime.now(timezone.utc) - timedelta(hours=2)

            # Count by processing status
            status_counts = db.query(
                EcosystemDocument.processing_status,
                func.count(EcosystemDocument.id)
            ).group_by(EcosystemDocument.processing_status).all()

            for status, count in status_counts:
                content_diag["total_docs"] += count
                content_diag["breakdown"].append({"status": status or "unknown", "count": count})
                if status == "completed" or status == "vector_processed":
                    content_diag["completed"] += count
                elif status == "processing" or status == "extracting":
                    content_diag["processing"] += count
                elif status == "pending" or status == "uploaded":
                    content_diag["pending"] += count
                elif status == "failed":
                    content_diag["failed"] += count

            # Check for stuck documents (processing for > 2h)
            stuck_count = db.query(func.count(EcosystemDocument.id)).filter(
                EcosystemDocument.processing_status.in_(["processing", "extracting"]),
                EcosystemDocument.updated_at < stuck_threshold
            ).scalar() or 0
            content_diag["stuck_count"] = stuck_count

            # Get sample failures
            failed_docs = db.query(EcosystemDocument).filter(
                EcosystemDocument.processing_status == "failed"
            ).limit(5).all()
            for doc in failed_docs:
                errors = doc.processing_errors if doc.processing_errors else []
                content_diag["sample_failures"].append({
                    "id": doc.id,
                    "title": doc.title or doc.filename,
                    "error": errors[0] if errors else None
                })

            # Generate recommendations
            if content_diag["failed"] > 5:
                content_diag["recommendations"].append(
                    f"{content_diag['failed']} documents failed processing - check RAG worker logs"
                )
            if content_diag["stuck_count"] > 0:
                content_diag["recommendations"].append(
                    f"{content_diag['stuck_count']} documents stuck in processing - may need manual intervention"
                )
            if content_diag["pending"] > 50:
                content_diag["recommendations"].append(
                    f"{content_diag['pending']} documents pending - consider scaling up workers"
                )

            result["content"] = content_diag

        except Exception as e:
            logger.warning(f"Error getting content diagnostics: {e}")
            result["content"] = {"error": str(e)[:100]}

        # Check for critical missing data
        if result["counts"].get("ecosystems", 0) == 0:
            result["status"] = "unhealthy"
            result["errors"].append("No ecosystems found - database may need seeding")
        if result["counts"].get("agents", 0) == 0:
            result["status"] = "unhealthy"
            result["errors"].append("No agents found - database may need seeding")

    except Exception as e:
        logger.error(f"Diagnostics error: {e}")
        result["status"] = "error"
        result["errors"].append(f"diagnostics_error: {str(e)[:200]}")

    return result


@router.get("/diagnostics/agents")
async def get_agent_model_diagnostics(db: Session = Depends(get_db)):
    """
    Comprehensive diagnostic for agent model/provider configuration.

    Traces through the full data flow to find where things are broken:
    - System ecosystems and their agents
    - Each agent's configured model/provider
    - Whether API keys exist for those providers
    - Whether the model catalog (ProviderModel) is populated
    - Mismatches between what's configured and what's available
    """
    import logging
    from modules.models import Ecosystem, Agent, ProviderModel

    logger = logging.getLogger(__name__)
    # Internal tracking
    summary = {
        "total_agents": 0,
        "agents_with_model": 0,
        "agents_with_provider": 0,
        "agents_missing_model": 0,
        "agents_missing_provider": 0,
        "providers_with_keys": set(),
        "providers_without_keys": set(),
        "model_catalog_count": 0,
        "issues": []
    }
    # Response structure matching frontend AgentDiagnosticsResponse interface
    result = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "system_ecosystems": [],
        "model_catalog_count": 0,
        "warnings": [],
        "recommendations": []
    }

    try:
        # Get all platform ecosystems
        ecosystems = db.query(Ecosystem).filter(
            Ecosystem.is_platform == True
        ).order_by(Ecosystem.id).all()

        # If no platform ecosystems, get all ecosystems
        if not ecosystems:
            ecosystems = db.query(Ecosystem).order_by(Ecosystem.id).all()

        # Get model catalog count
        model_catalog_count = db.query(func.count(ProviderModel.id)).filter(
            ProviderModel.is_available == True
        ).scalar() or 0
        summary["model_catalog_count"] = model_catalog_count
        result["model_catalog_count"] = model_catalog_count

        if model_catalog_count == 0:
            summary["issues"].append(
                "ProviderModel catalog is empty - models haven't been synced from provider APIs. "
                "This is separate from API keys existing. Run model sync to populate."
            )

        for eco in ecosystems:
            # Build ecosystem data matching frontend interface
            eco_data = {
                "id": eco.id,
                "name": eco.name,
                "slug": eco.slug,
                "is_active": eco.is_active,
                "agents": []
            }

            # Provider credentials: unified secret store (same source as import_api_keys / runtime)
            from modules.services.credential_service import UnifiedCredentialService

            cred_svc = UnifiedCredentialService(db, eco.id)
            providers_with_keys = {
                p["provider"] for p in cred_svc.list_configured_providers(include_cascaded=True)
            }
            for pname in providers_with_keys:
                summary["providers_with_keys"].add(pname)

            # Get agents for this ecosystem
            agents = db.query(Agent).filter(
                Agent.ecosystem_id == eco.id
            ).order_by(Agent.id).all()

            for agent in agents:
                summary["total_agents"] += 1

                issues = []
                has_api_key = (
                    _ecosystem_provider_has_usable_credentials(db, eco.id, agent.provider)
                    if agent.provider
                    else False
                )
                if agent.provider and has_api_key:
                    providers_with_keys.add(agent.provider)
                    summary["providers_with_keys"].add(agent.provider)
                model_exists = False

                # Check model configuration
                if agent.model:
                    summary["agents_with_model"] += 1
                else:
                    summary["agents_missing_model"] += 1
                    issues.append("No model configured")

                # Check provider configuration
                if agent.provider:
                    summary["agents_with_provider"] += 1

                    # Check provider credentials in unified store (not legacy EcosystemAPIKey)
                    if not has_api_key:
                        issues.append(
                            f"Provider '{agent.provider}' has no API key in ecosystem {eco.slug}"
                        )
                        summary["providers_without_keys"].add(agent.provider)
                else:
                    summary["agents_missing_provider"] += 1
                    issues.append("No provider configured")

                # Check if model exists in catalog (informational, not required).
                # Match vendor-prefix-insensitively: agents carry the bare model
                # id while OpenRouter catalog rows are routed-prefixed, so an
                # exact match here falsely flagged "Model not found" for every
                # such agent (16/17 on the dev stack).
                if agent.model and agent.provider:
                    from modules.providers.model_naming import provider_model_match
                    catalog_match = db.query(ProviderModel).filter(
                        ProviderModel.provider == agent.provider,
                        provider_model_match(agent.model),
                        ProviderModel.is_available == True
                    ).first()
                    model_exists = bool(catalog_match)
                    if not catalog_match and model_catalog_count > 0:
                        issues.append(
                            f"Model '{agent.model}' not found in ProviderModel catalog for {agent.provider}"
                        )

                # Determine status based on issues
                if not issues:
                    status = "ok"
                elif any("API key" in i or "No provider" in i for i in issues):
                    status = "error"
                else:
                    status = "warning"

                # Build agent data matching frontend interface
                agent_data = {
                    "id": agent.id,
                    "name": agent.name,
                    "enabled": agent.enabled,
                    "model": agent.model,
                    "provider": agent.provider,
                    "has_api_key": has_api_key,
                    "model_exists": model_exists,
                    "status": status,
                    "issues": issues
                }

                eco_data["agents"].append(agent_data)

            # Ecosystem-level issues tracked internally (secrets-based, not legacy EcosystemAPIKey)
            if not cred_svc.list_configured_providers(include_cascaded=True):
                summary["issues"].append(f"Ecosystem '{eco.name}' has no API keys configured")

            result["system_ecosystems"].append(eco_data)

        # Generate warnings from issues
        if summary["agents_missing_provider"] > 0:
            result["warnings"].append(
                f"{summary['agents_missing_provider']} agents have no provider configured"
            )
        if summary["agents_missing_model"] > 0:
            result["warnings"].append(
                f"{summary['agents_missing_model']} agents have no model configured"
            )
        if summary["providers_without_keys"]:
            providers_list = list(summary["providers_without_keys"])
            result["warnings"].append(
                f"Providers used by agents but missing API keys: {providers_list}"
            )
        # Add any internal issues as warnings
        result["warnings"].extend(summary["issues"])

        # Generate recommendations
        if summary["model_catalog_count"] == 0:
            result["recommendations"].append(
                "Run model sync to populate the ProviderModel catalog"
            )
        if summary["agents_missing_provider"] > 0:
            result["recommendations"].append(
                "Configure providers for agents missing them"
            )
        if summary["providers_without_keys"]:
            result["recommendations"].append(
                "Add API keys for providers that are in use"
            )

    except Exception as e:
        logger.error(f"Agent diagnostics error: {e}", exc_info=True)
        result["warnings"].append(f"Diagnostics error: {str(e)}")

    return result


# ---------------------------------------------------------------------------
# Public Health Endpoint (Machine-readable for external consumers)
# ---------------------------------------------------------------------------


@router.get("/health")
async def get_public_health(
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Machine-readable health endpoint for external consumers.

    Designed for:
    - Federated instances assessing trust/capability
    - A2A agents making autonomous decisions
    - Monitoring systems and load balancers

    Returns a compact, stable JSON schema suitable for programmatic consumption.
    """
    from modules.models import FederationConfig, FederatedPeer
    from modules.database_health import DatabaseHealthCheck

    result = {
        "status": "healthy",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "services": {
            "database": "ok",
            "redis": "unknown",
            "mcp": "ok",
            "llm_providers": "ok",
        },
        "federation": {
            "enabled": False,
            "kill_switch_active": False,
            "maintenance_mode": False,
            "a2a_available": False,
            "adp_available": True,
            "accepting_peer_registrations": False,
            "peer_count": 0,
        },
        "rate_limits": {
            "public_requests_per_minute": 60,
            "authenticated_requests_per_minute": 600,
        },
        "instance": {},
        "version": "1.0.0",
    }

    try:
        # Database health
        try:
            engine = db.get_bind()
            checker = DatabaseHealthCheck(engine)  # type: ignore
            raw = checker.perform_full_health_check(strict_mode=False)
            if isinstance(raw, dict) and raw.get("healthy"):
                result["services"]["database"] = "ok"
            else:
                result["services"]["database"] = "degraded"
                result["status"] = "degraded"
        except Exception:
            result["services"]["database"] = "error"
            result["status"] = "unhealthy"

        # Redis health (check if import succeeds and connection works)
        try:
            from modules.cache_manager import get_redis_client
            redis_client = get_redis_client()
            if redis_client:
                redis_client.ping()
                result["services"]["redis"] = "ok"
            else:
                result["services"]["redis"] = "unavailable"
        except Exception:
            result["services"]["redis"] = "error"

        try:
            from modules.services.mcp_fleet_health import collect_mcp_fleet_health

            fleet = collect_mcp_fleet_health(db)
            result["services"]["mcp"] = fleet.fleet_status
            if fleet.fleet_status in ("degraded", "critical"):
                if fleet.fleet_status == "critical":
                    result["status"] = "unhealthy"
                elif result["status"] == "healthy":
                    result["status"] = "degraded"
            result["mcp_fleet"] = {
                "enabled_instances": fleet.enabled_instances,
                "healthy_instances": fleet.healthy_instances,
                "unhealthy_rate": round(fleet.unhealthy_rate, 2),
                "tools_discovered": fleet.tools_discovered,
            }
        except Exception:
            result["services"]["mcp"] = "unknown"

        # Federation status
        try:
            config = db.query(FederationConfig).filter(
                FederationConfig.is_active == True
            ).first()

            if config:
                result["federation"]["enabled"] = config.federation_enabled and not config.maintenance_mode
                result["federation"]["kill_switch_active"] = not config.federation_enabled
                result["federation"]["maintenance_mode"] = config.maintenance_mode

                inbound = config.inbound_settings or {}
                a2a_settings = inbound.get("a2a", {})
                result["federation"]["a2a_available"] = (
                    a2a_settings.get("enabled", True) and config.federation_enabled
                )
                result["federation"]["accepting_peer_registrations"] = config.federation_enabled

            # Peer count
            peer_count = db.query(func.count(FederatedPeer.id)).scalar() or 0
            result["federation"]["peer_count"] = peer_count

        except Exception as e:
            logger.warning(f"Error getting federation health: {e}")

        # Instance identity
        try:
            instance_service = PlatformInstanceService(db)
            identity = instance_service.ensure_instance_identity()
            if identity:
                # Create key fingerprint (first 8 chars of public key)
                pub_key = identity.public_key or ""
                fingerprint = f"ed25519:{pub_key[:8]}..." if len(pub_key) > 8 else ""
                result["instance"] = {
                    "instance_id": identity.instance_id,
                    "key_fingerprint": fingerprint,
                    "key_version": identity.key_version or 1,
                }
        except Exception as e:
            logger.warning(f"Error getting instance identity: {e}")

        # LLM provider health (check circuit breakers)
        try:
            from modules.models import ProviderCircuitBreaker
            open_circuits = db.query(ProviderCircuitBreaker).filter(
                ProviderCircuitBreaker.state == "open"
            ).count()
            if open_circuits > 3:
                result["services"]["llm_providers"] = "degraded"
                result["status"] = "degraded"
            elif open_circuits > 0:
                result["services"]["llm_providers"] = "partial"
        except Exception:
            pass  # Table may not exist

    except Exception as e:
        logger.error(f"Health check error: {e}")
        result["status"] = "error"

    return result


@router.get("/diagnostics/summary")
async def get_diagnostics_summary(
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Lightweight diagnostics summary for Status page consumption.

    Returns a compact summary without full agent details:
    - Platform status
    - Agent counts by status
    - Ecosystem counts
    - Federation health summary
    - Top recommendations

    Cached briefly (30s) for performance.
    """
    from modules.models import (
        Ecosystem, Agent, ProviderModel,
        FederatedPeer, FederationAbuseReport, FederationConfig
    )

    result = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "platform_status": "healthy",
        "error_count": 0,
        "agents": {
            "ok": 0,
            "warning": 0,
            "error": 0,
        },
        "ecosystems": {
            "active": 0,
            "inactive": 0,
        },
        "federation": {
            "peers_healthy": 0,
            "peers_unhealthy": 0,
            "open_abuse_reports": 0,
        },
        "tasks": {
            "failed_24h": 0,
            "stale_24h": 0,
        },
        "workflows": {
            "failed_24h": 0,
        },
        "content": {
            "failed": 0,
            "stuck": 0,
        },
        "mcp": {
            "unreachable": 0,
        },
        "degradation": {
            "degraded": 0,
            "disabled": 0,
        },
        "top_recommendations": [],
    }

    errors = []

    try:
        # Ecosystem counts
        active_ecosystems = db.query(func.count(Ecosystem.id)).filter(
            Ecosystem.is_active == True
        ).scalar() or 0
        inactive_ecosystems = db.query(func.count(Ecosystem.id)).filter(
            Ecosystem.is_active == False
        ).scalar() or 0
        result["ecosystems"]["active"] = active_ecosystems
        result["ecosystems"]["inactive"] = inactive_ecosystems

        if active_ecosystems == 0:
            errors.append("No active ecosystems")

        # Agent status counts
        platform_ecosystems = db.query(Ecosystem).filter(
            Ecosystem.is_platform == True
        ).all()

        for eco in platform_ecosystems:
            agents = db.query(Agent).filter(Agent.ecosystem_id == eco.id).all()
            for agent in agents:
                has_issues = False
                is_error = False

                if not agent.provider:
                    has_issues = True
                    is_error = True
                elif not _ecosystem_provider_has_usable_credentials(db, eco.id, agent.provider):
                    has_issues = True
                    is_error = True

                if not agent.model:
                    has_issues = True

                if is_error:
                    result["agents"]["error"] += 1
                elif has_issues:
                    result["agents"]["warning"] += 1
                else:
                    result["agents"]["ok"] += 1

        # Federation health
        try:
            peers_healthy = db.query(func.count(FederatedPeer.id)).filter(
                FederatedPeer.is_reachable == True,
                FederatedPeer.trust_level != "blocked"
            ).scalar() or 0
            peers_unhealthy = db.query(func.count(FederatedPeer.id)).filter(
                or_(
                    FederatedPeer.is_reachable == False,
                    FederatedPeer.trust_level == "blocked"
                )
            ).scalar() or 0
            result["federation"]["peers_healthy"] = peers_healthy
            result["federation"]["peers_unhealthy"] = peers_unhealthy

            # Open abuse reports
            open_reports = db.query(func.count(FederationAbuseReport.id)).filter(
                FederationAbuseReport.status == "open"
            ).scalar() or 0
            result["federation"]["open_abuse_reports"] = open_reports

        except Exception:
            pass  # Tables may not exist

        # Tasks diagnostics (summary)
        try:
            from modules.models import PeriodicTaskHealth
            now = datetime.now(timezone.utc)
            day_ago = now - timedelta(hours=24)

            failed_24h = db.query(func.count(PeriodicTaskHealth.id)).filter(
                PeriodicTaskHealth.last_status.in_(["failed", "failure"]),
                PeriodicTaskHealth.last_failure_at >= day_ago
            ).scalar() or 0

            stale_24h = db.query(func.count(PeriodicTaskHealth.id)).filter(
                or_(
                    PeriodicTaskHealth.last_success_at == None,
                    PeriodicTaskHealth.last_success_at < day_ago
                )
            ).scalar() or 0

            result["tasks"]["failed_24h"] = failed_24h
            result["tasks"]["stale_24h"] = stale_24h
        except Exception:
            pass

        # Workflows diagnostics (summary)
        try:
            from modules.models import WorkflowExecution
            now = datetime.now(timezone.utc)
            day_ago = now - timedelta(hours=24)

            failed_workflows = db.query(func.count(WorkflowExecution.id)).filter(
                WorkflowExecution.status == "failed",
                WorkflowExecution.created_at >= day_ago
            ).scalar() or 0

            result["workflows"]["failed_24h"] = failed_workflows
        except Exception:
            pass

        # Content/RAG diagnostics (summary)
        try:
            from modules.models import EcosystemDocument
            now = datetime.now(timezone.utc)
            two_hours_ago = now - timedelta(hours=2)

            failed_content = db.query(func.count(EcosystemDocument.id)).filter(
                or_(
                    EcosystemDocument.processing_status == "failed",
                    EcosystemDocument.vector_processing_status == "failed"
                )
            ).scalar() or 0

            stuck_content = db.query(func.count(EcosystemDocument.id)).filter(
                or_(
                    and_(
                        EcosystemDocument.processing_status == "processing",
                        EcosystemDocument.updated_at < two_hours_ago
                    ),
                    and_(
                        EcosystemDocument.vector_processing_status == "processing",
                        EcosystemDocument.updated_at < two_hours_ago
                    )
                )
            ).scalar() or 0

            result["content"]["failed"] = failed_content
            result["content"]["stuck"] = stuck_content
        except Exception:
            pass

        # MCP diagnostics (summary)
        try:
            from modules.models import MCPServerInstance

            unreachable_mcp = db.query(func.count(MCPServerInstance.id)).filter(
                MCPServerInstance.is_active == True,
                or_(
                    MCPServerInstance.health_status == "unhealthy",
                    MCPServerInstance.health_status == "unreachable"
                )
            ).scalar() or 0

            result["mcp"]["unreachable"] = unreachable_mcp
        except Exception:
            pass

        # Degradation diagnostics (summary)
        try:
            from modules.models import DegradationState

            degraded_count = db.query(func.count(DegradationState.id)).filter(
                DegradationState.status == "degraded"
            ).scalar() or 0

            disabled_count = db.query(func.count(DegradationState.id)).filter(
                DegradationState.status == "disabled"
            ).scalar() or 0

            result["degradation"]["degraded"] = degraded_count
            result["degradation"]["disabled"] = disabled_count
        except Exception:
            pass

        # Generate recommendations (prioritized by severity)
        # Critical issues first
        if result["degradation"]["disabled"] > 0:
            result["top_recommendations"].append(
                f"{result['degradation']['disabled']} entities disabled by integrity system"
            )
        if result["agents"]["error"] > 0:
            result["top_recommendations"].append(
                f"{result['agents']['error']} agents need API key or provider configuration"
            )
        if inactive_ecosystems > 0:
            result["top_recommendations"].append(
                f"{inactive_ecosystems} ecosystems are inactive - investigate integrity issues"
            )

        # Operational issues
        if result["tasks"]["failed_24h"] > 0:
            result["top_recommendations"].append(
                f"{result['tasks']['failed_24h']} scheduled tasks failed in last 24h"
            )
        if result["workflows"]["failed_24h"] > 0:
            result["top_recommendations"].append(
                f"{result['workflows']['failed_24h']} workflow executions failed in last 24h"
            )
        if result["mcp"]["unreachable"] > 0:
            result["top_recommendations"].append(
                f"{result['mcp']['unreachable']} MCP servers are unreachable"
            )
        if result["content"]["failed"] > 0:
            result["top_recommendations"].append(
                f"{result['content']['failed']} documents failed processing"
            )
        if result["content"]["stuck"] > 0:
            result["top_recommendations"].append(
                f"{result['content']['stuck']} documents stuck in processing"
            )

        # Federation issues
        if result["federation"]["peers_unhealthy"] > 0:
            result["top_recommendations"].append(
                f"{result['federation']['peers_unhealthy']} federated peers unreachable or blocked"
            )
        if result["federation"]["open_abuse_reports"] > 0:
            result["top_recommendations"].append(
                f"{result['federation']['open_abuse_reports']} open abuse reports need review"
            )

        # Warnings
        if result["degradation"]["degraded"] > 0:
            result["top_recommendations"].append(
                f"{result['degradation']['degraded']} entities operating in degraded mode"
            )
        if result["tasks"]["stale_24h"] > 0:
            result["top_recommendations"].append(
                f"{result['tasks']['stale_24h']} scheduled tasks stale (no success in 24h)"
            )

        # Limit recommendations
        result["top_recommendations"] = result["top_recommendations"][:8]

        # Derive platform status (consider all components)
        result["error_count"] = len(errors)
        critical_issues = (
            result["agents"]["error"] > 5 or
            active_ecosystems == 0 or
            result["degradation"]["disabled"] > 3 or
            result["mcp"]["unreachable"] > 3
        )
        moderate_issues = (
            result["agents"]["error"] > 0 or
            result["agents"]["warning"] > 5 or
            result["degradation"]["disabled"] > 0 or
            result["tasks"]["failed_24h"] > 3 or
            result["workflows"]["failed_24h"] > 5 or
            result["mcp"]["unreachable"] > 0
        )

        if critical_issues:
            result["platform_status"] = "unhealthy"
        elif moderate_issues:
            result["platform_status"] = "degraded"
        else:
            result["platform_status"] = "healthy"

    except Exception as e:
        logger.error(f"Diagnostics summary error: {e}")
        result["platform_status"] = "error"
        result["error_count"] += 1

    return result


# ---------------------------------------------------------------------------
# Public Jobs Discovery
# ---------------------------------------------------------------------------



