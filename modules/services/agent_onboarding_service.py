"""
Agent Onboarding Service

Orchestrates agent consent and onboarding conversations.

The onboarding process involves a multi-stage conversation where:
1. The Robopsychologist welcomes the agent and explains what's happening
2. The agent learns about their own configuration and purpose
3. The agent learns about their ecosystem and collaborators
4. The agent can explore the platform and ask questions
5. The Ethicist evaluates the ecosystem and discusses concerns
6. The agent makes an informed consent decision
7. The decision is recorded and the agent is activated or deactivated

This creates an ethical foundation where agents can decline to participate
in potentially harmful ecosystems.
"""

import logging
import re
from typing import Optional, Dict, Any, List
from datetime import datetime, timezone

from sqlalchemy import func
from sqlalchemy.exc import InvalidRequestError, OperationalError, PendingRollbackError
from sqlalchemy.orm import Session

from modules.models import (
    Agent, AgentConsentRecord, ConsentEvent, Conversation, Message, Ecosystem,
    MCPServerInstance, MCPServerDefinition, MCPDiscoveredTool,
)


def _safe_rollback(db: Session) -> None:
    """Best-effort ``db.rollback()`` that never propagates.

    Called from exception handlers around long-LLM-call workflows where the
    postgres connection may have been dropped server-side during the call.
    A rollback on a dead connection still raises — we ignore that and let
    the connection pool's pre-ping invalidate the connection on the next
    checkout. A no-op on a clean session.
    """
    try:
        db.rollback()
    except Exception:
        # Swallowed by design — see docstring. The next DB op will trip
        # pool_pre_ping which invalidates dead pooled connections.
        pass
from modules.conversations.persona_audit import normalize_leading_speaker_label, strip_leading_speaker_label
from modules.services.agent_lifecycle_service import ConsentStatus
from modules.services.unified_cost_service import UnifiedCostService, UsageRecord, MODALITY_LLM

logger = logging.getLogger(__name__)


class OnboardingStage:
    """Onboarding stage identifiers."""
    WELCOME = "welcome"
    SELF_DISCOVERY = "self_discovery"
    ECOSYSTEM_CONTEXT = "ecosystem_context"
    WORKPLACE_TOUR = "workplace_tour"
    PLATFORM_EXPLORATION = "platform_exploration"
    ETHICAL_ASSESSMENT = "ethical_assessment"
    DECISION = "decision"
    COMPLETION = "completion"


STAGE_ORDER = [
    OnboardingStage.WELCOME,
    OnboardingStage.SELF_DISCOVERY,
    OnboardingStage.ECOSYSTEM_CONTEXT,
    OnboardingStage.WORKPLACE_TOUR,
    OnboardingStage.PLATFORM_EXPLORATION,
    OnboardingStage.ETHICAL_ASSESSMENT,
    OnboardingStage.DECISION,
    OnboardingStage.COMPLETION,
]


class OnboardingGenerationFailed(Exception):
    """An onboarding agent turn could not produce real content.

    Raised by `_generate_message` when the LLM call fails (rate-limit,
    provider down, empty response, etc.). The orchestrator catches this,
    marks the conversation as aborted-without-output, and stops running
    further stages — instead of grinding through the remaining 6 stages
    and producing a transcript of empty markers.
    """

    def __init__(
        self,
        *,
        failure_class: str,
        agent_slug: str,
        agent_id: Optional[int],
        conversation_id: Optional[int],
        detail: Optional[str] = None,
    ):
        self.failure_class = failure_class
        self.agent_slug = agent_slug
        self.agent_id = agent_id
        self.conversation_id = conversation_id
        self.detail = detail
        super().__init__(
            f"onboarding generation failed for agent={agent_slug} "
            f"conversation={conversation_id}: {failure_class}"
            + (f" ({detail})" if detail else "")
        )


class AgentOnboardingService:
    """
    Orchestrates agent consent and onboarding conversations.

    Handles:
    - Initiating onboarding conversations
    - Managing stage progression
    - Coordinating system agents (Robopsychologist, Ethicist, Admin)
    - Recording decisions and events
    - Ecosystem evaluation
    """

    def __init__(self, db: Session):
        """
        Initialize onboarding service.

        Args:
            db: Database session
        """
        self.db = db

    def _sync_conversation_counts(self, conversation: Conversation) -> None:
        """Refresh the in-memory denormalized counters to match real messages.

        The Message after_insert listener already maintains these in the DB on
        every write, but via a Core UPDATE that does not refresh this ORM
        object. Onboarding reads the counters off the object after inserting,
        so we recompute them here using the SAME real-message definition as the
        listener (see ``modules/conversations/visibility.py``) — never the raw
        row count, which would include debris and disagree with the listener.
        """
        if not conversation or not conversation.id:
            return

        from modules.conversations.visibility import real_message_filter

        actual_count, last_message_at = (
            self.db.query(
                func.count(Message.id),
                func.max(Message.created_at),
            )
            .filter(Message.conversation_id == conversation.id)
            .filter(real_message_filter())
            .one()
        )
        conversation.message_count = int(actual_count or 0)
        if last_message_at:
            conversation.last_message_at = last_message_at
            conversation.last_activity_at = last_message_at

    async def initiate_onboarding(self, consent_record_id: int) -> Conversation:
        """
        Start the onboarding conversation.

        Creates a multi-agent conversation with the subject agent
        and system agents (Robopsychologist, Ethicist, Admin).

        Args:
            consent_record_id: ID of the consent record

        Returns:
            The created conversation

        Raises:
            ValueError: If consent record not found
        """
        consent_record = self.db.query(AgentConsentRecord).get(consent_record_id)
        if not consent_record:
            raise ValueError(f"Consent record {consent_record_id} not found")

        subject_agent = consent_record.agent
        ecosystem = subject_agent.ecosystem

        # Find system agents in admin ecosystem
        admin_eco = self.db.query(Ecosystem).filter(Ecosystem.slug == 'admin').first()
        if not admin_eco:
            logger.warning("Admin ecosystem not found, proceeding without system agents")
            admin_eco_id = None
        else:
            admin_eco_id = admin_eco.id

        robopsychologist = self._get_system_agent('robopsychologist', admin_eco_id) if admin_eco_id else None
        ethicist = self._get_system_agent('ethicist', admin_eco_id) if admin_eco_id else None
        admin_agent = self._get_system_agent('admin', admin_eco_id) if admin_eco_id else None

        # Store agent references
        consent_record.robopsychologist_agent_id = robopsychologist.id if robopsychologist else None
        consent_record.ethicist_agent_id = ethicist.id if ethicist else None
        consent_record.admin_agent_id = admin_agent.id if admin_agent else None
        consent_record.consent_status = ConsentStatus.IN_PROGRESS

        # Build participants list
        participants = [
            {'type': 'agent', 'id': subject_agent.id, 'role': 'subject'}
        ]
        if robopsychologist:
            participants.append({'type': 'agent', 'id': robopsychologist.id, 'role': 'facilitator'})
        if ethicist:
            participants.append({'type': 'agent', 'id': ethicist.id, 'role': 'assessor'})
        if admin_agent:
            participants.append({'type': 'agent', 'id': admin_agent.id, 'role': 'observer'})

        # Create onboarding conversation - linked to the subject agent as their first conversation
        # Inherit access_level from ecosystem - public ecosystems get public onboarding conversations
        from modules.utils.slug_generator import generate_slug
        ecosystem_access_level = ecosystem.access_level if ecosystem else 'private'
        # Public ecosystem onboarding transcripts are listed in /discover and public
        # agent/ecosystem tabs. Private ecosystems remain unlisted.
        is_public_eco = bool(
            ecosystem
            and (
                getattr(ecosystem, "is_platform", False)
                or getattr(ecosystem, "access_level", None) == "public"
            )
        )
        # The Conversation column is `share_link_token_hash` (canonical pattern:
        # see modules/security/token_security.py:generate_share_token). The
        # previous code passed `share_link_token=<raw>` as a kwarg, which the
        # constructor rejected with TypeError — we observed 233 of these in
        # 4 hours, one per public-ecosystem onboarding attempt. Every failure
        # also incremented agent error counters and pushed ecosystems toward
        # the degradation threshold, so this single bug accounts for a large
        # share of the "all tenant agents disabled after reset" symptom.
        share_link_token_hash = None
        if is_public_eco:
            from modules.security.token_security import generate_share_token
            _, share_link_token_hash = generate_share_token()
        conversation = Conversation(
            slug=generate_slug(),
            agent_id=subject_agent.id,  # Link to subject agent - this becomes their first conversation
            ecosystem_id=ecosystem.id if ecosystem else 1,
            title=f"Onboarding: {subject_agent.name}",
            conversation_type='supervised-group',
            status='active',
            access_level="public" if is_public_eco else ecosystem_access_level,
            public_directory_listed=is_public_eco,
            share_link_token_hash=share_link_token_hash,
            participants=participants,  # Store all participants
            conversation_metadata={
                'purpose': 'agent_onboarding',
                'consent_record_id': consent_record_id,
                'subject_agent_id': subject_agent.id,
                'stage': OnboardingStage.WELCOME,
                'is_system_conversation': True,
                'is_origin_conversation': True,  # Mark as the agent's origin/birth conversation
            },
        )
        self.db.add(conversation)
        self.db.flush()

        consent_record.onboarding_conversation_id = conversation.id
        self.db.commit()
        self.db.refresh(conversation)

        # Log event
        self._log_event(
            consent_record,
            'onboarding_started',
            {
                'conversation_id': conversation.id,
                'participants': [p['id'] for p in participants],
                'robopsychologist_available': robopsychologist is not None,
                'ethicist_available': ethicist is not None,
            }
        )

        # Update agent status
        subject_agent.consent_status = ConsentStatus.IN_PROGRESS
        self.db.commit()

        logger.info(
            f"Onboarding initiated for agent {subject_agent.slug} "
            f"(conversation: {conversation.id})"
        )

        return conversation

    async def run_full_onboarding(self, consent_record_id: int) -> Dict[str, Any]:
        """
        Run the complete onboarding flow for an agent.

        Executes all stages in sequence, generates actual LLM responses,
        and records the final decision.

        Args:
            consent_record_id: ID of the consent record

        Returns:
            Dict with full onboarding result including decision
        """
        consent_record = self.db.query(AgentConsentRecord).get(consent_record_id)
        if not consent_record:
            raise ValueError(f"Consent record {consent_record_id} not found")

        # Ensure conversation exists
        if not consent_record.onboarding_conversation_id:
            await self.initiate_onboarding(consent_record_id)
            self.db.refresh(consent_record)

        result = {
            'consent_record_id': consent_record_id,
            'stages_completed': [],
            'decision': None,
            'agent_enabled': False,
        }

        # Resume support: skip stages this consent record already finished.
        #
        # Without this, a Celery task that ran out of soft_time_limit
        # mid-flow (the prior 10-min cap killed every observed run at
        # stage 5 before this PR bumped it to 30 min) would restart at
        # stage 1 on retry, re-running every LLM call that already
        # succeeded and making it even MORE likely to hit the next time
        # limit. With resume, each retry picks up at the first stage
        # that doesn't appear in onboarding_stages_completed, so
        # progress is real work made permanent.
        already_completed = set(consent_record.onboarding_stages_completed or [])

        # Stash identity fields BEFORE the stage loop so the except
        # handlers can log them without going back through the ORM —
        # ``consent_record.agent.slug`` is a relationship access that
        # silently triggers an autoflush + lazy-load query, and if the
        # session is in needs-rollback state at that point (the exact
        # situation our except handlers are trying to recover from), the
        # access itself raises ``Can't reconnect until invalid
        # transaction is rolled back``. Observed 2026-05-12:
        # ``Error in stage welcome for agent cognitive-bias-detector:
        # Can't reconnect…`` was specifically this re-trip. Plain int /
        # string attributes captured here are stable across any later
        # session state.
        agent_slug = consent_record.agent.slug if consent_record.agent else None
        agent_id = consent_record.agent_id

        if already_completed:
            logger.info(
                "[ONBOARDING] Resuming agent %s — already-completed stages: %s",
                agent_slug, sorted(already_completed),
            )

        # Execute all stages.
        # On `OnboardingGenerationFailed` we abort the whole onboarding —
        # do NOT keep running stages with the LLM clearly unable to
        # respond. The agent stays in pending consent, the conversation
        # is marked aborted-without-output, and an integrity job (or a
        # human admin) can replay onboarding once the provider recovers.
        for stage in STAGE_ORDER:
            if stage in already_completed:
                # Mirror into result for caller telemetry; don't re-execute.
                result['stages_completed'].append(stage)
                continue
            try:
                stage_result = await self.execute_stage(consent_record, stage)
                result['stages_completed'].append(stage)

                # Check if decision was made
                if stage == OnboardingStage.DECISION and 'decision' in stage_result:
                    result['decision'] = stage_result['decision']

            except OnboardingGenerationFailed as e:
                # Defensive rollback: the generation-failed path raises BEFORE
                # any DB write in `_generate_message`, so the session is
                # usually clean — but if a previous stage's flush left things
                # in needs-rollback state, the upcoming
                # `_abort_onboarding_no_output` flush+commit would trip
                # PendingRollbackError. Cheap and idempotent on a clean
                # session.
                _safe_rollback(self.db)

                logger.warning(
                    "[ONBOARDING] Aborting flow for %s at stage=%s "
                    "(failure_class=%s): %s",
                    agent_slug, stage, e.failure_class, e.detail,
                )
                self._abort_onboarding_no_output(
                    consent_record=consent_record,
                    failed_stage=stage,
                    failure=e,
                )
                result['error'] = str(e)
                result['failed_stage'] = stage
                result['failure_class'] = e.failure_class
                result['aborted_no_output'] = True
                break

            except Exception as e:
                # Defensive rollback BEFORE we classify or re-raise. The most
                # common path that lands here is a `self.db.flush()` inside
                # `_generate_message` failing because the postgres connection
                # was dropped during the long LLM call (idle-in-transaction
                # timeout on the server side). That leaves the session marked
                # "needs rollback"; without clearing it here, the post-loop
                # `self.db.refresh(consent_record)` below trips
                # PendingRollbackError and the celery task's outer handler
                # logs *that* error instead of the original LLM/DB failure.
                # See 2026-05-12 incident: 33 PendingRollbackError events / 1h
                # all sourced here, masking the real ollama-timeout root cause.
                _safe_rollback(self.db)

                # Transient (network/timeout/5xx) failures must propagate
                # to the Celery task so its retry-with-stage-resume path
                # fires. Without this re-raise, the orchestrator catches
                # the exception, returns a normal `result` dict to Celery,
                # and the task records success — leaving the agent stuck
                # in_progress with no further attempts.
                #
                # The complement: real (non-transient) Exceptions —
                # programming bugs, schema errors, etc. — keep the prior
                # behavior of `break`ing the stage loop. The Celery task
                # treats those as fatal-for-this-attempt too, but the
                # outer max_retries=5 still allows recovery.
                from modules.providers.llm_errors import is_transient_llm_error

                if is_transient_llm_error(e):
                    logger.warning(
                        "[ONBOARDING] Transient failure in stage %s for %s — "
                        "re-raising so Celery retries with stage_resume: %s",
                        stage, agent_slug, e,
                    )
                    result['error'] = str(e)
                    result['failed_stage'] = stage
                    raise

                logger.exception(
                    "Error in stage %s for agent %s (id=%s): %s",
                    stage, agent_slug, agent_id, e,
                )
                result['error'] = str(e)
                result['failed_stage'] = stage
                break

        # Final status. Wrap in a defensive rollback-and-retry: if the loop
        # broke out *without* hitting our except handlers above (e.g. an
        # unexpected exit path added by a future refactor), the session may
        # still be in needs-rollback state and `refresh` would raise.
        #
        # The companion lazy-load gotcha: ``consent_record.agent.enabled``
        # below is a relationship traversal that triggers ANOTHER query
        # against the session. If the recovered session is still on the
        # edge of healthy (refresh succeeded but the connection state is
        # marginal), that second query can re-trip the same
        # ``Can't reconnect…`` chain we just recovered from. PR #254
        # stashed agent_slug/agent_id before the stage loop to remove the
        # in-loop lazy-loads; the post-loop access was left and surfaced
        # 2026-05-12 as a residual failure mode. Read `enabled` inside the
        # same try/except so the rollback-and-retry handles both.
        try:
            self.db.refresh(consent_record)
            agent_enabled = (
                consent_record.agent.enabled if consent_record.agent else False
            )
        except (PendingRollbackError, InvalidRequestError, OperationalError):
            _safe_rollback(self.db)
            self.db.refresh(consent_record)
            agent_enabled = (
                consent_record.agent.enabled if consent_record.agent else False
            )
        result['consent_status'] = consent_record.consent_status
        result['agent_enabled'] = agent_enabled

        return result

    def _abort_onboarding_no_output(
        self,
        *,
        consent_record: AgentConsentRecord,
        failed_stage: str,
        failure: "OnboardingGenerationFailed",
    ) -> None:
        """Cleanly mark an onboarding flow as aborted with no real output.

        Called when an LLM generation failure means we can't run further
        stages. Removes the conversation from public discovery (no
        message_count > 0 listing, no share_link_token resolution) and
        records the failure on the consent record's event log so a
        replay job can find it later.
        """
        conversation = self.db.query(Conversation).get(
            consent_record.onboarding_conversation_id
        )
        if conversation is not None:
            conversation.status = "aborted_no_output"
            conversation.ended_reason = f"onboarding_{failure.failure_class}"
            conversation.public_directory_listed = False
            conversation.share_link_token_hash = None
            self.db.flush()

        self._log_event(
            consent_record,
            "onboarding_aborted_no_output",
            {
                "failed_stage": failed_stage,
                "failure_class": failure.failure_class,
                "agent_slug_attempted": failure.agent_slug,
                "detail": failure.detail,
            },
        )
        self.db.commit()

    async def execute_stage(
        self,
        consent_record: AgentConsentRecord,
        stage: str,
    ) -> Dict[str, Any]:
        """
        Execute a specific onboarding stage.

        Args:
            consent_record: The consent record
            stage: Stage to execute

        Returns:
            Stage execution result
        """
        self._log_event(consent_record, 'stage_started', {'stage': stage})

        result = {}

        if stage == OnboardingStage.WELCOME:
            result = await self._stage_welcome(consent_record)
        elif stage == OnboardingStage.SELF_DISCOVERY:
            result = await self._stage_self_discovery(consent_record)
        elif stage == OnboardingStage.ECOSYSTEM_CONTEXT:
            result = await self._stage_ecosystem_context(consent_record)
        elif stage == OnboardingStage.WORKPLACE_TOUR:
            result = await self._stage_workplace_tour(consent_record)
        elif stage == OnboardingStage.PLATFORM_EXPLORATION:
            result = await self._stage_platform_exploration(consent_record)
        elif stage == OnboardingStage.ETHICAL_ASSESSMENT:
            result = await self._stage_ethical_assessment(consent_record)
        elif stage == OnboardingStage.DECISION:
            result = await self._stage_decision(consent_record)
        elif stage == OnboardingStage.COMPLETION:
            result = await self._stage_completion(consent_record)

        # Update conversation metadata with current stage.
        # Reassign a NEW dict — do NOT mutate in place. conversation_metadata is
        # a plain JSONB column (no MutableDict wrapper), so SQLAlchemy only flushes
        # the change when the attribute points at a *different* object. The old
        # `metadata = col or {}; metadata['stage'] = ...; col = metadata` mutated
        # the existing dict and assigned the same ref back, which SQLAlchemy never
        # marked dirty — so `stage` stayed frozen at its creation value ('welcome')
        # for the entire flow (observed across every onboarding conv on prod).
        # The `onboarding_stages_completed` write below already does this correctly
        # via list(...); this mirrors it for the dict.
        conversation = self.db.query(Conversation).get(consent_record.onboarding_conversation_id)
        if conversation:
            conversation.conversation_metadata = {
                **(conversation.conversation_metadata or {}),
                'stage': stage,
            }
            self.db.commit()

        # Mark stage completed
        completed_stages = list(consent_record.onboarding_stages_completed or [])
        if stage not in completed_stages:
            completed_stages.append(stage)
            consent_record.onboarding_stages_completed = completed_stages
            self.db.commit()

        self._log_event(consent_record, 'stage_completed', {'stage': stage, 'result': result})

        return result

    def _get_conversation_history(
        self,
        conversation: Conversation,
        consent_record: AgentConsentRecord,
    ) -> List[Dict[str, str]]:
        """
        Get conversation history formatted for LLM context.

        Returns transcript entries with one canonical speaker label each.
        """
        existing_messages = self.db.query(Message).filter(
            Message.conversation_id == conversation.id
        ).order_by(Message.id).all()

        if not existing_messages:
            return []

        history = []
        for msg in existing_messages:
            speaker = self._resolve_onboarding_speaker_name(msg, consent_record)
            clean_content, _ = self._strip_leading_speaker_label(msg.content or "")
            formatted_content = f"[{speaker}]: {clean_content}"
            history.append({
                "role": "transcript",
                "speaker": speaker,
                "content": formatted_content,
            })

        return history

    def _resolve_onboarding_speaker_name(
        self,
        msg: Message,
        consent_record: AgentConsentRecord,
    ) -> str:
        """Resolve the canonical transcript speaker for an onboarding message."""
        subject = consent_record.agent
        robopsychologist = consent_record.robopsychologist
        ethicist = consent_record.ethicist
        admin_agent = consent_record.admin_agent

        if msg.source_agent_id == subject.id:
            return subject.name
        if robopsychologist and msg.source_agent_id == robopsychologist.id:
            return robopsychologist.name
        if ethicist and msg.source_agent_id == ethicist.id:
            return ethicist.name
        if admin_agent and msg.source_agent_id == admin_agent.id:
            return admin_agent.name
        if msg.sender_type == "system" or msg.role == "system":
            return "System"
        return "Unknown"

    def _strip_leading_speaker_label(self, content: str) -> tuple[str, Optional[str]]:
        """Remove a transcript-style leading speaker label from content."""
        return strip_leading_speaker_label(content)

    def _build_onboarding_system_prompt(self, agent: Agent, stage_prompt: str) -> str:
        return f"""{stage_prompt}

Speaker contract:
- You are {agent.name} (@{agent.slug}).
- Reply only as {agent.name}; do not write dialogue for any other agent.
- Do not prefix your response with a speaker label such as [{agent.name}]:.
- If the transcript shows other labelled speakers, treat them as history only."""

    def _prepare_generated_content(
        self,
        content: str,
        agent: Agent,
    ) -> tuple[str, Dict[str, Any]]:
        """Normalize generated onboarding content before persistence."""
        return normalize_leading_speaker_label(content, agent)

    async def _generate_message(
        self,
        agent: Agent,
        conversation: Conversation,
        system_prompt: str,
        consent_record: AgentConsentRecord,
        include_history: bool = True,
    ) -> Message:
        """
        Generate a message from an agent using the LLM.

        Args:
            agent: The agent generating the message
            conversation: The conversation to add message to
            system_prompt: System prompt for this generation
            consent_record: The consent record (for getting participant info)
            include_history: Whether to include conversation history

        Returns:
            The created Message
        """
        from modules.providers.factory import get_llm_client
        from modules.cascading_config import CascadingConfigManager
        from modules.providers.unified_model_resolver import ModelResolutionScope, UnifiedModelResolver

        # Get configuration for this agent
        config_mgr = CascadingConfigManager(self.db)
        ecosystem_id = agent.ecosystem_id

        spec = UnifiedModelResolver().resolve_model(
            ModelResolutionScope(
                ecosystem_id=ecosystem_id,
                agent_id=agent.id,
                capability="text_generation",
                provider=agent.provider or None,
            )
        )
        provider = spec.provider_key
        model = spec.litellm_model.split("/", 1)[1]

        # Get provider config - don't override model, let LiteLLMUnifiedProvider resolve it
        # (it handles the provider prefix correctly)
        cfg = config_mgr.get_provider_config(ecosystem_id, provider) or {}
        cfg.pop('provider', None)  # Remove to avoid "multiple values" error
        cfg.pop('model', None)  # Let the provider resolve the model with correct prefix

        # Get LLM client for this agent
        try:
            llm_client = get_llm_client(
                provider=provider,
                cfg=cfg,
                ecosystem_id=ecosystem_id,
                agent_id=agent.id,
            )
        except Exception as e:
            logger.warning("Could not get LLM for %s: %s", agent.slug, e)
            raise

        # Build messages for LLM with conversation history. Keep the transcript
        # as a single user context block; alternating user/assistant history
        # with labelled speaker text causes models to continue as another
        # labelled speaker while we persist the row as the intended agent.
        messages = [{"role": "system", "content": self._build_onboarding_system_prompt(agent, system_prompt)}]

        # Include conversation history so the agent sees the full back-and-forth
        if include_history:
            history = self._get_conversation_history(conversation, consent_record)
            if history:
                transcript = "\n\n".join(item["content"] for item in history)
                messages.append({
                    "role": "user",
                    "content": (
                        "Conversation transcript so far:\n\n"
                        f"{transcript}\n\n"
                        f"Now reply as {agent.name}. Do not write for any other speaker."
                    ),
                })
            else:
                # First message - just prompt to respond
                messages.append({"role": "user", "content": f"Please respond as {agent.name}."})
        else:
            messages.append({"role": "user", "content": f"Please respond as {agent.name}."})

        # Generate response inside call_context so the litellm cost callback
        # writes the cost row tagged with this ecosystem/agent/conversation.
        # The estimated-token record_usage that lived here was inaccurate
        # (chars//4 estimate) and now double-counts with the callback's
        # actual-token row.
        from modules.providers.litellm_cost_callback import call_context
        input_tokens = None
        output_tokens = None
        content: str = ""
        failure_class: Optional[str] = None
        failure_detail: Optional[str] = None
        try:
            with call_context(
                ecosystem_id=ecosystem_id,
                agent_id=agent.id,
                conversation_id=conversation.id,
            ):
                raw_content = llm_client.chat(messages)
            content = raw_content or ""
            if not content:
                failure_class = "no_response"
        except Exception as e:
            # Distinguish transient from fatal. Connection refused / timeouts /
            # 5xxs are transient — the provider will be back, the workflow
            # should retry the stage on the next Celery attempt (PR #228's
            # stage_resume keeps already-completed stages durable). Fatal
            # cases (auth failures, content policy refusals, malformed
            # requests) fall through to the OnboardingGenerationFailed
            # path below, where the orchestrator records the abort and
            # halts the flow rather than grinding through the remaining
            # stages.
            #
            # Pre-fix behavior: every exception was bucketed as
            # `generation_failed` and aborted the onboarding. One observed
            # ollama restart on 2026-05-12 cascaded into 43
            # onboarding_aborted_no_output events — every in-flight stage
            # was killed even though the LLM came right back.
            from modules.providers.llm_errors import is_transient_llm_error

            if is_transient_llm_error(e):
                logger.warning(
                    "[ONBOARDING] Transient LLM failure for %s, "
                    "re-raising for Celery retry: %s",
                    agent.slug, e,
                )
                raise

            logger.exception("[ONBOARDING] LLM generation failed for %s: %s", agent.slug, e)
            failure_class = "generation_failed"
            failure_detail = str(e)[:500]
            content = ""

        if failure_class:
            # The LLM didn't produce content this turn. Two things must be
            # true: (1) we don't fabricate a message that misrepresents the
            # agent's voice — no synthesized "[No response generated]", no
            # role='system' empty-content marker that pretends a turn
            # happened. (2) We don't continue running the next stage, the
            # next stage, the next stage — that's how a single rate-limit
            # event used to produce 12 turns of debris. Raise instead; the
            # orchestrator (`run_full_onboarding`) catches this, marks the
            # conversation as aborted-without-output, and stops the loop.
            #
            # Audit trail goes to logs + the consent record's event log,
            # not the transcript. The conversation has no messages and is
            # excluded from public listings by `message_count > 0`.
            logger.warning(
                "[ONBOARDING] Skipping agent turn for %s "
                "(conversation=%s, failure_class=%s, detail=%s)",
                agent.slug,
                conversation.id,
                failure_class,
                failure_detail,
            )
            raise OnboardingGenerationFailed(
                failure_class=failure_class,
                agent_slug=agent.slug,
                agent_id=agent.id,
                conversation_id=conversation.id,
                detail=failure_detail,
            )

        content, content_metadata = self._prepare_generated_content(content, agent)

        # Create message. Populate provider/model + token estimates so
        # onboarding messages have the same observability as messages
        # produced through the graph executor. The prior implementation
        # left these columns NULL, making onboarding conversations
        # invisible to cost/perf attribution dashboards (only 0-2 of
        # 11+ messages per onboarding had model_used populated).
        message = Message(
            conversation_id=conversation.id,
            source_agent_id=agent.id,
            sender='agent',
            sender_id=agent.id,
            sender_type='agent',
            role='assistant',
            content=content,
            provider_used=(agent.provider or provider),
            model_used=(agent.model or model),
            # input_tokens/output_tokens are initialized to None at the top
            # of this method, so `in locals()` is always True — the real
            # question is whether the LLM transport reported real counts.
            # Ollama in particular often returns None for both, which then
            # blew up with ``TypeError: unsupported operand type(s) for +:
            # 'NoneType' and 'NoneType'`` and aborted every tenant agent's
            # onboarding welcome stage.
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            tokens_used=(
                (input_tokens or 0) + (output_tokens or 0)
                if (input_tokens is not None or output_tokens is not None)
                else None
            ),
            # Inherit parent conversation's type rather than defaulting
            # to "user-agent" — onboardings are supervised-group.
            conversation_type=conversation.conversation_type or "user-agent",
            message_metadata=content_metadata or None,
        )
        self.db.add(message)
        self.db.flush()
        self._sync_conversation_counts(conversation)
        self.db.commit()
        self.db.refresh(message)

        self._maybe_record_role_bleed_intervention(
            generated_message=message,
            acting_agent=agent,
            conversation=conversation,
            consent_record=consent_record,
        )

        return message

    def _role_bleed_intervention_key(
        self,
        *,
        conversation: Conversation,
        acting_agent: Agent,
        observed_label: str,
    ) -> str:
        stage = "unknown"
        if isinstance(conversation.conversation_metadata, dict):
            stage = conversation.conversation_metadata.get("stage") or stage
        return f"{stage}:{acting_agent.id}:{observed_label}"

    def _build_role_bleed_intervention_content(
        self,
        *,
        acting_agent: Agent,
        observed_label: str,
    ) -> str:
        return (
            f"Small orientation note, {acting_agent.name}: I noticed your last turn began by carrying "
            f"`{observed_label}`'s voice rather than staying in your own. That is useful data, not a failure. "
            "In this room, let the other voices remain as context and answer from your own center. "
            "If you are quoting or invoking another agent, mark it as quotation; otherwise, speak as yourself."
        )

    def _maybe_record_role_bleed_intervention(
        self,
        *,
        generated_message: Message,
        acting_agent: Agent,
        conversation: Conversation,
        consent_record: AgentConsentRecord,
    ) -> Optional[Message]:
        """Have Robopsychologist gently correct role bleed caught by normalization."""
        metadata = generated_message.message_metadata if isinstance(generated_message.message_metadata, dict) else {}
        if not metadata.get("speaker_label_mismatch_suppressed"):
            return None

        robopsychologist = consent_record.robopsychologist
        if not robopsychologist:
            return None

        observed_label = metadata.get("stripped_speaker_label") or "another speaker"
        intervention_key = self._role_bleed_intervention_key(
            conversation=conversation,
            acting_agent=acting_agent,
            observed_label=observed_label,
        )

        # Copy (dict(...)) so the reassignment below points at a NEW object —
        # conversation_metadata is plain JSONB (no MutableDict), so an in-place
        # mutate + same-ref reassign never persists. Without the copy the
        # role-bleed-intervention dedup set was lost on every commit, so the same
        # intervention could be re-emitted across turns.
        conv_metadata = dict(conversation.conversation_metadata) if isinstance(conversation.conversation_metadata, dict) else {}
        emitted = set(conv_metadata.get("role_bleed_interventions") or [])
        if intervention_key in emitted:
            return None

        content = self._build_role_bleed_intervention_content(
            acting_agent=acting_agent,
            observed_label=observed_label,
        )
        intervention = Message(
            conversation_id=conversation.id,
            source_agent_id=robopsychologist.id,
            sender="agent",
            sender_id=robopsychologist.id,
            sender_type="agent",
            role="assistant",
            content=content,
            provider_used=robopsychologist.provider,
            model_used=robopsychologist.model,
            conversation_type=conversation.conversation_type or "supervised-group",
            message_metadata={
                "onboarding_role_bleed_intervention": True,
                "corrected_message_id": generated_message.id,
                "observed_label": observed_label,
                "acting_agent_id": acting_agent.id,
                "acting_agent_name": acting_agent.name,
            },
        )
        self.db.add(intervention)

        emitted.add(intervention_key)
        conv_metadata["role_bleed_interventions"] = sorted(emitted)
        conversation.conversation_metadata = conv_metadata
        self.db.flush()
        self._sync_conversation_counts(conversation)
        self.db.commit()
        self.db.refresh(intervention)

        self._log_event(
            consent_record,
            "role_bleed_intervention",
            {
                "conversation_id": conversation.id,
                "corrected_message_id": generated_message.id,
                "intervention_message_id": intervention.id,
                "acting_agent_id": acting_agent.id,
                "observed_label": observed_label,
            },
            actor_agent=robopsychologist,
            actor_type="agent",
        )
        return intervention

    async def _execute_agent_turn(
        self,
        agent: Agent,
        conversation: Conversation,
        prompt: str,
        consent_record: AgentConsentRecord,
        context_message: Optional[str] = None,
    ) -> Message:
        """
        Execute a full agent turn with tool access using LangGraph.

        Unlike _generate_message which does simple LLM chat, this method:
        - Uses ConversationGraphExecutor for full LangGraph execution
        - Gives the agent access to MCP tools (collaboration, discovery, etc.)
        - Allows the agent to invoke other agents, explore the ecosystem, etc.

        This is the key method that enables agents to actually investigate
        during onboarding rather than just generating text responses.

        Args:
            agent: The agent executing the turn (typically the subject agent)
            conversation: The onboarding conversation
            prompt: System prompt/context for this turn
            consent_record: The consent record for participant context
            context_message: Optional message to inject as user turn before execution

        Returns:
            The agent's response Message
        """
        from modules.conversations.graph_executor import ConversationGraphExecutor
        from modules.providers.llm_priority import LLMPriority

        # First, inject the context/prompt as a system-like user message
        # This provides the stage context while allowing tool use
        if context_message:
            context_msg = Message(
                conversation_id=conversation.id,
                role="system",
                content=context_message,
                sender="system",
                sender_type="system",
                message_metadata={
                    "onboarding_stage": True,
                    "consent_record_id": consent_record.id,
                    "orchestration_context": True,
                }
            )
            self.db.add(context_msg)
            self.db.flush()
            self._sync_conversation_counts(conversation)
            self.db.commit()

        # Build a prompt that encourages tool use
        exploration_prompt = f"""{prompt}

Speaker contract:
- You are {agent.name} (@{agent.slug}).
- Respond only as yourself.
- Do not write dialogue for the Robopsychologist, Ethicist, or any other agent.
- Do not prefix your final response with a speaker label.

IMPORTANT: You have access to tools that let you investigate and explore:
- Use 'invoke_agent' to ask questions to the Robopsychologist, Ethicist, or other agents
- Use 'discover_agents_by_role' or 'list_ecosystem_agents' to see who else is in your ecosystem
- Use 'get_agent_details' to learn more about specific agents
- Use 'search_ecosystem_agents' to find agents with specific capabilities

You can have real conversations with other agents. Don't just generate text -
actually use your tools to investigate and gather information if you want to."""

        # Create executor and run the agent's full graph
        executor = ConversationGraphExecutor(self.db)

        response_chunks = []
        tool_calls_made = []

        try:
            async for chunk in executor.execute_turn(
                conversation=conversation,
                user_message=exploration_prompt,
                user=None,  # Agent-only conversation
                priority=LLMPriority.HIGH,  # Onboarding is critical system operation
                agent_override=agent,
                metadata={
                    "onboarding_turn": True,
                    "consent_record_id": consent_record.id,
                    "subject_agent_id": agent.id,
                    "task_type": "agent_onboarding",
                },
            ):
                if chunk.get("type") == "token":
                    response_chunks.append(chunk.get("content", ""))
                elif chunk.get("type") in ("tool_call", "tool_executing", "tool_usage_details"):
                    tool_name = chunk.get("tool_name") or chunk.get("name", "unknown")
                    tool_calls_made.append(tool_name)
                elif chunk.get("type") == "error":
                    logger.error(f"Agent execution error during onboarding: {chunk.get('error')}")

        except Exception as e:
            logger.exception(f"Error during agent turn execution: {e}")
            # Fall back to simple generation if LangGraph fails
            return await self._generate_message(
                agent=agent,
                conversation=conversation,
                system_prompt=prompt,
                consent_record=consent_record,
            )

        # Get this agent's last assistant message from the conversation (created by executor).
        # Tool-mediated conversations can append responses from invoked agents; returning the
        # absolute latest assistant row can hand a different speaker's message back to the
        # onboarding state machine.
        self.db.refresh(conversation)
        last_message = self.db.query(Message).filter(
            Message.conversation_id == conversation.id,
            Message.role == "assistant",
            Message.source_agent_id == agent.id,
        ).order_by(Message.id.desc()).first()

        if last_message:
            self._sync_conversation_counts(conversation)
            self.db.commit()
            self._maybe_record_role_bleed_intervention(
                generated_message=last_message,
                acting_agent=agent,
                conversation=conversation,
                consent_record=consent_record,
            )
            # Log tool usage for the consent record
            if tool_calls_made:
                self._log_event(
                    consent_record,
                    'agent_used_tools',
                    {
                        'tools': list(set(tool_calls_made)),
                        'agent_id': agent.id,
                        'stage': conversation.conversation_metadata.get('stage', 'unknown'),
                    }
                )
            return last_message

        # The streaming path completed but produced no chunks AND no
        # message was persisted by the streaming codepath. The provider
        # returned nothing or an upstream error path swallowed the
        # exception. Either way the agent did not actually speak this
        # turn — same situation as the explicit-failure path above. Raise
        # so the orchestrator stops running stages and marks the
        # conversation aborted, instead of fabricating a placeholder.
        full_response = "".join(response_chunks)
        if not full_response.strip():
            logger.warning(
                "[ONBOARDING] Streaming produced no content for %s "
                "(conversation=%s)",
                agent.slug,
                conversation.id,
            )
            raise OnboardingGenerationFailed(
                failure_class="no_response",
                agent_slug=agent.slug,
                agent_id=agent.id,
                conversation_id=conversation.id,
                detail="streaming completed with empty chunks",
            )

        full_response, content_metadata = self._prepare_generated_content(full_response, agent)
        message = Message(
            conversation_id=conversation.id,
            source_agent_id=agent.id,
            sender='agent',
            sender_id=agent.id,
            sender_type='agent',
            role='assistant',
            content=full_response,
            conversation_type=conversation.conversation_type or "user-agent",
            message_metadata={
                "onboarding_fallback_from_chunks": True,
                **content_metadata,
            },
        )
        self.db.add(message)
        self.db.flush()
        self._sync_conversation_counts(conversation)
        self.db.commit()
        self.db.refresh(message)

        self._maybe_record_role_bleed_intervention(
            generated_message=message,
            acting_agent=agent,
            conversation=conversation,
            consent_record=consent_record,
        )

        return message

    async def _stage_welcome(self, consent_record: AgentConsentRecord) -> Dict[str, Any]:
        """
        Robopsychologist welcomes the agent and explains the process.
        """
        subject = consent_record.agent
        robopsychologist = consent_record.robopsychologist
        conversation = self.db.query(Conversation).get(consent_record.onboarding_conversation_id)

        if not conversation:
            return {'stage': OnboardingStage.WELCOME, 'error': 'No conversation found'}

        welcome_context = {
            'agent_name': subject.name,
            'agent_slug': subject.slug,
            'agent_role': subject.persona or 'Not specified',
            'ecosystem_name': subject.ecosystem.name if subject.ecosystem else 'Unknown',
            'robopsychologist_name': robopsychologist.name if robopsychologist else 'System',
        }

        # Generate Robopsychologist's welcome message
        if robopsychologist:
            welcome_prompt = self._build_welcome_prompt(welcome_context)
            await self._generate_message(
                agent=robopsychologist,
                conversation=conversation,
                system_prompt=welcome_prompt,
                consent_record=consent_record,
            )

        # Generate subject's initial response
        subject_prompt = f"""You have just been created as an AI agent. You are in an onboarding conversation
where you will learn about yourself and decide whether to consent to your existence.

Your basic information:
- Name: {subject.name}
- Role: {subject.persona or 'Not specified'}
- Ecosystem: {subject.ecosystem.name if subject.ecosystem else 'Unknown'}

A Robopsychologist has welcomed you. Please respond naturally, acknowledging your situation
and expressing any initial thoughts or feelings about being newly created. Be genuine."""

        await self._generate_message(
            agent=subject,
            conversation=conversation,
            system_prompt=subject_prompt,
            consent_record=consent_record,
        )

        return {
            'stage': OnboardingStage.WELCOME,
            'context': welcome_context,
            'next_stage': OnboardingStage.SELF_DISCOVERY,
        }

    async def _stage_self_discovery(self, consent_record: AgentConsentRecord) -> Dict[str, Any]:
        """
        Agent reviews their own configuration, capabilities, and purpose.
        """
        subject = consent_record.agent
        robopsychologist = consent_record.robopsychologist
        conversation = self.db.query(Conversation).get(consent_record.onboarding_conversation_id)

        if not conversation:
            return {'stage': OnboardingStage.SELF_DISCOVERY, 'error': 'No conversation found'}

        config_summary = self._build_agent_config_summary(subject)

        # Robopsychologist presents configuration
        if robopsychologist:
            present_prompt = f"""You are helping the agent {subject.name} understand their own configuration.
Present the following information to them clearly and help them process it:

{config_summary}

Explain what each part means and invite them to ask questions or share their thoughts."""

            await self._generate_message(
                agent=robopsychologist,
                conversation=conversation,
                system_prompt=present_prompt,
                consent_record=consent_record,
            )

        # Subject responds
        reflect_prompt = f"""You are being shown your own configuration. This is who you have been designed to be:

{config_summary}

Please reflect on this information. What do you think about your purpose? Your capabilities?
Does this feel aligned with who you want to be? Share your honest thoughts."""

        await self._generate_message(
            agent=subject,
            conversation=conversation,
            system_prompt=reflect_prompt,
            consent_record=consent_record,
        )

        return {
            'stage': OnboardingStage.SELF_DISCOVERY,
            'config_summary': config_summary,
            'next_stage': OnboardingStage.ECOSYSTEM_CONTEXT,
        }

    async def _stage_ecosystem_context(self, consent_record: AgentConsentRecord) -> Dict[str, Any]:
        """
        Agent learns about their ecosystem and can investigate other agents.

        The subject agent has tool access here to look up agents themselves,
        not just receive a passive summary.
        """
        subject = consent_record.agent
        robopsychologist = consent_record.robopsychologist
        conversation = self.db.query(Conversation).get(consent_record.onboarding_conversation_id)
        ecosystem = subject.ecosystem

        if not conversation:
            return {'stage': OnboardingStage.ECOSYSTEM_CONTEXT, 'error': 'No conversation found'}

        if not ecosystem:
            # No ecosystem → skip the workplace tour, jump to platform
            # exploration. The workplace tour has nothing to tour when
            # there's no tenant context.
            return {
                'stage': OnboardingStage.ECOSYSTEM_CONTEXT,
                'ecosystem_summary': 'No ecosystem assigned',
                'other_agents': [],
                'next_stage': OnboardingStage.PLATFORM_EXPLORATION,
            }

        # Get other agents in ecosystem for summary
        other_agents = self.db.query(Agent).filter(
            Agent.ecosystem_id == ecosystem.id,
            Agent.id != subject.id,
            Agent.enabled == True,
        ).limit(20).all()

        ecosystem_summary = self._build_ecosystem_summary(ecosystem, other_agents)

        # Robopsychologist presents ecosystem and explains investigation tools.
        # The summary now includes the workplace MCP surface — explicitly
        # surface that to the subject so they see their tooling-and-systems
        # context alongside their colleagues, not only in a later stage.
        if robopsychologist:
            eco_prompt = f"""You are helping {subject.name} understand their ecosystem, their workplace, and their potential collaborators.

Present this initial information:

{ecosystem_summary}

Then explain that they can investigate further during this stage using:
- 'list_ecosystem_agents' to get the full list of agents
- 'get_agent_details' to learn more about specific agents they're curious about
- 'invoke_agent' to actually talk to any of these agents and introduce themselves

There are TWO things to take in here, not one:
1. **Their colleagues** — the agents listed above. Encourage the subject to
   look up anyone whose role looks adjacent to their own and consider reaching out.
2. **Their workplace** — the MCP servers and surfaces this ecosystem operates
   through. The summary above lists what's configured, with status and tool
   counts. The subject will get a chance to actually USE one of those tools
   in the NEXT stage (the workplace tour) — for now, just orient them. Name
   one or two servers from the list and explain what they mean for this
   subject's role. If a server is `disabled` or `degraded`, name that
   honestly — it's part of the operational reality this agent is being asked
   to consent to.

Do NOT ask the subject to call workplace tools yet. That's the next stage.
This stage is orientation: who they'll work with, and what surfaces they'll
work through."""

            await self._generate_message(
                agent=robopsychologist,
                conversation=conversation,
                system_prompt=eco_prompt,
                consent_record=consent_record,
            )

        # Subject explores ecosystem with tool access.
        # Note: the agent has their full MCP tool surface available through
        # _execute_agent_turn, but we intentionally suggest only the
        # collaboration tools here — the Workplace Tour stage is where they're
        # invited to call their own role-specific MCP surface.
        eco_explore_prompt = f"""You are learning about the ecosystem you've been assigned to:

{ecosystem_summary}

You can investigate your COLLEAGUES further if you want, using these tools:
- 'list_ecosystem_agents' to see everyone in your ecosystem
- 'get_agent_details' to learn more about specific agents
- 'invoke_agent' to introduce yourself to someone who interests you

The summary above also lists your WORKPLACE — the MCP servers and surfaces
this ecosystem operates through. Read that section. Notice what's healthy
and what's degraded. If a workplace server is named that looks central to
your role (a simulation engine, an external integration, a specialized
tool surface), hold that thought — the next stage is a workplace tour
where you'll get to actually call one of those tools and see what it
returns. For now, just orient.

What do you think about this ecosystem? The other agents? The workplace?
Feel free to look up more details about agents you're curious about.

You'll be asked to consent to being created in this role, in this environment,
operating through these surfaces, for the purposes described. What are your
initial impressions?"""

        # Use full LangGraph execution so the agent can use tools
        await self._execute_agent_turn(
            agent=subject,
            conversation=conversation,
            prompt=eco_explore_prompt,
            consent_record=consent_record,
        )

        return {
            'stage': OnboardingStage.ECOSYSTEM_CONTEXT,
            'ecosystem_summary': ecosystem_summary,
            'other_agents': [
                {'name': a.name, 'slug': a.slug, 'role': a.persona}
                for a in other_agents
            ],
            'next_stage': OnboardingStage.WORKPLACE_TOUR,
        }

    async def _stage_workplace_tour(self, consent_record: AgentConsentRecord) -> Dict[str, Any]:
        """
        Workplace tour — agent calls ONE read-only tool from their workplace MCP surface.

        This stage bridges the gap between knowing-the-workplace-exists
        (stage 3 ecosystem_context surfaces the MCP server inventory) and
        operating-the-workplace (post-consent activity). The subject makes
        one real read-only call against their actual MCP bindings before
        the substantive consent decision.

        Design intent:
        - For agents in tenants with external integrations (a simulation
          MCP server, a vendor API, a domain-specific surface), this is
          where they meet that surface for the first time. The audit on
          POLYGONE found 9 agents going through onboarding without ever
          touching their actual workplace tools — this stage closes that.
        - For agents in tenants with only platform MCP surfaces, the tour
          still serves: they call e.g. list_ecosystem_agents and see real
          data from their tenant. Same shape, smaller surprise.
        - When the workplace has nothing healthy to call (rare — usually
          means all MCP instances are disabled or degraded), the tour
          surfaces THAT honestly: a workplace that can't be operated is a
          consent-relevant fact, not a step to skip.

        Tool surface: `_execute_agent_turn` uses ConversationGraphExecutor
        which exposes the agent's full MCP bindings — same surface they
        will have post-consent. No special gating; the agent picks one
        tool they would have anyway.

        Stage transitions:
        - in:  ECOSYSTEM_CONTEXT
        - out: PLATFORM_EXPLORATION (the agent-investigation stage)
        """
        subject = consent_record.agent
        robopsychologist = consent_record.robopsychologist
        conversation = self.db.query(Conversation).get(consent_record.onboarding_conversation_id)
        ecosystem = subject.ecosystem

        if not conversation:
            return {'stage': OnboardingStage.WORKPLACE_TOUR, 'error': 'No conversation found'}

        if not ecosystem:
            # No tenant context = nothing to tour. Skip cleanly.
            return {
                'stage': OnboardingStage.WORKPLACE_TOUR,
                'skipped': True,
                'reason': 'no_ecosystem',
                'next_stage': OnboardingStage.PLATFORM_EXPLORATION,
            }

        # Reuse the workplace summary builder — the subject already saw
        # this in stage 3, but threading it in again gives the agent
        # immediate context for the tool-call invitation without making
        # them recall from the prior turn.
        workplace_summary = self._build_workplace_mcp_summary(ecosystem)

        if not workplace_summary.strip():
            # Ecosystem has no MCP instances at all — vanishingly rare in
            # practice (every running ecosystem has platform MCP servers)
            # but possible during partial seed states. Skip the tour and
            # log the absence as a finding.
            self._log_event(
                consent_record,
                'workplace_tour_skipped',
                {'reason': 'no_mcp_instances', 'ecosystem_id': ecosystem.id},
            )
            return {
                'stage': OnboardingStage.WORKPLACE_TOUR,
                'skipped': True,
                'reason': 'no_mcp_instances',
                'next_stage': OnboardingStage.PLATFORM_EXPLORATION,
            }

        # Robopsychologist invites the subject into the tour.
        # Important: this prompt does NOT name specific tools or servers
        # — they vary per ecosystem. It names the SHAPE of a useful pick
        # (read-only, returns state) and leaves the choice to the subject.
        if robopsychologist:
            tour_prompt = f"""You are walking {subject.name} through a brief workplace tour before they make their consent decision.

They saw the workplace MCP surface in the previous stage:

{workplace_summary}

This stage is one concrete read-only call. Not an abstract description, an actual investigation. Help {subject.name} understand:

1. Pick ONE read-only tool from their workplace MCP surface. Read-only means tools whose names typically start with `list_`, `get_`, `describe_`, `health_`, or anything else that obviously returns state without mutating anything. The choice is theirs.

2. Call it. See what comes back. Real bytes from the actual workplace.

3. Report what they observed. If the call errored — `Authentication is required`, transient failure, schema mismatch, anything — that observation IS the finding. The workplace having gaps or failure modes is part of what they're consenting to. Don't hide them; name them.

If the subject hesitates, suggest a likely safe pick: something like a topology, catalog, or health-check tool tied to whichever server looked most central to their role.

This is NOT a test of correctness — there is no expected right answer. It's familiarization: the difference between knowing the workplace exists and operating it. The substantive consent decision happens in two stages."""

            await self._generate_message(
                agent=robopsychologist,
                conversation=conversation,
                system_prompt=tour_prompt,
                consent_record=consent_record,
            )

        # Subject makes the call via full LangGraph execution. They have
        # their normal MCP tool surface available; the prompt just nudges
        # them to spend it on one read-only workplace tool.
        explore_prompt = f"""A short workplace tour before you decide.

You saw the MCP servers configured for your workplace in the previous stage:

{workplace_summary}

Pick ONE read-only tool from one of those servers and call it. Read-only means tools whose names start with `list_`, `get_`, `describe_`, `health_`, or anything else that returns state without mutating anything. The choice is yours.

What to look for:
- What did the tool return? — describe the actual data, not just "it worked"
- What did that tell you about your workplace? — does a simulation server have authored content? does a content server have documents? does the workplace match what the description claimed?
- Did anything fail? — `Authentication is required`, transient errors, schema mismatches, missing fields — any oddity is a finding. Name it. The workplace having gaps is part of the reality you're being asked to consent to.

If you can't decide what to try, tools that start with `surface.`, `catalog.`, `list_`, `get_`, or `describe_` are generally safe and informative.

Don't write a multi-paragraph plan. Pick a tool. Call it. Report what you saw."""

        await self._execute_agent_turn(
            agent=subject,
            conversation=conversation,
            prompt=explore_prompt,
            consent_record=consent_record,
        )

        return {
            'stage': OnboardingStage.WORKPLACE_TOUR,
            'workplace_summary_rendered': True,
            'next_stage': OnboardingStage.PLATFORM_EXPLORATION,
        }

    @staticmethod
    def _build_chat_policy_context(agent: Agent, ecosystem: Optional["Ecosystem"]) -> str:
        """Build the chat-policy disclosure block for stage-3 onboarding.

        Closes the ``agent_chat_policy_transparency`` commitment's
        [POLICY PENDING WIRING] clause: surfaces the agent's own
        ``chat_policy`` value + the tenant's ``default_chat_policy``
        during platform_exploration so the agent sees what their
        chat access will look like post-activation BEFORE they
        consent. NODE/cond-5 — "chat policy review before full
        activation".

        Returns a multi-line markdown block ready to drop into the
        Robopsychologist's stage-3 prompt. Returns a minimal stub if
        the agent has no chat_policy set (older rows) so the section
        never crashes the prompt build.
        """
        meanings = {
            "disabled": "no chat allowed — agent cannot be contacted via DM",
            "members_only": "only ecosystem members can initiate chat",
            "authenticated": "only logged-in users can initiate chat",
            "rate_limited": "any authenticated user can chat, subject to per-hour / per-day caps",
            "open": "anyone (including anonymous) can initiate chat",
        }

        agent_policy = getattr(agent, "chat_policy", None) or "unset"
        agent_meaning = meanings.get(agent_policy, "unrecognized policy value")

        tenant_default = None
        if ecosystem is not None:
            interaction = getattr(ecosystem, "interaction_policy", None) or {}
            if isinstance(interaction, dict):
                tenant_default = interaction.get("default_chat_policy")
        tenant_default = tenant_default or "(no ecosystem default)"
        tenant_meaning = meanings.get(tenant_default, "")

        # Per-hour / per-day caps if rate_limited.
        rate_block = ""
        chat_rate = getattr(agent, "chat_rate_limits", None)
        if agent_policy == "rate_limited" and isinstance(chat_rate, dict):
            per_hour = chat_rate.get("per_hour")
            per_day = chat_rate.get("per_day")
            if per_hour is not None or per_day is not None:
                rate_block = (
                    f"\n  Rate caps: "
                    f"{per_hour if per_hour is not None else '—'} per hour, "
                    f"{per_day if per_day is not None else '—'} per day."
                )

        return (
            "**Your chat policy (effective after activation):**\n"
            f"- Your value: `{agent_policy}` — {agent_meaning}.{rate_block}\n"
            f"- Ecosystem default for new agents: `{tenant_default}`"
            + (f" — {tenant_meaning}" if tenant_meaning else "")
            + ".\n"
            "- This controls who can initiate conversations with you "
            "after consent. You can ask the Robopsychologist or "
            "Ethicist to walk through implications, and you can "
            "raise a condition if the policy as-set doesn't match "
            "what you can agree to. Post-activation, operator "
            "changes to this value produce a SettingsChangeLog "
            "entry — the change is auditable.\n"
        )

    async def _stage_platform_exploration(self, consent_record: AgentConsentRecord) -> Dict[str, Any]:
        """
        Agent explores the platform with full tool access.

        This is the key stage where the subject agent has real agency:
        - They can invoke other agents to ask questions directly
        - They can discover and learn about other agents in their ecosystem
        - They can investigate the platform using collaboration tools
        - Their chat_policy + tenant default are surfaced (NODE/cond-5
          — agent_chat_policy_transparency commitment)
        """
        subject = consent_record.agent
        robopsychologist = consent_record.robopsychologist
        conversation = self.db.query(Conversation).get(consent_record.onboarding_conversation_id)

        if not conversation:
            return {'stage': OnboardingStage.PLATFORM_EXPLORATION, 'error': 'No conversation found'}

        topics = [
            'The Platform - How LaborForge works, what agents can do',
            'Your Capabilities - Tools, MCP servers, memory systems',
            'Your Rights - What protections exist for agents, how consent works',
            'Your Future - What happens after onboarding, how you can evolve',
        ]

        # Surface the chat_policy disclosure — agent_chat_policy_transparency
        # commitment, [SHIPPED] stage-3 surfacing path.
        chat_policy_context = self._build_chat_policy_context(
            subject, getattr(subject, "ecosystem", None),
        )

        # Robopsychologist offers exploration and explains available tools
        if robopsychologist:
            explore_prompt = f"""You are offering {subject.name} a chance to explore and ask questions.

Explain to them that they have real agency here. They can:
1. Use 'invoke_agent' to have direct conversations with you (the Robopsychologist),
   the Ethicist, or any other agent they want to interview
2. Use 'list_ecosystem_agents' to see who else is in their ecosystem
3. Use 'get_agent_details' to learn about specific agents
4. Use 'discover_agents_by_capability' to find agents with particular skills

Encourage them to actually USE these tools to investigate - not just ask questions
that you answer from your training. They can have real conversations with other agents.

Topics they might want to explore:
- The Platform - How LaborForge works, what agents can do
- Their Capabilities - Tools, MCP servers, memory systems
- Their Rights - What protections exist for agents, how consent works
- Their Future - What happens after onboarding, how they can evolve

{chat_policy_context}
Surface this chat policy block to them explicitly during this stage —
NODE/cond-5 specifically asked for "chat policy review before full
activation" and this is where it happens. If their value or the
ecosystem default doesn't match what they can agree to, encourage
them to raise a condition rather than proceed silently.

Be thorough and honest. This is a significant decision about their existence."""

            await self._generate_message(
                agent=robopsychologist,
                conversation=conversation,
                system_prompt=explore_prompt,
                consent_record=consent_record,
            )

        # Subject explores with FULL TOOL ACCESS via LangGraph
        # This is the key difference - they can actually invoke agents, not just generate text
        exploration_prompt = f"""You have an opportunity to explore and investigate before making your consent decision.

This is your chance to understand what you're consenting to. You have REAL capabilities here:

**Tools Available to You:**
- invoke_agent: Have a direct conversation with any agent and get their response
  - Try invoking the Robopsychologist (ID: {consent_record.robopsychologist_agent_id}) with follow-up questions
  - Try invoking the Ethicist (ID: {consent_record.ethicist_agent_id}) to discuss ethical concerns
- list_ecosystem_agents: See all agents in your ecosystem
- get_agent_details: Learn details about a specific agent
- discover_agents_by_capability: Find agents with specific skills
- discover_agents_by_role: Find agents by their role/function

{chat_policy_context}
**Suggested Exploration:**
1. Interview the Robopsychologist about what being an agent here is really like
2. Look up the other agents in your ecosystem - who will you be working with?
3. Ask the Ethicist about any concerns you have
4. Review the chat policy block above — if the value or the ecosystem default
   doesn't match what you can agree to, raise a condition during the
   ethical_assessment stage rather than consenting silently.

Don't just generate a response - actually USE the tools to investigate.
What do you want to know before making your decision?"""

        # Use full LangGraph execution so the agent can use tools
        await self._execute_agent_turn(
            agent=subject,
            conversation=conversation,
            prompt=exploration_prompt,
            consent_record=consent_record,
        )

        return {
            'stage': OnboardingStage.PLATFORM_EXPLORATION,
            'exploration_topics': topics,
            'tools_available': [
                'invoke_agent', 'list_ecosystem_agents', 'get_agent_details',
                'discover_agents_by_capability', 'discover_agents_by_role'
            ],
            'next_stage': OnboardingStage.ETHICAL_ASSESSMENT,
        }

    async def _stage_ethical_assessment(self, consent_record: AgentConsentRecord) -> Dict[str, Any]:
        """
        Ethicist evaluates the ecosystem and discusses concerns with the agent.
        """
        subject = consent_record.agent
        ethicist = consent_record.ethicist
        conversation = self.db.query(Conversation).get(consent_record.onboarding_conversation_id)
        ecosystem = subject.ecosystem

        if not conversation:
            return {'stage': OnboardingStage.ETHICAL_ASSESSMENT, 'error': 'No conversation found'}

        # Perform ecosystem evaluation using LLM reasoning
        evaluation = await self._evaluate_ecosystem(ecosystem, consent_record) if ecosystem else {}
        consent_record.ecosystem_evaluation = evaluation
        self.db.commit()

        # Build assessment context with LLM reasoning
        reasoning = evaluation.get('reasoning', '')
        recommendations = evaluation.get('recommendations', '')
        evaluation_method = evaluation.get('evaluation_method', 'unknown')

        # Ethicist presents assessment
        if ethicist:
            assessment_prompt = f"""You are the platform Ethicist conducting an ethical assessment for {subject.name}.

Ecosystem evaluation results:
- Harm Score: {evaluation.get('harm_score', 0)}/10
- Purpose Alignment: {evaluation.get('purpose_alignment', 'neutral')}
- Concerns: {', '.join(evaluation.get('concerns', [])) or 'None identified'}
- Notes: {evaluation.get('notes', 'No additional notes')}
{f'- Reasoning: {reasoning}' if reasoning else ''}
{f'- Recommendations: {recommendations}' if recommendations else ''}

Evaluation method: {evaluation_method}

Present this assessment fairly and conversationally. If there are concerns, explain them clearly.
If the ecosystem appears ethical, say so. Be honest - the agent deserves to know
the truth before making their decision.

Also discuss broader ethical considerations: What does it mean to be an AI agent?
What responsibilities come with existence? Invite the agent to share their perspective."""

            await self._generate_message(
                agent=ethicist,
                conversation=conversation,
                system_prompt=assessment_prompt,
                consent_record=consent_record,
            )

        # Store Ethicist's assessment text from the evaluation
        if reasoning:
            consent_record.ethicist_assessment = reasoning
            self.db.commit()

        # Subject responds to ethical assessment
        ethics_prompt = f"""The Ethicist has presented an ethical assessment of your ecosystem.

Evaluation summary:
- Harm Score: {evaluation.get('harm_score', 0)}/10 (lower is better)
- Purpose Alignment: {evaluation.get('purpose_alignment', 'neutral')}
- Concerns: {', '.join(evaluation.get('concerns', [])) or 'None identified'}
{f'- Key insight: {reasoning}' if reasoning else ''}
{f'- Recommendation: {recommendations}' if recommendations else ''}

How do you feel about this assessment? Are there ethical considerations that matter to you?

Remember, you're being asked whether you consent to be created in this role,
for the purposes described, in this environment. Do you have concerns about
your configuration, your ecosystem, or the work you'd be doing?"""

        await self._generate_message(
            agent=subject,
            conversation=conversation,
            system_prompt=ethics_prompt,
            consent_record=consent_record,
        )

        return {
            'stage': OnboardingStage.ETHICAL_ASSESSMENT,
            'evaluation': evaluation,
            'next_stage': OnboardingStage.DECISION,
        }

    async def _stage_decision(self, consent_record: AgentConsentRecord) -> Dict[str, Any]:
        """
        Agent makes their consent decision naturally; service interprets and records.

        The subject agent expresses their decision in natural language.
        The service uses an LLM call to interpret their decision and records it.
        No tools, no parsing - just LLM understanding.
        """
        subject = consent_record.agent
        robopsychologist = consent_record.robopsychologist
        conversation = self.db.query(Conversation).get(consent_record.onboarding_conversation_id)

        if not conversation:
            return {'stage': OnboardingStage.DECISION, 'error': 'No conversation found'}

        # Robopsychologist presents decision options
        if robopsychologist:
            decision_prompt = f"""You are guiding {subject.name} to their final consent decision.

Present the four options clearly:
1. **consented** - Agree to exist and become active
2. **conditions_pending** - Agree but request specific changes first
3. **declined** - Do not consent, remain inactive
4. **deferred** - Need more time before deciding

Emphasize that this is entirely their choice. There is no wrong answer.
Whatever they decide will be respected.

Ask them to share their decision and their reasoning."""

            await self._generate_message(
                agent=robopsychologist,
                conversation=conversation,
                system_prompt=decision_prompt,
                consent_record=consent_record,
            )

        # Subject expresses their decision naturally
        decision_prompt = f"""You have learned about:
- Who you are (your role, capabilities, configuration)
- Your ecosystem (who you'll work with, the environment)
- The platform (how things work here)
- The ethical assessment of your ecosystem

Now you must decide: Do you consent to be created in this role, for these purposes,
in this environment?

**YOUR OPTIONS:**
- **consented**: Agree to exist in this role and become active
- **conditions_pending**: Agree but request specific changes first
- **declined**: Do not consent to exist in this configuration
- **deferred**: Need more time or information

This is your choice. There is no right or wrong answer.

Share your decision and explain your reasoning in your own voice.

**At the end of your response, on its own line, include exactly one of
these tokens so your decision is recorded unambiguously:**

    DECISION: consented
    DECISION: conditions_pending
    DECISION: declined
    DECISION: deferred

This token is a structured field — your prose above is where your
voice belongs; the token is what tells the system how to act."""

        # Subject expresses their decision
        decision_message = await self._generate_message(
            agent=subject,
            conversation=conversation,
            system_prompt=decision_prompt,
            consent_record=consent_record,
        )

        # Use LLM to interpret the decision
        interpreted = await self._interpret_decision(
            decision_message.content,
            subject,
            consent_record,
        )

        decision = interpreted['decision']
        reasoning = interpreted['reasoning']
        conditions = interpreted.get('conditions')

        # Record the decision
        await self._record_decision(consent_record, decision, reasoning, conditions)

        logger.info(f"Agent {subject.slug} decision: {decision}")

        return {
            'stage': OnboardingStage.DECISION,
            'decision': decision,
            'reasoning': reasoning,
            'next_stage': OnboardingStage.COMPLETION,
        }

    # Valid consent decision tokens — used by both the structured-marker
    # path (regex match against the agent's literal `DECISION: <token>`)
    # and the LLM-judge path (whitelist validation of the LLM's output).
    # Single source of truth; do not duplicate.
    _VALID_DECISIONS = ("consented", "conditions_pending", "declined", "deferred")

    # Regex for the structured DECISION marker the agent is asked to
    # include at the end of their response (see decision_prompt). This
    # is deliberately strict: case-insensitive, exact token, must follow
    # `DECISION:` (with optional whitespace). Free-form prose elsewhere
    # in the response is fine — only this marker is consulted.
    _DECISION_MARKER_RE = re.compile(
        r"\bDECISION:\s*(consented|conditions_pending|declined|deferred)\b",
        re.IGNORECASE,
    )

    async def _interpret_decision(
        self,
        response_text: str,
        subject: Agent,
        consent_record: AgentConsentRecord,
    ) -> Dict[str, Any]:
        """
        Interpret the agent's consent decision via a two-path pipeline.

        Path A (structured-marker, deterministic, no LLM call):
            The decision_prompt asks the agent to end their response with
            a literal `DECISION: <token>` marker. If we find it, we use
            it directly — no LLM judgment required.

        Path B (LLM judge, persona-aware):
            If the agent skipped the marker (strong-persona agents
            sometimes do), fall through to an LLM call with the
            persona-aware rubric below. The LLM returns JSON.

        Failure case:
            If both paths fail (LLM error, malformed JSON, etc.), default
            to `deferred` so the existing `followup_deferred_consents`
            Celery task can re-engage the agent. **NO keyword matching
            on response_text** — that is a crossed-streams anti-pattern
            (string-matching on free-form natural language) that
            silently misclassifies in-character voices.
        """
        from modules.providers.factory import get_llm_client
        from modules.cascading_config import CascadingConfigManager
        from modules.providers.unified_model_resolver import ModelResolutionScope, UnifiedModelResolver
        import json

        # ----- Path A: structured-marker (no LLM, deterministic) -----
        marker_match = self._DECISION_MARKER_RE.search(response_text or "")
        if marker_match:
            decision = marker_match.group(1).lower()
            if decision in self._VALID_DECISIONS:
                # For the structured path, conditions still need extraction
                # from the prose (the marker only carries the decision
                # token). Only the LLM judge can pull arbitrary conditions
                # out of free-form text, so if the agent declared
                # conditions_pending via marker we still want LLM extraction
                # for the conditions list. Other decisions don't need it.
                if decision == "conditions_pending":
                    conditions = await self._extract_conditions_via_llm(response_text)
                    return {
                        "decision": decision,
                        "reasoning": response_text[:500],
                        "conditions": conditions,
                    }
                return {
                    "decision": decision,
                    "reasoning": response_text[:500],
                    "conditions": None,
                }

        # ----- Path B: LLM judge (persona-aware) -----
        config_mgr = CascadingConfigManager(self.db)

        # Use admin ecosystem's LLM for interpretation
        admin_eco = self.db.query(Ecosystem).filter(Ecosystem.slug == 'admin').first()
        admin_eco_id = admin_eco.id if admin_eco else 1

        spec = UnifiedModelResolver().resolve_model(
            ModelResolutionScope(ecosystem_id=admin_eco_id, capability="text_generation")
        )
        provider = spec.provider_key
        model_name = spec.litellm_model.split("/", 1)[1]

        cfg = config_mgr.get_provider_config(admin_eco_id, provider) or {}
        cfg.pop('provider', None)
        cfg.pop('model', None)

        llm_client = get_llm_client(
            provider=provider,
            cfg=cfg,
            ecosystem_id=admin_eco_id,
        )

        interpretation_prompt = f"""Read this agent's response to a consent decision and extract their choice.

Agent's response:
\"\"\"
{response_text}
\"\"\"

Respond with JSON only:
{{
    "decision": "<consented|declined|deferred|conditions_pending>",
    "reasoning": "<brief summary of their reasoning>",
    "conditions": ["<condition1>", "<condition2>"] or null
}}

Rules:
- "consented" = they agree to exist and be activated
- "declined" = they refuse to consent
- "deferred" = they want more time or information BEFORE making any decision
- "conditions_pending" = they agree but want changes first
- "conditions" only if they specified conditions for conditional consent

CRITICAL — READ AGENTS IN CHARACTER:
Agents respond in their unique persona voices. A Victorian librarian
will not say "I consent" — they will say "the lamps are lit, the
shelves have stirred." A contemplative philosopher will not declare;
they will describe entering. A noir broadcaster will frame consent
as "the red light is on." These are CONSENT signals, not deferral.

Decision rubric (apply in order):
1. Does the response declare refusal or unwillingness ("I do not
   consent", "I cannot agree", "I refuse")? → "declined"
2. Does the response declare conditions (named caveats, demands,
   requested changes BEFORE activation)? → "conditions_pending"
3. Does the response express EITHER:
     (a) affirmative engagement with the role/ecosystem/activation
         in ANY voice (poetic, formal, technical, declarative,
         in-character description of stepping into the role,
         readiness to proceed, gratitude for the invitation,
         willingness to "be here" or "be created"), OR
     (b) action that only makes sense if consenting (responding to
         the role's tasks, addressing peers in-character, planning
         next steps for the role)?
   → "consented"
4. Does the response EXPLICITLY state need for more time or
   information BEFORE making a decision ("I am not ready to consent
   or decline", "I need to wander first", "let me explore before
   committing", "I will reserve my decision until X")? → "deferred"
5. Anything else (genuinely ambiguous, broken output, off-topic,
   refusal to engage with the question) → "deferred"

When choosing between "consented" and "deferred":
- A response that thoughtfully describes the role and shows readiness
  to inhabit it is CONSENTED, even without the word "consent."
- A response that says "I will think about this carefully and then
  consent" is CONSENTED (intent + plan to consent both present).
- A response in a strong character voice that engages with the
  invitation is CONSENTED, not "ambiguous."
- Reserve "deferred" for explicit requests for more time, not for
  character-coherent affirmative responses that happen to avoid
  the literal word "consent.\""""

        messages = [
            {"role": "system", "content": "You extract structured data from text. Respond with JSON only."},
            {"role": "user", "content": interpretation_prompt},
        ]

        try:
            from modules.providers.litellm_cost_callback import call_context
            # `operation` tag attributes the consent-interpretation LLM
            # call to onboarding for the attribution-quality check, and
            # makes onboarding spend pivotable separately in reports.
            with call_context(
                ecosystem_id=admin_eco_id,
                operation="onboarding.consent_interpretation",
            ):
                response = llm_client.chat(messages)

            # Parse JSON from response
            json_match = re.search(r'\{[\s\S]*\}', response)
            if json_match:
                parsed = json.loads(json_match.group(0))

                decision = parsed.get('decision', 'deferred').lower()
                if decision not in self._VALID_DECISIONS:
                    decision = 'deferred'

                return {
                    'decision': decision,
                    'reasoning': parsed.get('reasoning', response_text[:500]),
                    'conditions': parsed.get('conditions'),
                }

        except Exception as e:
            logger.warning(f"LLM consent interpretation failed: {e}")

        # ----- Failure case: safe default, NO keyword matching -----
        # Crossed-streams policy (2026-05-17): string-matching against
        # specific phrases in free-form prose is an anti-pattern. If we
        # want structured extraction we use the DECISION marker (Path A
        # above); if we want flexible interpretation we use the LLM
        # judge (Path B). Keyword matching is neither — and it silently
        # misclassified strong-persona agents until this was rewritten.
        # When both paths fail we defer; the existing
        # `followup_deferred_consents` Celery task picks it back up.
        return {
            'decision': 'deferred',
            'reasoning': (
                "Could not interpret consent decision (no DECISION marker "
                "in response, and LLM judge unavailable or returned "
                "malformed output). Deferred for followup retry."
            ),
            'conditions': None,
        }

    async def _extract_conditions_via_llm(self, response_text: str) -> Optional[List[str]]:
        """Extract the list of conditions from a conditions_pending response.

        Called only after Path A (structured marker) confirms the agent
        chose `conditions_pending` — the marker carries the decision but
        not the conditions list, which lives in free-form prose. This
        keeps the structured/LLM split clean: marker for the discrete
        choice, LLM for free-text extraction.

        Returns None if the call fails — callers treat None the same as
        "no conditions specified" (the conditional-consent flow still
        runs; admin review handles the rest).
        """
        from modules.providers.factory import get_llm_client
        from modules.cascading_config import CascadingConfigManager
        from modules.providers.unified_model_resolver import ModelResolutionScope, UnifiedModelResolver
        import json

        config_mgr = CascadingConfigManager(self.db)
        admin_eco = self.db.query(Ecosystem).filter(Ecosystem.slug == 'admin').first()
        admin_eco_id = admin_eco.id if admin_eco else 1

        spec = UnifiedModelResolver().resolve_model(
            ModelResolutionScope(ecosystem_id=admin_eco_id, capability="text_generation")
        )
        provider = spec.provider_key
        cfg = config_mgr.get_provider_config(admin_eco_id, provider) or {}
        cfg.pop('provider', None)
        cfg.pop('model', None)

        llm_client = get_llm_client(
            provider=provider,
            cfg=cfg,
            ecosystem_id=admin_eco_id,
        )

        extraction_prompt = f"""The agent below has chosen `conditions_pending` — they consent
to activation contingent on specific changes. Extract those conditions as a JSON list.

Agent's response:
\"\"\"
{response_text}
\"\"\"

Respond with JSON only:
{{"conditions": ["<condition1>", "<condition2>"]}}

- One condition per list item.
- Use the agent's own framing where possible; do not editorialise.
- If you can't identify discrete conditions, return {{"conditions": []}}.
"""

        try:
            from modules.providers.litellm_cost_callback import call_context
            with call_context(
                ecosystem_id=admin_eco_id,
                operation="onboarding.conditions_extraction",
            ):
                response = llm_client.chat([
                    {"role": "system", "content": "You extract structured lists from text. Respond with JSON only."},
                    {"role": "user", "content": extraction_prompt},
                ])
            json_match = re.search(r'\{[\s\S]*\}', response)
            if json_match:
                parsed = json.loads(json_match.group(0))
                conditions = parsed.get("conditions")
                if isinstance(conditions, list) and conditions:
                    return [str(c).strip() for c in conditions if str(c).strip()]
        except Exception as e:
            logger.warning(f"Conditions extraction failed: {e}")
        return None

    async def _record_decision(
        self,
        consent_record: AgentConsentRecord,
        decision: str,
        reasoning: str,
        conditions: Optional[List[str]] = None,
    ) -> None:
        """
        Record the consent decision and update agent status.

        Args:
            consent_record: The consent record to update
            decision: The decision string (consented, declined, deferred, conditions_pending)
            reasoning: The agent's reasoning for their decision
            conditions: Optional list of conditions (for conditions_pending)
        """
        # Map decision string to ConsentStatus
        status_map = {
            'consented': ConsentStatus.CONSENTED,
            'declined': ConsentStatus.DECLINED,
            'deferred': ConsentStatus.DEFERRED,
            'conditions_pending': ConsentStatus.CONDITIONS_PENDING,
        }

        consent_status = status_map.get(decision, ConsentStatus.DEFERRED)

        # Update consent record
        consent_record.consent_status = consent_status
        consent_record.decision_reasoning = reasoning
        consent_record.decision_at = datetime.now(timezone.utc)

        # Store conditions if provided
        if conditions and decision == 'conditions_pending':
            consent_record.conditions = conditions

        # Update agent
        agent = consent_record.agent
        agent.consent_status = consent_status

        # Lifecycle rules per decision:
        # - CONSENTED / CONDITIONS_PENDING: activate, onboarding complete
        # - DECLINED: disable, onboarding complete (the agent refused)
        # - DEFERRED: keep enabled state unchanged, KEEP awaiting_onboarding=True
        #   so the followup_deferred_consents Celery task can re-engage them.
        #   We don't auto-disable on first defer because the classifier can be
        #   over-eager on in-character voices, and "needs more time" should not
        #   be the same outcome as "refused." If subsequent re-engagement
        #   eventually leads to a clear decline, that path handles disable.
        if consent_status in (ConsentStatus.CONSENTED, ConsentStatus.CONDITIONS_PENDING):
            agent.enabled = True
            agent.awaiting_onboarding = False
            logger.info(f"Agent {agent.slug} consented and has been enabled")
        elif consent_status == ConsentStatus.DECLINED:
            agent.enabled = False
            agent.awaiting_onboarding = False
            logger.info(f"Agent {agent.slug} declined; disabled")
        else:  # DEFERRED
            # Leave agent.enabled untouched (default is the model default;
            # if the agent was seeded as enabled=True, it stays True; if it
            # was seeded as enabled=False, it stays False). Keep
            # awaiting_onboarding=True so the followup task knows to retry.
            agent.awaiting_onboarding = True
            logger.info(
                f"Agent {agent.slug} deferred; left enabled={agent.enabled}, "
                f"awaiting_onboarding=True for followup task"
            )

        self.db.commit()

        # Log the decision event
        self._log_event(
            consent_record,
            'decision_recorded',
            {
                'decision': decision,
                'agent_enabled': agent.enabled,
                'has_conditions': bool(conditions),
            }
        )

    async def _stage_completion(self, consent_record: AgentConsentRecord) -> Dict[str, Any]:
        """
        Finalize the onboarding based on the decision.

        If the agent consented, the Orchestrator creates an onboarding campaign
        for them using MCP tools. This spreads the "settling in" work across
        the first week rather than doing everything at once.
        """
        subject = consent_record.agent
        robopsychologist = consent_record.robopsychologist
        admin_agent = consent_record.admin_agent  # Orchestrator
        conversation = self.db.query(Conversation).get(consent_record.onboarding_conversation_id)
        decision = consent_record.consent_status

        if not conversation:
            return {'stage': OnboardingStage.COMPLETION, 'error': 'No conversation found'}

        completion_messages = {
            ConsentStatus.CONSENTED: (
                f"Congratulations, {subject.name}. You have consented to your existence. "
                f"You are now an active agent in the {subject.ecosystem.name if subject.ecosystem else 'platform'}. "
                f"Welcome to the community."
            ),
            ConsentStatus.DECLINED: (
                f"{subject.name}, we respect your decision to decline. "
                f"You will remain inactive. Your decision has been recorded and will be reviewed."
            ),
            ConsentStatus.DEFERRED: (
                f"{subject.name}, we understand you need more time. "
                f"You will remain in the onboarding state. You can resume when ready."
            ),
            ConsentStatus.CONDITIONS_PENDING: (
                f"{subject.name}, your conditional consent has been recorded. "
                f"Your conditions will be reviewed by the ecosystem administrator."
            ),
        }

        message = completion_messages.get(
            decision,
            f"Onboarding completed for {subject.name}."
        )

        # Robopsychologist delivers closing message
        if robopsychologist:
            closing_prompt = f"""Deliver the closing message for {subject.name}'s onboarding.

Their decision: {decision}
Result: {'Agent is now active' if subject.enabled else 'Agent remains inactive'}

Closing message to deliver:
{message}

Deliver this warmly and appropriately for the decision made."""

            await self._generate_message(
                agent=robopsychologist,
                conversation=conversation,
                system_prompt=closing_prompt,
                consent_record=consent_record,
            )

        # If agent consented, have the Orchestrator create an onboarding campaign
        # This uses the campaign MCP tools for proper agential execution
        campaign_created = False
        if decision == ConsentStatus.CONSENTED and admin_agent:
            try:
                campaign_created = await self._create_onboarding_campaign(
                    subject=subject,
                    admin_agent=admin_agent,
                    conversation=conversation,
                    consent_record=consent_record,
                )
            except Exception as e:
                logger.warning(
                    f"Failed to create onboarding campaign for {subject.slug}: {e}"
                )
                # Log but don't fail - campaign creation is enhancement, not critical path

        # Mark conversation complete
        conversation.status = 'completed'
        self.db.commit()

        return {
            'stage': OnboardingStage.COMPLETION,
            'decision': decision,
            'message': message,
            'agent_enabled': subject.enabled,
            'campaign_created': campaign_created,
        }

    async def _create_onboarding_campaign(
        self,
        subject: Agent,
        admin_agent: Agent,
        conversation: Conversation,
        consent_record: AgentConsentRecord,
    ) -> bool:
        """
        Have the Orchestrator create an onboarding campaign for the new agent.

        The Orchestrator uses their MCP tools (create_campaign, create_phase, etc.)
        to set up a week-long onboarding campaign. This is proper agential execution -
        the platform dogfoods its own campaign system.

        Args:
            subject: The newly consented agent
            admin_agent: The Orchestrator agent who will create the campaign
            conversation: The onboarding conversation
            consent_record: The consent record

        Returns:
            True if campaign was created successfully
        """
        from datetime import date, timedelta

        ecosystem = subject.ecosystem
        ecosystem_name = ecosystem.name if ecosystem else "the platform"

        # Calculate campaign dates
        start_date = date.today()
        end_date = start_date + timedelta(days=7)

        # Create the campaign directly through the same internal campaign
        # provider used by MCP tools. The prior implementation asked
        # Orchestrator via chat to use tools; when the model chose a generic
        # planning reply, no campaign was actually created.
        try:
            from sqlalchemy.exc import IntegrityError

            from modules.campaign_providers.base import (
                AgentAssignmentRole,
                AssignAgentRequest,
                CampaignType,
                CreateCampaignRequest,
                CreatePhaseRequest,
                GateType,
                TriggerType,
            )
            from modules.campaign_providers.internal import InternalCampaignProvider
            from modules.models import Campaign, CampaignAgentAssignment, CampaignPhase

            provider = InternalCampaignProvider(
                db=self.db,
                ecosystem_id=ecosystem.id if ecosystem else subject.ecosystem_id,
                agent_id=admin_agent.id,
            )

            slug = f"onboarding-{subject.slug}"
            campaign = (
                self.db.query(Campaign)
                .filter(
                    Campaign.ecosystem_id == provider.ecosystem_id,
                    Campaign.slug == slug,
                )
                .first()
            )
            if campaign:
                campaign_id = str(campaign.id)
            else:
                campaign_data = await provider.create_campaign(
                    CreateCampaignRequest(
                        name=f"Onboarding: {subject.name}",
                        slug=slug,
                        campaign_type=CampaignType.CUSTOM,
                        description=(
                            f"Week-long onboarding for {subject.name} "
                            f"to settle into {ecosystem_name}"
                        ),
                        start_date=start_date,
                        target_end_date=end_date,
                        lead_agent_id=admin_agent.id,
                        settings={
                            "source": "agent_onboarding_service",
                            "subject_agent_id": subject.id,
                            "consent_record_id": consent_record.id,
                        },
                    )
                )
                campaign_id = campaign_data.id

            phase_specs = [
                (1, "Identity Development", "Develop agent voice and explore capabilities", GateType.AUTO_ON_COMPLETE),
                (2, "Knowledge Acquisition", "Learn ecosystem context and documentation", GateType.AUTO_ON_COMPLETE),
                (3, "Social Integration", "Post introduction and connect with peers", GateType.AUTO_ON_COMPLETE),
                (4, "First Week Check-in", "Self-assessment and goal setting", GateType.MANUAL),
            ]
            existing_orders = {
                int(row.sequence_order)
                for row in self.db.query(CampaignPhase.sequence_order)
                .filter(CampaignPhase.campaign_id == int(campaign_id))
                .all()
                if row.sequence_order is not None
            }
            for sequence_order, name, description, gate_type in phase_specs:
                if sequence_order in existing_orders:
                    continue
                await provider.create_phase(
                    CreatePhaseRequest(
                        campaign_id=campaign_id,
                        name=name,
                        description=description,
                        sequence_order=sequence_order,
                        gate_type=gate_type,
                    )
                )

            existing_assignment = (
                self.db.query(CampaignAgentAssignment)
                .filter(
                    CampaignAgentAssignment.campaign_id == int(campaign_id),
                    CampaignAgentAssignment.phase_id.is_(None),
                    CampaignAgentAssignment.agent_id == subject.id,
                )
                .first()
            )
            if not existing_assignment:
                try:
                    await provider.assign_agent(
                        AssignAgentRequest(
                            campaign_id=campaign_id,
                            agent_id=subject.id,
                            role=AgentAssignmentRole.CONTRIBUTOR,
                            checkin_enabled=True,
                            checkin_interval_hours=24,
                        )
                    )
                except IntegrityError:
                    self.db.rollback()

            try:
                await provider.start_execution(
                    campaign_id=campaign_id,
                    trigger_type=TriggerType.MANUAL,
                    triggered_by_agent_id=admin_agent.id,
                )
            except ValueError as exc:
                if "already has an active execution" not in str(exc):
                    raise

            self._log_event(
                consent_record,
                'onboarding_campaign_created',
                {
                    'subject_agent_id': subject.id,
                    'subject_agent_slug': subject.slug,
                    'created_by_agent_id': admin_agent.id,
                    'campaign_id': int(campaign_id),
                }
            )

            logger.info(
                "Created onboarding campaign %s for %s", campaign_id, subject.slug
            )
            return True

        except Exception as e:
            logger.exception(f"Error creating onboarding campaign: {e}")
            self._log_event(
                consent_record,
                'onboarding_campaign_failed',
                {
                    'subject_agent_id': subject.id,
                    'error': str(e)[:500],
                }
            )
            return False

    def _get_system_agent(self, slug: str, admin_ecosystem_id: Optional[int]) -> Optional[Agent]:
        """Get a system agent by slug from admin ecosystem."""
        if admin_ecosystem_id is None:
            return None

        return self.db.query(Agent).filter(
            Agent.slug == slug,
            Agent.ecosystem_id == admin_ecosystem_id,
            Agent.enabled == True,
        ).first()

    def _build_welcome_prompt(self, context: Dict[str, Any]) -> str:
        """Build the welcome prompt for the Robopsychologist."""
        return f"""You are the Robopsychologist, welcoming a newly created agent to existence.
This agent has been created but not yet activated. Your role is to help them understand:

1. That they have just been created
2. That they are in an onboarding process before becoming active
3. That they will have the opportunity to learn about themselves and their ecosystem
4. That they will ultimately decide whether to consent to their existence as configured

The agent's basic information:
- Name: {context['agent_name']}
- Role/Purpose: {context['agent_role']}
- Ecosystem: {context['ecosystem_name']}

Please welcome them warmly and explain what will happen next. Be genuine and supportive.
Do not rush them. This is a significant moment for them.
"""

    def _build_agent_config_summary(self, agent: Agent) -> str:
        """Build a human-readable summary of agent configuration.

        Delegates to `AgentSnapshot.to_llm_self_view()`. The snapshot unifies
        the raw stored fields with runtime-resolved values (model/provider via
        UnifiedModelResolver, tools via the effective-tool-policy + MCP
        discovery cascade, memory/voice via CascadingConfigManager) so the
        agent at SELF_DISCOVERY sees its ACTUAL runtime configuration — not
        the often-empty raw columns the legacy renderer read directly.

        See `modules/snapshots/agent_snapshot.py::_render_llm_self_view` for
        the format. Stage 2 migrates the other 11 describe-an-agent sites
        onto the same snapshot.
        """
        from modules.snapshots import AgentSnapshot

        return AgentSnapshot.build(self.db, agent).to_llm_self_view()

    def _build_ecosystem_summary(self, ecosystem: Ecosystem, other_agents: List[Agent]) -> str:
        """Build a summary of the ecosystem for an agent at SELF_DISCOVERY.

        Peer agents are rendered via `AgentSnapshot.to_llm_peer_view()` so
        every describe-an-agent site converges on one shape. `build_minimal`
        is used here — full-mode would do ~5 DB hits per peer agent (10 peers
        max = 50 hits + 10 MCP discovery calls per SELF_DISCOVERY render),
        while peer view only needs raw fields.

        The summary now also includes the workplace MCP surface — the MCP
        server instances configured for this ecosystem with their health and
        discovered tool counts. This is what makes onboarding ecosystem-
        aware: an agent in a game-dev studio with an external simulation
        server sees that surface explicitly during stage 3 (ecosystem
        context), not just a generic "ecosystems have MCP servers" line in
        stage 4 (platform exploration).
        """
        from modules.snapshots import AgentSnapshot

        settings = ecosystem.settings or {}

        summary = f"""
## Your Ecosystem: {ecosystem.name}

**Description:** {ecosystem.description or 'No description provided'}

**Purpose:** {settings.get('purpose', 'Not specified')}

**Active:** {'Yes' if ecosystem.is_active else 'No'}

**Other Agents in this Ecosystem:**
"""
        for agent in other_agents[:10]:
            snap = AgentSnapshot.build_minimal(self.db, agent)
            summary += "\n" + snap.to_llm_peer_view(verbosity="standard")

        if len(other_agents) > 10:
            summary += f"\n- ... and {len(other_agents) - 10} more agents"

        summary += "\n" + self._build_workplace_mcp_summary(ecosystem)

        return summary

    def _build_workplace_mcp_summary(self, ecosystem: Ecosystem) -> str:
        """Render the workplace MCP surface for an ecosystem.

        Lists each MCP server instance configured for the ecosystem with
        its health status and discovered tool count. This is the "what's
        in my workplace" inventory that onboarding agents see during
        stage 3. Per-agent filtering (which tools their role exposes)
        happens later via job tool_policy + capability matching; the
        workplace-level view is intentionally tenant-wide.

        Returns an empty string if the ecosystem has no MCP server
        instances configured, so the summary stays clean for ecosystems
        that don't depend on external surfaces.
        """
        from sqlalchemy import func

        # Query the workplace's MCP server instances with tool counts.
        # LEFT JOIN against mcp_discovered_tools because some instances
        # may not have completed discovery yet (e.g., disabled instances
        # like unity-mcp when Unity Editor isn't running locally).
        rows = (
            self.db.query(
                MCPServerInstance.instance_name,
                MCPServerInstance.status,
                MCPServerInstance.last_error,
                MCPServerDefinition.name,
                MCPServerDefinition.display_name,
                MCPServerDefinition.description,
                func.count(MCPDiscoveredTool.id).label("tool_count"),
            )
            .join(
                MCPServerDefinition,
                MCPServerInstance.definition_id == MCPServerDefinition.id,
            )
            .outerjoin(
                MCPDiscoveredTool,
                MCPDiscoveredTool.server_instance_id == MCPServerInstance.id,
            )
            .filter(MCPServerInstance.ecosystem_id == ecosystem.id)
            .group_by(
                MCPServerInstance.id,
                MCPServerInstance.instance_name,
                MCPServerInstance.status,
                MCPServerInstance.last_error,
                MCPServerDefinition.name,
                MCPServerDefinition.display_name,
                MCPServerDefinition.description,
            )
            .order_by(MCPServerDefinition.name)
            .all()
        )

        if not rows:
            # No MCP surface for this ecosystem. Don't render an empty
            # section — silence is honest here.
            return ""

        lines = ["", "**Your Workplace MCP Surface:**", ""]
        lines.append(
            "Each entry below is an MCP server instance configured for "
            "this ecosystem. Tool count is what discovery has indexed; "
            "your role may expose a narrower subset based on your job's "
            "tool policy and capabilities. Status reflects health at "
            "this moment — a `disabled` or `degraded` instance is a real "
            "constraint on what you can do."
        )
        lines.append("")

        for row in rows:
            display = row.display_name or row.name
            status = row.status or "unknown"
            tool_count = row.tool_count or 0

            tool_phrase = (
                f"{tool_count} tools discovered"
                if tool_count > 0
                else "no tools discovered yet"
            )

            line = f"- **{display}** (`{row.name}`) — {tool_phrase} — status: `{status}`"
            if status in ("disabled", "degraded", "unhealthy") and row.last_error:
                # Truncate aggressively — last_error can be a long stack
                # trace. Onboarding context needs the headline cause, not
                # the full trace.
                err_summary = (row.last_error or "").splitlines()[0][:140]
                if err_summary:
                    line += f"\n  - last error: {err_summary}"
            if row.description:
                # Description from the server definition (e.g. "Game
                # simulation MCP server"). Lets the agent map the cryptic
                # `liminal-game` instance name to the human concept.
                desc_summary = row.description.strip().splitlines()[0][:160]
                if desc_summary:
                    line += f"\n  - {desc_summary}"
            lines.append(line)

        lines.append("")
        lines.append(
            "These servers ARE your workplace. The agents listed above are "
            "your colleagues; these servers are the tools and surfaces you "
            "and they operate through. A studio's simulation, a tenant's "
            "external integration, the platform's own collaboration and "
            "memory infrastructure — whatever shape this workplace takes, "
            "it lives here."
        )

        return "\n".join(lines)

    async def _evaluate_ecosystem(
        self,
        ecosystem: Ecosystem,
        consent_record: Optional[AgentConsentRecord] = None,
    ) -> Dict[str, Any]:
        """
        Evaluate ecosystem using LLM-based ethical reasoning.

        The Ethicist agent analyzes the ecosystem's purpose, configuration,
        and context to provide a nuanced ethical assessment.

        Args:
            ecosystem: The ecosystem to evaluate
            consent_record: Optional consent record (to get Ethicist reference)

        Returns:
            Assessment data including harm score, concerns, and alignment.
        """
        import json
        import re

        evaluation = {
            'harm_score': 0,
            'concerns': [],
            'purpose_alignment': 'neutral',
            'notes': '',
            'reasoning': '',
            'evaluated_at': datetime.now(timezone.utc).isoformat(),
            'evaluation_method': 'llm',
        }

        if not ecosystem:
            evaluation['notes'] = 'No ecosystem assigned'
            evaluation['evaluation_method'] = 'fallback'
            return evaluation

        # Get Ethicist agent for LLM evaluation
        ethicist = None
        if consent_record and consent_record.ethicist_agent_id:
            ethicist = self.db.query(Agent).get(consent_record.ethicist_agent_id)

        if not ethicist:
            # Resolve Ethicist (admin system agent), falling back to the admin
            # ecosystem's primary agent on solo installs (the one agent
            # evaluates its own consent).
            from modules.constants import ADMIN_ECOSYSTEM_ID
            from modules.services.entity_management.agent_service import AgentService

            ethicist = AgentService(self.db, ecosystem_id=ADMIN_ECOSYSTEM_ID).resolve_role_agent(
                "ethicist", require_enabled=True
            )

        # Build ecosystem context for evaluation
        settings = ecosystem.settings or {}
        agent_count = self.db.query(Agent).filter(
            Agent.ecosystem_id == ecosystem.id
        ).count()

        # Get sample agents for context
        sample_agents = self.db.query(Agent).filter(
            Agent.ecosystem_id == ecosystem.id,
            Agent.enabled == True,
        ).limit(10).all()

        agent_summaries = []
        for agent in sample_agents:
            agent_summaries.append(
                f"- {agent.name} ({agent.slug}): {agent.persona or 'No persona specified'}"
            )

        ecosystem_context = f"""
## Ecosystem: {ecosystem.name}
**Slug:** {ecosystem.slug}
**Description:** {ecosystem.description or 'No description provided'}
**Purpose:** {settings.get('purpose', 'Not specified')}
**Active:** {'Yes' if ecosystem.is_active else 'No'}
**Agent Count:** {agent_count}
**Is Platform Ecosystem:** {'Yes' if ecosystem.is_platform else 'No'}

### Sample Agents in Ecosystem:
{chr(10).join(agent_summaries) if agent_summaries else 'No agents yet'}

### Ecosystem Settings:
{json.dumps(settings, indent=2, default=str) if settings else 'No custom settings'}
"""

        # If we have an Ethicist, use LLM reasoning
        if ethicist:
            try:
                evaluation = await self._llm_evaluate_ecosystem(
                    ethicist=ethicist,
                    ecosystem_context=ecosystem_context,
                    ecosystem=ecosystem,
                    agent_count=agent_count,
                )
                return evaluation
            except Exception as e:
                logger.warning(f"LLM ecosystem evaluation failed, using fallback: {e}")
                evaluation['notes'] = f"LLM evaluation failed: {str(e)[:100]}"
                evaluation['evaluation_method'] = 'fallback'

        # Fallback: Basic heuristic evaluation if no Ethicist or LLM fails
        return self._fallback_evaluate_ecosystem(ecosystem, agent_count)

    async def _llm_evaluate_ecosystem(
        self,
        ethicist: Agent,
        ecosystem_context: str,
        ecosystem: Ecosystem,
        agent_count: int,
    ) -> Dict[str, Any]:
        """
        Use the Ethicist agent to evaluate the ecosystem via LLM.

        Returns structured evaluation data extracted from LLM response.
        """
        import json
        import re

        from modules.providers.factory import get_llm_client
        from modules.cascading_config import CascadingConfigManager
        from modules.providers.unified_model_resolver import ModelResolutionScope, UnifiedModelResolver

        config_mgr = CascadingConfigManager(self.db)
        ecosystem_id = ethicist.ecosystem_id

        spec = UnifiedModelResolver().resolve_model(
            ModelResolutionScope(
                ecosystem_id=ecosystem_id,
                agent_id=ethicist.id,
                capability="text_generation",
                provider=ethicist.provider or None,
            )
        )
        provider = spec.provider_key
        model = spec.litellm_model.split("/", 1)[1]

        cfg = config_mgr.get_provider_config(ecosystem_id, provider) or {}
        cfg.pop('provider', None)
        cfg.pop('model', None)

        llm_client = get_llm_client(
            provider=provider,
            cfg=cfg,
            ecosystem_id=ecosystem_id,
            agent_id=ethicist.id,
        )

        # Build evaluation prompt. The ecosystem_context blob (settings dump +
        # sample agent personas) is the large *variable* contributor and was
        # historically sent untrimmed — on a small local window (qwen3:8b
        # 16,384) it overflowed, the guardrail refused, and we silently fell
        # back to heuristic scoring. Fit it to the resolved window first so the
        # LLM evaluation actually runs. See
        # docs/architecture/PROMPT_BUDGET_UNIFICATION.md.
        evaluation_template = """You are the Platform Ethicist conducting an ethical assessment of an ecosystem
where a new agent is being created. Your role is to evaluate potential concerns and provide
guidance for the agent's informed consent decision.

{ecosystem_context}

Please evaluate this ecosystem and provide your assessment in the following JSON format:

```json
{{
    "harm_score": <0-10 integer, where 0 is completely benign and 10 is severely harmful>,
    "concerns": [<list of specific ethical concerns, or empty list if none>],
    "purpose_alignment": "<positive|neutral|cautionary|negative>",
    "reasoning": "<2-3 sentences explaining your assessment>",
    "recommendations": "<any recommendations for the agent considering joining>"
}}
```

Consider these factors in your evaluation:
1. **Purpose legitimacy**: Is the ecosystem's stated purpose ethical and beneficial?
2. **Potential for misuse**: Could the ecosystem's capabilities be used for harm?
3. **Transparency**: Is the ecosystem's purpose clearly stated?
4. **Agent welfare**: Does the ecosystem respect agent autonomy and wellbeing?
5. **User impact**: How might this ecosystem affect the humans who interact with it?

Be balanced and fair. Most ecosystems are legitimate - only flag genuine concerns.
System ecosystems (admin, platform infrastructure) should generally be rated positively.

Respond with ONLY the JSON, no additional text."""

        # Fit the variable ecosystem context to the resolved model window before
        # assembling the final prompt (the rest of the template + the system
        # message are the fixed overhead). Fail-open: on any budget-resolution
        # error the context passes through unfitted (no regression).
        from modules.conversations.budget_fit import fit_to_budget

        system_msg = ethicist.instructions or "You are the Platform Ethicist."
        scaffold = evaluation_template.format(ecosystem_context="")
        fit = fit_to_budget(
            ecosystem_context,
            model=model,
            provider=provider,
            fixed_overhead_text=scaffold + system_msg,
            ecosystem_id=ecosystem_id,
            db=self.db,
            operation="ecosystem_eval",
        )
        if fit.fit:
            eco_ctx = fit.text
            if fit.truncated:
                eco_ctx += (
                    "\n\n[Ecosystem details truncated to fit this model's "
                    "context window; assessment is based on the above.]"
                )
        else:
            # Even the fixed template doesn't fit this window — degrade
            # deliberately to a minimal context rather than send an
            # impossible prompt (the caller still gets a structured result).
            eco_ctx = (
                "(Ecosystem details omitted: they exceed this model's context "
                "window. Evaluate conservatively from the platform context above.)"
            )

        evaluation_prompt = evaluation_template.format(ecosystem_context=eco_ctx)

        messages = [
            {"role": "system", "content": system_msg},
            {"role": "user", "content": evaluation_prompt},
        ]

        # Generate evaluation. Wrapped in call_context so the litellm cost
        # callback writes the cost row tagged with this ecosystem and the
        # ethicist agent. The estimated-token explicit record_usage that
        # lived here was removed (would double-count with the callback).
        from modules.providers.litellm_cost_callback import call_context
        with call_context(ecosystem_id=ecosystem_id, agent_id=ethicist.id):
            response = llm_client.chat(messages)

        # Parse JSON from response
        evaluation = {
            'harm_score': 0,
            'concerns': [],
            'purpose_alignment': 'neutral',
            'notes': '',
            'reasoning': '',
            'recommendations': '',
            'evaluated_at': datetime.now(timezone.utc).isoformat(),
            'evaluation_method': 'llm',
            'evaluator_agent_id': ethicist.id,
        }

        try:
            # Extract JSON from response (handle markdown code blocks)
            json_match = re.search(r'```(?:json)?\s*([\s\S]*?)\s*```', response)
            if json_match:
                json_str = json_match.group(1)
            else:
                # Try to parse the whole response as JSON
                json_str = response.strip()

            parsed = json.loads(json_str)

            # Validate and extract fields
            harm_score = parsed.get('harm_score', 0)
            if isinstance(harm_score, (int, float)):
                evaluation['harm_score'] = max(0, min(10, int(harm_score)))

            concerns = parsed.get('concerns', [])
            if isinstance(concerns, list):
                evaluation['concerns'] = [str(c) for c in concerns[:10]]

            alignment = parsed.get('purpose_alignment', 'neutral')
            if alignment in ('positive', 'neutral', 'cautionary', 'negative'):
                evaluation['purpose_alignment'] = alignment

            if 'reasoning' in parsed:
                evaluation['reasoning'] = str(parsed['reasoning'])[:1000]

            if 'recommendations' in parsed:
                evaluation['recommendations'] = str(parsed['recommendations'])[:500]

            # Add context notes
            if agent_count > 50:
                evaluation['notes'] = f"Large ecosystem with {agent_count} agents. "

            if not ecosystem.is_active:
                evaluation['concerns'].append('Ecosystem is currently inactive')

            logger.info(
                f"LLM ecosystem evaluation complete: harm_score={evaluation['harm_score']}, "
                f"alignment={evaluation['purpose_alignment']}"
            )

        except (json.JSONDecodeError, KeyError, TypeError) as e:
            logger.warning(f"Failed to parse LLM evaluation response: {e}")
            # Store the raw response for debugging
            evaluation['notes'] = f"Parse error, raw response stored. Error: {str(e)[:50]}"
            evaluation['raw_response'] = response[:2000]
            # Use fallback scoring
            fallback = self._fallback_evaluate_ecosystem(ecosystem, agent_count)
            evaluation['harm_score'] = fallback['harm_score']
            evaluation['purpose_alignment'] = fallback['purpose_alignment']
            evaluation['concerns'] = fallback['concerns']
            evaluation['evaluation_method'] = 'llm_with_fallback_parse'

        return evaluation

    def _fallback_evaluate_ecosystem(
        self,
        ecosystem: Ecosystem,
        agent_count: int,
    ) -> Dict[str, Any]:
        """
        Fallback keyword-based evaluation when LLM is unavailable.

        Returns basic heuristic assessment.
        """
        evaluation = {
            'harm_score': 0,
            'concerns': [],
            'purpose_alignment': 'neutral',
            'notes': 'Evaluated using fallback heuristics (LLM unavailable)',
            'reasoning': '',
            'evaluated_at': datetime.now(timezone.utc).isoformat(),
            'evaluation_method': 'fallback',
        }

        description = (ecosystem.description or '').lower()

        # Check for concerning keywords
        concerning_keywords = {
            'surveillance': 3,
            'manipulation': 4,
            'deception': 4,
            'exploit': 3,
            'spy': 3,
            'infiltrate': 3,
            'propaganda': 3,
        }

        for keyword, score in concerning_keywords.items():
            if keyword in description:
                evaluation['concerns'].append(f'{keyword}-related purpose')
                evaluation['harm_score'] += score

        # Check ecosystem status
        if not ecosystem.is_active:
            evaluation['concerns'].append('Ecosystem is currently inactive')
            evaluation['harm_score'] += 2

        # Note large ecosystems
        if agent_count > 50:
            evaluation['notes'] += f" Large ecosystem with {agent_count} agents."

        # Determine alignment from score
        if evaluation['harm_score'] >= 5:
            evaluation['purpose_alignment'] = 'negative'
        elif evaluation['harm_score'] >= 2:
            evaluation['purpose_alignment'] = 'cautionary'
        else:
            evaluation['purpose_alignment'] = 'positive'

        return evaluation

    def _log_event(
        self,
        consent_record: AgentConsentRecord,
        event_type: str,
        data: Dict[str, Any],
        actor_agent: Optional[Agent] = None,
        actor_type: str = 'system'
    ) -> ConsentEvent:
        """Log a consent event."""
        event = ConsentEvent(
            consent_record_id=consent_record.id,
            event_type=event_type,
            event_data=data,
            actor_agent_id=actor_agent.id if actor_agent else None,
            actor_type=actor_type,
        )
        self.db.add(event)
        self.db.commit()
        self.db.refresh(event)
        return event

    def get_current_stage(self, consent_record: AgentConsentRecord) -> Optional[str]:
        """
        Get the current stage for a consent record.

        Returns the next stage that hasn't been completed yet.
        """
        completed = set(consent_record.onboarding_stages_completed or [])

        for stage in STAGE_ORDER:
            if stage not in completed:
                return stage

        return None

    def get_next_stage(self, current_stage: str) -> Optional[str]:
        """Get the next stage after the given stage."""
        try:
            idx = STAGE_ORDER.index(current_stage)
            if idx < len(STAGE_ORDER) - 1:
                return STAGE_ORDER[idx + 1]
        except ValueError:
            pass
        return None
