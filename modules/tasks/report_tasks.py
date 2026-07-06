"""
Report Generation Tasks

Celery tasks for scheduled report generation.
Reports are generated for all active ecosystems based on their configuration.
"""

import logging
import asyncio
from datetime import datetime, timezone, timedelta, time
from typing import Dict, Any, List, Optional

from modules.celery_app import celery_app, celery_llm_priority_context
from modules.database import SessionLocal
from modules.tasks.base import DatabaseTask

logger = logging.getLogger(__name__)


def _parse_schedule_time(time_str: str) -> time:
    """Parse a time string like '06:00' into a time object."""
    try:
        parts = time_str.split(":")
        return time(hour=int(parts[0]), minute=int(parts[1]) if len(parts) > 1 else 0)
    except (ValueError, IndexError):
        return time(hour=6, minute=0)  # Default to 6 AM


def _is_report_due(
    report_type: str,
    schedule_config: Dict[str, Any],
    last_report_time: Optional[datetime],
) -> bool:
    """
    Check if a report is due to be generated based on schedule config.

    Args:
        report_type: daily, weekly, or monthly
        schedule_config: Schedule configuration for this report type
        last_report_time: When the last report of this type was generated

    Returns:
        True if the report should be generated now
    """
    if not schedule_config.get("enabled", True):
        return False

    now = datetime.now(timezone.utc)
    scheduled_time = _parse_schedule_time(schedule_config.get("time", "06:00"))

    # If we haven't generated a report yet today (for daily) or this period, check if it's time
    if report_type == "daily":
        # Check if we're past the scheduled time and haven't generated today
        if last_report_time:
            # If we generated today, skip
            if last_report_time.date() == now.date():
                return False
            # If we generated yesterday but it's not yet scheduled time, skip
            if last_report_time.date() == (now.date() - timedelta(days=1)):
                if now.time() < scheduled_time:
                    return False
        # It's due if we're past the scheduled time
        return now.time() >= scheduled_time

    elif report_type == "weekly":
        scheduled_day = schedule_config.get("day", "monday").lower()
        day_map = {
            "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
            "friday": 4, "saturday": 5, "sunday": 6
        }
        target_weekday = day_map.get(scheduled_day, 0)

        # Check if today is the scheduled day and we're past the time
        if now.weekday() == target_weekday:
            if now.time() >= scheduled_time:
                # Check if we already generated this week
                if last_report_time:
                    week_start = now.date() - timedelta(days=now.weekday())
                    last_week_start = last_report_time.date() - timedelta(days=last_report_time.weekday())
                    if week_start == last_week_start:
                        return False
                return True
        return False

    elif report_type == "monthly":
        scheduled_day = schedule_config.get("day", 1)

        # Check if today is the scheduled day and we're past the time
        if now.day == scheduled_day:
            if now.time() >= scheduled_time:
                # Check if we already generated this month
                if last_report_time:
                    if (last_report_time.year == now.year and
                        last_report_time.month == now.month):
                        return False
                return True
        return False

    return False


@celery_app.task(
    name="reports.check_scheduled_reports",
    bind=True,
    base=DatabaseTask,
    soft_time_limit=300,  # 5 minutes
    time_limit=360,  # 6 minutes hard limit
    max_retries=1,
)
def check_scheduled_reports(self) -> Dict[str, Any]:
    """
    Check for due scheduled reports and generate them.

    Runs every 5 minutes via Celery Beat. For each active ecosystem,
    checks if any reports (daily, weekly, monthly) are due based on
    their schedule configuration.
    """
    from modules.models import Ecosystem, ReportGeneration
    from modules.services.report_generation_service import ReportGenerationService
    from modules.cascading_config import CascadingConfigManager

    logger.info("Checking for scheduled reports")
    results = {
        "checked_ecosystems": 0,
        "reports_generated": 0,
        "reports_skipped": 0,
        "errors": [],
    }

    db = SessionLocal()
    try:
        # Get all active ecosystems
        ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()
        results["checked_ecosystems"] = len(ecosystems)

        for ecosystem in ecosystems:
            try:
                # Get report configuration for this ecosystem
                ccm = CascadingConfigManager(db)
                reports_config = ccm.get_setting(ecosystem.id, "reports", {})

                if not reports_config.get("enabled", True):
                    continue

                schedule_config = reports_config.get("schedule", {})

                # Check each report type
                for report_type in ["daily", "weekly", "monthly"]:
                    type_schedule = schedule_config.get(report_type, {})

                    if not type_schedule.get("enabled", True):
                        continue

                    # Get last report of this type
                    last_report = (
                        db.query(ReportGeneration)
                        .filter(
                            ReportGeneration.ecosystem_id == ecosystem.id,
                            ReportGeneration.report_type == report_type,
                            ReportGeneration.status == "completed",
                        )
                        .order_by(ReportGeneration.generated_at.desc())
                        .first()
                    )

                    last_time = last_report.generated_at if last_report else None

                    if _is_report_due(report_type, type_schedule, last_time):
                        logger.info(
                            f"Generating {report_type} report for ecosystem "
                            f"{ecosystem.id} ({ecosystem.name})"
                        )

                        # Generate the report
                        with celery_llm_priority_context("low_priority"):
                            service = ReportGenerationService(
                                db=db,
                                ecosystem_id=ecosystem.id,
                            )
                            result = asyncio.run(
                                service.generate_report(
                                    report_type=report_type,
                                    trigger="scheduled",
                                )
                            )

                        if result.get("status") == "success":
                            results["reports_generated"] += 1
                            logger.info(
                                f"Generated {report_type} report "
                                f"{result.get('report_slug')} for {ecosystem.name}"
                            )
                        elif result.get("status") == "exists":
                            results["reports_skipped"] += 1
                        else:
                            results["errors"].append({
                                "ecosystem_id": ecosystem.id,
                                "report_type": report_type,
                                "error": result.get("error", "Unknown error"),
                            })
                    else:
                        results["reports_skipped"] += 1

            except Exception as e:
                logger.warning(f"Error checking reports for ecosystem {ecosystem.id}: {e}")
                results["errors"].append({
                    "ecosystem_id": ecosystem.id,
                    "error": str(e),
                })

        logger.info(
            f"Scheduled reports check complete: "
            f"{results['reports_generated']} generated, "
            f"{results['reports_skipped']} skipped, "
            f"{len(results['errors'])} errors"
        )

        return results

    except Exception as e:
        logger.exception(f"Error in check_scheduled_reports: {e}")
        return {"status": "error", "error": str(e)}
    finally:
        db.close()


@celery_app.task(
    name="reports.generate_report",
    bind=True,
    base=DatabaseTask,
    soft_time_limit=180,  # 3 minutes
    time_limit=240,  # 4 minutes hard limit
    max_retries=2,
)
def generate_report_task(
    self,
    ecosystem_id: int,
    report_type: str = "daily",
    target_date: Optional[str] = None,
    user_id: Optional[int] = None,
    agent_id: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Generate a report for a specific ecosystem.

    This task can be called directly to generate on-demand reports.

    Args:
        ecosystem_id: The ecosystem to generate a report for
        report_type: daily, weekly, or monthly
        target_date: Optional date string (YYYY-MM-DD)
        user_id: User who triggered the report
        agent_id: Agent who triggered the report
    """
    from modules.services.report_generation_service import ReportGenerationService
    from datetime import date

    logger.info(f"Generating {report_type} report for ecosystem {ecosystem_id}")

    db = SessionLocal()
    try:
        parsed_date = None
        if target_date:
            parsed_date = date.fromisoformat(target_date)

        with celery_llm_priority_context("low_priority"):
            service = ReportGenerationService(
                db=db,
                ecosystem_id=ecosystem_id,
                user_id=user_id,
                agent_id=agent_id,
            )
            result = asyncio.run(
                service.generate_report(
                    report_type=report_type,
                    target_date=parsed_date,
                    trigger="manual",
                )
            )

        return result

    except Exception as e:
        logger.exception(f"Error generating report: {e}")
        return {"status": "error", "error": str(e)}
    finally:
        db.close()
