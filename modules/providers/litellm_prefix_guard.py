"""
LiteLLM Prefix Guard and Priority Control

This module provides two critical functions for all LiteLLM calls:

1. PREFIX NORMALIZATION: Ensures model names are properly prefixed for LiteLLM
   (e.g., "meta-llama/Llama-3" -> "huggingface/meta-llama/Llama-3")

2. PRIORITY CONTROL: Applies the LLM Priority System to ALL LiteLLM calls,
   including those from ChatLiteLLM (LangChain). This ensures interactive
   chat (CRITICAL priority) always takes precedence over background tasks.

This is installed at module load time and wraps:
- litellm.completion / litellm.acompletion
- litellm.embedding / litellm.aembedding
- litellm.Router methods
- All paths that ChatLiteLLM uses internally

Without this guard, LangChain calls would bypass our priority system entirely.
"""

import functools
import inspect
import logging
import types
import threading
import asyncio
import time
import os
from contextlib import contextmanager
from typing import Dict, Any, Optional

import litellm  # type: ignore
from .credit_exhaustion_signals import (
    error_message_indicates_provider_credit_exhaustion,
)
from .model_normalizer import normalize_model_id

log = logging.getLogger(__name__)

# Proactive rate limiting for LLM providers
_proactive_rate_limiting_enabled = os.getenv("LLM_PROACTIVE_RATE_LIMITING", "true").lower() == "true"


def _get_rate_limiter():
    """Get the LLM rate limiter (lazy import to avoid circular deps)."""
    try:
        from modules.providers.llm_rate_limiter import get_llm_rate_limiter
        return get_llm_rate_limiter()
    except ImportError:
        log.debug("LLM rate limiter not available")
        return None


def _default_chat_slot_wait_seconds(provider_key: str) -> str:
    """Default door-wait (seconds) for a chat slot, scaled by backend class.

    Local/keyless backends (ollama / localai / lmstudio) serialize on a single GPU and run a call
    in ~tens of seconds, so a 60s door-wait makes a queued newcomer time out while the model is
    still working through the queue — defeating the deliberate "let ollama serialize, don't drop
    turns at the door" design. Give them the patient wait ``wait_for_llm_slot`` itself defaults to
    (300s); fast cloud providers keep the snappy 60s. Overridable via the env var below.
    """
    base = provider_key.split(":")[0].replace("_chat", "").strip().lower()
    try:
        from modules.providers.model_metadata import FREE_PROVIDERS
        if base in FREE_PROVIDERS:
            return "300"
    except Exception:
        pass
    return "60"


def _embedding_rate_limit_max_wait_seconds(
    provider_key: str,
    ecosystem_id: Optional[int],
) -> float:
    max_wait_env = (
        "LLM_EMBEDDING_RATE_LIMIT_MAX_WAIT_SECONDS"
        if provider_key.endswith(":embeddings")
        else "LLM_RATE_LIMIT_MAX_WAIT_SECONDS"
    )
    default_wait = "10" if provider_key.endswith(":embeddings") else _default_chat_slot_wait_seconds(provider_key)
    max_wait = float(os.getenv(max_wait_env, default_wait))
    if provider_key.endswith(":embeddings"):
        try:
            from modules.database import SessionLocal
            from modules.launch.convergence_policy import get_active_embedding_slot_wait_seconds

            db = SessionLocal()
            try:
                launch_wait = get_active_embedding_slot_wait_seconds(db, ecosystem_id)
            finally:
                db.close()
            if launch_wait is not None:
                max_wait = float(launch_wait)
        except Exception:
            pass
    return max_wait


def _get_ecosystem_id_from_context() -> Optional[int]:
    """
    Get ecosystem_id from the logging context if set.

    This allows per-ecosystem fair share queuing in the rate limiter.
    The context is set by graph_executor and other callers that know
    which ecosystem is making the LLM call.
    """
    try:
        from modules.log_handlers.json_formatter import CTX
        ecosystem_id = CTX.get("ecosystem_id")
        if ecosystem_id:
            val = ecosystem_id.get()
            if val is not None:
                return int(val)
    except Exception:
        pass
    return None


def _wait_for_rate_limit_slot(
    provider_key: str,
    timeout: float = 60.0,
    ecosystem_id: Optional[int] = None,
):
    """
    Wait for a rate limit slot using the existing wait_for_llm_slot function.
    Returns the result or raises TimeoutError.

    Args:
        provider_key: The provider name for rate limiting
        timeout: Maximum seconds to wait for a slot
        ecosystem_id: Optional ecosystem ID for per-ecosystem fair share queuing
    """
    try:
        from modules.providers.llm_rate_limiter import wait_for_llm_slot
        return wait_for_llm_slot(
            provider_key,
            timeout=timeout,
            poll_interval=2.0,
            ecosystem_id=ecosystem_id,
        )
    except ImportError:
        return None

# Simple circuit breaker for repeated auth failures (prevents log spam + hot loops)
_auth_failure_lock = threading.Lock()
_last_auth_failure_at: Dict[str, float] = {}
_last_auth_failure_logged_at: Dict[str, float] = {}
_auth_failure_cooldown_s = float(os.getenv("LLM_AUTH_FAILURE_COOLDOWN_SECONDS", "60"))

# Circuit breaker for provider-side credit/budget exhaustion (HTTP 402 /
# "insufficient credits"). Unlike the auth and rate-limit cooldowns, this one
# is keyed by BASE provider with any ":embeddings"/":images" modality suffix
# stripped: credits are account-wide, so an exhausted balance fails chat,
# embeddings and images alike. The DB-backed ProviderCircuitBreaker carries
# the long-horizon block (with recovery probes); this in-process cooldown is
# the fast path that stops every caller from re-paying a doomed provider
# round-trip per call. clear_circuit_breaker_state() (run after API-key
# import) clears it, so a freshly funded key is never masked.
#
# Shares ``_auth_failure_lock`` — like auth, budget state is provider-wide
# and the two are checked back-to-back in the wrappers.
_last_budget_failure_at: Dict[str, float] = {}
_last_budget_failure_logged_at: Dict[str, float] = {}
_budget_failure_cooldown_s = float(os.getenv("LLM_BUDGET_FAILURE_COOLDOWN_SECONDS", "60"))

# Similar circuit breaker for repeated rate limits (prevents log spam + hot
# loops). Stays at 30s by default — a real 429 means the upstream wants us
# off for a while.
_rate_limit_lock = threading.Lock()
_last_rate_limit_at: Dict[str, float] = {}
_last_rate_limit_logged_at: Dict[str, float] = {}
_rate_limit_cooldown_s = float(os.getenv("LLM_RATE_LIMIT_COOLDOWN_SECONDS", "30"))

# Separate short-cooldown for transient upstream errors (5xx, DNS hiccups,
# connection resets). These are not rate-limits — the upstream isn't telling
# us "back off for 30s," it's telling us "something glitched, try again."
# But a brief cooldown still helps: it coordinates a storm of concurrent
# callers (35 onboarding agents hitting a DNS hiccup at the same time
# shouldn't each independently retry for 7s — they'll all see the same
# failure). The default is 5s — short enough to not block normal traffic
# from a single isolated blip, long enough to absorb a sustained brownout
# without log-spamming the platform.
#
# Shares ``_rate_limit_lock`` because both cooldowns share the same
# bucket key and we never need to hold one without the other.
_last_transient_at: Dict[str, float] = {}
_last_transient_logged_at: Dict[str, float] = {}
_transient_cooldown_s = float(os.getenv("LLM_TRANSIENT_COOLDOWN_SECONDS", "5"))

# Transient retry behavior for background/automation calls (interactive chat should fail fast)
_transient_retry_attempts = int(os.getenv("LLM_TRANSIENT_RETRY_ATTEMPTS", "2"))
_transient_retry_initial_delay_s = float(os.getenv("LLM_TRANSIENT_RETRY_INITIAL_DELAY_SECONDS", "1"))
_transient_retry_max_delay_s = float(os.getenv("LLM_TRANSIENT_RETRY_MAX_DELAY_SECONDS", "8"))


def _is_rate_limit_guard_bypassed() -> bool:
    """
    Allow critical setup flows like reset/seed to bypass local rate-limit guard behavior.

    This disables:
    - local rate-limit cooldown short-circuiting
    - proactive waiting for a rate-limit slot
    - recording/logging provider cooldown state

    It does NOT make an upstream provider stop returning 429s. It simply ensures
    reset/seed paths fail fast per call instead of stalling the entire setup flow.
    """
    return os.getenv("LABORFORGE_BYPASS_LLM_RATE_LIMIT_GUARD", "").strip().lower() in ("1", "true", "yes")

def _infer_provider_key(kwargs: Dict[str, Any]) -> str:
    # Prefer explicit provider fields if present
    provider = kwargs.get("provider") or kwargs.get("custom_llm_provider")
    if isinstance(provider, str) and provider.strip():
        return provider.strip().lower()

    # Fallback: infer from model prefix
    model = kwargs.get("model")
    if isinstance(model, str) and "/" in model:
        return model.split("/", 1)[0].strip().lower()

    return "unknown"


def _infer_provider_bucket(kwargs: Dict[str, Any], target_name: str) -> str:
    """
    Split shared provider traffic into lighter-weight buckets so background
    embeddings do not consume the same local limiter state as chat/completions.

    Used for AUTH cooldown (a bad API key affects every model on the provider)
    and for the proactive rate-limiter slot (provider-wide concurrency).
    For PER-MODEL rate-limit cooldown, see ``_infer_rate_limit_bucket``.
    """
    provider_key = _infer_provider_key(kwargs)
    target_name = (target_name or "").strip().lower()
    model = str(kwargs.get("model") or "").strip().lower()

    if "embedding" in target_name or "embedding" in model:
        return f"{provider_key}:embeddings"
    if "image_generation" in target_name or "image" in target_name:
        return f"{provider_key}:images"
    return provider_key


def _infer_rate_limit_bucket(kwargs: Dict[str, Any], target_name: str) -> str:
    """
    Per-(provider, model) bucket for rate-limit cooldown.

    Why: aggregator providers like OpenRouter route different model ids to
    different upstream backends (AtlasCloud, AkashML, etc.) with their OWN
    rate limits. A 429 on ``openrouter/deepseek/deepseek-v4-flash`` (an
    upstream rate limit on AtlasCloud's free tier) does NOT mean
    ``openrouter/moonshotai/kimi-k2.6`` is rate limited too. Bucketing
    cooldown by ``provider:model`` instead of just ``provider`` keeps a
    single 429 from poisoning every other model on the same provider for
    30 seconds.

    Auth cooldown stays provider-wide via ``_infer_provider_bucket`` —
    a bad key fails every model on the provider, not just one.
    """
    provider_bucket = _infer_provider_bucket(kwargs, target_name)
    model = str(kwargs.get("model") or "").strip().lower()
    if not model:
        return f"{provider_bucket}::__no_model__"
    # Strip any provider prefix (e.g. "openrouter/foo/bar" -> "foo/bar")
    # so the bucket key is provider:model, not provider:provider/model.
    if "/" in model:
        head, _, rest = model.partition("/")
        if head == provider_bucket.split(":", 1)[0]:
            model = rest
    return f"{provider_bucket}::{model}"

def _should_short_circuit_auth_failure(provider_key: str) -> bool:
    now = time.time()
    last = _last_auth_failure_at.get(provider_key)
    return bool(last and (now - last) < _auth_failure_cooldown_s)


def provider_in_failover_state(provider_key: str) -> bool:
    """True if ``provider_key`` is currently in the auth (401) or budget (402)
    failure cooldown — i.e. the primary key is failing, so a donated-key pool
    (if any) should be consulted.

    Read-only over the in-process circuit state — no LLM, no network. This is
    the deterministic "primary failed" signal the donated-key failover in
    credential resolution keys off of (docs/architecture/DONATED_KEY_POOL.md).
    Rate-limit / transient cooldowns are deliberately excluded: those mean
    "retry the same key shortly", not "this key is broken".
    """
    now = time.time()
    auth_last = _last_auth_failure_at.get(provider_key)
    if auth_last and (now - auth_last) < _auth_failure_cooldown_s:
        return True
    budget_last = _last_budget_failure_at.get(_budget_bucket(provider_key))
    if budget_last and (now - budget_last) < _budget_failure_cooldown_s:
        return True
    return False

def _mark_auth_failure(provider_key: str):
    now = time.time()
    _last_auth_failure_at[provider_key] = now


def _maybe_mark_auth_failure(provider_key: str) -> bool:
    """
    Decide whether an observed auth failure should actually trip the local
    short-circuit guard.

    Same logic as PR #268's budget verify-before-trip: ask the provider's
    credential endpoint directly. If the live probe says auth is valid,
    the observed 401 was transient (load-balancer blip, momentary upstream
    outage, region-specific issue) and tripping the local guard would
    block legitimate traffic for 60s with no upside. If the probe
    corroborates the trip (key is genuinely rejected) OR if the probe
    can't run, preserve legacy behaviour and mark the failure.

    The probe is intentionally called WITHOUT ``_auth_failure_lock`` held —
    it makes a short HTTP call, and holding the lock around network I/O
    would stall every concurrent LLM call. Concurrent threads observing
    the same upstream failure all consult the same 30s cached probe
    result, so the worst case is a brief flurry of marks (idempotent).

    Returns True if the failure was marked, False if the probe disproved
    the trip rationale and the local guard stays cold.
    """
    # provider_key may be "openrouter" or "openrouter:embeddings" (or any
    # other ":suffix"). The credential probe operates on the base provider.
    base_provider = provider_key.split(":", 1)[0]

    try:
        from modules.services.provider_credit_service import (
            check_provider_balance_sync,
        )
        probe = check_provider_balance_sync(base_provider)
        if probe.known and probe.auth_valid is True:
            log.warning(
                "[AUTH_GUARD] Skipping auth-failure trip for %s: live "
                "credential probe shows the key is valid against the "
                "provider's auth-test endpoint. Treating the observed "
                "401 as a transient upstream issue rather than a real "
                "credential failure.",
                provider_key,
            )
            return False
        # probe.known=False (couldn't verify) OR probe.auth_valid=False
        # (corroborated) -> fall through and mark the failure.
    except Exception as e:  # noqa: BLE001 — never let verification break the trip path
        log.debug(
            "[AUTH_GUARD] Probe failed during auth-failure verification "
            "for %s: %s. Preserving legacy trip behaviour.",
            provider_key, e,
        )

    with _auth_failure_lock:
        _mark_auth_failure(provider_key)
    return True

def _log_auth_failure_once(provider_key: str, err: Exception):
    now = time.time()
    last_logged = _last_auth_failure_logged_at.get(provider_key)
    if last_logged and (now - last_logged) < _auth_failure_cooldown_s:
        return
    _last_auth_failure_logged_at[provider_key] = now
    log.error(
        "LLM authentication error for provider '%s' (cooldown %.0fs). Subsequent calls will fail fast until cooldown expires. Error: %s",
        provider_key,
        _auth_failure_cooldown_s,
        str(err),
        exc_info=True,
    )

# Upstream/router blips that surface as AuthenticationError but are NOT a real
# credential rejection — the API key is valid and a retry succeeds. Observed
# live 2026-06: OpenRouter's embeddings endpoint intermittently returns
# "No cookie auth credentials found" in a burst, then recovers. Without this
# carve-out a single such blip trips the 60s auth cooldown and fail-fasts
# EVERY embedding for that window (91 docs stored without embeddings on each
# prod_launch seed). These are routed to the transient (retry + short
# cooldown) path instead — see _is_transient_upstream_error.
_TRANSIENT_AUTH_BLIP_MARKERS = (
    "no cookie auth credentials found",
    # Deepseek's governance gate (reached via OpenRouter's routing to an
    # upstream provider) intermittently returns "Authentication Fails
    # (governor)" under load. Our OpenRouter key is valid and a retry — which
    # re-routes to another upstream provider — succeeds. Observed live on prod
    # 2026-06-16: a single such blip killed the first public chat turn after a
    # reseed because the retry classifier saw "AuthenticationError" and refused
    # to retry. The "(governor)" tag is the distinctive transient-governance
    # signature; a real invalid OpenRouter key fails earlier with a different
    # message ("No cookie auth credentials found" / "invalid api key").
    "(governor)",
)


def _is_transient_auth_blip(msg: str) -> bool:
    m = msg.lower()
    return any(marker in m for marker in _TRANSIENT_AUTH_BLIP_MARKERS)


def _is_auth_error(exc: Exception) -> bool:
    # LiteLLM raises litellm.AuthenticationError, but we avoid a hard dependency on class identity.
    name = exc.__class__.__name__.lower()
    msg = str(exc).lower()
    # A genuine AuthenticationError class can still wrap a transient upstream
    # blip (the key is valid; a retry works). Don't trip the 60s auth cooldown
    # for those — let them fall through to the transient/retry path.
    if _is_transient_auth_blip(msg):
        return False
    if "authenticationerror" in name:
        return True
    if "api key not valid" in msg or "invalid api key" in msg or "api_key_invalid" in msg:
        return True
    return False


def _is_budget_error(exc: Exception) -> bool:
    """Provider-side credit/budget exhaustion (402 / "insufficient credits")."""
    return error_message_indicates_provider_credit_exhaustion(str(exc))


def _budget_bucket(provider_key: str) -> str:
    """Budget cooldowns are provider-wide: strip any ':modality' suffix."""
    return provider_key.split(":", 1)[0]


def _should_short_circuit_budget(provider_key: str) -> bool:
    now = time.time()
    last = _last_budget_failure_at.get(_budget_bucket(provider_key))
    return bool(last and (now - last) < _budget_failure_cooldown_s)


def _mark_budget_failure(provider_key: str):
    _last_budget_failure_at[_budget_bucket(provider_key)] = time.time()


def _log_budget_failure_once(provider_key: str, err: Exception):
    now = time.time()
    bucket = _budget_bucket(provider_key)
    last_logged = _last_budget_failure_logged_at.get(bucket)
    if last_logged and (now - last_logged) < _budget_failure_cooldown_s:
        return
    _last_budget_failure_logged_at[bucket] = now
    log.error(
        "LLM provider '%s' reports credit/budget exhaustion (cooldown %.0fs). "
        "Subsequent calls fail fast into their degraded paths until the "
        "cooldown expires or a funded API key is imported. Error: %s",
        bucket,
        _budget_failure_cooldown_s,
        str(err),
    )


def _should_short_circuit_rate_limit(provider_key: str) -> bool:
    now = time.time()
    last = _last_rate_limit_at.get(provider_key)
    return bool(last and (now - last) < _rate_limit_cooldown_s)


def _mark_rate_limit(provider_key: str):
    now = time.time()
    _last_rate_limit_at[provider_key] = now


def _log_rate_limit_once(provider_key: str, err: Exception):
    now = time.time()
    last_logged = _last_rate_limit_logged_at.get(provider_key)
    if last_logged and (now - last_logged) < _rate_limit_cooldown_s:
        return
    _last_rate_limit_logged_at[provider_key] = now
    log.warning(
        "LLM provider '%s' rate limited by upstream (cooldown %.0fs). Error: %s",
        provider_key,
        _rate_limit_cooldown_s,
        str(err),
    )


def _should_short_circuit_transient(provider_key: str) -> bool:
    """Should this call fail fast because we recently saw a transient
    upstream error on the same bucket?

    Separate from the rate-limit short-circuit so the (longer) rate-limit
    cooldown isn't applied to transient blips, and so the log + audit
    trail accurately distinguishes "upstream told us to back off" from
    "we hit a transient hiccup and bounced."
    """
    now = time.time()
    last = _last_transient_at.get(provider_key)
    return bool(last and (now - last) < _transient_cooldown_s)


def _mark_transient(provider_key: str):
    now = time.time()
    _last_transient_at[provider_key] = now


def _log_transient_once(provider_key: str, err: Exception):
    now = time.time()
    last_logged = _last_transient_logged_at.get(provider_key)
    if last_logged and (now - last_logged) < _transient_cooldown_s:
        return
    _last_transient_logged_at[provider_key] = now
    log.warning(
        "LLM provider '%s' transient upstream error (cooldown %.0fs). "
        "Subsequent calls will retry with backoff. Error: %s",
        provider_key,
        _transient_cooldown_s,
        str(err),
    )


def _is_rate_limit_error(exc: Exception) -> bool:
    name = exc.__class__.__name__.lower()
    msg = str(exc).lower()
    if "ratelimit" in name:
        return True
    if "429" in msg or "rate limit" in msg or "rate-limited" in msg:
        return True
    return False


def _is_transient_upstream_error(exc: Exception) -> bool:
    """
    Best-effort classification for transient upstream errors that should
    retry quickly rather than enter the rate-limit cooldown.

    Covers:
      * Upstream 5xx (internal server error, service unavailable, bad
        gateway, gateway timeout).
      * Network-level failures from inside the container — DNS resolution
        failures (``EAI_AGAIN`` / ``EAI_NONAME`` after a host wakes from
        sleep, or transient resolver hiccups), connection refused /
        reset / aborted (the upstream socket layer bounced).
      * OpenRouter's "OpenrouterException ... temporary / retry" wording
        — kept for back-compat with whatever wraps upstream provider
        errors.

    Specifically NOT a rate-limit signal. A DNS hiccup at laptop wake-up
    fired through a 30-second rate-limit cooldown was the May 2026
    reset's "everything's degraded" cascade. Now we route it through
    the (much shorter) transient cooldown instead.
    """
    msg = str(exc).lower()

    # Upstream 5xx
    if "internal server error" in msg or " 500 " in msg:
        return True
    if "service unavailable" in msg or " 503 " in msg:
        return True
    if "bad gateway" in msg or " 502 " in msg:
        return True
    if "gateway timeout" in msg or " 504 " in msg:
        return True

    # Network-level (DNS, socket)
    # ``getaddrinfo`` returns these specific Python error strings on
    # resolution failure; the litellm wrapper preserves the message.
    if "temporary failure in name resolution" in msg:
        return True
    if "name or service not known" in msg:
        return True
    if "[errno -3]" in msg or "[errno -2]" in msg:  # EAI_AGAIN, EAI_NONAME
        return True
    if "no address associated with hostname" in msg:
        return True
    if "connection refused" in msg or "connection reset" in msg:
        return True
    if "connection aborted" in msg or "connection error" in msg:
        return True
    if "broken pipe" in msg or "remote end closed" in msg:
        return True

    # OpenRouter occasionally returns transient provider errors. Kept
    # below the explicit DNS/socket checks so a DNS failure wrapped in
    # OpenrouterException still matches the precise category first
    # (for clearer logs); falls back to this catch-all if not.
    if "openrouterexception" in msg and ("temporary" in msg or "retry" in msg):
        return True

    # Transient auth blips that surface as AuthenticationError but recover on
    # retry (e.g. OpenRouter "No cookie auth credentials found" on a burst).
    # _is_auth_error excludes these so they reach this path: route them through
    # the short transient cooldown + retry rather than the 60s auth disable.
    if _is_transient_auth_blip(msg):
        return True

    return False


def _calc_backoff(attempt: int) -> float:
    delay = _transient_retry_initial_delay_s * (2 ** max(0, attempt))
    return min(delay, _transient_retry_max_delay_s)

# Thread-safe installation state
_install_lock = threading.Lock()
_installed = False
_original_functions = {}  # Store original functions for restoration

# Priority control flag - can be disabled via environment variable
# Useful for testing or when running outside the main application
_priority_control_enabled = os.getenv("LLM_PRIORITY_CONTROL_ENABLED", "true").lower() == "true"


def _get_priority_semaphore():
    """Get the sync semaphore from priority system (lazy import to avoid circular deps)."""
    try:
        from modules.providers.llm_priority import get_current_priority
        from modules.providers.llm_concurrency import get_llm_semaphore_sync
        return get_llm_semaphore_sync, get_current_priority
    except ImportError:
        log.warning("Priority system not available, calls will proceed without priority control")
        return None, None


def _pool_failover_available(provider_key: str, ecosystem_id: Optional[int]) -> bool:
    """True when a healthy donated-key-pool failover key exists for this
    provider+ecosystem — in which case the auth/budget short-circuit is SKIPPED
    so the resolved donated key can actually serve (otherwise the guard fails the
    call fast on the primary's cooldown, blocking the very call that recovers the
    platform). See docs/architecture/DONATED_KEY_POOL.md.

    Lazy + fail-closed: any error returns False, so the guard's protection still
    applies when the pool subsystem is unavailable.

    A MISSING ecosystem context (None) is common for background/embedding calls
    that don't set CTX["ecosystem_id"] — those fall back to the PLATFORM (admin)
    pool via the canonical helper, so a platform donation still lets them serve
    instead of failing fast on the primary's cooldown. The bucket is normalized
    (``openrouter:embeddings`` → ``openrouter``) so modality-suffixed keys match.
    """
    try:
        from modules.services.provider_key_pool_service import (
            provider_served_by_donated_pool,
        )

        return provider_served_by_donated_pool(_budget_bucket(provider_key), ecosystem_id)
    except Exception:
        return False


def _is_cpu_pinned_local_embedding(target_name: str, kwargs: Dict[str, Any]) -> bool:
    """True for a local Ollama embedding call pinned to CPU (``num_gpu=0``).

    Such a call does NOT touch the GPU, so it must NOT acquire the GPU-bound
    priority semaphore (``LLM_SEMAPHORE_LIMIT``). Otherwise LOW-priority RAG
    embeddings starve behind the stream of CRITICAL/HIGH-priority chat
    completions under ``LLM_SEMAPHORE_LIMIT=1`` and time out
    (``SoftTimeLimitExceeded`` → ``process_document_for_rag`` hits the 1860s
    hard limit → content never finishes embedding → retrieval hit rate 0%).

    Bypassing the GPU semaphore is safe: these calls are still gated by the
    per-provider embedding rate-limiter (the ``<provider>:embeddings`` slot,
    acquired earlier in the wrapper) and by task-level embedding concurrency,
    and they run on CPU concurrently with — not contending against — the
    GPU-resident chat model (the CPU-pin design, see local_models_overlay.py).

    Gated on ``num_gpu == 0`` specifically: an operator who routes embeddings
    back onto the GPU (large-VRAM box, ``LF_LOCAL_MODELS_EMBED_NUM_GPU``) keeps
    the semaphore, since those DO contend for the GPU.
    """
    name = (target_name or "").lower()
    if "embedding" not in name:
        return False
    model = str(kwargs.get("model") or "").lower()
    if not (model.startswith("ollama/") or model.startswith("ollama_chat/")):
        return False
    try:
        return int(kwargs.get("num_gpu")) == 0
    except (TypeError, ValueError):
        return False


def _wrap_callable_sync(target, *, is_method: bool = False):
    """
    Return a wrapper that:
    1. Normalizes kwargs['model'] just-in-time (prefix guard)
    2. Applies priority-based concurrency control (if enabled)
    
    Works for synchronous functions or bound/unbound methods.
    """
    sig = inspect.signature(target)

    @functools.wraps(target)
    def wrapper(*args, **kwargs):
        target_name = getattr(target, "__name__", "")
        provider_key = _infer_provider_bucket(kwargs, target_name)
        # Per-model rate-limit bucket (see _infer_rate_limit_bucket docstring
        # for why this is split out from provider_key).
        rate_limit_key = _infer_rate_limit_bucket(kwargs, target_name)
        bypass_rate_limit_guard = _is_rate_limit_guard_bypassed()
        # Get ecosystem_id from context for per-ecosystem fair share queuing
        ecosystem_id = _get_ecosystem_id_from_context()

        with _auth_failure_lock:
            auth_short = _should_short_circuit_auth_failure(provider_key)
            budget_short = _should_short_circuit_budget(provider_key)
        # A healthy donated-key-pool failover key for this ecosystem+provider
        # means resolution hands back the donated key — this is NOT hammering a
        # dead provider, so skip the short-circuit that would otherwise block the
        # very call that recovers the platform (donated-key recovery path). The
        # pool lookup is cached + fail-closed, and is done OUTSIDE the lock.
        if (auth_short or budget_short) and _pool_failover_available(provider_key, ecosystem_id):
            auth_short = budget_short = False
        if auth_short:
            raise RuntimeError(
                f"LLM provider '{provider_key}' is temporarily disabled due to recent authentication failures. "
                f"Retry after {_auth_failure_cooldown_s:.0f}s."
            )
        if budget_short:
            raise RuntimeError(
                f"LLM provider '{_budget_bucket(provider_key)}' is in budget-exhaustion cooldown: "
                f"the provider recently returned 402 / insufficient credits. Failing fast for up to "
                f"{_budget_failure_cooldown_s:.0f}s; top up credits or import a funded API key to clear."
            )
        # For background work, fail fast during model cooldown to prevent hot loops.
        # Two separate short-circuits — rate-limit (real upstream 429) and
        # transient (DNS/5xx/connection hiccup) — with separate durations
        # and distinct messages so the caller (and the logs) can tell which.
        if not bypass_rate_limit_guard:
            with _rate_limit_lock:
                if _should_short_circuit_rate_limit(rate_limit_key):
                    raise RuntimeError(
                        f"LLM model '{rate_limit_key}' is temporarily rate limited. "
                        f"Retry after {_rate_limit_cooldown_s:.0f}s."
                    )
                if _should_short_circuit_transient(rate_limit_key):
                    raise RuntimeError(
                        f"LLM model '{rate_limit_key}' had a recent transient upstream error. "
                        f"Retry after {_transient_cooldown_s:.0f}s."
                    )

        # Proactive rate limiting: WAIT for a slot instead of failing immediately
        # This queues requests when limits are hit, rather than dropping them
        rate_limiter = _get_rate_limiter() if (_proactive_rate_limiting_enabled and not bypass_rate_limit_guard) else None
        slot_acquired = False
        if _proactive_rate_limiting_enabled and not bypass_rate_limit_guard:
            max_wait = _embedding_rate_limit_max_wait_seconds(provider_key, ecosystem_id)
            try:
                result = _wait_for_rate_limit_slot(
                    provider_key,
                    timeout=max_wait,
                    ecosystem_id=ecosystem_id,
                )
                if result:
                    slot_acquired = True
                    log.debug("RATE LIMITER: Acquired slot for '%s' (eco=%s, %d/%d concurrent)",
                             provider_key, ecosystem_id, result.concurrent_count, result.max_concurrent)
            except TimeoutError as e:
                log.warning("RATE LIMIT TIMEOUT: %s", str(e))
                raise RuntimeError(str(e))

        # 1. Normalize model prefix (existing behavior)
        before = kwargs.get("model")
        normalize_model_id(kwargs)
        after = kwargs.get("model")
        if before != after:
            log.info("PREFIX GUARD: '%s' -> '%s' (provider=%s, base_url=%s)",
                     before, after, kwargs.get("provider") or kwargs.get("custom_llm_provider"),
                     kwargs.get("base_url"))

        # Helper to handle errors and release rate limiter slot.
        #
        # The cooldown branches must remain mutually exclusive — a real
        # 429 enters the (longer) rate-limit cooldown; everything else
        # transient enters the (shorter) transient cooldown. Routing
        # transient errors through the rate-limit path is what produced
        # the May 2026 reset's "every ecosystem degraded" cascade from
        # a single DNS hiccup at laptop wake-up.
        def _handle_error(e: Exception):
            if _is_auth_error(e):
                # Verify-before-trip: only mark the local guard cold if the
                # live credential probe corroborates (or can't verify) the
                # failure. A transient 401 from an upstream blip shouldn't
                # block legitimate calls for the full cooldown.
                if _maybe_mark_auth_failure(provider_key):
                    with _auth_failure_lock:
                        _log_auth_failure_once(provider_key, e)
            if _is_budget_error(e):
                # Provider-side credit exhaustion: arm the provider-wide
                # budget cooldown so the NEXT call fails fast into its
                # degraded path instead of re-paying a doomed provider
                # round-trip. Checked before the rate-limit/transient
                # branches so a 402 phrased with overlapping vocabulary
                # can never land in a retryable cooldown bucket.
                with _auth_failure_lock:
                    _mark_budget_failure(provider_key)
                    _log_budget_failure_once(provider_key, e)
            elif _is_rate_limit_error(e):
                if not bypass_rate_limit_guard:
                    with _rate_limit_lock:
                        # Cool down the SPECIFIC model, not the whole provider.
                        # OpenRouter routes different models to different
                        # upstream backends with independent rate limits.
                        _mark_rate_limit(rate_limit_key)
                        _log_rate_limit_once(rate_limit_key, e)
                    if rate_limiter:
                        rate_limiter.record_rate_limit_error(provider_key, str(e))
            elif _is_transient_upstream_error(e):
                if not bypass_rate_limit_guard:
                    with _rate_limit_lock:
                        _mark_transient(rate_limit_key)
                        _log_transient_once(rate_limit_key, e)

        try:
            # 2. Apply priority control (NEW). A CPU-pinned local embedding
            # (num_gpu=0) does NOT use the GPU, so it skips the GPU-bound
            # semaphore entirely — otherwise LOW-priority RAG embeddings starve
            # behind chat under LLM_SEMAPHORE_LIMIT=1 and time out. Still gated
            # by the per-provider embedding rate-limiter above.
            if _priority_control_enabled and not _is_cpu_pinned_local_embedding(target_name, kwargs):
                get_semaphore, get_priority = _get_priority_semaphore()
                if get_semaphore is not None:
                    priority = get_priority()
                    log.debug("PRIORITY GUARD (sync): Acquiring slot with priority=%s", priority.name)
                    with get_semaphore(priority=priority):
                        # Retry transient upstream errors only for non-interactive priorities.
                        attempts = 0
                        max_attempts = 0
                        try:
                            from modules.providers.llm_priority import LLMPriority

                            if priority in (LLMPriority.NORMAL, LLMPriority.LOW, LLMPriority.DEFERRED):
                                max_attempts = max(0, _transient_retry_attempts)
                        except Exception:
                            max_attempts = 0

                        while True:
                            try:
                                return target(*args, **kwargs)
                            except Exception as e:
                                _handle_error(e)
                                # Budget errors are excluded even when their
                                # message overlaps retryable vocabulary — an
                                # exhausted account cannot succeed on retry.
                                if not _is_budget_error(e) and (
                                    _is_rate_limit_error(e) or _is_transient_upstream_error(e)
                                ):
                                    if attempts < max_attempts:
                                        delay = _calc_backoff(attempts)
                                        time.sleep(delay)
                                        attempts += 1
                                        continue
                                raise

            # Fallback: no priority control
            try:
                return target(*args, **kwargs)
            except Exception as e:
                _handle_error(e)
                raise
        finally:
            # Always release the rate limiter slot
            if slot_acquired and rate_limiter:
                rate_limiter.release_slot(provider_key, ecosystem_id)
                log.debug("RATE LIMITER: Released slot for '%s' (eco=%s)", provider_key, ecosystem_id)

    try:
        wrapper.__signature__ = sig
    except Exception:
        pass
    return wrapper


def _wrap_callable_async(target, *, is_method: bool = False):
    """
    Return an async wrapper that:
    1. Normalizes kwargs['model'] just-in-time (prefix guard)
    2. Applies priority-based concurrency control (if enabled)
    
    Works for async functions.
    """
    sig = inspect.signature(target)

    @functools.wraps(target)
    async def wrapper(*args, **kwargs):
        target_name = getattr(target, "__name__", "")
        provider_key = _infer_provider_bucket(kwargs, target_name)
        rate_limit_key = _infer_rate_limit_bucket(kwargs, target_name)
        bypass_rate_limit_guard = _is_rate_limit_guard_bypassed()
        # Get ecosystem_id from context for per-ecosystem fair share queuing
        ecosystem_id = _get_ecosystem_id_from_context()

        with _auth_failure_lock:
            auth_short = _should_short_circuit_auth_failure(provider_key)
            budget_short = _should_short_circuit_budget(provider_key)
        # A healthy donated-key-pool failover key for this ecosystem+provider
        # means resolution hands back the donated key — this is NOT hammering a
        # dead provider, so skip the short-circuit that would otherwise block the
        # very call that recovers the platform (donated-key recovery path). The
        # pool lookup is cached + fail-closed, and is done OUTSIDE the lock.
        if (auth_short or budget_short) and _pool_failover_available(provider_key, ecosystem_id):
            auth_short = budget_short = False
        if auth_short:
            raise RuntimeError(
                f"LLM provider '{provider_key}' is temporarily disabled due to recent authentication failures. "
                f"Retry after {_auth_failure_cooldown_s:.0f}s."
            )
        if budget_short:
            raise RuntimeError(
                f"LLM provider '{_budget_bucket(provider_key)}' is in budget-exhaustion cooldown: "
                f"the provider recently returned 402 / insufficient credits. Failing fast for up to "
                f"{_budget_failure_cooldown_s:.0f}s; top up credits or import a funded API key to clear."
            )
        # Two short-circuits — rate-limit (real upstream 429) and transient
        # (DNS/5xx/connection hiccup) — kept separate so the longer
        # rate-limit cooldown isn't applied to transient blips.
        if not bypass_rate_limit_guard:
            with _rate_limit_lock:
                if _should_short_circuit_rate_limit(rate_limit_key):
                    raise RuntimeError(
                        f"LLM model '{rate_limit_key}' is temporarily rate limited. "
                        f"Retry after {_rate_limit_cooldown_s:.0f}s."
                    )
                if _should_short_circuit_transient(rate_limit_key):
                    raise RuntimeError(
                        f"LLM model '{rate_limit_key}' had a recent transient upstream error. "
                        f"Retry after {_transient_cooldown_s:.0f}s."
                    )

        # Proactive rate limiting: WAIT for a slot instead of failing immediately
        # This queues requests when limits are hit, rather than dropping them
        rate_limiter = _get_rate_limiter() if (_proactive_rate_limiting_enabled and not bypass_rate_limit_guard) else None
        slot_acquired = False
        if _proactive_rate_limiting_enabled and not bypass_rate_limit_guard:
            max_wait = _embedding_rate_limit_max_wait_seconds(provider_key, ecosystem_id)
            try:
                result = _wait_for_rate_limit_slot(
                    provider_key,
                    timeout=max_wait,
                    ecosystem_id=ecosystem_id,
                )
                if result:
                    slot_acquired = True
                    log.debug("RATE LIMITER: Acquired slot for '%s' (eco=%s, %d/%d concurrent)",
                             provider_key, ecosystem_id, result.concurrent_count, result.max_concurrent)
            except TimeoutError as e:
                log.warning("RATE LIMIT TIMEOUT: %s", str(e))
                raise RuntimeError(str(e))

        # 1. Normalize model prefix (existing behavior)
        before = kwargs.get("model")
        normalize_model_id(kwargs)
        after = kwargs.get("model")
        if before != after:
            log.info("PREFIX GUARD: '%s' -> '%s' (provider=%s, base_url=%s)",
                     before, after, kwargs.get("provider") or kwargs.get("custom_llm_provider"),
                     kwargs.get("base_url"))

        # Helper to handle errors and release rate limiter slot.
        # See the sync wrapper for the rationale on splitting the
        # cooldown branches — this is the async mirror.
        def _handle_error(e: Exception):
            if _is_auth_error(e):
                # Verify-before-trip: only mark the local guard cold if the
                # live credential probe corroborates (or can't verify) the
                # failure. A transient 401 from an upstream blip shouldn't
                # block legitimate calls for the full cooldown.
                if _maybe_mark_auth_failure(provider_key):
                    with _auth_failure_lock:
                        _log_auth_failure_once(provider_key, e)
            if _is_budget_error(e):
                # Provider-side credit exhaustion — see the sync wrapper for
                # the rationale; this is the async mirror.
                with _auth_failure_lock:
                    _mark_budget_failure(provider_key)
                    _log_budget_failure_once(provider_key, e)
            elif _is_rate_limit_error(e):
                if not bypass_rate_limit_guard:
                    with _rate_limit_lock:
                        # Cool down the SPECIFIC model, not the whole provider.
                        _mark_rate_limit(rate_limit_key)
                        _log_rate_limit_once(rate_limit_key, e)
                    if rate_limiter:
                        rate_limiter.record_rate_limit_error(provider_key, str(e))
            elif _is_transient_upstream_error(e):
                if not bypass_rate_limit_guard:
                    with _rate_limit_lock:
                        _mark_transient(rate_limit_key)
                        _log_transient_once(rate_limit_key, e)

        try:
            # 2. Apply priority control (NEW)
            # For async, we use the sync semaphore in a thread-safe way
            # since the actual LLM call may be sync under the hood.
            # CPU-pinned local embeddings (num_gpu=0) skip the GPU semaphore —
            # see the sync wrapper + _is_cpu_pinned_local_embedding.
            if _priority_control_enabled and not _is_cpu_pinned_local_embedding(target_name, kwargs):
                get_semaphore, get_priority = _get_priority_semaphore()
                if get_semaphore is not None:
                    priority = get_priority()
                    log.debug("PRIORITY GUARD (async): Acquiring slot with priority=%s", priority.name)
                    # Use sync semaphore since LiteLLM's internal calls are often sync
                    with get_semaphore(priority=priority):
                        attempts = 0
                        max_attempts = 0
                        try:
                            from modules.providers.llm_priority import LLMPriority

                            if priority in (LLMPriority.NORMAL, LLMPriority.LOW, LLMPriority.DEFERRED):
                                max_attempts = max(0, _transient_retry_attempts)
                        except Exception:
                            max_attempts = 0

                        while True:
                            try:
                                return await target(*args, **kwargs)
                            except Exception as e:
                                _handle_error(e)
                                # Budget errors are excluded even when their
                                # message overlaps retryable vocabulary — an
                                # exhausted account cannot succeed on retry.
                                if not _is_budget_error(e) and (
                                    _is_rate_limit_error(e) or _is_transient_upstream_error(e)
                                ):
                                    if attempts < max_attempts:
                                        delay = _calc_backoff(attempts)
                                        await asyncio.sleep(delay)
                                        attempts += 1
                                        continue
                                raise

            # Fallback: no priority control
            try:
                return await target(*args, **kwargs)
            except Exception as e:
                _handle_error(e)
                raise
        finally:
            # Always release the rate limiter slot
            if slot_acquired and rate_limiter:
                rate_limiter.release_slot(provider_key, ecosystem_id)
                log.debug("RATE LIMITER: Released slot for '%s' (eco=%s)", provider_key, ecosystem_id)

    try:
        wrapper.__signature__ = sig
    except Exception:
        pass
    return wrapper


def _wrap_callable(target, *, is_method: bool = False):
    """
    Wrap a callable with prefix normalization and priority control.
    Automatically detects if target is async or sync.
    """
    if asyncio.iscoroutinefunction(target):
        return _wrap_callable_async(target, is_method=is_method)
    else:
        return _wrap_callable_sync(target, is_method=is_method)


def _safe_setattr(obj, name, wrapper):
    try:
        setattr(obj, name, wrapper)
        return True
    except Exception:
        return False


def install_prefix_guard():
    """
    Install the prefix guard and priority control in a thread-safe manner.
    
    This wraps ALL LiteLLM functions so that:
    1. Model names are properly prefixed
    2. Priority-based concurrency is enforced
    
    This is critical for the LLM Priority System to work with LangChain,
    since ChatLiteLLM calls litellm.completion() directly.
    """
    global _installed, _original_functions
    
    with _install_lock:
        if _installed:
            log.debug("Prefix guard already installed, skipping")
            return
        
        log.info("Installing LiteLLM prefix guard with priority control...")
        try:
            # Provider adapters evolve quickly. These settings let LiteLLM drop
            # unsupported params and avoid known thinking/tool-call incompatibilities
            # when an adapter cannot round-trip provider-native reasoning blocks.
            litellm.drop_params = True
            litellm.modify_params = True
            # Silence LiteLLM's stdout chatter. Celery's worker_redirect_stdouts
            # captures worker stdout at WARNING into the log_entries table, so
            # LiteLLM's informational prints — most notably the "Provider List:
            # https://docs.litellm.ai/docs/providers" banner it emits on every
            # provider-detection miss — flooded the log table with 1,717
            # identical WARNING rows in one ~2h window (observed 2026-06-15).
            # suppress_debug_info drops those banners at the source.
            litellm.suppress_debug_info = True
        except Exception as exc:
            log.debug("Could not configure LiteLLM compatibility defaults: %s", exc)
        
        # ----- Wrap top-level functions (varies across LiteLLM versions) -----
        for fn_name in [
            "completion", "acompletion",
            "completion_with_fallback", "batch_completion",
            "embedding", "aembedding",
            "image_generation", "aimage_generation",  # Also wrap image generation
        ]:
            fn = getattr(litellm, fn_name, None)
            if callable(fn):
                # Store original for restoration
                _original_functions[f"litellm.{fn_name}"] = fn
                wrapped = _wrap_callable(fn)
                _safe_setattr(litellm, fn_name, wrapped)
                log.debug("Wrapped litellm.%s", fn_name)

        # ----- Wrap Router methods (this is the path your logs show) -----
        # Try both namespaces for safety across versions.
        router_cls = getattr(litellm, "Router", None)
        if router_cls is None:
            router_mod = getattr(litellm, "router", None)
            router_cls = getattr(router_mod, "Router", None) if router_mod else None

        if isinstance(router_cls, type):
            for meth in ["completion", "acompletion", "embedding", "aembedding"]:
                if hasattr(router_cls, meth):
                    orig = getattr(router_cls, meth)
                    if isinstance(orig, (types.FunctionType, types.MethodType)):
                        # Store original for restoration
                        _original_functions[f"Router.{meth}"] = orig
                        wrapped = _wrap_callable(orig, is_method=True)
                        _safe_setattr(router_cls, meth, wrapped)
                        log.debug("Wrapped Router.%s", meth)

        _installed = True
        
        priority_status = "ENABLED" if _priority_control_enabled else "DISABLED (LLM_PRIORITY_CONTROL_ENABLED=false)"
        log.info("[OK] LITELLM GUARD installed (prefix normalization + priority control: %s)", priority_status)
        
        # Run health check
        if not _run_health_check():
            log.warning("[!] Prefix guard health check failed - guards may not be working properly")


def uninstall_prefix_guard():
    """Uninstall the prefix guard and restore original functions."""
    global _installed, _original_functions
    
    with _install_lock:
        if not _installed:
            log.debug("Prefix guard not installed, nothing to uninstall")
            return
        
        log.info("Uninstalling LiteLLM prefix guard...")
        
        # Restore original functions
        for key, original_fn in _original_functions.items():
            if "." in key:
                obj_name, fn_name = key.split(".", 1)
                if obj_name == "litellm":
                    _safe_setattr(litellm, fn_name, original_fn)
                elif obj_name == "Router":
                    router_cls = getattr(litellm, "Router", None)
                    if router_cls and isinstance(router_cls, type):
                        _safe_setattr(router_cls, fn_name, original_fn)
        
        _original_functions.clear()
        _installed = False
        log.info("[OK] LITELLM PREFIX GUARD uninstalled")


@contextmanager
def prefix_guard_context(install: bool = True):
    """Context manager for temporarily enabling/disabling prefix guard."""
    if install and not _installed:
        install_prefix_guard()
        try:
            yield
        finally:
            uninstall_prefix_guard()
    elif not install and _installed:
        uninstall_prefix_guard()
        try:
            yield
        finally:
            install_prefix_guard()
    else:
        yield


def set_priority_control_enabled(enabled: bool):
    """Enable or disable priority control at runtime."""
    global _priority_control_enabled
    _priority_control_enabled = enabled
    log.info(f"Priority control {'enabled' if enabled else 'disabled'}")


def _run_health_check() -> bool:
    """Run a health check to verify guards are working."""
    try:
        # Test with a dry-run flag to avoid actual network calls
        test_kwargs = {
            "provider": "huggingface",
            "model": "meta-llama/Llama-3.1-8B-Instruct",
            "dry_run": True  # Custom flag to prevent actual calls
        }
        
        # This should trigger the guard and normalize the model
        # We can't easily test without mocking, so we'll just check that
        # the functions are wrapped
        return _installed and len(_original_functions) > 0
        
    except Exception as e:
        log.error("Health check failed: %s", e)
        return False


def get_guard_status() -> Dict[str, Any]:
    """Get current guard installation status."""
    return {
        "installed": _installed,
        "priority_control_enabled": _priority_control_enabled,
        "wrapped_functions": list(_original_functions.keys()),
        "health_check_passed": _run_health_check() if _installed else False
    }


def clear_circuit_breaker_state(provider_key: Optional[str] = None) -> Dict[str, Any]:
    """
    Clear circuit breaker state for providers.

    This should be called after credential seeding/import to ensure that any
    transient auth failures during startup don't persist and block legitimate calls.

    Args:
        provider_key: Optional specific provider to clear (e.g., "openrouter").
                     If None, clears all providers.

    Returns:
        Dict with cleared provider keys and counts.
    """
    global _last_auth_failure_at, _last_auth_failure_logged_at
    global _last_rate_limit_at, _last_rate_limit_logged_at
    global _last_budget_failure_at, _last_budget_failure_logged_at

    cleared = {
        "auth_failures": [],
        "rate_limits": [],
        "budget_failures": [],
    }

    with _auth_failure_lock:
        if provider_key:
            if provider_key in _last_auth_failure_at:
                del _last_auth_failure_at[provider_key]
                cleared["auth_failures"].append(provider_key)
            if provider_key in _last_auth_failure_logged_at:
                del _last_auth_failure_logged_at[provider_key]
            # Budget state is keyed by base provider — clear via the bucket
            # so clearing "openrouter:embeddings" also unblocks "openrouter".
            bucket = _budget_bucket(provider_key)
            if bucket in _last_budget_failure_at:
                del _last_budget_failure_at[bucket]
                cleared["budget_failures"].append(bucket)
            _last_budget_failure_logged_at.pop(bucket, None)
        else:
            cleared["auth_failures"] = list(_last_auth_failure_at.keys())
            _last_auth_failure_at.clear()
            _last_auth_failure_logged_at.clear()
            cleared["budget_failures"] = list(_last_budget_failure_at.keys())
            _last_budget_failure_at.clear()
            _last_budget_failure_logged_at.clear()

    with _rate_limit_lock:
        if provider_key:
            if provider_key in _last_rate_limit_at:
                del _last_rate_limit_at[provider_key]
                cleared["rate_limits"].append(provider_key)
            if provider_key in _last_rate_limit_logged_at:
                del _last_rate_limit_logged_at[provider_key]
        else:
            cleared["rate_limits"] = list(_last_rate_limit_at.keys())
            _last_rate_limit_at.clear()
            _last_rate_limit_logged_at.clear()

    if cleared["auth_failures"] or cleared["rate_limits"] or cleared["budget_failures"]:
        log.info(
            "Circuit breaker state cleared: auth_failures=%s, rate_limits=%s, budget_failures=%s",
            cleared["auth_failures"],
            cleared["rate_limits"],
            cleared["budget_failures"],
        )

    return cleared


def get_circuit_breaker_status() -> Dict[str, Any]:
    """
    Get current circuit breaker status for monitoring.

    Returns:
        Dict with current circuit breaker state for all providers.
    """
    import time
    now = time.time()

    status = {
        "auth_failures": {},
        "rate_limits": {},
        "budget_failures": {},
    }

    with _auth_failure_lock:
        for provider, ts in _last_auth_failure_at.items():
            remaining = max(0, _auth_failure_cooldown_s - (now - ts))
            status["auth_failures"][provider] = {
                "last_failure": ts,
                "cooldown_remaining_s": remaining,
                "is_blocked": remaining > 0,
            }

        for provider, ts in _last_budget_failure_at.items():
            remaining = max(0, _budget_failure_cooldown_s - (now - ts))
            status["budget_failures"][provider] = {
                "last_failure": ts,
                "cooldown_remaining_s": remaining,
                "is_blocked": remaining > 0,
            }

    with _rate_limit_lock:
        for provider, ts in _last_rate_limit_at.items():
            remaining = max(0, _rate_limit_cooldown_s - (now - ts))
            status["rate_limits"][provider] = {
                "last_failure": ts,
                "cooldown_remaining_s": remaining,
                "is_blocked": remaining > 0,
            }

    return status
