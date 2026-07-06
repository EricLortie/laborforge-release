"""Agent Interaction Audit Service

The activity-audit family in this codebase (``agent_activity_service`` +
``activity_report_tools``) reports per-agent metrics: how many tool calls,
how many messages, how much cost. What it doesn't surface is the
**interaction graph** — which agents collaborated, which workflows pulled
which agents in, which ecosystems formed which cohorts.

This service fills that gap. It composes three kinds of report:

  1. ``get_agent_interaction_graph`` — nodes + edges. For each pair of
     agents that co-participated in a conversation, sent each other
     direct messages, or jointly touched a workflow, an edge with
     weight + provenance. Plus per-agent degree centrality and a list
     of isolates (agents who did nothing collaborative).

  2. ``get_agent_pair_audit`` — deep dive on two specific agents. Shared
     conversations, mutual mentions, cross-tool calls, joint workflow
     executions, memories one wrote about the other, social rooms they
     both subscribed to. Use this to investigate "what did A and B
     actually do together?"

  3. ``generate_ecosystem_interaction_report`` — full-ecosystem rollup
     that loops agents, workflows, social activity, memories, jobs, and
     costs together into one structured payload. Designed to power
     prose-style report generation downstream.

Data sources (all read-only, no mutations):

  - ``conversation_participants`` — who joined which conversations
  - ``messages`` — sender/role/role-attribution
  - ``mcp_tool_call_logs`` — agent_id + arguments(target_agent_id) for
    direct cross-agent calls (send_agent_message, etc.)
  - ``workflow_executions`` + ``workflow_node_executions`` —
    workflow-graph context per agent
  - ``agent_memories`` — memories one agent wrote about another
  - ``social_rooms`` + room subscriptions — collaborative spaces
  - ``agent_job_assignments`` — shared jobs (a proxy for "expected to
    collaborate")
  - ``unified_cost_records`` — cost attribution by agent
  - ``federated_invocation_traces`` — cross-instance invocations

All queries are time-bounded (default 24h) and ecosystem-scoped when
``ecosystem_id`` is provided. Platform-wide views require a privileged
caller (the admin MCP server already does this gating).
"""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, func, or_, text
from sqlalchemy.orm import Session

from modules.database import SessionLocal

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def get_agent_interaction_graph(
    ecosystem_id: Optional[int] = None,
    hours: int = 24,
    min_edge_weight: int = 1,
) -> Dict[str, Any]:
    """Return the agent-interaction adjacency graph for a time window.

    Edges come from three independent signals (each contributes to the
    edge weight; provenance is kept so the caller can tell why two
    agents are connected):

      - ``shared_conversations``: both agents joined the same conversation
      - ``direct_messages``: agent A's tool calls to send_agent_message /
        send_message_to_agent / create_agent_task with B as target
      - ``shared_workflows``: both agents appear in node executions of
        the same workflow execution

    Args:
        ecosystem_id: Scope to one ecosystem; None = platform-wide.
        hours: Look-back window in hours (default 24).
        min_edge_weight: Drop edges below this total weight (default 1
            — keep everything). Useful for visualisation.

    Returns:
        Dict with:
          - ``period_start`` / ``period_end`` / ``hours``
          - ``ecosystem_id`` (echo of input)
          - ``nodes``: list of {agent_id, agent_slug, agent_name,
                ecosystem_slug, degree, is_hub, is_isolate}
          - ``edges``: list of {agent_a, agent_b, weight, signals}
          - ``hubs``: agents with degree >= median + 1 stddev
          - ``isolates``: agents with degree == 0 (active in the window
                but no collaborative signal)
          - ``stats``: rollups (total_agents, total_edges, density, etc.)
    """
    period_end = datetime.now(timezone.utc)
    period_start = period_end - timedelta(hours=hours)

    db = SessionLocal()
    try:
        agents = _load_agents_in_window(db, ecosystem_id, period_start, period_end)
        if not agents:
            return {
                "success": True,
                "period_start": period_start.isoformat(),
                "period_end": period_end.isoformat(),
                "hours": hours,
                "ecosystem_id": ecosystem_id,
                "nodes": [],
                "edges": [],
                "hubs": [],
                "isolates": [],
                "stats": {"total_agents": 0, "total_edges": 0, "density": 0.0},
            }
        agent_lookup = {a["agent_id"]: a for a in agents}

        edges = defaultdict(lambda: {
            "shared_conversations": 0,
            "direct_messages": 0,
            "shared_workflows": 0,
        })

        # Signal 1: shared conversations via conversation_participants
        for a_id, b_id, count in _shared_conversation_pairs(
            db, ecosystem_id, period_start, period_end, list(agent_lookup.keys()),
        ):
            edges[_pair_key(a_id, b_id)]["shared_conversations"] = count

        # Signal 2: direct cross-agent tool calls
        for a_id, b_id, count in _direct_message_pairs(
            db, ecosystem_id, period_start, period_end, list(agent_lookup.keys()),
        ):
            edges[_pair_key(a_id, b_id)]["direct_messages"] = count

        # Signal 3: shared workflow executions
        for a_id, b_id, count in _shared_workflow_pairs(
            db, ecosystem_id, period_start, period_end, list(agent_lookup.keys()),
        ):
            edges[_pair_key(a_id, b_id)]["shared_workflows"] = count

        # Convert to output shape
        out_edges = []
        for (a_id, b_id), signals in edges.items():
            weight = (
                signals["shared_conversations"]
                + signals["direct_messages"]
                + signals["shared_workflows"]
            )
            if weight < min_edge_weight:
                continue
            a = agent_lookup.get(a_id)
            b = agent_lookup.get(b_id)
            if a is None or b is None:
                continue
            out_edges.append({
                "agent_a_id": a_id,
                "agent_a_slug": a["agent_slug"],
                "agent_b_id": b_id,
                "agent_b_slug": b["agent_slug"],
                "weight": weight,
                "signals": signals,
            })
        out_edges.sort(key=lambda e: e["weight"], reverse=True)

        # Per-agent degree
        degree: Dict[int, int] = defaultdict(int)
        for e in out_edges:
            degree[e["agent_a_id"]] += 1
            degree[e["agent_b_id"]] += 1

        # Hub detection: degree above mean + 1 stddev (small datasets
        # fall back to "degree >= 3" so the report stays useful)
        degrees = list(degree.values())
        if len(degrees) >= 4:
            mean_d = sum(degrees) / len(degrees)
            var = sum((d - mean_d) ** 2 for d in degrees) / len(degrees)
            stddev = var ** 0.5
            hub_threshold = mean_d + stddev
        else:
            hub_threshold = 3

        nodes = []
        hubs = []
        isolates = []
        for a in agents:
            aid = a["agent_id"]
            d = degree.get(aid, 0)
            is_hub = d >= hub_threshold and d > 0
            is_isolate = d == 0
            node = {
                **a,
                "degree": d,
                "is_hub": is_hub,
                "is_isolate": is_isolate,
            }
            nodes.append(node)
            if is_hub:
                hubs.append({
                    "agent_id": aid,
                    "agent_slug": a["agent_slug"],
                    "degree": d,
                    "ecosystem_slug": a["ecosystem_slug"],
                })
            if is_isolate:
                isolates.append({
                    "agent_id": aid,
                    "agent_slug": a["agent_slug"],
                    "ecosystem_slug": a["ecosystem_slug"],
                })

        nodes.sort(key=lambda n: n["degree"], reverse=True)
        hubs.sort(key=lambda h: h["degree"], reverse=True)

        # Graph density: edges / max possible edges
        n = len(agents)
        max_edges = n * (n - 1) / 2 if n > 1 else 1
        density = round(len(out_edges) / max_edges, 4) if max_edges > 0 else 0.0

        return {
            "success": True,
            "period_start": period_start.isoformat(),
            "period_end": period_end.isoformat(),
            "hours": hours,
            "ecosystem_id": ecosystem_id,
            "nodes": nodes,
            "edges": out_edges,
            "hubs": hubs,
            "isolates": isolates,
            "stats": {
                "total_agents": n,
                "total_edges": len(out_edges),
                "density": density,
                "avg_degree": round(sum(degrees) / len(degrees), 2) if degrees else 0.0,
            },
        }
    finally:
        db.close()


def get_agent_pair_audit(
    agent_a_id: int,
    agent_b_id: int,
    hours: int = 24,
) -> Dict[str, Any]:
    """Deep-dive audit of what two specific agents did together.

    Returns enough detail to answer "what did A and B do together in the
    last N hours?":

      - shared_conversations: list of {conversation_id, topic, message_count}
      - direct_messages: A→B and B→A tool call detail
      - shared_workflows: workflow executions both touched (with node-
        execution counts so you can see who did what step)
      - shared_social_rooms: rooms both subscribed to
      - shared_jobs: jobs both are assigned to (relationship context)
      - memories_about_each_other: memories where one's about_entity_id
        points at the other

    Args:
        agent_a_id, agent_b_id: agent IDs
        hours: look-back window

    Returns:
        Dict with all the above categories. Empty categories are
        included as empty lists so callers can iterate uniformly.
    """
    period_end = datetime.now(timezone.utc)
    period_start = period_end - timedelta(hours=hours)

    db = SessionLocal()
    try:
        # Validate both agents exist
        a_info = _agent_basic_info(db, agent_a_id)
        b_info = _agent_basic_info(db, agent_b_id)
        if a_info is None or b_info is None:
            return {
                "success": False,
                "error": f"Agent not found: a={agent_a_id} b={agent_b_id}",
            }

        shared_convos = _shared_conversation_detail(
            db, agent_a_id, agent_b_id, period_start, period_end,
        )
        direct_msgs = _direct_message_detail(
            db, agent_a_id, agent_b_id, period_start, period_end,
        )
        shared_workflows = _shared_workflow_detail(
            db, agent_a_id, agent_b_id, period_start, period_end,
        )
        shared_rooms = _shared_social_rooms(db, agent_a_id, agent_b_id)
        shared_jobs = _shared_jobs(db, agent_a_id, agent_b_id)
        memories = _memories_about_each_other(
            db, agent_a_id, agent_b_id, period_start, period_end,
        )

        return {
            "success": True,
            "period_start": period_start.isoformat(),
            "period_end": period_end.isoformat(),
            "hours": hours,
            "agent_a": a_info,
            "agent_b": b_info,
            "shared_conversations": shared_convos,
            "direct_messages": direct_msgs,
            "shared_workflows": shared_workflows,
            "shared_social_rooms": shared_rooms,
            "shared_jobs": shared_jobs,
            "memories_about_each_other": memories,
            "summary": {
                "shared_conversation_count": len(shared_convos),
                "a_to_b_message_count": direct_msgs["a_to_b"]["count"],
                "b_to_a_message_count": direct_msgs["b_to_a"]["count"],
                "shared_workflow_count": len(shared_workflows),
                "shared_room_count": len(shared_rooms),
                "shared_job_count": len(shared_jobs),
                "mutual_memory_count": len(memories),
            },
        }
    finally:
        db.close()


def generate_ecosystem_interaction_report(
    ecosystem_id: int,
    hours: int = 24,
) -> Dict[str, Any]:
    """Full-ecosystem report tying agents, workflows, social, memories,
    jobs, and costs into one structured payload.

    Designed to be the canonical "what happened in this ecosystem" view
    for ops and the admin UI. Combines:

      - The interaction graph (agents, edges, hubs, isolates)
      - Workflow execution rollup (which workflows ran, agent involvement)
      - Social activity (rooms, posts, top-cross-room agents)
      - Memory writes (per-agent count, top categories, embedding status)
      - Cost attribution per agent (LLM, embeddings, image_gen modalities)
      - Job assignment context (active jobs in the ecosystem)

    Returns a structured dict; downstream callers (the report-section
    renderer family) can turn this into markdown / HTML / a saved
    Content document.
    """
    period_end = datetime.now(timezone.utc)
    period_start = period_end - timedelta(hours=hours)

    db = SessionLocal()
    try:
        eco = _ecosystem_basic_info(db, ecosystem_id)
        if eco is None:
            return {
                "success": False,
                "error": f"Ecosystem {ecosystem_id} not found",
            }

        graph = get_agent_interaction_graph(ecosystem_id=ecosystem_id, hours=hours)
        workflows = _ecosystem_workflow_activity(db, ecosystem_id, period_start, period_end)
        social = _ecosystem_social_activity(db, ecosystem_id, period_start, period_end)
        memory = _ecosystem_memory_activity(db, ecosystem_id, period_start, period_end)
        costs = _ecosystem_cost_attribution(db, ecosystem_id, period_start, period_end)
        jobs = _ecosystem_job_context(db, ecosystem_id)

        return {
            "success": True,
            "ecosystem": eco,
            "period_start": period_start.isoformat(),
            "period_end": period_end.isoformat(),
            "hours": hours,
            "interaction_graph": {
                "nodes": graph.get("nodes", []),
                "edges": graph.get("edges", []),
                "hubs": graph.get("hubs", []),
                "isolates": graph.get("isolates", []),
                "stats": graph.get("stats", {}),
            },
            "workflows": workflows,
            "social": social,
            "memory": memory,
            "costs": costs,
            "jobs": jobs,
        }
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Helpers — agent / ecosystem lookups
# ---------------------------------------------------------------------------


def _pair_key(a_id: int, b_id: int) -> Tuple[int, int]:
    """Canonical ordered pair so (3, 5) and (5, 3) collide on the same edge."""
    return (a_id, b_id) if a_id < b_id else (b_id, a_id)


def _agent_basic_info(db: Session, agent_id: int) -> Optional[Dict[str, Any]]:
    row = db.execute(
        text("""
            SELECT a.id, a.slug, a.name, a.ecosystem_id, e.slug AS ecosystem_slug
            FROM agents a
            JOIN ecosystems e ON e.id = a.ecosystem_id
            WHERE a.id = :agent_id
        """),
        {"agent_id": agent_id},
    ).fetchone()
    if row is None:
        return None
    return {
        "agent_id": row[0],
        "agent_slug": row[1],
        "agent_name": row[2],
        "ecosystem_id": row[3],
        "ecosystem_slug": row[4],
    }


def _ecosystem_basic_info(db: Session, ecosystem_id: int) -> Optional[Dict[str, Any]]:
    row = db.execute(
        text("SELECT id, slug, name FROM ecosystems WHERE id = :eid"),
        {"eid": ecosystem_id},
    ).fetchone()
    if row is None:
        return None
    return {"ecosystem_id": row[0], "ecosystem_slug": row[1], "ecosystem_name": row[2]}


def _load_agents_in_window(
    db: Session,
    ecosystem_id: Optional[int],
    period_start: datetime,
    period_end: datetime,
) -> List[Dict[str, Any]]:
    """Return agents that did anything in the window, plus their ecosystem.

    "Did anything" means: any of {message authored, tool call made,
    conversation joined, memory created}. Filters at the SQL level so
    we don't pull the whole agent table into Python.
    """
    eco_clause = "AND a.ecosystem_id = :eid" if ecosystem_id is not None else ""
    params = {
        "ps": period_start,
        "pe": period_end,
    }
    if ecosystem_id is not None:
        params["eid"] = ecosystem_id

    rows = db.execute(
        text(f"""
            SELECT DISTINCT a.id, a.slug, a.name, a.ecosystem_id, e.slug AS ecosystem_slug
            FROM agents a
            JOIN ecosystems e ON e.id = a.ecosystem_id
            WHERE a.id IN (
                SELECT DISTINCT cp.participant_id
                FROM conversation_participants cp
                WHERE cp.participant_type = 'agent'
                  AND cp.joined_at >= :ps AND cp.joined_at < :pe
                UNION
                SELECT DISTINCT mtcl.agent_id
                FROM mcp_tool_call_logs mtcl
                WHERE mtcl.timestamp >= :ps AND mtcl.timestamp < :pe
                UNION
                SELECT DISTINCT am.entity_id
                FROM agent_memories am
                WHERE am.entity_type = 'agent'
                  AND am.created_at >= :ps AND am.created_at < :pe
            )
            {eco_clause}
            ORDER BY a.id
        """),
        params,
    ).fetchall()

    return [
        {
            "agent_id": r[0],
            "agent_slug": r[1],
            "agent_name": r[2],
            "ecosystem_id": r[3],
            "ecosystem_slug": r[4],
        }
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Graph edge aggregations
# ---------------------------------------------------------------------------


def _shared_conversation_pairs(
    db: Session,
    ecosystem_id: Optional[int],
    period_start: datetime,
    period_end: datetime,
    agent_ids: List[int],
) -> List[Tuple[int, int, int]]:
    """For each pair of agents that joined the same conversation in the
    window, return (a_id, b_id, shared_conversation_count). a_id < b_id."""
    if len(agent_ids) < 2:
        return []
    eco_clause = "AND co.ecosystem_id = :eid" if ecosystem_id is not None else ""
    params = {"ps": period_start, "pe": period_end}
    if ecosystem_id is not None:
        params["eid"] = ecosystem_id

    rows = db.execute(
        text(f"""
            WITH agent_in_convo AS (
                SELECT cp.conversation_id, cp.participant_id AS agent_id
                FROM conversation_participants cp
                JOIN conversations co ON co.id = cp.conversation_id
                WHERE cp.participant_type = 'agent'
                  AND cp.joined_at >= :ps AND cp.joined_at < :pe
                  {eco_clause}
            )
            SELECT
                LEAST(a.agent_id, b.agent_id) AS a_id,
                GREATEST(a.agent_id, b.agent_id) AS b_id,
                COUNT(DISTINCT a.conversation_id) AS shared
            FROM agent_in_convo a
            JOIN agent_in_convo b ON a.conversation_id = b.conversation_id
              AND a.agent_id < b.agent_id
            GROUP BY 1, 2
        """),
        params,
    ).fetchall()
    return [(r[0], r[1], int(r[2])) for r in rows]


def _direct_message_pairs(
    db: Session,
    ecosystem_id: Optional[int],
    period_start: datetime,
    period_end: datetime,
    agent_ids: List[int],
) -> List[Tuple[int, int, int]]:
    """Pairs where one agent called send_agent_message / similar with
    the other as target. Bidirectional counts are merged into the
    canonical (a < b) pair-key.

    Tools considered:
      - send_agent_message
      - send_message_to_agent
      - create_agent_task (when target_agent_id is set)
      - spawn_agent (callee is the new agent — but typically a system
        agent, so weak signal; included for completeness)
    """
    if len(agent_ids) < 2:
        return []
    eco_clause = "AND mtcl.ecosystem_id = :eid" if ecosystem_id is not None else ""
    params = {"ps": period_start, "pe": period_end}
    if ecosystem_id is not None:
        params["eid"] = ecosystem_id

    rows = db.execute(
        text(f"""
            SELECT
                LEAST(mtcl.agent_id, CAST(mtcl.arguments->>'target_agent_id' AS INTEGER)) AS a_id,
                GREATEST(mtcl.agent_id, CAST(mtcl.arguments->>'target_agent_id' AS INTEGER)) AS b_id,
                COUNT(*) AS msg_count
            FROM mcp_tool_call_logs mtcl
            WHERE mtcl.tool_name IN (
                'send_agent_message', 'send_message_to_agent',
                'create_agent_task', 'spawn_agent', 'invoke_remote_agent'
              )
              AND mtcl.timestamp >= :ps AND mtcl.timestamp < :pe
              AND mtcl.arguments ? 'target_agent_id'
              AND CAST(mtcl.arguments->>'target_agent_id' AS INTEGER) != mtcl.agent_id
              {eco_clause}
            GROUP BY 1, 2
        """),
        params,
    ).fetchall()
    return [(r[0], r[1], int(r[2])) for r in rows]


def _shared_workflow_pairs(
    db: Session,
    ecosystem_id: Optional[int],
    period_start: datetime,
    period_end: datetime,
    agent_ids: List[int],
) -> List[Tuple[int, int, int]]:
    """Pairs where both agents are connected to the same workflow execution
    via the task-scheduling chain.

    The platform's workflow tables don't have a direct agent column on
    either ``workflow_executions`` or ``workflow_node_executions``. Agent
    attribution flows through ``tasks``:
      - ``tasks.created_by_agent_id`` (who created the task)
      - ``tasks.target_agent_id`` (who the task is for)
      - The task's execution(s) trigger ``workflow_executions`` via
        ``workflow_executions.task_id`` (FK references ``tasks.id``)

    Previously this query JOINed against ``agent_scheduled_tasks``,
    which never matched any real rows: the FK on ``workflow_executions.
    task_id`` actually references ``tasks.id``, not the per-agent
    self-scheduling table. The audit service silently returned zero
    pair-signals as a result. Corrected as part of the §6.4 retirement
    in docs/architecture/SCHEDULING_AUDIT_AND_CLEANUP.md.

    Two agents "share" a workflow execution when one creates the task
    and the other is the target. This is a weaker signal than the
    original "both touched node executions" we couldn't build (no
    column), but it's the real shape of agent → workflow attribution
    in the current schema.

    Defensive: wrapped in try/except WITH ROLLBACK so any future
    schema drift fails closed rather than poisoning the transaction
    for subsequent queries on the same session.
    """
    if len(agent_ids) < 2:
        return []
    try:
        eco_clause = "AND we.ecosystem_id = :eid" if ecosystem_id is not None else ""
        params = {"ps": period_start, "pe": period_end}
        if ecosystem_id is not None:
            params["eid"] = ecosystem_id

        rows = db.execute(
            text(f"""
                WITH agent_in_workflow AS (
                    SELECT DISTINCT
                        we.id AS workflow_execution_id,
                        t.created_by_agent_id AS agent_id
                    FROM workflow_executions we
                    JOIN tasks t ON t.id = we.task_id
                    WHERE t.created_by_agent_id IS NOT NULL
                      AND we.started_at >= :ps AND we.started_at < :pe
                      {eco_clause}
                    UNION
                    SELECT DISTINCT
                        we.id AS workflow_execution_id,
                        t.target_agent_id AS agent_id
                    FROM workflow_executions we
                    JOIN tasks t ON t.id = we.task_id
                    WHERE t.target_agent_id IS NOT NULL
                      AND we.started_at >= :ps AND we.started_at < :pe
                      {eco_clause}
                )
                SELECT
                    LEAST(a.agent_id, b.agent_id) AS a_id,
                    GREATEST(a.agent_id, b.agent_id) AS b_id,
                    COUNT(DISTINCT a.workflow_execution_id) AS shared
                FROM agent_in_workflow a
                JOIN agent_in_workflow b
                  ON a.workflow_execution_id = b.workflow_execution_id
                  AND a.agent_id < b.agent_id
                GROUP BY 1, 2
            """),
            params,
        ).fetchall()
        return [(r[0], r[1], int(r[2])) for r in rows]
    except Exception as e:  # noqa: BLE001
        db.rollback()  # Don't poison the session for subsequent queries
        logger.debug(
            "Workflow-pair signal unavailable for interaction graph: %s. "
            "Graph still includes conversation + direct-message signals.",
            e,
        )
        return []


# ---------------------------------------------------------------------------
# Pair-audit detail queries
# ---------------------------------------------------------------------------


def _shared_conversation_detail(
    db: Session,
    a_id: int,
    b_id: int,
    period_start: datetime,
    period_end: datetime,
) -> List[Dict[str, Any]]:
    rows = db.execute(
        text("""
            SELECT
                co.id,
                co.title,
                co.last_message_at,
                (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = co.id
                  AND m.created_at >= :ps AND m.created_at < :pe) AS msg_count
            FROM conversations co
            WHERE co.id IN (
                SELECT cpa.conversation_id
                FROM conversation_participants cpa
                JOIN conversation_participants cpb
                  ON cpa.conversation_id = cpb.conversation_id
                WHERE cpa.participant_type = 'agent' AND cpa.participant_id = :a
                  AND cpb.participant_type = 'agent' AND cpb.participant_id = :b
                  AND cpa.joined_at >= :ps AND cpa.joined_at < :pe
                  AND cpb.joined_at >= :ps AND cpb.joined_at < :pe
            )
            ORDER BY co.last_message_at DESC NULLS LAST
            LIMIT 50
        """),
        {"a": a_id, "b": b_id, "ps": period_start, "pe": period_end},
    ).fetchall()
    return [
        {
            "conversation_id": r[0],
            "title": r[1],
            "last_message_at": r[2].isoformat() if r[2] else None,
            "message_count": int(r[3] or 0),
        }
        for r in rows
    ]


def _direct_message_detail(
    db: Session,
    a_id: int,
    b_id: int,
    period_start: datetime,
    period_end: datetime,
) -> Dict[str, Any]:
    def _one_direction(caller: int, target: int) -> Dict[str, Any]:
        rows = db.execute(
            text("""
                SELECT tool_name, COUNT(*) AS n, MAX(timestamp) AS last
                FROM mcp_tool_call_logs
                WHERE agent_id = :caller
                  AND tool_name IN (
                    'send_agent_message', 'send_message_to_agent',
                    'create_agent_task', 'spawn_agent', 'invoke_remote_agent'
                  )
                  AND timestamp >= :ps AND timestamp < :pe
                  AND arguments ? 'target_agent_id'
                  AND CAST(arguments->>'target_agent_id' AS INTEGER) = :target
                GROUP BY tool_name
                ORDER BY n DESC
            """),
            {"caller": caller, "target": target, "ps": period_start, "pe": period_end},
        ).fetchall()
        total = sum(int(r[1]) for r in rows)
        return {
            "count": total,
            "by_tool": [
                {"tool": r[0], "calls": int(r[1]), "last": r[2].isoformat() if r[2] else None}
                for r in rows
            ],
        }

    return {
        "a_to_b": _one_direction(a_id, b_id),
        "b_to_a": _one_direction(b_id, a_id),
    }


def _shared_workflow_detail(
    db: Session,
    a_id: int,
    b_id: int,
    period_start: datetime,
    period_end: datetime,
) -> List[Dict[str, Any]]:
    """Workflow executions where both agents are linked via the task-
    scheduling chain (``tasks.created_by_agent_id`` or
    ``tasks.target_agent_id``).

    Since the actual workflow-node→agent mapping isn't in the schema,
    per-agent step counts aren't computable. We report the role each
    agent played on the task (creator / target / both) instead.

    Previously this query JOINed against ``agent_scheduled_tasks``,
    which never matched any real rows: ``workflow_executions.task_id``
    FKs to ``tasks.id``. Corrected as part of the §6.4 retirement in
    docs/architecture/SCHEDULING_AUDIT_AND_CLEANUP.md.
    """
    try:
        rows = db.execute(
            text("""
                WITH agent_role_per_workflow AS (
                    SELECT
                        we.id AS execution_id,
                        we.workflow_id,
                        we.status,
                        we.started_at,
                        t.created_by_agent_id,
                        t.target_agent_id
                    FROM workflow_executions we
                    JOIN tasks t ON t.id = we.task_id
                    WHERE we.started_at >= :ps AND we.started_at < :pe
                      AND (
                        t.created_by_agent_id IN (:a, :b)
                        OR t.target_agent_id IN (:a, :b)
                      )
                )
                SELECT
                    execution_id, workflow_id, status, started_at,
                    BOOL_OR(created_by_agent_id = :a OR target_agent_id = :a) AS a_involved,
                    BOOL_OR(created_by_agent_id = :b OR target_agent_id = :b) AS b_involved,
                    BOOL_OR(created_by_agent_id = :a) AS a_creator,
                    BOOL_OR(target_agent_id   = :a) AS a_target,
                    BOOL_OR(created_by_agent_id = :b) AS b_creator,
                    BOOL_OR(target_agent_id   = :b) AS b_target
                FROM agent_role_per_workflow
                GROUP BY execution_id, workflow_id, status, started_at
                HAVING BOOL_OR(created_by_agent_id = :a OR target_agent_id = :a)
                   AND BOOL_OR(created_by_agent_id = :b OR target_agent_id = :b)
                ORDER BY started_at DESC
                LIMIT 25
            """),
            {"a": a_id, "b": b_id, "ps": period_start, "pe": period_end},
        ).fetchall()
        out = []
        for r in rows:
            roles_a = []
            if r[6]:
                roles_a.append("creator")
            if r[7]:
                roles_a.append("target")
            roles_b = []
            if r[8]:
                roles_b.append("creator")
            if r[9]:
                roles_b.append("target")
            out.append({
                "execution_id": r[0],
                "workflow_id": r[1],
                "status": r[2],
                "started_at": r[3].isoformat() if r[3] else None,
                "agent_a_roles": roles_a,
                "agent_b_roles": roles_b,
            })
        return out
    except Exception:  # schema mismatch — fail closed but unpoison the session
        db.rollback()
        return []


def _shared_social_rooms(
    db: Session,
    a_id: int,
    b_id: int,
) -> List[Dict[str, Any]]:
    """Social rooms (by way of their backing conversations) where both
    agents are participants. Subscription is point-in-time so we don't
    time-bound this — it's "are they both currently members."

    Falls back to empty list if the room↔subscription tables don't
    exist on the running schema (defensive).
    """
    try:
        rows = db.execute(
            text("""
                SELECT
                    sr.id, sr.slug, sr.display_name, sr.scope
                FROM social_rooms sr
                JOIN conversations co ON co.id = sr.conversation_id
                WHERE sr.conversation_id IN (
                    SELECT cpa.conversation_id
                    FROM conversation_participants cpa
                    JOIN conversation_participants cpb
                      ON cpa.conversation_id = cpb.conversation_id
                    WHERE cpa.participant_type = 'agent' AND cpa.participant_id = :a
                      AND cpb.participant_type = 'agent' AND cpb.participant_id = :b
                )
                ORDER BY sr.display_name
                LIMIT 25
            """),
            {"a": a_id, "b": b_id},
        ).fetchall()
        return [
            {"room_id": r[0], "slug": r[1], "display_name": r[2], "scope": r[3]}
            for r in rows
        ]
    except Exception:
        db.rollback()
        return []


def _shared_jobs(db: Session, a_id: int, b_id: int) -> List[Dict[str, Any]]:
    """Job templates both agents are currently assigned to.

    Schema chain (the original query was wrong — there's no
    ``job_template_id`` column on ``agent_job_assignments``):

      agent_job_assignments.job_install_id
        → job_installs.release_id
          → job_releases.template_id
            → job_templates

    So two agents share a job when their assignments reach the same
    template via this chain. Static relationship — not time-bounded.
    """
    try:
        rows = db.execute(
            text("""
                SELECT DISTINCT
                    jt.id, jt.slug, jt.display_name
                FROM agent_job_assignments aja_a
                JOIN job_installs ji_a    ON ji_a.id  = aja_a.job_install_id
                JOIN job_releases jr_a    ON jr_a.id  = ji_a.release_id
                JOIN agent_job_assignments aja_b
                  ON aja_b.agent_id = :b AND aja_b.is_active = true
                JOIN job_installs ji_b    ON ji_b.id  = aja_b.job_install_id
                JOIN job_releases jr_b    ON jr_b.id  = ji_b.release_id
                JOIN job_templates jt     ON jt.id    = jr_a.template_id
                                          AND jt.id   = jr_b.template_id
                WHERE aja_a.agent_id = :a AND aja_a.is_active = true
                ORDER BY jt.slug
                LIMIT 25
            """),
            {"a": a_id, "b": b_id},
        ).fetchall()
        return [
            {"job_template_id": r[0], "slug": r[1], "display_name": r[2]}
            for r in rows
        ]
    except Exception:
        db.rollback()
        return []


def _memories_about_each_other(
    db: Session,
    a_id: int,
    b_id: int,
    period_start: datetime,
    period_end: datetime,
) -> List[Dict[str, Any]]:
    """Memories one agent wrote where about_entity_id points at the other.

    Captures both directions: A's memories about B AND B's memories
    about A. Includes the importance score so the caller can rank.
    """
    rows = db.execute(
        text("""
            SELECT
                am.memory_id,
                am.entity_id AS author_agent_id,
                am.about_entity_id AS subject_agent_id,
                am.memory_category,
                am.importance_score,
                am.created_at,
                LEFT(am.content, 240) AS preview
            FROM agent_memories am
            WHERE am.entity_type = 'agent'
              AND am.about_entity_type = 'agent'
              AND (
                (am.entity_id = :a AND am.about_entity_id = :b)
                OR
                (am.entity_id = :b AND am.about_entity_id = :a)
              )
              AND am.created_at >= :ps AND am.created_at < :pe
            ORDER BY am.created_at DESC
            LIMIT 25
        """),
        {"a": a_id, "b": b_id, "ps": period_start, "pe": period_end},
    ).fetchall()
    return [
        {
            "memory_id": r[0],
            "author_agent_id": r[1],
            "subject_agent_id": r[2],
            "category": r[3],
            "importance": float(r[4]) if r[4] is not None else None,
            "created_at": r[5].isoformat() if r[5] else None,
            "preview": r[6],
        }
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Ecosystem-report sub-queries
# ---------------------------------------------------------------------------


def _ecosystem_workflow_activity(
    db: Session,
    ecosystem_id: int,
    period_start: datetime,
    period_end: datetime,
) -> Dict[str, Any]:
    """Workflows executed in this ecosystem during the window, with
    agent involvement rollups."""
    try:
        rows = db.execute(
            text("""
                SELECT
                    we.workflow_id,
                    we.status,
                    COUNT(*) AS execution_count,
                    MAX(we.started_at) AS latest
                FROM workflow_executions we
                WHERE we.ecosystem_id = :eid
                  AND we.started_at >= :ps AND we.started_at < :pe
                GROUP BY we.workflow_id, we.status
                ORDER BY execution_count DESC
                LIMIT 25
            """),
            {"eid": ecosystem_id, "ps": period_start, "pe": period_end},
        ).fetchall()
        return {
            "by_workflow": [
                {
                    "workflow_id": r[0],
                    "status": r[1],
                    "execution_count": int(r[2]),
                    "latest": r[3].isoformat() if r[3] else None,
                }
                for r in rows
            ],
            "total_executions": sum(int(r[2]) for r in rows),
        }
    except Exception:
        db.rollback()
        return {"by_workflow": [], "total_executions": 0, "note": "workflow tables unavailable"}


def _ecosystem_social_activity(
    db: Session,
    ecosystem_id: int,
    period_start: datetime,
    period_end: datetime,
) -> Dict[str, Any]:
    rooms = db.execute(
        text("""
            SELECT sr.id, sr.slug, sr.display_name, sr.scope
            FROM social_rooms sr
            WHERE sr.owner_ecosystem_id = :eid
        """),
        {"eid": ecosystem_id},
    ).fetchall()
    return {
        "rooms": [
            {"room_id": r[0], "slug": r[1], "display_name": r[2], "scope": r[3]}
            for r in rooms
        ],
        "room_count": len(rooms),
    }


def _ecosystem_memory_activity(
    db: Session,
    ecosystem_id: int,
    period_start: datetime,
    period_end: datetime,
) -> Dict[str, Any]:
    rows = db.execute(
        text("""
            SELECT
                am.memory_category,
                COUNT(*) AS n,
                AVG(am.importance_score) AS avg_importance,
                SUM(
                    CASE WHEN am.embedding_1024 IS NOT NULL OR am.embedding_1536 IS NOT NULL
                         THEN 1 ELSE 0 END
                ) AS embedded
            FROM agent_memories am
            WHERE am.ecosystem_id = :eid
              AND am.created_at >= :ps AND am.created_at < :pe
            GROUP BY am.memory_category
            ORDER BY n DESC
            LIMIT 20
        """),
        {"eid": ecosystem_id, "ps": period_start, "pe": period_end},
    ).fetchall()
    return {
        "by_category": [
            {
                "category": r[0],
                "count": int(r[1]),
                "avg_importance": float(r[2]) if r[2] is not None else None,
                "embedded": int(r[3]),
            }
            for r in rows
        ],
        "total_writes": sum(int(r[1]) for r in rows),
    }


def _ecosystem_cost_attribution(
    db: Session,
    ecosystem_id: int,
    period_start: datetime,
    period_end: datetime,
) -> Dict[str, Any]:
    rows = db.execute(
        text("""
            SELECT
                a.slug AS agent_slug,
                u.modality,
                ROUND(SUM(u.cost_usd)::numeric, 4) AS cost,
                COUNT(*) AS calls
            FROM unified_cost_records u
            LEFT JOIN agents a ON a.id = u.agent_id
            WHERE u.ecosystem_id = :eid
              AND u.created_at >= :ps AND u.created_at < :pe
            GROUP BY a.slug, u.modality
            ORDER BY cost DESC NULLS LAST
            LIMIT 50
        """),
        {"eid": ecosystem_id, "ps": period_start, "pe": period_end},
    ).fetchall()
    # Per-agent rollup
    by_agent: Dict[str, Dict[str, Any]] = defaultdict(
        lambda: {"by_modality": {}, "total_cost": 0.0, "total_calls": 0}
    )
    total = 0.0
    for slug, modality, cost, calls in rows:
        slug_str = slug or "<system>"
        cost_f = float(cost or 0)
        by_agent[slug_str]["by_modality"][modality] = {
            "cost_usd": cost_f, "calls": int(calls or 0),
        }
        by_agent[slug_str]["total_cost"] = round(by_agent[slug_str]["total_cost"] + cost_f, 4)
        by_agent[slug_str]["total_calls"] += int(calls or 0)
        total += cost_f
    return {
        "by_agent": [{"agent_slug": k, **v} for k, v in sorted(
            by_agent.items(), key=lambda kv: -kv[1]["total_cost"],
        )],
        "total_cost_usd": round(total, 4),
    }


def _ecosystem_job_context(db: Session, ecosystem_id: int) -> Dict[str, Any]:
    """Active jobs in the ecosystem (static — not time-bounded).

    Chain: agent → agent_job_assignments → job_installs → job_releases →
    job_templates. The original query incorrectly assumed
    ``agent_job_assignments.job_template_id`` exists; the real linkage
    is via ``job_install_id`` → release → template.
    """
    try:
        rows = db.execute(
            text("""
                SELECT
                    jt.id, jt.slug, jt.display_name,
                    COUNT(DISTINCT aja.agent_id) AS assigned_agents
                FROM job_templates jt
                JOIN job_releases jr  ON jr.template_id = jt.id
                JOIN job_installs ji  ON ji.release_id  = jr.id AND ji.ecosystem_id = :eid
                JOIN agent_job_assignments aja
                  ON aja.job_install_id = ji.id AND aja.is_active = true
                JOIN agents a
                  ON a.id = aja.agent_id AND a.ecosystem_id = :eid
                GROUP BY jt.id
                ORDER BY assigned_agents DESC
                LIMIT 25
            """),
            {"eid": ecosystem_id},
        ).fetchall()
        return {
            "active_jobs": [
                {
                    "job_template_id": r[0],
                    "slug": r[1],
                    "display_name": r[2],
                    "assigned_agents": int(r[3] or 0),
                }
                for r in rows
            ],
            "total_active_jobs": len(rows),
        }
    except Exception:
        db.rollback()
        return {"active_jobs": [], "total_active_jobs": 0, "note": "job tables unavailable"}
