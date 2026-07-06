"""
PlanReconstructionService

Walks a finished (or in-flight) multi-agent conversation and emits a
structured "what happened and why" plan, post-hoc, with **no LLM
inference**. The plan is a query result, not a generation.

Three data sources are joined in chronological order:

  1. ``Message.routing_decision`` — typed RoutingDecision payloads
     written by the supervisor at each turn (see
     ``modules/conversations/routing_decision.py``).
  2. ``SkillExecution`` rows whose ``conversation_id`` matches —
     captures every skill invoked during the conversation, including
     workflow-backed skills (those carry ``workflow_id`` on the parent
     ``Skill`` and a ``WorkflowExecution`` row).
  3. ``WorkflowExecution`` + ``WorkflowNodeExecution`` rows — the
     per-node trace for any workflow-backed skill that ran. Joined back
     to the originating skill via ``input_state["_skill_context"]``,
     which the SkillExecutionService injects on every workflow invocation
     (see ``modules/services/skill_execution_service.py``).

Output is a flat, time-ordered list of plan steps with parent-child
relationships threaded through. Renderers (CLI tree, frontend timeline)
build the visual structure from the linear stream.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from modules.models import (
    Conversation,
    Message,
    Skill,
    SkillExecution,
    WorkflowExecution,
    WorkflowNodeExecution,
)

logger = logging.getLogger(__name__)


# Canonical step kinds. Renderers can colour by kind.
STEP_KIND_ROUTING = "routing_decision"        # supervisor decided what to do
STEP_KIND_SKILL_RUN = "skill_execution"       # a skill was invoked
STEP_KIND_WORKFLOW_NODE = "workflow_node"     # a node inside a workflow-backed skill ran


@dataclass(slots=True)
class PlanStep:
    """One row in the reconstructed plan."""
    step_id: str
    kind: str
    title: str
    started_at: Optional[datetime]
    completed_at: Optional[datetime]
    actor: Optional[str] = None              # agent slug / "supervisor" / "workflow"
    parent_step_id: Optional[str] = None
    status: Optional[str] = None             # 'completed' | 'failed' | 'pending' | etc.
    summary: Optional[str] = None
    payload: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "step_id": self.step_id,
            "kind": self.kind,
            "title": self.title,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "actor": self.actor,
            "parent_step_id": self.parent_step_id,
            "status": self.status,
            "summary": self.summary,
            "payload": self.payload,
        }


class PlanReconstructionService:
    """Read-only walker — no DB writes, no LLM calls."""

    def __init__(self, db: Session):
        self.db = db

    def reconstruct(
        self,
        *,
        conversation_id: int,
        include_workflow_nodes: bool = True,
    ) -> Dict[str, Any]:
        """
        Build the plan for one conversation.

        Returns:
            {
              "conversation_id": int,
              "ecosystem_id": int | None,
              "supervisor_agent_id": int | None,
              "step_count": int,
              "missing_routing_decisions": int,
              "steps": [PlanStep.to_dict(), ...]   # chronological
            }
        """
        conversation = (
            self.db.query(Conversation)
            .filter(Conversation.id == conversation_id)
            .first()
        )
        if conversation is None:
            return {
                "conversation_id": conversation_id,
                "error": "conversation_not_found",
                "steps": [],
            }

        steps: List[PlanStep] = []
        missing_routing = 0

        # ---- 1) supervisor routing decisions (one per supervisor turn)
        msgs = (
            self.db.query(Message)
            .filter(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.asc())
            .all()
        )
        for m in msgs:
            if m.sender_type != "agent":
                continue
            rd = m.routing_decision
            if not rd:
                # Supervisor turn with no decision payload — record as a gap
                # so the renderer can show "no decision recorded for turn X"
                # instead of silently hiding the activity.
                if conversation.supervisor_agent_id and m.sender_id == conversation.supervisor_agent_id:
                    missing_routing += 1
                continue
            steps.append(self._step_from_routing_decision(m, rd))

        # ---- 2) skill executions (workflow-backed AND single-prompt)
        skill_execs = (
            self.db.query(SkillExecution, Skill)
            .join(Skill, Skill.id == SkillExecution.skill_id)
            .filter(SkillExecution.conversation_id == conversation_id)
            .order_by(SkillExecution.started_at.asc().nullsfirst())
            .all()
        )
        skill_step_index: Dict[int, str] = {}  # SkillExecution.id -> step_id
        for se, skill in skill_execs:
            step = self._step_from_skill_execution(se, skill)
            steps.append(step)
            skill_step_index[se.id] = step.step_id

        # ---- 3) workflow nodes (only for skills whose workflow_id ran)
        if include_workflow_nodes and skill_execs:
            for se, skill in skill_execs:
                if not skill.workflow_id:
                    continue
                we = self._find_workflow_execution_for_skill(
                    skill_execution_id=se.id,
                    workflow_id=skill.workflow_id,
                    conversation_id=conversation_id,
                )
                if we is None:
                    continue
                # Re-anchor the skill step to the workflow execution payload
                if se.id in skill_step_index:
                    parent_id = skill_step_index[se.id]
                    for node_exec in self._sorted_node_executions(we):
                        steps.append(self._step_from_workflow_node(node_exec, parent_id, we))

        # Stable chronological order, then break ties by kind so routing
        # decisions appear before the skills they triggered when timestamps
        # collide (rare but happens with cached executions).
        kind_priority = {
            STEP_KIND_ROUTING: 0,
            STEP_KIND_SKILL_RUN: 1,
            STEP_KIND_WORKFLOW_NODE: 2,
        }
        steps.sort(
            key=lambda s: (
                s.started_at or datetime.min,
                kind_priority.get(s.kind, 9),
            )
        )

        return {
            "conversation_id": conversation_id,
            "ecosystem_id": conversation.ecosystem_id,
            "supervisor_agent_id": conversation.supervisor_agent_id,
            "step_count": len(steps),
            "missing_routing_decisions": missing_routing,
            "steps": [s.to_dict() for s in steps],
        }

    # ------------------------------------------------------------------
    # Internal builders
    # ------------------------------------------------------------------

    def _step_from_routing_decision(self, msg: Message, rd: Dict[str, Any]) -> PlanStep:
        kind = (rd or {}).get("kind") or "route"
        reason = (rd or {}).get("reason") or ""
        if kind == "route":
            title = f"Route → {rd.get('next_agent_slug') or '?'}"
        elif kind == "fanout":
            title = f"Fan out {len(rd.get('subtasks') or [])} subagents → {rd.get('scratchpad_slot')}"
        elif kind == "tool_call":
            title = f"Supervisor tool: {rd.get('tool_name')}"
        elif kind == "await_user":
            title = "Await user input"
        elif kind == "complete":
            title = f"Complete: {rd.get('completion_summary') or '(no summary)'}"
        else:
            title = f"Routing: {kind}"

        return PlanStep(
            step_id=f"msg-{msg.id}",
            kind=STEP_KIND_ROUTING,
            title=title,
            started_at=msg.created_at,
            completed_at=msg.created_at,
            actor="supervisor",
            status="completed",
            summary=reason,
            payload=rd or {},
        )

    def _step_from_skill_execution(self, se: SkillExecution, skill: Skill) -> PlanStep:
        title = f"Skill: {skill.slug}"
        if skill.workflow_id is not None:
            title += " [workflow-backed]"
        return PlanStep(
            step_id=f"skill-{se.id}",
            kind=STEP_KIND_SKILL_RUN,
            title=title,
            started_at=se.started_at,
            completed_at=se.completed_at,
            actor=f"agent:{se.agent_id}" if se.agent_id else None,
            status=se.status,
            summary=(se.error_message if se.status == "failed" else None),
            payload={
                "skill_id": skill.id,
                "skill_slug": skill.slug,
                "skill_version": skill.version,
                "workflow_id": skill.workflow_id,
                "input_parameters": se.input_parameters,
                "duration_ms": se.duration_ms,
                "input_tokens": se.input_tokens,
                "output_tokens": se.output_tokens,
                "total_cost_usd": float(se.total_cost_usd or 0.0),
            },
        )

    def _step_from_workflow_node(
        self,
        node_exec: WorkflowNodeExecution,
        parent_step_id: str,
        we: WorkflowExecution,
    ) -> PlanStep:
        return PlanStep(
            step_id=f"wfnode-{node_exec.id}",
            kind=STEP_KIND_WORKFLOW_NODE,
            title=f"{node_exec.node_label or node_exec.node_id} ({node_exec.node_type})",
            started_at=node_exec.started_at,
            completed_at=node_exec.completed_at,
            actor=f"workflow:{we.workflow_id}",
            parent_step_id=parent_step_id,
            status=node_exec.status,
            summary=node_exec.error_message if node_exec.status == "failed" else None,
            payload={
                "workflow_execution_id": we.id,
                "node_id": node_exec.node_id,
                "node_type": node_exec.node_type,
                "duration_ms": node_exec.duration_ms,
                "execution_order": node_exec.execution_order,
            },
        )

    def _find_workflow_execution_for_skill(
        self,
        *,
        skill_execution_id: int,
        workflow_id: int,
        conversation_id: int,
    ) -> Optional[WorkflowExecution]:
        """
        Locate the WorkflowExecution matching this SkillExecution.

        Joins via the ``_skill_context.skill_execution_id`` we inject when
        invoking workflow-backed skills. Falls back to the most recent
        execution of the workflow against this conversation if the
        injected key isn't present (older executions, manual runs).
        """
        # JSON path lookup on input_state — Postgres-specific but matches
        # the JSON column type used elsewhere in the model.
        candidates = (
            self.db.query(WorkflowExecution)
            .filter(WorkflowExecution.workflow_id == workflow_id)
            .order_by(WorkflowExecution.started_at.desc())
            .limit(50)
            .all()
        )
        for we in candidates:
            sc = ((we.input_state or {}).get("_skill_context") or {})
            if int(sc.get("skill_execution_id") or 0) == skill_execution_id:
                return we
        # Soft fallback: same workflow + same conversation
        for we in candidates:
            sc = ((we.input_state or {}).get("_skill_context") or {})
            if int(sc.get("conversation_id") or 0) == conversation_id:
                return we
        return None

    @staticmethod
    def _sorted_node_executions(we: WorkflowExecution) -> List[WorkflowNodeExecution]:
        nodes = list(we.node_executions or [])
        nodes.sort(
            key=lambda n: (
                n.execution_order if n.execution_order is not None else 99999,
                n.started_at or datetime.min,
            )
        )
        return nodes
