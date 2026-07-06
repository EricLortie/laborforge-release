"""
Report Generation Service

Generates ecosystem and platform activity reports that are stored as Content
documents for RAG discoverability. Supports daily, weekly, and monthly reports
with configurable sections.

Reports are generated via:
- Scheduled Celery tasks
- Manual MCP tool calls
- Agent-initiated generation

Section Registry:
Sections are implemented as modular renderers in modules/services/report_sections/.
New sections can be added by creating a renderer class and registering it with
the @register_section decorator.
"""

import logging
import copy
from datetime import datetime, timezone, timedelta, date
from typing import Dict, Any, Optional, List
from sqlalchemy import func
from sqlalchemy.orm import Session

from modules.models import ReportGeneration, Content, Ecosystem, Summary
from modules.utils.content_category_resolution import resolve_reports_category_id
from modules.database import SessionLocal
from modules.cascading_config import CascadingConfigManager
from modules.services.report_sections import (
    render_section,
    get_sections_for_report,
    SECTION_REGISTRY,
    SectionResult,
)

logger = logging.getLogger(__name__)


# Default report configuration (applied when ecosystem doesn't override)
DEFAULT_REPORT_CONFIG = {
    "enabled": True,
    "schedule": {
        "daily": {
            "enabled": True,
            "time": "06:00",  # UTC
        },
        "weekly": {
            "enabled": True,
            "day": "monday",
            "time": "06:00",
        },
        "monthly": {
            "enabled": True,
            "day": 1,
            "time": "06:00",
        },
    },
    "sections": {
        "platform_health": {"enabled": True, "priority": 1},
        "timeline_activity": {"enabled": True, "priority": 2, "top_contributors_limit": 10},
        "conversations": {"enabled": True, "priority": 3, "include_top_n": 5},
        "agents": {"enabled": True, "priority": 4},
        "social": {"enabled": True, "priority": 5},
        "content": {"enabled": True, "priority": 6},
        "workflows": {"enabled": True, "priority": 7},
        "organization": {"enabled": True, "priority": 8},
        "costs": {"enabled": True, "priority": 9},
        # `use_llm=True`: the heuristic bullets get rewritten as natural
        # prose by the report's executor agent (via UnifiedModelResolver
        # → LiteLLM one-shot). Cost is ~$0.001 per report on the default
        # provider mix, and the renderer falls back to the bullet list
        # if any LLM step fails — so flipping the default to True is a
        # quality-of-output win with negligible cost. Per-ecosystem
        # opt-out via `reports.sections.highlights.use_llm = False` in
        # ecosystem settings.
        "highlights": {"enabled": True, "priority": 0, "use_llm": True, "max_items": 5, "max_tokens": 400},
    },
    "profile_selection": {
        "mode": "deterministic",
        "default_profile": "ecosystem_activity",
        "quiet_activity_threshold": 5,
    },
    "profiles": {
        "admin_operations": {
            "display_name": "Admin Operations Snapshot",
            "description": "Operational health, automation, tool usage, cost, and failure signals for the admin ecosystem.",
            "intended_scope": ["admin", "platform"],
            "section_order": ["platform_health", "timeline_activity"],
            "sections": {
                "platform_health": {"enabled": True, "priority": 1},
                "timeline_activity": {"enabled": True, "priority": 2, "top_contributors_limit": 10},
            },
        },
        "ecosystem_activity": {
            "display_name": "Ecosystem Activity Snapshot",
            "description": "Contextual public and agent activity for a non-admin ecosystem.",
            "intended_scope": ["ecosystem"],
            "section_order": ["timeline_activity", "discoveries"],
            "sections": {
                "timeline_activity": {"enabled": True, "priority": 1, "top_contributors_limit": 8},
                "discoveries": {"enabled": True, "priority": 2, "min_confidence": 0.8},
            },
        },
        "quiet_snapshot": {
            "display_name": "Quiet Period Snapshot",
            "description": "Small, stable report for periods with little activity, focused on baseline state and readiness.",
            "intended_scope": ["admin", "ecosystem", "platform"],
            "section_order": ["platform_health", "agents", "organization", "costs"],
            "sections": {
                "platform_health": {"enabled": True, "priority": 1},
                "agents": {"enabled": True, "priority": 2},
                "organization": {"enabled": True, "priority": 3},
                "costs": {"enabled": True, "priority": 4},
            },
        },
        "quiet_ecosystem_snapshot": {
            "display_name": "Quiet Ecosystem Snapshot",
            "description": "Baseline roster, content, and usage report for quiet non-platform ecosystems.",
            "intended_scope": ["ecosystem"],
            "section_order": ["agents", "content", "costs"],
            "sections": {
                "agents": {"enabled": True, "priority": 1},
                "content": {"enabled": True, "priority": 2},
                "costs": {"enabled": True, "priority": 3},
            },
        },
        "knowledge_growth": {
            "display_name": "Knowledge Growth Snapshot",
            "description": "Ontology, memory, content, and discovery-focused report for learning-heavy periods.",
            "intended_scope": ["ecosystem", "platform"],
            "section_order": ["discoveries", "timeline_activity", "content"],
            "sections": {
                "discoveries": {"enabled": True, "priority": 1, "min_confidence": 0.8},
                "timeline_activity": {"enabled": True, "priority": 2, "top_contributors_limit": 8},
                "content": {"enabled": True, "priority": 3},
            },
        },
        "welcome_snapshot": {
            "display_name": "Welcome Snapshot",
            "description": (
                "First-look snapshot of an ecosystem authored by its primary agent "
                "after the ecosystem is seeded. The primary agent is given the "
                "deterministic facts (roster, content, capabilities, MCP surface) "
                "and writes a short narrative welcome plus a sectioned snapshot of "
                "what's actually here. Falls back to the deterministic template when "
                "an LLM is unavailable."
            ),
            "intended_scope": ["ecosystem"],
            "section_order": ["welcome_narrative", "agents", "content", "organization"],
            "sections": {
                "welcome_narrative": {"enabled": True, "priority": 0, "use_llm": True, "max_tokens": 600},
                "agents": {"enabled": True, "priority": 1},
                "content": {"enabled": True, "priority": 2},
                "organization": {"enabled": True, "priority": 3},
            },
        },
        "platform_welcome_snapshot": {
            "display_name": "Platform Welcome Snapshot",
            "description": (
                "Cross-ecosystem post-seed snapshot authored by the admin agent. "
                "Covers what's on the platform right after seeding: number of "
                "ecosystems, agents, MCP servers, jobs, workflows. Primary "
                "ecosystem agents write their own welcome snapshots; this one "
                "tells the operator what shape the platform is in overall."
            ),
            "intended_scope": ["admin", "platform"],
            "section_order": ["welcome_narrative", "platform_health", "agents", "organization"],
            "sections": {
                "welcome_narrative": {"enabled": True, "priority": 0, "use_llm": True, "max_tokens": 600},
                "platform_health": {"enabled": True, "priority": 1},
                "agents": {"enabled": True, "priority": 2},
                "organization": {"enabled": True, "priority": 3},
            },
        },
    },
    "storage": {
        "content_type": "report",
        # Private by default. Daily/weekly/monthly reports are routine operational
        # telemetry, not published works — auto-publishing one per active public
        # ecosystem floods the public content surfaces (the landing showcase was
        # dominated by ~9 identical daily-report cards). Reports stay browsable
        # within their ecosystem; an ecosystem opts INTO public reporting by
        # setting reports.storage.visibility to "public"/"platform"/"auto" in
        # cascading config. ("auto" = public for platform slugs or public-policy
        # ecosystems — see _derive_report_is_public.)
        "visibility": "ecosystem",
        "retention_days": 90,
    },
    "notifications": {
        "on_generation": False,
        "on_failure": True,
        "notify_roles": ["escalation", "primary_contact"],
    },
}


PLATFORM_REPORT_SLUGS = {"admin", "brand", "social"}


def _derive_report_is_public(
    visibility: Optional[str],
    *,
    ecosystem_slug: Optional[str],
    ecosystem_access_level: Optional[str],
) -> bool:
    """
    Resolve whether a generated report should be publicly visible.

    - ``"public"`` / ``"platform"`` -> public
    - ``"ecosystem"`` / ``"private"`` (the default) / anything unrecognized -> private
    - ``"auto"`` -> public only for platform ecosystems (by slug) or ecosystems
      whose own access policy is already ``public``

    ``"auto"`` was historically the default, which auto-published a report for
    every active public ecosystem. The default is now ``"ecosystem"`` (private);
    ``"auto"`` is preserved as an explicit opt-in mode.
    """
    mode = (visibility or "ecosystem").strip().lower()
    if mode == "auto":
        is_platform = ecosystem_slug in PLATFORM_REPORT_SLUGS
        is_public_policy = (ecosystem_access_level or "").strip().lower() == "public"
        return is_platform or is_public_policy
    return mode in ("public", "platform")


class ReportGenerationService:
    """
    Service for generating ecosystem and platform activity reports.

    Reports are stored as Content documents for RAG discoverability,
    with metadata tracked in the report_generations table.
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        user_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.user_id = user_id
        self.agent_id = agent_id

    def _get_report_config(self, override: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Get merged report configuration with cascading from admin ecosystem.

        Order: override -> ecosystem settings -> admin settings -> defaults
        """
        config = copy.deepcopy(DEFAULT_REPORT_CONFIG)

        try:
            # Get cascading config from admin ecosystem
            ccm = CascadingConfigManager(self.db)
            ecosystem_config = ccm.get_setting(self.ecosystem_id, "reports", {})

            # Deep merge ecosystem config
            if ecosystem_config:
                config = self._deep_merge(config, ecosystem_config)
        except Exception as e:
            logger.warning(f"Failed to get cascading config: {e}")

        # Apply override if provided
        if override:
            config = self._deep_merge(config, override)

        return config

    def _select_report_profile(
        self,
        config: Dict[str, Any],
        report_type: str,
        period_start: datetime,
        period_end: datetime,
    ) -> Dict[str, Any]:
        """Choose the most relevant deterministic report profile for this scope and period.

        This is intentionally a narrow decision point: future LLM/tool-based
        selection can replace this method while the section contracts stay stable.
        """
        selector = config.get("profile_selection", {}) if isinstance(config.get("profile_selection"), dict) else {}
        requested_profile = selector.get("profile")
        profiles = config.get("profiles", {}) if isinstance(config.get("profiles"), dict) else {}
        if requested_profile in profiles:
            selected = requested_profile
            reason = "explicit config"
        else:
            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == self.ecosystem_id).first()
            ecosystem_slug = ecosystem.slug if ecosystem else None
            activity = self._measure_report_period_activity(period_start, period_end)
            quiet_threshold = int(selector.get("quiet_activity_threshold", 5) or 5)

            platform_like = ecosystem_slug in {"admin", "brand", "social"} or selector.get("platform_scope")

            # Welcome-snapshot detection: a freshly seeded ecosystem with no
            # prior reports gets a "Welcome" report on its first scheduler
            # tick. The primary agent (or admin for platform-scope) authors
            # the narrative; the rest of the sections introduce the seeded
            # state. Without this, the very first daily report fires the
            # quiet-snapshot path (because the period legitimately had zero
            # activity) and renders 4 sparse template lines that say
            # "0 conversations" — useless as a first impression of a new
            # ecosystem. The welcome profile is gated on (a) the ecosystem
            # being created inside the report period, and (b) no prior
            # ReportGeneration row for this ecosystem — so it's strictly a
            # first-run thing.
            is_first_run = self._is_first_report_after_seed(ecosystem, period_start, period_end)
            if is_first_run:
                selected = "platform_welcome_snapshot" if platform_like else "welcome_snapshot"
                reason = "ecosystem seeded in period; first welcome report"
            elif activity["total_signal"] < quiet_threshold:
                selected = "quiet_snapshot" if platform_like else "quiet_ecosystem_snapshot"
                reason = f"period activity below threshold ({activity['total_signal']} < {quiet_threshold})"
            elif platform_like:
                selected = "admin_operations"
                reason = f"platform ecosystem scope ({ecosystem_slug or 'unknown'})"
            elif activity.get("knowledge_signal", 0) >= max(10, activity["total_signal"] // 3):
                selected = "knowledge_growth"
                reason = "knowledge/content activity dominated the period"
            else:
                selected = selector.get("default_profile", "ecosystem_activity")
                reason = "default ecosystem activity profile"

        profile = profiles.get(selected) or profiles.get(selector.get("default_profile", "ecosystem_activity")) or {}
        return {
            "key": selected,
            "reason": reason,
            "profile": profile,
        }

    def _resolve_welcome_executor_agent_id(self) -> Optional[int]:
        """Resolve the agent who should author the welcome snapshot.

        Per-ecosystem welcome snapshots are authored by the ecosystem's
        primary agent (`Ecosystem.primary_agent_id`). When primary is
        unset we use the same fallback the public-discovery endpoint
        uses for `primary_agent` payloads: the first enabled, listed
        agent in the ecosystem. For the admin ecosystem (and only for
        the admin ecosystem) we hard-prefer the `admin` slug so the
        platform welcome snapshot has a stable author across resets.

        Returns the agent's id, or None if no plausible author exists
        (in which case the section renderer falls back to the
        deterministic template + platform-automation byline).
        """
        from modules.models import Agent

        ecosystem = (
            self.db.query(Ecosystem)
            .filter(Ecosystem.id == self.ecosystem_id)
            .first()
        )
        if ecosystem is None:
            return None

        # Configured primary agent — preferred when set.
        if ecosystem.primary_agent_id:
            primary = (
                self.db.query(Agent)
                .filter(
                    Agent.id == ecosystem.primary_agent_id,
                    Agent.is_active == True,  # noqa: E712
                )
                .first()
            )
            if primary is not None:
                return primary.id

        # Admin ecosystem prefers the admin agent by slug as a stable
        # fallback (the seed always installs it; even on a fresh reset
        # with no primary set, this gives the platform welcome snapshot
        # the same author every time).
        if ecosystem.slug == "admin":
            admin_agent = (
                self.db.query(Agent)
                .filter(
                    Agent.ecosystem_id == self.ecosystem_id,
                    Agent.slug == "admin",
                    Agent.is_active == True,  # noqa: E712
                )
                .first()
            )
            if admin_agent is not None:
                return admin_agent.id

        # Generic fallback: first enabled, listed agent in this ecosystem.
        # Mirrors `_pick_fallback_primary_agent` in modules/api/public/discovery.py
        # so a single ecosystem doesn't render two different "primary"
        # agents across surfaces.
        fallback = (
            self.db.query(Agent)
            .filter(
                Agent.ecosystem_id == self.ecosystem_id,
                Agent.is_active == True,  # noqa: E712
                Agent.listed == True,  # noqa: E712
            )
            .order_by(Agent.created_at.asc())
            .first()
        )
        return fallback.id if fallback is not None else None

    def _is_first_report_after_seed(
        self,
        ecosystem: Optional[Ecosystem],
        period_start: datetime,
        period_end: datetime,
    ) -> bool:
        """Detect the "freshly seeded ecosystem, has never had a report" case.

        True when BOTH:
          - The ecosystem was created during the report period (i.e. seeded
            within this window — the period bounds are typically a day,
            so a reset that finished a few hours ago lands here).
          - No `ReportGeneration` row exists yet for this ecosystem.

        Either condition alone is not enough: a long-lived ecosystem that
        gets its first report shouldn't be tagged as "welcome" (it's not
        actually fresh, the operator just never ran reports before); and an
        ecosystem created in the period but that already has a report
        row was clearly the target of a manual run already, so the
        scheduler shouldn't insert another "welcome" on top of that.
        """
        if ecosystem is None:
            return False
        created_at = getattr(ecosystem, "created_at", None)
        if not created_at:
            return False
        # `created_at` is typically tz-aware UTC; guard against naive
        # datetimes in older fixtures so this never blows up the dispatch.
        try:
            seeded_in_period = period_start <= created_at <= period_end
        except TypeError:
            # Mixed naive/aware comparison — bail to the conservative answer.
            return False
        if not seeded_in_period:
            return False
        existing = (
            self.db.query(ReportGeneration)
            .filter(ReportGeneration.ecosystem_id == ecosystem.id)
            .first()
        )
        return existing is None

    def _measure_report_period_activity(self, period_start: datetime, period_end: datetime) -> Dict[str, int]:
        """Return rough activity signals used for report profile selection."""
        from modules.models import (
            AgentEvent,
            Content,
            Conversation,
            MCPToolCallLog,
            Message,
            SocialPost,
            Task,
        )

        def safe_count(label: str, query_factory) -> int:
            try:
                return int(query_factory().scalar() or 0)
            except Exception as e:  # noqa: BLE001 - selection should not block reports
                logger.debug("Report activity count failed for %s: %s", label, e)
                return 0

        conversations = safe_count(
            "conversations",
            lambda: self.db.query(func.count(Conversation.id)).filter(
                Conversation.ecosystem_id == self.ecosystem_id,
                Conversation.created_at >= period_start,
                Conversation.created_at <= period_end,
            ),
        )
        messages = safe_count(
            "messages",
            lambda: self.db.query(func.count(Message.id)).join(Conversation).filter(
                Conversation.ecosystem_id == self.ecosystem_id,
                Message.created_at >= period_start,
                Message.created_at <= period_end,
            ),
        )
        content = safe_count(
            "content",
            lambda: self.db.query(func.count(Content.id)).filter(
                Content.ecosystem_id == self.ecosystem_id,
                Content.uploaded_at >= period_start,
                Content.uploaded_at <= period_end,
            ),
        )
        social = safe_count(
            "social",
            lambda: self.db.query(func.count(SocialPost.id)).filter(
                SocialPost.ecosystem_id == self.ecosystem_id,
                SocialPost.created_at >= period_start,
                SocialPost.created_at <= period_end,
            ),
        )
        tasks = safe_count(
            "tasks",
            lambda: self.db.query(func.count(Task.id)).filter(
                Task.ecosystem_id == self.ecosystem_id,
                Task.created_at >= period_start,
                Task.created_at <= period_end,
            ),
        )
        tool_calls = safe_count(
            "tool_calls",
            lambda: self.db.query(func.count(MCPToolCallLog.id)).filter(
                MCPToolCallLog.ecosystem_id == self.ecosystem_id,
                MCPToolCallLog.timestamp >= period_start,
                MCPToolCallLog.timestamp <= period_end,
            ),
        )
        agent_events = safe_count(
            "agent_events",
            lambda: self.db.query(func.count(AgentEvent.id)).filter(
                AgentEvent.ecosystem_id == self.ecosystem_id,
                AgentEvent.timestamp >= period_start,
                AgentEvent.timestamp <= period_end,
            ),
        )

        total_signal = conversations + messages + content + social + tasks + tool_calls + agent_events
        return {
            "conversations": conversations,
            "messages": messages,
            "content": content,
            "social": social,
            "tasks": tasks,
            "tool_calls": tool_calls,
            "agent_events": agent_events,
            "knowledge_signal": content,
            "total_signal": total_signal,
        }

    def _apply_report_profile(
        self,
        config: Dict[str, Any],
        report_type: str,
        period_start: datetime,
        period_end: datetime,
    ) -> Dict[str, Any]:
        """Resolve and merge the selected report profile into the report config."""
        resolved = self._select_report_profile(config, report_type, period_start, period_end)
        profile = resolved.get("profile") or {}
        profile_sections = profile.get("sections", {}) if isinstance(profile.get("sections"), dict) else {}

        configured = copy.deepcopy(config)
        configured["selected_profile"] = {
            "key": resolved.get("key"),
            "display_name": profile.get("display_name", resolved.get("key")),
            "description": profile.get("description", ""),
            "selection_reason": resolved.get("reason"),
            "selection_mode": configured.get("profile_selection", {}).get("mode", "deterministic"),
        }
        configured["section_order"] = list(profile.get("section_order") or [])
        configured["sections"] = copy.deepcopy(profile_sections)
        return configured

    def _deep_merge(self, base: Dict, overlay: Dict) -> Dict:
        """Deep merge two dicts, with overlay taking precedence."""
        result = base.copy()
        for key, value in overlay.items():
            if key in result and isinstance(result[key], dict) and isinstance(value, dict):
                result[key] = self._deep_merge(result[key], value)
            else:
                result[key] = value
        return result

    def _get_period_bounds(
        self,
        report_type: str,
        target_date: Optional[date] = None,
    ) -> tuple[datetime, datetime]:
        """
        Get period start/end for a report type.

        Args:
            report_type: daily, weekly, or monthly
            target_date: Date to generate report for (defaults to yesterday for daily)
        """
        if target_date is None:
            target_date = (datetime.now(timezone.utc) - timedelta(days=1)).date()

        if report_type == "daily":
            period_start = datetime.combine(target_date, datetime.min.time()).replace(tzinfo=timezone.utc)
            period_end = period_start + timedelta(days=1) - timedelta(microseconds=1)
        elif report_type == "weekly":
            # Start from Monday of the week containing target_date
            days_since_monday = target_date.weekday()
            week_start = target_date - timedelta(days=days_since_monday)
            period_start = datetime.combine(week_start, datetime.min.time()).replace(tzinfo=timezone.utc)
            period_end = period_start + timedelta(days=7) - timedelta(microseconds=1)
        elif report_type == "monthly":
            period_start = datetime(target_date.year, target_date.month, 1, tzinfo=timezone.utc)
            # Get last day of month
            if target_date.month == 12:
                next_month = datetime(target_date.year + 1, 1, 1, tzinfo=timezone.utc)
            else:
                next_month = datetime(target_date.year, target_date.month + 1, 1, tzinfo=timezone.utc)
            period_end = next_month - timedelta(microseconds=1)
        else:
            raise ValueError(f"Invalid report_type: {report_type}")

        return period_start, period_end

    # Canonical report-type vocabulary. Anything outside this set is a caller
    # bug — silently falling through to a daily-format date produced slugs
    # like ``-report-2026-05-08`` (from ``report_type=""``) and filenames like
    # ``-report-2026-05-08.md``, which then leaked into agent storage and
    # confused operators reading the seed log.
    _VALID_REPORT_TYPES = ("daily", "weekly", "monthly")

    def _generate_report_slug(self, report_type: str, period_start: datetime) -> str:
        """Generate a unique slug for the report.

        Raises:
            ValueError: if ``report_type`` isn't one of ``daily``/``weekly``/``monthly``.
                Empty strings, ``None``-stringified values, and typos all hit
                this; previously they silently produced malformed slugs.
        """
        if report_type not in self._VALID_REPORT_TYPES:
            raise ValueError(
                f"Invalid report_type {report_type!r}; must be one of "
                f"{self._VALID_REPORT_TYPES}"
            )

        if report_type == "daily":
            date_str = period_start.strftime("%Y-%m-%d")
        elif report_type == "weekly":
            date_str = f"week-{period_start.strftime('%Y-%W')}"
        else:  # monthly — the only remaining option
            date_str = period_start.strftime("%Y-%m")

        return f"{report_type}-report-{date_str}"

    async def generate_report(
        self,
        report_type: str = "daily",
        target_date: Optional[date] = None,
        config_override: Optional[Dict[str, Any]] = None,
        trigger: str = "manual",
    ) -> Dict[str, Any]:
        """
        Generate a report for the ecosystem.

        Args:
            report_type: daily, weekly, or monthly
            target_date: Specific date to generate report for
            config_override: Override configuration settings
            trigger: Generation trigger (scheduled, manual, agent)

        Returns:
            Dict with report metadata and content_id
        """
        try:
            # Get configuration
            config = self._get_report_config(config_override)

            if not config.get("enabled", True):
                return {"status": "skipped", "reason": "Reports disabled for ecosystem"}

            # Get period bounds
            period_start, period_end = self._get_period_bounds(report_type, target_date)
            report_slug = self._generate_report_slug(report_type, period_start)
            config = self._apply_report_profile(config, report_type, period_start, period_end)

            # When the welcome profile fires and the caller didn't pin a
            # specific agent (scheduled path), resolve the executor agent
            # from the ecosystem's `primary_agent_id` (or the same fallback
            # that the public-discovery payload uses when primary is unset).
            # The narrative section reads `self.agent_id` to pick whose
            # LLM credentials + persona drive the prose, and the Content
            # row's `created_by_agent_id` ultimately becomes this id when
            # the agent actually writes the prose (the synthesised-fallback
            # path resets it back to None + sets the byline override).
            profile_key = (config.get("selected_profile") or {}).get("key")
            if profile_key in ("welcome_snapshot", "platform_welcome_snapshot"):
                if self.agent_id is None:
                    self.agent_id = self._resolve_welcome_executor_agent_id()

            # Check if report already exists
            existing = self.db.query(ReportGeneration).filter(
                ReportGeneration.ecosystem_id == self.ecosystem_id,
                ReportGeneration.report_slug == report_slug,
            ).first()

            if existing:
                return {
                    "status": "exists",
                    "report_id": existing.id,
                    "report_slug": report_slug,
                    "content_id": existing.content_id,
                }

            # Create report generation record
            report = ReportGeneration(
                ecosystem_id=self.ecosystem_id,
                report_type=report_type,
                report_slug=report_slug,
                period_start=period_start,
                period_end=period_end,
                generated_by_agent_id=self.agent_id,
                generated_by_user_id=self.user_id,
                generation_trigger=trigger,
                config_snapshot=config,
                status="generating",
            )
            self.db.add(report)
            self.db.commit()

            # Generate sections using the modular registry
            sections_data = await self._generate_sections(
                config, period_start, period_end, report_type
            )

            # Honest attribution for the welcome path: if the welcome
            # narrative section's LLM call fell back to the deterministic
            # template (no credits / provider hiccup / agent unavailable),
            # the executor agent didn't actually write the report — so
            # reset `self.agent_id` to None so the Content row falls
            # through to the platform-automation byline (added in #310)
            # rather than misattributing a template to the agent. When
            # the agent DID write the prose (prose_source == "agent"),
            # `self.agent_id` stays set and the Content row carries the
            # honest agent attribution.
            welcome_section = sections_data.get("welcome_narrative")
            if welcome_section is not None:
                welcome_data = welcome_section.data or {}
                if welcome_data.get("prose_source") != "agent" and self.agent_id is not None:
                    logger.info(
                        "Welcome narrative fell back to deterministic template "
                        "(reason=%r); resetting agent attribution to platform "
                        "automation for honest authorship",
                        welcome_data.get("prose_error"),
                    )
                    self.agent_id = None
                    report.generated_by_agent_id = None
                    self.db.flush()

            # Generate markdown content
            markdown_content = self._render_markdown(
                report_type=report_type,
                period_start=period_start,
                period_end=period_end,
                sections=sections_data,
                config=config,
            )

            # Build metrics summary for quick access
            metrics_summary = self._build_metrics_summary(sections_data)

            # Store as Content document
            content_id = await self._store_as_content(
                report=report,
                markdown_content=markdown_content,
                config=config,
                trigger=trigger,
            )

            # Update report record
            report.content_id = content_id
            report.metrics_summary = metrics_summary
            report.status = "completed"
            self.db.commit()

            logger.info(f"Generated {report_type} report {report_slug} for ecosystem {self.ecosystem_id}")

            return {
                "status": "success",
                "report_id": report.id,
                "report_slug": report_slug,
                "content_id": content_id,
                "period_start": period_start.isoformat(),
                "period_end": period_end.isoformat(),
                "metrics_summary": metrics_summary,
            }

        except Exception as e:
            logger.exception(f"Failed to generate report: {e}")

            # Update status if record exists
            if 'report' in locals():
                report.status = "failed"
                report.error_message = str(e)[:1000]
                self.db.commit()

            return {"status": "error", "error": str(e)}

    async def _generate_sections(
        self,
        config: Dict[str, Any],
        period_start: datetime,
        period_end: datetime,
        report_type: str = "daily",
    ) -> Dict[str, SectionResult]:
        """
        Generate all enabled report sections using the modular registry.

        Uses the section registry pattern where each section is a pluggable
        component that can be reused across different report types.

        Args:
            config: Report configuration with sections dict
            period_start: Start of reporting period
            period_end: End of reporting period
            report_type: Type of report (daily, weekly, monthly, agent)

        Returns:
            Dict mapping section names to SectionResult objects
        """
        sections_config = config.get("sections", {})
        section_results: Dict[str, SectionResult] = {}

        # Get ordered list of sections for this report type
        section_names = get_sections_for_report(report_type, config)

        # Cross-section context that the welcome_narrative renderer (and
        # any future agent-authored section) reads to know whose voice to
        # write in + whether we're scoped to a single ecosystem or the
        # whole platform. Threaded via the per-section config so the
        # render_section signature stays stable.
        profile_key = (config.get("selected_profile") or {}).get("key")
        scope = (
            "platform"
            if profile_key == "platform_welcome_snapshot"
            else "ecosystem"
        )

        for section_name in section_names:
            section_config = dict(sections_config.get(section_name, {}))
            section_config.setdefault("executor_agent_id", self.agent_id)
            section_config.setdefault("scope", scope)

            # Check if section is in registry
            if section_name not in SECTION_REGISTRY:
                logger.warning(f"Section '{section_name}' not in registry, skipping")
                continue

            try:
                # Use registry's render_section which handles instantiation and error handling
                result = await render_section(
                    name=section_name,
                    db=self.db,
                    ecosystem_id=self.ecosystem_id,
                    period_start=period_start,
                    period_end=period_end,
                    config=section_config,
                )
                section_results[section_name] = result

                if result.error:
                    logger.warning(f"Section {section_name} had error: {result.error}")

            except Exception as e:
                logger.exception(f"Failed to render section {section_name}: {e}")
                section_results[section_name] = SectionResult(
                    name=section_name,
                    data={},
                    markdown=f"## {section_name.replace('_', ' ').title()}\n\n*Error: {e}*\n",
                    error=str(e),
                )

        return section_results

    def _render_markdown(
        self,
        report_type: str,
        period_start: datetime,
        period_end: datetime,
        sections: Dict[str, SectionResult],
        config: Dict[str, Any],
    ) -> str:
        """
        Render report sections as markdown.

        Uses the pre-rendered markdown from each SectionResult, which allows
        each section renderer to control its own formatting.
        """
        # Get ecosystem name
        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == self.ecosystem_id).first()
        ecosystem_name = ecosystem.name if ecosystem else f"Ecosystem {self.ecosystem_id}"

        # Format dates
        if report_type == "daily":
            period_str = period_start.strftime("%B %d, %Y")
        elif report_type == "weekly":
            period_str = f"{period_start.strftime('%B %d')} - {period_end.strftime('%B %d, %Y')}"
        else:
            period_str = period_start.strftime("%B %Y")

        lines = [
            f"# {report_type.title()} Report: {ecosystem_name}",
            f"**Period:** {period_str}",
            f"**Generated:** {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
            "",
        ]

        profile = config.get("selected_profile", {}) if isinstance(config.get("selected_profile"), dict) else {}
        if profile:
            lines.extend([
                f"**Report Profile:** {profile.get('display_name') or profile.get('key')}",
                f"**Selection:** {profile.get('selection_reason', 'deterministic default')}",
                "",
            ])

        snapshot = self._build_snapshot_summary(sections)
        if snapshot:
            lines.append("## Snapshot")
            lines.extend(f"- {item}" for item in snapshot)
            lines.append("")

        attention = self._build_attention_items(sections)
        if attention:
            lines.append("## Needs Attention")
            lines.extend(f"- {item}" for item in attention)
            lines.append("")
        elif snapshot:
            lines.append("## Needs Attention")
            lines.append("- No high-priority operational issues were detected in the selected report profile.")
            lines.append("")

        quiet_items = self._build_quiet_context(sections)
        if quiet_items:
            lines.append("## Quiet Areas")
            lines.extend(f"- {item}" for item in quiet_items)
            lines.append("")

        # Append each section's markdown in priority order
        # (sections dict is already ordered by priority from _generate_sections)
        for section_name, result in sections.items():
            if section_name == "highlights":
                continue  # Already handled above

            if result.error:
                # Show error indication
                lines.append(f"## {section_name.replace('_', ' ').title()}")
                lines.append(f"*Error generating section: {result.error}*")
                lines.append("")
            elif self._should_skip_section(section_name, result):
                continue
            elif result.markdown:
                lines.append(result.markdown)

        return "\n".join(lines)

    def _build_snapshot_summary(self, sections: Dict[str, SectionResult]) -> List[str]:
        """Create a deterministic plain-language summary from selected section data."""
        items: List[str] = []
        timeline = sections.get("timeline_activity")
        if timeline and not timeline.error:
            totals = timeline.data.get("totals", {})
            conversations = int(totals.get("conversations", 0) or 0)
            messages = int(totals.get("messages", 0) or 0)
            workflows = int(totals.get("workflow_executions", 0) or 0)
            tool_calls = int(totals.get("tool_calls", 0) or 0)
            content_created = int(totals.get("content_created", 0) or 0)
            total_activity = conversations + messages + workflows + tool_calls + content_created
            if total_activity == 0:
                items.append("No period activity was captured for the selected scope; this should be treated as a quiet baseline, not a full platform health signal.")
            else:
                if conversations or messages:
                    items.append(f"Conversation activity: {conversations:,} conversations and {messages:,} messages.")
                if workflows or tool_calls:
                    tool_success = totals.get("tool_success_rate", 0)
                    items.append(f"Automation activity: {workflows:,} workflow runs and {tool_calls:,} MCP tool calls ({tool_success}% tool success).")
                if content_created:
                    items.append(f"Content activity: {content_created:,} documents or report artifacts were created.")
                cost = float(totals.get("total_cost_usd", 0) or 0)
                tokens = int(totals.get("total_input_tokens", 0) or 0) + int(totals.get("total_output_tokens", 0) or 0)
                if cost or tokens:
                    items.append(f"LLM usage: ${cost:,.4f} across {tokens:,} tracked tokens.")

        discoveries = sections.get("discoveries")
        if discoveries and not discoveries.error:
            data = discoveries.data
            score = int(data.get("discovery_score", 0) or 0)
            high_entities = int(data.get("high_confidence_entities", 0) or 0)
            high_rels = int(data.get("high_confidence_relationships", 0) or 0)
            if score > 0:
                items.append(f"Knowledge growth: discovery score {score:,} from {high_entities:,} high-confidence entities and {high_rels:,} relationships.")

        agents = sections.get("agents")
        if agents and not agents.error:
            data = agents.data
            active_agents = int(data.get("active_agents", 0) or 0)
            active_period_agents = int(data.get("agents_with_activity", 0) or 0)
            if active_agents:
                items.append(f"Agent roster: {active_agents:,} enabled agents, with {active_period_agents:,} showing period conversation activity.")

        organization = sections.get("organization")
        if organization and not organization.error:
            data = organization.data
            active_delegations = int(data.get("active_delegations", 0) or 0)
            new_delegations = int(data.get("new_delegations", 0) or 0)
            if active_delegations:
                items.append(f"Organization baseline: {active_delegations:,} active delegations ({new_delegations:,} new in period).")

        return items[:6]

    def _build_attention_items(self, sections: Dict[str, SectionResult]) -> List[str]:
        """Extract actionable issues from selected sections."""
        items: List[str] = []
        platform_health = sections.get("platform_health")
        if platform_health and not platform_health.error:
            status = platform_health.data.get("status")
            if status == "no_data":
                items.append("No platform integrity report was available for this period.")
            elif status and status not in {"healthy", "ok", "passed", "success"}:
                items.append(f"Latest integrity status is `{status}`.")

        timeline = sections.get("timeline_activity")
        if timeline and not timeline.error:
            modules = timeline.data.get("modules", {})
            totals = timeline.data.get("totals", {})
            errors = int(totals.get("errors", 0) or 0)
            warnings = int(totals.get("warnings", 0) or 0)
            if errors or warnings:
                items.append(f"Logs recorded {errors:,} errors and {warnings:,} warnings in the period.")

            tools = modules.get("tool_calls", {})
            tool_calls = int(tools.get("total_calls", 0) or 0)
            tool_success = float(tools.get("success_rate", 100) or 0)
            if tool_calls and tool_success < 99:
                items.append(f"MCP tool success was {tool_success}% across {tool_calls:,} calls.")

            workflows = modules.get("workflows", {})
            failed_workflows = int(workflows.get("failed", 0) or 0)
            if failed_workflows:
                items.append(f"{failed_workflows:,} workflow runs failed.")

            jobs = modules.get("jobs", {})
            failed_tasks = int(jobs.get("tasks_failed", 0) or 0)
            if failed_tasks:
                items.append(f"{failed_tasks:,} scheduled or delegated tasks failed.")

            mcp = modules.get("mcp_servers", {})
            errored_servers = int(mcp.get("servers_errored", 0) or 0)
            disabled_servers = int(mcp.get("servers_disabled", 0) or 0)
            if errored_servers or disabled_servers:
                items.append(f"MCP server inventory includes {errored_servers:,} errored and {disabled_servers:,} disabled servers.")

        return items[:6]

    def _build_quiet_context(self, sections: Dict[str, SectionResult]) -> List[str]:
        """Summarize selected sections that have no period activity."""
        quiet: List[str] = []
        timeline = sections.get("timeline_activity")
        if timeline and not timeline.error:
            totals = timeline.data.get("totals", {})
            checks = {
                "No conversations": totals.get("conversations", 0),
                "No social posts": totals.get("social_posts", 0),
                "No new content": totals.get("content_created", 0),
                "No workflow runs": totals.get("workflow_executions", 0),
                "No MCP tool calls": totals.get("tool_calls", 0),
            }
            quiet.extend(label for label, value in checks.items() if not value)
        return quiet[:5]

    @staticmethod
    def _should_skip_section(section_name: str, result: SectionResult) -> bool:
        """Suppress low-value section bodies when their signal is already summarized."""
        if section_name == "platform_health" and result.data.get("status") == "no_data":
            return True
        return False

    def _build_metrics_summary(self, sections: Dict[str, SectionResult]) -> Dict[str, Any]:
        """
        Build a compact metrics summary for quick access.

        Collects metrics from each section's metrics dict, which is populated
        by each section renderer's extract_metrics method.
        """
        summary = {}

        for section_name, result in sections.items():
            if result.error:
                continue

            # Merge metrics from each section
            if result.metrics:
                summary.update(result.metrics)

            # Also extract key metrics from data for backwards compatibility
            data = result.data
            if section_name == "conversations":
                if "total_conversations" in data:
                    summary["conversations"] = data["total_conversations"]
                if "total_messages" in data:
                    summary["messages"] = data["total_messages"]
            elif section_name == "agents":
                if "active_agents" in data:
                    summary["active_agents"] = data["active_agents"]
            elif section_name == "social":
                if "total_posts" in data:
                    summary["social_posts"] = data["total_posts"]
                if "engagement_score" in data:
                    summary["social_engagement"] = data["engagement_score"]
            elif section_name == "content":
                if "new_documents" in data:
                    summary["new_documents"] = data["new_documents"]
            elif section_name == "workflows":
                if "total_executions" in data:
                    summary["workflow_executions"] = data["total_executions"]
            elif section_name == "costs":
                if "total_cost_usd" in data:
                    summary["total_cost_usd"] = data["total_cost_usd"]

        return summary

    async def _store_as_content(
        self,
        report: ReportGeneration,
        markdown_content: str,
        config: Dict[str, Any],
        trigger: str = "manual",
    ) -> Optional[int]:
        """
        Store report as a Content document for RAG discoverability.

        Uploads the rendered markdown to file storage and queues the Content
        row for vectorization (`vector_processing_status='pending'`). This
        treats reports as first-class content — they're searchable via RAG,
        get a real LLM-generated Summary via the Summarizer workflow, and
        appear in cross-ecosystem discovery just like any other document.

        Mirrors the pattern in `agent_activity_service.save_agent_report_as_content`,
        which has been doing this correctly for agent activity reports.
        Daily/weekly/monthly reports were on the older "virtual document"
        path that set `vector_processing_status='not_eligible'`, leaving
        ~9 reports/day per ecosystem unsearchable by agents. This method
        replaces that path.

        `report.markdown_content` is still set as a belt-and-suspenders
        copy (fast read for the report API; survives storage outage during
        vectorization). The synthetic-Summary fallback remains for the rare
        case where the file upload fails — better to serve a stub summary
        than a broken detail page.
        """
        import io

        storage_config = config.get("storage", {})

        # Get ecosystem
        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == self.ecosystem_id).first()
        ecosystem_slug = ecosystem.slug if ecosystem else "unknown"

        filename = f"{report.report_slug}.md"
        canonical_key = f"eco/{self.ecosystem_id}/reports/{filename}"

        # Visibility resolved via the shared pure helper (_derive_report_is_public).
        # Default is private ("ecosystem"); reports opt INTO publishing via the
        # reports.storage.visibility cascading-config key ("public"/"platform"/"auto").
        ecosystem_access_level = getattr(ecosystem, "access_level", None) if ecosystem else None
        is_public = _derive_report_is_public(
            storage_config.get("visibility", "ecosystem"),
            ecosystem_slug=ecosystem_slug,
            ecosystem_access_level=ecosystem_access_level,
        )

        # Upload markdown to file storage so the RAG indexer can read it.
        # Failure here is non-fatal: we still create the Content row and fall
        # back to the synthetic-Summary path so the report is at least
        # surfaced in the API. `vector_processing_status` will reflect this
        # as 'pending' on success or 'not_eligible' on storage failure.
        upload_succeeded = False
        try:
            from modules.services.file_storage_service import FileStorageService

            storage_service = FileStorageService(self.db, self.ecosystem_id)
            file_data = io.BytesIO(markdown_content.encode("utf-8"))
            upload_result = await storage_service.upload_file_with_canonical_key(
                canonical_key=canonical_key,
                file_data=file_data,
                filename=filename,
                content_type="text/markdown",
                metadata={
                    "report_type": report.report_type or "daily",
                    "report_slug": report.report_slug,
                    "ecosystem_id": str(self.ecosystem_id),
                },
                agent_id=self.agent_id,
                user_id=self.user_id,
            )
            upload_succeeded = bool(upload_result.get("success"))
            if not upload_succeeded:
                logger.warning(
                    "Report storage upload failed (eco=%s, slug=%s): %s — falling back to virtual document",
                    self.ecosystem_id, report.report_slug,
                    upload_result.get("error_message") or upload_result.get("error"),
                )
        except Exception as e:  # noqa: BLE001 — never block report generation
            logger.warning(
                "Report storage upload errored (eco=%s, slug=%s): %s — falling back to virtual document",
                self.ecosystem_id, report.report_slug, e,
            )

        reports_cat_id = resolve_reports_category_id(self.db, self.ecosystem_id)

        # Honest authorship: when the scheduler fires this report without a
        # specific agent, set an explicit `byline` so the public content view
        # doesn't fall back to attributing the report to the ecosystem's
        # default agent (the admin agent is the chat-fallback target, not
        # the report author, and surfacing it as the author misled users
        # into thinking admin actually wrote a deterministic template).
        # When an agent runs the report on-demand (`generate_report_task`
        # with `agent_id`), authorship goes through `created_by_agent_id`
        # the normal way and the byline stays None — ContentByline will
        # render the agent's name + avatar via case 2 of its resolver.
        byline_override: Optional[str] = None
        if self.agent_id is None and trigger == "scheduled":
            byline_override = "Generated by platform automation"

        content = Content(
            ecosystem_id=self.ecosystem_id,
            filename=filename,
            # On upload success, path is the canonical_key for storage retrieval
            # (matches agent_activity_service pattern). On failure, fall back
            # to the legacy human-readable path so the row still validates.
            path=canonical_key if upload_succeeded else f"reports/{ecosystem_slug}/{filename}",
            slug=report.report_slug,
            category=storage_config.get("content_type", "report"),
            category_id=reports_cat_id,
            created_by_user_id=self.user_id,
            created_by_agent_id=self.agent_id,
            byline=byline_override,
            search_tier="platform" if is_public else "ecosystem",
            vector_processing_status="pending" if upload_succeeded else "not_eligible",
            # Public accessibility for platform transparency
            federated_access="readable" if is_public else "none",
            federated_access_policy={
                "allowed_instances": ["*"] if is_public else [],
                "allowed_operations": ["search", "read", "summarize", "rag_query"],
            } if is_public else {},
        )
        self.db.add(content)
        self.db.flush()

        # Belt-and-suspenders: keep markdown on the report row too. Cheap to
        # read for the report detail API, and survives storage outages during
        # the vectorization window.
        report.markdown_content = markdown_content

        # Synthetic Summary fallback. Only meaningful when the upload failed
        # (vector_processing_status='not_eligible' → Summarizer won't run);
        # when upload succeeded the Summarizer will generate a proper Summary
        # and supersede this stub. Idempotent (no-op if a Summary already
        # exists for this content).
        try:
            self._write_synthetic_report_summary(
                content=content,
                report=report,
                markdown_content=markdown_content,
            )
        except Exception as e:  # noqa: BLE001 — never block report generation
            logger.warning(
                "Failed to write synthetic Summary for report content %s: %s",
                content.id, e,
            )

        self.db.commit()

        logger.info(
            "Stored report as Content %s (storage=%s, vector_status=%s)",
            content.id,
            "uploaded" if upload_succeeded else "virtual",
            content.vector_processing_status,
        )
        return content.id

    def _write_synthetic_report_summary(
        self,
        *,
        content: Content,
        report: ReportGeneration,
        markdown_content: str,
    ) -> None:
        """Write a placeholder-quality Summary row so the report is publicly visible.

        Idempotent: does nothing if a Summary for this content already exists
        (whether synthetic or LLM-generated — we don't want to clobber a
        proper summary with a stub on re-runs).
        """
        existing = (
            self.db.query(Summary)
            .filter(
                Summary.subject_type.in_(("document", "content")),
                Summary.subject_id == content.id,
            )
            .first()
        )
        if existing is not None:
            return

        # Simple excerpt-based summary: take the first non-empty paragraph as
        # the body and the report's own heading as the title.
        excerpt = self._extract_report_excerpt(markdown_content)
        # Prefer the report's explicit title, then the body's H1 (e.g.
        # "Daily Report: The Lofts"); only fall back to the filename as a last
        # resort so public surfaces never headline a "*.md" token.
        title = (
            (getattr(report, "title", None) or "").strip()
            or self._extract_report_heading(markdown_content)
            or content.filename
            or "Report"
        ).strip()

        summary = Summary(
            subject_type="document",
            subject_id=content.id,
            ecosystem_id=self.ecosystem_id,
            title=title[:255],
            summary=excerpt,
            status="completed",
            generation_method="report_excerpt",
            generated_by_agent_id=self.agent_id,
            generated_by_user_id=self.user_id,
            confidence=0.4,
            tags=["report", "synthetic-summary"],
        )
        self.db.add(summary)
        self.db.flush()

    @staticmethod
    def _extract_report_excerpt(markdown_content: str, max_chars: int = 800) -> str:
        """Pull the first meaningful paragraph from a report markdown body."""
        if not markdown_content:
            return "Report content pending."
        # Skip frontmatter / headings; take first paragraph of substance.
        parts = [p.strip() for p in markdown_content.split("\n\n")]
        for p in parts:
            stripped = p.lstrip("#").strip()
            if not stripped:
                continue
            # Skip pure heading lines (stripping ##... leaves the title only).
            if p.startswith("#") and "\n" not in p and len(stripped) < 120:
                continue
            if len(stripped) < 40:
                continue
            return stripped[:max_chars].rstrip() + ("…" if len(stripped) > max_chars else "")
        # Fallback: first N chars of the whole doc
        return markdown_content.strip()[:max_chars]

    @staticmethod
    def _extract_report_heading(markdown_content: str) -> str:
        """First top-level (``# ``) heading in the report body — e.g.
        "Daily Report: The Lofts". Returns "" when there is no H1 so callers
        can fall back to the filename."""
        if not markdown_content:
            return ""
        for line in markdown_content.splitlines():
            stripped = line.strip()
            if stripped.startswith("# "):
                return stripped[2:].strip()
        return ""

    async def get_report(
        self,
        report_id: Optional[int] = None,
        report_slug: Optional[str] = None,
        report_type: Optional[str] = None,
        target_date: Optional[date] = None,
        include_content: bool = False,
    ) -> Dict[str, Any]:
        """
        Get a specific report.

        Args:
            report_id: Direct report ID
            report_slug: Report slug (e.g., "daily-report-2026-02-18")
            report_type: Report type + target_date to look up
            target_date: Date for report_type lookup
            include_content: Include full markdown content
        """
        query = self.db.query(ReportGeneration).filter(
            ReportGeneration.ecosystem_id == self.ecosystem_id
        )

        if report_id:
            query = query.filter(ReportGeneration.id == report_id)
        elif report_slug:
            query = query.filter(ReportGeneration.report_slug == report_slug)
        elif report_type and target_date:
            period_start, _ = self._get_period_bounds(report_type, target_date)
            slug = self._generate_report_slug(report_type, period_start)
            query = query.filter(ReportGeneration.report_slug == slug)
        else:
            return {"status": "error", "error": "Must provide report_id, report_slug, or report_type+target_date"}

        report = query.first()
        if not report:
            return {"status": "not_found"}

        result = {
            "status": "success",
            "report": {
                "id": report.id,
                "report_type": report.report_type,
                "report_slug": report.report_slug,
                "period_start": report.period_start.isoformat(),
                "period_end": report.period_end.isoformat(),
                "generated_at": report.generated_at.isoformat(),
                "generation_trigger": report.generation_trigger,
                "status": report.status,
                "content_id": report.content_id,
                "metrics_summary": report.metrics_summary,
            },
        }

        if include_content and report.markdown_content:
            result["report"]["content"] = report.markdown_content

        return result

    async def list_reports(
        self,
        report_type: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """List reports for the ecosystem."""
        query = self.db.query(ReportGeneration).filter(
            ReportGeneration.ecosystem_id == self.ecosystem_id,
            ReportGeneration.status == "completed",
        )

        if report_type:
            query = query.filter(ReportGeneration.report_type == report_type)

        total = query.count()
        reports = (
            query.order_by(ReportGeneration.period_start.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )

        return {
            "status": "success",
            "total": total,
            "reports": [
                {
                    "id": r.id,
                    "report_type": r.report_type,
                    "report_slug": r.report_slug,
                    "period_start": r.period_start.isoformat(),
                    "period_end": r.period_end.isoformat(),
                    "generated_at": r.generated_at.isoformat(),
                    "metrics_summary": r.metrics_summary,
                }
                for r in reports
            ],
        }

    async def get_latest_report(
        self,
        report_type: str = "daily",
    ) -> Dict[str, Any]:
        """Get the most recent report of a given type."""
        report = (
            self.db.query(ReportGeneration)
            .filter(
                ReportGeneration.ecosystem_id == self.ecosystem_id,
                ReportGeneration.report_type == report_type,
                ReportGeneration.status == "completed",
            )
            .order_by(ReportGeneration.period_start.desc())
            .first()
        )

        if not report:
            return {"status": "not_found", "report_type": report_type}

        return await self.get_report(report_id=report.id, include_content=True)


# Convenience functions for standalone usage
async def generate_ecosystem_report(
    db: Session,
    ecosystem_id: int,
    report_type: str = "daily",
    target_date: Optional[date] = None,
    trigger: str = "scheduled",
) -> Dict[str, Any]:
    """Generate a report for an ecosystem."""
    service = ReportGenerationService(db, ecosystem_id)
    return await service.generate_report(
        report_type=report_type,
        target_date=target_date,
        trigger=trigger,
    )


def _coerce_datetime(value: Optional[Any]) -> Optional[datetime]:
    """Best-effort conversion for workflow-provided datetime values."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time()).replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        normalized = value.replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(normalized)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def calculate_report_period(
    report_type: str = "daily",
    period_start: Optional[Any] = None,
    period_end: Optional[Any] = None,
    target_date: Optional[Any] = None,
    **_: Any,
) -> Dict[str, Any]:
    """
    Backwards-compatible workflow helper for resolving report period bounds.

    Existing workflows still reference this function path directly.
    """
    resolved_start = _coerce_datetime(period_start)
    resolved_end = _coerce_datetime(period_end)
    if resolved_start and resolved_end:
        return {
            "period_start": resolved_start.isoformat(),
            "period_end": resolved_end.isoformat(),
            "report_type": report_type,
            "used_override": True,
        }

    target_date_value: Optional[date] = None
    if isinstance(target_date, date):
        target_date_value = target_date
    elif isinstance(target_date, str):
        parsed_target = _coerce_datetime(target_date)
        if parsed_target:
            target_date_value = parsed_target.date()

    db = SessionLocal()
    try:
        # ecosystem_id is not required for period calculation; use admin ecosystem
        service = ReportGenerationService(db, ecosystem_id=1)
        start_dt, end_dt = service._get_period_bounds(report_type, target_date_value)
    finally:
        db.close()

    return {
        "period_start": start_dt.isoformat(),
        "period_end": end_dt.isoformat(),
        "report_type": report_type,
        "used_override": False,
    }


def get_report_config(
    ecosystem_id: int,
    config_override: Optional[Dict[str, Any]] = None,
    **_: Any,
) -> Dict[str, Any]:
    """Backwards-compatible workflow helper to resolve report config."""
    db = SessionLocal()
    try:
        service = ReportGenerationService(db, ecosystem_id=ecosystem_id)
        return service._get_report_config(config_override)
    finally:
        db.close()


async def generate_activity_report(
    ecosystem_id: int,
    report_type: str = "daily",
    period_start: Optional[Any] = None,
    period_end: Optional[Any] = None,
    config_override: Optional[Dict[str, Any]] = None,
    trigger: str = "workflow",
    **_: Any,
) -> Dict[str, Any]:
    """Backwards-compatible workflow helper to generate report content."""
    _ = _coerce_datetime(period_start)
    _ = _coerce_datetime(period_end)
    # Period overrides are currently metadata-only in this compatibility helper.
    # ReportGenerationService determines target period by report_type/target_date.
    db = SessionLocal()
    try:
        service = ReportGenerationService(db, ecosystem_id=ecosystem_id)
        return await service.generate_report(
            report_type=report_type,
            config_override=config_override,
            trigger=trigger,
        )
    finally:
        db.close()


async def save_report_as_content(
    ecosystem_id: int,
    report_slug: Optional[str] = None,
    **_: Any,
) -> Dict[str, Any]:
    """
    Backwards-compatible helper for workflows expecting a content-save step.

    New report generation already persists content, so this returns latest report info.
    """
    db = SessionLocal()
    try:
        service = ReportGenerationService(db, ecosystem_id=ecosystem_id)
        if report_slug:
            report = await service.get_report(report_slug=report_slug)
        else:
            report = await service.get_latest_report(report_type="daily")
        if report.get("status") != "success":
            return {"status": "error", "error": "No report available to persist"}
        report_data = report.get("report", {})
        return {
            "status": "success",
            "content_id": report_data.get("content_id"),
            "report_slug": report_data.get("report_slug"),
        }
    finally:
        db.close()


def finalize_report(
    report_type: str = "daily",
    report_slug: Optional[str] = None,
    **_: Any,
) -> Dict[str, Any]:
    """Backwards-compatible no-op finalization helper for legacy workflows."""
    return {
        "status": "success",
        "report_type": report_type,
        "report_slug": report_slug,
        "message": "Report finalization completed",
    }


async def generate_all_ecosystem_reports(
    report_type: str = "daily",
    target_date: Optional[date] = None,
) -> List[Dict[str, Any]]:
    """Generate reports for all active ecosystems."""
    db = SessionLocal()
    try:
        ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()
        results = []

        for ecosystem in ecosystems:
            result = await generate_ecosystem_report(
                db=db,
                ecosystem_id=ecosystem.id,
                report_type=report_type,
                target_date=target_date,
                trigger="scheduled",
            )
            results.append({
                "ecosystem_id": ecosystem.id,
                "ecosystem_name": ecosystem.name,
                **result,
            })

        return results
    finally:
        db.close()
