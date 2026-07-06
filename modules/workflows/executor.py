"""
Workflow Executor

This module executes compiled LangGraph workflows, tracks execution state,
handles errors, and persists execution history.
"""

import logging
import uuid
import asyncio
from typing import Dict, Any, AsyncIterator, Optional, List, Tuple
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from modules.workflows.compiler import WorkflowCompiler, CompilationError
from modules.workflows.state import create_initial_state
from modules.workflows.state_size import prune_workflow_state_for_persistence
from modules.workflows.error_handler import get_error_handler, WorkflowError, ErrorCategory, ErrorSeverity
from modules.workflows.metrics import get_metrics_collector, record_execution_metrics
from modules.models import LangGraphWorkflow, WorkflowExecution, WorkflowNodeExecution
from modules.conversations.checkpointer import _resolve_checkpointer_conn_str, open_pooled_checkpointer
from modules.monitoring import emit_workflow_event, MonitoringEventType
from modules.timeline.emitters import emit_scoped_timeline_event
from modules.telemetry.spans import workflow_execution_span
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.log_handlers.database_handler import LoggingContext

logger = logging.getLogger(__name__)


class ExecutionError(Exception):
    """Raised when workflow execution fails"""
    pass


class WorkflowAlreadyTerminalError(ExecutionError):
    """Raised when an execution row can no longer be adopted — another
    runner already owns or finished it.

    Distinct from generic ``ExecutionError`` so callers (queue processor,
    watchers, MCP server) can treat this as a *benign drain* rather than
    a real failure. The historical case: a workflow execution gets
    completed via one code path (inline run, callback, prior queue pass)
    while a queue item referencing the same execution_id is still sitting
    in the in-memory queue. When the queue processor finally dequeues it,
    adoption finds the row already ``completed`` — that's not a fault, the
    work was done. Log at info level, mark the queue item complete-success,
    move on.

    Since adoption became an *atomic* claim (a single conditional UPDATE of
    ``pending|failed|paused -> running``; see ``_adopt_or_create_execution``)
    a *lost claim* is raised here too — including when the current status is
    ``running``. Losing the claim is always benign: because only one process
    can win the conditional UPDATE, a process that sees ``running`` did NOT
    and cannot start a second run, so there is no double-run to guard
    against. This is why ``running`` is now drained here rather than raising
    a hard ``ExecutionError`` as it did under the old read-then-write path.
    ``running`` is still *not* a member of ``_TERMINAL_STATUSES`` — it is a
    non-terminal lost-claim, handled explicitly at the adoption site.
    """

    def __init__(self, execution_id: int, status: str):
        super().__init__(
            f"Workflow execution {execution_id} no longer adoptable "
            f"(status='{status}'); already claimed by another runner"
        )
        self.execution_id = execution_id
        self.status = status


# Terminal statuses where adoption is a no-op. ``failed`` is intentionally
# *not* terminal — failed executions are retryable via adoption.
_TERMINAL_STATUSES = frozenset({"completed", "cancelled"})


class InputValidationError(ExecutionError):
    """Raised when workflow input validation fails"""

    def __init__(self, message: str, missing_fields: List[str] = None, invalid_fields: List[Tuple[str, str]] = None):
        super().__init__(message)
        self.missing_fields = missing_fields or []
        self.invalid_fields = invalid_fields or []


def validate_workflow_input(input_state: Dict[str, Any], input_schema: Dict[str, Any]) -> Tuple[bool, List[str], List[Tuple[str, str]]]:
    """
    Validate input_state against workflow input_schema.

    Args:
        input_state: The input state provided to the workflow
        input_schema: The workflow's declared input schema

    Returns:
        Tuple of (is_valid, missing_fields, invalid_fields)
        invalid_fields is list of (field_name, error_message) tuples
    """
    if not input_schema or not isinstance(input_schema, dict):
        return True, [], []

    missing_fields = []
    invalid_fields = []

    # Check required fields
    required = input_schema.get("required", [])
    if isinstance(required, list):
        for field in required:
            if field not in input_state or input_state.get(field) is None:
                missing_fields.append(field)

    # Type validation for properties
    properties = input_schema.get("properties", {})
    if isinstance(properties, dict):
        for field_name, field_spec in properties.items():
            if field_name not in input_state:
                continue  # Only validate fields that are present

            value = input_state.get(field_name)
            expected_type = field_spec.get("type") if isinstance(field_spec, dict) else None

            if expected_type and value is not None:
                type_valid = True
                if expected_type == "string" and not isinstance(value, str):
                    type_valid = False
                elif expected_type == "integer" and not isinstance(value, int):
                    # Allow string integers
                    if isinstance(value, str):
                        try:
                            int(value)
                        except ValueError:
                            type_valid = False
                    else:
                        type_valid = False
                elif expected_type == "number" and not isinstance(value, (int, float)):
                    type_valid = False
                elif expected_type == "boolean" and not isinstance(value, bool):
                    type_valid = False
                elif expected_type == "array" and not isinstance(value, list):
                    type_valid = False
                elif expected_type == "object" and not isinstance(value, dict):
                    type_valid = False

                if not type_valid:
                    invalid_fields.append((field_name, f"Expected {expected_type}, got {type(value).__name__}"))

    is_valid = len(missing_fields) == 0 and len(invalid_fields) == 0
    return is_valid, missing_fields, invalid_fields


class WorkflowExecutor:
    """
    Execute LangGraph workflows with state tracking and persistence.
    
    The executor:
    1. Compiles the workflow using WorkflowCompiler
    2. Creates execution records in the database
    3. Streams execution progress
    4. Tracks node-level execution
    5. Handles errors and retries
    6. Persists final state and results
    
    Session Management:
    - If initialized without a db session, creates and owns its own session
    - Ensures session lifecycle is tied to workflow execution, not caller
    - Prevents "connection is closed" errors from session conflicts
    """
    
    def __init__(self, db: Optional[AsyncSession] = None):
        """
        Initialize executor with optional database session.
        
        Args:
            db: Optional async SQLAlchemy session. If None, executor creates its own.
        """
        if db is None:
            # Executor will create and own its own session
            from modules.database import get_async_session_local
            self._session_factory = get_async_session_local()
            self.db = None  # Will be created in execute_workflow
            self._owns_session = True
            logger.debug("WorkflowExecutor initialized with session ownership (will create own session)")
        else:
            # Use provided session (caller owns lifecycle)
            self.db = db
            self._session_factory = None
            self._owns_session = False
            logger.debug("WorkflowExecutor initialized with provided session (caller owns lifecycle)")
        
        self._checkpointer = None
        # Legacy: context manager from ``AsyncPostgresSaver.from_conn_string`` (single connection).
        # Prefer ``self._checkpointer_pool`` from ``open_pooled_checkpointer`` for durable runs.
        self._checkpointer_cm = None
        self._checkpointer_pool = None
        self._logging_context = None

    def _build_workflow_execution_event_metadata(
        self,
        *,
        workflow: LangGraphWorkflow,
        execution: WorkflowExecution,
        trigger_type: str,
        triggered_by_user_id: Optional[int],
        nodes_executed: Optional[int] = None,
        duration_ms: Optional[int] = None,
        extra_metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        metadata: Dict[str, Any] = {
            "workflow_id": int(workflow.id),
            "workflow_slug": workflow.slug,
            "workflow_execution_id": int(execution.id),
            "trigger_type": trigger_type,
            "subscription_target_label": workflow.name,
            "action_url": f"/workflows/{workflow.slug}" if workflow.slug else None,
            "triggered_by_user_id": triggered_by_user_id,
        }
        if nodes_executed is not None:
            metadata["nodes_executed"] = int(nodes_executed)
        if duration_ms is not None:
            metadata["duration_ms"] = int(duration_ms)
        if extra_metadata:
            metadata.update(extra_metadata)
        return metadata

    async def _emit_scoped_workflow_execution_event(
        self,
        *,
        workflow: LangGraphWorkflow,
        execution: WorkflowExecution,
        event_type: str,
        title: str,
        trigger_type: str,
        triggered_by_user_id: Optional[int],
        summary: Optional[str] = None,
        status: str = "completed",
        nodes_executed: Optional[int] = None,
        duration_ms: Optional[int] = None,
        warning_context: str = "workflow execution timeline event",
        extra_metadata: Optional[Dict[str, Any]] = None,
    ) -> bool:
        try:
            emit_kwargs = {
                "event_type": event_type,
                "ecosystem_id": int(workflow.ecosystem_id or ADMIN_ECOSYSTEM_ID),
                "agent_id": None,
                "title": title,
                "summary": summary,
                "source_type": "workflow_execution",
                "source_id": int(execution.id),
                "target_scope_type": "workflow",
                "target_scope_id": int(workflow.id),
                "metadata": self._build_workflow_execution_event_metadata(
                    workflow=workflow,
                    execution=execution,
                    trigger_type=trigger_type,
                    triggered_by_user_id=triggered_by_user_id,
                    nodes_executed=nodes_executed,
                    duration_ms=duration_ms,
                    extra_metadata=extra_metadata,
                ),
                "status": status,
                "duration_ms": duration_ms,
            }

            if isinstance(self.db, AsyncSession):
                from modules.database import SessionLocal
                from modules.timeline.emitters import emit_scoped_timeline_event_sync

                def _emit_with_sync_session() -> None:
                    sync_db = SessionLocal()
                    try:
                        emit_scoped_timeline_event_sync(sync_db, **emit_kwargs)
                    finally:
                        sync_db.close()

                await asyncio.to_thread(_emit_with_sync_session)
            else:
                await emit_scoped_timeline_event(self.db, **emit_kwargs)
            return True
        except Exception as e:
            logger.warning("Failed to emit %s: %s", warning_context, e)
            return False
    
    async def _get_checkpointer(self) -> AsyncPostgresSaver:
        """
        Get or create PostgreSQL checkpointer for durable execution.
        
        Returns:
            AsyncPostgresSaver instance
        """
        if self._checkpointer is None:
            # Route the checkpointer through the admin role (BYPASSRLS + CREATE
            # on schema public). The app role deliberately lacks CREATE, so
            # saver.setup() fails under DATABASE_URL with "permission denied
            # for schema public". See modules.conversations.checkpointer.
            db_url = _resolve_checkpointer_conn_str()
            self._checkpointer_cm = None
            self._checkpointer, self._checkpointer_pool = await open_pooled_checkpointer(db_url)
            # Setup checkpointer tables (idempotent) with cross-process DDL serialization.
            try:
                from modules.utils.postgres_advisory_lock import (
                    is_checkpointer_duplicate_type_error,
                    is_checkpointer_duplicate_migration_error,
                    postgres_advisory_lock,
                )
                async with postgres_advisory_lock(
                    conn_str=db_url,
                    lock_name="laborforge_langgraph_checkpointer_setup",
                    timeout_s=60,
                ):
                    await self._checkpointer.setup()
            except Exception as e:
                # Safety net: tolerate known DDL race error; otherwise propagate.
                try:
                    from modules.utils.postgres_advisory_lock import (
                        is_checkpointer_duplicate_migration_error,
                        is_checkpointer_duplicate_type_error,
                    )
                    if is_checkpointer_duplicate_type_error(e) or is_checkpointer_duplicate_migration_error(e):
                        logger.info("Workflow checkpointer setup hit known setup race; continuing")
                    else:
                        raise
                except Exception:
                    raise
        
        return self._checkpointer

    async def _adopt_or_create_execution(
        self,
        *,
        workflow: LangGraphWorkflow,
        effective_ecosystem_id: Optional[int],
        execution_start: datetime,
        trigger_type: str,
        triggered_by_user_id: Optional[int],
        input_state: Dict[str, Any],
        parent_execution_id: Optional[int],
        spawn_index: Optional[int],
        is_subworkflow: bool,
        existing_execution_id: Optional[int],
    ) -> WorkflowExecution:
        """Create a new execution row or adopt a pre-created pending row."""
        if existing_execution_id is not None:
            from sqlalchemy import select, update

            # Atomic adoption claim. The queue processor (and therefore this
            # adoption path) runs in EVERY uvicorn worker process (prod:
            # `--workers 4`) and in the workflow MCP server, while the
            # `workflow_executions` table is shared. The old
            # read-status-then-mutate let multiple processes each read the
            # same row as `pending` and all transition it to `running` — at
            # best ~70 WorkflowAlreadyTerminalError races/hour on idle prod,
            # at worst two processes double-running one execution (real LLM
            # spend + corrupt state).
            #
            # Instead, transition `pending|failed|paused -> running` in a
            # single conditional UPDATE. Exactly one process can match the
            # row; the rest get rowcount 0 and lose the claim. Losing is
            # ALWAYS benign here: because the claim is atomic we never
            # started (and cannot start) a second run, so whether the winner
            # is still `running` or already `completed`/`cancelled` we drain
            # via WorkflowAlreadyTerminalError. Only genuine anomalies
            # (missing row, wrong workflow) stay hard ExecutionErrors.
            _adoptable_statuses = ("pending", "failed", "paused")
            claim_stmt = (
                update(WorkflowExecution)
                .where(
                    WorkflowExecution.id == existing_execution_id,
                    WorkflowExecution.workflow_id == workflow.id,
                    WorkflowExecution.status.in_(_adoptable_statuses),
                )
                .values(
                    ecosystem_id=effective_ecosystem_id,
                    status="running",
                    trigger_type=trigger_type,
                    triggered_by_user_id=triggered_by_user_id,
                    input_state=input_state,
                    started_at=execution_start,
                    completed_at=None,
                    duration_ms=None,
                    error_message=None,
                    error_node=None,
                    current_node=None,
                    output_state=None,
                    checkpoint_data=None,
                    nodes_executed=0,
                    parent_execution_id=parent_execution_id,
                    spawn_index=spawn_index,
                    is_subworkflow=is_subworkflow,
                )
                .execution_options(synchronize_session=False)
            )

            current_status: Optional[str] = None
            # At most two attempts: a second pass only fires if the row
            # momentarily flapped back into an adoptable status between our
            # UPDATE and the diagnostic read (vanishingly rare).
            for _ in range(2):
                result = await self.db.execute(claim_stmt)
                await self.db.commit()
                if (result.rowcount or 0) >= 1:
                    # Won the claim. Reload the managed instance with the
                    # committed state for the rest of execute_workflow.
                    execution = await self.db.get(WorkflowExecution, existing_execution_id)
                    if execution is None:
                        raise ExecutionError(
                            f"Workflow execution {existing_execution_id} vanished after adoption claim"
                        )
                    await self.db.refresh(execution)
                    return execution

                # Lost the claim — read committed state to explain why.
                row = (
                    await self.db.execute(
                        select(
                            WorkflowExecution.workflow_id,
                            WorkflowExecution.status,
                        ).where(WorkflowExecution.id == existing_execution_id)
                    )
                ).one_or_none()
                if row is None:
                    raise ExecutionError(
                        f"Workflow execution {existing_execution_id} not found for adoption"
                    )
                row_workflow_id, current_status = row
                if row_workflow_id != workflow.id:
                    raise ExecutionError(
                        f"Workflow execution {existing_execution_id} does not belong to workflow {workflow.id}"
                    )
                if current_status in _TERMINAL_STATUSES or current_status == "running":
                    # Another runner owns it (`running`) or finished it
                    # (`completed`/`cancelled`). Benign lost-claim race.
                    raise WorkflowAlreadyTerminalError(
                        execution_id=existing_execution_id,
                        status=current_status,
                    )
                # Adoptable again (pending/failed/paused) — a flap; retry once.

            # Exhausted retries on a flapping row. Treat as a benign
            # lost-claim rather than spamming ERROR; the periodic recovery
            # sweep re-picks it up if it settles back to pending.
            raise WorkflowAlreadyTerminalError(
                execution_id=existing_execution_id,
                status=current_status or "unknown",
            )

        execution = WorkflowExecution(
            workflow_id=workflow.id,
            ecosystem_id=effective_ecosystem_id,
            status="running",
            trigger_type=trigger_type,
            triggered_by_user_id=triggered_by_user_id,
            input_state=input_state,
            started_at=execution_start,
            parent_execution_id=parent_execution_id,
            spawn_index=spawn_index,
            is_subworkflow=is_subworkflow,
        )
        self.db.add(execution)
        await self.db.commit()
        await self.db.refresh(execution)
        return execution

    async def _notify_circuit_breaker(self, workflow_id: int, success: bool) -> None:
        """
        Record an execution result for the workflow-level circuit breaker.

        Mirrors the sync ``WorkflowSelfHealingService.record_execution_result``
        logic, but operates on the executor's async session so we can call it
        directly from execute_workflow without a thread hop. Critical because
        without this hook, workflow breakers can never trip — the counter
        only lives in the sync service, and nothing in the execution path
        was previously updating it. The "circuit breakers enabled" claim
        was structurally incomplete until this wiring landed.

        Best-effort: failures here never propagate, so a misconfigured
        breaker can't fail an otherwise-successful execution.
        """
        try:
            from sqlalchemy import select
            stmt = select(LangGraphWorkflow).where(LangGraphWorkflow.id == workflow_id)
            result = await self.db.execute(stmt)
            workflow = result.scalar_one_or_none()
            if workflow is None or not workflow.circuit_breaker_enabled:
                return

            state_before = workflow.circuit_breaker_state or "closed"
            if success:
                if state_before == "half_open":
                    workflow.circuit_breaker_state = "closed"
                    workflow.circuit_breaker_failure_count = 0
                    logger.info(
                        "[CB] Workflow %s breaker CLOSED after half-open probe succeeded",
                        workflow_id,
                    )
                elif state_before == "closed":
                    if (workflow.circuit_breaker_failure_count or 0) > 0:
                        workflow.circuit_breaker_failure_count = 0
            else:
                workflow.circuit_breaker_failure_count = (workflow.circuit_breaker_failure_count or 0) + 1
                workflow.circuit_breaker_last_failure = datetime.now(timezone.utc)
                if state_before == "half_open":
                    workflow.circuit_breaker_state = "open"
                    logger.warning(
                        "[CB] Workflow %s breaker REOPENED after half-open probe failed",
                        workflow_id,
                    )
                elif state_before == "closed":
                    max_fail = workflow.circuit_breaker_max_failures or 5
                    if workflow.circuit_breaker_failure_count >= max_fail:
                        workflow.circuit_breaker_state = "open"
                        logger.warning(
                            "[CB] Workflow %s breaker TRIPPED OPEN after %d consecutive failures",
                            workflow_id,
                            workflow.circuit_breaker_failure_count,
                        )
            await self.db.commit()
        except Exception as e:
            logger.debug("[CB] Circuit breaker update failed (non-fatal): %s", e)

    async def execute_workflow(
        self,
        workflow: LangGraphWorkflow,
        input_state: Dict[str, Any],
        trigger_type: str = "manual",
        triggered_by_user_id: Optional[int] = None,
        config_overrides: Optional[Dict[str, Any]] = None,
        parent_execution_id: Optional[int] = None,
        spawn_index: Optional[int] = None,
        is_subworkflow: bool = False,
        existing_execution_id: Optional[int] = None,
    ) -> AsyncIterator[Dict[str, Any]]:
        """
        Execute workflow and stream progress.
        
        Args:
            workflow: LangGraphWorkflow model instance
            input_state: Initial state data for the workflow
            trigger_type: Type of trigger (manual, scheduled, webhook, event)
            triggered_by_user_id: User who triggered execution (optional)
            config_overrides: Optional config overrides (timeout, etc.)
            existing_execution_id: Adopt an existing pending/paused execution row
            
        Yields:
            Dict with execution progress updates:
            - execution_id: ID of the execution
            - status: Current status (running, completed, failed)
            - node_id: Currently executing node (if applicable)
            - event: Raw event data from LangGraph
            - completed: True when execution finishes
            - error: Error message (if failed)
            
        Raises:
            ExecutionError: If execution setup fails
        """
        # Create session if we own it
        if self._owns_session:
            self.db = self._session_factory()
            logger.info(f"[SESSION] Created new async session for workflow execution (owns_session=True)")
        else:
            logger.info(f"[SESSION] Using provided session for workflow execution (owns_session=False)")
        
        execution_start = datetime.now(timezone.utc)
        execution: Optional[WorkflowExecution] = None
        nodes_failed = 0
        first_error_message: Optional[str] = None
        timeout_override = (
            (config_overrides or {}).get("timeout_seconds")
            if isinstance(config_overrides, dict)
            else None
        )
        terminal_scoped_event_emitted = False
        # Guard against double-counting the breaker. The main finalize path
        # calls _notify_circuit_breaker inline (below), but early-exit paths
        # (timeout, node failure, compilation error, execution error, budget
        # tripped, etc.) short-circuit out and never reach it. The finally
        # block uses this flag as a backstop: if the main path already
        # notified, skip; otherwise notify from whatever terminal status
        # was set on the execution.
        breaker_notified = False

        try:
            max_execution_seconds = int(
                timeout_override if timeout_override is not None else (workflow.timeout_seconds or 3600)
            )
        except (TypeError, ValueError):
            max_execution_seconds = 3600
        if max_execution_seconds < 60:
            max_execution_seconds = 60

        # Check seeding gate - defer workflow execution during seeding to avoid rate limiting
        # This is a defense-in-depth check; primary gating happens at task level
        try:
            from modules.seeding_gate import is_seeding_in_progress
            if is_seeding_in_progress():
                # Check if workflow has agent nodes (makes LLM calls)
                reactflow_def = getattr(workflow, "reactflow_definition", {}) or {}
                nodes = reactflow_def.get("nodes", [])
                has_agent_nodes = any(
                    n.get("type") in ("agent_call", "agent_stream", "multi_agent_debate", "multi_agent")
                    or n.get("data", {}).get("type") in ("agent_call", "agent_stream", "multi_agent_debate", "multi_agent")
                    for n in nodes
                )
                if has_agent_nodes:
                    logger.warning(
                        "[WORKFLOW] Seeding in progress - blocking workflow %s (has agent nodes)",
                        workflow.id
                    )
                    yield {
                        "status": "failed",
                        "error": "Workflow execution deferred: seeding in progress",
                        "seeding_blocked": True,
                        "completed": True
                    }
                    return
        except Exception as e:
            logger.debug("[WORKFLOW] Seeding gate check failed: %s", e)

        # Determine the "effective" ecosystem_id for this execution.
        # System workflows can be stored in admin ecosystem but executed against other ecosystems.
        effective_ecosystem_id: Optional[int] = None
        try:
            if isinstance(input_state, dict) and input_state.get("ecosystem_id") is not None:
                effective_ecosystem_id = int(input_state.get("ecosystem_id"))
            else:
                effective_ecosystem_id = int(workflow.ecosystem_id)
        except Exception:
            effective_ecosystem_id = workflow.ecosystem_id

        # Validate required inputs against workflow input_schema (fail fast with clear message).
        try:
            schema = getattr(workflow, "input_schema", None) or {}
            if schema and isinstance(schema, dict) and isinstance(input_state, dict):
                is_valid, missing_fields, invalid_fields = validate_workflow_input(input_state, schema)

                if not is_valid:
                    error_parts = []
                    if missing_fields:
                        error_parts.append(f"Missing required fields: {', '.join(missing_fields)}")
                    if invalid_fields:
                        type_errors = [f"{f}: {e}" for f, e in invalid_fields]
                        error_parts.append(f"Type errors: {'; '.join(type_errors)}")

                    raise InputValidationError(
                        f"Workflow input validation failed. {' '.join(error_parts)}",
                        missing_fields=missing_fields,
                        invalid_fields=invalid_fields
                    )

                logger.debug(f"Input validation passed for workflow {workflow.id}")
        except InputValidationError:
            raise
        except ExecutionError:
            raise
        except Exception as validation_err:
            # Log but don't block execution due to schema parsing issues.
            logger.warning(f"Input validation skipped due to error: {validation_err}")
        
        try:
            async with workflow_execution_span(
                workflow_id=workflow.id,
                workflow_name=workflow.name,
                ecosystem_id=effective_ecosystem_id,
                trigger_type=trigger_type,
                triggered_by_user_id=triggered_by_user_id,
                input_state=input_state
            ):
                try:
                    execution = await self._adopt_or_create_execution(
                        workflow=workflow,
                        effective_ecosystem_id=effective_ecosystem_id,
                        execution_start=execution_start,
                        trigger_type=trigger_type,
                        triggered_by_user_id=triggered_by_user_id,
                        input_state=input_state,
                        parent_execution_id=parent_execution_id,
                        spawn_index=spawn_index,
                        is_subworkflow=is_subworkflow,
                        existing_execution_id=existing_execution_id,
                    )

                    # Set up logging context for all subsequent logs in this execution
                    # This ensures workflow_id and execution_id appear in LogEntry fields
                    self._logging_context = LoggingContext(
                        ecosystem_id=effective_ecosystem_id,
                        workflow_id=str(workflow.id),
                        task_id=str(execution.id),  # execution_id stored as task_id in LogEntry
                        user_id=triggered_by_user_id,
                    )
                    self._logging_context.__enter__()

                    logger.info(f"Starting workflow execution {execution.id} for workflow {workflow.id}")

                except WorkflowAlreadyTerminalError as e:
                    # Benign race: another runner won the atomic adoption claim
                    # (it is now `running`, or already `completed`/`cancelled`).
                    # The caller (queue_processor) drains it cleanly, so it is
                    # NOT an error — log at INFO. Previously this surfaced as
                    # ~70 ERROR rows/hour on an idle prod.
                    logger.info("Workflow execution adoption skipped (claimed by another runner): %s", e)
                    raise
                except Exception as e:
                    logger.error(f"Failed to create workflow execution record: {e}")
                    # Re-raise to be handled by outer exception handler
                    raise

                # Emit workflow started event
                try:
                    await emit_workflow_event(
                        MonitoringEventType.WORKFLOW_STARTED,
                        workflow_id=workflow.id,
                        execution_id=execution.id,
                        ecosystem_id=effective_ecosystem_id,
                        workflow_name=workflow.name,
                        trigger_type=trigger_type
                    )
                except Exception as e:
                    logger.warning(f"Failed to emit workflow_started event: {e}")
                await self._emit_scoped_workflow_execution_event(
                    workflow=workflow,
                    execution=execution,
                    event_type="workflow_execution_started",
                    title=f"Workflow started: {workflow.name}",
                    summary=f"Trigger: {trigger_type}",
                    trigger_type=trigger_type,
                    triggered_by_user_id=triggered_by_user_id,
                    status="running",
                    warning_context="workflow execution start timeline event",
                )
                
                # Validate workflow definition before compilation
                reactflow_def = workflow.reactflow_definition
                if not reactflow_def or not isinstance(reactflow_def, dict):
                    raise CompilationError(
                        f"Workflow '{workflow.name}' has no ReactFlow definition. "
                        "The workflow may have been created without a valid definition."
                    )

                nodes = reactflow_def.get('nodes', [])
                if not nodes:
                    raise CompilationError(
                        f"Workflow '{workflow.name}' has an empty ReactFlow definition (no nodes). "
                        "Please design the workflow in the visual editor before executing."
                    )

                # Get checkpointer for durable execution
                checkpointer = await self._get_checkpointer()

                # Compile workflow with durable checkpointing enabled.
                compiler = WorkflowCompiler(reactflow_def)

                # Validate before compiling
                validation_errors = compiler.validate()
                if validation_errors:
                    raise CompilationError(
                        f"Workflow '{workflow.name}' failed validation: {'; '.join(validation_errors)}"
                    )

                graph = compiler.compile(checkpointer=checkpointer)
                
                # Generate thread ID for this execution
                thread_id = f"workflow-{workflow.id}-execution-{execution.id}"
                
                # Prepare configuration
                config = {
                    "configurable": {
                        "thread_id": thread_id
                    },
                    "recursion_limit": config_overrides.get("recursion_limit", 100) if config_overrides else 100
                }
                
                # Prepare initial state
                initial_state = create_initial_state(
                    workflow_id=workflow.id,
                    execution_id=execution.id,
                    ecosystem_id=effective_ecosystem_id,
                    input_state=input_state
                )
                
                # Convert to dict for LangGraph (it expects dict, not Pydantic model)
                initial_state_dict = initial_state.model_dump()

                # Compatibility shim: ensure ecosystem/workflow identifiers also exist in the inner dynamic state.
                # Several nodes historically read from state.state[...] instead of the top-level WorkflowState fields.
                try:
                    if isinstance(initial_state_dict.get("state"), dict):
                        initial_state_dict["state"].setdefault("ecosystem_id", effective_ecosystem_id)
                        initial_state_dict["state"].setdefault("workflow_id", workflow.id)
                        initial_state_dict["state"].setdefault("execution_id", execution.id)
                        if getattr(workflow, "slug", None):
                            initial_state_dict["state"].setdefault(
                                "workflow_slug", workflow.slug
                            )
                except Exception:
                    pass
                
                # Add trigger metadata to state
                initial_state_dict["state"]["trigger_type"] = trigger_type
                if triggered_by_user_id:
                    initial_state_dict["state"]["triggered_by_user_id"] = triggered_by_user_id
                
                # Create conversation if workflow has conversation integration
                if workflow.conversation_integration:
                    conversation_id = await self._create_workflow_conversation(
                        workflow=workflow,
                        input_state=input_state,
                        triggered_by_user_id=triggered_by_user_id
                    )
                    initial_state_dict["state"]["conversation_id"] = conversation_id
                    logger.info(f"Created conversation {conversation_id} for workflow execution {execution.id}")
                
                # Execute with streaming
                execution_order = 0
                nodes_executed = 0
                paused_execution = False
                pause_reason: Optional[str] = None
                stop_reason: Optional[str] = None

                # Budget tracking state (accumulated across nodes)
                accumulated_budget_state: Dict[str, Any] = {
                    "tokens_used": 0,
                    "estimated_cost_usd": 0.0,
                    "llm_calls_count": 0,
                    "tool_calls_count": 0,
                }

                async for event in graph.astream(
                    initial_state_dict,
                    config=config,
                    stream_mode="updates"
                ):
                    elapsed_seconds = int((datetime.now(timezone.utc) - execution_start).total_seconds())
                    if elapsed_seconds > max_execution_seconds:
                        timeout_message = (
                            f"Workflow execution timeout after {elapsed_seconds}s "
                            f"(limit {max_execution_seconds}s)"
                        )
                        logger.error(
                            "Workflow execution %s timed out: %s",
                            execution.id,
                            timeout_message,
                        )
                        execution_end = datetime.now(timezone.utc)
                        execution.status = "failed"
                        execution.error_message = timeout_message
                        execution.completed_at = execution_end
                        execution.duration_ms = int((execution_end - execution_start).total_seconds() * 1000)
                        execution.nodes_executed = nodes_executed
                        await self.db.commit()

                        try:
                            await emit_workflow_event(
                                MonitoringEventType.WORKFLOW_FAILED,
                                workflow_id=workflow.id,
                                execution_id=execution.id,
                                ecosystem_id=workflow.ecosystem_id,
                                workflow_name=workflow.name,
                                error=timeout_message,
                                error_category=ErrorCategory.TIMEOUT.value,
                            )
                        except Exception as emit_error:
                            logger.warning("Failed to emit workflow timeout event: %s", emit_error)

                        terminal_scoped_event_emitted = await self._emit_scoped_workflow_execution_event(
                            workflow=workflow,
                            execution=execution,
                            event_type="workflow_execution_failed",
                            title=f"Workflow failed: {workflow.name}",
                            summary=timeout_message,
                            trigger_type=trigger_type,
                            triggered_by_user_id=triggered_by_user_id,
                            status="failed",
                            nodes_executed=nodes_executed,
                            duration_ms=execution.duration_ms,
                            warning_context="workflow execution timeout timeline event",
                        )

                        yield {
                            "execution_id": execution.id,
                            "status": "failed",
                            "error": timeout_message,
                            "error_type": "timeout",
                            "error_category": ErrorCategory.TIMEOUT.value,
                            "error_severity": ErrorSeverity.ERROR.value,
                            "retryable": True,
                            "completed": True,
                        }
                        return

                    execution_order += 1
                    
                    # Extract node information from event
                    # Event format: {node_id: {state_updates}}
                    for node_id, state_updates in event.items():
                        nodes_executed += 1
                        node_start = datetime.now(timezone.utc)
                        
                        # Get current node status
                        current_node = state_updates.get("current_node", node_id)
                        errors = state_updates.get("errors", [])
                        should_stop = state_updates.get("should_stop", False)
                        pause_execution = state_updates.get("pause_execution", False)
                        pause_reason = state_updates.get("pause_reason") or pause_reason
                        stop_reason = state_updates.get("stop_reason") or stop_reason
                        
                        # Emit node started event
                        try:
                            await emit_workflow_event(
                            MonitoringEventType.WORKFLOW_NODE_STARTED,
                            workflow_id=workflow.id,
                            execution_id=execution.id,
                            ecosystem_id=workflow.ecosystem_id,
                            node_id=node_id,
                            node_type=self._get_node_type(compiler, node_id),
                            node_label=self._get_node_label(compiler, node_id)
                        )
                        except Exception as e:
                            logger.warning(f"Failed to emit workflow_node_started event: {e}")
                        
                        # Create node execution record
                        # Convert WorkflowState to dict if needed for JSON serialization
                        input_state_dict = initial_state_dict if isinstance(initial_state_dict, dict) else initial_state_dict
                        
                        node_execution = WorkflowNodeExecution(
                            execution_id=execution.id,
                            node_id=node_id,
                            node_type=self._get_node_type(compiler, node_id),
                            node_label=self._get_node_label(compiler, node_id),
                            status="running",
                            input_state=input_state_dict,
                            started_at=node_start,
                            execution_order=execution_order
                        )
                        self.db.add(node_execution)
                        await self.db.flush()
                        
                        # Update node execution with results
                        node_end = datetime.now(timezone.utc)
                        node_execution.completed_at = node_end
                        node_execution.duration_ms = int((node_end - node_start).total_seconds() * 1000)
                        node_execution.output_state = state_updates
                        
                        if errors:
                            node_execution.status = "failed"
                            node_execution.error_message = errors[0].get("error", "Unknown error")
                            nodes_failed += 1
                            if first_error_message is None:
                                first_error_message = node_execution.error_message
                        else:
                            node_execution.status = "completed"
                        
                        await self.db.commit()
                        
                        # Emit node completed/failed event
                        try:
                            event_type = (
                                MonitoringEventType.WORKFLOW_NODE_COMPLETED 
                                if node_execution.status == "completed" 
                                else MonitoringEventType.WORKFLOW_NODE_FAILED
                            )
                            await emit_workflow_event(
                                event_type,
                                workflow_id=workflow.id,
                                execution_id=execution.id,
                                ecosystem_id=workflow.ecosystem_id,
                                node_id=node_id,
                                node_type=self._get_node_type(compiler, node_id),
                                node_label=self._get_node_label(compiler, node_id),
                                duration_ms=node_execution.duration_ms,
                                error=node_execution.error_message if errors else None
                            )
                        except Exception as e:
                            logger.warning(f"Failed to emit workflow_node_completed/failed event: {e}")
                        
                        # Record node metrics
                        collector = get_metrics_collector()
                        collector.record_node_execution(
                            workflow_id=workflow.id,
                            workflow_name=workflow.name,
                            node_id=node_id,
                            node_type=self._get_node_type(compiler, node_id),
                            duration_ms=node_execution.duration_ms,
                            success=(node_execution.status == "completed")
                        )
                        
                        # Yield progress
                        yield {
                            "execution_id": execution.id,
                            "status": "running",
                            "node_id": node_id,
                            "node_status": node_execution.status,
                            "execution_order": execution_order,
                            "event": state_updates,
                            "completed": False
                        }

                        # Fail fast: if a node reports errors, stop execution and mark the workflow failed.
                        # This prevents cascading template/interpolation failures that hide the root cause.
                        if errors:
                            logger.error(
                                "Workflow execution %s failed at node %s (%s): %s",
                                execution.id,
                                node_id,
                                node_execution.node_type,
                                node_execution.error_message,
                            )

                            execution_end = datetime.now(timezone.utc)
                            execution.status = "failed"
                            execution.error_message = node_execution.error_message
                            execution.completed_at = execution_end
                            execution.duration_ms = int((execution_end - execution_start).total_seconds() * 1000)
                            execution.nodes_executed = nodes_executed
                            execution.current_node = current_node
                            await self.db.commit()

                            # Emit workflow failed event (best-effort)
                            try:
                                await emit_workflow_event(
                                    MonitoringEventType.WORKFLOW_FAILED,
                                    workflow_id=workflow.id,
                                    execution_id=execution.id,
                                    ecosystem_id=workflow.ecosystem_id,
                                    workflow_name=workflow.name,
                                    error=node_execution.error_message,
                                    error_category=ErrorCategory.RUNTIME.value,
                                )
                            except Exception as emit_error:
                                logger.warning("Failed to emit workflow_failed event: %s", emit_error)

                            # Record metrics (best-effort)
                            try:
                                record_execution_metrics(
                                    execution_id=execution.id,
                                    workflow_id=workflow.id,
                                    workflow_name=workflow.name,
                                    status="failed",
                                    duration_ms=execution.duration_ms,
                                    nodes_executed=nodes_executed,
                                    nodes_failed=nodes_failed,
                                    started_at=execution_start,
                                    completed_at=execution_end,
                                    trigger_type=trigger_type,
                                    error_category=ErrorCategory.RUNTIME.value,
                                )
                            except Exception as metrics_error:
                                logger.debug("Failed to record workflow metrics: %s", metrics_error)

                            terminal_scoped_event_emitted = await self._emit_scoped_workflow_execution_event(
                                workflow=workflow,
                                execution=execution,
                                event_type="workflow_execution_failed",
                                title=f"Workflow failed: {workflow.name}",
                                summary=node_execution.error_message,
                                trigger_type=trigger_type,
                                triggered_by_user_id=triggered_by_user_id,
                                status="failed",
                                nodes_executed=nodes_executed,
                                duration_ms=execution.duration_ms,
                                warning_context="workflow execution node failure timeline event",
                            )

                            yield {
                                "execution_id": execution.id,
                                "status": "failed",
                                "error": node_execution.error_message,
                                "error_type": "node_execution_error",
                                "error_category": ErrorCategory.RUNTIME.value,
                                "error_severity": ErrorSeverity.ERROR.value,
                                "retryable": False,
                                "completed": True,
                            }
                            return
                        
                        # Check if we should stop
                        if should_stop:
                            if pause_execution:
                                paused_execution = True
                                logger.info(
                                    "Workflow execution %s paused by node %s: %s",
                                    execution.id,
                                    node_id,
                                    pause_reason or "Awaiting external action",
                                )
                            else:
                                logger.warning(
                                    "Workflow execution %s stopped by node %s",
                                    execution.id,
                                    node_id,
                                )
                            break

                        # Check budget limits
                        budget_ok, budget_warning, budget_action = self._check_budget_limit(
                            workflow, state_updates, accumulated_budget_state
                        )
                        if budget_warning:
                            # Log warning and add to accumulated state
                            accumulated_budget_state.setdefault("budget_warnings", []).append(budget_warning)

                        if not budget_ok:
                            # Budget exceeded with halt action - stop workflow
                            logger.error(
                                "Workflow execution %s halted due to budget: %s",
                                execution.id,
                                budget_warning,
                            )
                            execution_end = datetime.now(timezone.utc)
                            execution.status = "failed"
                            execution.error_message = f"Budget exceeded: {budget_warning}"
                            execution.completed_at = execution_end
                            execution.duration_ms = int((execution_end - execution_start).total_seconds() * 1000)
                            execution.nodes_executed = nodes_executed
                            await self.db.commit()

                            terminal_scoped_event_emitted = await self._emit_scoped_workflow_execution_event(
                                workflow=workflow,
                                execution=execution,
                                event_type="workflow_execution_failed",
                                title=f"Workflow failed: {workflow.name}",
                                summary=execution.error_message,
                                trigger_type=trigger_type,
                                triggered_by_user_id=triggered_by_user_id,
                                status="failed",
                                nodes_executed=nodes_executed,
                                duration_ms=execution.duration_ms,
                                warning_context="workflow execution budget failure timeline event",
                                extra_metadata={"budget_state": accumulated_budget_state},
                            )

                            yield {
                                "execution_id": execution.id,
                                "status": "failed",
                                "error": f"Budget exceeded: {budget_warning}",
                                "error_type": "budget_exceeded",
                                "error_category": ErrorCategory.RESOURCE.value if hasattr(ErrorCategory, 'RESOURCE') else ErrorCategory.RUNTIME.value,
                                "budget_state": accumulated_budget_state,
                                "completed": True,
                            }
                            return

                    # Update execution record
                    execution.current_node = current_node
                    execution.nodes_executed = nodes_executed
                    await self.db.commit()
                
                # Finalize execution
                execution_end = datetime.now(timezone.utc)
                # If any node failed (but execution didn't return early), mark as failed.
                if nodes_failed > 0:
                    execution.status = "failed"
                    execution.error_message = first_error_message or "Workflow failed"
                elif paused_execution:
                    execution.status = "paused"
                    execution.error_message = pause_reason or "Workflow paused"
                elif stop_reason:
                    execution.status = "cancelled"
                    execution.error_message = stop_reason
                else:
                    execution.status = "completed"
                execution.completed_at = execution_end
                execution.duration_ms = int((execution_end - execution_start).total_seconds() * 1000)

                # Get final state from checkpointer. The raw ``channel_values``
                # can include unbounded message-history arrays from
                # multi-agent loops (see modules/workflows/state_size.py);
                # prune at the persistence boundary so output_state stays
                # bounded even if some node forgets to cap.
                final_checkpoint = await checkpointer.aget(config)
                if final_checkpoint:
                    raw_state = final_checkpoint.get("channel_values", {})
                    pruned_state, prune_metrics = prune_workflow_state_for_persistence(raw_state)
                    if prune_metrics.get("messages_dropped"):
                        logger.info(
                            "Workflow execution %s output_state pruned at persistence boundary: "
                            "%s → %s messages, ~%s → ~%s bytes",
                            execution.id,
                            prune_metrics.get("original_message_count"),
                            prune_metrics.get("message_count"),
                            prune_metrics.get("estimated_bytes_before"),
                            prune_metrics.get("estimated_bytes_after"),
                        )
                    execution.output_state = pruned_state
                    execution.checkpoint_data = final_checkpoint

                await self.db.commit()

                # Circuit breaker tracking. Treat paused/cancelled as neutral
                # (neither success nor failure) — only completed counts as
                # success, and only status=failed counts as failure, because
                # pause/cancel are operator/agent decisions, not provider or
                # code failures that should trip a breaker.
                if execution.status in ("completed", "failed"):
                    await self._notify_circuit_breaker(
                        workflow_id=workflow.id,
                        success=(execution.status == "completed"),
                    )
                    breaker_notified = True

                # Aggregate costs from conversations created during this workflow execution
                try:
                    from modules.services.llm_cost_service import aggregate_workflow_execution_costs_async
                    cost_result = await aggregate_workflow_execution_costs_async(self.db, execution.id)
                    if cost_result.get("success"):
                        logger.info(
                            "Workflow execution %s cost aggregation: %s input, %s output, $%s",
                            execution.id,
                            cost_result.get("total_input_tokens", 0),
                            cost_result.get("total_output_tokens", 0),
                            cost_result.get("total_cost_usd") or "unknown",
                        )
                except Exception as cost_err:
                    logger.warning("Failed to aggregate workflow costs for execution %s: %s", execution.id, cost_err)

                if execution.status == "completed":
                    logger.info(
                        "Workflow execution %s completed successfully in %sms",
                        execution.id,
                        execution.duration_ms,
                    )
                elif execution.status == "paused":
                    logger.info(
                        "Workflow execution %s paused in %sms: %s",
                        execution.id,
                        execution.duration_ms,
                        execution.error_message,
                    )
                else:
                    logger.error(
                        "Workflow execution %s failed in %sms: %s",
                        execution.id,
                        execution.duration_ms,
                        execution.error_message,
                    )

                # Emit workflow completed/failed event
                try:
                    await emit_workflow_event(
                        MonitoringEventType.WORKFLOW_COMPLETED
                        if execution.status == "completed"
                        else MonitoringEventType.WORKFLOW_PAUSED
                        if execution.status == "paused"
                        else MonitoringEventType.WORKFLOW_CANCELLED
                        if execution.status == "cancelled"
                        else MonitoringEventType.WORKFLOW_FAILED,
                        workflow_id=workflow.id,
                        execution_id=execution.id,
                        ecosystem_id=workflow.ecosystem_id,
                        workflow_name=workflow.name,
                        duration_ms=execution.duration_ms,
                        nodes_executed=nodes_executed,
                        total_input_tokens=getattr(execution, "total_input_tokens", 0) or 0,
                        total_output_tokens=getattr(execution, "total_output_tokens", 0) or 0,
                        error=execution.error_message if execution.status != "completed" else None,
                        error_category=ErrorCategory.RUNTIME.value if execution.status != "completed" else None,
                    )
                except Exception as e:
                    logger.warning("Failed to emit workflow completed/failed event: %s", e)
                completion_event_type = (
                    "workflow_completed"
                    if execution.status == "completed"
                    else "workflow_execution_paused"
                    if execution.status == "paused"
                    else "workflow_execution_cancelled"
                    if execution.status == "cancelled"
                    else "workflow_execution_failed"
                )
                terminal_scoped_event_emitted = await self._emit_scoped_workflow_execution_event(
                    workflow=workflow,
                    execution=execution,
                    event_type=completion_event_type,
                    title=f"Workflow {execution.status}: {workflow.name}",
                    summary=execution.error_message or f"Executed {nodes_executed} nodes",
                    trigger_type=trigger_type,
                    triggered_by_user_id=triggered_by_user_id,
                    status=execution.status,
                    nodes_executed=nodes_executed,
                    duration_ms=execution.duration_ms,
                    warning_context="workflow execution completion timeline event",
                )
                
                # Record metrics
                record_execution_metrics(
                    execution_id=execution.id,
                    workflow_id=workflow.id,
                    workflow_name=workflow.name,
                    status=execution.status,
                    duration_ms=execution.duration_ms,
                    nodes_executed=nodes_executed,
                    nodes_failed=nodes_failed,
                    started_at=execution_start,
                    completed_at=execution_end,
                    trigger_type=trigger_type,
                    error_category=ErrorCategory.RUNTIME.value if execution.status != "completed" else None,
                )
                
                # Yield completion
                if execution.status == "completed":
                    yield {
                        "execution_id": execution.id,
                        "status": "completed",
                        "nodes_executed": nodes_executed,
                        "duration_ms": execution.duration_ms,
                        "output_state": execution.output_state,
                        "completed": True,
                    }
                elif execution.status == "paused":
                    yield {
                        "execution_id": execution.id,
                        "status": "paused",
                        "nodes_executed": nodes_executed,
                        "duration_ms": execution.duration_ms,
                        "pause_reason": execution.error_message,
                        "output_state": execution.output_state,
                        "completed": True,
                    }
                elif execution.status == "cancelled":
                    yield {
                        "execution_id": execution.id,
                        "status": "cancelled",
                        "nodes_executed": nodes_executed,
                        "duration_ms": execution.duration_ms,
                        "error": execution.error_message or "Workflow cancelled",
                        "completed": True,
                    }
                else:
                    yield {
                        "execution_id": execution.id,
                        "status": "failed",
                        "nodes_executed": nodes_executed,
                        "nodes_failed": nodes_failed,
                        "duration_ms": execution.duration_ms,
                        "error": execution.error_message or "Workflow failed",
                        "error_category": ErrorCategory.RUNTIME.value,
                        "completed": True,
                    }
        
        except CompilationError as e:
            # Compilation failed - use enhanced error handler
            error_handler = get_error_handler()
            workflow_error = error_handler.handle_error(
                error=e,
                execution_id=execution.id,
                workflow_id=workflow.id,
                context={"phase": "compilation"}
            )
            
            execution.status = "failed"
            execution.error_message = workflow_error.get_user_message()
            execution.completed_at = datetime.now(timezone.utc)
            execution.duration_ms = int((datetime.now(timezone.utc) - execution_start).total_seconds() * 1000)
            await self.db.commit()

            # Log full error details for debugging (error_details column doesn't exist)
            logger.error(
                "Workflow compilation failed: execution_id=%s, workflow_id=%s, error=%s, category=%s, traceback=%s",
                execution.id,
                workflow.id,
                str(e),
                workflow_error.category.value,
                workflow_error.stack_trace or "N/A"
            )

            # Emit workflow failed event
            try:
                await emit_workflow_event(
                    MonitoringEventType.WORKFLOW_FAILED,
                    workflow_id=workflow.id,
                    execution_id=execution.id,
                    ecosystem_id=workflow.ecosystem_id,
                    workflow_name=workflow.name,
                    error=workflow_error.get_user_message(),
                    error_category=workflow_error.category.value
                )
            except Exception as emit_error:
                logger.warning(f"Failed to emit workflow_failed event: {emit_error}")

            terminal_scoped_event_emitted = await self._emit_scoped_workflow_execution_event(
                workflow=workflow,
                execution=execution,
                event_type="workflow_execution_failed",
                title=f"Workflow failed: {workflow.name}",
                summary=workflow_error.get_user_message(),
                trigger_type=trigger_type,
                triggered_by_user_id=triggered_by_user_id,
                status="failed",
                nodes_executed=0,
                duration_ms=execution.duration_ms,
                warning_context="workflow compilation failure timeline event",
            )

            # Record metrics
            record_execution_metrics(
                execution_id=execution.id,
                workflow_id=workflow.id,
                workflow_name=workflow.name,
                status="failed",
                duration_ms=execution.duration_ms,
                nodes_executed=0,
                nodes_failed=0,
                started_at=execution_start,
                completed_at=execution.completed_at,
                trigger_type=trigger_type,
                error_category=workflow_error.category.value
            )

            yield {
                "execution_id": execution.id,
                "status": "failed",
                "error": workflow_error.get_user_message(),
                "error_type": "compilation_error",
                "error_category": workflow_error.category.value,
                "error_severity": workflow_error.severity.value,
                "recommendations": workflow_error.recommendations,
                "retryable": workflow_error.should_retry(),
                "completed": True
            }

        except WorkflowAlreadyTerminalError:
            # Benign race (execution already terminal via another path); the queue
            # processor handles it gracefully and it was already noted at INFO at the
            # record-creation site. Re-raise without a duplicate ERROR log.
            raise
        except Exception as e:
            if execution is None:
                logger.error(
                    "Workflow execution failed before an execution record was created: workflow_id=%s error=%s",
                    workflow.id,
                    e,
                )
                raise

            # Execution failed - use enhanced error handler
            error_handler = get_error_handler()
            workflow_error = error_handler.handle_error(
                error=e,
                execution_id=execution.id,
                workflow_id=workflow.id,
                state_snapshot=initial_state_dict if 'initial_state_dict' in locals() else {},
                context={"phase": "execution"}
            )

            execution.status = "failed"
            execution.error_message = workflow_error.get_user_message()
            execution.completed_at = datetime.now(timezone.utc)
            execution.duration_ms = int((datetime.now(timezone.utc) - execution_start).total_seconds() * 1000)
            await self.db.commit()

            # Log full error details for debugging
            logger.error(
                "Workflow execution failed: execution_id=%s, workflow_id=%s, error=%s, category=%s, traceback=%s",
                execution.id,
                workflow.id,
                str(e),
                workflow_error.category.value,
                workflow_error.stack_trace or "N/A"
            )
            
            # Emit workflow failed event
            try:
                await emit_workflow_event(
                    MonitoringEventType.WORKFLOW_FAILED,
                    workflow_id=workflow.id,
                    execution_id=execution.id,
                    ecosystem_id=workflow.ecosystem_id,
                    workflow_name=workflow.name,
                    error=workflow_error.get_user_message(),
                    error_category=workflow_error.category.value
                )
            except Exception as emit_error:
                logger.warning(f"Failed to emit workflow_failed event: {emit_error}")

            terminal_scoped_event_emitted = await self._emit_scoped_workflow_execution_event(
                workflow=workflow,
                execution=execution,
                event_type="workflow_execution_failed",
                title=f"Workflow failed: {workflow.name}",
                summary=workflow_error.get_user_message(),
                trigger_type=trigger_type,
                triggered_by_user_id=triggered_by_user_id,
                status="failed",
                nodes_executed=nodes_executed if 'nodes_executed' in locals() else 0,
                duration_ms=execution.duration_ms,
                warning_context="workflow execution exception timeline event",
            )
            
            # Record metrics
            nodes_failed = nodes_executed if 'nodes_executed' in locals() else 0
            record_execution_metrics(
                execution_id=execution.id,
                workflow_id=workflow.id,
                workflow_name=workflow.name,
                status="failed",
                duration_ms=execution.duration_ms,
                nodes_executed=nodes_executed if 'nodes_executed' in locals() else 0,
                nodes_failed=nodes_failed,
                started_at=execution_start,
                completed_at=execution.completed_at,
                trigger_type=trigger_type,
                error_category=workflow_error.category.value
            )
            
            yield {
                "execution_id": execution.id,
                "status": "failed",
                "error": workflow_error.get_user_message(),
                "error_type": type(e).__name__,
                "error_category": workflow_error.category.value,
                "error_severity": workflow_error.severity.value,
                "recommendations": workflow_error.recommendations,
                "retryable": workflow_error.should_retry(),
                "retry_strategy": error_handler.get_retry_strategy(workflow_error),
                "completed": True
            }
        
        finally:
            # Circuit breaker backstop: cover every early-exit path (timeout,
            # node failure, compilation error, execution error, budget trip,
            # seeding gate, unexpected exception) that bypasses the inline
            # notify call in the main finalize block. Without this, a
            # workflow can fail-fast dozens of times and the breaker counter
            # stays at 0 — making the "circuit breakers enabled" claim a lie
            # for every fast-failure mode. Safe to call even if the inline
            # path already fired: `breaker_notified` gates it so we never
            # double-count. Only trips for terminal states we treat as
            # success/failure; paused/cancelled stay neutral per the inline
            # path's semantics.
            if (
                not breaker_notified
                and execution is not None
                and workflow is not None
                and self.db is not None
                and getattr(execution, "status", None) in {"completed", "failed"}
            ):
                try:
                    await self._notify_circuit_breaker(
                        workflow_id=workflow.id,
                        success=(execution.status == "completed"),
                    )
                    breaker_notified = True
                    logger.debug(
                        "[CB-BACKSTOP] fired notify from finally for workflow_id=%s status=%s",
                        workflow.id,
                        execution.status,
                    )
                except Exception as cb_err:
                    logger.warning(
                        "[CB-BACKSTOP] Finally-block breaker notify failed (non-fatal): %s",
                        cb_err,
                    )

            if (
                execution is not None
                and workflow is not None
                and self.db is not None
                and getattr(execution, "status", None) in {"completed", "failed", "paused", "cancelled"}
                and not terminal_scoped_event_emitted
            ):
                completion_event_type = (
                    "workflow_completed"
                    if execution.status == "completed"
                    else "workflow_execution_paused"
                    if execution.status == "paused"
                    else "workflow_execution_cancelled"
                    if execution.status == "cancelled"
                    else "workflow_execution_failed"
                )
                terminal_scoped_event_emitted = await self._emit_scoped_workflow_execution_event(
                    workflow=workflow,
                    execution=execution,
                    event_type=completion_event_type,
                    title=f"Workflow {execution.status}: {workflow.name}",
                    summary=getattr(execution, "error_message", None) or "Workflow completed",
                    trigger_type=locals().get("trigger_type", "manual"),
                    triggered_by_user_id=locals().get("triggered_by_user_id"),
                    status=str(execution.status),
                    nodes_executed=getattr(execution, "nodes_executed", None),
                    duration_ms=getattr(execution, "duration_ms", None),
                    warning_context="workflow execution finally reconciliation event",
                )

            # Clean up logging context
            if hasattr(self, '_logging_context') and self._logging_context is not None:
                try:
                    self._logging_context.__exit__(None, None, None)
                except Exception:
                    pass
                self._logging_context = None

            # Clean up checkpointer connection if we created one
            if self._checkpointer_pool is not None:
                try:
                    await self._checkpointer_pool.close()
                    logger.debug("[SESSION] Closed checkpointer pool")
                except Exception as e:
                    logger.debug("[SESSION] Error closing checkpointer pool: %s", e)
                finally:
                    self._checkpointer = None
                    self._checkpointer_pool = None
            if self._checkpointer_cm is not None:
                try:
                    await self._checkpointer_cm.__aexit__(None, None, None)
                    logger.debug("[SESSION] Closed checkpointer context")
                except Exception as e:
                    logger.debug("[SESSION] Error closing checkpointer context: %s", e)
                finally:
                    self._checkpointer = None
                    self._checkpointer_cm = None

            # Clean up session if we own it
            if self._owns_session and self.db is not None:
                logger.info(f"[SESSION] Closing owned async session for workflow execution")
                await self.db.close()
                self.db = None

    async def execute_workflow_with_retry(
        self,
        workflow: LangGraphWorkflow,
        input_state: Dict[str, Any],
        trigger_type: str = "manual",
        triggered_by_user_id: Optional[int] = None,
        config_overrides: Optional[Dict[str, Any]] = None,
        max_retries: Optional[int] = None,
        parent_execution_id: Optional[int] = None,
        spawn_index: Optional[int] = None,
        is_subworkflow: bool = False,
        existing_execution_id: Optional[int] = None,
    ) -> AsyncIterator[Dict[str, Any]]:
        """
        Execute workflow with automatic retry logic for transient failures.

        Uses the workflow's max_retries setting or the provided override.
        Implements exponential backoff with jitter between retries.

        Args:
            workflow: LangGraphWorkflow model instance
            input_state: Initial state data for the workflow
            trigger_type: Type of trigger (manual, scheduled, webhook, event)
            triggered_by_user_id: User who triggered execution (optional)
            config_overrides: Optional config overrides (timeout, etc.)
            max_retries: Override for max retry attempts (defaults to workflow.max_retries)

        Yields:
            Dict with execution progress updates (same as execute_workflow)
        """
        # Determine max retries
        retry_limit = max_retries if max_retries is not None else (workflow.max_retries or 0)
        attempt = 0
        last_error = None
        last_result = None

        while attempt <= retry_limit:
            attempt += 1
            should_retry = False

            try:
                # Execute workflow and collect results
                async for result in self.execute_workflow(
                    workflow=workflow,
                    input_state=input_state,
                    trigger_type=trigger_type,
                    triggered_by_user_id=triggered_by_user_id,
                    config_overrides=config_overrides,
                    parent_execution_id=parent_execution_id,
                    spawn_index=spawn_index,
                    is_subworkflow=is_subworkflow,
                    existing_execution_id=existing_execution_id if attempt == 1 else None,
                ):
                    last_result = result

                    # Check if this is a final result
                    if result.get("completed"):
                        # Check if it's a retryable failure
                        if result.get("status") == "failed" and result.get("retryable"):
                            should_retry = attempt < retry_limit + 1
                            last_error = result.get("error")

                            if should_retry:
                                # Don't yield the failed result yet, we'll retry
                                logger.info(
                                    f"Workflow execution failed (attempt {attempt}/{retry_limit + 1}), "
                                    f"will retry: {last_error}"
                                )
                                break  # Exit the async for loop to retry
                            else:
                                # Max retries reached, yield the final failure
                                result["retry_attempts"] = attempt
                                result["max_retries_reached"] = True
                                yield result
                                return
                        else:
                            # Success or non-retryable failure
                            result["retry_attempts"] = attempt
                            yield result
                            return
                    else:
                        # Intermediate result, yield it
                        yield result

                if should_retry:
                    # Calculate backoff with jitter
                    retry_strategy = last_result.get("retry_strategy", {})
                    base_delay = retry_strategy.get("initial_delay_seconds", 1.0)
                    max_delay = retry_strategy.get("max_delay_seconds", 60.0)
                    backoff_multiplier = retry_strategy.get("backoff_multiplier", 2.0)

                    # Exponential backoff
                    delay = min(base_delay * (backoff_multiplier ** (attempt - 1)), max_delay)

                    # Add jitter (±20%)
                    import random
                    jitter = delay * 0.2 * (random.random() * 2 - 1)
                    delay = max(0.1, delay + jitter)

                    logger.info(f"Retrying workflow in {delay:.2f}s (attempt {attempt + 1}/{retry_limit + 1})")

                    # Yield retry notification
                    yield {
                        "status": "retrying",
                        "attempt": attempt,
                        "max_retries": retry_limit + 1,
                        "retry_delay_seconds": delay,
                        "error": last_error
                    }

                    await asyncio.sleep(delay)
                    continue
                else:
                    # No retry needed, we're done
                    return

            except InputValidationError:
                # Input validation errors are not retryable
                raise
            except Exception as e:
                # Unexpected exception during iteration
                logger.error(f"Unexpected error during workflow execution (attempt {attempt}): {e}")
                if attempt > retry_limit:
                    raise
                # Retry with backoff
                delay = min(1.0 * (2.0 ** (attempt - 1)), 60.0)
                await asyncio.sleep(delay)
                continue

    async def resume_execution(
        self,
        execution: WorkflowExecution,
        checkpoint_id: Optional[str] = None
    ) -> AsyncIterator[Dict[str, Any]]:
        """
        Resume a paused or failed execution from a checkpoint.
        
        Args:
            execution: WorkflowExecution to resume
            checkpoint_id: Optional specific checkpoint to resume from
            
        Yields:
            Dict with execution progress updates
        """
        if self._owns_session and self.db is None:
            self.db = self._session_factory()

        execution_id = execution.id if hasattr(execution, "id") else int(execution)
        execution = await self.db.get(WorkflowExecution, execution_id)
        if not execution:
            raise ExecutionError(f"Workflow execution {execution_id} not found")

        logger.info(f"Resuming workflow execution {execution.id}")
        
        # Get workflow
        workflow = await self.db.get(LangGraphWorkflow, execution.workflow_id)
        if not workflow:
            raise ExecutionError(f"Workflow {execution.workflow_id} not found")
        
        # Compile workflow
        compiler = WorkflowCompiler(workflow.reactflow_definition)
        # Get checkpointer
        checkpointer = await self._get_checkpointer()
        graph = compiler.compile(checkpointer=checkpointer)
        
        # Prepare config with checkpoint
        thread_id = f"workflow-{workflow.id}-execution-{execution.id}"
        config = {
            "configurable": {
                "thread_id": thread_id
            }
        }
        
        if checkpoint_id:
            config["configurable"]["checkpoint_id"] = checkpoint_id
        
        # Update execution status
        execution.status = "running"
        execution.retry_count += 1
        execution.completed_at = None
        execution.error_message = None
        await self.db.commit()

        paused_execution = False
        pause_reason: Optional[str] = None
        stop_reason: Optional[str] = None
        first_error: Optional[str] = None
        nodes_executed = execution.nodes_executed or 0

        # Resume execution (pass None as input to continue from checkpoint)
        async for event in graph.astream(None, config=config, stream_mode="updates"):
            for node_id, state_updates in event.items():
                nodes_executed += 1
                errors = state_updates.get("errors", [])
                should_stop = state_updates.get("should_stop", False)
                pause_execution = state_updates.get("pause_execution", False)
                pause_reason = state_updates.get("pause_reason") or pause_reason
                stop_reason = state_updates.get("stop_reason") or stop_reason
                current_node = state_updates.get("current_node", node_id)

                execution.current_node = current_node
                execution.nodes_executed = nodes_executed

                if errors and first_error is None:
                    first_error = errors[0].get("error", "Unknown error")
                await self.db.commit()

                yield {
                    "execution_id": execution.id,
                    "status": "running",
                    "node_id": node_id,
                    "event": state_updates,
                    "resumed": True,
                    "completed": False,
                }

                if errors:
                    break

                if should_stop:
                    if pause_execution:
                        paused_execution = True
                    break

            if first_error or paused_execution or stop_reason:
                break

        execution.completed_at = datetime.now(timezone.utc)
        if execution.started_at:
            execution.duration_ms = int((execution.completed_at - execution.started_at).total_seconds() * 1000)

        final_checkpoint = await checkpointer.aget(config)
        if final_checkpoint:
            # Mirror the prune from the primary finalize path so resumed
            # / retried executions don't bypass the bound.
            raw_state = final_checkpoint.get("channel_values", {})
            pruned_state, prune_metrics = prune_workflow_state_for_persistence(raw_state)
            if prune_metrics.get("messages_dropped"):
                logger.info(
                    "Workflow execution %s output_state pruned at persistence boundary (resume path): "
                    "%s → %s messages, ~%s → ~%s bytes",
                    execution.id,
                    prune_metrics.get("original_message_count"),
                    prune_metrics.get("message_count"),
                    prune_metrics.get("estimated_bytes_before"),
                    prune_metrics.get("estimated_bytes_after"),
                )
            execution.output_state = pruned_state
            execution.checkpoint_data = final_checkpoint

        if first_error:
            execution.status = "failed"
            execution.error_message = first_error
        elif paused_execution:
            execution.status = "paused"
            execution.error_message = pause_reason or "Workflow paused"
        elif stop_reason:
            execution.status = "cancelled"
            execution.error_message = stop_reason
        else:
            execution.status = "completed"
            execution.error_message = None

        await self.db.commit()

        # Circuit breaker tracking for resumed/retried executions. Same
        # semantics as the primary finalize path: only completed=success and
        # failed=failure update the breaker counter.
        if execution.status in ("completed", "failed"):
            await self._notify_circuit_breaker(
                workflow_id=workflow.id,
                success=(execution.status == "completed"),
            )

        try:
            resume_event_type = (
                "workflow_completed"
                if execution.status == "completed"
                else "workflow_execution_paused"
                if execution.status == "paused"
                else "workflow_execution_cancelled"
                if execution.status == "cancelled"
                else "workflow_execution_failed"
            )
            await emit_scoped_timeline_event(
                self.db,
                event_type=resume_event_type,
                ecosystem_id=int(workflow.ecosystem_id or ADMIN_ECOSYSTEM_ID),
                agent_id=None,
                title=f"Workflow {execution.status}: {workflow.name}",
                summary=execution.error_message or f"Executed {nodes_executed} nodes",
                source_type="workflow_execution",
                source_id=int(execution.id),
                target_scope_type="workflow",
                target_scope_id=int(workflow.id),
                metadata={
                    "workflow_id": int(workflow.id),
                    "workflow_slug": workflow.slug,
                    "workflow_execution_id": int(execution.id),
                    "nodes_executed": int(nodes_executed),
                    "duration_ms": execution.duration_ms,
                    "subscription_target_label": workflow.name,
                    "action_url": f"/workflows/{workflow.slug}" if workflow.slug else None,
                },
                status=execution.status,
                duration_ms=execution.duration_ms,
            )
        except Exception as e:
            logger.warning("Failed to emit resumed workflow timeline event: %s", e)

        final_payload: Dict[str, Any] = {
            "execution_id": execution.id,
            "status": execution.status,
            "resumed": True,
            "completed": True,
        }
        if execution.status == "paused":
            final_payload["pause_reason"] = execution.error_message
            final_payload["output_state"] = execution.output_state
        elif execution.status == "failed":
            final_payload["error"] = execution.error_message or "Workflow failed"
        elif execution.status == "cancelled":
            final_payload["error"] = execution.error_message or "Workflow cancelled"
        else:
            final_payload["output_state"] = execution.output_state

        yield final_payload
    
    def _get_node_type(self, compiler: WorkflowCompiler, node_id: str) -> str:
        """Get node type from compiler"""
        node_instance = compiler.get_node_instance(node_id)
        return node_instance.node_type if node_instance else "unknown"
    
    def _get_node_label(self, compiler: WorkflowCompiler, node_id: str) -> str:
        """Get node label from compiler"""
        node_instance = compiler.get_node_instance(node_id)
        return node_instance.label if node_instance else node_id

    def _check_budget_limit(
        self,
        workflow: LangGraphWorkflow,
        state_updates: Dict[str, Any],
        accumulated_state: Dict[str, Any]
    ) -> Tuple[bool, Optional[str], Optional[str]]:
        """
        Check if workflow has exceeded its cost budget.

        Args:
            workflow: The workflow being executed
            state_updates: State updates from the latest node
            accumulated_state: Running accumulated state with cost tracking

        Returns:
            Tuple of (should_continue, warning_message, action)
            - should_continue: False if execution should halt
            - warning_message: Budget warning if any
            - action: "halt", "warn_continue", or "degrade"
        """
        cost_controls = getattr(workflow, 'cost_controls', None) or {}
        if not cost_controls:
            return True, None, None

        # Extract cost metrics from state_updates
        # Nodes may report tokens_used, estimated_cost_usd, etc.
        new_tokens = state_updates.get("tokens_used", 0)
        new_cost = state_updates.get("estimated_cost_usd", 0.0)
        new_llm_calls = state_updates.get("llm_calls_count", 0)
        new_tool_calls = state_updates.get("tool_calls_count", 0)

        # If nested in state dict
        if isinstance(state_updates.get("state"), dict):
            inner_state = state_updates["state"]
            new_tokens += inner_state.get("tokens_used", 0)
            new_cost += inner_state.get("estimated_cost_usd", 0.0)
            new_llm_calls += inner_state.get("llm_calls_count", 0)
            new_tool_calls += inner_state.get("tool_calls_count", 0)

        # Accumulate totals
        total_tokens = accumulated_state.get("tokens_used", 0) + new_tokens
        total_cost = accumulated_state.get("estimated_cost_usd", 0.0) + new_cost
        total_llm_calls = accumulated_state.get("llm_calls_count", 0) + new_llm_calls
        total_tool_calls = accumulated_state.get("tool_calls_count", 0) + new_tool_calls

        # Update accumulated state for next check
        accumulated_state["tokens_used"] = total_tokens
        accumulated_state["estimated_cost_usd"] = total_cost
        accumulated_state["llm_calls_count"] = total_llm_calls
        accumulated_state["tool_calls_count"] = total_tool_calls

        # Check limits
        max_cost = cost_controls.get("max_cost_usd")
        max_tokens = cost_controls.get("max_tokens")
        max_llm_calls = cost_controls.get("max_llm_calls")
        max_tool_calls = cost_controls.get("max_tool_calls")
        on_exceeded = cost_controls.get("on_budget_exceeded", "halt")

        warning = None
        exceeded = False

        if max_cost and total_cost > max_cost:
            exceeded = True
            warning = f"Cost budget exceeded: ${total_cost:.4f} > ${max_cost:.4f}"
        elif max_tokens and total_tokens > max_tokens:
            exceeded = True
            warning = f"Token budget exceeded: {total_tokens:,} > {max_tokens:,}"
        elif max_llm_calls and total_llm_calls > max_llm_calls:
            exceeded = True
            warning = f"LLM call budget exceeded: {total_llm_calls} > {max_llm_calls}"
        elif max_tool_calls and total_tool_calls > max_tool_calls:
            exceeded = True
            warning = f"Tool call budget exceeded: {total_tool_calls} > {max_tool_calls}"

        if exceeded:
            logger.warning(f"Workflow budget exceeded: {warning}")
            if on_exceeded == "halt":
                return False, warning, "halt"
            elif on_exceeded == "warn_continue":
                return True, warning, "warn_continue"
            elif on_exceeded == "degrade":
                accumulated_state["_degrade_model"] = True
                return True, warning, "degrade"

        return True, None, None

    async def cancel_execution(self, execution_id: int) -> bool:
        """
        Cancel a pending, running, or paused execution.
        
        Args:
            execution_id: ID of execution to cancel
            
        Returns:
            True if cancelled successfully
        """
        # Ensure we have a session for this operation.
        if self._owns_session and self.db is None:
            self.db = self._session_factory()

        try:
            execution = await self.db.get(WorkflowExecution, execution_id)  # type: ignore[union-attr]
            if not execution:
                return False

            if execution.status not in {"pending", "running", "paused"}:
                return False

            execution.status = "cancelled"
            execution.completed_at = datetime.now(timezone.utc)
            await self.db.commit()  # type: ignore[union-attr]

            logger.info("Cancelled workflow execution %s", execution_id)
            return True
        finally:
            # Close owned session (best-effort)
            if self._owns_session and self.db is not None:
                try:
                    await self.db.close()
                except Exception:
                    pass
                self.db = None
    
    async def _create_workflow_conversation(
        self,
        workflow: LangGraphWorkflow,
        input_state: Dict[str, Any],
        triggered_by_user_id: Optional[int]
    ) -> int:
        """
        Create a conversation for multi-agent workflow execution.
        
        Args:
            workflow: LangGraphWorkflow with conversation_integration=True
            input_state: Initial state containing participant configuration
            triggered_by_user_id: User who triggered the workflow
        
        Returns:
            Conversation ID
        """
        from modules.models import Conversation, ConversationParticipant, Ecosystem
        
        # Extract participant configuration
        participant_config = workflow.participant_config or {}
        orchestration_mode = participant_config.get("orchestration_mode", "supervised")
        
        # Determine conversation type from workflow category
        conversation_type_map = {
            "supervised": "supervised-group",
            "network": "network-group",
            "broadcast": "network-group"
        }
        conversation_type = conversation_type_map.get(orchestration_mode, "supervised-group")
        
        # Extract participants from input state
        participant_agent_ids = input_state.get("participant_agent_ids", [])
        participant_user_ids = input_state.get("participant_user_ids", [])
        
        # Build participants list
        participants = []
        
        # Add agent participants
        for agent_id in participant_agent_ids:
            participants.append({
                "id": agent_id,
                "type": "agent",
                "role": "participant"
            })
        
        # Add user participants
        for user_id in participant_user_ids:
            participants.append({
                "id": user_id,
                "type": "user",
                "role": "participant"
            })
        
        # Add triggered user as participant if not already included
        if triggered_by_user_id and triggered_by_user_id not in participant_user_ids:
            participants.append({
                "id": triggered_by_user_id,
                "type": "user",
                "role": "participant"
            })
        
        # Get supervisor agent (orchestrator from admin ecosystem)
        supervisor_agent_id = None
        if participant_config.get("requires_orchestrator"):
            # Orchestrator agent should exist in admin ecosystem
            from modules.models import Agent
            orchestrator = await self.db.execute(
                f"SELECT id FROM agents WHERE slug = 'orchestrator' AND ecosystem_id = {ADMIN_ECOSYSTEM_ID} AND is_platform_agent = true LIMIT 1"
            )
            result = orchestrator.fetchone()
            if result:
                supervisor_agent_id = result[0]
        
        # Build conversation rules from workflow config
        conversation_rules = {
            "workflow_id": workflow.id,
            "workflow_slug": workflow.slug,
            "max_iterations": participant_config.get("max_iterations", 20),
            "orchestration_mode": orchestration_mode,
            "requires_judge": participant_config.get("requires_judge", False)
        }

        # Get ecosystem access_level for conversation visibility
        workflow_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == workflow.ecosystem_id).first()
        ecosystem_access_level = workflow_ecosystem.access_level if workflow_ecosystem else 'private'

        # Create conversation
        conversation = Conversation(
            ecosystem_id=workflow.ecosystem_id,
            user_id=triggered_by_user_id,
            title=input_state.get("conversation_objective") or f"{workflow.name} Conversation",
            conversation_type=conversation_type,
            participants=participants,
            orchestration_mode=orchestration_mode,
            supervisor_agent_id=supervisor_agent_id,
            conversation_rules=conversation_rules,
            access_level=ecosystem_access_level,  # Inherit from ecosystem
        )
        
        self.db.add(conversation)
        await self.db.flush()  # Get conversation ID
        
        # Create ConversationParticipant records
        join_order = 0
        for participant in participants:
            join_order += 1
            conv_participant = ConversationParticipant(
                conversation_id=conversation.id,
                participant_id=participant["id"],
                participant_type=participant["type"],
                role=participant.get("role", "participant"),
                join_order=join_order,
                status="active"
            )
            self.db.add(conv_participant)
        
        await self.db.commit()
        
        logger.info(
            f"Created conversation {conversation.id} for workflow {workflow.slug} "
            f"with {len(participants)} participants"
        )
        
        return conversation.id


async def execute_workflow(
    *,
    workflow: LangGraphWorkflow,
    input_state: Dict[str, Any],
    trigger_type: str = "manual",
    triggered_by_user_id: Optional[int] = None,
    db: Optional[Any] = None,
    config_overrides: Optional[Dict[str, Any]] = None,
    parent_execution_id: Optional[int] = None,
    spawn_index: Optional[int] = None,
    is_subworkflow: bool = False,
    existing_execution_id: Optional[int] = None,
) -> int:
    """
    Legacy convenience wrapper expected by older integration tests.

    Returns the created WorkflowExecution id.
    """
    executor = WorkflowExecutor(db=db if isinstance(db, AsyncSession) else None)
    last_execution_id: Optional[int] = None
    async for event in executor.execute_workflow(
        workflow=workflow,
        input_state=input_state,
        trigger_type=trigger_type,
        triggered_by_user_id=triggered_by_user_id,
        config_overrides=config_overrides,
        parent_execution_id=parent_execution_id,
        spawn_index=spawn_index,
        is_subworkflow=is_subworkflow,
        existing_execution_id=existing_execution_id,
    ):
        if isinstance(event, dict) and event.get("execution_id") is not None:
            last_execution_id = int(event["execution_id"])
        if isinstance(event, dict) and event.get("completed") is True and last_execution_id is not None:
            return last_execution_id
    if last_execution_id is None:
        raise RuntimeError("Workflow execution did not return an execution_id")
    return last_execution_id
