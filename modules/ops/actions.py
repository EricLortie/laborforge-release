from __future__ import annotations

import secrets
import time
from dataclasses import dataclass
from typing import Any, Dict, Optional


@dataclass
class PendingAction:
    action_id: str
    action_type: str
    payload: Dict[str, Any]
    created_at: float
    requires_confirmation: bool
    confirmation_token: str


class PendingActionStore:
    """
    In-memory pending action store with TTL.

    This is good enough for the initial rollout (VM/dev). For HA deployments,
    this should move to Redis or a DB table.
    """

    def __init__(self, ttl_seconds: int = 300):
        self.ttl_seconds = ttl_seconds
        self._actions: Dict[str, PendingAction] = {}

    def _gc(self) -> None:
        now = time.time()
        expired = [k for k, v in self._actions.items() if now - v.created_at > self.ttl_seconds]
        for k in expired:
            self._actions.pop(k, None)

    def create(self, action_type: str, payload: Dict[str, Any], requires_confirmation: bool) -> PendingAction:
        self._gc()
        action_id = secrets.token_urlsafe(16)
        token = secrets.token_urlsafe(16) if requires_confirmation else ""
        action = PendingAction(
            action_id=action_id,
            action_type=action_type,
            payload=payload,
            created_at=time.time(),
            requires_confirmation=requires_confirmation,
            confirmation_token=token,
        )
        self._actions[action_id] = action
        return action

    def get(self, action_id: str) -> Optional[PendingAction]:
        self._gc()
        return self._actions.get(action_id)

    def consume(self, action_id: str) -> Optional[PendingAction]:
        self._gc()
        return self._actions.pop(action_id, None)


