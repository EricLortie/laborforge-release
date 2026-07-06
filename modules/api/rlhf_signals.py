# modules/api/rlhf_signals.py

import os
import json
from typing import List
from fastapi import APIRouter, HTTPException, status, Depends, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.models import RLHFSignal, User, UserEcosystemMembership
from modules.api.auth import current_active_user
from modules.api.access import require_ecosystem_membership_or_superuser, require_ecosystem_membership
from modules.api.dependencies import get_ecosystem_id_from_header

router = APIRouter(prefix="/signals", tags=["rlhf-signals"])

class SignalIn(BaseModel):
    agent_id: str
    task_type: str
    approved: bool
    ecosystem_id: int | None = None

class SignalOut(BaseModel):
    id: int
    agent_id: str
    task_type: str
    approved: bool
    ecosystem_id: int | None
    timestamp: str

    model_config = ConfigDict(from_attributes=True)


def _ensure_file():
    """
    Make sure SIGNALS_PATH exists and contains valid JSON (an array).
    If it's missing, empty, or corrupted, initialize it to [].
    """
    dirpath = os.path.dirname(SIGNALS_PATH)
    if dirpath and not os.path.isdir(dirpath):
        os.makedirs(dirpath, exist_ok=True)

    if not os.path.isfile(SIGNALS_PATH):
        with open(SIGNALS_PATH, "w", encoding="utf-8") as f:
            json.dump([], f)
        return

    # If file exists but is empty or invalid JSON, reinitialize it
    try:
        with open(SIGNALS_PATH, "r", encoding="utf-8") as f:
            content = f.read()
            if not content.strip():
                raise ValueError("empty")
            data = json.loads(content)
            if not isinstance(data, list):
                raise ValueError("wrong type")
    except (ValueError, json.JSONDecodeError):
        with open(SIGNALS_PATH, "w", encoding="utf-8") as f:
            json.dump([], f)

@router.get("", response_model=List[SignalOut], summary="List all RLHF signals for current ecosystem")
def list_signals(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id_from_header),
    user: User = Depends(current_active_user),
):
    require_ecosystem_membership(db, user, ecosystem_id)
    signals = db.query(RLHFSignal).filter(RLHFSignal.ecosystem_id == ecosystem_id).order_by(RLHFSignal.id).all()
    return signals

@router.post("", status_code=status.HTTP_201_CREATED, response_model=SignalOut, summary="Add a new RLHF signal")
def add_signal(
    s: SignalIn,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id_from_header),
    user: User = Depends(current_active_user),
):
    require_ecosystem_membership(db, user, ecosystem_id)
    signal = RLHFSignal(
        agent_id=s.agent_id,
        task_type=s.task_type,
        approved=s.approved,
        ecosystem_id=ecosystem_id
    )
    db.add(signal)
    db.commit()
    db.refresh(signal)
    return signal
