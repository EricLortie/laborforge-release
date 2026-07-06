"""
Workflow Trigger Service

Provides utilities for triggering various system workflows automatically
in response to events (document upload, conversation analysis, etc.).
"""

import logging
from typing import Dict, Any, Optional
from sqlalchemy import select
from datetime import datetime, timezone

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.models import Agent, LangGraphWorkflow, Content
from modules.workflows.executor import WorkflowExecutor

logger = logging.getLogger(__name__)


async def trigger_escalation(
    conversation_id: int,
    ecosystem_id: int,
    summary_id: int,
    quality_score: int,
    sentiment: str,
    escalation_reason: str,
    priority: str = "high",
    **kwargs,
) -> Dict[str, Any]:
    """
    Module-level wrapper for WorkflowTrigger.trigger_escalation.

    Used by workflow function_call nodes to trigger escalation tasks.
    Creates its own database session for standalone execution.
    """
    from modules.database import get_async_session_local

    session_factory = get_async_session_local()
    async with session_factory() as db:
        trigger = WorkflowTrigger(db, ecosystem_id)
        return await trigger.trigger_escalation(
            conversation_id=conversation_id,
            ecosystem_id=ecosystem_id,
            summary_id=summary_id,
            quality_score=quality_score,
            sentiment=sentiment,
            escalation_reason=escalation_reason,
            priority=priority,
        )


async def _find_summarizer_agent(db, ecosystem_id: int) -> Optional[Agent]:
    """
    Find the Summarizer agent for a workflow trigger.

    Preference order:
    1) Ecosystem-local Summarizer (if an ecosystem overrides the system agent)
    2) Global system Summarizer (cascades from admin ecosystem)
    """
    # Prefer ecosystem-local override if present
    result = await db.execute(
        select(Agent).filter(
            Agent.ecosystem_id == ecosystem_id,
            Agent.slug == "summarizer",
        )
    )
    summarizer = result.scalar_one_or_none()
    if summarizer:
        return summarizer

    # Fallback to system agent (admin ecosystem cascades system agents)
    result = await db.execute(
        select(Agent).filter(
            Agent.slug == "summarizer",
            Agent.is_platform_agent == True,
        )
    )
    summarizer = result.scalar_one_or_none()
    if summarizer:
        return summarizer

    # Final fallback: the ecosystem's primary agent, then the admin agent
    # (solo installs where no summarizer is seeded). Async mirror of
    # AgentService.resolve_role_agent's primary-agent step.
    from modules.constants import ADMIN_ECOSYSTEM_ID
    from modules.models import Ecosystem

    for target_eco_id in (ecosystem_id, ADMIN_ECOSYSTEM_ID):
        eco_result = await db.execute(
            select(Ecosystem).filter(Ecosystem.id == target_eco_id)
        )
        eco = eco_result.scalar_one_or_none()
        if eco and eco.primary_agent_id:
            agent_result = await db.execute(
                select(Agent).filter(Agent.id == eco.primary_agent_id)
            )
            primary = agent_result.scalar_one_or_none()
            if primary:
                return primary

    # Last resort: the admin agent by slug.
    admin_result = await db.execute(
        select(Agent).filter(
            Agent.slug == "admin",
            Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
        )
    )
    return admin_result.scalar_one_or_none()


class WorkflowTrigger:
    """
    Service for triggering system workflows in response to events.
    
    Used for:
    - Document summarization after RAG processing
    - Conversation analysis after user messages
    - Periodic check-in workflows for agents
    - Automated content review workflows
    """
    
    def __init__(self, db, ecosystem_id: int):
        """
        Initialize workflow trigger service.
        
        Args:
            db: Database session (can be sync Session or async AsyncSession)
            ecosystem_id: Ecosystem context for workflows
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
    
    async def trigger_document_summarization(
        self,
        content_id: int,
        content_title: str,
        content_type: str,
        chunk_count: int,
        collection_name: str
    ) -> Dict[str, Any]:
        """
        Trigger document summarization workflow after RAG processing completes.
        
        This workflow:
        1. Finds the Summarizer agent
        2. Reads document content/chunks
        3. Generates a comprehensive summary
        4. Calls create_summary tool to persist it
        
        Args:
            content_id: ID of the content/document
            content_title: Title of the document
            content_type: MIME type or file type
            chunk_count: Number of chunks created during vectorization
            collection_name: Vector collection name
        
        Returns:
            Dict with success status, workflow_execution_id, or error
        """
        try:
            logger.info(f"Starting document summarization workflow for content {content_id}")
            
            summarizer = await _find_summarizer_agent(self.db, self.ecosystem_id)
            
            if not summarizer:
                return {
                    "success": False,
                    "error": "Summarizer agent not found in ecosystem"
                }
            
            logger.info(f"Found Summarizer agent (ID: {summarizer.id})")
            
            # Get document summarization workflow (async query)
            # This workflow should be seeded in imports/system/workflows.yaml
            result = await self.db.execute(
                select(LangGraphWorkflow).filter(
                    LangGraphWorkflow.slug == "document-summarization",
                    LangGraphWorkflow.is_system == True,
                    LangGraphWorkflow.is_active == True
                )
            )
            workflow = result.scalar_one_or_none()
            
            if not workflow:
                logger.warning("Document summarization workflow not found - skipping auto-summarization")
                return {
                    "success": False,
                    "error": "Document summarization workflow not seeded (slug: 'document-summarization')"
                }
            
            logger.info(f"Found document summarization workflow (ID: {workflow.id})")
            
            # Prepare workflow input state
            # These match the input_schema defined in document-summarization.yaml
            #
            # effort="big" opts this turn into thinking (modules/conversations/effort.py
            # -> local_models_overlay.py's think=false guard only fires when a caller
            # hasn't already set reasoning_effort). Local qwen3:8b reliably returns an
            # empty response (finish_reason="stop", zero completion tokens — not a
            # <think>-leakage or context-overflow case; both ruled out) when asked to
            # plan this workflow's ~10-field structured create_summary call under the
            # platform's default think=false; the same task succeeds with think=true.
            # Cloud providers ignore this hint.
            input_state = {
                "effort": "big",
                "content_id": content_id,
                "ecosystem_id": self.ecosystem_id,
                "content_title": content_title,
                "content_type": content_type,
                "chunk_count": chunk_count,
                "collection_name": collection_name,
                "trigger_reason": "rag_complete",
                "sample_strategy": "representative_chunks"
            }
            
            # Create workflow executor with passed async session
            # (self.db is now an AsyncSession when called from async task)
            # Create executor without session - it will create and own its own
            executor = WorkflowExecutor()
            
            # Execute workflow asynchronously
            logger.info(f"Triggering document summarization workflow for content {content_id}")
            
            # Run workflow (consume async generator)
            execution_id = None
            last_chunk: Optional[Dict[str, Any]] = None
            async for chunk in executor.execute_workflow(
                workflow=workflow,
                input_state=input_state,
                trigger_type="system",
                triggered_by_user_id=None
            ):
                # Extract execution ID from first chunk
                if execution_id is None and isinstance(chunk, dict):
                    execution_id = chunk.get('execution_id')
                if isinstance(chunk, dict):
                    last_chunk = chunk
            
            # Determine success/failure from the final streamed chunk.
            if not last_chunk:
                logger.error(
                    "Document summarization workflow produced no output chunks (content_id=%s, execution_id=%s)",
                    content_id,
                    execution_id,
                )
                return {
                    "success": False,
                    "workflow_execution_id": execution_id,
                    "error": "Workflow produced no output",
                }

            if last_chunk.get("status") != "completed":
                error_msg = last_chunk.get("error") or "Workflow failed"
                logger.error(
                    "Document summarization workflow failed for content %s (execution_id=%s): %s",
                    content_id,
                    execution_id,
                    error_msg,
                )
                return {
                    "success": False,
                    "workflow_execution_id": execution_id,
                    "content_id": content_id,
                    "workflow_slug": "document-summarization",
                    "error": error_msg,
                }

            # Workflow exited cleanly — but that ONLY means no node raised.
            # The Summarizer agent inside the workflow may have burned through
            # its LLM retries, returned a text response, and never called the
            # load-bearing `create_summary` tool. In that case the Summary
            # row stays at status='draft' with the 75-char reservation
            # placeholder, and the upstream Celery task wrapper sees
            # success=True and does NOT release the reservation. Result:
            # stuck-draft summaries the bootstrap doctor has to recover
            # 15+ minutes later. This was the underlying cause of the 9-
            # summary gap on the 2026-05-23 reset.
            #
            # Validate the durable outcome: the Summary row must have
            # transitioned out of 'draft'. If it hasn't, the workflow was
            # a soft failure — fail loudly so the upstream wrapper's
            # release path fires and the bootstrap doctor (or a later
            # Celery retry, since this returns a retryable error shape)
            # can re-acquire the slot.
            from modules.models import Summary as _Summary
            durable_check = await self.db.execute(
                select(_Summary.status).filter(
                    _Summary.subject_type == "document",
                    _Summary.subject_id == content_id,
                )
            )
            durable_status = durable_check.scalar_one_or_none()
            if durable_status is None or str(durable_status).strip().lower() == "draft":
                logger.error(
                    "Document summarization workflow exited completed for content %s "
                    "(execution_id=%s) but Summary row is %s — the Summarizer agent "
                    "did not call create_summary. Treating as soft failure so the "
                    "reservation gets released.",
                    content_id,
                    execution_id,
                    "missing" if durable_status is None else f"status={durable_status!r}",
                )
                return {
                    "success": False,
                    "workflow_execution_id": execution_id,
                    "content_id": content_id,
                    "workflow_slug": "document-summarization",
                    "error": (
                        f"Workflow exited completed but Summary row is "
                        f"{'missing' if durable_status is None else f'still in {durable_status!r}'}; "
                        f"create_summary tool was not called (probable: LLM retries exhausted)."
                    ),
                    "soft_failure": True,
                }

            logger.info(
                "Document summarization workflow completed for content %s (execution_id=%s)",
                content_id,
                execution_id,
            )

            return {
                "success": True,
                "workflow_execution_id": execution_id,
                "content_id": content_id,
                "workflow_slug": "document-summarization"
            }
            
        except Exception as e:
            logger.error(f"Failed to trigger document summarization workflow: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e)
            }
    
    async def trigger_conversation_analysis(
        self,
        conversation_id: int,
        trigger_reason: str = "inactivity"
    ) -> Dict[str, Any]:
        """
        Trigger conversation analysis workflow.
        
        This workflow:
        1. Analyzes conversation quality, sentiment, and status
        2. Creates a summary using create_summary tool
        3. Logs results for monitoring
        
        Args:
            conversation_id: ID of conversation to analyze
            trigger_reason: Why analysis was triggered (inactivity, user_request, etc.)
        
        Returns:
            Dict with success status, workflow_execution_id, or error
        """
        try:
            logger.info(f"Starting conversation analysis workflow for conversation {conversation_id}")
            
            summarizer = await _find_summarizer_agent(self.db, self.ecosystem_id)
            
            if not summarizer:
                return {
                    "success": False,
                    "error": "Summarizer agent not found in ecosystem"
                }
            
            # Get conversation analysis workflow (async query)
            result = await self.db.execute(
                select(LangGraphWorkflow).filter(
                    LangGraphWorkflow.slug == "conversation-analysis",
                    LangGraphWorkflow.is_system == True,
                    LangGraphWorkflow.is_active == True
                )
            )
            workflow = result.scalar_one_or_none()
            
            if not workflow:
                logger.warning("Conversation analysis workflow not found")
                return {
                    "success": False,
                    "error": "Conversation analysis workflow not seeded (slug: 'conversation-analysis')"
                }
            
            # Prepare workflow input
            # These match the input_schema defined in conversation-analysis.yaml
            #
            # effort="big" — same reasoning as trigger_document_summarization above:
            # this workflow also drives the Summarizer through a structured
            # create_summary call, and local qwen3:8b needs thinking enabled to
            # complete it (empty response otherwise). See that method's comment
            # for the full reproduction notes.
            input_state = {
                "effort": "big",
                "conversation_id": conversation_id,
                "ecosystem_id": self.ecosystem_id,
                "trigger_reason": trigger_reason,
                "analyze_full_history": True,
                "min_message_count": 2
            }
            
            # Create workflow executor with passed async session
            # (self.db is now an AsyncSession when called from async task)
            # Create executor without session - it will create and own its own
            executor = WorkflowExecutor()
            
            # Execute workflow
            execution_id = None
            last_chunk: Optional[Dict[str, Any]] = None
            async for chunk in executor.execute_workflow(
                workflow=workflow,
                input_state=input_state,
                trigger_type="system",
                triggered_by_user_id=None
            ):
                if execution_id is None and isinstance(chunk, dict):
                    execution_id = chunk.get('execution_id')
                if isinstance(chunk, dict):
                    last_chunk = chunk

            # Same load-bearing-tool check as trigger_document_summarization:
            # "workflow execution completed" only means no node raised. The
            # Summarizer agent inside the workflow can burn through LLM
            # retries, return a text response, and never call the
            # create_summary tool. We need to verify the durable Summary
            # row actually transitioned out of draft state before claiming
            # success — otherwise the upstream Celery wrapper skips the
            # reservation release and the row stays stuck forever.
            if not last_chunk or last_chunk.get("status") != "completed":
                error_msg = (last_chunk or {}).get("error") or "Workflow did not complete"
                logger.error(
                    "Conversation analysis workflow failed for conversation %s "
                    "(execution_id=%s): %s",
                    conversation_id, execution_id, error_msg,
                )
                return {
                    "success": False,
                    "workflow_execution_id": execution_id,
                    "conversation_id": conversation_id,
                    "workflow_slug": "conversation-analysis",
                    "error": error_msg,
                }

            from modules.models import Summary as _Summary
            durable_check = await self.db.execute(
                select(_Summary.status).filter(
                    _Summary.subject_type == "conversation",
                    _Summary.subject_id == conversation_id,
                )
            )
            durable_status = durable_check.scalar_one_or_none()
            if durable_status is None or str(durable_status).strip().lower() == "draft":
                logger.error(
                    "Conversation analysis workflow exited completed for conversation %s "
                    "(execution_id=%s) but Summary row is %s — Summarizer did not call "
                    "create_summary. Treating as soft failure.",
                    conversation_id,
                    execution_id,
                    "missing" if durable_status is None else f"status={durable_status!r}",
                )
                return {
                    "success": False,
                    "workflow_execution_id": execution_id,
                    "conversation_id": conversation_id,
                    "workflow_slug": "conversation-analysis",
                    "error": (
                        f"Workflow exited completed but Summary row is "
                        f"{'missing' if durable_status is None else f'still in {durable_status!r}'}; "
                        f"create_summary tool was not called (probable: LLM retries exhausted)."
                    ),
                    "soft_failure": True,
                }

            logger.info(f"Conversation analysis workflow completed for conversation {conversation_id}")

            return {
                "success": True,
                "workflow_execution_id": execution_id,
                "conversation_id": conversation_id,
                "workflow_slug": "conversation-analysis"
            }
            
        except Exception as e:
            logger.error(f"Failed to trigger conversation analysis workflow: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e)
            }
    
    async def trigger_escalation(
        self,
        conversation_id: int,
        ecosystem_id: int,
        summary_id: int,
        quality_score: int,
        sentiment: str,
        escalation_reason: str,
        priority: str = "high"
    ) -> Dict[str, Any]:
        """
        Queue escalation task for Admin Agent review.
        
        Creates a task in the Task model that will be assigned to the Admin Agent
        for manual review and action. Escalations are triggered when conversation
        analysis identifies issues that need human/admin attention.
        
        Args:
            conversation_id: ID of conversation needing escalation
            ecosystem_id: Ecosystem context
            summary_id: ID of the analysis summary
            quality_score: Quality score from analysis (0-100)
            sentiment: Sentiment assessment
            escalation_reason: Why escalation is needed
            priority: Task priority (high, critical, etc.)
        
        Returns:
            Dictionary containing:
            - success: Whether escalation was queued
            - task_id: ID of created escalation task
            - admin_agent_id: ID of admin agent assigned
        
        Example:
            result = await trigger.trigger_escalation(
                conversation_id=123,
                ecosystem_id=1,
                summary_id=45,
                quality_score=35,
                sentiment="negative",
                escalation_reason="User frustration; agent failed to resolve issue",
                priority="high"
            )
        """
        try:
            logger.info(
                f"Triggering escalation for conversation {conversation_id}: {escalation_reason}"
            )
            
            from modules.models import Task, Agent
            
            # Find Admin Agent (system agent with slug 'admin') - async query
            result = await self.db.execute(
                select(Agent).filter(
                    Agent.slug == "admin",
                    Agent.is_platform_agent == True,
                    Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID  # System agents are in admin ecosystem
                )
            )
            admin_agent = result.scalar_one_or_none()
            
            if not admin_agent:
                logger.error("Admin Agent not found, cannot create escalation task")
                return {
                    "success": False,
                    "error": "Admin Agent not found"
                }
            
            # Determine priority value
            priority_map = {
                "low": 1,
                "normal": 2,
                "high": 3,
                "critical": 4
            }
            priority_value = priority_map.get(priority.lower(), 3)
            
            # Create escalation task
            escalation_task = Task(
                task_id=f"escalation_{conversation_id}_{int(datetime.now(timezone.utc).timestamp())}",
                ecosystem_id=ecosystem_id,
                task_type="escalation",
                task_category="quality_review",
                # Manual review tasks are NOT executed by the scheduler (status != 'scheduled').
                # Keep function_name empty to avoid routing errors and to clearly indicate human action.
                function_name=None,
                description=f"Escalation: Review conversation {conversation_id} - {escalation_reason}",
                input_data={
                    "conversation_id": conversation_id,
                    "summary_id": summary_id,
                    "quality_score": quality_score,
                    "sentiment": sentiment,
                    "escalation_reason": escalation_reason,
                    "triggered_at": datetime.now(timezone.utc).isoformat(),
                    "requires_action": True
                },
                status="pending",
                priority=priority_value,
                target_agent_id=admin_agent.id,
                created_at=datetime.now(timezone.utc),
                scheduled_for=datetime.now(timezone.utc),  # Used for ordering in UI; not auto-executed while status='pending'
            )
            
            self.db.add(escalation_task)
            await self.db.commit()
            await self.db.refresh(escalation_task)
            
            logger.info(
                f"Created escalation task {escalation_task.task_id} for "
                f"Admin Agent (priority={priority})"
            )
            
            return {
                "success": True,
                "task_id": escalation_task.task_id,
                "admin_agent_id": admin_agent.id,
                "priority": priority
            }
        
        except Exception as e:
            logger.error(f"Failed to trigger escalation: {e}", exc_info=True)
            await self.db.rollback()
            return {
                "success": False,
                "error": str(e)
            }

