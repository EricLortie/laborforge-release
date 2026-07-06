"""
Voice protection status service.

The admin analytics endpoint
``GET /api/admin/analytics/ecosystem/{id}/voice-protection``
(modules/api/admin.py) has imported ``get_voice_protection_service`` from this
module since the endpoint was written — but the module never existed, so the
endpoint 500'd on every call. It now reports the live state of the voice
session limiter (modules/voice/voice_limits.py): resolved tier limits,
today's ecosystem/platform minute usage, active sessions, and the circuit
breakers guarding the sidecar.

Read-only: enforcement lives in VoiceSessionGuard, not here.
"""
import logging
from typing import Any, Dict

logger = logging.getLogger(__name__)


class VoiceProtectionService:
    """Operator-facing snapshot of voice rate limiting + provider health."""

    def __init__(self, ecosystem_id: int):
        self.ecosystem_id = ecosystem_id

    def get_protection_status(self) -> Dict[str, Any]:
        from modules.database import SessionLocal
        from modules.voice.voice_limits import voice_usage_snapshot

        db = SessionLocal()
        try:
            status = voice_usage_snapshot(db, self.ecosystem_id)
        finally:
            db.close()

        status["circuit_breakers"] = self._circuit_states()
        return status

    @staticmethod
    def _circuit_states() -> Dict[str, Any]:
        try:
            from modules.voice.resilience import VoiceCircuitBreaker

            return VoiceCircuitBreaker.get_all_states()
        except Exception:
            logger.debug("Could not collect voice circuit breaker states", exc_info=True)
            return {}


def get_voice_protection_service(ecosystem_id: int) -> VoiceProtectionService:
    """Factory matching the signature modules/api/admin.py has always imported."""
    return VoiceProtectionService(ecosystem_id)
