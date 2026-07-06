"""
Voice Metrics Collector

Collects metrics from VoiceSession and PhoneMessage tables for
voice chat and SMS/MMS activity tracking.

Also includes:
- Circuit breaker health status
- Sidecar latency metrics
- Provider health indicators
"""

import logging
from typing import Dict, Any
from datetime import datetime, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from modules.services.metrics.base import BaseMetricsCollector

logger = logging.getLogger(__name__)


class VoiceMetricsCollector(BaseMetricsCollector):
    """
    Collector for voice and phone messaging metrics.

    Tracks:
    - Voice session counts by status
    - Average session duration
    - Phone message counts by direction
    """

    def collect(self, time_range: str = "24h") -> Dict[str, Any]:
        """
        Collect voice and phone messaging metrics.

        Args:
            time_range: Time window for temporal metrics

        Returns:
            Dictionary with voice and phone metrics
        """
        from modules.models import VoiceSession, PhoneMessage

        cutoff = self._cutoff_for_window(time_range)

        # Voice session counts by status
        voice_sessions_total = self._safe_count(
            "voice_sessions_total",
            lambda: self.db.query(VoiceSession).count()
        )

        voice_sessions_active = self._safe_count(
            "voice_sessions_active",
            lambda: self.db.query(VoiceSession).filter(
                VoiceSession.status == "active"
            ).count()
        )

        voice_sessions_ended = self._safe_count(
            "voice_sessions_ended",
            lambda: self.db.query(VoiceSession).filter(
                VoiceSession.status == "ended"
            ).count()
        )

        voice_sessions_failed = self._safe_count(
            "voice_sessions_failed",
            lambda: self.db.query(VoiceSession).filter(
                VoiceSession.status == "failed"
            ).count()
        )

        voice_sessions_expired = self._safe_count(
            "voice_sessions_expired",
            lambda: self.db.query(VoiceSession).filter(
                VoiceSession.status == "expired"
            ).count()
        )

        # Sessions in time window
        voice_sessions_recent = self._safe_count(
            "voice_sessions_recent",
            lambda: self.db.query(VoiceSession).filter(
                VoiceSession.created_at >= cutoff
            ).count()
        )

        # Average session duration (only for ended sessions with duration)
        avg_session_duration_sec = self._safe_float(
            "avg_session_duration_sec",
            lambda: self.db.query(func.avg(VoiceSession.duration_seconds)).filter(
                VoiceSession.duration_seconds.isnot(None),
                VoiceSession.status == "ended"
            ).scalar(),
            default=0.0
        )

        # Phone message counts
        phone_messages_total = self._safe_count(
            "phone_messages_total",
            lambda: self.db.query(PhoneMessage).count()
        )

        phone_messages_inbound = self._safe_count(
            "phone_messages_inbound",
            lambda: self.db.query(PhoneMessage).filter(
                PhoneMessage.direction == "inbound"
            ).count()
        )

        phone_messages_outbound = self._safe_count(
            "phone_messages_outbound",
            lambda: self.db.query(PhoneMessage).filter(
                PhoneMessage.direction == "outbound"
            ).count()
        )

        # Recent phone messages
        phone_messages_recent = self._safe_count(
            "phone_messages_recent",
            lambda: self.db.query(PhoneMessage).filter(
                PhoneMessage.created_at >= cutoff
            ).count()
        )

        # Phone message status breakdown
        phone_messages_delivered = self._safe_count(
            "phone_messages_delivered",
            lambda: self.db.query(PhoneMessage).filter(
                PhoneMessage.status == "delivered"
            ).count()
        )

        phone_messages_failed = self._safe_count(
            "phone_messages_failed",
            lambda: self.db.query(PhoneMessage).filter(
                PhoneMessage.status == "failed"
            ).count()
        )

        # Circuit breaker and provider health
        circuit_health = self._collect_circuit_breaker_health()
        sidecar_metrics = self._collect_sidecar_metrics()

        return {
            "voice_sessions_total": voice_sessions_total,
            "voice_sessions_active": voice_sessions_active,
            "voice_sessions_ended": voice_sessions_ended,
            "voice_sessions_failed": voice_sessions_failed,
            "voice_sessions_expired": voice_sessions_expired,
            "voice_sessions_recent": voice_sessions_recent,
            "avg_session_duration_sec": round(avg_session_duration_sec, 1),
            "phone_messages_total": phone_messages_total,
            "phone_messages_inbound": phone_messages_inbound,
            "phone_messages_outbound": phone_messages_outbound,
            "phone_messages_recent": phone_messages_recent,
            "phone_messages_delivered": phone_messages_delivered,
            "phone_messages_failed": phone_messages_failed,
            # Circuit breaker health
            "circuit_breakers": circuit_health.get("circuits", {}),
            "all_circuits_healthy": circuit_health.get("all_healthy", True),
            # Sidecar latency metrics
            "sidecar_tts_avg_latency_ms": sidecar_metrics.get("tts_avg_latency_ms"),
            "sidecar_stt_avg_latency_ms": sidecar_metrics.get("stt_avg_latency_ms"),
            "sidecar_tts_success_rate": sidecar_metrics.get("tts_success_rate"),
            "sidecar_stt_success_rate": sidecar_metrics.get("stt_success_rate"),
            "time_range": time_range,
            "collected_at": datetime.now(timezone.utc).isoformat(),
        }

    def _collect_circuit_breaker_health(self) -> Dict[str, Any]:
        """Collect circuit breaker states for voice providers."""
        try:
            from modules.voice.resilience import VoiceCircuitBreaker

            circuit_states = VoiceCircuitBreaker.get_all_states()
            circuits = {}
            all_healthy = True

            for name, state in circuit_states.items():
                is_healthy = state.get("state") == "closed"
                if not is_healthy:
                    all_healthy = False

                circuits[name] = {
                    "state": state.get("state", "unknown"),
                    "failure_count": state.get("failure_count", 0),
                    "healthy": is_healthy,
                }

            return {
                "circuits": circuits,
                "all_healthy": all_healthy,
            }
        except Exception as e:
            logger.debug(f"Could not collect circuit breaker health: {e}")
            return {"circuits": {}, "all_healthy": True}

    def _collect_sidecar_metrics(self) -> Dict[str, Any]:
        """Collect sidecar operation metrics."""
        try:
            from modules.services.voice_sidecar_client import SidecarMetrics

            metrics = SidecarMetrics.get_instance().get_all_metrics()
            operations = metrics.get("operations", {})

            result = {}

            # TTS metrics
            tts_data = operations.get("tts", {})
            if tts_data.get("total_calls", 0) > 0:
                result["tts_avg_latency_ms"] = tts_data.get("latency", {}).get("avg_ms")
                result["tts_success_rate"] = round(tts_data.get("success_rate", 0), 1)

            # STT metrics
            stt_data = operations.get("stt", {})
            if stt_data.get("total_calls", 0) > 0:
                result["stt_avg_latency_ms"] = stt_data.get("latency", {}).get("avg_ms")
                result["stt_success_rate"] = round(stt_data.get("success_rate", 0), 1)

            return result
        except Exception as e:
            logger.debug(f"Could not collect sidecar metrics: {e}")
            return {}

    def get_public_metrics(self, full_metrics: Dict[str, Any]) -> Dict[str, Any]:
        """
        Filter to public-safe voice metrics.

        All voice/phone metrics are counts and rates, safe for public display.
        """
        return {
            "voiceSessions": full_metrics.get("voice_sessions_total", 0),
            "voiceSessionsActive": full_metrics.get("voice_sessions_active", 0),
            "voiceSessionsEnded": full_metrics.get("voice_sessions_ended", 0),
            "avgSessionDurationSec": full_metrics.get("avg_session_duration_sec", 0.0),
            "phoneMessages": full_metrics.get("phone_messages_total", 0),
            "phoneMessagesInbound": full_metrics.get("phone_messages_inbound", 0),
            "phoneMessagesOutbound": full_metrics.get("phone_messages_outbound", 0),
            # Voice infrastructure health
            "voiceInfrastructureHealthy": full_metrics.get("all_circuits_healthy", True),
            "voiceTtsLatencyMs": full_metrics.get("sidecar_tts_avg_latency_ms"),
            "voiceSttLatencyMs": full_metrics.get("sidecar_stt_avg_latency_ms"),
            "voiceTtsSuccessRate": full_metrics.get("sidecar_tts_success_rate"),
            "voiceSttSuccessRate": full_metrics.get("sidecar_stt_success_rate"),
        }
