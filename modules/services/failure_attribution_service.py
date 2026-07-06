"""
Failure Attribution Service

Analyzes failures to determine root cause for intelligent self-healing.
Part of Phase 4 (Intelligent Detection) of the self-healing system.

Root Cause Categories:
- provider: LLM provider issues (rate limits, auth failures, outages)
- agent: Agent-specific issues (configuration, prompt, tool errors)
- user_input: Invalid user input causing errors
- infrastructure: Platform infrastructure issues (DB, Redis, Celery)
- budget: Quota/credit exhaustion

This service uses structured error data (error_type, error_details) rather
than heuristic text matching for accurate attribution.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.models import Agent, Message, DegradationState


logger = logging.getLogger(__name__)


@dataclass
class FailureAttribution:
    """Result of failure attribution analysis."""
    root_cause: str  # "provider", "agent", "user_input", "infrastructure", "budget"
    confidence: float  # 0.0 - 1.0
    evidence: List[str]
    recommended_action: str
    affected_entities: List[int]  # Agent IDs affected by same root cause
    provider: Optional[str] = None  # Provider name if root_cause == "provider"
    error_type: Optional[str] = None  # Most common error type
    details: Dict[str, Any] = field(default_factory=dict)


@dataclass
class FailurePattern:
    """Pattern detected in a group of failures."""
    pattern_type: str  # "provider_correlation", "budget_exhaustion", "config_issue"
    count: int
    entities: List[int]
    confidence: float
    details: Dict[str, Any] = field(default_factory=dict)


class FailureAttributionService:
    """
    Service for analyzing failures and determining root cause.

    Uses structured error data from messages (error_type, error_details)
    and provider health information to attribute failures accurately.
    """

    # Minimum failures to consider pattern significant
    MIN_PATTERN_THRESHOLD = 3

    # Confidence thresholds
    HIGH_CONFIDENCE = 0.9
    MEDIUM_CONFIDENCE = 0.7
    LOW_CONFIDENCE = 0.5

    def __init__(self, db: Session):
        self.db = db
        self._health_service = None

    @property
    def health_service(self):
        """Lazy load provider health service."""
        if self._health_service is None:
            from modules.services.provider_health_service import ProviderHealthService
            self._health_service = ProviderHealthService(self.db)
        return self._health_service

    async def analyze_failures(
        self,
        agent_ids: List[int],
        time_window_minutes: int = 15,
    ) -> FailureAttribution:
        """
        Analyze failures for a group of agents to determine root cause.

        Args:
            agent_ids: List of agent IDs experiencing failures
            time_window_minutes: Time window to analyze

        Returns:
            FailureAttribution with root cause and recommended action
        """
        if not agent_ids:
            return FailureAttribution(
                root_cause="unknown",
                confidence=0.0,
                evidence=["No agents provided for analysis"],
                recommended_action="No action needed",
                affected_entities=[],
            )

        # Collect recent error messages for these agents
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=time_window_minutes)
        error_messages = self._get_error_messages(agent_ids, cutoff)

        # Check for provider correlation
        provider_pattern = await self._check_provider_pattern(agent_ids, error_messages)
        if provider_pattern and provider_pattern.confidence >= self.MEDIUM_CONFIDENCE:
            provider = provider_pattern.details.get("provider", "unknown")
            return FailureAttribution(
                root_cause="provider",
                confidence=provider_pattern.confidence,
                evidence=[
                    f"{provider_pattern.count} agents failed with provider '{provider}'",
                    *provider_pattern.details.get("error_types", []),
                ],
                recommended_action=f"Switch affected agents to fallback provider",
                affected_entities=provider_pattern.entities,
                provider=provider,
                error_type=provider_pattern.details.get("primary_error_type"),
                details=provider_pattern.details,
            )

        # Check for budget/quota exhaustion
        budget_pattern = self._check_budget_pattern(error_messages)
        if budget_pattern and budget_pattern.confidence >= self.MEDIUM_CONFIDENCE:
            return FailureAttribution(
                root_cause="budget",
                confidence=budget_pattern.confidence,
                evidence=[
                    f"Budget/quota exhaustion detected for {budget_pattern.count} agents",
                ],
                recommended_action="Add credits or adjust quota limits",
                affected_entities=budget_pattern.entities,
                error_type="budget",
                details=budget_pattern.details,
            )

        # Check for infrastructure issues
        infra_pattern = await self._check_infrastructure_pattern()
        if infra_pattern and infra_pattern.confidence >= self.MEDIUM_CONFIDENCE:
            return FailureAttribution(
                root_cause="infrastructure",
                confidence=infra_pattern.confidence,
                evidence=infra_pattern.details.get("issues", []),
                recommended_action="Investigate infrastructure health",
                affected_entities=agent_ids,
                details=infra_pattern.details,
            )

        # Default: Agent-specific issues
        return FailureAttribution(
            root_cause="agent",
            confidence=self.LOW_CONFIDENCE,
            evidence=["No provider or infrastructure correlation detected"],
            recommended_action="Investigate individual agent logs and configuration",
            affected_entities=agent_ids[:1] if agent_ids else [],  # First agent as primary
        )

    def _get_error_messages(
        self,
        agent_ids: List[int],
        cutoff: datetime,
    ) -> List[Message]:
        """Get recent error messages for agents."""
        from modules.models import Conversation

        # Get conversations for these agents
        conversations = self.db.query(Conversation).filter(
            Conversation.agent_id.in_(agent_ids),
            Conversation.created_at >= cutoff,
        ).all()

        convo_ids = [c.id for c in conversations]
        if not convo_ids:
            return []

        # Get messages with errors
        messages = self.db.query(Message).filter(
            Message.conversation_id.in_(convo_ids),
            Message.created_at >= cutoff,
        ).all()

        # Filter to error messages using structured error_type
        error_messages = []
        for msg in messages:
            if hasattr(msg, 'error_type') and msg.error_type:
                error_messages.append(msg)
            elif msg.message_metadata and msg.message_metadata.get("error"):
                error_messages.append(msg)

        return error_messages

    async def _check_provider_pattern(
        self,
        agent_ids: List[int],
        error_messages: List[Message],
    ) -> Optional[FailurePattern]:
        """
        Check if failures correlate to a specific provider.

        If 3+ agents using the same provider are failing, it's likely a provider issue.
        """
        # Get agents and their providers
        agents = self.db.query(Agent).filter(Agent.id.in_(agent_ids)).all()
        agent_providers = {a.id: a.provider for a in agents}

        # Group failures by provider
        provider_failures: Dict[str, List[int]] = defaultdict(list)
        provider_error_types: Dict[str, List[str]] = defaultdict(list)

        for agent in agents:
            if agent.provider:
                provider_failures[agent.provider].append(agent.id)

        # Also check error_details for provider info
        for msg in error_messages:
            if hasattr(msg, 'error_details') and msg.error_details:
                provider = msg.error_details.get("provider")
                error_type = msg.error_type or "unknown"
                if provider:
                    provider_error_types[provider].append(error_type)

        # Find provider with most failures
        for provider, failing_agents in provider_failures.items():
            if len(failing_agents) >= self.MIN_PATTERN_THRESHOLD:
                # Check circuit breaker status for this provider
                circuit = self.health_service.get_circuit_state(provider)
                circuit_evidence = []
                if circuit.state.value != "closed":
                    circuit_evidence.append(
                        f"Provider circuit is {circuit.state.value}"
                    )

                # Determine confidence based on evidence
                confidence = self.MEDIUM_CONFIDENCE
                if circuit.state.value == "open":
                    confidence = self.HIGH_CONFIDENCE
                if len(failing_agents) >= 5:
                    confidence = min(confidence + 0.1, 0.95)

                # Get error type breakdown
                error_types = provider_error_types.get(provider, [])
                primary_error_type = None
                if error_types:
                    # Find most common error type
                    type_counts = defaultdict(int)
                    for et in error_types:
                        type_counts[et] += 1
                    primary_error_type = max(type_counts, key=type_counts.get)

                return FailurePattern(
                    pattern_type="provider_correlation",
                    count=len(failing_agents),
                    entities=failing_agents,
                    confidence=confidence,
                    details={
                        "provider": provider,
                        "circuit_state": circuit.state.value,
                        "error_types": circuit_evidence,
                        "primary_error_type": primary_error_type,
                    },
                )

        return None

    def _check_budget_pattern(
        self,
        error_messages: List[Message],
    ) -> Optional[FailurePattern]:
        """Check if failures are due to budget/quota exhaustion."""
        budget_agents = set()

        for msg in error_messages:
            # Check structured error_type
            if hasattr(msg, 'error_type') and msg.error_type == "budget":
                # Get agent ID from conversation
                if msg.conversation_id:
                    from modules.models import Conversation
                    convo = self.db.query(Conversation).filter(
                        Conversation.id == msg.conversation_id
                    ).first()
                    if convo and convo.agent_id:
                        budget_agents.add(convo.agent_id)

            # Check error_details for quota info
            if hasattr(msg, 'error_details') and msg.error_details:
                if msg.error_details.get("quota_exhausted"):
                    if msg.conversation_id:
                        from modules.models import Conversation
                        convo = self.db.query(Conversation).filter(
                            Conversation.id == msg.conversation_id
                        ).first()
                        if convo and convo.agent_id:
                            budget_agents.add(convo.agent_id)

        if len(budget_agents) >= self.MIN_PATTERN_THRESHOLD:
            return FailurePattern(
                pattern_type="budget_exhaustion",
                count=len(budget_agents),
                entities=list(budget_agents),
                confidence=self.HIGH_CONFIDENCE,
                details={
                    "affected_agents": list(budget_agents),
                },
            )

        return None

    async def _check_infrastructure_pattern(self) -> Optional[FailurePattern]:
        """Check for infrastructure-level issues."""
        try:
            from modules.services.platform_integrity_service import PlatformIntegrityService

            integrity = PlatformIntegrityService(self.db)
            quick_check = integrity.run_quick_check()

            issues = []
            if not quick_check.database_ok:
                issues.append("Database connectivity issue")
            if not quick_check.redis_ok:
                issues.append("Redis connectivity issue")
            if not quick_check.celery_ok:
                issues.append("Celery worker issue")

            if issues:
                return FailurePattern(
                    pattern_type="infrastructure_issue",
                    count=len(issues),
                    entities=[],
                    confidence=self.HIGH_CONFIDENCE,
                    details={
                        "issues": issues,
                        "database_ok": quick_check.database_ok,
                        "redis_ok": quick_check.redis_ok,
                        "celery_ok": quick_check.celery_ok,
                    },
                )

        except Exception as e:
            logger.warning(f"[ATTRIBUTION] Failed to check infrastructure: {e}")

        return None

    async def get_attribution_for_degraded_entities(self) -> List[FailureAttribution]:
        """
        Analyze all currently degraded entities and return attributions.

        Useful for the admin agent to understand current issues.
        """
        # Get all degraded agents
        degraded_agents = self.db.query(DegradationState).filter(
            DegradationState.scope == "agent",
            DegradationState.status.in_(["degraded", "disabled"]),
        ).all()

        if not degraded_agents:
            return []

        # Group by likely root cause
        agent_ids = [d.entity_id for d in degraded_agents]
        attribution = await self.analyze_failures(agent_ids)

        return [attribution]

    def get_error_type_summary(
        self,
        agent_ids: List[int],
        time_window_minutes: int = 60,
    ) -> Dict[str, int]:
        """
        Get summary of error types for agents.

        Returns:
            Dict mapping error_type to count
        """
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=time_window_minutes)
        error_messages = self._get_error_messages(agent_ids, cutoff)

        error_counts: Dict[str, int] = defaultdict(int)
        for msg in error_messages:
            error_type = getattr(msg, 'error_type', None) or "unknown"
            error_counts[error_type] += 1

        return dict(error_counts)
