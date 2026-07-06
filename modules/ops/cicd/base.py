from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional


@dataclass(frozen=True)
class CiCdTriggerResult:
    ok: bool
    status_code: int
    message: str
    data: Optional[Dict[str, Any]] = None


class CiCdTriggerProvider:
    def provider_name(self) -> str:
        raise NotImplementedError

    def trigger(self, payload: Dict[str, Any]) -> CiCdTriggerResult:
        raise NotImplementedError


