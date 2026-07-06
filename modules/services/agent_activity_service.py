"""
Agent Activity Service

Service layer for generating agent activity reports.
Used by both the workflow and direct MCP tool calls.
"""

import logging
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, Optional, List
from sqlalchemy.orm import Session

from modules.database import SessionLocal
from modules.services.report_sections import render_section, SectionResult

logger = logging.getLogger(__name__)


async def validate_agent_access(
    agent_id: int,
    ecosystem_id: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Validate that an agent exists and is accessible.

    Args:
        agent_id: ID of the agent to validate
        ecosystem_id: Optional ecosystem to check membership

    Returns:
        Dict with validation result
    """
    db = SessionLocal()
    try:
        from modules._models_core import Agent

        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        if not agent:
            return {
                "valid": False,
                "error": f"Agent {agent_id} not found",
            }

        # Check ecosystem if provided
        if ecosystem_id and agent.ecosystem_id != ecosystem_id:
            # Allow platform-scope access for system agents
            if not agent.is_platform_agent:
                return {
                    "valid": False,
                    "error": f"Agent {agent_id} does not belong to ecosystem {ecosystem_id}",
                }

        return {
            "valid": True,
            "agent_id": agent.id,
            "agent_name": agent.name,
            "agent_slug": agent.slug,
            "ecosystem_id": agent.ecosystem_id,
        }
    finally:
        db.close()


async def generate_agent_activity_report(
    agent_id: Optional[int] = None,
    ecosystem_id: Optional[int] = None,
    period_start: Optional[datetime] = None,
    period_end: Optional[datetime] = None,
    platform_scope: bool = False,
) -> Dict[str, Any]:
    """
    Generate an agent activity report.

    Args:
        agent_id: Specific agent to report on (None for all agents)
        ecosystem_id: Ecosystem to scope to (None for platform-wide)
        period_start: Start of report period
        period_end: End of report period
        platform_scope: If True, report on all ecosystems

    Returns:
        Dict with report data and markdown
    """
    db = SessionLocal()
    try:
        # Default time period: last 24 hours
        if period_end is None:
            period_end = datetime.now(timezone.utc)
        if period_start is None:
            period_start = period_end - timedelta(days=1)

        # Use the agent_activity section renderer
        config = {
            "agent_id": agent_id,
            "platform_scope": platform_scope or (ecosystem_id is None),
        }

        # Render the section
        result = await render_section(
            name="agent_activity",
            db=db,
            ecosystem_id=ecosystem_id or 1,  # Default to admin ecosystem
            period_start=period_start,
            period_end=period_end,
            config=config,
        )

        return {
            "success": result.error is None,
            "data": result.data,
            "markdown": result.markdown,
            "metrics": result.metrics,
            "error": result.error,
            "render_time_ms": result.render_time_ms,
        }
    except Exception as e:
        logger.exception(f"Failed to generate agent activity report: {e}")
        return {
            "success": False,
            "error": str(e),
            "data": {},
            "markdown": f"## Agent Activity Report\n\n*Error generating report: {e}*\n",
            "metrics": {},
        }
    finally:
        db.close()


async def save_agent_report_as_content(
    agent_id: Optional[int],
    ecosystem_id: int,
    report_data: Dict[str, Any],
    report_type: str,
    period_start: datetime,
    period_end: datetime,
) -> Dict[str, Any]:
    """
    Save agent report as a Content document with file storage for vectorization.

    Args:
        agent_id: Agent the report is for (None for aggregated)
        ecosystem_id: Ecosystem to store the content in
        report_data: Report data from generate_agent_activity_report
        report_type: Type of report (daily, weekly, monthly)
        period_start: Report period start
        period_end: Report period end

    Returns:
        Dict with content_id, report_id and status
    """
    import io
    from modules.services.file_storage_service import FileStorageService

    db = SessionLocal()
    try:
        from modules._models_core import Content, Agent, Ecosystem, ReportGeneration
        from modules.utils.content_category_resolution import resolve_reports_category_id

        # Generate filename and slug
        date_str = period_start.strftime("%Y-%m-%d")
        if agent_id:
            agent = db.query(Agent).filter(Agent.id == agent_id).first()
            agent_slug = agent.slug if agent else f"agent-{agent_id}"
            filename = f"agent-report-{agent_slug}-{report_type}-{date_str}.md"
            slug = f"agent-report-{agent_slug}-{report_type}-{date_str}"
        else:
            filename = f"agents-report-{report_type}-{date_str}.md"
            slug = f"agents-report-{report_type}-{date_str}"

        markdown_content = report_data.get("markdown", "")

        # Get ecosystem info for visibility
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        ecosystem_slug = ecosystem.slug if ecosystem else ""
        platform_slugs = {"admin", "brand", "social"}
        is_public = ecosystem_slug in platform_slugs

        # Check if report already exists
        existing_report = db.query(ReportGeneration).filter(
            ReportGeneration.ecosystem_id == ecosystem_id,
            ReportGeneration.report_slug == slug,
        ).first()

        if existing_report:
            # Update existing report content
            existing_report.markdown_content = markdown_content
            existing_report.generated_at = datetime.now(timezone.utc)

            # Re-upload file to storage for re-vectorization
            storage_service = FileStorageService(db, ecosystem_id)
            file_data = io.BytesIO(markdown_content.encode("utf-8"))
            canonical_key = f"eco/{ecosystem_id}/reports/agents/{filename}"
            await storage_service.upload_file_with_canonical_key(
                canonical_key=canonical_key,
                file_data=file_data,
                filename=filename,
                content_type="text/markdown",
                metadata={"report_type": f"agent-{report_type}", "agent_id": str(agent_id) if agent_id else "all"},
            )

            # Mark content for re-vectorization
            if existing_report.content_id:
                existing_content = db.query(Content).filter(Content.id == existing_report.content_id).first()
                if existing_content:
                    existing_content.vector_processing_status = "pending"
                    if existing_content.category_id is None:
                        rid = resolve_reports_category_id(db, ecosystem_id)
                        if rid:
                            existing_content.category_id = rid

            db.commit()
            return {
                "status": "updated",
                "report_id": existing_report.id,
                "content_id": existing_report.content_id,
                "slug": slug,
            }

        # Upload markdown to file storage for vectorization
        storage_service = FileStorageService(db, ecosystem_id)
        file_data = io.BytesIO(markdown_content.encode("utf-8"))
        canonical_key = f"eco/{ecosystem_id}/reports/agents/{filename}"

        upload_result = await storage_service.upload_file_with_canonical_key(
            canonical_key=canonical_key,
            file_data=file_data,
            filename=filename,
            content_type="text/markdown",
            metadata={"report_type": f"agent-{report_type}", "agent_id": str(agent_id) if agent_id else "all"},
        )

        if not upload_result.get("success"):
            logger.error(f"Failed to upload report to storage: {upload_result.get('error')}")
            return {
                "status": "error",
                "error": f"Storage upload failed: {upload_result.get('error')}",
            }

        # Create ReportGeneration record
        report = ReportGeneration(
            ecosystem_id=ecosystem_id,
            report_type=f"agent-{report_type}",
            report_slug=slug,
            period_start=period_start,
            period_end=period_end,
            generated_at=datetime.now(timezone.utc),
            status="completed",
            markdown_content=markdown_content,
            config_snapshot=report_data.get("data", {}),
        )
        db.add(report)
        db.flush()

        reports_cat_id = resolve_reports_category_id(db, ecosystem_id)

        # Create Content document linked to stored file
        content = Content(
            ecosystem_id=ecosystem_id,
            filename=filename,
            path=canonical_key,  # Use the canonical key for storage retrieval
            slug=slug,
            category="report",
            category_id=reports_cat_id,
            search_tier="platform" if is_public else "ecosystem",
            vector_processing_status="pending",  # Queue for vectorization
            federated_access="readable" if is_public else "none",
            federated_access_policy={
                "allowed_instances": ["*"] if is_public else [],
                "allowed_operations": ["search", "read", "summarize", "rag_query"],
            } if is_public else {},
        )
        db.add(content)
        db.flush()

        # Link report to content
        report.content_id = content.id
        db.commit()

        logger.info(f"Created agent report content {content.id} with storage key {canonical_key}")
        return {
            "status": "created",
            "report_id": report.id,
            "content_id": content.id,
            "slug": slug,
        }
    except Exception as e:
        logger.exception(f"Failed to save agent report as content: {e}")
        db.rollback()
        return {
            "status": "error",
            "error": str(e),
        }
    finally:
        db.close()


async def finalize_agent_report(
    agent_id: Optional[int],
    ecosystem_id: int,
    report_data: Dict[str, Any],
    content_id: Optional[int],
    llm_summary: Optional[str],
    period_start: datetime,
    period_end: datetime,
    report_type: str,
) -> Dict[str, Any]:
    """
    Finalize the agent report and prepare output.

    Args:
        agent_id: Agent the report is for
        ecosystem_id: Ecosystem ID
        report_data: Report data from generation
        content_id: ID of saved content (if any)
        llm_summary: LLM-generated summary (if any)
        period_start: Report period start
        period_end: Report period end
        report_type: Type of report

    Returns:
        Final result dict
    """
    totals = report_data.get("metrics", {}) or report_data.get("data", {}).get("totals", {})

    result = {
        "success": True,
        "agent_id": agent_id,
        "ecosystem_id": ecosystem_id,
        "report_type": report_type,
        "period_start": period_start.isoformat() if isinstance(period_start, datetime) else period_start,
        "period_end": period_end.isoformat() if isinstance(period_end, datetime) else period_end,
        "totals": totals,
        "content_id": content_id,
    }

    if llm_summary:
        result["llm_summary"] = llm_summary

    return result


# ============================================================================
# CONVENIENCE FUNCTIONS FOR DIRECT USE
# ============================================================================

async def get_agent_report(
    db: Session,
    agent_id: int,
    report_type: str = "daily",
    target_date: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Get or generate an agent activity report.

    This is a convenience function for direct use (not via workflow).

    Args:
        db: Database session
        agent_id: Agent to report on
        report_type: daily, weekly, or monthly
        target_date: Date to generate report for

    Returns:
        Report data dict
    """
    # Calculate period
    if target_date is None:
        target_date = datetime.now(timezone.utc)

    if report_type == "daily":
        period_start = target_date.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=1)
        period_end = period_start + timedelta(days=1)
    elif report_type == "weekly":
        days_since_monday = target_date.weekday()
        week_start = target_date.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days_since_monday + 7)
        period_start = week_start
        period_end = week_start + timedelta(days=7)
    elif report_type == "monthly":
        if target_date.month == 1:
            period_start = target_date.replace(year=target_date.year - 1, month=12, day=1, hour=0, minute=0, second=0, microsecond=0)
        else:
            period_start = target_date.replace(month=target_date.month - 1, day=1, hour=0, minute=0, second=0, microsecond=0)
        period_end = target_date.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    else:
        period_start = target_date - timedelta(days=1)
        period_end = target_date

    # Get agent's ecosystem
    from modules._models_core import Agent
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    ecosystem_id = agent.ecosystem_id if agent else 1

    return await generate_agent_activity_report(
        agent_id=agent_id,
        ecosystem_id=ecosystem_id,
        period_start=period_start,
        period_end=period_end,
        platform_scope=False,
    )


async def get_all_agents_report(
    db: Session,
    ecosystem_id: Optional[int] = None,
    report_type: str = "daily",
    target_date: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Get or generate a report for all agents.

    Args:
        db: Database session
        ecosystem_id: Ecosystem to scope to (None for platform-wide)
        report_type: daily, weekly, or monthly
        target_date: Date to generate report for

    Returns:
        Report data dict
    """
    # Calculate period
    if target_date is None:
        target_date = datetime.now(timezone.utc)

    if report_type == "daily":
        period_start = target_date.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=1)
        period_end = period_start + timedelta(days=1)
    elif report_type == "weekly":
        days_since_monday = target_date.weekday()
        week_start = target_date.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days_since_monday + 7)
        period_start = week_start
        period_end = week_start + timedelta(days=7)
    elif report_type == "monthly":
        if target_date.month == 1:
            period_start = target_date.replace(year=target_date.year - 1, month=12, day=1, hour=0, minute=0, second=0, microsecond=0)
        else:
            period_start = target_date.replace(month=target_date.month - 1, day=1, hour=0, minute=0, second=0, microsecond=0)
        period_end = target_date.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    else:
        period_start = target_date - timedelta(days=1)
        period_end = target_date

    return await generate_agent_activity_report(
        agent_id=None,
        ecosystem_id=ecosystem_id,
        period_start=period_start,
        period_end=period_end,
        platform_scope=(ecosystem_id is None),
    )
