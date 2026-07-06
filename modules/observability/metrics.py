# modules/observability/metrics.py
from prometheus_client import Counter, Histogram, Summary, Gauge, REGISTRY, CONTENT_TYPE_LATEST, generate_latest
from time import perf_counter
from contextlib import contextmanager
from starlette.responses import Response
from typing import Optional, Dict, Any

# Default buckets; can be overridden via config at boot.
_LAT_BUCKETS = (0.05, 0.1, 0.25, 0.5, 1, 2, 5)

LLM_REQUESTS = Counter("lf_llm_requests_total", "LLM requests", ["ecosystem_id","provider","model","status"])
LLM_LATENCY  = Histogram("lf_llm_latency_seconds", "LLM latency", ["ecosystem_id","provider","model"], buckets=_LAT_BUCKETS)
TOKENS_USED  = Summary("lf_llm_tokens_used", "Tokens per request", ["ecosystem_id","provider","model","kind"])

# Circuit breaker metrics
CIRCUIT_BREAKER_STATE = Gauge(
    "lf_circuit_breaker_state",
    "Circuit breaker state (0=closed, 1=half_open, 2=open)",
    ["provider", "model"]
)
CIRCUIT_BREAKER_TRANSITIONS = Counter(
    "lf_circuit_breaker_transitions_total",
    "Circuit breaker state transitions",
    ["provider", "model", "from_state", "to_state"]
)
CIRCUIT_BREAKER_TRIPS = Counter(
    "lf_circuit_breaker_trips_total",
    "Circuit breaker trips (transitions to open)",
    ["provider", "model", "reason"]
)

TOOL_CALLS   = Counter("lf_tool_calls_total", "Tool calls", ["ecosystem_id","tool_name","status"])
TOOL_LATENCY = Histogram("lf_tool_latency_seconds", "Tool latency", ["ecosystem_id","tool_name"], buckets=_LAT_BUCKETS)

AGENT_RUNS   = Counter("lf_agent_runs_total", "Agent invocations", ["ecosystem_id","status"])
AGENT_LATENCY= Histogram("lf_agent_latency_seconds", "Agent latency", ["ecosystem_id"], buckets=_LAT_BUCKETS)

# Rate limiting metrics
RATE_LIMIT_CHECKS = Counter(
    "lf_rate_limit_checks_total",
    "Total rate limit checks",
    ["ecosystem_id", "limiter_type", "tier", "result"]  # result: allowed, blocked
)
RATE_LIMIT_BLOCKED = Counter(
    "lf_rate_limit_blocked_total",
    "Rate limit blocks",
    ["ecosystem_id", "limiter_type", "tier", "limit_type"]  # limit_type: minute, hour, day
)
RATE_LIMIT_USAGE = Histogram(
    "lf_rate_limit_usage_ratio",
    "Rate limit usage as ratio of limit (0.0-1.0+)",
    ["ecosystem_id", "limiter_type", "tier"],
    buckets=(0.1, 0.25, 0.5, 0.75, 0.9, 0.95, 1.0, 1.1, 1.5, 2.0)
)

# Gate metrics per ecosystem (config-driven)
_ENABLED = True
_DISABLED_ECOS: set[str] = set()

def boot_metrics(config: Dict[str, Any]):
    global _ENABLED, _DISABLED_ECOS
    obs = (config.get("observability", {}) or {})
    _ENABLED = bool(obs.get("metrics_enabled", True))
    _DISABLED_ECOS = set(str(x) for x in obs.get("metrics_disabled_ecosystems", []))
    buckets = obs.get("latency_buckets")
    if buckets:
        # NOTE: Prometheus client histograms can't be reconfigured after creation;
        # for MVP we accept static buckets; for overrides, create a second set.
        pass

def _enabled(ecosystem_id: int) -> bool:
    return _ENABLED and (str(ecosystem_id) not in _DISABLED_ECOS)

@contextmanager
def observe_llm(ecosystem_id: int, provider: str, model: str):
    """Context manager for LLM operation metrics."""
    start = perf_counter()
    status = "ok"
    try:
        yield
    except Exception:
        status = "error"
        raise
    finally:
        if _enabled(ecosystem_id):
            LLM_REQUESTS.labels(str(ecosystem_id), provider, model, status).inc()
            LLM_LATENCY.labels(str(ecosystem_id), provider, model).observe(perf_counter() - start)

def record_tokens(ecosystem_id: int, provider: str, model: str, prompt: Optional[int]=None, completion: Optional[int]=None):
    if not _enabled(ecosystem_id): return
    if prompt is not None:
        TOKENS_USED.labels(str(ecosystem_id), provider, model, "prompt").observe(prompt)
    if completion is not None:
        TOKENS_USED.labels(str(ecosystem_id), provider, model, "completion").observe(completion)
    if prompt is not None or completion is not None:
        total = (prompt or 0) + (completion or 0)
        TOKENS_USED.labels(str(ecosystem_id), provider, model, "total").observe(total)

@contextmanager
def observe_tool(ecosystem_id: int, tool_name: str):
    """Context manager for tool operation metrics."""
    start = perf_counter()
    status = "ok"
    try:
        yield
    except Exception:
        status = "error"
        raise
    finally:
        if _enabled(ecosystem_id):
            TOOL_CALLS.labels(str(ecosystem_id), tool_name, status).inc()
            TOOL_LATENCY.labels(str(ecosystem_id), tool_name).observe(perf_counter() - start)

@contextmanager
def observe_agent(ecosystem_id: int):
    """Context manager for agent operation metrics."""
    start = perf_counter()
    status = "ok"
    try:
        yield
    except Exception:
        status = "error"
        raise
    finally:
        if _enabled(ecosystem_id):
            AGENT_RUNS.labels(str(ecosystem_id), status).inc()
            AGENT_LATENCY.labels(str(ecosystem_id), status).observe(perf_counter() - start)

def record_rate_limit_check(
    ecosystem_id: int,
    limiter_type: str,
    tier: str,
    allowed: bool,
    current_count: int = 0,
    limit: int = 0,
    blocked_limit_type: Optional[str] = None,
):
    """
    Record a rate limit check result.

    Args:
        ecosystem_id: Ecosystem ID
        limiter_type: Type of rate limiter (global, mcp, auth, external_agent)
        tier: Rate limit tier (internal, registered, guest, anonymous, authenticated)
        allowed: Whether the request was allowed
        current_count: Current request count
        limit: The limit that was checked against
        blocked_limit_type: If blocked, what type of limit (minute, hour, day)
    """
    if not _enabled(ecosystem_id):
        return

    result = "allowed" if allowed else "blocked"
    RATE_LIMIT_CHECKS.labels(str(ecosystem_id), limiter_type, tier, result).inc()

    if not allowed and blocked_limit_type:
        RATE_LIMIT_BLOCKED.labels(str(ecosystem_id), limiter_type, tier, blocked_limit_type).inc()

    if limit > 0:
        usage_ratio = current_count / limit
        RATE_LIMIT_USAGE.labels(str(ecosystem_id), limiter_type, tier).observe(usage_ratio)


def record_circuit_breaker_state(
    provider: str,
    model: str,
    state: str,
    previous_state: Optional[str] = None,
    trip_reason: Optional[str] = None,
):
    """
    Record circuit breaker state and transitions.

    Args:
        provider: Provider name (openai, anthropic, etc.)
        model: Model name or "*" for provider-level
        state: New state (closed, half_open, open)
        previous_state: Previous state if this is a transition
        trip_reason: Reason for trip if transitioning to open
    """
    # Map state to numeric value for gauge
    state_map = {"closed": 0, "half_open": 1, "open": 2}
    state_value = state_map.get(state, 0)

    CIRCUIT_BREAKER_STATE.labels(provider, model).set(state_value)

    # Record transition if previous state provided
    if previous_state and previous_state != state:
        CIRCUIT_BREAKER_TRANSITIONS.labels(
            provider, model, previous_state, state
        ).inc()

    # Record trip if transitioning to open
    if state == "open" and trip_reason:
        # Normalize reason to category for cardinality control
        reason_category = _normalize_trip_reason(trip_reason)
        CIRCUIT_BREAKER_TRIPS.labels(provider, model, reason_category).inc()


def _normalize_trip_reason(reason: str) -> str:
    """Normalize trip reason to a category for metric cardinality control."""
    reason_lower = reason.lower()
    if "rate" in reason_lower and "limit" in reason_lower:
        return "rate_limited"
    elif "auth" in reason_lower or "401" in reason_lower or "403" in reason_lower:
        return "auth_failure"
    elif "timeout" in reason_lower:
        return "timeout"
    elif "consecutive" in reason_lower and "fail" in reason_lower:
        return "consecutive_failures"
    elif "error" in reason_lower:
        return "error"
    else:
        return "other"


def metrics_endpoint():
    return Response(generate_latest(REGISTRY), media_type=CONTENT_TYPE_LATEST)