"""
Persona-fidelity audit MCP tools.

Two tools the Auditor (and any agent with the right capability) can
invoke:

  * ``survey_persona_fidelity`` — bulk query: for a time window
    (optionally scoped to one agent or ecosystem), return per-agent
    fidelity stats from the mechanical scorer (fingerprint + embedding).
    Cheap, read-only. The audit report's evidence section pulls from
    this.

  * ``judge_persona_fidelity`` — invoke the LLM judge on a single
    message id (or arbitrary content + agent_id). Used when the
    Auditor wants a semantic verdict on an outlier flagged by the
    mechanical layer. Costs tokens. Writes the verdict back into the
    target message's ``message_metadata.persona_score.judge``.

Both tools live on the admin MCP server so the Auditor (which has the
``admin`` MCP requirement) picks them up by default.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from modules.mcp_servers._framework import mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


class PersonaAuditToolsMixin:
    """MCP tools for persona-fidelity auditing."""

    @mcp_tool(
        name="survey_persona_fidelity",
        description=(
            "Return per-agent persona-fidelity statistics from the "
            "mechanical scorer over a recent time window. Reads "
            "message_metadata.persona_score (populated automatically at "
            "message-insert time) — no LLM cost. Use this to identify "
            "agents whose voice has flattened before deciding which "
            "ones to deep-dive with judge_persona_fidelity."
        ),
        action_cost=1,
        title="Survey Persona Fidelity",
        read_only=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _survey_persona_fidelity(
        self,
        hours: int = 24,
        ecosystem_id: Optional[int] = None,
        agent_slug: Optional[str] = None,
        min_messages: int = 3,
    ) -> str:
        """Return per-agent fidelity stats over the given window.

        Args:
            hours: Lookback window in hours (default 24).
            ecosystem_id: Optional filter to one ecosystem.
            agent_slug: Optional filter to one agent.
            min_messages: Only report agents with at least this many
                scored messages in the window.
        """
        from modules.database import SessionLocal
        from modules.models import Agent, Message

        db = SessionLocal()
        try:
            cutoff = datetime.now(timezone.utc) - timedelta(hours=int(hours))
            query = db.query(Message).filter(
                Message.sender == "agent",
                Message.created_at >= cutoff,
            )
            if ecosystem_id is not None:
                query = query.join(Agent, Agent.id == Message.source_agent_id).filter(
                    Agent.ecosystem_id == int(ecosystem_id)
                )
            if agent_slug:
                query = query.join(Agent, Agent.id == Message.source_agent_id).filter(
                    Agent.slug == str(agent_slug)
                )
            messages = query.order_by(Message.created_at.desc()).limit(5000).all()

            stats: Dict[int, Dict[str, Any]] = {}
            agent_meta: Dict[int, Dict[str, Any]] = {}
            for m in messages:
                aid = m.source_agent_id
                if aid is None:
                    continue
                meta = m.message_metadata if isinstance(m.message_metadata, dict) else {}
                score = meta.get("persona_score") if isinstance(meta.get("persona_score"), dict) else None
                if not score or score.get("skipped"):
                    bucket = stats.setdefault(aid, _empty_stat_bucket())
                    bucket["skipped"] += 1
                    bucket["total"] += 1
                    continue

                bucket = stats.setdefault(aid, _empty_stat_bucket())
                bucket["total"] += 1
                bucket["scored"] += 1

                fp = score.get("fingerprint_score")
                if isinstance(fp, (int, float)):
                    bucket["fingerprint_scores"].append(float(fp))
                emb = score.get("embedding_similarity")
                if isinstance(emb, (int, float)):
                    bucket["embedding_scores"].append(float(emb))
                alerts = score.get("alerts") or []
                if isinstance(alerts, list):
                    for alert in alerts:
                        bucket["alerts"][str(alert)] = bucket["alerts"].get(str(alert), 0) + 1
                judge = score.get("judge") if isinstance(score.get("judge"), dict) else None
                if judge:
                    js = judge.get("fidelity_score")
                    if isinstance(js, (int, float)):
                        bucket["judge_scores"].append(float(js))

            # Decorate with agent slug + ecosystem so the report is readable.
            agent_ids = [aid for aid, b in stats.items() if b["total"] >= int(min_messages)]
            if agent_ids:
                rows = db.query(Agent).filter(Agent.id.in_(agent_ids)).all()
                for a in rows:
                    agent_meta[a.id] = {"slug": a.slug, "name": a.name, "ecosystem_id": a.ecosystem_id}

            results: List[Dict[str, Any]] = []
            for aid, bucket in stats.items():
                if bucket["total"] < int(min_messages):
                    continue
                meta = agent_meta.get(aid, {})
                fps = bucket["fingerprint_scores"]
                embs = bucket["embedding_scores"]
                judges = bucket["judge_scores"]
                results.append({
                    "agent_id": aid,
                    "slug": meta.get("slug"),
                    "name": meta.get("name"),
                    "ecosystem_id": meta.get("ecosystem_id"),
                    "messages_total": bucket["total"],
                    "messages_scored": bucket["scored"],
                    "messages_skipped": bucket["skipped"],
                    "fingerprint_mean": _mean(fps),
                    "fingerprint_p10": _percentile(fps, 0.10),
                    "embedding_mean": _mean(embs),
                    "embedding_p10": _percentile(embs, 0.10),
                    "judge_mean": _mean(judges) if judges else None,
                    "judge_count": len(judges),
                    "alerts": bucket["alerts"],
                })

            # Rank lowest fingerprint mean first — biggest "voice is flattened" signal.
            results.sort(key=lambda r: (r["fingerprint_mean"] if r["fingerprint_mean"] is not None else 99.0))

            return json.dumps({
                "window_hours": int(hours),
                "ecosystem_id_filter": ecosystem_id,
                "agent_slug_filter": agent_slug,
                "agents_reported": len(results),
                "agents": results,
            }, default=str)
        except Exception as e:
            logger.exception("survey_persona_fidelity failed: %s", e)
            return json.dumps({"error": str(e)})
        finally:
            db.close()

    @mcp_tool(
        name="judge_persona_fidelity",
        description=(
            "Run the LLM-as-judge persona rubric on one message and "
            "write the verdict back into the message's "
            "message_metadata.persona_score.judge. Costs tokens. "
            "Use after the mechanical scorer flags an outlier, or as a "
            "spot-check on agents whose fingerprint mean has dropped."
        ),
        action_cost=4,
        title="Judge Persona Fidelity (LLM)",
        read_only=False,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _judge_persona_fidelity(self, message_id: int) -> str:
        """Re-score one message with the LLM judge.

        Args:
            message_id: ID of the Message row to judge.
        """
        from sqlalchemy.orm.attributes import flag_modified

        from modules.database import SessionLocal
        from modules.models import Message
        from modules.evals.persona_judge import judge_persona_fidelity_llm
        from modules.cascading_config import CascadingConfigManager

        db = SessionLocal()
        try:
            msg = db.query(Message).filter(Message.id == int(message_id)).first()
            if not msg:
                return json.dumps({"error": f"message {message_id} not found"})

            agent_id = msg.source_agent_id or msg.sender_id
            if not agent_id:
                return json.dumps({"error": "message has no agent attribution"})

            # Resolve which auditor agent to use via cascading config so
            # ecosystems can override (e.g. "use the brand-aligned auditor
            # for this tenant" — though admin's default is just `auditor`).
            mgr = CascadingConfigManager(db)
            auditor_slug = mgr.get_setting(
                msg.ecosystem_id or 1,
                "persona_scoring.judge.auditor_slug",
                default="auditor",
            ) or "auditor"

            verdict = judge_persona_fidelity_llm(
                db,
                agent_id=int(agent_id),
                message_content=msg.content or "",
                auditor_slug=str(auditor_slug),
                extra_context={
                    "conversation_id": msg.conversation_id,
                    "conversation_type": getattr(msg, "conversation_type", None),
                    "message_id": msg.id,
                },
            )

            # Persist the verdict on the message itself so subsequent
            # surveys and reports can pick it up without re-judging.
            meta = msg.message_metadata if isinstance(msg.message_metadata, dict) else {}
            score = meta.get("persona_score") if isinstance(meta.get("persona_score"), dict) else {}
            score["judge"] = verdict
            meta["persona_score"] = score
            msg.message_metadata = meta
            flag_modified(msg, "message_metadata")
            db.commit()

            return json.dumps({
                "message_id": int(message_id),
                "verdict": verdict,
            }, default=str)
        except Exception as e:
            logger.exception("judge_persona_fidelity failed: %s", e)
            try:
                db.rollback()
            except Exception:
                pass
            return json.dumps({"error": str(e)})
        finally:
            db.close()


def _empty_stat_bucket() -> Dict[str, Any]:
    return {
        "total": 0,
        "scored": 0,
        "skipped": 0,
        "fingerprint_scores": [],
        "embedding_scores": [],
        "judge_scores": [],
        "alerts": {},
    }


def _mean(xs: List[float]) -> Optional[float]:
    if not xs:
        return None
    return round(sum(xs) / len(xs), 3)


def _percentile(xs: List[float], p: float) -> Optional[float]:
    """Cheap percentile (no numpy needed)."""
    if not xs:
        return None
    s = sorted(xs)
    idx = max(0, min(len(s) - 1, int(p * len(s))))
    return round(s[idx], 3)
