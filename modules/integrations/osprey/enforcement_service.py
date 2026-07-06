"""
Osprey enforcement service.

Applies verdict effects through existing LaborForge services.
All actions are idempotent and produce audit records in OspreyActionExecution.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from modules.integrations.osprey.action_mapper import map_effect
from modules.models import OspreyActionExecution, OspreyVerdict

logger = logging.getLogger(__name__)


class EnforcementService:
    """Apply verdict effects idempotently with full audit trail."""

    def __init__(self, db: Session):
        self.db = db

    def apply_verdict(self, verdict: OspreyVerdict) -> List[Dict[str, Any]]:
        """Apply all effects from a verdict. Returns list of action results."""
        if verdict.applied:
            logger.debug("Verdict %s already applied", verdict.verdict_id)
            return []

        results = []
        effects = verdict.effects or []
        for idx, effect in enumerate(effects):
            idempotency_key = f"{verdict.verdict_id}:{idx}"

            existing = (
                self.db.query(OspreyActionExecution)
                .filter(OspreyActionExecution.idempotency_key == idempotency_key)
                .first()
            )
            if existing:
                results.append({"action_id": existing.id, "status": existing.status, "skipped": True})
                continue

            action_desc = map_effect(
                db=self.db,
                effect_type=effect.get("effect_type", ""),
                target_type=effect.get("target_type", ""),
                target_id=effect.get("target_id", ""),
                params=effect.get("params", {}),
                ecosystem_id=verdict.ecosystem_id,
            )

            if action_desc is None:
                execution = OspreyActionExecution(
                    ecosystem_id=verdict.ecosystem_id,
                    verdict_id=verdict.id,
                    action_type=effect.get("effect_type", "unknown"),
                    target_type=effect.get("target_type", ""),
                    target_id=effect.get("target_id", ""),
                    idempotency_key=idempotency_key,
                    status="skipped",
                    result={"reason": "unsupported_effect_type"},
                )
                self.db.add(execution)
                self.db.flush()
                results.append({"action_id": execution.id, "status": "skipped"})
                continue

            status, result, error = self._execute_action(action_desc)

            execution = OspreyActionExecution(
                ecosystem_id=verdict.ecosystem_id,
                verdict_id=verdict.id,
                action_type=action_desc["action"],
                target_type=action_desc["target_type"],
                target_id=action_desc["target_id"],
                idempotency_key=idempotency_key,
                status=status,
                result=result,
                error=error,
            )
            self.db.add(execution)
            self.db.flush()
            results.append({"action_id": execution.id, "status": status})

        verdict.applied = True
        verdict.applied_at = datetime.now(timezone.utc)
        self.db.flush()
        return results

    def retry_action(self, action: OspreyActionExecution) -> None:
        """Retry a previously failed action execution."""
        verdict = self.db.query(OspreyVerdict).get(action.verdict_id)
        if not verdict:
            logger.warning("Cannot retry action %d: verdict %d not found", action.id, action.verdict_id)
            return

        effects = verdict.effects or []
        idx = int(action.idempotency_key.split(":")[-1]) if ":" in action.idempotency_key else 0
        if idx >= len(effects):
            action.status = "skipped"
            action.error = "Effect index out of range"
            self.db.flush()
            return

        effect = effects[idx]
        action_desc = map_effect(
            db=self.db,
            effect_type=effect.get("effect_type", ""),
            target_type=effect.get("target_type", ""),
            target_id=effect.get("target_id", ""),
            params=effect.get("params", {}),
            ecosystem_id=verdict.ecosystem_id,
        )
        if not action_desc:
            action.status = "skipped"
            self.db.flush()
            return

        status, result, error = self._execute_action(action_desc)
        action.status = status
        action.result = result
        action.error = error
        self.db.flush()

    def _execute_action(self, action_desc: Dict[str, Any]) -> tuple:
        """Execute a mapped action. Returns (status, result_dict, error_str)."""
        action_type = action_desc["action"]
        ecosystem_id = action_desc["ecosystem_id"]

        try:
            if action_type == "label_add":
                return self._apply_label(action_desc)
            elif action_type == "escalate":
                return self._create_escalation_task(action_desc)
            elif action_type == "degrade_entity":
                return self._degrade_entity(action_desc)
            elif action_type == "recover_entity":
                return self._recover_entity(action_desc)
            elif action_type == "reject":
                return "applied", {"message": action_desc.get("message")}, None
            else:
                return "skipped", {"reason": f"no handler for {action_type}"}, None
        except Exception as e:
            logger.error("Osprey action %s failed for ecosystem %d: %s", action_type, ecosystem_id, e)
            return "failed", None, str(e)[:2000]

    def _apply_label(self, desc: Dict[str, Any]) -> tuple:
        logger.info(
            "Osprey label_add: %s=%s on %s/%s (ecosystem %d)",
            "label", desc.get("label"), desc["target_type"], desc["target_id"], desc["ecosystem_id"],
        )
        return "applied", {"label": desc.get("label")}, None

    def _create_escalation_task(self, desc: Dict[str, Any]) -> tuple:
        from modules.services.task_service import TaskService, DedupeStrategy

        svc = TaskService(self.db)
        result = svc.create_task(
            task_type="osprey_escalation",
            dedupe_strategy=DedupeStrategy.NONE,
            ecosystem_id=desc["ecosystem_id"],
            created_by="osprey",
            description=f"Osprey escalation: {desc.get('reason', 'policy directive')}",
            action_type="osprey_escalation",
            input_data={
                "target_type": desc["target_type"],
                "target_id": desc["target_id"],
                "reason": desc.get("reason"),
            },
            priority="high",
            task_category="maintenance",
        )
        if result.created and result.task:
            return "applied", {"task_id": result.task.task_id}, None
        return "applied", {"note": "task_deduplicated"}, None

    def _degrade_entity(self, desc: Dict[str, Any]) -> tuple:
        import asyncio
        from modules.services.degradation_action_service import DegradationActionService
        from modules.services.degradation_thresholds import DegradationScope
        from modules.services.threshold_monitor_service import DegradationAction

        scope = DegradationScope.AGENT if desc["target_type"] == "agent" else DegradationScope.ECOSYSTEM
        action = DegradationAction(
            scope=scope,
            entity_id=int(desc["target_id"]),
            entity_name=f"osprey-target-{desc['target_id']}",
            action="degrade",
            threshold=None,
            actual_value=None,
            reason=desc.get("reason", "Osprey degrade directive"),
        )
        svc = DegradationActionService(self.db)
        result = asyncio.run(svc.execute_action(action))
        return "applied" if result.success else "failed", {"success": result.success}, result.error

    def _recover_entity(self, desc: Dict[str, Any]) -> tuple:
        import asyncio
        from modules.services.degradation_action_service import DegradationActionService
        from modules.services.degradation_thresholds import DegradationScope
        from modules.services.threshold_monitor_service import DegradationAction

        scope = DegradationScope.AGENT if desc["target_type"] == "agent" else DegradationScope.ECOSYSTEM
        action = DegradationAction(
            scope=scope,
            entity_id=int(desc["target_id"]),
            entity_name=f"osprey-target-{desc['target_id']}",
            action="recover",
            threshold=None,
            actual_value=None,
            reason=desc.get("reason", "Osprey recover directive"),
        )
        svc = DegradationActionService(self.db)
        result = asyncio.run(svc.execute_action(action))
        return "applied" if result.success else "failed", {"success": result.success}, result.error
