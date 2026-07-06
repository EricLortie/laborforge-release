"""
Periodic Report Generation Workflow Helpers

Functions to support automated report generation with metric collection
and trend analysis.
"""

import logging
from typing import Dict, Any, List, Optional
from datetime import datetime, timedelta, timezone
from enum import Enum

logger = logging.getLogger(__name__)


class ReportPeriod(str, Enum):
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    CUSTOM = "custom"


class ReportType(str, Enum):
    SUMMARY = "summary"           # High-level overview
    DETAILED = "detailed"         # Full breakdown
    COMPARATIVE = "comparative"   # Period-over-period comparison
    EXECUTIVE = "executive"       # Executive summary with KPIs


def calculate_report_period(
    report_type: str = "weekly",
    end_date: Optional[str] = None,
    **kwargs,
) -> Dict[str, Any]:
    """
    Calculate the date range for a report period.

    Args:
        report_type: daily, weekly, monthly, quarterly
        end_date: End date (ISO format), defaults to yesterday

    Returns:
        Dict with start_date, end_date, and period info
    """
    if end_date:
        end = datetime.fromisoformat(end_date.replace("Z", "+00:00"))
        # Ensure timezone-aware
        if end.tzinfo is None:
            end = end.replace(tzinfo=timezone.utc)
    else:
        end = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=1)

    try:
        period = ReportPeriod(report_type.lower())
    except ValueError:
        period = ReportPeriod.WEEKLY

    if period == ReportPeriod.DAILY:
        start = end
        period_label = end.strftime("%B %d, %Y")
    elif period == ReportPeriod.WEEKLY:
        start = end - timedelta(days=6)
        period_label = f"{start.strftime('%b %d')} - {end.strftime('%b %d, %Y')}"
    elif period == ReportPeriod.MONTHLY:
        start = end.replace(day=1)
        period_label = end.strftime("%B %Y")
    elif period == ReportPeriod.QUARTERLY:
        quarter = (end.month - 1) // 3
        start = end.replace(month=quarter * 3 + 1, day=1)
        period_label = f"Q{quarter + 1} {end.year}"
    else:
        start = end - timedelta(days=7)
        period_label = f"{start.strftime('%b %d')} - {end.strftime('%b %d, %Y')}"

    return {
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "period_type": period.value,
        "period_label": period_label,
        "days_in_period": (end - start).days + 1,
    }


def calculate_metric_trends(
    current_metrics: Dict[str, Any],
    previous_metrics: Optional[Dict[str, Any]] = None,
    **kwargs,
) -> Dict[str, Any]:
    """
    Calculate trends by comparing current to previous period metrics.

    Args:
        current_metrics: Metrics for current period
        previous_metrics: Metrics for previous period (for comparison)

    Returns:
        Dict with trends and change percentages
    """
    trends = {}

    for key, current_value in current_metrics.items():
        if not isinstance(current_value, (int, float)):
            continue

        trend_info = {
            "current": current_value,
            "previous": None,
            "change": None,
            "change_percent": None,
            "direction": "stable",
        }

        if previous_metrics and key in previous_metrics:
            prev_value = previous_metrics[key]
            if isinstance(prev_value, (int, float)) and prev_value != 0:
                change = current_value - prev_value
                change_percent = (change / prev_value) * 100

                trend_info["previous"] = prev_value
                trend_info["change"] = change
                trend_info["change_percent"] = round(change_percent, 1)

                if change_percent > 5:
                    trend_info["direction"] = "up"
                elif change_percent < -5:
                    trend_info["direction"] = "down"
                else:
                    trend_info["direction"] = "stable"

        trends[key] = trend_info

    # Identify notable trends
    notable = []
    for key, trend in trends.items():
        if trend.get("change_percent") and abs(trend["change_percent"]) > 20:
            notable.append({
                "metric": key,
                "change_percent": trend["change_percent"],
                "direction": trend["direction"],
            })

    return {
        "trends": trends,
        "notable_changes": notable,
        "metrics_analyzed": len(trends),
    }


def format_report_section(
    title: str,
    metrics: Dict[str, Any],
    trends: Optional[Dict[str, Any]] = None,
    narrative: Optional[str] = None,
    **kwargs,
) -> Dict[str, Any]:
    """
    Format a section of the report with metrics and optional trends.

    Args:
        title: Section title
        metrics: Metrics to display
        trends: Optional trend data
        narrative: Optional narrative text

    Returns:
        Dict with formatted section content
    """
    # Build markdown content
    lines = [f"## {title}", ""]

    if narrative:
        lines.append(narrative)
        lines.append("")

    # Format metrics table
    lines.append("| Metric | Value | Trend |")
    lines.append("|--------|-------|-------|")

    for key, value in metrics.items():
        display_key = key.replace("_", " ").title()
        display_value = f"{value:,}" if isinstance(value, int) else str(value)

        trend_indicator = ""
        if trends and key in trends.get("trends", {}):
            trend = trends["trends"][key]
            if trend.get("direction") == "up":
                trend_indicator = f"↑ {trend.get('change_percent', '')}%"
            elif trend.get("direction") == "down":
                trend_indicator = f"↓ {trend.get('change_percent', '')}%"
            else:
                trend_indicator = "→ stable"

        lines.append(f"| {display_key} | {display_value} | {trend_indicator} |")

    lines.append("")

    return {
        "title": title,
        "content": "\n".join(lines),
        "metric_count": len(metrics),
        "has_trends": trends is not None,
        "has_narrative": narrative is not None,
    }


def assemble_report(
    title: str,
    period_info: Dict[str, Any],
    sections: List[Dict[str, Any]],
    executive_summary: Optional[str] = None,
    recommendations: Optional[List[str]] = None,
    **kwargs,
) -> Dict[str, Any]:
    """
    Assemble a complete report from sections.

    Args:
        title: Report title
        period_info: Period information from calculate_report_period
        sections: List of formatted sections
        executive_summary: Optional executive summary
        recommendations: Optional list of recommendations

    Returns:
        Dict with complete report content
    """
    lines = [
        f"# {title}",
        "",
        f"**Period:** {period_info.get('period_label', 'Unknown')}",
        f"**Generated:** {datetime.now(timezone.utc).strftime('%B %d, %Y at %H:%M UTC')}",
        "",
    ]

    if executive_summary:
        lines.extend([
            "## Executive Summary",
            "",
            executive_summary,
            "",
        ])

    # Add sections
    for section in sections:
        lines.append(section.get("content", ""))
        lines.append("")

    # Add recommendations
    if recommendations:
        lines.extend([
            "## Recommendations",
            "",
        ])
        for i, rec in enumerate(recommendations, 1):
            lines.append(f"{i}. {rec}")
        lines.append("")

    # Footer
    lines.extend([
        "---",
        f"*Report generated automatically by LaborForge*",
    ])

    content = "\n".join(lines)

    return {
        "title": title,
        "content": content,
        "period": period_info,
        "section_count": len(sections),
        "word_count": len(content.split()),
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


# ============================================================================
# Workflow-callable functions
# ============================================================================

def workflow_calculate_period(
    report_type: str = "weekly",
    end_date: Optional[str] = None,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for period calculation."""
    return calculate_report_period(report_type=report_type, end_date=end_date)


def workflow_calculate_trends(
    current_metrics: Dict[str, Any],
    previous_metrics: Optional[Dict[str, Any]] = None,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for trend calculation."""
    return calculate_metric_trends(
        current_metrics=current_metrics,
        previous_metrics=previous_metrics,
    )


def workflow_format_section(
    title: str,
    metrics: Dict[str, Any],
    trends: Optional[Dict[str, Any]] = None,
    narrative: Optional[str] = None,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for section formatting."""
    return format_report_section(
        title=title,
        metrics=metrics,
        trends=trends,
        narrative=narrative,
    )


def workflow_assemble_report(
    title: str,
    period_info: Dict[str, Any],
    sections: List[Dict[str, Any]],
    executive_summary: Optional[str] = None,
    recommendations: Optional[List[str]] = None,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for report assembly."""
    return assemble_report(
        title=title,
        period_info=period_info,
        sections=sections,
        executive_summary=executive_summary,
        recommendations=recommendations,
    )
