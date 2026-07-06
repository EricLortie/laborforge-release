"""Post-triage side effects for bug reports (incident review + PM sync)."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from modules.models import BugReport

logger = logging.getLogger(__name__)


def run_bug_report_post_triage_effects(db, report: "BugReport") -> None:
    """
    Fire async follow-ups after a bug report is triaged (chat tool or Celery).

    Never raises — callers already committed triage state.
    """
    if not report:
        return

    try:
        severity = (report.severity or "").lower()
        should_review = (
            severity in {"critical", "high"}
            or bool(report.trace_id)
            or bool(report.api_errors)
            or bool(report.console_errors)
        )
        if should_review:
            from modules.services.incident_review_service import create_bug_report_incident_review

            create_bug_report_incident_review(db, int(report.id))
    except Exception as review_error:
        logger.warning(
            "Failed to create incident review for bug report %s: %s",
            getattr(report, "reference_code", report.id),
            review_error,
        )

    if getattr(report, "sync_status", None) == "synced":
        return

    try:
        from modules.tasks.bug_report_tasks import sync_bug_report_to_project

        sync_bug_report_to_project.delay(int(report.id))
    except Exception as sync_error:
        logger.warning(
            "Failed to enqueue PM sync for bug report %s: %s",
            getattr(report, "reference_code", report.id),
            sync_error,
        )
