"""
Organizational Routing Engine - Intelligent routing using Contract Net Protocol.

Provides advanced routing capabilities including:
- Multi-criteria rule matching
- Agent bidding and selection
- Load balancing strategies
- Routing metrics and analytics

Usage:
    engine = OrgRoutingEngine(db, ecosystem_id=1)

    # Route a request
    decision = engine.route(RoutingRequest(
        inquiry_type="partnership",
        description="Investment opportunity",
        urgency=Urgency.HIGH,
    ))

    # Announce task for bidding
    bids = engine.announce_task(TaskAnnouncement(
        task_type="support",
        description="Customer needs help",
        required_capabilities=["research", "communication"],
    ))
"""

from __future__ import annotations

import logging
import random
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from dataclasses import dataclass, field

from sqlalchemy.orm import Session, joinedload
from sqlalchemy import and_, or_, func

from modules.models import (
    OrgRole,
    OrgRoleInstall,
    OrgRoleAssignment,
    OrgRoutingRule,
    OrgDelegation,
    Agent,
)
from modules.schemas.org_structure import (
    RoutingRequest,
    RoutingResult,
    Urgency,
    RoutingMode,
)

logger = logging.getLogger(__name__)


@dataclass
class RoutingContext:
    """Context for routing evaluation."""
    inquiry_type: str
    text: str = ""
    source_channel: Optional[str] = None
    urgency: str = "normal"
    metadata: Dict[str, Any] = field(default_factory=dict)
    user_tier: Optional[str] = None
    sentiment: Optional[str] = None


@dataclass
class MatchedRule:
    """A matched routing rule with match score."""
    rule: OrgRoutingRule
    score: float  # 0.0 - 1.0
    match_reasons: List[str] = field(default_factory=list)


@dataclass
class TaskAnnouncement:
    """Announcement of a task for Contract Net bidding."""
    task_type: str
    description: str
    required_capabilities: List[str] = field(default_factory=list)
    preferred_roles: List[str] = field(default_factory=list)
    urgency: str = "normal"
    deadline_minutes: Optional[int] = None
    context: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Bid:
    """Agent bid for a task."""
    agent_id: int
    agent_slug: str
    role_slug: str
    capability_match: float  # 0.0 - 1.0
    current_load: int  # Number of active tasks
    avg_response_time_ms: Optional[int] = None
    estimated_completion_minutes: Optional[int] = None
    confidence: float = 1.0


@dataclass
class RoutingDecision:
    """Final routing decision."""
    success: bool
    target_agent_id: Optional[int] = None
    target_agent_slug: Optional[str] = None
    target_role_slug: Optional[str] = None
    decision_path: List[str] = field(default_factory=list)
    matched_rules: List[MatchedRule] = field(default_factory=list)
    fallback_options: List[Dict[str, Any]] = field(default_factory=list)
    message: Optional[str] = None


class OrgRoutingEngine:
    """
    Intelligent routing engine implementing Contract Net Protocol.

    Evaluates routing rules, manages bidding, and tracks routing metrics.
    Supports multiple routing strategies and load balancing.
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
    ):
        self.db = db
        self.ecosystem_id = ecosystem_id

    def route(self, request: RoutingRequest) -> RoutingDecision:
        """
        Main routing entry point.

        1. Extract context from request
        2. Evaluate rules in priority order
        3. Select target role
        4. Resolve to available agent(s)
        5. Apply routing strategy
        6. Return decision with reasoning
        """
        decision_path = []

        # Build context
        context = RoutingContext(
            inquiry_type=request.inquiry_type,
            text=request.text or request.description or "",
            source_channel=request.source_channel,
            urgency=request.urgency.value if hasattr(request.urgency, 'value') else str(request.urgency),
            metadata=request.metadata,
        )
        decision_path.append(f"context_built:type={context.inquiry_type}")

        # Evaluate rules
        matched_rules = self.evaluate_routing_rules(context)
        decision_path.append(f"rules_evaluated:matched={len(matched_rules)}")

        if not matched_rules:
            decision_path.append("no_rules_matched:using_default")
            # Default to support role
            return self._resolve_to_agent("support", decision_path, [])

        # Take top match
        top_match = matched_rules[0]
        decision_path.append(f"top_rule:{top_match.rule.slug}(score={top_match.score:.2f})")

        # Resolve to agent
        return self._resolve_to_agent(
            top_match.rule.target_role_slug,
            decision_path,
            matched_rules,
            fallback_role=top_match.rule.fallback_role_slug,
            routing_behavior=top_match.rule.routing_behavior or {},
        )

    def evaluate_routing_rules(
        self,
        context: RoutingContext,
    ) -> List[MatchedRule]:
        """
        Evaluate all routing rules against context, return matches.

        Rules are scored based on:
        - Exact inquiry type match: +0.5
        - Keyword matches: +0.3
        - Channel match: +0.1
        - Urgency match: +0.1
        """
        # Get applicable rules
        rules = (
            self.db.query(OrgRoutingRule)
            .filter(
                OrgRoutingRule.is_active == True,
                or_(
                    OrgRoutingRule.ecosystem_id == self.ecosystem_id,
                    OrgRoutingRule.ecosystem_id == None,
                ),
            )
            .order_by(OrgRoutingRule.priority.desc())
            .all()
        )

        matches = []
        for rule in rules:
            score, reasons = self._score_rule_match(rule, context)
            if score > 0:
                matches.append(MatchedRule(
                    rule=rule,
                    score=score,
                    match_reasons=reasons,
                ))

        # Sort by score (descending), then priority
        matches.sort(key=lambda m: (m.score, m.rule.priority), reverse=True)
        return matches

    def _score_rule_match(
        self,
        rule: OrgRoutingRule,
        context: RoutingContext,
    ) -> Tuple[float, List[str]]:
        """Score how well a rule matches the context."""
        score = 0.0
        reasons = []
        config = rule.match_config or {}

        # Check inquiry types (required if specified)
        if "inquiry_types" in config:
            if context.inquiry_type in config["inquiry_types"]:
                score += 0.5
                reasons.append(f"inquiry_type_match:{context.inquiry_type}")
            else:
                # Inquiry type mismatch is disqualifying
                return 0.0, []

        # Check keywords (any match adds score)
        if "keywords" in config:
            text_lower = context.text.lower()
            matched_keywords = [kw for kw in config["keywords"] if kw.lower() in text_lower]
            if matched_keywords:
                keyword_score = min(0.3, 0.1 * len(matched_keywords))
                score += keyword_score
                reasons.append(f"keywords_matched:{matched_keywords}")

        # Check source channel
        if "source_channels" in config:
            if context.source_channel and context.source_channel in config["source_channels"]:
                score += 0.1
                reasons.append(f"channel_match:{context.source_channel}")
            elif context.source_channel:
                # Channel mismatch reduces score
                score -= 0.05

        # Check urgency
        if "urgency" in config:
            if context.urgency in config["urgency"]:
                score += 0.1
                reasons.append(f"urgency_match:{context.urgency}")

        # Check user tier
        if "user_tier" in config and context.user_tier:
            if context.user_tier in config["user_tier"]:
                score += 0.1
                reasons.append(f"user_tier_match:{context.user_tier}")

        # Check custom conditions
        if "custom_conditions" in config:
            for condition in config["custom_conditions"]:
                if self._evaluate_custom_condition(condition, context):
                    score += 0.05
                    reasons.append(f"custom_condition_met:{condition.get('field')}")

        return score, reasons

    def _evaluate_custom_condition(
        self,
        condition: Dict[str, Any],
        context: RoutingContext,
    ) -> bool:
        """Evaluate a custom condition against context."""
        field = condition.get("field", "")
        op = condition.get("op", "eq")
        value = condition.get("value")

        # Navigate nested fields
        parts = field.split(".")
        current = context.metadata
        for part in parts:
            if isinstance(current, dict):
                current = current.get(part)
            else:
                return False

        if current is None:
            return False

        if op == "eq":
            return current == value
        elif op == "ne":
            return current != value
        elif op == "in":
            return current in value
        elif op == "contains":
            return value in str(current)
        elif op == "gt":
            return current > value
        elif op == "lt":
            return current < value

        return False

    def _resolve_to_agent(
        self,
        role_slug: str,
        decision_path: List[str],
        matched_rules: List[MatchedRule],
        fallback_role: Optional[str] = None,
        routing_behavior: Optional[Dict[str, Any]] = None,
    ) -> RoutingDecision:
        """Resolve a role to an available agent."""
        behavior = routing_behavior or {}
        mode = behavior.get("mode", "priority")

        # Get available agents for role
        agents = self._get_role_agents(role_slug)
        available_agents = [a for a in agents if a["is_available"]]
        decision_path.append(f"role:{role_slug}:available={len(available_agents)}/{len(agents)}")

        if not available_agents:
            decision_path.append(f"no_available_agents_for:{role_slug}")

            # Try fallback
            if fallback_role:
                decision_path.append(f"trying_fallback:{fallback_role}")
                fallback_agents = self._get_role_agents(fallback_role)
                available_fallback = [a for a in fallback_agents if a["is_available"]]
                if available_fallback:
                    selected = self._select_agent(available_fallback, mode)
                    decision_path.append(f"fallback_selected:{selected['agent_slug']}")
                    return RoutingDecision(
                        success=True,
                        target_agent_id=selected["agent_id"],
                        target_agent_slug=selected["agent_slug"],
                        target_role_slug=fallback_role,
                        decision_path=decision_path,
                        matched_rules=matched_rules,
                    )

            decision_path.append("no_agent_available")
            return RoutingDecision(
                success=False,
                decision_path=decision_path,
                matched_rules=matched_rules,
                message="No agent available for requested role",
            )

        # Select agent based on mode
        selected = self._select_agent(available_agents, mode)
        decision_path.append(f"agent_selected:{selected['agent_slug']}:mode={mode}")

        # Build fallback options
        fallback_options = [
            a for a in available_agents if a["agent_id"] != selected["agent_id"]
        ][:3]

        return RoutingDecision(
            success=True,
            target_agent_id=selected["agent_id"],
            target_agent_slug=selected["agent_slug"],
            target_role_slug=role_slug,
            decision_path=decision_path,
            matched_rules=matched_rules,
            fallback_options=fallback_options,
        )

    def _get_role_agents(self, role_slug: str) -> List[Dict[str, Any]]:
        """Get all agents assigned to a role."""
        query = (
            self.db.query(OrgRoleAssignment, Agent)
            .join(OrgRoleInstall, OrgRoleAssignment.role_install_id == OrgRoleInstall.id)
            .join(OrgRole, OrgRoleInstall.role_id == OrgRole.id)
            .join(Agent, OrgRoleAssignment.agent_id == Agent.id)
            .filter(
                OrgRole.slug == role_slug,
                OrgRoleAssignment.ecosystem_id == self.ecosystem_id,
                OrgRoleAssignment.is_active == True,
                Agent.enabled == True,
            )
            .order_by(OrgRoleAssignment.priority.desc())
        )

        results = []
        for assignment, agent in query.all():
            results.append({
                "agent_id": agent.id,
                "agent_slug": agent.slug,
                "agent_name": agent.name,
                "priority": assignment.priority,
                "assignment_type": assignment.assignment_type,
                "is_available": assignment.is_available(),
                "assignments_handled": assignment.assignments_handled,
                "avg_response_time_ms": assignment.avg_response_time_ms,
            })

        return results

    def _select_agent(
        self,
        agents: List[Dict[str, Any]],
        mode: str,
    ) -> Dict[str, Any]:
        """Select an agent based on routing mode."""
        if not agents:
            raise ValueError("No agents to select from")

        if mode == "priority":
            # Already sorted by priority
            return agents[0]

        elif mode == "round_robin":
            # Use assignments_handled as round-robin counter
            return min(agents, key=lambda a: a["assignments_handled"])

        elif mode == "least_busy":
            # Select agent with lowest assignments count
            return min(agents, key=lambda a: a["assignments_handled"])

        elif mode == "fastest":
            # Select agent with best response time
            agents_with_time = [a for a in agents if a.get("avg_response_time_ms")]
            if agents_with_time:
                return min(agents_with_time, key=lambda a: a["avg_response_time_ms"])
            return agents[0]

        elif mode == "random":
            return random.choice(agents)

        else:
            # Default to priority
            return agents[0]

    # ═══════════════════════════════════════════════════════════════
    # CONTRACT NET PROTOCOL
    # ═══════════════════════════════════════════════════════════════

    def announce_task(
        self,
        task: TaskAnnouncement,
    ) -> List[Bid]:
        """
        Contract Net Protocol: Announce task to eligible agents.

        Broadcasts task to agents with matching roles/capabilities
        and collects bids from those available.
        """
        bids = []

        # Find eligible agents
        if task.preferred_roles:
            for role_slug in task.preferred_roles:
                agents = self._get_role_agents(role_slug)
                for agent_data in agents:
                    if not agent_data["is_available"]:
                        continue

                    # Calculate capability match
                    match = self._calculate_capability_match(
                        agent_data["agent_id"],
                        task.required_capabilities,
                    )

                    bids.append(Bid(
                        agent_id=agent_data["agent_id"],
                        agent_slug=agent_data["agent_slug"],
                        role_slug=role_slug,
                        capability_match=match,
                        current_load=agent_data["assignments_handled"],
                        avg_response_time_ms=agent_data.get("avg_response_time_ms"),
                    ))

        return bids

    def award_task(
        self,
        bids: List[Bid],
        strategy: str = "best_fit",
    ) -> Optional[Bid]:
        """
        Award task to winning bidder based on strategy.

        Strategies:
        - best_fit: Closest capability match
        - least_busy: Lowest current workload
        - fastest: Best response time history
        - random: Random selection for load distribution
        """
        if not bids:
            return None

        if strategy == "best_fit":
            return max(bids, key=lambda b: b.capability_match)

        elif strategy == "least_busy":
            return min(bids, key=lambda b: b.current_load)

        elif strategy == "fastest":
            bids_with_time = [b for b in bids if b.avg_response_time_ms]
            if bids_with_time:
                return min(bids_with_time, key=lambda b: b.avg_response_time_ms)
            return bids[0]

        elif strategy == "random":
            return random.choice(bids)

        else:
            return max(bids, key=lambda b: b.capability_match)

    def _calculate_capability_match(
        self,
        agent_id: int,
        required_capabilities: List[str],
    ) -> float:
        """Calculate how well an agent matches required capabilities."""
        if not required_capabilities:
            return 1.0

        agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
        if not agent:
            return 0.0

        agent_capabilities = set(agent.capabilities or [])
        required = set(required_capabilities)

        if not required:
            return 1.0

        matched = agent_capabilities & required
        return len(matched) / len(required)

    # ═══════════════════════════════════════════════════════════════
    # ROUTING ANALYTICS
    # ═══════════════════════════════════════════════════════════════

    def get_routing_stats(
        self,
        days: int = 7,
    ) -> Dict[str, Any]:
        """Get routing statistics for the ecosystem."""
        # Count delegations by status
        delegation_stats = (
            self.db.query(
                OrgDelegation.status,
                func.count(OrgDelegation.id).label("count"),
            )
            .filter(OrgDelegation.ecosystem_id == self.ecosystem_id)
            .group_by(OrgDelegation.status)
            .all()
        )

        # Count by role
        role_stats = (
            self.db.query(
                OrgDelegation.target_role_slug,
                func.count(OrgDelegation.id).label("count"),
            )
            .filter(
                OrgDelegation.ecosystem_id == self.ecosystem_id,
                OrgDelegation.target_role_slug != None,
            )
            .group_by(OrgDelegation.target_role_slug)
            .all()
        )

        # Average completion time for completed delegations
        avg_completion = (
            self.db.query(
                func.avg(
                    func.extract('epoch', OrgDelegation.completed_at) -
                    func.extract('epoch', OrgDelegation.created_at)
                )
            )
            .filter(
                OrgDelegation.ecosystem_id == self.ecosystem_id,
                OrgDelegation.status == "completed",
            )
            .scalar()
        )

        return {
            "delegation_by_status": {s: c for s, c in delegation_stats},
            "delegation_by_role": {r: c for r, c in role_stats if r},
            "avg_completion_seconds": avg_completion,
            "ecosystem_id": self.ecosystem_id,
        }
