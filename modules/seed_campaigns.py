"""
Seed campaigns from per-ecosystem campaigns.yaml files.

This turns the package-level campaign definitions into real Campaign rows so
agents can coordinate phased work through the campaigns MCP/API surfaces.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml
from sqlalchemy.orm import Session

from modules.models import (
    Agent,
    Campaign,
    CampaignActivity,
    CampaignAgentAssignment,
    CampaignExecution,
    CampaignPhase,
    Ecosystem,
)
from modules.utils.text_normalization import normalize_yaml_prose

logger = logging.getLogger(__name__)

VALID_CAMPAIGN_STATUSES = {"draft", "scheduled", "active", "paused", "completed", "cancelled"}
VALID_GATE_TYPES = {"manual", "auto_on_complete", "approval_required", "scheduled"}


def _get_repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _load_campaigns_yaml(file_path: Path) -> Dict[str, Any]:
    if not file_path.exists():
        return {}

    try:
        data = yaml.safe_load(file_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ValueError(f"Invalid YAML in {file_path}: {exc}") from exc

    if not data:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"{file_path} must be a YAML mapping/object")
    return data


def _parse_date(value: Any) -> Optional[date]:
    if not value:
        return None
    if isinstance(value, date):
        return value
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, str):
        return date.fromisoformat(value)
    raise ValueError(f"Unsupported date value: {value!r}")


def _normalize_status(value: Any) -> Optional[str]:
    status = str(value or "draft").strip().lower()
    if status == "inactive":
        return None
    if status not in VALID_CAMPAIGN_STATUSES:
        return "draft"
    return status


def _resolve_agent(
    db: Session,
    ecosystem_id: int,
    agent_slug: Optional[str],
) -> Optional[Agent]:
    if not agent_slug:
        return None
    return db.query(Agent).filter(
        Agent.ecosystem_id == ecosystem_id,
        Agent.slug == agent_slug,
    ).first()


def _build_campaign_settings(item: Dict[str, Any], seed_kind: str) -> Dict[str, Any]:
    settings = dict(item.get("settings") or {})
    settings["seed_kind"] = seed_kind
    settings["seeded"] = True
    if item.get("template_slug"):
        settings["template_slug"] = item["template_slug"]
    if isinstance(item.get("schedule"), dict):
        settings["schedule"] = item["schedule"]
    if isinstance(item.get("trigger"), dict):
        settings["trigger"] = item["trigger"]
    return settings


def _derive_phase_dates(
    campaign_start: Optional[date],
    sequence_order: int,
    phase_data: Dict[str, Any],
) -> Tuple[Optional[date], Optional[date]]:
    if not campaign_start:
        return (None, None)

    planned_start = campaign_start + timedelta(days=max(sequence_order - 1, 0))
    duration_days = phase_data.get("planned_duration_days")
    if isinstance(duration_days, int) and duration_days > 0:
        planned_end = planned_start + timedelta(days=max(duration_days - 1, 0))
        return (planned_start, planned_end)

    duration_hours = phase_data.get("planned_duration_hours")
    if isinstance(duration_hours, int) and duration_hours > 0:
        return (planned_start, planned_start)

    return (planned_start, None)


def _seed_phase_rows(
    db: Session,
    campaign: Campaign,
    phases_data: List[Dict[str, Any]],
    *,
    auto_start_first_phase: bool,
) -> List[CampaignPhase]:
    created_phases: List[CampaignPhase] = []
    sorted_phases = sorted(
        [phase for phase in phases_data if isinstance(phase, dict)],
        key=lambda phase: int(phase.get("sequence_order", 0) or 0),
    )

    for index, phase_data in enumerate(sorted_phases):
        phase_name = (phase_data.get("name") or "").strip()
        if not phase_name:
            continue

        phase_gate_type = str(phase_data.get("gate_type") or "manual").strip().lower()
        if phase_gate_type not in VALID_GATE_TYPES:
            phase_gate_type = "manual"

        planned_start, planned_end = _derive_phase_dates(
            campaign.start_date,
            int(phase_data.get("sequence_order", index + 1) or index + 1),
            phase_data,
        )

        gate_config = dict(phase_data.get("gate_config") or {})
        if "planned_duration_days" in phase_data:
            gate_config["planned_duration_days"] = phase_data.get("planned_duration_days")
        if "planned_duration_hours" in phase_data:
            gate_config["planned_duration_hours"] = phase_data.get("planned_duration_hours")

        phase_status = "pending"
        actual_start_date = None
        if auto_start_first_phase and index == 0:
            phase_status = "in_progress"
            actual_start_date = date.today()

        phase = CampaignPhase(
            campaign_id=campaign.id,
            name=phase_name,
            description=normalize_yaml_prose(phase_data.get("description")),
            sequence_order=int(phase_data.get("sequence_order", index + 1) or index + 1),
            planned_start_date=planned_start,
            planned_end_date=planned_end,
            actual_start_date=actual_start_date,
            status=phase_status,
            gate_type=phase_gate_type,
            gate_config=gate_config,
            workflow_input_template=dict(phase_data.get("workflow_input_template") or {}),
        )
        db.add(phase)
        db.flush()
        created_phases.append(phase)

    return created_phases


def _seed_assignment_rows(
    db: Session,
    ecosystem: Ecosystem,
    campaign: Campaign,
    assignment_data: List[Dict[str, Any]],
    lead_agent: Optional[Agent],
) -> int:
    created = 0
    seen_agent_ids = set()

    normalized_assignments = [item for item in assignment_data if isinstance(item, dict)]
    if lead_agent and not any(item.get("agent_slug") == lead_agent.slug for item in normalized_assignments):
        normalized_assignments = [{"agent_slug": lead_agent.slug, "role": "lead"}] + normalized_assignments

    for item in normalized_assignments:
        agent_slug = (item.get("agent_slug") or "").strip()
        if not agent_slug:
            continue

        agent = _resolve_agent(db, ecosystem.id, agent_slug)
        if not agent:
            logger.warning(
                "Campaign seeding: agent '%s' not found in ecosystem '%s' for campaign '%s'",
                agent_slug,
                ecosystem.slug,
                campaign.slug,
            )
            continue

        if agent.id in seen_agent_ids:
            continue

        seen_agent_ids.add(agent.id)

        assignment = CampaignAgentAssignment(
            campaign_id=campaign.id,
            phase_id=None,
            agent_id=agent.id,
            role=str(item.get("role") or "contributor").strip().lower(),
            can_create_artifacts=bool(item.get("can_create_artifacts", True)),
            can_complete_phase=bool(item.get("can_complete_phase", False)),
            can_trigger_workflows=bool(item.get("can_trigger_workflows", True)),
            checkin_enabled=bool(item.get("checkin_enabled", False)),
            checkin_interval_hours=int(item.get("checkin_interval_hours", 24) or 24),
            assignment_notes=normalize_yaml_prose(item.get("notes")),
        )
        db.add(assignment)
        created += 1

    return created


def seed_campaigns(db: Session) -> Dict[str, Any]:
    """
    Seed per-ecosystem campaigns from imports/packages/platform/ecosystems/*/campaigns.yaml.

    Returns summary counts for visibility in reset/seed logs.
    """
    results: Dict[str, Any] = {
        "campaigns_created": 0,
        "phases_created": 0,
        "assignments_created": 0,
        "executions_created": 0,
        "skipped_existing": 0,
        "skipped_inactive": 0,
        "ecosystems_processed": 0,
        "errors": [],
    }

    ecosystems = db.query(Ecosystem).order_by(Ecosystem.id.asc()).all()
    base_dir = _get_repo_root() / "imports" / "packages" / "platform" / "ecosystems"

    for ecosystem in ecosystems:
        file_path = base_dir / ecosystem.slug / "campaigns.yaml"
        if not file_path.exists():
            continue

        results["ecosystems_processed"] += 1

        try:
            data = _load_campaigns_yaml(file_path)
        except Exception as exc:
            results["errors"].append(f"{ecosystem.slug}: {exc}")
            logger.warning("Campaign seeding failed for '%s': %s", ecosystem.slug, exc)
            continue

        for section_name in ("recurring_campaigns", "event_triggered_campaigns", "initial_campaigns"):
            section = data.get(section_name) or []
            if not isinstance(section, list):
                results["errors"].append(f"{ecosystem.slug}: {section_name} must be a list")
                continue

            for item in section:
                if not isinstance(item, dict):
                    continue

                name = (item.get("name") or "").strip()
                slug = (item.get("slug") or "").strip()
                if not name or not slug:
                    results["errors"].append(f"{ecosystem.slug}: campaign missing name or slug in {section_name}")
                    continue

                existing = (
                    db.query(Campaign)
                    .filter(
                        Campaign.ecosystem_id == ecosystem.id,
                        Campaign.slug == slug,
                    )
                    .first()
                )
                if existing:
                    results["skipped_existing"] += 1
                    continue

                status = _normalize_status(item.get("status"))
                trigger = item.get("trigger") if isinstance(item.get("trigger"), dict) else None
                if status is None or (trigger and trigger.get("enabled") is False):
                    results["skipped_inactive"] += 1
                    continue

                lead_agent_slug = (item.get("lead_agent_slug") or "").strip() or None
                lead_agent = _resolve_agent(db, ecosystem.id, lead_agent_slug)
                if lead_agent_slug and not lead_agent:
                    results["errors"].append(
                        f"{ecosystem.slug}: lead agent '{lead_agent_slug}' not found for campaign '{slug}'"
                    )

                campaign = Campaign(
                    ecosystem_id=ecosystem.id,
                    name=name,
                    slug=slug,
                    description=normalize_yaml_prose(item.get("description")),
                    campaign_type=str(item.get("campaign_type") or "custom").strip().lower(),
                    start_date=_parse_date(item.get("start_date")),
                    target_end_date=_parse_date(item.get("target_end_date")),
                    status=status,
                    lead_agent_id=lead_agent.id if lead_agent else None,
                    visibility=str(item.get("visibility") or "ecosystem").strip().lower(),
                    sync_status="local_only",
                    settings=_build_campaign_settings(item, section_name),
                )
                db.add(campaign)
                db.flush()

                auto_start_first_phase = status == "active" and section_name != "event_triggered_campaigns"
                phases = _seed_phase_rows(
                    db,
                    campaign,
                    item.get("phases") or [],
                    auto_start_first_phase=auto_start_first_phase,
                )
                results["phases_created"] += len(phases)

                results["assignments_created"] += _seed_assignment_rows(
                    db,
                    ecosystem,
                    campaign,
                    item.get("agent_assignments") or [],
                    lead_agent,
                )

                if auto_start_first_phase and phases:
                    execution = CampaignExecution(
                        campaign_id=campaign.id,
                        status="running",
                        current_phase_id=phases[0].id,
                        trigger_type="manual",
                        triggered_by_agent_id=lead_agent.id if lead_agent else None,
                        started_at=datetime.now(timezone.utc),
                        execution_state={},
                        workflow_executions=[],
                    )
                    db.add(execution)
                    results["executions_created"] += 1

                db.add(
                    CampaignActivity(
                        campaign_id=campaign.id,
                        activity_type="seeded",
                        new_value=f"Seeded from {ecosystem.slug}/campaigns.yaml",
                        activity_metadata={
                            "seed_kind": section_name,
                            "template_slug": item.get("template_slug"),
                            "seeded": True,
                        },
                    )
                )

                results["campaigns_created"] += 1

        db.commit()

    return results
