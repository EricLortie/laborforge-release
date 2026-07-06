"""Agent identity coherence audit MCP tools.

Two tools the Auditor (and any agent with the admin MCP requirement)
can invoke:

* ``survey_identity_coherence`` — read-only bulk scoring across active
  agents over a window, scoped to one ecosystem/agent if filtered.
  Returns the same per-agent reports the platform integrity check
  surfaces, ranked worst-first so operators get the actionable list
  without paging through everything.

* ``explain_identity_divergence`` — single-agent deep dive. Returns the
  full per-dimension breakdown plus all evidence strings so an auditor
  agent can ask "what's wrong with this specific agent" and get the
  raw signal.

* ``get_agent_technical_identity`` — declared technical snapshot
  (resolved model/provider, federation, jobs, integrity). Use before
  coherence surveys to establish the configuration baseline.

Both tools mirror the ``persona_audit_tools`` pattern:

* ``survey_*`` is cheap, read-only, no LLM cost.
* The single-agent tool is also cheap; an opt-in LLM judge layer can be
  added later by spawning the Auditor agent against the evidence.

They sit on the admin MCP server so the Auditor (which requires
``admin``) picks them up by default.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

from modules.mcp_servers._framework import mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


class IdentityCoherenceToolsMixin:
    """MCP tools for agent identity coherence auditing."""

    @mcp_tool(
        name="survey_identity_coherence",
        description=(
            "Score every active agent on how well its actual behavior "
            "(messages, tool calls, ontology extractions, memories, token "
            "spend) matches its declared identity (persona, capabilities, "
            "ecosystem). Returns per-agent reports ranked worst-first "
            "with specific divergence evidence. Read-only, no LLM cost. "
            "Use this to triage which agents have drifted before "
            "deciding which to deep-dive with explain_identity_divergence."
        ),
        action_cost=1,
        title="Survey Identity Coherence",
        read_only=True,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _survey_identity_coherence(
        self,
        window_hours: int = 24,
        ecosystem_id: Optional[int] = None,
        min_samples: int = 5,
        status_filter: Optional[str] = None,
    ) -> str:
        """Return per-agent coherence reports over the given window.

        Args:
            window_hours: Lookback window in hours (default 24).
            ecosystem_id: Optional filter to one ecosystem; None scans
                every active agent platform-wide.
            min_samples: Minimum total activity samples for an agent to
                be reported. Agents with less activity are excluded.
                Setting this to 0 includes every active agent, even ones
                with no observed activity.
            status_filter: Optional filter — one of ``misaligned``,
                ``drifting``, ``aligned``, ``insufficient_data``. None
                returns all.
        """
        from modules.database import SessionLocal
        from modules.services.agent_identity_coherence_service import (
            evaluate_ecosystem_coherence,
        )

        db = SessionLocal()
        try:
            reports = evaluate_ecosystem_coherence(
                db,
                ecosystem_id=ecosystem_id,
                window_hours=int(window_hours),
                min_samples_per_agent=int(min_samples),
            )

            filtered = [
                r for r in reports
                if status_filter is None or r.status == status_filter
            ]

            # Status totals across the unfiltered population so the
            # caller sees how their filter narrowed things.
            from collections import Counter
            status_totals = Counter(r.status for r in reports)

            agents_out: List[Dict[str, Any]] = []
            for r in filtered:
                d = r.to_dict()
                # Compact dimension view: keep score + confidence + top 2
                # evidence strings so the survey response stays readable
                # in chat. Full evidence is available via explain_identity_divergence.
                compact_dims = {}
                for name, dim in d["dimensions"].items():
                    compact_dims[name] = {
                        "score": dim["score"],
                        "confidence": round(dim["confidence"], 3),
                        "samples": dim["samples_examined"],
                        "evidence_preview": dim["evidence"][:2],
                    }
                agents_out.append({
                    "agent_id": d["agent_id"],
                    "agent_slug": d["agent_slug"],
                    "agent_name": d["agent_name"],
                    "ecosystem_id": d["ecosystem_id"],
                    "ecosystem_slug": d["ecosystem_slug"],
                    "status": d["status"],
                    "aggregate_score": d["aggregate_score"],
                    "aggregate_confidence": d["aggregate_confidence"],
                    "total_activity_samples": d["total_activity_samples"],
                    "dimensions": compact_dims,
                })

            return json.dumps({
                "window_hours": int(window_hours),
                "ecosystem_id_filter": ecosystem_id,
                "min_samples": int(min_samples),
                "status_filter": status_filter,
                "totals": dict(status_totals),
                "agents_reported": len(agents_out),
                "agents": agents_out,
            }, default=str)
        except Exception as e:
            logger.exception("survey_identity_coherence failed: %s", e)
            return json.dumps({"error": str(e)})
        finally:
            db.close()

    @mcp_tool(
        name="explain_identity_divergence",
        description=(
            "Return the full per-dimension coherence report for a single "
            "agent — every score, every confidence, and every piece of "
            "evidence the deterministic scorer surfaced. Use this after "
            "survey_identity_coherence flags an agent, to understand "
            "exactly which subsystem is drifting and how. Read-only, no "
            "LLM cost."
        ),
        action_cost=1,
        title="Explain Identity Divergence",
        read_only=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _explain_identity_divergence(
        self,
        agent_id: Optional[int] = None,
        agent_slug: Optional[str] = None,
        window_hours: int = 24,
    ) -> str:
        """Deep dive on a single agent.

        Args:
            agent_id: Numeric agent id. One of agent_id or agent_slug
                must be supplied.
            agent_slug: Agent slug. One of agent_id or agent_slug must
                be supplied.
            window_hours: Lookback window (default 24).
        """
        if agent_id is None and not agent_slug:
            return json.dumps({"error": "Must supply either agent_id or agent_slug"})

        from modules.database import SessionLocal
        from modules.models import Agent
        from modules.services.agent_identity_coherence_service import (
            evaluate_agent_coherence,
        )

        db = SessionLocal()
        try:
            if agent_id is None:
                row = db.query(Agent).filter(Agent.slug == agent_slug).first()
                if row is None:
                    return json.dumps({"error": f"Agent not found: slug={agent_slug!r}"})
                agent_id = int(row.id)

            report = evaluate_agent_coherence(
                db,
                agent_id=int(agent_id),
                window_hours=int(window_hours),
            )
            return json.dumps(report.to_dict(), default=str)
        except ValueError as e:
            return json.dumps({"error": str(e)})
        except Exception as e:
            logger.exception("explain_identity_divergence failed: %s", e)
            return json.dumps({"error": str(e)})
        finally:
            db.close()

    @mcp_tool(
        name="get_agent_technical_identity",
        description=(
            "Return the declared technical identity snapshot for an agent: "
            "resolved model/provider, federation/AP actor, jobs, access flags, "
            "and integrity state. Read-only. Use before "
            "survey_identity_coherence to establish the declared baseline, or "
            "for self-introspection when omitting target_agent_id."
        ),
        action_cost=1,
        title="Get Agent Technical Identity",
        read_only=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_agent_technical_identity(
        self,
        target_agent_id: Optional[int] = None,
        target_agent_slug: Optional[str] = None,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> str:
        """Technical identity snapshot for self or cross-agent audit."""
        from modules.database import SessionLocal
        from modules.models import Agent
        from modules.services.agent_technical_identity_service import (
            build_agent_technical_identity,
        )

        if target_agent_id is None and not target_agent_slug and agent_id is None:
            return json.dumps({"error": "Must supply target_agent_id, target_agent_slug, or caller agent_id"})

        db = SessionLocal()
        try:
            caller = None
            if agent_id is not None:
                caller = db.query(Agent).filter(Agent.id == int(agent_id)).first()
                if caller is None:
                    return json.dumps({"error": f"Caller agent not found: id={agent_id}"})

            subject_id = target_agent_id
            if subject_id is None and target_agent_slug:
                slug_query = db.query(Agent).filter(Agent.slug == target_agent_slug.strip())
                if ecosystem_id is not None:
                    slug_query = slug_query.filter(Agent.ecosystem_id == int(ecosystem_id))
                elif caller is not None and caller.ecosystem_id is not None:
                    slug_query = slug_query.filter(Agent.ecosystem_id == int(caller.ecosystem_id))
                row = slug_query.first()
                if row is None:
                    return json.dumps({"error": f"Agent not found: slug={target_agent_slug!r}"})
                subject_id = int(row.id)

            if subject_id is None and caller is not None:
                subject_id = int(caller.id)

            if subject_id is None:
                return json.dumps({"error": "Could not resolve target agent"})

            target = db.query(Agent).filter(Agent.id == int(subject_id)).first()
            if target is None:
                return json.dumps({"error": f"Agent not found: id={subject_id}"})

            report = build_agent_technical_identity(db, target=target, caller=caller)
            return json.dumps(report.to_dict(), default=str)
        except ValueError as e:
            return json.dumps({"error": str(e)})
        except Exception as e:
            logger.exception("get_agent_technical_identity failed: %s", e)
            return json.dumps({"error": str(e)})
        finally:
            db.close()
