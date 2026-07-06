"""
Bug Report Service - Handle bug report submission and processing.

Provides methods for:
- Creating bug reports from user submissions
- Generating unique reference codes
- Updating reports with agent triage results
- Querying reports by status, severity, etc.
"""

import logging
import secrets
import string
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session
from sqlalchemy import desc, func, or_, text

from modules.models import BugReport, User, Ecosystem


@dataclass
class BugReportSimilarityHit:
    """A single candidate bug report returned by similarity search."""
    bug_report_id: int
    reference_code: str
    what_happened_snippet: str
    agent_summary: Optional[str]
    status: str
    severity: Optional[str]
    affected_component: Optional[str]
    created_at: Optional[str]
    score: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "bug_report_id": self.bug_report_id,
            "reference_code": self.reference_code,
            "what_happened_snippet": self.what_happened_snippet,
            "agent_summary": self.agent_summary,
            "status": self.status,
            "severity": self.severity,
            "affected_component": self.affected_component,
            "created_at": self.created_at,
            "score": self.score,
        }

logger = logging.getLogger(__name__)


def generate_reference_code() -> str:
    """
    Generate a unique reference code for bug reports.

    Format: BR-XXXX where X is alphanumeric (uppercase + digits).
    Example: BR-4F2X, BR-9K7M
    """
    chars = string.ascii_uppercase + string.digits
    suffix = ''.join(secrets.choice(chars) for _ in range(4))
    return f"BR-{suffix}"


class BugReportService:
    """
    Service for bug report management.

    Usage:
        from modules.services.bug_report_service import BugReportService
        from modules.database import SessionLocal

        db = SessionLocal()
        service = BugReportService(db)
        report = service.create_bug_report(
            what_happened="The button doesn't work",
            url="https://example.com/dashboard",
            browser_info={"userAgent": "...", "viewport": {...}},
        )
    """

    def __init__(self, db: Session, ecosystem_id: Optional[int] = None):
        """
        Initialize the bug report service.

        Args:
            db: Database session
            ecosystem_id: Optional ecosystem context for the reports
        """
        self.db = db
        self.ecosystem_id = ecosystem_id

    def create_bug_report(
        self,
        what_happened: str,
        expected_behavior: Optional[str] = None,
        contact_email: Optional[str] = None,
        url: Optional[str] = None,
        browser_info: Optional[Dict[str, Any]] = None,
        console_errors: Optional[List[Dict[str, Any]]] = None,
        api_errors: Optional[List[Dict[str, Any]]] = None,
        screenshot_path: Optional[str] = None,
        trace_id: Optional[str] = None,
        session_id: Optional[str] = None,
        user_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> BugReport:
        """
        Create a new bug report.

        Args:
            what_happened: User's description of the issue
            expected_behavior: What the user expected to happen
            contact_email: User's contact email for follow-up
            url: Page URL where the issue occurred
            browser_info: Browser/device information
            console_errors: Captured console errors
            api_errors: Recent API errors from debug context
            screenshot_path: Path to uploaded screenshot
            trace_id: Correlation trace ID
            session_id: Browser session ID
            user_id: Logged-in user ID (if applicable)
            ecosystem_id: Ecosystem context (if applicable)

        Returns:
            Created BugReport instance
        """
        # Generate unique reference code with collision check
        reference_code = generate_reference_code()
        attempts = 0
        while attempts < 10:
            existing = self.db.query(BugReport).filter(
                BugReport.reference_code == reference_code
            ).first()
            if not existing:
                break
            reference_code = generate_reference_code()
            attempts += 1

        report = BugReport(
            reference_code=reference_code,
            what_happened=what_happened,
            expected_behavior=expected_behavior,
            contact_email=contact_email,
            url=url,
            browser_info=browser_info or {},
            console_errors=console_errors or [],
            api_errors=api_errors or [],
            screenshot_path=screenshot_path,
            trace_id=trace_id,
            session_id=session_id,
            user_id=user_id,
            ecosystem_id=ecosystem_id or self.ecosystem_id,
            status="new",
            priority=3,  # Default medium priority
            sync_status="pending",
        )

        self.db.add(report)
        self.db.commit()
        self.db.refresh(report)

        logger.info(f"Created bug report {reference_code} (id={report.id})")
        return report

    def update_with_triage(
        self,
        bug_report_id: int,
        category: Optional[str] = None,
        severity: Optional[str] = None,
        affected_component: Optional[str] = None,
        agent_summary: Optional[str] = None,
        agent_action_items: Optional[List[str]] = None,
        processed_by_agent_id: Optional[int] = None,
    ) -> Optional[BugReport]:
        """
        Update a bug report with agent triage results.

        Args:
            bug_report_id: The bug report ID to update
            category: Issue category (ui, api, performance, security, data)
            severity: Issue severity (critical, high, medium, low)
            affected_component: Component affected by the issue
            agent_summary: Agent's summary of the issue
            agent_action_items: List of suggested action items
            processed_by_agent_id: Agent that processed this report

        Returns:
            Updated BugReport or None if not found
        """
        report = self.db.query(BugReport).filter(BugReport.id == bug_report_id).first()
        if not report:
            logger.warning(f"Bug report {bug_report_id} not found for triage update")
            return None

        if category:
            report.category = category
        if severity:
            report.severity = severity
            # Auto-adjust priority based on severity
            severity_priority_map = {
                "critical": 1,
                "high": 2,
                "medium": 3,
                "low": 4,
            }
            report.priority = severity_priority_map.get(severity, 3)
        if affected_component:
            report.affected_component = affected_component
        if agent_summary:
            report.agent_summary = agent_summary
        if agent_action_items:
            report.agent_action_items = agent_action_items
        if processed_by_agent_id:
            report.processed_by_agent_id = processed_by_agent_id

        report.processed_at = datetime.now(timezone.utc)
        report.status = "triaged"
        if report.sync_status not in ("synced",):
            report.sync_status = "pending"

        self.db.commit()
        self.db.refresh(report)

        logger.info(
            f"Bug report {report.reference_code} triaged: "
            f"category={category}, severity={severity}"
        )
        return report

    def get_by_reference(self, reference_code: str) -> Optional[BugReport]:
        """
        Look up a bug report by its reference code.

        Args:
            reference_code: The user-facing reference code (e.g., BR-4F2X)

        Returns:
            BugReport if found, None otherwise
        """
        return self.db.query(BugReport).filter(
            BugReport.reference_code == reference_code
        ).first()

    def get_by_id(self, bug_report_id: int) -> Optional[BugReport]:
        """
        Look up a bug report by its ID.

        Args:
            bug_report_id: The database ID

        Returns:
            BugReport if found, None otherwise
        """
        return self.db.query(BugReport).filter(
            BugReport.id == bug_report_id
        ).first()

    def list_reports(
        self,
        status: Optional[str] = None,
        severity: Optional[str] = None,
        category: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> List[BugReport]:
        """
        List bug reports with optional filters.

        Args:
            status: Filter by status (new, triaged, in_progress, resolved, closed)
            severity: Filter by severity (critical, high, medium, low)
            category: Filter by category (ui, api, performance, security, data)
            ecosystem_id: Filter by ecosystem
            limit: Maximum results to return
            offset: Pagination offset

        Returns:
            List of matching BugReport instances
        """
        query = self.db.query(BugReport)

        if status:
            query = query.filter(BugReport.status == status)
        if severity:
            query = query.filter(BugReport.severity == severity)
        if category:
            query = query.filter(BugReport.category == category)
        if ecosystem_id:
            query = query.filter(BugReport.ecosystem_id == ecosystem_id)

        query = query.order_by(
            BugReport.priority.asc(),
            desc(BugReport.created_at)
        )

        return query.offset(offset).limit(limit).all()

    def update_status(
        self,
        bug_report_id: int,
        status: str,
        resolution_notes: Optional[str] = None,
        resolved_by_user_id: Optional[int] = None,
    ) -> Optional[BugReport]:
        """
        Update the status of a bug report.

        Args:
            bug_report_id: The bug report ID
            status: New status
            resolution_notes: Notes about the resolution (for resolved/closed)
            resolved_by_user_id: User who resolved the issue

        Returns:
            Updated BugReport or None if not found
        """
        report = self.db.query(BugReport).filter(BugReport.id == bug_report_id).first()
        if not report:
            return None

        report.status = status
        if resolution_notes:
            report.resolution_notes = resolution_notes
        if resolved_by_user_id:
            report.resolved_by_user_id = resolved_by_user_id
        if status in ("resolved", "closed"):
            report.resolved_at = datetime.now(timezone.utc)

        self.db.commit()
        self.db.refresh(report)

        logger.info(f"Bug report {report.reference_code} status updated to {status}")
        return report

    def find_similar(
        self,
        *,
        query: str,
        ecosystem_id: Optional[int] = None,
        affected_component: Optional[str] = None,
        since_days: int = 90,
        limit: int = 5,
        exclude_bug_report_id: Optional[int] = None,
    ) -> List[BugReportSimilarityHit]:
        """
        Find bug reports similar to a free-text query.

        Uses Postgres full-text search over ``what_happened + agent_summary``
        with ``plainto_tsquery('english', :q)``. Falls back to ILIKE match
        when the query has no indexable tokens (very short or punctuation).

        Args:
            query: Free-text description (usually the user's own wording).
            ecosystem_id: Scope to one ecosystem. If None and the service
                was constructed with an ecosystem_id, use that; otherwise
                search across all ecosystems (superuser/admin context only).
            affected_component: Optional narrow filter.
            since_days: Only consider reports created within this window.
            limit: Max results.
            exclude_bug_report_id: Usually the current draft report so it
                does not match itself.

        Returns:
            Ranked list of BugReportSimilarityHit (highest score first).
        """
        q = (query or "").strip()
        if not q:
            return []

        effective_ecosystem = ecosystem_id if ecosystem_id is not None else self.ecosystem_id
        cutoff = datetime.now(timezone.utc) - timedelta(days=max(1, since_days))

        base = self.db.query(BugReport).filter(BugReport.created_at >= cutoff)
        if effective_ecosystem is not None:
            base = base.filter(BugReport.ecosystem_id == effective_ecosystem)
        if affected_component:
            base = base.filter(BugReport.affected_component == affected_component)
        if exclude_bug_report_id:
            base = base.filter(BugReport.id != exclude_bug_report_id)

        # Try FTS ranking first. ts_rank_cd returns a float; we expose a
        # simple normalized score by clamping at 1.0.
        try:
            fts_rank = func.ts_rank_cd(
                func.to_tsvector(
                    'english',
                    func.coalesce(BugReport.what_happened, '')
                    + text("' '")
                    + func.coalesce(BugReport.agent_summary, ''),
                ),
                func.plainto_tsquery('english', q),
            )
            rows = (
                base.add_columns(fts_rank.label("score"))
                .filter(fts_rank > 0)
                .order_by(desc(fts_rank))
                .limit(limit)
                .all()
            )
        except Exception as e:  # pragma: no cover - defensive
            logger.warning("BugReport FTS failed, falling back to ILIKE: %s", e)
            rows = []

        # ILIKE fallback when FTS finds nothing (e.g. acronym-only queries).
        if not rows:
            like_term = f"%{q}%"
            ilike_matches = (
                base.filter(
                    or_(
                        BugReport.what_happened.ilike(like_term),
                        BugReport.agent_summary.ilike(like_term),
                    )
                )
                .order_by(desc(BugReport.created_at))
                .limit(limit)
                .all()
            )
            rows = [(r, 0.1) for r in ilike_matches]

        hits: List[BugReportSimilarityHit] = []
        for row in rows:
            report = row[0]
            score_val = row[1]
            try:
                score = float(score_val)
            except Exception:
                score = 0.0
            snippet = (report.what_happened or "")[:280]
            hits.append(
                BugReportSimilarityHit(
                    bug_report_id=report.id,
                    reference_code=report.reference_code,
                    what_happened_snippet=snippet,
                    agent_summary=report.agent_summary,
                    status=report.status,
                    severity=report.severity,
                    affected_component=report.affected_component,
                    created_at=report.created_at.isoformat() if report.created_at else None,
                    score=min(score, 1.0),
                )
            )
        return hits

    def get_statistics(self, ecosystem_id: Optional[int] = None) -> Dict[str, Any]:
        """
        Get bug report statistics.

        Args:
            ecosystem_id: Optional ecosystem filter

        Returns:
            Dictionary with statistics
        """
        query = self.db.query(BugReport)
        if ecosystem_id:
            query = query.filter(BugReport.ecosystem_id == ecosystem_id)

        total = query.count()

        # Count by status
        status_counts = {}
        for status in ["new", "triaged", "in_progress", "resolved", "closed"]:
            count = query.filter(BugReport.status == status).count()
            status_counts[status] = count

        # Count by severity (only processed reports)
        severity_counts = {}
        for severity in ["critical", "high", "medium", "low"]:
            count = query.filter(BugReport.severity == severity).count()
            severity_counts[severity] = count

        # Count by category
        category_counts = {}
        for category in ["ui", "api", "performance", "security", "data"]:
            count = query.filter(BugReport.category == category).count()
            category_counts[category] = count

        return {
            "total": total,
            "by_status": status_counts,
            "by_severity": severity_counts,
            "by_category": category_counts,
            "pending_triage": status_counts.get("new", 0),
        }
