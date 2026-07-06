"""
Activity Control API

Lightweight endpoints to surface effective activity gating decisions to the UI.

This does NOT modify schema; it reads:
- ecosystems.settings.activity_control (system default in ecosystem 1, overridden per ecosystem)
- Ecosystem.is_active
- Agent.enabled
- Conversation.execution_paused

and returns the effective allow/deny decisions per category.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from modules.api.auth import current_active_user
from modules.api.access import require_ecosystem_membership_or_superuser
from modules.api.dependencies import get_current_ecosystem_id
from modules.database import get_db
from modules.models import Ecosystem, User
from modules.activity_control.gates import check_activity_allowed

router = APIRouter(prefix="/activity-control", tags=["activity-control"])


@router.get("/effective")
def get_effective_activity_control(
    agent_id: Optional[int] = None,
    conversation_id: Optional[int] = None,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Return effective allow/deny decisions for all supported categories.
    """
    categories = [
        "interactive_chat",
        "autonomous_tasks",
        "agent_to_agent",
        "inbound_email",
        "mcp_tool_calls",
    ]

    decisions: Dict[str, Any] = {}
    for c in categories:
        d = check_activity_allowed(
            db,
            ecosystem_id=ecosystem_id,
            category=c,  # type: ignore[arg-type]
            agent_id=agent_id,
            conversation_id=conversation_id,
        )
        decisions[c] = {
            "allowed": bool(d.allowed),
            "scope": d.scope,
            "reason": d.reason,
            "effective_mode": d.effective_mode,
        }

    return {
        "ecosystem_id": ecosystem_id,
        "agent_id": agent_id,
        "conversation_id": conversation_id,
        "decisions": decisions,
    }


