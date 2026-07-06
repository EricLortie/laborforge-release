"""
Bug Report Processing Tasks

Celery tasks for processing bug reports using AI agents.
"""

import logging
from typing import Optional

from modules.celery_app import celery_app
from modules.tasks.base import DatabaseTask

logger = logging.getLogger(__name__)


def _has_recent_conversation_activity(db, report) -> bool:
    """True if the linked conversation has recent message activity (<24h).

    Used to defer heuristic Celery triage while the user is still engaged
    in a live chat-based intake. If the conversation has no messages or
    the last message is older than 24h, we treat the chat as abandoned and
    let the heuristic run so reports don't sit in limbo forever.
    """
    from datetime import datetime, timezone, timedelta
    from modules.models import Conversation, Message

    if not report.conversation_id:
        return False
    conv = db.query(Conversation).filter(Conversation.id == report.conversation_id).first()
    if not conv:
        return False
    last = (
        db.query(Message.created_at)
        .filter(Message.conversation_id == conv.id)
        .order_by(Message.created_at.desc())
        .first()
    )
    if not last or not last[0]:
        # No messages yet (e.g. opening still pending). Defer briefly.
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=30)
        return (conv.created_at or datetime.now(timezone.utc)) >= cutoff
    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    last_at = last[0]
    if last_at.tzinfo is None:
        last_at = last_at.replace(tzinfo=timezone.utc)
    return last_at >= cutoff


@celery_app.task(base=DatabaseTask, bind=True, max_retries=3, default_retry_delay=60)
def process_bug_report(self, bug_report_id: int):
    """
    Process a bug report using an AI agent for triage.

    This task:
    1. Loads the bug report with all captured context
    2. Defers if a live conversation-based intake is in progress
    3. Fetches correlated logs via trace_id (if available)
    4. Executes the Admin agent with bug_report_triage skill
    5. Updates BugReport with structured results

    Args:
        bug_report_id: The ID of the BugReport to process
    """
    from modules.models import BugReport, Agent, LogEntry
    from modules.services.bug_report_service import BugReportService
    from datetime import datetime, timezone, timedelta

    logger.info(f"Processing bug report {bug_report_id}")

    try:
        # Load bug report
        report = self.db.query(BugReport).filter(BugReport.id == bug_report_id).first()
        if not report:
            logger.error(f"Bug report {bug_report_id} not found")
            return {"success": False, "error": "Bug report not found"}

        if report.processed_at:
            logger.info(f"Bug report {report.reference_code} already processed")
            return {"success": True, "message": "Already processed"}

        # Defer to conversation-based intake when active.
        if _has_recent_conversation_activity(self.db, report):
            logger.info(
                "Deferring heuristic triage for %s: live conversation active",
                report.reference_code,
            )
            return {"success": True, "message": "Deferred to conversation triage"}

        # Build context for triage
        context = _build_triage_context(self.db, report)

        # Try to find Admin agent for processing
        admin_agent = self.db.query(Agent).filter(
            Agent.slug == "admin",
            Agent.enabled == True
        ).first()

        if admin_agent:
            # Process with agent
            triage_result = _process_with_agent(self.db, report, admin_agent, context)
        else:
            # Fallback: basic heuristic triage
            triage_result = _heuristic_triage(context)

        # Update bug report with triage results
        service = BugReportService(self.db)
        service.update_with_triage(
            bug_report_id=report.id,
            category=triage_result.get("category"),
            severity=triage_result.get("severity"),
            affected_component=triage_result.get("affected_component"),
            agent_summary=triage_result.get("summary"),
            agent_action_items=triage_result.get("action_items", []),
            processed_by_agent_id=admin_agent.id if admin_agent else None,
        )

        logger.info(
            f"Bug report {report.reference_code} processed: "
            f"category={triage_result.get('category')}, severity={triage_result.get('severity')}"
        )

        db.refresh(report)
        from modules.services.bug_report_post_triage import run_bug_report_post_triage_effects

        run_bug_report_post_triage_effects(self.db, report)

        return {
            "success": True,
            "reference_code": report.reference_code,
            "category": triage_result.get("category"),
            "severity": triage_result.get("severity"),
        }

    except Exception as e:
        logger.error(f"Error processing bug report {bug_report_id}: {e}", exc_info=True)
        raise self.retry(exc=e)


@celery_app.task(base=DatabaseTask, bind=True)
def reclaim_abandoned_bug_report_intakes(self, stale_hours: int = 24, limit: int = 50):
    """Pick up bug reports whose intake conversation has been abandoned.

    Enqueues ``process_bug_report`` for any BugReport with:
      - conversation_id IS NOT NULL
      - processed_at IS NULL
      - last conversation message older than ``stale_hours`` (or none at all
        and created more than ``stale_hours`` ago)

    Runs on a Celery Beat schedule (see ``celery_app.beat_schedule``).
    """
    from datetime import datetime, timezone, timedelta
    from modules.models import BugReport, Conversation, Message

    cutoff = datetime.now(timezone.utc) - timedelta(hours=max(1, stale_hours))

    candidates = (
        self.db.query(BugReport)
        .filter(
            BugReport.conversation_id.isnot(None),
            BugReport.processed_at.is_(None),
        )
        .order_by(BugReport.created_at.asc())
        .limit(limit)
        .all()
    )

    reclaimed = 0
    for report in candidates:
        conv = self.db.query(Conversation).filter(Conversation.id == report.conversation_id).first()
        if not conv:
            continue
        last_row = (
            self.db.query(Message.created_at)
            .filter(Message.conversation_id == conv.id)
            .order_by(Message.created_at.desc())
            .first()
        )
        last_at = last_row[0] if last_row else None
        if last_at is not None and last_at.tzinfo is None:
            last_at = last_at.replace(tzinfo=timezone.utc)
        created_at = conv.created_at
        if created_at is not None and created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)

        is_abandoned = (
            (last_at is not None and last_at < cutoff)
            or (last_at is None and created_at is not None and created_at < cutoff)
        )
        if not is_abandoned:
            continue

        process_bug_report.delay(report.id)
        reclaimed += 1

    logger.info(
        "reclaim_abandoned_bug_report_intakes: scanned=%d reclaimed=%d cutoff=%s",
        len(candidates),
        reclaimed,
        cutoff.isoformat(),
    )
    return {"scanned": len(candidates), "reclaimed": reclaimed}


def _build_triage_context(db, report: "BugReport") -> dict:
    """Build context for bug report triage."""
    from modules.models import LogEntry
    from datetime import timedelta

    context = {
        "reference_code": report.reference_code,
        "what_happened": report.what_happened,
        "expected_behavior": report.expected_behavior,
        "url": report.url,
        "browser_info": report.browser_info,
        "console_errors": report.console_errors,
        "api_errors": report.api_errors,
        "has_screenshot": bool(report.screenshot_path),
        "correlated_logs": [],
    }

    # Fetch correlated logs if trace_id is available
    if report.trace_id:
        cutoff = report.created_at - timedelta(hours=1)
        logs = db.query(LogEntry).filter(
            LogEntry.trace_id == report.trace_id,
            LogEntry.timestamp >= cutoff,
        ).order_by(LogEntry.timestamp.desc()).limit(20).all()

        context["correlated_logs"] = [
            {
                "level": log.level,
                "logger": log.logger,
                "message": log.message[:500] if log.message else None,
                "error_type": log.error_type,
                "timestamp": log.timestamp.isoformat() if log.timestamp else None,
            }
            for log in logs
        ]

    return context


def _process_with_agent(db, report: "BugReport", agent: "Agent", context: dict) -> dict:
    """
    Process bug report using an AI agent.

    For now, this uses heuristic triage. In the future, this will
    invoke the agent's bug_report_triage skill via the conversation system.
    """
    # TODO: Implement full agent-based processing when skill is ready
    # For now, use enhanced heuristics based on context
    return _heuristic_triage(context)


def _heuristic_triage(context: dict) -> dict:
    """
    Perform heuristic-based triage when agent is not available.

    Analyzes the bug report context to determine category and severity.
    """
    what_happened = (context.get("what_happened") or "").lower()
    url = context.get("url") or ""
    api_errors = context.get("api_errors") or []
    console_errors = context.get("console_errors") or []
    correlated_logs = context.get("correlated_logs") or []

    # Determine category
    category = "ui"  # default
    if api_errors or any("api" in (log.get("logger") or "") for log in correlated_logs):
        category = "api"
    elif any(word in what_happened for word in ["slow", "loading", "timeout", "performance"]):
        category = "performance"
    elif any(word in what_happened for word in ["security", "password", "login", "auth"]):
        category = "security"
    elif any(word in what_happened for word in ["data", "missing", "wrong", "incorrect"]):
        category = "data"

    # Determine severity
    severity = "medium"  # default

    # Check for critical indicators
    has_500_error = any(
        (err.get("status") or 0) >= 500
        for err in api_errors
    )
    has_critical_logs = any(
        (log.get("level") or 0) >= 50
        for log in correlated_logs
    )

    if has_500_error or has_critical_logs:
        severity = "high"
    elif any(word in what_happened for word in ["crash", "broken", "cannot", "blocked", "stuck"]):
        severity = "high"
    elif any(word in what_happened for word in ["critical", "urgent", "emergency"]):
        severity = "critical"
    elif any(word in what_happened for word in ["minor", "cosmetic", "typo", "small"]):
        severity = "low"

    # Determine affected component from URL
    affected_component = None
    if url:
        # Extract path segments
        from urllib.parse import urlparse
        path = urlparse(url).path
        segments = [s for s in path.split("/") if s]
        if segments:
            # Use first meaningful segment
            if segments[0] == "ecosystem" and len(segments) > 2:
                affected_component = segments[2]  # e.g., "chat", "agents", "settings"
            else:
                affected_component = segments[0]

    # Build summary
    summary_parts = [f"User reported issue on {url or 'unknown page'}"]
    if api_errors:
        summary_parts.append(f"{len(api_errors)} API errors captured")
    if console_errors:
        summary_parts.append(f"{len(console_errors)} console errors captured")
    if correlated_logs:
        error_logs = [l for l in correlated_logs if (l.get("level") or 0) >= 40]
        if error_logs:
            summary_parts.append(f"{len(error_logs)} related error logs found")

    summary = ". ".join(summary_parts) + "."

    # Build action items
    action_items = []
    if api_errors:
        action_items.append("Investigate API errors in captured context")
    if correlated_logs:
        action_items.append(f"Review correlated logs (trace_id: {context.get('trace_id', 'N/A')})")
    if context.get("has_screenshot"):
        action_items.append("Review screenshot attachment")
    if category == "api":
        action_items.append("Check backend service health and error rates")
    if severity in ("critical", "high"):
        action_items.append("Prioritize for immediate investigation")

    return {
        "category": category,
        "severity": severity,
        "affected_component": affected_component,
        "summary": summary,
        "action_items": action_items,
    }


@celery_app.task(base=DatabaseTask, bind=True, max_retries=3, default_retry_delay=120)
def sync_bug_report_to_project(self, bug_report_id: int):
    """Sync a triaged bug report to the LF internal project board."""
    from modules.services.bug_report_sync_service import sync_bug_report_to_lf_project

    logger.info("Syncing bug report %s to LF project", bug_report_id)
    try:
        result = sync_bug_report_to_lf_project(self.db, int(bug_report_id))
        logger.info("Bug report %s PM sync result: %s", bug_report_id, result)
        return result
    except Exception as e:
        logger.error("Error syncing bug report %s: %s", bug_report_id, e, exc_info=True)
        raise self.retry(exc=e)
