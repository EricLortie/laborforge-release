"""
LLM Provider Health Monitoring API

Provides visibility into LLM provider health, circuit breaker states,
and active provider issues for the frontend monitoring dashboard.
"""
import logging
from typing import List, Optional
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel

from modules.api.auth import current_active_user
from modules.models import User
from modules.database import get_db

logger = logging.getLogger(__name__)

router = APIRouter()


# =============================================================================
# Response Models
# =============================================================================

class CircuitBreakerStatus(BaseModel):
    """Status of a single circuit breaker."""
    provider: str
    model: Optional[str]
    state: str  # closed, open, half_open
    failure_count: int
    consecutive_failures: int
    last_failure_at: Optional[str]
    opened_at: Optional[str]
    last_error_type: Optional[str]
    last_error_message: Optional[str]
    recovery_timeout_seconds: int
    can_attempt_recovery: bool


class ProviderHealthScore(BaseModel):
    """Health score for a provider."""
    provider: str
    model: Optional[str]
    score: float  # 0.0 to 1.0
    success_rate: float
    error_rate: float
    avg_latency_ms: Optional[float]
    circuit_state: str
    is_healthy: bool
    total_calls_in_window: int


class LLMHealthSummary(BaseModel):
    """Summary of overall LLM provider health."""
    overall_status: str  # healthy, degraded, unhealthy
    total_providers_tracked: int
    healthy_count: int
    degraded_count: int
    unhealthy_count: int
    open_circuits: List[CircuitBreakerStatus]
    health_scores: List[ProviderHealthScore]
    last_checked: str


class ProviderIncident(BaseModel):
    """A provider incident (circuit trip, rate limit, etc.)."""
    provider: str
    model: Optional[str]
    state: str
    failure_count: int
    last_failure_at: Optional[str]
    opened_at: Optional[str]
    last_error_type: Optional[str]
    last_error_message: Optional[str]
    trip_reason: Optional[str]


# =============================================================================
# Endpoints
# =============================================================================

@router.get("/llm-health", response_model=LLMHealthSummary)
async def get_llm_health(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    window_minutes: int = 60,
):
    """
    Get comprehensive LLM provider health status.

    This endpoint provides:
    - Overall health status (healthy/degraded/unhealthy)
    - Health scores for all tracked providers
    - List of open circuit breakers
    - Counts of healthy/degraded/unhealthy providers

    No superuser check - all authenticated users can see provider health.
    This is intentional since users need to know why their tasks are failing.
    """
    try:
        from modules.services.provider_health_service import (
            ProviderHealthService,
            CircuitState,
        )

        service = ProviderHealthService(db=db)

        # Get all health scores
        health_scores = service.get_all_health_scores(window_minutes=window_minutes)

        # Get open circuits
        open_circuits = service.get_open_circuits()

        # Categorize providers
        healthy_count = 0
        degraded_count = 0
        unhealthy_count = 0

        health_score_responses = []

        for score in health_scores:
            health_score_responses.append(ProviderHealthScore(
                provider=score.provider,
                model=score.model,
                score=round(score.score, 3),
                success_rate=round(score.success_rate, 3),
                error_rate=round(score.error_rate, 3),
                avg_latency_ms=round(score.avg_latency_ms, 1) if score.avg_latency_ms else None,
                circuit_state=score.circuit_state.value,
                is_healthy=score.is_healthy,
                total_calls_in_window=score.total_calls_in_window,
            ))

            if score.circuit_state == CircuitState.OPEN or score.score < 0.7:
                unhealthy_count += 1
            elif score.score < 0.9:
                degraded_count += 1
            else:
                healthy_count += 1

        # Build open circuit responses
        open_circuit_responses = []
        for circuit in open_circuits:
            open_circuit_responses.append(CircuitBreakerStatus(
                provider=circuit.provider,
                model=circuit.model,
                state=circuit.state.value,
                failure_count=circuit.failure_count,
                consecutive_failures=circuit.consecutive_failures,
                last_failure_at=circuit.last_failure_at.isoformat() if circuit.last_failure_at else None,
                opened_at=circuit.opened_at.isoformat() if circuit.opened_at else None,
                last_error_type=circuit.last_error_type,
                last_error_message=circuit.last_error_message[:200] if circuit.last_error_message else None,
                recovery_timeout_seconds=circuit.recovery_timeout_seconds,
                can_attempt_recovery=circuit.can_attempt_recovery,
            ))

        # Determine overall status
        if unhealthy_count > 0 or len(open_circuits) > 0:
            overall_status = "unhealthy"
        elif degraded_count > 0:
            overall_status = "degraded"
        else:
            overall_status = "healthy"

        return LLMHealthSummary(
            overall_status=overall_status,
            total_providers_tracked=len(health_scores),
            healthy_count=healthy_count,
            degraded_count=degraded_count,
            unhealthy_count=unhealthy_count,
            open_circuits=open_circuit_responses,
            health_scores=health_score_responses,
            last_checked=datetime.now(timezone.utc).isoformat(),
        )

    except ImportError:
        # Provider-health tables aren't present yet — we genuinely cannot
        # assess provider health, so report 'unknown', never 'healthy'. A
        # missing table is an absence of signal, not a clean bill. (Phase 1)
        return LLMHealthSummary(
            overall_status="unknown",
            total_providers_tracked=0,
            healthy_count=0,
            degraded_count=0,
            unhealthy_count=0,
            open_circuits=[],
            health_scores=[],
            last_checked=datetime.now(timezone.utc).isoformat(),
        )
    except Exception as e:
        logger.error(f"Error getting LLM health: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to get LLM health")


@router.get("/llm-health/incidents", response_model=List[ProviderIncident])
async def get_provider_incidents(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    hours: int = 24,
):
    """
    Get recent provider incidents (circuit trips, rate limits, etc.).

    Returns incidents from the last N hours.
    """
    try:
        from modules.services.provider_health_service import ProviderHealthService

        service = ProviderHealthService(db=db)
        incidents = service.get_provider_incidents(hours=hours)

        return [
            ProviderIncident(
                provider=i["provider"],
                model=i["model"],
                state=i["state"],
                failure_count=i["failure_count"],
                last_failure_at=i["last_failure_at"],
                opened_at=i["opened_at"],
                last_error_type=i["last_error_type"],
                last_error_message=i["last_error_message"][:200] if i["last_error_message"] else None,
                trip_reason=i["trip_reason"],
            )
            for i in incidents
        ]

    except ImportError:
        return []
    except Exception as e:
        logger.error(f"Error getting provider incidents: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to get incidents")


@router.post("/llm-health/circuits/{provider}/reset")
async def reset_provider_circuit(
    provider: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    model: Optional[str] = None,
):
    """
    Manually reset a circuit breaker for a provider.

    Superuser only - allows manual recovery of a tripped circuit.
    """
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Superuser access required")

    try:
        from modules.services.provider_health_service import ProviderHealthService

        service = ProviderHealthService(db=db)
        success = service.reset_circuit(provider=provider, model=model)

        if success:
            return {
                "success": True,
                "message": f"Circuit breaker reset for {provider}" + (f"/{model}" if model else ""),
            }
        else:
            return {
                "success": False,
                "message": "Failed to reset circuit breaker",
            }

    except Exception as e:
        logger.error(f"Error resetting circuit: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to reset circuit")


@router.get("/llm-health/quick")
async def get_llm_health_quick(
    db: Session = Depends(get_db),
):
    """
    Quick health check for LLM providers - no auth required.

    Returns minimal status info for health probes and status pages.
    This is a lightweight endpoint suitable for frequent polling.
    """
    try:
        from modules.services.provider_health_service import ProviderHealthService

        service = ProviderHealthService(db=db)
        open_circuits = service.get_open_circuits()

        if len(open_circuits) == 0:
            return {
                "status": "healthy",
                "open_circuits": 0,
            }
        else:
            return {
                "status": "degraded" if len(open_circuits) < 3 else "unhealthy",
                "open_circuits": len(open_circuits),
                "affected_providers": list(set(c.provider for c in open_circuits)),
            }

    except ImportError:
        # Tables missing = no signal = 'unknown', not a clean bill. (Phase 1)
        return {"status": "unknown", "open_circuits": 0}
    except Exception:
        return {"status": "unknown", "open_circuits": 0}
