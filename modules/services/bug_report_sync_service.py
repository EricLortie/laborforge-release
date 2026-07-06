"""Sync triaged bug reports to the LF internal project board."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.models import Agent, BugReport, InternalIssue, InternalProject
from modules.project_providers.base import CreateIssueRequest, IssuePriority, IssueType
from modules.project_providers.internal import InternalProjectProvider

logger = logging.getLogger(__name__)

LF_PROJECT_KEY = "LF"

_CATEGORY_TYPE = {
    "ui": IssueType.BUG,
    "api": IssueType.BUG,
    "performance": IssueType.IMPROVEMENT,
    "security": IssueType.BUG,
    "data": IssueType.BUG,
}

_SEVERITY_PRIORITY = {
    "critical": IssuePriority.URGENT,
    "high": IssuePriority.HIGH,
    "medium": IssuePriority.MEDIUM,
    "low": IssuePriority.LOW,
}


def _build_issue_description(report: BugReport) -> str:
    lines: List[str] = [
        f"User bug report **{report.reference_code}**",
        "",
    ]
    if report.url:
        lines.append(f"**Page:** {report.url}")
    if report.what_happened:
        lines.append(f"**Reported:** {report.what_happened}")
    if report.expected_behavior:
        lines.append(f"**Expected:** {report.expected_behavior}")
    if report.agent_summary:
        lines.append(f"**Triage summary:** {report.agent_summary}")
    if report.agent_action_items:
        lines.append("**Action items:**")
        for item in report.agent_action_items[:10]:
            if isinstance(item, str) and item.strip():
                lines.append(f"- {item.strip()}")
    lines.append("")
    lines.append("_Auto-filed from public bug intake._")
    return "\n".join(lines)[:8000]


def _issue_title(report: BugReport) -> str:
    summary = (report.agent_summary or report.what_happened or "User report").strip()
    summary = summary.replace("\n", " ")
    if len(summary) > 72:
        summary = summary[:69] + "..."
    return f"[{report.reference_code}] {summary}"


async def _sync_async(db: Session, report: BugReport) -> Dict[str, Any]:
    if report.status != "triaged":
        return {"success": False, "skipped": True, "reason": "not_triaged"}

    if report.sync_status == "synced" and report.linked_internal_issue_id:
        return {"success": True, "skipped": True, "reason": "already_synced"}

    project = (
        db.query(InternalProject)
        .filter(
            InternalProject.ecosystem_id == ADMIN_ECOSYSTEM_ID,
            InternalProject.key == LF_PROJECT_KEY,
        )
        .first()
    )
    if not project:
        report.sync_status = "failed"
        db.commit()
        return {"success": False, "error": "LF project not found"}

    ref = report.reference_code
    existing = (
        db.query(InternalIssue)
        .filter(
            InternalIssue.project_id == project.id,
            (
                InternalIssue.title.ilike(f"%{ref}%")
                | InternalIssue.description.ilike(f"%{ref}%")
            ),
        )
        .first()
    )
    if existing:
        report.linked_internal_issue_id = existing.id
        report.sync_status = "synced"
        db.commit()
        return {
            "success": True,
            "deduped": True,
            "issue_identifier": existing.identifier,
            "issue_id": existing.id,
        }

    admin_agent: Optional[Agent] = (
        db.query(Agent)
        .filter(Agent.slug == "admin", Agent.enabled.is_(True))
        .first()
    )
    provider = InternalProjectProvider(
        db,
        ADMIN_ECOSYSTEM_ID,
        agent_id=admin_agent.id if admin_agent else None,
    )

    category = (report.category or "ui").lower()
    severity = (report.severity or "medium").lower()
    issue_type = _CATEGORY_TYPE.get(category, IssueType.BUG)
    priority = _SEVERITY_PRIORITY.get(severity, IssuePriority.MEDIUM)

    created = await provider.create_issue(
        CreateIssueRequest(
            title=_issue_title(report),
            project_id=str(project.id),
            description=_build_issue_description(report),
            issue_type=issue_type,
            priority=priority,
        )
    )

    report.linked_internal_issue_id = int(created.id)
    report.sync_status = "synced"
    db.commit()

    return {
        "success": True,
        "issue_identifier": created.identifier,
        "issue_id": created.id,
    }


def sync_bug_report_to_lf_project(db: Session, bug_report_id: int) -> Dict[str, Any]:
    """Sync a single triaged bug report to the LF internal project."""
    report = db.query(BugReport).filter(BugReport.id == bug_report_id).first()
    if not report:
        return {"success": False, "error": "bug report not found"}

    try:
        return asyncio.get_event_loop().run_until_complete(_sync_async(db, report))
    except RuntimeError:
        return asyncio.run(_sync_async(db, report))
    except Exception as e:
        logger.error("PM sync failed for bug report %s: %s", bug_report_id, e, exc_info=True)
        try:
            report.sync_status = "failed"
            db.commit()
        except Exception:
            db.rollback()
        return {"success": False, "error": str(e)}
