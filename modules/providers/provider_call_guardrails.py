"""Generalized provider-call guardrails — extends LLM guards across comms.

The original :mod:`modules.providers.llm_guardrails` covers ``call_kind="llm"``.
This module reuses its rolling-counter primitives and adds:

  - ``call_kind in {"messaging", "voice_call", "social_post", "push", "fax"}``
  - per-channel hard message-size ceiling (e.g. WhatsApp 4096 chars)
  - per-call dollar ceiling that respects channel-specific budget overrides
  - rolling per-agent rate that's tracked separately per channel + cross-channel

Existing call sites continue to use :func:`check_llm_request` — they get the
same behavior as before. New comms call sites use
:func:`check_provider_call` / :func:`record_provider_call_cost`.

Master kill-switch ``LLM_GUARDS_ENABLED`` from the original module also
disables these, so operators have one switch.
"""

from __future__ import annotations

import logging
import os
import time
import uuid
from dataclasses import dataclass
from typing import Any, Dict, Literal, Optional

from modules.providers import llm_guardrails as _llm

logger = logging.getLogger(__name__)


# Channel-aware hard message-size ceilings. Numbers reflect provider docs as
# of 2026-04 — adjust here rather than scattering through providers.
DEFAULT_MESSAGE_SIZE_CEILINGS: Dict[str, int] = {
    "sms": 1600,
    "whatsapp": 4096,
    "telegram": 4096,
    "signal": 8192,
    "rcs": 4096,
    "imessage": 4096,
    "email": 10_000_000,   # 10 MB upper bound; per-provider overrides apply
    "slack": 40_000,
    "discord": 4000,
    "teams": 28_000,
    "social_post": 5000,   # generous union; per-provider truncation handles per-platform limits
    "push": 4096,
    "fax": 1_000_000,      # bytes of base64-ish payload
}


# Default per-call dollar ceiling for non-LLM calls.
PER_CALL_USD_CEILING: float = float(os.getenv("COMMS_GUARD_PER_CALL_USD", "0.50"))

# Default rolling per-agent ceiling for non-LLM calls.
ROLLING_AGENT_USD_CEILING: float = float(os.getenv("COMMS_GUARD_AGENT_USD_PER_5M", "5.0"))
ROLLING_AGENT_WINDOW_S: int = int(os.getenv("COMMS_GUARD_AGENT_WINDOW_S", "300"))


CallKind = Literal["llm", "messaging", "voice_call", "social_post", "push", "fax"]


# ============================================================================
# Exception hierarchy — extends GuardrailViolation from llm_guardrails
# ============================================================================

GuardrailViolation = _llm.GuardrailViolation
CostCeilingExceeded = _llm.CostCeilingExceeded
CostRateExceeded = _llm.CostRateExceeded


class MessageSizeExceeded(GuardrailViolation):
    """Outbound message body exceeds the channel's hard size ceiling."""


class MessagingCostExceeded(CostCeilingExceeded):
    """Per-call cost guard fired for a messaging send."""


class VoiceCallCostExceeded(CostCeilingExceeded):
    """Per-call cost guard fired for a voice call."""


class SocialPostRateExceeded(CostRateExceeded):
    """Per-agent rolling rate guard fired for social posts."""


# ============================================================================
# Public API
# ============================================================================


@dataclass(frozen=True)
class ProviderCallCheck:
    """What ``check_provider_call`` saw before approving the call."""
    call_kind: CallKind
    channel: Optional[str]
    estimated_cost_usd: float
    payload_size: Optional[int]


def check_provider_call(
    *,
    call_kind: CallKind,
    channel: Optional[str] = None,
    payload_size: Optional[int] = None,
    estimated_cost_usd: float = 0.0,
    ecosystem_id: Optional[int] = None,
    agent_id: Optional[int] = None,
    conversation_id: Optional[int] = None,
    per_call_usd_ceiling: Optional[float] = None,
    per_agent_usd_ceiling: Optional[float] = None,
) -> ProviderCallCheck:
    """Pre-flight guard for any provider call.

    For ``call_kind="llm"`` callers should keep using
    :func:`modules.providers.llm_guardrails.check_llm_request` — it knows
    about token counts, model context windows, and conversation cost. This
    function is for non-LLM provider calls where the relevant inputs are
    payload size and per-call cost estimate.

    Raises :class:`GuardrailViolation` subclass on failure.
    """
    if not _llm.GUARDS_ENABLED:
        return ProviderCallCheck(
            call_kind=call_kind,
            channel=channel,
            estimated_cost_usd=0.0,
            payload_size=payload_size,
        )

    # ----- 1: hard message-size ceiling --------------------------------
    if payload_size is not None and channel:
        ceiling = DEFAULT_MESSAGE_SIZE_CEILINGS.get(channel)
        if ceiling and payload_size > ceiling:
            raise MessageSizeExceeded(
                f"Refusing {call_kind} send on channel {channel!r}: payload "
                f"is {payload_size} bytes/chars — exceeds {ceiling} ceiling. "
                f"agent={agent_id} eco={ecosystem_id}"
            )

    # ----- 2: per-call dollar ceiling ----------------------------------
    per_call_cap = per_call_usd_ceiling if per_call_usd_ceiling is not None else PER_CALL_USD_CEILING
    if estimated_cost_usd > per_call_cap:
        exc_cls = (
            VoiceCallCostExceeded if call_kind == "voice_call" else
            MessagingCostExceeded if call_kind == "messaging" else
            CostCeilingExceeded
        )
        raise exc_cls(
            f"Refusing {call_kind} call: estimated ${estimated_cost_usd:.4f} "
            f"exceeds per-call ceiling ${per_call_cap:.4f}. "
            f"channel={channel} agent={agent_id} eco={ecosystem_id}"
        )

    # ----- 3: rolling per-agent rate -----------------------------------
    if agent_id is not None:
        agent_cap = (
            per_agent_usd_ceiling
            if per_agent_usd_ceiling is not None
            else ROLLING_AGENT_USD_CEILING
        )
        # Per-channel + cross-channel both — channel-specific key is more
        # actionable, but cross-channel catches the "spread across many
        # channels" case the per-channel guard misses.
        per_channel = _agent_recent_cost(agent_id, channel=channel)
        cross = _agent_recent_cost(agent_id, channel=None)
        if (per_channel + estimated_cost_usd > agent_cap) or (
            cross + estimated_cost_usd > agent_cap * 2
        ):
            exc_cls = (
                SocialPostRateExceeded if call_kind == "social_post"
                else CostRateExceeded
            )
            raise exc_cls(
                f"Refusing {call_kind} call: agent {agent_id} has spent "
                f"${per_channel:.4f} on {channel} (cross-channel ${cross:.4f}) "
                f"in last {ROLLING_AGENT_WINDOW_S}s; this call (est "
                f"${estimated_cost_usd:.4f}) would push it over the "
                f"${agent_cap:.4f} ceiling. eco={ecosystem_id}"
            )

    return ProviderCallCheck(
        call_kind=call_kind,
        channel=channel,
        estimated_cost_usd=estimated_cost_usd,
        payload_size=payload_size,
    )


def record_provider_call_cost(
    *,
    call_kind: CallKind,
    channel: Optional[str] = None,
    agent_id: Optional[int] = None,
    actual_cost_usd: float,
) -> None:
    """Record a successful call's actual cost.

    Updates per-channel and cross-channel rolling counters so the next
    :func:`check_provider_call` reflects real spend. For ``call_kind="llm"``
    this is also reachable via the original
    :func:`modules.providers.llm_guardrails.record_llm_cost` — calling
    either is fine, the underlying counters are shared per agent.
    """
    if not _llm.GUARDS_ENABLED:
        return
    try:
        cost = float(actual_cost_usd or 0.0)
    except (TypeError, ValueError):
        return
    if cost <= 0 or agent_id is None:
        return

    now = time.time()

    # Cross-channel counter: same Redis/in-mem store the LLM guard uses, so
    # cost guards see the agent's total burn regardless of which subsystem
    # spent it.
    _llm.record_llm_cost(
        agent_id=agent_id,
        conversation_id=None,
        actual_cost_usd=cost,
    )

    # Per-channel counter — separate keyspace so we can answer "how much did
    # this agent spend on WhatsApp specifically" without scanning the
    # cross-channel zset.
    if channel:
        _record_per_channel(agent_id, channel, cost, now)


# ============================================================================
# Internals — per-channel rolling counters
# ============================================================================

# In-mem fallback only — Redis path uses the LLM guard's helpers.
_inmem_per_channel: Dict[tuple, float] = {}


def _per_channel_redis_key(agent_id: int, channel: str) -> str:
    return f"comms_guard:agent_cost:{agent_id}:{channel}"


def _agent_recent_cost(agent_id: int, *, channel: Optional[str]) -> float:
    """Return rolling-window cost for this agent.

    ``channel=None`` returns cross-channel total (delegates to the LLM
    guard's ``_get_agent_recent_cost`` so LLM + comms share the bucket).
    """
    if channel is None:
        return float(_llm._get_agent_recent_cost(agent_id))

    client = _llm._get_redis()
    now = time.time()
    cutoff = now - ROLLING_AGENT_WINDOW_S
    if client is not None:
        try:
            key = _per_channel_redis_key(agent_id, channel)
            client.zremrangebyscore(key, 0, cutoff)
            entries = client.zrange(key, 0, -1) or []
            total = 0.0
            for entry in entries:
                try:
                    total += float(entry.split(":", 1)[0])
                except (ValueError, IndexError):
                    continue
            return total
        except Exception as e:
            logger.debug("[COMMS_GUARD] per-channel read failed: %s", e)
    return float(_inmem_per_channel.get((agent_id, channel), 0.0))


def _record_per_channel(
    agent_id: int, channel: str, cost: float, now: float
) -> None:
    client = _llm._get_redis()
    if client is not None:
        try:
            key = _per_channel_redis_key(agent_id, channel)
            entry = f"{cost}:{uuid.uuid4().hex[:8]}"
            client.zadd(key, {entry: now})
            client.zremrangebyscore(key, 0, now - ROLLING_AGENT_WINDOW_S)
            client.expire(key, ROLLING_AGENT_WINDOW_S * 2)
            return
        except Exception as e:
            logger.debug("[COMMS_GUARD] per-channel record failed: %s", e)
    # In-mem (best-effort, no GC across processes).
    k = (agent_id, channel)
    _inmem_per_channel[k] = _inmem_per_channel.get(k, 0.0) + cost


# ============================================================================
# Test seam
# ============================================================================

def _reset_state_for_tests() -> None:  # pragma: no cover
    _inmem_per_channel.clear()
    _llm._reset_state_for_tests()
