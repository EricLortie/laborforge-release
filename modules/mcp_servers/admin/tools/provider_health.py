"""
Provider Health and Remediation Tools Mixin

Provides MCP tools for monitoring and managing LLM provider health:
- Provider health status
- Model availability checking
- Provider remediation
- Rate limit monitoring

Extracted from AdminServer for maintainability.
"""

import logging
from typing import Any, Dict, Optional, List
from datetime import datetime, timedelta, timezone

from modules.mcp_servers._framework import mcp_tool


def _gather_recent_latency_stats(
    *,
    provider: str,
    model: Optional[str],
    window_minutes: int = 30,
) -> Optional[Dict[str, Any]]:
    """Pull aggregate latency / failure stats from ``provider_call_attempts``.

    Used by ``diagnose_provider_issue`` to surface the "every call is timing
    out at the ceiling, but transient classification keeps the circuit
    breaker closed and the diagnoser reports healthy" failure mode. The
    ``ProviderHealthService.get_health_score`` view derives from circuit
    state, not raw call attempts — so it misses this entirely.

    Returns a dict with keys ``attempts``, ``avg_ms``, ``max_ms``,
    ``failure_rate`` (0.0–1.0), or None if the lookup fails / table is
    unreachable / no data in window. Best-effort; the diagnoser falls
    back to its prior behavior on any error.
    """
    try:
        from sqlalchemy import and_, case, func

        from modules.database import SessionLocal
        from modules.models import ProviderCallAttempt
    except Exception:
        return None

    cutoff = datetime.now(timezone.utc) - timedelta(minutes=window_minutes)

    db = SessionLocal()
    try:
        filters = [
            ProviderCallAttempt.provider == provider,
            ProviderCallAttempt.created_at >= cutoff,
        ]
        if model:
            filters.append(ProviderCallAttempt.model_name == model)

        row = (
            db.query(
                func.count(ProviderCallAttempt.id).label("attempts"),
                func.avg(ProviderCallAttempt.latency_ms).label("avg_ms"),
                func.max(ProviderCallAttempt.latency_ms).label("max_ms"),
                func.sum(
                    case(
                        (ProviderCallAttempt.status == "failed", 1),
                        else_=0,
                    )
                ).label("failures"),
            )
            .filter(and_(*filters))
            .one()
        )

        attempts = int(row.attempts or 0)
        if attempts == 0:
            return None

        avg_ms = float(row.avg_ms) if row.avg_ms is not None else None
        max_ms = float(row.max_ms) if row.max_ms is not None else None
        failures = int(row.failures or 0)
        failure_rate = failures / attempts if attempts > 0 else 0.0

        return {
            "attempts": attempts,
            "avg_ms": avg_ms,
            "max_ms": max_ms,
            "failures": failures,
            "failure_rate": failure_rate,
            "window_minutes": window_minutes,
        }
    finally:
        try:
            db.rollback()
        except Exception:
            pass
        db.close()

logger = logging.getLogger(__name__)


class ProviderHealthToolsMixin:
    """
    Mixin providing provider health and remediation tools.
    
    Tools:
        - get_provider_health_status
        - check_model_availability
        - run_provider_remediation
        - get_rate_limit_status
    """

    # ========================================================================
    # PROVIDER HEALTH AND REMEDIATION TOOLS
    # ========================================================================

    @mcp_tool()
    async def get_provider_health_status(
        self,
        provider: Optional[str] = None,
        window_minutes: int = 15,
    ) -> Dict[str, Any]:
        """
        Get health status for LLM providers.

        Returns health scores, error rates, and circuit breaker states for
        configured providers. Use this to understand which providers are
        healthy and which may need attention.

        Args:
            provider: Optional specific provider to check (e.g., "openrouter", "openai")
            window_minutes: Time window for metrics (default 15 minutes)

        Returns:
            Dictionary with health status for providers
        """
        try:
            from modules.services.provider_health_service import ProviderHealthService

            service = ProviderHealthService()

            if provider:
                # Get health for specific provider
                score = service.get_health_score(
                    provider=provider,
                    window_minutes=window_minutes,
                )
                circuit = service.get_circuit_state(provider)

                return {
                    "success": True,
                    "provider": provider,
                    "health": {
                        "score": score.score,
                        "is_healthy": score.is_healthy,
                        "success_rate": score.success_rate,
                        "error_rate": score.error_rate,
                        "avg_latency_ms": score.avg_latency_ms,
                        "total_calls": score.total_calls_in_window,
                        "circuit_state": score.circuit_state.value,
                    },
                    "circuit": {
                        "state": circuit.state.value,
                        "failure_count": circuit.failure_count,
                        "consecutive_failures": circuit.consecutive_failures,
                        "last_failure_at": circuit.last_failure_at.isoformat() if circuit.last_failure_at else None,
                        "last_error_type": circuit.last_error_type,
                        "can_attempt_recovery": circuit.can_attempt_recovery,
                    },
                }
            else:
                # Get health for all providers with recent activity
                all_scores = service.get_all_health_scores(window_minutes=window_minutes)
                open_circuits = service.get_open_circuits()

                providers_health = {}
                for score in all_scores:
                    key = f"{score.provider}/{score.model}" if score.model else score.provider
                    providers_health[key] = {
                        "score": score.score,
                        "is_healthy": score.is_healthy,
                        "success_rate": score.success_rate,
                        "error_rate": score.error_rate,
                        "total_calls": score.total_calls_in_window,
                        "circuit_state": score.circuit_state.value,
                    }

                return {
                    "success": True,
                    "window_minutes": window_minutes,
                    "total_providers": len(providers_health),
                    "healthy_count": sum(1 for h in providers_health.values() if h["is_healthy"]),
                    "unhealthy_count": sum(1 for h in providers_health.values() if not h["is_healthy"]),
                    "open_circuits": len(open_circuits),
                    "providers": providers_health,
                }

        except ImportError:
            return {
                "success": False,
                "error": "Provider health service not available (tables may not exist yet)",
            }
        except Exception as e:
            logger.error(f"Failed to get provider health status: {e}")
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool()
    async def get_open_circuits(self) -> Dict[str, Any]:
        """
        Get all circuit breakers that are currently open or half-open.

        Open circuits indicate providers that are temporarily disabled due to
        failures. Half-open circuits are testing recovery.

        Returns:
            List of open/half-open circuits with details
        """
        try:
            from modules.services.provider_health_service import ProviderHealthService

            service = ProviderHealthService()
            circuits = service.get_open_circuits()

            return {
                "success": True,
                "total_open": len(circuits),
                "circuits": [
                    {
                        "provider": c.provider,
                        "model": c.model,
                        "ecosystem_id": c.ecosystem_id,
                        "state": c.state.value,
                        "failure_count": c.failure_count,
                        "consecutive_failures": c.consecutive_failures,
                        "last_failure_at": c.last_failure_at.isoformat() if c.last_failure_at else None,
                        "opened_at": c.opened_at.isoformat() if c.opened_at else None,
                        "recovery_timeout_seconds": c.recovery_timeout_seconds,
                        "can_attempt_recovery": c.can_attempt_recovery,
                        "last_error_type": c.last_error_type,
                        "last_error_message": c.last_error_message[:200] if c.last_error_message else None,
                    }
                    for c in circuits
                ],
            }

        except ImportError:
            return {
                "success": False,
                "error": "Provider health service not available",
            }
        except Exception as e:
            logger.error(f"Failed to get open circuits: {e}")
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool()
    async def get_provider_incidents(
        self,
        hours: int = 24,
    ) -> Dict[str, Any]:
        """
        Get recent provider incidents (circuit trips, rate limits, errors).

        Use this to understand what provider issues have occurred recently
        and identify patterns.

        Args:
            hours: How many hours to look back (default 24)

        Returns:
            List of recent incidents
        """
        try:
            from modules.services.provider_health_service import ProviderHealthService

            service = ProviderHealthService()
            incidents = service.get_provider_incidents(hours=hours)

            # Group by provider for summary
            by_provider = {}
            for incident in incidents:
                provider = incident["provider"]
                if provider not in by_provider:
                    by_provider[provider] = {
                        "total_incidents": 0,
                        "error_types": set(),
                        "models_affected": set(),
                    }
                by_provider[provider]["total_incidents"] += 1
                if incident.get("last_error_type"):
                    by_provider[provider]["error_types"].add(incident["last_error_type"])
                if incident.get("model"):
                    by_provider[provider]["models_affected"].add(incident["model"])

            # Convert sets to lists for JSON serialization
            for p in by_provider.values():
                p["error_types"] = list(p["error_types"])
                p["models_affected"] = list(p["models_affected"])

            return {
                "success": True,
                "hours": hours,
                "total_incidents": len(incidents),
                "by_provider": by_provider,
                "incidents": incidents[:50],  # Limit to most recent 50
            }

        except ImportError:
            return {
                "success": False,
                "error": "Provider health service not available",
            }
        except Exception as e:
            logger.error(f"Failed to get provider incidents: {e}")
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool()
    async def reset_provider_circuit(
        self,
        provider: str,
        model: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        reason: str = "Manual reset by system agent",
    ) -> Dict[str, Any]:
        """
        Manually reset a circuit breaker to closed state.

        Use this when you've confirmed that a provider issue has been resolved
        and want to immediately restore traffic to that provider.

        Args:
            provider: Provider name (e.g., "openrouter", "openai")
            model: Optional model name to reset specific model circuit
            ecosystem_id: Optional ecosystem ID for ecosystem-scoped circuit
            reason: Reason for the reset (for audit logging)

        Returns:
            Success status and new circuit state
        """
        try:
            from modules.services.provider_health_service import ProviderHealthService

            service = ProviderHealthService()

            # Get current state before reset
            before = service.get_circuit_state(provider, model, ecosystem_id)

            if before.state.value == "closed":
                return {
                    "success": True,
                    "message": f"Circuit for {provider}/{model or '*'} is already closed",
                    "state": "closed",
                    "action_taken": False,
                }

            # Reset the circuit
            success = service.reset_circuit(provider, model, ecosystem_id)

            if success:
                logger.info(
                    f"System agent reset circuit breaker: provider={provider}, "
                    f"model={model}, reason={reason}"
                )
                return {
                    "success": True,
                    "message": f"Circuit for {provider}/{model or '*'} reset to closed",
                    "previous_state": before.state.value,
                    "new_state": "closed",
                    "action_taken": True,
                    "reason": reason,
                }
            else:
                return {
                    "success": False,
                    "error": "Failed to reset circuit breaker",
                }

        except ImportError:
            return {
                "success": False,
                "error": "Provider health service not available",
            }
        except Exception as e:
            logger.error(f"Failed to reset provider circuit: {e}")
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool()
    async def diagnose_provider_issue(
        self,
        provider: str,
        model: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Diagnose provider issues and suggest remediation actions.

        Analyzes recent errors, health metrics, and circuit states to provide
        actionable recommendations for resolving provider issues.

        Args:
            provider: Provider name to diagnose
            model: Optional specific model to focus on

        Returns:
            Diagnosis report with recommendations
        """
        try:
            from modules.services.provider_health_service import ProviderHealthService
            from modules.database import SessionLocal

            service = ProviderHealthService()
            diagnosis = {
                "provider": provider,
                "model": model,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "findings": [],
                "recommendations": [],
                "severity": "unknown",
            }

            # Get current health
            health = service.get_health_score(provider, model)
            diagnosis["health_score"] = health.score
            diagnosis["circuit_state"] = health.circuit_state.value

            # Get circuit details
            circuit = service.get_circuit_state(provider, model)

            # Check for provider-level circuit
            provider_circuit = service.get_circuit_state(provider, model=None)

            # Analyze findings
            if provider_circuit.state.value == "open":
                diagnosis["findings"].append({
                    "type": "provider_circuit_open",
                    "severity": "high",
                    "message": f"Provider-level circuit is OPEN for {provider}",
                    "details": {
                        "failure_count": provider_circuit.failure_count,
                        "last_error": provider_circuit.last_error_type,
                        "opened_at": provider_circuit.opened_at.isoformat() if provider_circuit.opened_at else None,
                    },
                })
                diagnosis["severity"] = "high"
                diagnosis["recommendations"].append({
                    "action": "wait_for_recovery",
                    "message": f"Provider circuit will attempt recovery automatically. "
                               f"Can recover in: {provider_circuit.can_attempt_recovery}",
                })

            if circuit.state.value == "open" and model:
                diagnosis["findings"].append({
                    "type": "model_circuit_open",
                    "severity": "medium",
                    "message": f"Model-level circuit is OPEN for {provider}/{model}",
                    "details": {
                        "failure_count": circuit.failure_count,
                        "last_error": circuit.last_error_type,
                    },
                })
                if diagnosis["severity"] == "unknown":
                    diagnosis["severity"] = "medium"

            if health.error_rate > 0.5:
                diagnosis["findings"].append({
                    "type": "high_error_rate",
                    "severity": "high",
                    "message": f"Error rate is {health.error_rate:.1%} in the last 15 minutes",
                })
                if diagnosis["severity"] == "unknown":
                    diagnosis["severity"] = "high"

            # Check for rate limit patterns
            is_rate_limited, retry_after = service.is_rate_limited(provider, model)
            if is_rate_limited:
                diagnosis["findings"].append({
                    "type": "rate_limited",
                    "severity": "medium",
                    "message": f"Provider is rate limited, retry after {retry_after:.0f}s",
                })
                diagnosis["recommendations"].append({
                    "action": "wait",
                    "message": f"Wait {retry_after:.0f} seconds before retrying",
                    "retry_after_seconds": retry_after,
                })

            # Latency anomaly detection — pulls from provider_call_attempts
            # so a provider whose circuit hasn't tripped (e.g. every error is
            # classified as transient and retried) still surfaces as
            # unhealthy when actual call durations are anomalous. This is
            # the gap that hid the 2026-05-12 ollama-context bug: every call
            # timed out at the 300 s LiteLLM ceiling, no error rate signal
            # reached this diagnoser, and the report said "healthy."
            try:
                latency_stats = _gather_recent_latency_stats(
                    provider=provider,
                    model=model,
                    window_minutes=30,
                )
            except Exception as latency_err:
                logger.debug(
                    "Latency stats lookup failed for %s/%s: %s",
                    provider, model, latency_err,
                )
                latency_stats = None

            if latency_stats and latency_stats["attempts"] >= 3:
                avg_ms = latency_stats["avg_ms"]
                max_ms = latency_stats["max_ms"]
                failure_rate = latency_stats["failure_rate"]
                attempts = latency_stats["attempts"]
                # Threshold: 60 s avg latency is well above normal for any
                # text-generation call; once you cross 60 s the user-facing
                # workflow is already broken regardless of whether the call
                # technically completes. 30 s is a "watch this" threshold.
                if avg_ms is not None and avg_ms >= 60_000:
                    severity = "high" if avg_ms >= 120_000 else "medium"
                    diagnosis["findings"].append({
                        "type": "latency_anomaly",
                        "severity": severity,
                        "message": (
                            f"Average call latency is {avg_ms/1000:.1f}s "
                            f"across {attempts} recent attempts "
                            f"(max {max_ms/1000:.1f}s, failure rate "
                            f"{failure_rate:.0%}) — workflow timeouts likely"
                        ),
                        "details": {
                            "avg_latency_ms": avg_ms,
                            "max_latency_ms": max_ms,
                            "attempts": attempts,
                            "failure_rate": failure_rate,
                        },
                    })
                    if diagnosis["severity"] in ("unknown", "info"):
                        diagnosis["severity"] = severity
                    diagnosis["recommendations"].append({
                        "action": "investigate_latency",
                        "message": (
                            "Investigate provider-side latency: check model "
                            "context window, GPU memory pressure, network "
                            "path, and concurrent request load. For local "
                            "ollama: run `ollama ps` and verify the loaded "
                            "context_length matches what the app expects."
                        ),
                    })

                # Independent check: high failure ratio that didn't trip the
                # circuit (every failure was reclassified as transient).
                if failure_rate >= 0.5 and attempts >= 5:
                    diagnosis["findings"].append({
                        "type": "silent_failure_pattern",
                        "severity": "high",
                        "message": (
                            f"{failure_rate:.0%} of recent {attempts} attempts "
                            "failed but the circuit breaker did not open — "
                            "likely every failure classifies as transient"
                        ),
                        "details": {
                            "attempts": attempts,
                            "failure_rate": failure_rate,
                        },
                    })
                    if diagnosis["severity"] == "unknown":
                        diagnosis["severity"] = "high"
                    diagnosis["recommendations"].append({
                        "action": "review_transient_classifier",
                        "message": (
                            "Examine recent log_entries for the failure cause. "
                            "If the underlying error is genuinely transient "
                            "but persistent, the retry storm is wasting "
                            "worker capacity; consider intervention."
                        ),
                    })

            # Generate recommendations based on findings
            if circuit.last_error_type == "auth":
                diagnosis["recommendations"].append({
                    "action": "check_api_key",
                    "message": "Authentication error detected. Verify API key is valid and has sufficient permissions.",
                    "check": f"config/api_keys.yaml - verify {provider} key",
                })
                diagnosis["severity"] = "critical"

            if circuit.last_error_type == "rate_limited" and not is_rate_limited:
                diagnosis["recommendations"].append({
                    "action": "consider_reset",
                    "message": "Rate limit may have expired. Consider manually resetting the circuit.",
                    "tool": "reset_provider_circuit",
                })

            if len(diagnosis["findings"]) == 0:
                diagnosis["findings"].append({
                    "type": "healthy",
                    "severity": "info",
                    "message": f"No issues detected for {provider}/{model or '*'}",
                })
                diagnosis["severity"] = "healthy"
                diagnosis["recommendations"].append({
                    "action": "none_needed",
                    "message": "Provider appears healthy. No action required.",
                })

            return {
                "success": True,
                "diagnosis": diagnosis,
            }

        except ImportError:
            return {
                "success": False,
                "error": "Provider health service not available",
            }
        except Exception as e:
            logger.error(f"Failed to diagnose provider issue: {e}")
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool()
    async def get_schema_metadata(self) -> Dict[str, Any]:
        """
        Get database schema metadata for visualization.

        Returns comprehensive schema information including:
        - All tables with categorization (system vs ecosystem)
        - Column details for each table
        - Foreign key relationships
        - Summary statistics

        This is useful for understanding the data model,
        debugging queries, and documenting the system.

        Returns:
            Schema metadata with tables, relationships, and summary
        """
        try:
            from modules.database import SessionLocal
            from modules.services.schema_introspection_service import SchemaIntrospectionService

            db = SessionLocal()
            try:
                service = SchemaIntrospectionService(db)
                data = service.get_schema_metadata(include_columns=True)

                logger.info(
                    f"Schema metadata retrieved: {data['summary']['total_tables']} tables, "
                    f"{data['summary']['total_relationships']} relationships"
                )

                return {
                    "success": True,
                    **data
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to get schema metadata: {e}")
            return {
                "success": False,
                "error": str(e),
                "tables": [],
                "relationships": [],
                "summary": {
                    "total_tables": 0,
                    "system_tables": 0,
                    "ecosystem_tables": 0,
                    "total_relationships": 0,
                },
            }

    @mcp_tool()
    async def get_table_stats(
        self,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get row count statistics for all database tables.

        Args:
            ecosystem_id: Optional ecosystem ID to filter counts.
                         If provided, ecosystem-scoped tables will only
                         count rows belonging to that ecosystem.

        Returns:
            Row counts per table with totals and metadata
        """
        try:
            from modules.database import SessionLocal
            from modules.services.schema_introspection_service import SchemaIntrospectionService

            db = SessionLocal()
            try:
                service = SchemaIntrospectionService(db)
                data = service.get_table_stats(ecosystem_id=ecosystem_id)

                logger.info(
                    f"Table stats retrieved: {data['table_count']} tables, "
                    f"{data['total_rows']} total rows"
                    + (f" (ecosystem_id={ecosystem_id})" if ecosystem_id else "")
                )

                return {
                    "success": True,
                    **data
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to get table stats: {e}")
            return {
                "success": False,
                "error": str(e),
                "tables": {},
                "total_rows": 0,
                "table_count": 0,
                "ecosystem_scoped": ecosystem_id is not None,
                "ecosystem_id": ecosystem_id,
            }

    @mcp_tool()
    async def get_local_model_runtime_state(
        self,
        endpoint: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Report the actual runtime state of the host-local Ollama instance.

        Pulls live data from the Ollama HTTP API (``/api/ps`` for loaded
        models, ``/api/tags`` for the model library) and cross-references
        with the seeded ``ProviderModel`` catalog rows so an operator can
        spot drift between what the platform *thinks* a model offers and
        what Ollama *actually* loaded.

        This tool was missing on 2026-05-12 when the platform's pricing
        diagnoser reported ollama as "healthy" but every onboarding LLM
        call was timing out at 300 s. Root cause was Ollama silently
        auto-shrinking qwen2.5:14b's context window from 32 K → 4 K to
        fit available VRAM, leaving zero input budget after the platform's
        ``max_tokens=4096`` reservation. The platform's view of "what
        ollama is doing" was hollow — no tool surfaced ``context_length``
        from a live ``/api/ps`` probe.

        Args:
            endpoint: Override the Ollama HTTP endpoint. Defaults to
                ``LF_LOCAL_MODELS_ENDPOINT`` env or
                ``http://host.docker.internal:11434``.

        Returns:
            Dict with keys:
                - ``overlay_active``: whether the local-models overlay is on
                - ``endpoint``: the Ollama HTTP endpoint queried
                - ``reachable``: True if the API answered
                - ``loaded_models``: list of dicts per loaded model with
                  ``name``, ``size_bytes``, ``size_vram_bytes``, ``cpu_offload_pct``,
                  ``context_length``, ``parameter_size``, ``quantization``,
                  ``expires_at``
                - ``catalog_drift``: list of mismatches between live
                  ``context_length`` and the platform's seeded
                  ``ProviderModel.context_window`` per model — flagged
                  as ``severity`` based on the magnitude of the shrink
                - ``recommendations``: actionable next steps when drift
                  or unreachability is detected
        """
        import urllib.error
        import urllib.request

        try:
            from modules.local_models_overlay import (
                get_endpoint as _overlay_get_endpoint,
                is_local_mode_active as _overlay_is_active,
            )
        except Exception:
            _overlay_get_endpoint = lambda: "http://host.docker.internal:11434"  # noqa: E731
            _overlay_is_active = lambda: False  # noqa: E731

        # Use the DB-observable check, not the env var. The env var isn't
        # propagated into the api/worker containers where this tool runs,
        # so the prior ``is_enabled()`` call returned False on a platform
        # that was actually running on Ollama — making this diagnostic
        # silently lie about overlay state. ``is_local_mode_active``
        # queries persisted state (ProviderModel data_source rows) so it
        # reflects observable reality.
        overlay_active = bool(_overlay_is_active())
        resolved_endpoint = (endpoint or _overlay_get_endpoint()).rstrip("/")

        result: Dict[str, Any] = {
            "success": True,
            "overlay_active": overlay_active,
            "endpoint": resolved_endpoint,
            "reachable": False,
            "loaded_models": [],
            "catalog_drift": [],
            "recommendations": [],
        }

        # 1. Probe Ollama /api/ps for currently-loaded models.
        try:
            req = urllib.request.Request(
                f"{resolved_endpoint}/api/ps",
                headers={"Accept": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                import json as _json
                raw = resp.read().decode("utf-8", errors="replace")
                ps_data = _json.loads(raw) if raw else {}
            result["reachable"] = True
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            result["reachable"] = False
            result["error"] = (
                f"Could not reach Ollama at {resolved_endpoint}: {e}"
            )
            result["recommendations"].append(
                "Verify the Ollama process is running on the host and the "
                "endpoint URL is reachable from inside the container. "
                "On Windows/macOS the default `host.docker.internal` should "
                "resolve to the host; on Linux you may need to pass "
                "`--network=host` or set LF_LOCAL_MODELS_ENDPOINT explicitly."
            )
            return result
        except Exception as e:
            logger.warning(
                "get_local_model_runtime_state: unexpected error: %s", e
            )
            result["reachable"] = False
            result["error"] = f"Unexpected error querying Ollama: {e}"
            return result

        # 2. Normalize the /api/ps payload into a stable shape.
        loaded_models: List[Dict[str, Any]] = []
        for entry in ps_data.get("models", []) or []:
            size_total = int(entry.get("size") or 0)
            size_vram = int(entry.get("size_vram") or 0)
            cpu_offload_bytes = max(0, size_total - size_vram)
            cpu_offload_pct = (
                (cpu_offload_bytes / size_total * 100.0) if size_total else 0.0
            )
            details = entry.get("details") or {}
            loaded_models.append({
                "name": entry.get("name") or entry.get("model"),
                "size_bytes": size_total,
                "size_vram_bytes": size_vram,
                "cpu_offload_bytes": cpu_offload_bytes,
                "cpu_offload_pct": round(cpu_offload_pct, 1),
                "context_length": entry.get("context_length"),
                "parameter_size": details.get("parameter_size"),
                "quantization": details.get("quantization_level"),
                "family": details.get("family"),
                "expires_at": entry.get("expires_at"),
            })
        result["loaded_models"] = loaded_models

        # 3. Cross-reference with seeded ProviderModel catalog for drift.
        # Extract the plain int into a dict WHILE the session is open —
        # holding ORM rows across the `db.close()` boundary triggers
        # ``Instance not bound to a Session`` on attribute access below.
        by_model_seeded_ctx: Dict[str, Optional[int]] = {}
        try:
            from modules.database import SessionLocal
            from modules.models import ProviderModel

            db = SessionLocal()
            try:
                catalog_rows = (
                    db.query(ProviderModel)
                    .filter(ProviderModel.provider == "ollama")
                    .all()
                )
                # Read attribute values into plain Python objects HERE,
                # before db.close() detaches the ORM instances.
                by_model_seeded_ctx = {
                    row.model_id: row.context_window for row in catalog_rows
                }
            finally:
                try:
                    db.rollback()
                except Exception:
                    pass
                db.close()
        except Exception as e:
            logger.warning(
                "get_local_model_runtime_state: catalog lookup failed: %s", e
            )

        for live in loaded_models:
            model_name = live["name"] or ""
            seeded_ctx = by_model_seeded_ctx.get(model_name)
            live_ctx = live.get("context_length")
            if seeded_ctx is None or live_ctx is None:
                continue
            if live_ctx >= seeded_ctx:
                continue  # No shrink — catalog and runtime agree (or runtime has more)
            shrink_pct = 100.0 * (1.0 - (live_ctx / seeded_ctx))
            severity = (
                "high"
                if shrink_pct >= 50.0
                else "medium" if shrink_pct >= 25.0
                else "low"
            )
            result["catalog_drift"].append({
                "model": model_name,
                "live_context_length": live_ctx,
                "seeded_context_window": seeded_ctx,
                "shrink_pct": round(shrink_pct, 1),
                "severity": severity,
                "explanation": (
                    "Ollama auto-shrank the model's context window to fit "
                    "available VRAM. The platform's prompt_budget assumes "
                    f"{seeded_ctx} tokens of context, but Ollama loaded "
                    f"only {live_ctx}. Inputs sized to the seeded window "
                    "will be truncated or refused at call time."
                ),
            })

        if result["catalog_drift"]:
            result["recommendations"].append(
                "Override num_ctx via LF_LOCAL_MODELS_OLLAMA_NUM_CTX env var "
                "and ensure the seeded ProviderModel.context_window matches. "
                "See `local_models_overlay.apply_to_litellm_params` for the "
                "runtime pin and `ensure_local_provider_models` for the seed."
            )
        elif overlay_active and not loaded_models:
            result["recommendations"].append(
                "Local-models overlay is active but no model is currently "
                "loaded in Ollama. The next inference call will trigger a "
                "cold load (~30-60s). Consider warming a model with a "
                "lightweight `ollama run` call."
            )

        logger.info(
            "Local model runtime state: %d model(s) loaded, %d drift finding(s)",
            len(loaded_models),
            len(result["catalog_drift"]),
        )
        return result

    @mcp_tool()
    async def check_provider_credentials(
        self,
        ecosystem_id: Optional[int] = None,
        providers: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Probe configured external providers' credential endpoints and report
        authoritative state (auth validity, remaining balance/quota).

        Unlike ``get_provider_health_status``, which infers from accumulated
        internal call metrics, this tool asks each provider directly via
        their canonical auth/balance endpoint:

          * openrouter  -> /api/v1/credits (USD balance) + /api/v1/auth/key
          * elevenlabs  -> /v1/user/subscription (character quota + tier)
          * deepgram    -> /v1/projects (+ /v1/projects/{id}/balances)
          * brave       -> /res/v1/web/search (auth probe; no balance API)
          * openai      -> /v1/models (auth probe)
          * anthropic   -> /v1/models (auth probe)
          * google      -> /v1beta/models (auth probe)
          * huggingface -> /api/whoami-v2 (auth probe)
          * heygen      -> /v2/user/remaining_quota (credit-unit quota)

        Designed for operators debugging provider issues, and for the
        admin agent / integrity checks that need ground truth instead of
        circuit-breaker inference.

        Args:
            ecosystem_id: When set, probe the credential resolved for that
                tenant (cascades to admin if the tenant has no override).
                When omitted, probe the admin/platform credentials.
            providers: Optional list of provider names to restrict the
                probe to. When omitted, every provider in the sync probe
                registry is checked.

        Returns:
            ``{success, scope, ecosystem_id, providers_checked, summary,
              probes}`` where ``probes`` is keyed by provider and each entry
            carries ``known``, ``reachable``, ``auth_valid``, plus whichever
            of ``remaining_usd`` / ``quota_remaining`` etc. the provider
            exposes. ``summary`` aggregates counts for healthy / low /
            critical / auth-invalid / unknown.
        """
        from dataclasses import asdict
        try:
            from modules.services.provider_credit_service import (
                check_all_provider_credentials_sync,
                invalidate_sync_credit_cache,
            )
        except Exception as e:  # noqa: BLE001
            return {"success": False, "error": f"credit service unavailable: {e}"}

        # Invalidate first so the operator sees fresh data rather than a
        # 30-second stale snapshot — this tool is for active debugging.
        if providers:
            for p in providers:
                invalidate_sync_credit_cache(p, ecosystem_id=ecosystem_id)
        else:
            invalidate_sync_credit_cache(None, ecosystem_id=ecosystem_id)

        probes = check_all_provider_credentials_sync(
            ecosystem_id=ecosystem_id, providers=providers,
        )

        summary = {
            "healthy": 0,
            "low_balance": 0,
            "critical_balance": 0,
            "auth_invalid": 0,
            "unknown": 0,
        }
        out_probes: Dict[str, Any] = {}
        for name, probe in probes.items():
            entry = asdict(probe)
            entry["checked_at"] = (
                probe.checked_at.isoformat() if probe.checked_at else None
            )
            out_probes[name] = entry

            if not probe.known:
                summary["unknown"] += 1
                continue
            if probe.auth_valid is False:
                summary["auth_invalid"] += 1
                continue
            if probe.remaining_usd is not None:
                if probe.remaining_usd <= 1.0:
                    summary["critical_balance"] += 1
                elif probe.remaining_usd <= 5.0:
                    summary["low_balance"] += 1
                else:
                    summary["healthy"] += 1
            elif probe.quota_remaining is not None and probe.quota_limit is not None:
                # Rough generic threshold: <10% remaining = critical, <30% = low
                pct = probe.quota_remaining / max(probe.quota_limit, 1)
                if pct <= 0.10:
                    summary["critical_balance"] += 1
                elif pct <= 0.30:
                    summary["low_balance"] += 1
                else:
                    summary["healthy"] += 1
            else:
                # Reachable + auth_valid but no quota signal — still healthy
                summary["healthy"] += 1

        return {
            "success": True,
            "scope": "platform" if ecosystem_id is None else "ecosystem",
            "ecosystem_id": ecosystem_id,
            "providers_checked": list(probes.keys()),
            "summary": summary,
            "probes": out_probes,
        }

    @mcp_tool()
    async def recover_provider_circuits(
        self,
        provider: str,
        error_types: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Force a re-verification of open/half-open circuit breakers for a
        provider against the external credential probe, and close any that
        the probe disproves.

        This is the on-demand version of the every-2-minute beat task — use
        when you've just topped up credits / rotated a key / fixed an
        upstream issue and want to clear stuck circuits without waiting for
        the recovery cycle.

        Args:
            provider: Provider name (e.g. "openrouter").
            error_types: Which trip rationales to recover. Defaults to
                ``("budget", "auth")``. Pass ``["budget"]`` after a credit
                top-up, or ``["auth"]`` after rotating a credential.

        Returns:
            Structured summary from ``recheck_circuits_against_probe``
            with the probe verdict and the list of circuits that were
            closed.
        """
        try:
            from modules.database import SessionLocal
            from modules.services.provider_health_service import (
                ProviderHealthService,
            )
        except Exception as e:  # noqa: BLE001
            return {"success": False, "error": f"health service unavailable: {e}"}

        types = tuple(error_types) if error_types else ("budget", "auth")
        db = SessionLocal()
        try:
            service = ProviderHealthService()
            summary = service.recheck_circuits_against_probe(
                db, provider, error_types=types,
            )
            return {"success": True, **summary}
        except Exception as e:  # noqa: BLE001
            logger.error("recover_provider_circuits failed: %s", e, exc_info=True)
            return {"success": False, "error": str(e)}
        finally:
            db.close()

