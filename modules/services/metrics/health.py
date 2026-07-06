"""
Health Metrics Collector

Collects metrics from ProviderHealthMetrics, ProviderCircuitBreaker,
and DegradationState tables for platform health monitoring.
"""

import logging
from typing import Dict, Any
from datetime import datetime, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from modules.services.metrics.base import BaseMetricsCollector

logger = logging.getLogger(__name__)


class HealthMetricsCollector(BaseMetricsCollector):
    """
    Collector for provider health and degradation metrics.

    Tracks:
    - Provider health metrics (success rates, latency)
    - Circuit breaker states
    - Degradation states for agents and ecosystems
    """

    def collect(self, time_range: str = "24h") -> Dict[str, Any]:
        """
        Collect health and degradation metrics.

        Args:
            time_range: Time window for temporal metrics

        Returns:
            Dictionary with health, circuit breaker, and degradation metrics
        """
        from modules.models import (
            ProviderHealthMetrics, ProviderCircuitBreaker, DegradationState
        )

        cutoff = self._cutoff_for_window(time_range)

        # Get unique providers from health metrics
        providers_total = self._safe_count(
            "providers_total",
            lambda: self.db.query(
                func.count(func.distinct(ProviderHealthMetrics.provider))
            ).scalar() or 0
        )

        # Recent health metric windows
        health_windows_total = self._safe_count(
            "health_windows_total",
            lambda: self.db.query(ProviderHealthMetrics).count()
        )

        health_windows_recent = self._safe_count(
            "health_windows_recent",
            lambda: self.db.query(ProviderHealthMetrics).filter(
                ProviderHealthMetrics.window_start >= cutoff
            ).count()
        )

        # Aggregate call metrics from recent windows
        recent_metrics = None
        try:
            recent_metrics = self.db.query(
                func.sum(ProviderHealthMetrics.total_calls).label("total_calls"),
                func.sum(ProviderHealthMetrics.successful_calls).label("successful_calls"),
                func.sum(ProviderHealthMetrics.failed_calls).label("failed_calls"),
                func.sum(ProviderHealthMetrics.rate_limited_calls).label("rate_limited_calls"),
                func.sum(ProviderHealthMetrics.auth_error_calls).label("auth_error_calls"),
                func.avg(ProviderHealthMetrics.avg_latency_ms).label("avg_latency_ms"),
                func.max(ProviderHealthMetrics.max_latency_ms).label("max_latency_ms"),
                func.avg(ProviderHealthMetrics.p95_latency_ms).label("p95_latency_ms"),
            ).filter(
                ProviderHealthMetrics.window_start >= cutoff
            ).first()
        except Exception as e:
            logger.warning(f"Failed to get aggregated health metrics: {e}")
            self.db.rollback()

        total_calls = int(recent_metrics.total_calls or 0) if recent_metrics else 0
        successful_calls = int(recent_metrics.successful_calls or 0) if recent_metrics else 0
        failed_calls = int(recent_metrics.failed_calls or 0) if recent_metrics else 0
        rate_limited_calls = int(recent_metrics.rate_limited_calls or 0) if recent_metrics else 0
        auth_error_calls = int(recent_metrics.auth_error_calls or 0) if recent_metrics else 0
        avg_latency_ms = float(recent_metrics.avg_latency_ms or 0) if recent_metrics else 0.0
        max_latency_ms = float(recent_metrics.max_latency_ms or 0) if recent_metrics else 0.0
        p95_latency_ms = float(recent_metrics.p95_latency_ms or 0) if recent_metrics else 0.0

        # Success rate
        avg_success_rate = self._calculate_rate(successful_calls, total_calls)

        # Circuit breaker metrics
        circuit_breakers_total = self._safe_count(
            "circuit_breakers_total",
            lambda: self.db.query(ProviderCircuitBreaker).count()
        )

        circuit_breakers_closed = self._safe_count(
            "circuit_breakers_closed",
            lambda: self.db.query(ProviderCircuitBreaker).filter(
                ProviderCircuitBreaker.state == "closed"
            ).count()
        )

        circuit_breakers_open = self._safe_count(
            "circuit_breakers_open",
            lambda: self.db.query(ProviderCircuitBreaker).filter(
                ProviderCircuitBreaker.state == "open"
            ).count()
        )

        circuit_breakers_half_open = self._safe_count(
            "circuit_breakers_half_open",
            lambda: self.db.query(ProviderCircuitBreaker).filter(
                ProviderCircuitBreaker.state == "half_open"
            ).count()
        )

        # Healthy providers: those with closed circuit breakers OR no circuit breaker
        # (no circuit breaker means no failures have occurred = healthy)
        providers_unhealthy = circuit_breakers_open + circuit_breakers_half_open
        providers_healthy = max(0, providers_total - providers_unhealthy)

        # Degradation state metrics
        degradation_states_total = self._safe_count(
            "degradation_states_total",
            lambda: self.db.query(DegradationState).count()
        )

        # Degradation by status
        degradation_healthy = self._safe_count(
            "degradation_healthy",
            lambda: self.db.query(DegradationState).filter(
                DegradationState.status == "healthy"
            ).count()
        )

        degradation_degraded = self._safe_count(
            "degradation_degraded",
            lambda: self.db.query(DegradationState).filter(
                DegradationState.status == "degraded"
            ).count()
        )

        degradation_disabled = self._safe_count(
            "degradation_disabled",
            lambda: self.db.query(DegradationState).filter(
                DegradationState.status == "disabled"
            ).count()
        )

        degradation_maintenance = self._safe_count(
            "degradation_maintenance",
            lambda: self.db.query(DegradationState).filter(
                DegradationState.status == "maintenance"
            ).count()
        )

        # Degradation by scope
        degraded_agents = self._safe_count(
            "degraded_agents",
            lambda: self.db.query(DegradationState).filter(
                DegradationState.scope == "agent",
                DegradationState.status.in_(["degraded", "disabled", "maintenance"])
            ).count()
        )

        degraded_ecosystems = self._safe_count(
            "degraded_ecosystems",
            lambda: self.db.query(DegradationState).filter(
                DegradationState.scope == "ecosystem",
                DegradationState.status.in_(["degraded", "disabled", "maintenance"])
            ).count()
        )

        # Provider-specific breakdown
        provider_health: Dict[str, Dict[str, Any]] = {}
        try:
            provider_metrics = self.db.query(
                ProviderHealthMetrics.provider,
                func.sum(ProviderHealthMetrics.total_calls).label("total"),
                func.sum(ProviderHealthMetrics.successful_calls).label("success"),
                func.avg(ProviderHealthMetrics.avg_latency_ms).label("latency"),
            ).filter(
                ProviderHealthMetrics.window_start >= cutoff
            ).group_by(ProviderHealthMetrics.provider).all()

            for provider, total, success, latency in provider_metrics:
                if provider:
                    provider_health[provider] = {
                        "total_calls": int(total or 0),
                        "successful_calls": int(success or 0),
                        "success_rate": self._calculate_rate(int(success or 0), int(total or 0)),
                        "avg_latency_ms": round(float(latency or 0), 1),
                    }
        except Exception as e:
            logger.warning(f"Failed to get per-provider health: {e}")
            self.db.rollback()

        return {
            "providers_total": providers_total,
            "providers_healthy": providers_healthy,
            "health_windows_total": health_windows_total,
            "health_windows_recent": health_windows_recent,
            "total_calls": total_calls,
            "successful_calls": successful_calls,
            "failed_calls": failed_calls,
            "rate_limited_calls": rate_limited_calls,
            "auth_error_calls": auth_error_calls,
            "avg_success_rate": avg_success_rate,
            "avg_latency_ms": round(avg_latency_ms, 1),
            "max_latency_ms": round(max_latency_ms, 1),
            "p95_latency_ms": round(p95_latency_ms, 1),
            "circuit_breakers_total": circuit_breakers_total,
            "circuit_breakers_closed": circuit_breakers_closed,
            "circuit_breakers_open": circuit_breakers_open,
            "circuit_breakers_half_open": circuit_breakers_half_open,
            "degradation_states_total": degradation_states_total,
            "degradation_healthy": degradation_healthy,
            "degradation_degraded": degradation_degraded,
            "degradation_disabled": degradation_disabled,
            "degradation_maintenance": degradation_maintenance,
            "degraded_agents": degraded_agents,
            "degraded_ecosystems": degraded_ecosystems,
            "provider_health": provider_health,
            "time_range": time_range,
            "collected_at": datetime.now(timezone.utc).isoformat(),
        }

    def get_public_metrics(self, full_metrics: Dict[str, Any]) -> Dict[str, Any]:
        """
        Filter to public-safe health metrics.

        Shows aggregate health status without provider-specific details.
        """
        return {
            "providersTotal": full_metrics.get("providers_total", 0),
            "providersHealthy": full_metrics.get("providers_healthy", 0),
            "circuitBreakersOpen": full_metrics.get("circuit_breakers_open", 0),
            "avgSuccessRate": full_metrics.get("avg_success_rate", 0.0),
            "avgLatencyMs": full_metrics.get("avg_latency_ms", 0.0),
            "degradedAgents": full_metrics.get("degraded_agents", 0),
            "degradedEcosystems": full_metrics.get("degraded_ecosystems", 0),
        }
