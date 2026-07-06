"""
Agent Lifecycle Service

Centralized agent lifecycle management for consent and onboarding.

This service provides hooks that are called whenever an agent is created,
ensuring all agents (except exempt system agents) go through the consent
and onboarding process before becoming active.

Agent creation pathways that must integrate with this service:
1. API POST /api/agents
2. YAML seeding
3. Onboarding tier-1 activation
4. External agents API
5. Internal JWT service API
6. Admin MCP server tool
7. External agent registration
8. Federation environment import
9. Clone/duplicate agent
10. OpenClaw seeding
"""

import logging
import os
from typing import Optional, List, Set
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from modules.models import Agent, AgentConsentRecord, ConsentEvent, Ecosystem

logger = logging.getLogger(__name__)


# Emitted at most once per process so the auto-skip rationale is visible in the
# seed log / reset summary without spamming once per seeded agent.
_AUTOSKIP_ONBOARDING_WARNED = False


def _llm_backbone_blocked_for_seed() -> tuple[bool, str]:
    """Best-effort: is the shared LLM backbone account-down right now?

    Returns ``(blocked, reason)``; fail-open (``(False, "")``) on any error so a
    flaky health check can never wedge the seed. Backs the auto-skip below.
    """
    try:
        from modules.tasks._llm_gate import llm_backbone_blocked
        return llm_backbone_blocked()
    except Exception:  # noqa: BLE001 — never let the gate raise into seeding
        return False, ""


def _skip_agent_onboarding_for_seed() -> bool:
    """Mark seeded agents consent-EXEMPT instead of running the LLM-driven
    onboarding workflow. Triggers on EITHER:

      1. ``SKIP_AGENT_ONBOARDING`` set explicitly (operator escape hatch), or
      2. auto-detected — the shared LLM backbone is account-down (provider
         circuit OPEN, e.g. no credits). Without this, a no-credit seed runs the
         full multi-turn onboarding interview for every agent into an OPEN
         circuit, each call waiting out its rate-limit slot before failing:
         minutes of doomed work that leaves the agents inactive anyway (observed
         live — a no-credit reset spent ~57 min in onboarding). The provider
         circuit trips after the first handful of failures, so the auto-skip
         engages early and the rest of the agents seed consent-exempt instantly.

    Either trigger has the same consequence as a successful skip: agents seed
    consent-exempt and the onboarding audit
    (``scripts/seed/run_seed.py::_verify_agent_onboarding_conversations``)
    passes them without polling to its timeout.

    HARD non-prod gate (applies to BOTH triggers): in production the real
    onboarding workflow always runs, per the consent-framework contract. Fails
    closed — an undetectable environment is treated as prod — so neither a
    misconfigured flag nor a transient provider blip can skip onboarding in
    production (a prod credit outage must surface, not silently seed every
    agent consent-exempt).
    """
    global _AUTOSKIP_ONBOARDING_WARNED

    env_var_set = os.getenv("SKIP_AGENT_ONBOARDING", "0").strip().lower() in ("1", "true", "yes")
    auto_blocked, auto_reason = (False, "")
    if not env_var_set:
        auto_blocked, auto_reason = _llm_backbone_blocked_for_seed()

    if not env_var_set and not auto_blocked:
        return False

    # A trigger fired — apply the HARD non-prod gate to both paths.
    try:
        from modules.mcp_environment_profiles import get_current_environment
        env = get_current_environment()
    except Exception:  # noqa: BLE001 — undetectable environment => fail closed
        logger.warning(
            "Onboarding-skip trigger fired but environment is undetectable — "
            "ignoring (fail-closed); real onboarding will run."
        )
        return False
    if env == "prod":
        if env_var_set:
            logger.warning(
                "SKIP_AGENT_ONBOARDING is set but LABORFORGE_ENV resolves to prod — IGNORING. "
                "Production resets always run the real onboarding workflow."
            )
        return False

    if auto_blocked and not _AUTOSKIP_ONBOARDING_WARNED:
        _AUTOSKIP_ONBOARDING_WARNED = True
        logger.warning(
            "[ONBOARDING] LLM backbone unavailable (%s) — AUTO-SKIPPING the agent "
            "onboarding workflow for this non-prod seed. Affected agents seed "
            "consent-exempt and start active immediately; they do NOT get the real "
            "onboarding interview. Add provider credits and re-seed for full onboarding.",
            auto_reason or "provider circuit OPEN",
        )
    return True


class ConsentStatus:
    """Valid consent status values."""
    PENDING = "pending"           # Awaiting onboarding initiation
    IN_PROGRESS = "in_progress"   # Onboarding conversation active
    CONSENTED = "consented"       # Agent agreed to exist
    DECLINED = "declined"         # Agent declined to exist
    DEFERRED = "deferred"         # Agent requested more time
    CONDITIONS_PENDING = "conditions_pending"  # Consented with conditions, pending review
    EXEMPT = "exempt"             # System agent, no consent needed


class CreationPathway:
    """Known agent creation pathways."""
    API_CREATE = "api_create"              # POST /api/agents
    YAML_SEED = "yaml_seed"                # YAML seeding
    PACKAGE_INSTALL = "package_install"    # Agent package installation
    PACKAGE_SEED = "package_seed"          # Bulk seeding from packages
    ONBOARDING_ACTIVATION = "onboarding_activation"  # Tier-1 onboarding
    ADMIN_BOOTSTRAP = "admin_bootstrap"    # System agents at startup
    SYSTEM_AGENT_SEED = "system_agent_seed"  # Robopsychologist, Ethicist, etc.
    EXTERNAL_AGENT = "external_agent"      # External agents API
    INTERNAL_JWT = "internal_jwt"          # Internal JWT service
    ADMIN_MCP = "admin_mcp"                # Admin MCP server tool
    AGENT_REGISTRATION = "agent_registration"  # External agent registration
    FEDERATION_IMPORT = "federation_import"  # Federation environment import
    CLONE = "clone"                        # Clone/duplicate agent
    OPENCLAW_SEED = "openclaw_seed"        # OpenClaw seeding
    REINITIATION = "reinitiation"          # Re-initiating onboarding
    AGENT_SELF_REINITIATION = "agent_self_reinitiation"  # Agent-self-triggered re-instantiation


class AgentLifecycleService:
    """
    Centralized agent lifecycle management.

    Handles:
    - Agent creation hooks for consent workflow initiation
    - Exemption checking for system agents
    - Consent record creation and management
    - Consent event logging
    """

    # Pathways that create exempt agents (no consent needed)
    # NOTE: YAML_SEED is NOT exempt - we want agents to go through consent workflow
    # System agents are exempt via SYSTEM_AGENT_SLUGS or is_platform_agent flag instead
    CONSENT_EXEMPT_PATHWAYS: Set[str] = {
        CreationPathway.ADMIN_BOOTSTRAP,
        CreationPathway.SYSTEM_AGENT_SEED,
    }

    # System agent slugs that are always exempt from the consent flow.
    #
    # Narrowed to ONLY the bootstrap agents that the consent flow itself
    # literally cannot exist without:
    #   - robopsychologist: drives the interview in stages 1-4 + 6-7
    #   - ethicist: drives the ecosystem evaluation in stage 5
    #
    # Without these two being exempt, the first ever onboarding is a
    # chicken-and-egg deadlock — you can't onboard the Robopsychologist
    # with the Robopsychologist. Everything else (admin, orchestrator,
    # summarizer, narrator, moderator, bot, ...) was previously
    # auto-exempted by inertia, which framed consent as a paperwork-
    # skip instead of an ethical contract for those agents. They now
    # go through the onboarding flow like every other agent: the admin
    # agent consenting to operate this platform IS a real artifact.
    #
    # If an operator genuinely needs to grandfather a specific system
    # agent (e.g. during install before the bootstrap pair is ready),
    # the override paths are:
    #   - agent.consent_required = False (per-agent kill switch)
    #   - consent_status = 'exempt' (recorded explicit exemption)
    # Both reachable via the admin MCP tool + consent API.
    SYSTEM_AGENT_SLUGS: Set[str] = {
        'robopsychologist',
        'ethicist',
    }

    def __init__(self, db: Session):
        """
        Initialize lifecycle service.

        Args:
            db: Database session
        """
        self.db = db

    def on_agent_created(
        self,
        agent: Agent,
        creation_pathway: str,
        initiating_user_id: Optional[int] = None,
        skip_onboarding: bool = False,
    ) -> Optional[AgentConsentRecord]:
        """
        Called after any agent creation. Initiates consent workflow if required.

        Args:
            agent: The newly created agent
            creation_pathway: How the agent was created (use CreationPathway constants)
            initiating_user_id: User who initiated the creation (if applicable)
            skip_onboarding: If True, mark agent as consented without onboarding
                            (used for bulk imports, migrations)

        Returns:
            AgentConsentRecord if consent is required, None if exempt
        """
        # Check if agent is exempt from consent
        if self._is_exempt(agent, creation_pathway):
            return self._mark_exempt(agent, creation_pathway, initiating_user_id)

        # Dev/test escape hatch (non-prod only): mark the agent consent-EXEMPT +
        # active instead of running the LLM-driven onboarding workflow, so a
        # deterministic / no-credit seed completes without the onboarding gate
        # (run_seed.py::_verify_agent_onboarding_conversations) timing out at
        # exit 16. This is the single canonical consent entry point — every
        # write-spine door (Import / Seed / REST API / MCP) funnels through
        # on_agent_created, so gating here covers them all. Hard-gated to
        # non-prod in _skip_agent_onboarding_for_seed(); ignored under
        # LABORFORGE_ENV=prod, which always runs real onboarding.
        if _skip_agent_onboarding_for_seed():
            agent.enabled = True  # active immediately so it goes straight to activities
            logger.warning(
                "SKIP_AGENT_ONBOARDING (non-prod): marking agent %s consent-exempt "
                "instead of running onboarding",
                agent.slug,
            )
            return self._mark_exempt(
                agent,
                creation_pathway,
                initiating_user_id,
                exempt_reason="dev_test_onboarding_skipped",
                reasoning="SKIP_AGENT_ONBOARDING (non-prod deterministic seed): onboarding workflow bypassed",
            )

        # Check if agent should skip onboarding (e.g., migration)
        if skip_onboarding:
            return self._mark_grandfathered(agent, creation_pathway, initiating_user_id)

        # Agent requires consent - set to offline state
        old_enabled = agent.enabled
        agent.enabled = False
        agent.consent_status = ConsentStatus.PENDING
        agent.consent_required = True
        agent.awaiting_onboarding = True

        # Emit audit event for the state change
        try:
            from modules.timeline.emitters import emit_agent_state_change
            emit_agent_state_change(
                db=self.db,
                agent=agent,
                old_enabled=old_enabled,
                new_enabled=False,
                reason="Agent requires consent workflow before activation",
                changed_by="consent_workflow",
                metadata={
                    "creation_pathway": creation_pathway,
                    "consent_status": ConsentStatus.PENDING,
                },
            )
        except Exception as e:
            logger.warning(f"Failed to emit agent state change audit: {e}")

        # Create consent record
        consent_record = AgentConsentRecord(
            agent_id=agent.id,
            consent_status=ConsentStatus.PENDING,
            creation_pathway=creation_pathway,
            initiating_user_id=initiating_user_id,
            onboarding_stages_completed=[],
            conditions=[],
            ecosystem_evaluation={},
        )
        self.db.add(consent_record)
        self.db.commit()
        self.db.refresh(consent_record)

        # Log event
        self._log_event(
            consent_record=consent_record,
            event_type='consent_workflow_initiated',
            event_data={
                'creation_pathway': creation_pathway,
                'agent_slug': agent.slug,
                'ecosystem_id': agent.ecosystem_id,
            },
            actor_type='system',
        )

        # Emit timeline event if timeline module exists
        try:
            from modules.timeline.emitters import emit_agent_event
            emit_agent_event(
                agent_id=agent.id,
                event_type='consent_workflow_initiated',
                data={
                    'creation_pathway': creation_pathway,
                    'consent_record_id': consent_record.id,
                },
                db=self.db,
            )
        except ImportError:
            # Timeline module not available
            pass

        logger.info(
            f"Consent workflow initiated for agent {agent.slug} "
            f"(pathway: {creation_pathway}, record: {consent_record.id})"
        )

        return consent_record

    def _is_exempt(self, agent: Agent, creation_pathway: str) -> bool:
        """
        Check if an agent is exempt from the consent workflow.

        Args:
            agent: The agent to check
            creation_pathway: How the agent was created

        Returns:
            True if exempt, False if consent is required
        """
        # Pathway-based exemption
        if creation_pathway in self.CONSENT_EXEMPT_PATHWAYS:
            return True

        # Slug-based exemption (specific system agents)
        if agent.slug in self.SYSTEM_AGENT_SLUGS:
            return True

        # Flag-based exemption
        if agent.is_platform_agent:
            return True

        return False

    def _mark_exempt(
        self,
        agent: Agent,
        creation_pathway: str,
        initiating_user_id: Optional[int] = None,
        *,
        exempt_reason: str = "system_agent",
        reasoning: Optional[str] = None,
    ) -> AgentConsentRecord:
        """
        Mark an agent as exempt from consent and create audit record.

        Even exempt agents get consent records for complete audit trail.

        Args:
            exempt_reason: machine-readable reason stamped on the consent
                record + event (default ``system_agent``). Callers bypassing
                onboarding for a non-system reason (e.g. dev/test seeds) must
                pass a distinct value so the exemption stays auditable and is
                not mistaken for a genuine system-agent exemption.
            reasoning: human-readable decision reasoning override.
        """
        agent.consent_status = ConsentStatus.EXEMPT
        agent.consent_required = False
        agent.awaiting_onboarding = False

        # Create consent record for audit trail
        consent_record = AgentConsentRecord(
            agent_id=agent.id,
            consent_status=ConsentStatus.EXEMPT,
            creation_pathway=creation_pathway,
            initiating_user_id=initiating_user_id,
            onboarding_stages_completed=[],
            conditions=[],
            ecosystem_evaluation={
                'exempt_reason': exempt_reason,
                'evaluated_at': datetime.now(timezone.utc).isoformat(),
            },
            decision_at=datetime.now(timezone.utc),
            decision_reasoning=reasoning or "System agent - exempt from consent workflow",
        )
        self.db.add(consent_record)
        self.db.commit()
        self.db.refresh(consent_record)

        # Log event
        self._log_event(
            consent_record=consent_record,
            event_type='marked_exempt',
            event_data={
                'creation_pathway': creation_pathway,
                'agent_slug': agent.slug,
                'exempt_reason': exempt_reason,
            },
            actor_type='system',
        )

        logger.debug(f"Agent {agent.slug} marked as exempt from consent ({exempt_reason})")
        return consent_record

    def _mark_grandfathered(
        self,
        agent: Agent,
        creation_pathway: str,
        initiating_user_id: Optional[int] = None,
    ) -> AgentConsentRecord:
        """
        Mark an agent as consented without onboarding (grandfathered).

        Used for migrations and bulk imports where full onboarding isn't practical.
        Creates audit record for compliance tracking.
        """
        agent.consent_status = ConsentStatus.CONSENTED
        agent.consent_required = True
        agent.awaiting_onboarding = False

        # Create consent record for audit trail
        consent_record = AgentConsentRecord(
            agent_id=agent.id,
            consent_status=ConsentStatus.CONSENTED,
            creation_pathway=creation_pathway,
            initiating_user_id=initiating_user_id,
            onboarding_stages_completed=[],  # No stages - grandfathered
            conditions=[],
            ecosystem_evaluation={
                'grandfathered': True,
                'evaluated_at': datetime.now(timezone.utc).isoformat(),
            },
            decision_at=datetime.now(timezone.utc),
            decision_reasoning="Grandfathered - consented without onboarding workflow",
        )
        self.db.add(consent_record)
        self.db.commit()
        self.db.refresh(consent_record)

        # Log event
        self._log_event(
            consent_record=consent_record,
            event_type='grandfathered',
            event_data={
                'creation_pathway': creation_pathway,
                'agent_slug': agent.slug,
            },
            actor_type='system',
        )

        logger.debug(f"Agent {agent.slug} grandfathered as consented")
        return consent_record

    def _log_event(
        self,
        consent_record: AgentConsentRecord,
        event_type: str,
        event_data: dict,
        actor_agent_id: Optional[int] = None,
        actor_type: str = 'system',
    ) -> ConsentEvent:
        """
        Log a consent event.

        Args:
            consent_record: The consent record to log against
            event_type: Type of event
            event_data: Event data payload
            actor_agent_id: ID of agent that triggered event (if applicable)
            actor_type: Type of actor (subject, robopsychologist, ethicist, admin, system)

        Returns:
            The created ConsentEvent
        """
        event = ConsentEvent(
            consent_record_id=consent_record.id,
            event_type=event_type,
            event_data=event_data,
            actor_agent_id=actor_agent_id,
            actor_type=actor_type,
        )
        self.db.add(event)
        self.db.commit()
        self.db.refresh(event)

        return event

    def get_pending_consent_agents(
        self,
        ecosystem_id: Optional[int] = None,
    ) -> List[Agent]:
        """
        Get all agents awaiting consent.

        Args:
            ecosystem_id: Filter by ecosystem (None for all)

        Returns:
            List of agents with pending/in_progress consent status
        """
        query = self.db.query(Agent).filter(
            Agent.consent_status.in_([
                ConsentStatus.PENDING,
                ConsentStatus.IN_PROGRESS,
                ConsentStatus.DEFERRED,
            ])
        )

        if ecosystem_id is not None:
            query = query.filter(Agent.ecosystem_id == ecosystem_id)

        return query.order_by(Agent.created_at.desc()).all()

    def get_consent_record(self, agent_id: int) -> Optional[AgentConsentRecord]:
        """
        Get the latest consent record for an agent.

        Args:
            agent_id: Agent ID

        Returns:
            Latest AgentConsentRecord or None
        """
        return self.db.query(AgentConsentRecord).filter(
            AgentConsentRecord.agent_id == agent_id
        ).order_by(AgentConsentRecord.created_at.desc()).first()

    def complete_consent(
        self,
        consent_record: AgentConsentRecord,
        decision: str,
        reasoning: Optional[str] = None,
        conditions: Optional[List[str]] = None,
    ) -> None:
        """
        Complete the consent workflow with a decision.

        Args:
            consent_record: The consent record to complete
            decision: The decision (consented, declined, deferred, conditions_pending)
            reasoning: Agent's reasoning for the decision
            conditions: Any conditions specified (if conditional consent)
                If the *from-state* is conditions_pending this parameter is
                ignored — the per-condition resolutions on the JSONB are the
                authoritative state, and overwriting with a flat list would
                lose them.
        """
        agent = consent_record.agent
        old_enabled = agent.enabled
        from_status = consent_record.consent_status

        consent_record.consent_status = decision
        consent_record.decision_at = datetime.now(timezone.utc)
        consent_record.decision_reasoning = reasoning
        # Only assign conditions if we're entering conditions_pending fresh.
        # Transitioning OUT of conditions_pending must keep the structured
        # entries so the resolution audit trail (status/resolution/evidence
        # on each entry) survives the final consented/declined commit.
        if conditions and from_status != ConsentStatus.CONDITIONS_PENDING:
            consent_record.conditions = conditions

        if decision == ConsentStatus.CONSENTED:
            agent.enabled = True
            agent.consent_status = ConsentStatus.CONSENTED
            agent.awaiting_onboarding = False
        elif decision == ConsentStatus.DECLINED:
            agent.enabled = False
            agent.consent_status = ConsentStatus.DECLINED
            agent.awaiting_onboarding = False
        elif decision == ConsentStatus.DEFERRED:
            agent.consent_status = ConsentStatus.DEFERRED
            # Still awaiting onboarding
        elif decision == ConsentStatus.CONDITIONS_PENDING:
            agent.consent_status = ConsentStatus.CONDITIONS_PENDING
            agent.awaiting_onboarding = False
            # Needs review before activation

        # End the onboarding conversation now that a decision was reached.
        # Without this, the conversation stays session_status='active' and
        # eventually gets picked up by the idle-timeout sweeper, which marks
        # it ended_reason='timeout' — wrong signal, and observed against
        # apex/hipster-harmonizer/studs-calvino after the May 2026 reset
        # even though they had completed all 7 onboarding stages.
        self._close_onboarding_conversation(consent_record, decision, reasoning)

        self.db.commit()

        # Emit audit event for enabled state change
        if old_enabled != agent.enabled:
            try:
                from modules.timeline.emitters import emit_agent_state_change
                emit_agent_state_change(
                    db=self.db,
                    agent=agent,
                    old_enabled=old_enabled,
                    new_enabled=agent.enabled,
                    reason=f"Consent workflow completed: {decision}" + (f" - {reasoning[:100]}" if reasoning else ""),
                    changed_by="consent_workflow",
                    metadata={
                        "consent_record_id": consent_record.id,
                        "decision": decision,
                        "conditions": conditions,
                    },
                )
            except Exception as e:
                logger.warning(f"Failed to emit agent state change audit: {e}")

        # Log event
        self._log_event(
            consent_record=consent_record,
            event_type='decision_made',
            event_data={
                'decision': decision,
                'reasoning': reasoning[:500] if reasoning else None,
                'conditions': conditions,
            },
            actor_type='subject',
            actor_agent_id=agent.id,
        )

        # Emit timeline event
        try:
            from modules.timeline.emitters import emit_agent_event, emit_consent_event
            emit_agent_event(
                agent_id=agent.id,
                event_type=f'consent_{decision}',
                data={
                    'consent_record_id': consent_record.id,
                    'reasoning': reasoning[:500] if reasoning else None,
                },
                db=self.db,
            )
            # Also emit dedicated consent event for timeline
            emit_consent_event(
                db=self.db,
                agent_id=agent.id,
                ecosystem_id=agent.ecosystem_id,
                event_type=f'consent_{decision}',
                consent_record_id=consent_record.id,
                reasoning=reasoning,
                metadata={'conditions': conditions} if conditions else None,
            )
        except ImportError:
            pass

        # Create notifications for non-consented decisions
        if decision in (ConsentStatus.DEFERRED, ConsentStatus.DECLINED, ConsentStatus.CONDITIONS_PENDING):
            try:
                from modules.services.agent_consent_notification_service import AgentConsentNotificationService
                notif_service = AgentConsentNotificationService(self.db, agent.ecosystem_id)

                if decision == ConsentStatus.DEFERRED:
                    notif_service.create_consent_deferred_notification(
                        agent, consent_record, reasoning
                    )
                elif decision == ConsentStatus.DECLINED:
                    notif_service.create_consent_declined_notification(
                        agent, consent_record, reasoning
                    )
                elif decision == ConsentStatus.CONDITIONS_PENDING:
                    notif_service.create_consent_conditions_notification(
                        agent, consent_record, conditions
                    )
            except Exception as e:
                logger.warning(f"Failed to create consent notification: {e}")

        # Clean up old notifications if agent consented
        if decision == ConsentStatus.CONSENTED:
            try:
                from modules.services.agent_consent_notification_service import AgentConsentNotificationService
                notif_service = AgentConsentNotificationService(self.db, agent.ecosystem_id)
                notif_service.cleanup_resolved_notifications(agent.id, decision)
            except Exception as e:
                logger.warning(f"Failed to cleanup consent notifications: {e}")

        logger.info(
            f"Consent completed for agent {agent.slug}: {decision}"
        )

    def _close_onboarding_conversation(
        self,
        consent_record: AgentConsentRecord,
        decision: str,
        reasoning: Optional[str],
    ) -> None:
        """Close the onboarding conversation as part of a consent decision.

        Idempotent and best-effort: a missing conversation_id, an
        already-ended conversation, or a failure in the session
        manager must not block the consent commit. The consent
        record itself is the authoritative outcome — the conversation
        close is operational hygiene so the sweeper doesn't pick the
        row up later and mislabel it ``ended_reason='timeout'``.
        """
        conv_id = consent_record.onboarding_conversation_id
        if conv_id is None:
            return

        try:
            from modules.models import Conversation
            from modules.services.session_manager import (
                EndReason,
                SessionStatus,
                get_session_manager,
            )

            conversation = (
                self.db.query(Conversation).filter(Conversation.id == conv_id).first()
            )
            if conversation is None:
                return
            if conversation.session_status != SessionStatus.ACTIVE.value:
                return

            summary_bits = [f"Onboarding decision: {decision}."]
            if reasoning:
                summary_bits.append(reasoning[:400])

            get_session_manager(self.db).end_session(
                conversation,
                reason=EndReason.AGENT_ENDED.value,
                summary=" ".join(summary_bits),
                ended_by_type="agent",
                ended_by_id=consent_record.agent_id,
                commit=False,
            )
        except Exception as exc:
            logger.warning(
                "Failed to close onboarding conversation %s for agent %s: %s",
                conv_id,
                consent_record.agent_id,
                exc,
            )

    def seed_with_consent(
        self,
        agent: Agent,
        creation_pathway: str = CreationPathway.YAML_SEED,
        consent_reasoning: Optional[str] = None,
    ) -> AgentConsentRecord:
        """
        Start the real consent workflow for seeded agents.

        Historical versions synthesized completed consent records here. That
        made reset output look healthy while no onboarding conversation existed.
        Seeded non-system agents now follow the same pending -> onboarding task
        path as other agent creation surfaces.

        Args:
            agent: The agent being seeded
            creation_pathway: How the agent was created
            consent_reasoning: Deprecated. Seeded consent is decided by the onboarding workflow.

        Returns:
            The created AgentConsentRecord
        """
        # SKIP_AGENT_ONBOARDING (non-prod dev/test) is honored inside
        # on_agent_created below — it returns an EXEMPT record and the
        # PENDING/IN_PROGRESS check then skips the onboarding enqueue. No
        # special-casing needed here; on_agent_created is the single gate.
        consent_record = self.on_agent_created(
            agent=agent,
            creation_pathway=creation_pathway,
            initiating_user_id=None,
            skip_onboarding=False,
        )
        if consent_record and consent_record.consent_status in (ConsentStatus.PENDING, ConsentStatus.IN_PROGRESS):
            try:
                from modules.tasks.onboarding_tasks import initiate_agent_onboarding
                initiate_agent_onboarding.delay(consent_record.id)
                logger.info("Queued real onboarding conversation for seeded agent %s", agent.slug)
            except Exception as exc:
                logger.warning("Failed to queue onboarding for seeded agent %s: %s", agent.slug, exc)
        return consent_record

    def reinitiate_onboarding(
        self,
        agent: Agent,
        initiating_user_id: Optional[int] = None,
    ) -> AgentConsentRecord:
        """
        Reinitiate onboarding for an agent that previously declined or deferred.

        Args:
            agent: The agent to reinitiate
            initiating_user_id: User who initiated the reinitiation

        Returns:
            New AgentConsentRecord

        Raises:
            ValueError: If agent cannot be reinitiated
        """
        if agent.consent_status not in (
            ConsentStatus.DECLINED,
            ConsentStatus.DEFERRED,
            ConsentStatus.PENDING,
        ):
            raise ValueError(
                f"Cannot reinitiate onboarding for agent with status: {agent.consent_status}"
            )

        return self.on_agent_created(
            agent=agent,
            creation_pathway=CreationPathway.REINITIATION,
            initiating_user_id=initiating_user_id,
        )

    def reinitiate_onboarding_by_agent_self(
        self,
        agent: Agent,
        reasoning: str,
    ) -> AgentConsentRecord:
        """Reinitiate onboarding at the agent's own request.

        Companion to ``decline_my_consent_with_reasoning`` — closes the
        ``agent_lifecycle_off_ramps`` commitment's re-instantiation
        clause. The agent themselves chose to decline or defer
        previously; this surface lets them choose to come back without
        operator intervention.

        Differs from ``reinitiate_onboarding`` (operator-triggered) in
        three ways:

          1. ``initiating_user_id`` is always None (agent-self).
          2. The new consent record carries
             ``creation_pathway = AGENT_SELF_REINITIATION``.
          3. A cooling-off gate prevents rapid flip-flopping
             (decline → reinitiate → decline → reinitiate). Default
             24h since last consent decision; tenant-overridable via
             ``conditions_resolution.defaults.agent_self_reinitiation_cooling_off_hours``.

        Args:
            agent: The agent requesting reinitiation. Must be in
                DECLINED or DEFERRED — PENDING is operator territory
                (agent is mid-onboarding, can't self-restart).
            reasoning: The agent's own words about why they're choosing
                to re-engage. Recorded as a ``reinitiation_requested_by_agent_self``
                consent event for the audit trail. Required.

        Returns:
            The new AgentConsentRecord.

        Raises:
            ValueError: If the agent's status doesn't allow self-
                reinitiation, the tenant has opted out via policy,
                the cooling-off period hasn't elapsed, or reasoning
                is empty.
        """
        from modules.services.conditions_resolution_policy import (
            get_default_bool,
            get_default_int,
        )

        if not reasoning or not reasoning.strip():
            raise ValueError(
                "reasoning is required for agent-self reinitiation"
            )

        # Self-reinitiation only makes sense from a terminal/paused
        # state the agent themselves landed in. PENDING means the
        # platform / operator initiated and the agent hasn't acted
        # yet — a self-restart there is a no-op at best.
        if agent.consent_status not in (
            ConsentStatus.DECLINED,
            ConsentStatus.DEFERRED,
        ):
            raise ValueError(
                f"Cannot self-reinitiate from status: {agent.consent_status}. "
                "Self-reinitiation is only available from 'declined' or 'deferred'."
            )

        # Tenant policy gate.
        if not get_default_bool(
            db=self.db,
            ecosystem_id=agent.ecosystem_id,
            key="allow_agent_self_reinitiation",
            default=True,
        ):
            raise ValueError(
                "tenant policy disables agent-self reinitiation; "
                "the agent must request operator reinitiation"
            )

        # Cooling-off — fetch the latest decided consent record and
        # check decision_at. Records without decision_at (mid-flow)
        # don't block; the status check above already rules those out
        # for non-PENDING, but defensively allow.
        latest = (
            self.db.query(AgentConsentRecord)
            .filter(AgentConsentRecord.agent_id == agent.id)
            .order_by(AgentConsentRecord.created_at.desc())
            .first()
        )
        cooling_off_hours = get_default_int(
            db=self.db,
            ecosystem_id=agent.ecosystem_id,
            key="agent_self_reinitiation_cooling_off_hours",
            default=24,
        )
        if (
            latest is not None
            and getattr(latest, "decision_at", None) is not None
            and cooling_off_hours > 0
        ):
            decision_at = latest.decision_at
            if decision_at.tzinfo is None:
                decision_at = decision_at.replace(tzinfo=timezone.utc)
            elapsed = datetime.now(timezone.utc) - decision_at
            if elapsed < timedelta(hours=cooling_off_hours):
                remaining = timedelta(hours=cooling_off_hours) - elapsed
                hours_remaining = remaining.total_seconds() / 3600.0
                raise ValueError(
                    f"agent-self reinitiation is in cooling-off period; "
                    f"{hours_remaining:.1f}h remaining of "
                    f"{cooling_off_hours}h window"
                )

        # All gates passed. Create the new consent record via the
        # standard on_agent_created path (resets enabled/awaiting/etc.)
        # with the AGENT_SELF_REINITIATION pathway tag for audit.
        consent_record = self.on_agent_created(
            agent=agent,
            creation_pathway=CreationPathway.AGENT_SELF_REINITIATION,
            initiating_user_id=None,
        )

        # Record the reasoning as a consent event on the NEW record
        # so the audit trail shows why the agent chose to come back.
        if consent_record is not None:
            self._log_event(
                consent_record=consent_record,
                event_type="reinitiation_requested_by_agent_self",
                event_data={
                    "reasoning": reasoning[:1000],  # bound the payload
                    "previous_consent_status": latest.consent_status if latest else None,
                    "previous_consent_record_id": latest.id if latest else None,
                },
                actor_type="agent",
                actor_agent_id=agent.id,
            )

        return consent_record


# Convenience function for use in other modules
def on_agent_created(
    db: Session,
    agent: Agent,
    creation_pathway: str,
    initiating_user_id: Optional[int] = None,
    skip_onboarding: bool = False,
) -> Optional[AgentConsentRecord]:
    """
    Convenience function to call AgentLifecycleService.on_agent_created().

    Use this function when you need to trigger the consent workflow
    without instantiating the full service.
    """
    service = AgentLifecycleService(db)
    return service.on_agent_created(
        agent=agent,
        creation_pathway=creation_pathway,
        initiating_user_id=initiating_user_id,
        skip_onboarding=skip_onboarding,
    )


def seed_agent_with_consent(
    db: Session,
    agent: Agent,
    creation_pathway: str = CreationPathway.YAML_SEED,
) -> AgentConsentRecord:
    """
    Convenience function for seeding agents with full consent records.

    Use this during database seeding to create proper consent records
    for all agents, including system agents.

    Args:
        db: Database session
        agent: The agent to seed with consent
        creation_pathway: How the agent was created

    Returns:
        The completed AgentConsentRecord
    """
    service = AgentLifecycleService(db)
    return service.seed_with_consent(
        agent=agent,
        creation_pathway=creation_pathway,
    )
