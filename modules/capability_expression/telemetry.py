"""Telemetry pass — upgrade capability maturity from runtime evidence (the "running" layer).

For each declared capability: find its implementing tools (``MCPDiscoveredTool.capabilities``),
gather runtime evidence from ``MCPToolCallLog`` over a window (executions + successes), combine it
with the static evidence, and compute the tier via the spine. Upserts platform-wide
``CapabilityMaturityRecord`` rows with ``source='telemetry'``.

This is what moves a capability past the static ``wired`` floor: with enough successful real tool
calls it reaches ``proven_once``.

Consistency (the ``pass^k`` analog) is measured **per calendar day**: a day with activity is a
trial, and the capability passes it only if every tool call that day succeeded. ``proven_reliable``
then requires a high success rate AND high day-consistency over a real multi-day window — so on a
freshly-reset stack nothing is reliable yet (no capability has spanned the window), which is the
honest result, not a gap.

Honest limits (v1), stated rather than hidden:
  * **Trial granularity is the day**, not the individual call or task — a coarse but defensible
    "consistent across days in production" measure; finer per-task trials are a later refinement.
  * **Health** is treated as healthy unless a platform-scoped degradation is active.
  * The capability→tool binding is by declared tool capability tags (incl. wildcard/category),
    reusing :func:`declaration_matches`; tools with no discovered-capability tags don't contribute.

See ``docs/plans/CAPABILITY_EXPRESSION_SYSTEM.md``.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from typing import Dict, List, Set, Tuple

from sqlalchemy import case, func

from .contract import DynamicEvidence, MaturityThresholds, StaticEvidence, compute_tier
from .static_evidence import build_static_evidence, declaration_matches

#: Default lookback window for runtime evidence (days). Generous so sparse early activity still
#: registers; the actual reliability window is gated separately by the cascade thresholds.
DEFAULT_LOOKBACK_DAYS = 30


def _discovered_tool_capabilities(db) -> Tuple[Dict[str, Set[str]], List[Tuple[str, str]]]:
    """Read discovered tools' declared capabilities into (exact-map, wildcard-pairs).

    ``exact``: capability_id -> {tool_name}. ``wildcards``: list of (pattern, tool_name) for
    category / ``*`` / ``foo.*`` tags, matched per-capability via :func:`declaration_matches`.
    """
    from modules.models import MCPDiscoveredTool

    exact: Dict[str, Set[str]] = {}
    wildcards: List[Tuple[str, str]] = []
    rows = db.query(MCPDiscoveredTool.tool_name, MCPDiscoveredTool.capabilities).all()
    for tool_name, caps in rows:
        for cap in caps or []:
            if not isinstance(cap, str) or not cap:
                continue
            if cap == "*" or cap.endswith(".*") or "." not in cap:
                wildcards.append((cap, tool_name))
            else:
                exact.setdefault(cap, set()).add(tool_name)
    return exact, wildcards


def _tools_for_capability(
    capability_id: str, exact: Dict[str, Set[str]], wildcards: List[Tuple[str, str]]
) -> Set[str]:
    tools = set(exact.get(capability_id, ()))
    for pattern, tool_name in wildcards:
        if declaration_matches(pattern, capability_id):
            tools.add(tool_name)
    return tools


def _augment_static_with_tools(static_ev: StaticEvidence, tools: Set[str]) -> StaticEvidence:
    """Fold runtime-discovered tools into the static evidence's ``implementing_tools``.

    A discovered tool bound to a capability *is* an implementation — so a capability with bound
    tools is **built**, even when the file-only static scan (which reads job/agent package YAML,
    not runtime tool discovery) found no code site. Without this, tool-backed capabilities like
    ``skills.*`` / ``jobs.*`` get mislabeled orphans. True orphans (no code site AND no discovered
    tool, e.g. a capability declared in the taxonomy but provisioned by nothing) stay orphans.
    """
    if not tools:
        return static_ev
    return replace(static_ev, implementing_tools=max(static_ev.implementing_tools, len(tools)))


def _dynamic_for_tools(db, tool_names: Set[str], window_start) -> DynamicEvidence:
    """Runtime evidence for a set of tools, as DynamicEvidence — with a per-day ``pass^k`` measure.

    A **trial is a calendar day with activity**; the capability *passes* that trial only if ALL its
    tool calls that day succeeded. ``consistency`` = perfect-days / active-days — the ``pass^k``
    analog ("consistent across trials"), left ``None`` until there are >= 2 active days so a
    single-day burst can't claim consistency. ``window_days`` is the real evidence span (first..last
    active day, inclusive), which gates ``proven_reliable`` honestly (a fresh stack hasn't spanned a
    week yet, so nothing reaches reliable until it sustains).
    """
    if not tool_names:
        return DynamicEvidence()

    from modules.models import MCPToolCallLog

    day_col = func.date_trunc("day", MCPToolCallLog.timestamp)
    rows = (
        db.query(
            day_col.label("day"),
            func.count(MCPToolCallLog.id),
            func.coalesce(func.sum(case((MCPToolCallLog.success.is_(True), 1), else_=0)), 0),
        )
        .filter(
            MCPToolCallLog.tool_name.in_(tool_names),
            MCPToolCallLog.timestamp >= window_start,
        )
        .group_by(day_col)
        .all()
    )
    if not rows:
        return DynamicEvidence()

    total = sum(int(t) for _, t, _ in rows)
    successes = sum(int(s) for _, _, s in rows)
    days = sorted(d for d, _, _ in rows)
    active_days = len(days)
    perfect_days = sum(1 for _, t, s in rows if int(s) == int(t))
    window_days = (days[-1] - days[0]).days + 1
    consistency = (perfect_days / active_days) if active_days >= 2 else None

    return DynamicEvidence(
        executions=total,
        successes=successes,
        window_days=window_days,
        consistency=consistency,
        healthy=True,
    )


def refresh_maturity_from_telemetry(db, lookback_days: int = DEFAULT_LOOKBACK_DAYS) -> dict:
    """Recompute platform-wide capability maturity from static + runtime evidence and upsert it.

    Idempotent. Returns a summary ``{capabilities, with_runtime_evidence, by_tier, lookback_days}``.
    """
    from modules.cascading_config import CascadingConfigManager
    from modules.constants import ADMIN_ECOSYSTEM_ID
    from modules.models import CapabilityMaturityRecord
    from modules.models.base import utc_now

    static_map = build_static_evidence()
    exact, wildcards = _discovered_tool_capabilities(db)
    thresholds = MaturityThresholds.from_cascading_config(CascadingConfigManager(db), ADMIN_ECOSYSTEM_ID)

    now = utc_now()
    window_start = now - timedelta(days=lookback_days)
    by_tier: Dict[str, int] = {}
    with_runtime_evidence = 0

    for capability_id, static_ev in static_map.items():
        tools = _tools_for_capability(capability_id, exact, wildcards)
        # A discovered tool bound to a capability IS an implementation — count it toward is_built
        # so the file-only static scan can't mislabel a tool-backed capability as an orphan.
        static_ev = _augment_static_with_tools(static_ev, tools)
        dynamic_ev = _dynamic_for_tools(db, tools, window_start)
        if dynamic_ev.executions > 0:
            with_runtime_evidence += 1

        verdict = compute_tier(static_ev, dynamic_ev, thresholds)
        by_tier[verdict.tier.value] = by_tier.get(verdict.tier.value, 0) + 1

        evidence = {
            "source": "telemetry",
            "static": {
                "declared": static_ev.declared,
                "implementing_tools": static_ev.implementing_tools,
                "code_sites": static_ev.code_sites,
            },
            "dynamic": {
                "tools": sorted(tools)[:50],
                "executions": dynamic_ev.executions,
                "successes": dynamic_ev.successes,
                "window_days": dynamic_ev.window_days,
                "consistency": dynamic_ev.consistency,
            },
        }

        existing = (
            db.query(CapabilityMaturityRecord)
            .filter(
                CapabilityMaturityRecord.capability_id == capability_id,
                CapabilityMaturityRecord.ecosystem_id.is_(None),
            )
            .first()
        )
        if existing is not None:
            existing.tier = verdict.tier.value
            existing.source = "telemetry"
            existing.evidence = evidence
            existing.rationale = verdict.rationale
            existing.last_confirmed_at = now
        else:
            db.add(
                CapabilityMaturityRecord(
                    capability_id=capability_id,
                    ecosystem_id=None,
                    tier=verdict.tier.value,
                    source="telemetry",
                    evidence=evidence,
                    rationale=verdict.rationale,
                    last_confirmed_at=now,
                )
            )

    db.commit()
    return {
        "capabilities": len(static_map),
        "with_runtime_evidence": with_runtime_evidence,
        "by_tier": by_tier,
        "lookback_days": lookback_days,
    }
