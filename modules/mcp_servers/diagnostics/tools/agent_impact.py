"""
Agent Impact Tools Mixin (diagnostics MCP server).

Exposes ``modules.services.agent_impact_service.AgentImpactService`` as
MCP tools so any agent with access to the diagnostics server can measure
the functional usefulness of itself or its peers.

Why on the diagnostics server: per Eric, "diagnostics makes sense if all
the agents who would get agent impact have diagnostics" — and the
diagnostics MCP is in the always-started Infrastructure tier across every
environment profile (see docker/CLAUDE.md), so every active agent already
has it on the toolbelt.

The tools intentionally mirror the service's public methods 1:1. The mixin
is a thin wrapper that handles MCP signature/return-shape conventions; the
business logic stays in the service so it's testable without spinning up
an MCP server.

Tools added:
    - measure_agent_impact
    - compute_agent_roi
    - find_orphan_agent_output
    - detect_agent_repetition
    - compare_agent_to_peers
    - audit_intervention_effectiveness
    - list_consumption_signals  (introspection — what signals are registered)
"""

from __future__ import annotations

import logging
from dataclasses import asdict
from typing import Any, Dict, List, Optional

from modules.mcp_servers._framework import mcp_tool

logger = logging.getLogger(__name__)


class AgentImpactToolsMixin:
    """Mixin providing agent-impact measurement tools.

    Hosted on DiagnosticsServer (modules/mcp_servers/diagnostics/server.py).
    Relies on the host class supplying ``_get_db_session()``.
    """

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _ok(data: Dict[str, Any]) -> Dict[str, Any]:
        return {"status": "ok", **data}

    @staticmethod
    def _err(msg: str, **extra) -> Dict[str, Any]:
        out = {"status": "error", "error": msg}
        out.update(extra)
        return out

    def _service(self):
        # Local import keeps the module importable in odd environments
        # (e.g. partial test fixtures) where modules.services isn't ready.
        from modules.services.agent_impact_service import AgentImpactService

        db = self._get_db_session()  # type: ignore[attr-defined]
        return AgentImpactService(db), db

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @mcp_tool(
        name="list_consumption_signals",
        description=(
            "List every consumption signal registered with the agent-impact "
            "system. Returns each signal's name, description, sign "
            "(+1 = positive, -1 = cost), and default weight. Use this to "
            "discover what measure_agent_impact and compute_agent_roi will "
            "score against, and to find names to override in signal_weights."
        ),
    )
    async def list_consumption_signals(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        from modules.services.agent_impact_service import list_consumption_signals

        descriptors = list_consumption_signals()
        return self._ok(
            {
                "signals": [
                    {
                        "name": d.name,
                        "description": d.description,
                        "sign": d.sign,
                        "default_weight": d.default_weight,
                    }
                    for d in descriptors
                ],
            }
        )

    @mcp_tool(
        name="measure_agent_impact",
        description=(
            "Score the functional impact of an agent over a time window. "
            "Returns per-signal counts (human replies, agent handoffs, tool "
            "calls, reactions, etc.) plus a weighted total. An agent with "
            "many outputs but a total_score near zero is producing noise. "
            "Use signal_names to scope which signals to run; use "
            "signal_weights to override the defaults."
        ),
    )
    async def measure_agent_impact(
        self,
        target_agent_id: int,
        window_hours: float = 168.0,
        signal_names: Optional[List[str]] = None,
        signal_weights: Optional[Dict[str, float]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        svc, db = self._service()
        try:
            report = svc.measure(
                target_agent_id,
                window_hours=window_hours,
                signal_names=signal_names,
                signal_weights=signal_weights,
            )
            return self._ok({"report": report.to_dict()})
        except ValueError as exc:
            return self._err(str(exc))
        finally:
            db.close()

    @mcp_tool(
        name="compute_agent_roi",
        description=(
            "Impact divided by cost: returns the weighted impact score plus "
            "total USD cost burned over the window and a "
            "cost_per_consumption_event figure. An agent with cost > 0 and "
            "consumption_events = 0 is pure burn. Use this to rank agents "
            "for retirement or rate-limiting."
        ),
    )
    async def compute_agent_roi(
        self,
        target_agent_id: int,
        window_hours: float = 168.0,
        signal_names: Optional[List[str]] = None,
        signal_weights: Optional[Dict[str, float]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        svc, db = self._service()
        try:
            report = svc.compute_roi(
                target_agent_id,
                window_hours=window_hours,
                signal_names=signal_names,
                signal_weights=signal_weights,
            )
            return self._ok({"roi": report.to_dict()})
        except ValueError as exc:
            return self._err(str(exc))
        finally:
            db.close()

    @mcp_tool(
        name="find_orphan_agent_output",
        description=(
            "List agent messages that nobody acted on. A message is orphan "
            "when there's no user reply, no other-agent reply, no positive "
            "reaction, and the next message in the conversation (if any) is "
            "more than min_isolation_minutes minutes later. Tune "
            "min_isolation_minutes to set how patient you are: 60 finds "
            "messages ignored for an hour, 1440 finds messages ignored for "
            "a day."
        ),
    )
    async def find_orphan_agent_output(
        self,
        target_agent_id: int,
        window_hours: float = 168.0,
        min_isolation_minutes: float = 60.0,
        limit: int = 50,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        svc, db = self._service()
        try:
            orphans = svc.find_orphans(
                target_agent_id,
                window_hours=window_hours,
                min_isolation_minutes=min_isolation_minutes,
                limit=limit,
            )
            return self._ok(
                {
                    "orphan_count": len(orphans),
                    "orphans": [
                        {
                            "message_id": o.message_id,
                            "conversation_id": o.conversation_id,
                            "created_at": o.created_at.isoformat(),
                            "isolation_minutes": round(o.isolation_minutes, 2),
                            "reasons": o.reasons,
                            "excerpt": o.excerpt,
                        }
                        for o in orphans
                    ],
                }
            )
        except ValueError as exc:
            return self._err(str(exc))
        finally:
            db.close()

    @mcp_tool(
        name="detect_agent_repetition",
        description=(
            "Find clusters of near-duplicate messages from one agent. "
            "method='text' uses Jaccard similarity on word tokens (default, "
            "catches paraphrases). method='hash' is exact-match clustering "
            "after whitespace normalisation. Use this to spot agents stuck "
            "in a loop or producing template output that should be cached "
            "instead of regenerated."
        ),
    )
    async def detect_agent_repetition(
        self,
        target_agent_id: int,
        window_hours: float = 168.0,
        similarity_threshold: float = 0.85,
        method: str = "text",
        limit_messages: int = 500,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        svc, db = self._service()
        try:
            groups = svc.detect_repetition(
                target_agent_id,
                window_hours=window_hours,
                similarity_threshold=similarity_threshold,
                method=method,
                limit_messages=limit_messages,
            )
            return self._ok(
                {
                    "group_count": len(groups),
                    "groups": [
                        {
                            "representative_id": g.representative_id,
                            "representative_excerpt": g.representative_excerpt,
                            "member_ids": g.member_ids,
                            "similarity": g.similarity,
                            "method": g.method,
                        }
                        for g in groups
                    ],
                }
            )
        except ValueError as exc:
            return self._err(str(exc))
        finally:
            db.close()

    @mcp_tool(
        name="compare_agent_to_peers",
        description=(
            "Side-by-side impact comparison: runs measure_agent_impact for "
            "the target agent and a peer set, returns both plus a percentile "
            "for where the target sits in the peer distribution. If "
            "peer_agent_ids is omitted, peers default to other active agents "
            "in the same ecosystem."
        ),
    )
    async def compare_agent_to_peers(
        self,
        target_agent_id: int,
        peer_agent_ids: Optional[List[int]] = None,
        window_hours: float = 168.0,
        signal_names: Optional[List[str]] = None,
        signal_weights: Optional[Dict[str, float]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        svc, db = self._service()
        try:
            cmp = svc.compare_to_peers(
                target_agent_id,
                peer_agent_ids=peer_agent_ids,
                window_hours=window_hours,
                signal_names=signal_names,
                signal_weights=signal_weights,
            )
            return self._ok(
                {
                    "target": cmp.target.to_dict(),
                    "peers": [p.to_dict() for p in cmp.peers],
                    "target_percentile": cmp.target_percentile,
                    "peer_count": len(cmp.peers),
                }
            )
        except ValueError as exc:
            return self._err(str(exc))
        finally:
            db.close()

    @mcp_tool(
        name="audit_intervention_effectiveness",
        description=(
            "Compare a target agent's metrics in the baseline window before "
            "an intervention against the post-intervention window. For agents "
            "that watch and act on other agents (e.g. Robopsychologist), "
            "this answers 'did anything actually change?'. If target_agent_id "
            "is omitted, runs across every agent the intervener has touched "
            "in the post-window."
        ),
    )
    async def audit_intervention_effectiveness(
        self,
        intervener_agent_id: int,
        target_agent_id: Optional[int] = None,
        window_hours: float = 720.0,
        baseline_window_hours: float = 720.0,
        intervention_marker_iso: Optional[str] = None,
        signal_names: Optional[List[str]] = None,
        signal_weights: Optional[Dict[str, float]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        from datetime import datetime

        marker: Optional[datetime] = None
        if intervention_marker_iso:
            try:
                marker = datetime.fromisoformat(intervention_marker_iso)
            except ValueError as exc:
                return self._err(f"invalid intervention_marker_iso: {exc}")

        svc, db = self._service()
        try:
            deltas = svc.audit_intervention(
                intervener_agent_id,
                target_agent_id=target_agent_id,
                window_hours=window_hours,
                baseline_window_hours=baseline_window_hours,
                intervention_marker=marker,
                signal_names=signal_names,
                signal_weights=signal_weights,
            )
            return self._ok(
                {
                    "delta_count": len(deltas),
                    "deltas": [
                        {
                            "target_agent_id": d.target_agent_id,
                            "metric": d.metric,
                            "baseline_value": round(d.baseline_value, 4),
                            "post_value": round(d.post_value, 4),
                            "delta": round(d.delta, 4),
                            "delta_pct": (
                                round(d.delta_pct, 2)
                                if d.delta_pct is not None
                                else None
                            ),
                        }
                        for d in deltas
                    ],
                }
            )
        except ValueError as exc:
            return self._err(str(exc))
        finally:
            db.close()
