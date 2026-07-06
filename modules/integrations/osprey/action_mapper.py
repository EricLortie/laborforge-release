"""
Maps Osprey verdict effects to internal LaborForge actions.

Each effect_type has a deterministic mapping to an existing service call.
Unknown effect types are logged and skipped (not silently dropped).
"""

import logging
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

SUPPORTED_EFFECTS = {
    "label_add",
    "escalate",
    "reject",
    "degrade_entity",
    "recover_entity",
}


def map_effect(
    *,
    db: Session,
    effect_type: str,
    target_type: str,
    target_id: str,
    params: Dict[str, Any],
    ecosystem_id: int,
) -> Optional[Dict[str, Any]]:
    """Map a single verdict effect to an internal action descriptor.

    Returns an action dict for the enforcement service, or None if the
    effect type is unsupported.
    """
    if effect_type not in SUPPORTED_EFFECTS:
        logger.warning("Unsupported Osprey effect_type '%s' for ecosystem %d", effect_type, ecosystem_id)
        return None

    if effect_type == "label_add":
        return {
            "action": "label_add",
            "target_type": target_type,
            "target_id": target_id,
            "label": params.get("label", "unknown"),
            "ecosystem_id": ecosystem_id,
        }

    if effect_type == "escalate":
        return {
            "action": "escalate",
            "target_type": target_type,
            "target_id": target_id,
            "reason": params.get("reason", "Osprey escalation"),
            "ecosystem_id": ecosystem_id,
        }

    if effect_type == "reject":
        return {
            "action": "reject",
            "target_type": target_type,
            "target_id": target_id,
            "message": params.get("message", "Operation blocked by policy"),
            "ecosystem_id": ecosystem_id,
        }

    if effect_type == "degrade_entity":
        return {
            "action": "degrade_entity",
            "target_type": target_type,
            "target_id": target_id,
            "reason": params.get("reason", "Osprey degradation directive"),
            "ecosystem_id": ecosystem_id,
        }

    if effect_type == "recover_entity":
        return {
            "action": "recover_entity",
            "target_type": target_type,
            "target_id": target_id,
            "reason": params.get("reason", "Osprey recovery directive"),
            "ecosystem_id": ecosystem_id,
        }

    return None
