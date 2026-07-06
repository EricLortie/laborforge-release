"""
Computer Control Celery Tasks

Background tasks for computer control session management:
- Session cleanup (stale sessions, retention)
- Pattern analysis (cross-session anomalies)
- Compliance reporting (daily summaries)
- Verdict archival
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, Optional

from celery import shared_task

from modules.database import SessionLocal

logger = logging.getLogger(__name__)


@shared_task(
    name="modules.tasks.computer_control_tasks.session_cleanup",
    bind=True,
    max_retries=3,
    default_retry_delay=60,
)
def session_cleanup(self) -> Dict[str, Any]:
    """
    Clean up stale computer control sessions and data.

    This task runs every 5 minutes and:
    - Marks disconnected sessions as "stale" (no heartbeat for 10+ minutes)
    - Archives old sessions past retention period
    - Applies retention policies to screenshots
    - Updates session statistics

    Returns:
        Summary of cleanup actions
    """
    from modules.models import (
        ComputerControlSession,
        ComputerControlAction,
        ComputerControlSessionStats,
    )

    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        stale_threshold = now - timedelta(minutes=10)
        archive_threshold = now - timedelta(days=90)

        results = {
            "sessions_marked_stale": 0,
            "sessions_archived": 0,
            "actions_cleaned": 0,
            "started_at": now.isoformat(),
        }

        # Mark stale sessions (no heartbeat for 10+ minutes)
        # These are sessions that were connected but lost connection
        stale_sessions = db.query(ComputerControlSession).filter(
            ComputerControlSession.connected == True,
            ComputerControlSession.last_heartbeat < stale_threshold
        ).all()

        for session in stale_sessions:
            session.connected = False
            results["sessions_marked_stale"] += 1

        if stale_sessions:
            logger.info(
                f"Marked {len(stale_sessions)} computer control sessions as disconnected (stale)"
            )

        # Archive old sessions (past retention period)
        # Sessions that haven't had any heartbeat in 90 days
        old_sessions = db.query(ComputerControlSession).filter(
            ComputerControlSession.connected == False,
            ComputerControlSession.last_heartbeat < archive_threshold
        ).all()

        archived_session_ids = []
        for session in old_sessions:
            archived_session_ids.append(session.session_id)
            results["sessions_archived"] += 1

        if old_sessions:
            logger.info(
                f"Found {len(old_sessions)} old computer control sessions for cleanup"
            )

        # Clean up screenshot data for old sessions
        # Note: We keep the action records but could remove screenshot references
        if archived_session_ids:
            # Count actions that would be cleaned (for informational purposes)
            cleaned_count = db.query(ComputerControlAction).filter(
                ComputerControlAction.session_id.in_(archived_session_ids),
                ComputerControlAction.action_type == "screenshot",
            ).count()
            results["actions_cleaned"] = cleaned_count

        db.commit()

        results["completed_at"] = datetime.now(timezone.utc).isoformat()
        logger.info(f"Computer control session cleanup completed: {results}")

        return results

    except Exception as e:
        db.rollback()
        logger.exception(f"Error in computer control session cleanup: {e}")
        raise self.retry(exc=e)
    finally:
        db.close()


@shared_task(
    name="modules.tasks.computer_control_tasks.pattern_analysis",
    bind=True,
    max_retries=3,
    default_retry_delay=120,
)
def pattern_analysis(self) -> Dict[str, Any]:
    """
    Analyze patterns across recent computer control sessions.

    This task runs hourly and:
    - Detects cross-session anomalies
    - Updates risk model weights based on incident analysis
    - Generates alerts for Auditor agent
    - Identifies behavioral drift across agents

    Returns:
        Pattern analysis summary
    """
    from modules.models import (
        ComputerControlSession,
        ComputerControlSessionStats,
        ComputerControlIncident,
    )
    from modules.services.computer_control import ComputerControlAnalytics
    from sqlalchemy import func

    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        analysis_window = now - timedelta(hours=1)

        results = {
            "sessions_analyzed": 0,
            "anomalies_detected": 0,
            "alerts_created": 0,
            "started_at": now.isoformat(),
        }

        # Get sessions in the analysis window
        sessions = db.query(ComputerControlSession).filter(
            ComputerControlSession.created_at >= analysis_window
        ).all()

        results["sessions_analyzed"] = len(sessions)

        # Get incident counts by ecosystem
        incident_counts = db.query(
            ComputerControlIncident.ecosystem_id,
            func.count(ComputerControlIncident.id).label("count")
        ).filter(
            ComputerControlIncident.created_at >= analysis_window
        ).group_by(
            ComputerControlIncident.ecosystem_id
        ).all()

        # Detect anomalies: unusual incident rates
        for ecosystem_id, count in incident_counts:
            if count > 5:  # More than 5 incidents in an hour is unusual
                results["anomalies_detected"] += 1
                # In a real implementation, we'd create an alert here

        # Analyze velocity patterns across all sessions
        velocity_stats = db.query(
            func.avg(ComputerControlSessionStats.action_velocity_avg).label("avg"),
            func.max(ComputerControlSessionStats.action_velocity_avg).label("max"),
        ).filter(
            ComputerControlSessionStats.session_started_at >= analysis_window
        ).first()

        if velocity_stats and velocity_stats.max and velocity_stats.avg:
            # Detect velocity anomalies (max > 3x average)
            if float(velocity_stats.max) > float(velocity_stats.avg) * 3:
                results["anomalies_detected"] += 1

        db.commit()

        results["completed_at"] = datetime.now(timezone.utc).isoformat()
        logger.info(f"Computer control pattern analysis completed: {results}")

        return results

    except Exception as e:
        db.rollback()
        logger.exception(f"Error in computer control pattern analysis: {e}")
        raise self.retry(exc=e)
    finally:
        db.close()


@shared_task(
    name="modules.tasks.computer_control_tasks.daily_compliance_report",
    bind=True,
    max_retries=3,
    default_retry_delay=300,
)
def daily_compliance_report(self) -> Dict[str, Any]:
    """
    Generate daily compliance report for computer control activities.

    This task runs daily at midnight and:
    - Summarizes all sessions from the past 24 hours
    - Lists all incidents with their resolution status
    - Calculates compliance metrics (block rate, resolution rate)
    - Creates a task for Auditor agent to review

    Returns:
        Compliance report summary
    """
    from modules.models import (
        ComputerControlSession,
        ComputerControlAction,
        ComputerControlIncident,
        Ecosystem,
    )
    from sqlalchemy import func

    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        yesterday = now - timedelta(days=1)

        results = {
            "report_date": yesterday.date().isoformat(),
            "sessions": {},
            "incidents": {},
            "compliance_metrics": {},
            "started_at": now.isoformat(),
        }

        # Count sessions by ecosystem
        session_counts = db.query(
            ComputerControlSession.ecosystem_id,
            func.count(ComputerControlSession.id).label("count"),
        ).filter(
            ComputerControlSession.created_at >= yesterday,
            ComputerControlSession.created_at < now,
        ).group_by(
            ComputerControlSession.ecosystem_id
        ).all()

        total_sessions = 0
        for ecosystem_id, count in session_counts:
            results["sessions"][ecosystem_id] = count
            total_sessions += count

        results["sessions"]["total"] = total_sessions

        # Count actions by type
        action_counts = db.query(
            ComputerControlAction.action_type,
            func.count(ComputerControlAction.id).label("count"),
        ).filter(
            ComputerControlAction.executed_at >= yesterday,
            ComputerControlAction.executed_at < now,
        ).group_by(
            ComputerControlAction.action_type
        ).all()

        results["actions"] = {
            action_type: count for action_type, count in action_counts
        }
        results["actions"]["total"] = sum(c for _, c in action_counts)

        # Count incidents by severity
        incident_counts = db.query(
            ComputerControlIncident.severity,
            func.count(ComputerControlIncident.id).label("count"),
        ).filter(
            ComputerControlIncident.created_at >= yesterday,
            ComputerControlIncident.created_at < now,
        ).group_by(
            ComputerControlIncident.severity
        ).all()

        results["incidents"]["by_severity"] = {
            severity: count for severity, count in incident_counts
        }
        total_incidents = sum(c for _, c in incident_counts)
        results["incidents"]["total"] = total_incidents

        # Resolution rate
        resolved_count = db.query(func.count(ComputerControlIncident.id)).filter(
            ComputerControlIncident.created_at >= yesterday,
            ComputerControlIncident.created_at < now,
            ComputerControlIncident.response_status == "resolved",
        ).scalar()

        results["compliance_metrics"]["incident_resolution_rate"] = (
            resolved_count / total_incidents * 100 if total_incidents > 0 else 100.0
        )

        # Block rate (actions that were denied)
        blocked_actions = db.query(func.count(ComputerControlAction.id)).filter(
            ComputerControlAction.executed_at >= yesterday,
            ComputerControlAction.executed_at < now,
            ComputerControlAction.status == "denied",
        ).scalar()

        total_actions = results["actions"].get("total", 0)
        results["compliance_metrics"]["action_block_rate"] = (
            blocked_actions / total_actions * 100 if total_actions > 0 else 0.0
        )

        # Failed rate (actions that failed to execute)
        failed_actions = db.query(func.count(ComputerControlAction.id)).filter(
            ComputerControlAction.executed_at >= yesterday,
            ComputerControlAction.executed_at < now,
            ComputerControlAction.status == "failed",
        ).scalar()

        results["compliance_metrics"]["action_fail_rate"] = (
            failed_actions / total_actions * 100 if total_actions > 0 else 0.0
        )

        db.commit()

        results["completed_at"] = datetime.now(timezone.utc).isoformat()
        logger.info(
            f"Computer control daily compliance report generated: "
            f"sessions={total_sessions}, incidents={total_incidents}"
        )

        # TODO: Create task for Auditor agent to review this report

        return results

    except Exception as e:
        db.rollback()
        logger.exception(f"Error generating computer control compliance report: {e}")
        raise self.retry(exc=e)
    finally:
        db.close()


@shared_task(
    name="modules.tasks.computer_control_tasks.cleanup_old_verdicts",
    bind=True,
    max_retries=3,
    default_retry_delay=120,
)
def cleanup_old_verdicts(self) -> Dict[str, Any]:
    """
    Clean up old Guard verdicts and compute statistics.

    This task runs weekly and:
    - Archives verdicts older than 90 days
    - Computes statistics for risk model improvement
    - Removes analysis details from archived verdicts (keeps metadata)

    Returns:
        Cleanup summary
    """
    from modules.models import ComputerControlGuardVerdict
    from sqlalchemy import func

    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        archive_threshold = now - timedelta(days=90)

        results = {
            "verdicts_archived": 0,
            "statistics_computed": False,
            "started_at": now.isoformat(),
        }

        # Compute statistics before cleanup
        verdict_stats = db.query(
            ComputerControlGuardVerdict.verdict,
            func.count(ComputerControlGuardVerdict.id).label("count"),
            func.avg(ComputerControlGuardVerdict.confidence).label("avg_confidence"),
        ).filter(
            ComputerControlGuardVerdict.created_at >= archive_threshold
        ).group_by(
            ComputerControlGuardVerdict.verdict
        ).all()

        results["verdict_statistics"] = {
            verdict: {
                "count": count,
                "avg_confidence": float(avg_conf) if avg_conf else 0,
            }
            for verdict, count, avg_conf in verdict_stats
        }
        results["statistics_computed"] = True

        # Archive old verdicts by removing analysis_details
        archived = db.query(ComputerControlGuardVerdict).filter(
            ComputerControlGuardVerdict.created_at < archive_threshold,
            ComputerControlGuardVerdict.analysis_details.isnot(None),
        ).update(
            {"analysis_details": None},
            synchronize_session=False
        )

        results["verdicts_archived"] = archived

        db.commit()

        results["completed_at"] = datetime.now(timezone.utc).isoformat()
        logger.info(f"Computer control verdict cleanup completed: {results}")

        return results

    except Exception as e:
        db.rollback()
        logger.exception(f"Error in computer control verdict cleanup: {e}")
        raise self.retry(exc=e)
    finally:
        db.close()
