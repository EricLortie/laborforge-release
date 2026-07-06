"""
Load-state service for runtime batch/import windows.

This keeps soft "large batch work in progress" state separate from static
configuration while reusing SitewideNotice + DegradationState where appropriate.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy.orm import Session

from modules.cascading_config import CascadingConfigManager
from modules.models import DegradationState, LoadState, SitewideNotice

logger = logging.getLogger(__name__)

ACTIVE_LOAD_STATE_STATUSES = {"running", "warming", "draining"}
DEFAULT_DEFER_SECONDS = 120
DEFAULT_LOAD_TASK_RULES: Dict[str, Dict[str, Any]] = {
    "agent_check_in": {"policy": "defer", "resume_after_seconds": 180},
    "reflection_journal": {"policy": "defer", "resume_after_seconds": 300},
    "exploratory_knowledge_graph": {"policy": "defer", "resume_after_seconds": 300},
    "document_summarization_backfill": {"policy": "defer", "resume_after_seconds": 180},
    "conversation_summarization_backfill": {"policy": "defer", "resume_after_seconds": 180},
    "summarization_backfill": {"policy": "defer", "resume_after_seconds": 180},
    "task_recovery": {"policy": "allow"},
    "integrity_check": {"policy": "allow"},
    "initial_behavioral_interview": {"policy": "allow"},
    "required_summarization": {"policy": "allow"},
    "maintenance": {"policy": "allow"},
}
DEFAULT_CAPABILITY_HINTS_BY_STATE = {
    "seed": ["autonomy_deferred", "summarization_delayed", "search_partial"],
    "import": ["autonomy_deferred", "summarization_delayed", "search_partial"],
    "reindex": ["search_partial"],
    "onboarding_burst": ["onboarding_in_progress", "autonomy_deferred"],
    "maintenance": ["chat_degraded", "autonomy_deferred"],
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_task_type(task_type: Optional[str]) -> str:
    return str(task_type or "").strip().lower().replace(" ", "_")


def _coerce_progress(progress: Optional[float]) -> Optional[float]:
    if progress is None:
        return None
    try:
        return max(0.0, min(1.0, float(progress)))
    except Exception:
        return None


class LoadStateService:
    def __init__(self, db: Session):
        self.db = db
        self.config_manager = CascadingConfigManager(db)

    def list_active(
        self,
        *,
        ecosystem_id: Optional[int] = None,
        include_platform: bool = True,
    ) -> List[LoadState]:
        query = self.db.query(LoadState).filter(LoadState.status.in_(ACTIVE_LOAD_STATE_STATUSES))
        if ecosystem_id is None:
            return query.filter(LoadState.scope == "platform").order_by(LoadState.started_at.desc()).all()
        if include_platform:
            query = query.filter(
                ((LoadState.scope == "platform") & (LoadState.entity_id.is_(None)))
                | ((LoadState.scope == "ecosystem") & (LoadState.entity_id == ecosystem_id))
            )
        else:
            query = query.filter(LoadState.scope == "ecosystem", LoadState.entity_id == ecosystem_id)
        return query.order_by(LoadState.started_at.desc()).all()

    def start_load_state(
        self,
        *,
        scope: str,
        entity_id: Optional[int],
        state_type: str,
        title: str,
        summary: Optional[str] = None,
        status: str = "running",
        impact_level: str = "soft",
        progress: Optional[float] = None,
        capability_hints: Optional[Iterable[str]] = None,
        source: Optional[str] = None,
        expected_end_at: Optional[datetime] = None,
        parent_load_state_id: Optional[int] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> LoadState:
        state = (
            self.db.query(LoadState)
            .filter(
                LoadState.scope == scope,
                LoadState.entity_id == entity_id,
                LoadState.state_type == state_type,
                LoadState.status.in_(ACTIVE_LOAD_STATE_STATUSES),
            )
            .order_by(LoadState.started_at.desc())
            .first()
        )

        derived_hints = list(dict.fromkeys((capability_hints or []) or []))
        for hint in DEFAULT_CAPABILITY_HINTS_BY_STATE.get(state_type, []):
            if hint not in derived_hints:
                derived_hints.append(hint)

        if state is None:
            state = LoadState(
                scope=scope,
                entity_id=entity_id,
                state_type=state_type,
                title=title,
                summary=summary,
                status=status,
                impact_level=impact_level,
                progress=_coerce_progress(progress),
                capability_hints=derived_hints,
                source=source,
                expected_end_at=expected_end_at,
                parent_load_state_id=parent_load_state_id,
                status_metadata=metadata or {},
            )
            self.db.add(state)
            self.db.flush()
        else:
            state.title = title
            state.summary = summary
            state.status = status
            state.impact_level = impact_level
            state.progress = _coerce_progress(progress)
            state.capability_hints = derived_hints
            state.source = source or state.source
            state.expected_end_at = expected_end_at
            state.parent_load_state_id = parent_load_state_id or state.parent_load_state_id
            if metadata:
                merged = dict(state.status_metadata or {})
                merged.update(metadata)
                state.status_metadata = merged

        self._sync_notice(state)
        self._sync_degradation(state)
        self.db.commit()
        self.db.refresh(state)
        return state

    def update_load_state(self, load_state_id: int, **updates: Any) -> Optional[LoadState]:
        state = self.db.query(LoadState).filter(LoadState.id == load_state_id).first()
        if state is None:
            return None
        for field in (
            "title",
            "summary",
            "status",
            "impact_level",
            "source",
            "expected_end_at",
            "parent_load_state_id",
        ):
            if field in updates and updates[field] is not None:
                setattr(state, field, updates[field])
        if "progress" in updates:
            state.progress = _coerce_progress(updates.get("progress"))
        if "capability_hints" in updates and updates["capability_hints"] is not None:
            hints = list(dict.fromkeys(list(updates["capability_hints"])))
            state.capability_hints = hints
        if "metadata" in updates and isinstance(updates["metadata"], dict):
            merged = dict(state.status_metadata or {})
            merged.update(updates["metadata"])
            state.status_metadata = merged

        if state.status in {"completed", "failed"} and state.ended_at is None:
            state.ended_at = _utcnow()
        self._sync_notice(state)
        self._sync_degradation(state)
        self.db.commit()
        self.db.refresh(state)
        return state

    def complete_load_state(
        self,
        *,
        scope: str,
        entity_id: Optional[int],
        state_type: str,
        summary: Optional[str] = None,
        ended_at: Optional[datetime] = None,
    ) -> Optional[LoadState]:
        state = (
            self.db.query(LoadState)
            .filter(
                LoadState.scope == scope,
                LoadState.entity_id == entity_id,
                LoadState.state_type == state_type,
                LoadState.status.in_(ACTIVE_LOAD_STATE_STATUSES),
            )
            .order_by(LoadState.started_at.desc())
            .first()
        )
        if state is None:
            return None
        state.status = "completed"
        state.summary = summary or state.summary
        state.progress = 1.0 if state.progress is None else max(state.progress, 1.0)
        state.ended_at = ended_at or _utcnow()
        self._sync_notice(state)
        self._sync_degradation(state)
        self.db.commit()
        self.db.refresh(state)
        return state

    def fail_load_state(
        self,
        *,
        scope: str,
        entity_id: Optional[int],
        state_type: str,
        summary: Optional[str] = None,
    ) -> Optional[LoadState]:
        state = (
            self.db.query(LoadState)
            .filter(
                LoadState.scope == scope,
                LoadState.entity_id == entity_id,
                LoadState.state_type == state_type,
                LoadState.status.in_(ACTIVE_LOAD_STATE_STATUSES),
            )
            .order_by(LoadState.started_at.desc())
            .first()
        )
        if state is None:
            return None
        state.status = "failed"
        state.summary = summary or state.summary
        state.ended_at = _utcnow()
        self._sync_notice(state)
        self._sync_degradation(state)
        self.db.commit()
        self.db.refresh(state)
        return state

    def get_effective_summary(self, ecosystem_id: Optional[int]) -> Dict[str, Any]:
        states = self.list_active(ecosystem_id=ecosystem_id, include_platform=True)
        hints: List[str] = []
        impact_level = "none"
        now = _utcnow()

        for state in states:
            for hint in state.capability_hints or []:
                if hint not in hints:
                    hints.append(hint)
            if state.impact_level == "hard":
                impact_level = "hard"
            elif state.impact_level == "elevated" and impact_level != "hard":
                impact_level = "elevated"
            elif state.impact_level == "soft" and impact_level == "none":
                impact_level = "soft"

        gate_status: Dict[str, Any] = {"seeding_in_progress": False, "warmup_in_progress": False}
        try:
            from modules.seeding_gate import (
                get_seeding_gate_status,
                get_warmup_remaining_seconds,
                is_in_warmup_period,
            )

            gate_status = get_seeding_gate_status()
            if gate_status.get("in_progress"):
                gate_status["seeding_in_progress"] = True
                for hint in ("autonomy_deferred", "summarization_delayed", "search_partial"):
                    if hint not in hints:
                        hints.append(hint)
                if impact_level == "none":
                    impact_level = "soft"
            if is_in_warmup_period():
                gate_status["warmup_in_progress"] = True
                gate_status["warmup_remaining_seconds"] = get_warmup_remaining_seconds()
                if "autonomy_deferred" not in hints:
                    hints.append("autonomy_deferred")
                if impact_level == "none":
                    impact_level = "soft"
        except Exception as e:
            logger.debug("Could not resolve seeding gate status for load summary: %s", e)

        task_rules = self._get_load_state_task_rules(ecosystem_id)
        display_message = self._build_display_message(states, hints, gate_status, now)

        return {
            "active": bool(states) or bool(gate_status.get("seeding_in_progress")) or bool(gate_status.get("warmup_in_progress")),
            "impact_level": impact_level,
            "capability_hints": hints,
            "states": [state.to_dict() for state in states],
            "task_rules": task_rules,
            "gate_status": gate_status,
            "display": display_message,
        }

    def evaluate_task_policy(self, ecosystem_id: Optional[int], task_type: Optional[str]) -> Dict[str, Any]:
        normalized = _normalize_task_type(task_type)
        summary = self.get_effective_summary(ecosystem_id)
        if not summary.get("active"):
            return {"allowed": True, "summary": summary}

        rules = summary.get("task_rules") or {}
        rule = rules.get(normalized) or rules.get("default") or {"policy": "allow"}
        policy = str(rule.get("policy") or "allow").strip().lower()
        resume_after_seconds = int(rule.get("resume_after_seconds") or DEFAULT_DEFER_SECONDS)

        if policy == "allow":
            return {"allowed": True, "summary": summary}
        if policy == "block":
            return {
                "allowed": False,
                "deferred": False,
                "reason": "load_state_blocked",
                "message": summary["display"]["message"],
                "summary": summary,
            }
        return {
            "allowed": False,
            "deferred": True,
            "resume_after_seconds": resume_after_seconds,
            "reason": "load_state_deferred",
            "message": summary["display"]["message"],
            "summary": summary,
        }

    def _build_display_message(
        self,
        states: List[LoadState],
        hints: List[str],
        gate_status: Dict[str, Any],
        now: datetime,
    ) -> Dict[str, Any]:
        if states:
            primary = states[0]
            return {
                "title": primary.title,
                "message": primary.summary or "Large batch work is in progress and some background capabilities may be delayed.",
                "state_type": primary.state_type,
                "status": primary.status,
            }
        if gate_status.get("seeding_in_progress"):
            return {
                "title": "Platform seed in progress",
                "message": "Initial seed work is still running. Search, summaries, and autonomous jobs may lag briefly.",
                "state_type": "seed",
                "status": "running",
            }
        if gate_status.get("warmup_in_progress"):
            remaining = int(gate_status.get("warmup_remaining_seconds") or 0)
            return {
                "title": "Post-seed warmup in progress",
                "message": f"Background jobs are ramping back up after seeding. Non-critical autonomy may resume in about {max(1, remaining // 60 or 1)} minute(s).",
                "state_type": "seed",
                "status": "warming",
            }
        return {
            "title": "Normal operation",
            "message": "No active load shaping.",
            "state_type": None,
            "status": "completed",
        }

    def _get_load_state_task_rules(self, ecosystem_id: Optional[int]) -> Dict[str, Dict[str, Any]]:
        config, _, _ = self.config_manager.get_resource_management_config(ecosystem_id or 1)
        autonomy = config.get("autonomy") if isinstance(config, dict) else {}
        load_state_cfg = autonomy.get("load_state") if isinstance(autonomy, dict) else {}
        configured_rules = load_state_cfg.get("task_rules") if isinstance(load_state_cfg, dict) else {}
        if not isinstance(configured_rules, dict):
            configured_rules = {}

        merged = {key: dict(value) for key, value in DEFAULT_LOAD_TASK_RULES.items()}
        for key, value in configured_rules.items():
            if isinstance(value, dict):
                merged[_normalize_task_type(key)] = {**merged.get(_normalize_task_type(key), {}), **value}
        merged.setdefault("default", {"policy": "allow"})
        return merged

    def _sync_notice(self, state: LoadState) -> None:
        notice = None
        if state.linked_notice_id:
            notice = self.db.query(SitewideNotice).filter(SitewideNotice.id == state.linked_notice_id).first()

        if state.status in ACTIVE_LOAD_STATE_STATUSES:
            if notice is None:
                notice = SitewideNotice(
                    ecosystem_id=state.entity_id if state.scope == "ecosystem" else None,
                    title=state.title,
                    message=state.summary or "Large batch work is in progress and some capabilities may be delayed.",
                    severity="error" if state.impact_level == "hard" else "warning",
                    priority=90 if state.impact_level == "hard" else 70,
                    is_dismissable=False,
                    is_active=True,
                    notice_type="load_state",
                    notice_metadata={
                        "load_state_id": state.id,
                        "dedupe_key": f"load-state:{state.id}",
                        "capability_hints": state.capability_hints or [],
                        "impact_level": state.impact_level,
                    },
                    starts_at=state.started_at,
                    expires_at=state.expected_end_at,
                )
                self.db.add(notice)
                self.db.flush()
                state.linked_notice_id = notice.id
            else:
                notice.title = state.title
                notice.message = state.summary or notice.message
                notice.severity = "error" if state.impact_level == "hard" else "warning"
                notice.priority = 90 if state.impact_level == "hard" else 70
                notice.is_dismissable = False
                notice.is_active = True
                notice.notice_type = "load_state"
                metadata = dict(notice.notice_metadata or {})
                metadata.update(
                    {
                        "load_state_id": state.id,
                        "capability_hints": state.capability_hints or [],
                        "impact_level": state.impact_level,
                    }
                )
                notice.notice_metadata = metadata
                notice.expires_at = state.expected_end_at
        elif notice is not None:
            notice.is_active = False
            notice.expires_at = state.ended_at or _utcnow()

    def _sync_degradation(self, state: LoadState) -> None:
        if state.scope not in {"platform", "ecosystem"}:
            return

        degradation = None
        if state.linked_degradation_state_id:
            degradation = (
                self.db.query(DegradationState)
                .filter(DegradationState.id == state.linked_degradation_state_id)
                .first()
            )

        if state.impact_level == "hard" and state.status in ACTIVE_LOAD_STATE_STATUSES:
            if degradation is None:
                degradation = DegradationState(
                    scope=state.scope,
                    entity_id=state.entity_id,
                    status="maintenance",
                    reason=state.summary or state.title,
                    triggered_by="load_state",
                    trigger_metrics={"load_state_id": state.id, "state_type": state.state_type},
                    recovery_mode="manual",
                )
                self.db.add(degradation)
                self.db.flush()
                state.linked_degradation_state_id = degradation.id
            else:
                degradation.status = "maintenance"
                degradation.reason = state.summary or state.title
                degradation.triggered_by = "load_state"
                degradation.trigger_metrics = {
                    **(degradation.trigger_metrics or {}),
                    "load_state_id": state.id,
                    "state_type": state.state_type,
                }
        elif degradation is not None and degradation.status == "maintenance":
            degradation.status = "healthy"
            degradation.reason = "Load-state maintenance window completed"
            degradation.recovered_at = _utcnow()

