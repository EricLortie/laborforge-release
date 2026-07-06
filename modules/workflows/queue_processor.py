"""
Workflow Execution Queue Processor

Processes the execution queue and executes workflows with concurrency control.
"""

import logging
import asyncio
from typing import Optional
from datetime import datetime, timezone, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from modules.workflows.queue import get_execution_queue, QueuedExecution, QueueStatus
from modules.workflows.executor import WorkflowExecutor, ExecutionError, WorkflowAlreadyTerminalError
from modules.models import LangGraphWorkflow
from modules.database import get_async_db_session

logger = logging.getLogger(__name__)

# The startup re-enqueue used to skip rows older than 30 minutes on the
# theory that very old pendings might reference deleted entities. In
# practice that 30-min window collided with the celery beat task that
# marks stuck-pending rows as failed (also at 30 min), creating a window
# where an in-flight pending row was never reclaimed by the queue and
# was marked `activity_blocked` instead. The honest backstop is 24 h:
# the executor itself will fail bad input_state with a real error rather
# than a misleading "activity_blocked" tag, and the recover task is
# bumped to 24 h to match (so it only fires on truly abandoned rows).
_STARTUP_REQUEUE_WINDOW = timedelta(hours=24)

# How often the processing loop sweeps the DB for orphaned pending rows
# that aren't tracked by this process. The startup re-enqueue is one
# shot; this is the steady-state safety net for:
#   - Inline triggers that DB-committed status="pending" but their
#     subsequent `queue.enqueue()` raised (the row is orphaned forever
#     unless something fishes it back out).
#   - API processes that started, accepted the row, then crashed before
#     the queue processor's loop iterated.
#   - Rows older than the startup cutoff that survived previous sweeps
#     (until they age out to the 24h recover-task cutoff).
_ORPHAN_SWEEP_INTERVAL_SECONDS = 60.0

# Don't sweep rows younger than this — inline trigger code paths do
# `db.commit()` then `queue.enqueue()`, so a row could be 1-2 seconds old
# and still in the middle of getting enqueued. 60 s gives that path
# plenty of slack without leaving truly orphaned rows pending for long.
_ORPHAN_SWEEP_FRESH_GRACE_SECONDS = 60.0

# Cluster-wide lease electing a SINGLE orphan-sweeper per interval. The
# queue processor runs in every uvicorn worker (prod: `--workers 4`) and in
# the workflow MCP server, all sweeping the same `workflow_executions` table.
# Without coordination, N processors each re-enqueue and adopt the same
# untracked pending rows — one wins the atomic adoption claim, the rest log
# benign WorkflowAlreadyTerminalError (observed ~70/hr on idle prod). This
# lease lets only one processor sweep per cycle. Key matches the `task_lock:`
# convention used by modules.tasks.base.acquire_task_lock.
_ORPHAN_SWEEP_LEADER_LOCK_KEY = "task_lock:workflow_orphan_sweep_leader"
# TTL is just under the sweep interval. The lease is deliberately NOT
# released after a sweep — it is left to expire so the next cycle re-elects a
# leader (and a crashed leader's lease frees within the TTL). Keeping it
# below the interval means each ~60 s window has at most one sweeper.
_ORPHAN_SWEEP_LEADER_TTL_SECONDS = 55


class QueueProcessor:
    """
    Processes execution queue and executes workflows.
    
    Runs as a background task, continuously processing queued executions
    within concurrency limits.
    """
    
    def __init__(self):
        """Initialize queue processor."""
        self.is_running = False
        self.processing_tasks: set = set()
    
    async def start(self):
        """Start queue processor."""
        if self.is_running:
            logger.warning("Queue processor already running")
            return

        self.is_running = True
        logger.info("Starting queue processor")

        # On startup, re-enqueue any pending workflow_executions that were
        # orphaned by a previous API restart. The execution queue is
        # in-memory only — when the API process restarts, the in-memory
        # queue resets but the DB rows persist as `pending`. Without this
        # re-hydration, those rows are stuck forever (we observed 866 such
        # rows accumulate from 2026-05-04 launch chaos before this fix).
        # Best-effort: any failure here is logged but doesn't block start.
        try:
            count = await self._requeue_pending_on_startup()
            if count:
                logger.info(
                    "[QUEUE_RECOVERY] Re-enqueued %d pending workflow executions on startup",
                    count,
                )
        except Exception as e:
            # The api can outpace Alembic on cold start — the workflow_executions
            # table isn't created until migrations complete. Without this
            # demote, every cold start writes a full stack trace at WARNING
            # for a known-transient cause. is_undefined_table_error pins on the
            # specific shape so non-schema failures (connection drops, real
            # bugs) keep their loud logging.
            from modules.database_health import is_undefined_table_error
            if is_undefined_table_error(e):
                logger.info(
                    "[QUEUE_RECOVERY] Startup re-enqueue skipped — schema not "
                    "ready yet (workflow_executions table missing). Will succeed "
                    "after `alembic upgrade head` completes.",
                )
            else:
                logger.warning(
                    "[QUEUE_RECOVERY] Startup re-enqueue failed (non-fatal): %s",
                    e, exc_info=True,
                )

        # Start processing loop
        asyncio.create_task(self._processing_loop())

    async def _requeue_pending_on_startup(self, max_items: int = 500) -> int:
        """Re-hydrate the in-memory queue from DB rows still in 'pending' status.

        Strategy:
        - Pull oldest-first up to ``max_items`` rows that are still pending.
        - Re-enqueue each into the in-memory ExecutionQueue, threaded back
          to the same DB row via ``existing_execution_id``.
        - Rows older than ``_STARTUP_REQUEUE_WINDOW`` are left for the
          ``recover_stuck_pending_workflow_executions`` celery task, which
          marks them failed with the ``activity_blocked:`` tag so the
          threshold monitor ignores them.

        Returns:
            Count of executions re-enqueued.
        """
        return await self._reenqueue_pending(
            cutoff=datetime.now(timezone.utc) - _STARTUP_REQUEUE_WINDOW,
            max_items=max_items,
            fresh_grace_seconds=0.0,  # startup: pick up everything in window
            skip_tracked=False,        # startup: queue is empty anyway
            tag="STARTUP",
        )

    async def _sweep_orphaned_pendings(self, max_per_sweep: int = 50) -> int:
        """Re-enqueue pending DB rows that this process isn't already tracking.

        Steady-state safety net that runs from the processing loop. Catches:
          - Rows committed as ``status="pending"`` whose subsequent
            ``queue.enqueue()`` call raised (the row would otherwise sit
            forever until the 24h recover task fires).
          - Rows from a prior API process that crashed between startup
            re-enqueue and actually processing them.
          - Rows older than the startup cutoff that survived previous
            sweeps (until they finally age out to the recover task).

        Skips rows already in our ``items`` map (avoid double-enqueue) and
        very fresh rows (give inline ``commit → enqueue`` paths a chance
        to complete naturally before we step on them).
        """
        return await self._reenqueue_pending(
            cutoff=datetime.now(timezone.utc) - _STARTUP_REQUEUE_WINDOW,
            max_items=max_per_sweep,
            fresh_grace_seconds=_ORPHAN_SWEEP_FRESH_GRACE_SECONDS,
            skip_tracked=True,
            tag="ORPHAN_SWEEP",
        )

    async def _reenqueue_pending(
        self,
        cutoff: datetime,
        max_items: int,
        fresh_grace_seconds: float,
        skip_tracked: bool,
        tag: str,
    ) -> int:
        """Shared body for startup re-enqueue and periodic orphan sweep."""
        from sqlalchemy import select

        from modules.workflows.queue import QueuePriority

        queue = get_execution_queue()
        tracked = queue.get_tracked_execution_ids() if skip_tracked else set()
        fresh_cutoff = (
            datetime.now(timezone.utc) - timedelta(seconds=fresh_grace_seconds)
            if fresh_grace_seconds > 0
            else None
        )

        count = 0
        async for db in get_async_db_session():
            from modules._models_core import WorkflowExecution

            stmt = (
                select(WorkflowExecution, LangGraphWorkflow)
                .join(
                    LangGraphWorkflow,
                    WorkflowExecution.workflow_id == LangGraphWorkflow.id,
                )
                .where(
                    WorkflowExecution.status == "pending",
                    WorkflowExecution.started_at >= cutoff,
                )
                .order_by(WorkflowExecution.started_at.asc())
                .limit(max_items)
            )
            if fresh_cutoff is not None:
                stmt = stmt.where(WorkflowExecution.started_at <= fresh_cutoff)

            rows = (await db.execute(stmt)).all()
            for execution, workflow in rows:
                if skip_tracked and execution.id in tracked:
                    continue
                try:
                    await queue.enqueue(
                        workflow_id=workflow.id,
                        workflow_name=workflow.name,
                        input_state=execution.input_state or {},
                        trigger_type=execution.trigger_type or "scheduled",
                        triggered_by_user_id=execution.triggered_by_user_id,
                        priority=QueuePriority.NORMAL,
                        max_retries=workflow.max_retries or 0,
                        existing_execution_id=execution.id,
                    )
                    count += 1
                except Exception as e:  # noqa: BLE001
                    logger.warning(
                        "[QUEUE_RECOVERY:%s] Failed to re-enqueue execution %s: %s",
                        tag, execution.id, e,
                    )
            break  # exit async for after first session

        return count
    
    async def _acquire_sweep_leadership(self) -> bool:
        """Try to become the cluster's sole orphan-sweeper for this interval.

        Returns True if this process should run the sweep now. Uses a Redis
        ``SET NX EX`` lease (see ``_ORPHAN_SWEEP_LEADER_*`` constants). The
        lease is intentionally not released — it expires just under the sweep
        interval so leadership re-arms each cycle.

        Fail-OPEN: if the lock backend errors we sweep anyway. The atomic
        adoption claim (``WorkflowExecutor._adopt_or_create_execution``) makes
        a redundant sweep harmless — losers drain cleanly — so a degraded
        Redis must not stop orphaned pending rows from being reclaimed.

        The Redis call is synchronous; run it off the event loop so the
        once-per-interval lease check never blocks request handling.
        """
        def _try() -> bool:
            try:
                from modules.cache_manager import cache_manager

                acquired = cache_manager.redis_client.set(
                    _ORPHAN_SWEEP_LEADER_LOCK_KEY,
                    "1",
                    nx=True,
                    ex=_ORPHAN_SWEEP_LEADER_TTL_SECONDS,
                )
                return bool(acquired)
            except Exception as e:  # noqa: BLE001
                logger.debug(
                    "[QUEUE_RECOVERY:ORPHAN_SWEEP] leadership check failed "
                    "(%s); sweeping anyway (fail-open)",
                    e,
                )
                return True

        return await asyncio.to_thread(_try)

    async def stop(self):
        """Stop queue processor."""
        if not self.is_running:
            return
        
        self.is_running = False
        logger.info("Stopping queue processor")
        
        # Wait for all processing tasks to complete
        if self.processing_tasks:
            logger.info(f"Waiting for {len(self.processing_tasks)} tasks to complete")
            await asyncio.gather(*self.processing_tasks, return_exceptions=True)
    
    async def _processing_loop(self):
        """
        Main processing loop.

        Continuously checks queue and processes items within concurrency limits.
        Periodically sweeps the DB for orphaned pending rows that this process
        isn't already tracking — that's the steady-state safety net for the
        in-memory-only queue (see ``_sweep_orphaned_pendings``).
        """
        logger.info("Queue processor loop started")

        loop = asyncio.get_event_loop()
        last_orphan_sweep = loop.time()

        while self.is_running:
            try:
                await self._process_queue()

                now = loop.time()
                if now - last_orphan_sweep >= _ORPHAN_SWEEP_INTERVAL_SECONDS:
                    last_orphan_sweep = now
                    # Only the elected leader sweeps this cycle — see
                    # _acquire_sweep_leadership. Without this gate every
                    # processor process re-enqueues the same untracked
                    # pending rows. (Startup re-enqueue is intentionally
                    # left ungated so all workers parallelize boot-backlog
                    # recovery; the atomic adoption claim makes that
                    # contention harmless.)
                    if await self._acquire_sweep_leadership():
                        try:
                            swept = await self._sweep_orphaned_pendings()
                            if swept:
                                logger.info(
                                    "[QUEUE_RECOVERY:ORPHAN_SWEEP] Re-enqueued %d orphaned pending executions",
                                    swept,
                                )
                        except Exception as e:  # noqa: BLE001
                            logger.warning(
                                "[QUEUE_RECOVERY:ORPHAN_SWEEP] sweep failed (non-fatal): %s",
                                e, exc_info=True,
                            )

                await asyncio.sleep(1)  # Check every second
            except Exception as e:
                logger.error(f"Error in queue processing loop: {e}", exc_info=True)
                await asyncio.sleep(5)  # Wait longer on error

        logger.info("Queue processor loop stopped")
    
    async def _process_queue(self):
        """
        Process next item from queue if capacity available.
        """
        queue = get_execution_queue()
        
        # Check if we have capacity
        if not queue.has_capacity():
            return
        
        # Get next item from queue
        item = await queue.dequeue()
        if not item:
            return
        
        # Create processing task
        task = asyncio.create_task(self._execute_workflow(item))
        self.processing_tasks.add(task)
        task.add_done_callback(self.processing_tasks.discard)
    
    async def _execute_workflow(self, item: QueuedExecution):
        """
        Execute a queued workflow.
        
        Args:
            item: Queued execution item
        """
        logger.info(
            f"Processing queue item {item.id} for workflow {item.workflow_id} "
            f"(priority: {item.priority.name})"
        )
        
        queue = get_execution_queue()
        
        try:
            # Get database session
            async for db in get_async_db_session():
                # Get workflow
                workflow = await db.get(LangGraphWorkflow, item.workflow_id)
                if not workflow:
                    error_msg = f"Workflow {item.workflow_id} not found"
                    logger.error(error_msg)
                    await queue.mark_completed(item.id, success=False, error=error_msg)
                    return
                
                # Create executor
                executor = WorkflowExecutor(db)
                
                # Execute workflow
                execution_id = None
                try:
                    async for event in executor.execute_workflow(
                        workflow=workflow,
                        input_state=item.input_state,
                        trigger_type=item.trigger_type,
                        triggered_by_user_id=item.triggered_by_user_id,
                        config_overrides=item.config_overrides,
                        existing_execution_id=item.existing_execution_id,
                    ):
                        # Get execution ID from first event
                        if execution_id is None and "execution_id" in event:
                            execution_id = event["execution_id"]
                            await queue.mark_running(item.id, execution_id)
                        
                        # Check for completion
                        if event.get("completed"):
                            if event.get("status") == "completed":
                                await queue.mark_completed(item.id, success=True)
                                logger.info(f"Queue item {item.id} completed successfully")
                            else:
                                error = event.get("error", "Unknown error")
                                await queue.mark_completed(item.id, success=False, error=error)
                                logger.error(f"Queue item {item.id} failed: {error}")
                
                except WorkflowAlreadyTerminalError as e:
                    # Benign race: another runner won the atomic adoption
                    # claim for this WorkflowExecution row — it is now
                    # `running` elsewhere, or already `completed`/`cancelled`
                    # (inline invocation, manual cancellation, a prior/parallel
                    # queue pass) — while this item sat in the in-memory queue.
                    # Because adoption is an atomic conditional UPDATE, we did
                    # NOT and cannot start a second run, so there is nothing to
                    # do: mark the queue item completed-success and move on.
                    # Logging at info, not error — historical behavior surfaced
                    # this as `Error executing queue item X: cannot be adopted
                    # from status 'completed'` x14 in 1h, which polluted
                    # diagnostics with noise that wasn't actually a fault.
                    logger.info(
                        "Queue item %s: workflow execution %s already %s "
                        "(adopted-by-other-path race); draining queue item cleanly",
                        item.id, e.execution_id, e.status,
                    )
                    await queue.mark_completed(item.id, success=True)

                except Exception as e:
                    error_msg = str(e)
                    logger.error(
                        f"Error executing queue item {item.id}: {error_msg}",
                        exc_info=True
                    )
                    await queue.mark_completed(item.id, success=False, error=error_msg)
                
                break  # Exit async for loop after first iteration
        
        except Exception as e:
            error_msg = str(e)
            logger.error(
                f"Fatal error processing queue item {item.id}: {error_msg}",
                exc_info=True
            )
            await queue.mark_completed(item.id, success=False, error=error_msg)


# Global queue processor instance
_queue_processor = QueueProcessor()


def get_queue_processor() -> QueueProcessor:
    """Get global queue processor instance."""
    return _queue_processor


async def start_queue_processor():
    """Start the global queue processor."""
    processor = get_queue_processor()
    await processor.start()


async def stop_queue_processor():
    """Stop the global queue processor."""
    processor = get_queue_processor()
    await processor.stop()

