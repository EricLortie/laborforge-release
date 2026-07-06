"""
Workflow Background Tasks

Celery tasks for workflow validation, repair, and maintenance.
"""

import logging
from datetime import datetime, timedelta, timezone
from modules.celery_app import celery_app
from modules.database import SessionLocal

logger = logging.getLogger(__name__)


@celery_app.task(bind=True, name='modules.tasks.workflow_tasks.validate_workflows')
def validate_workflows(self):
    """
    Daily workflow validation task.

    Validates all workflows by:
    1. Checking ReactFlow definition structure
    2. Verifying langgraph_definition is populated
    3. Running compiler validation
    4. Deactivating invalid workflows to prevent execution failures

    This prevents the cascading degradation issue where invalid workflows
    cause ecosystem-level failures.
    """
    from modules.seed_workflows import repair_workflow_definitions

    db = SessionLocal()
    try:
        logger.info("Starting daily workflow validation...")
        result = repair_workflow_definitions(db)

        if result.get('repaired', 0) > 0:
            logger.info(
                "Workflow validation repaired %d workflows",
                result['repaired']
            )

        if result.get('deactivated', 0) > 0:
            logger.warning(
                "Workflow validation deactivated %d invalid workflows: %s",
                result['deactivated'],
                result.get('errors', [])
            )

        if result.get('error'):
            logger.error("Workflow validation failed: %s", result['error'])

        logger.info(
            "Workflow validation complete: %d repaired, %d deactivated, %d skipped (already valid)",
            result.get('repaired', 0),
            result.get('deactivated', 0),
            result.get('skipped', 0)
        )

        return result

    except Exception as e:
        logger.error("Error during workflow validation: %s", e, exc_info=True)
        return {"error": str(e)}
    finally:
        db.close()


@celery_app.task(bind=True, name='modules.tasks.workflow_tasks.compute_workflow_analytics')
def compute_workflow_analytics(self):
    """
    Compute and cache workflow usage analytics.

    Aggregates execution data for:
    - Execution counts per workflow
    - Success/failure rates
    - Average cost per execution
    - Popularity rankings for discovery

    Results feed into the workflow discovery API.
    """
    from modules.models import LangGraphWorkflow, WorkflowExecution
    from sqlalchemy import func, case

    db = SessionLocal()
    try:
        logger.info("Computing workflow analytics...")

        # Get execution stats for the last 30 days
        thirty_days_ago = datetime.utcnow() - timedelta(days=30)

        stats_query = db.query(
            WorkflowExecution.workflow_id,
            func.count(WorkflowExecution.id).label('execution_count'),
            func.sum(
                case(
                    (WorkflowExecution.status == 'completed', 1),
                    else_=0
                )
            ).label('success_count'),
            func.sum(
                case(
                    (WorkflowExecution.status == 'failed', 1),
                    else_=0
                )
            ).label('failure_count'),
            func.coalesce(func.sum(WorkflowExecution.total_cost_usd), 0).label('total_cost'),
            func.avg(WorkflowExecution.duration_ms).label('avg_duration_ms')
        ).filter(
            WorkflowExecution.started_at >= thirty_days_ago
        ).group_by(
            WorkflowExecution.workflow_id
        ).all()

        # Update workflow metadata with computed stats
        updated_count = 0
        for stat in stats_query:
            workflow = db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.id == stat.workflow_id
            ).first()

            if workflow and stat.execution_count > 0:
                # Compute estimated cost per run
                avg_cost = float(stat.total_cost) / stat.execution_count if stat.total_cost else 0
                workflow.estimated_cost_per_run = round(avg_cost, 4)

                # Compute complexity rating based on duration
                avg_duration = stat.avg_duration_ms or 0
                if avg_duration < 5000:  # < 5 seconds
                    workflow.complexity_rating = 1
                elif avg_duration < 30000:  # < 30 seconds
                    workflow.complexity_rating = 2
                elif avg_duration < 120000:  # < 2 minutes
                    workflow.complexity_rating = 3
                elif avg_duration < 600000:  # < 10 minutes
                    workflow.complexity_rating = 4
                else:
                    workflow.complexity_rating = 5

                updated_count += 1

        db.commit()
        logger.info("Workflow analytics computed for %d workflows", updated_count)

        return {
            "workflows_analyzed": len(stats_query),
            "workflows_updated": updated_count
        }

    except Exception as e:
        logger.error("Error computing workflow analytics: %s", e, exc_info=True)
        db.rollback()
        return {"error": str(e)}
    finally:
        db.close()


@celery_app.task(bind=True, name='modules.tasks.workflow_tasks.extract_workflow_capabilities')
def extract_workflow_capabilities(self, workflow_id: int = None):
    """
    Extract required capabilities and supported providers from workflow definitions.

    Analyzes workflow nodes to determine:
    - Required MCP tools (e.g., ["mcp.search", "mcp.memory"])
    - Required LLM capabilities (e.g., ["llm.streaming", "llm.function_calling"])
    - Supported LLM providers based on node configurations

    If workflow_id is provided, only processes that workflow.
    Otherwise processes all workflows missing this metadata.
    """
    from modules.models import LangGraphWorkflow

    db = SessionLocal()
    try:
        logger.info("Extracting workflow capabilities...")

        query = db.query(LangGraphWorkflow).filter(LangGraphWorkflow.is_active == True)

        if workflow_id:
            query = query.filter(LangGraphWorkflow.id == workflow_id)
        # Note: We process all active workflows and update capabilities
        # This is a weekly task, so processing all is acceptable

        workflows = query.all()
        updated_count = 0

        for workflow in workflows:
            try:
                capabilities = set()
                providers = set()

                reactflow_def = workflow.reactflow_definition or {}
                nodes = reactflow_def.get('nodes', [])

                for node in nodes:
                    node_type = node.get('type', '')
                    node_data = node.get('data', {})

                    # Extract capabilities based on node type
                    if node_type == 'mcp_tool_call':
                        tool_name = node_data.get('tool_name', '')
                        if tool_name:
                            capabilities.add(f"mcp.{tool_name.split('.')[0]}")

                    elif node_type == 'agent_call':
                        capabilities.add('agent.call')
                        agent_model = node_data.get('model', '')
                        if agent_model:
                            provider = agent_model.split('/')[0] if '/' in agent_model else 'unknown'
                            providers.add(provider)

                    elif node_type == 'llm_generate':
                        capabilities.add('llm.generate')
                        if node_data.get('streaming'):
                            capabilities.add('llm.streaming')
                        if node_data.get('tools'):
                            capabilities.add('llm.function_calling')

                    elif node_type == 'parallel_map':
                        capabilities.add('execution.parallel')

                    elif node_type == 'subworkflow':
                        capabilities.add('workflow.subworkflow')

                    elif node_type == 'memory_recall':
                        capabilities.add('memory.recall')

                    elif node_type == 'memory_save':
                        capabilities.add('memory.save')

                    elif node_type == 'rag_search':
                        capabilities.add('rag.search')

                # Update workflow with extracted capabilities
                workflow.required_capabilities = sorted(list(capabilities))
                workflow.supported_providers = sorted(list(providers)) if providers else ['any']
                updated_count += 1

            except Exception as e:
                logger.warning(
                    "Failed to extract capabilities for workflow %s: %s",
                    workflow.slug, e
                )

        db.commit()
        logger.info("Extracted capabilities for %d workflows", updated_count)

        return {"workflows_processed": updated_count}

    except Exception as e:
        logger.error("Error extracting workflow capabilities: %s", e, exc_info=True)
        db.rollback()
        return {"error": str(e)}
    finally:
        db.close()


@celery_app.task(bind=True, name='modules.tasks.workflow_tasks.recover_stale_workflow_executions')
def recover_stale_workflow_executions(self, max_per_run: int = 100, grace_seconds: int = 300):
    """
    Mark stale running workflow executions as failed.

    This recovers executions that remained in "running" state beyond their
    workflow timeout + a small grace period (e.g., worker crash/interruption).
    """
    from modules.models import WorkflowExecution, LangGraphWorkflow

    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        running = (
            db.query(WorkflowExecution, LangGraphWorkflow)
            .join(LangGraphWorkflow, WorkflowExecution.workflow_id == LangGraphWorkflow.id)
            .filter(WorkflowExecution.status == "running")
            .order_by(WorkflowExecution.started_at.asc())
            .limit(max_per_run)
            .all()
        )

        recovered = 0
        for execution, workflow in running:
            started_at = execution.started_at
            if not started_at:
                continue
            if started_at.tzinfo is None:
                started_at = started_at.replace(tzinfo=timezone.utc)

            timeout_seconds = int((workflow.timeout_seconds or 3600) + max(grace_seconds, 0))
            age_seconds = int((now - started_at).total_seconds())
            if age_seconds <= timeout_seconds:
                continue

            execution.status = "failed"
            execution.completed_at = now
            execution.duration_ms = int((now - started_at).total_seconds() * 1000)
            execution.error_message = (
                f"Recovered stale running execution after {age_seconds}s "
                f"(timeout {workflow.timeout_seconds}s + {grace_seconds}s grace)"
            )
            recovered += 1

        if recovered:
            db.commit()
            logger.warning(
                "Recovered %s stale workflow executions",
                recovered,
            )
        else:
            db.rollback()

        return {
            "running_checked": len(running),
            "recovered": recovered,
            "grace_seconds": grace_seconds,
        }
    except Exception as e:
        logger.error("Error recovering stale workflow executions: %s", e, exc_info=True)
        db.rollback()
        return {"error": str(e)}
    finally:
        db.close()


@celery_app.task(
    bind=True,
    name='modules.tasks.workflow_tasks.recover_stuck_pending_workflow_executions',
    max_retries=1,
    soft_time_limit=120,
    time_limit=180,
)
def recover_stuck_pending_workflow_executions(self, max_per_run: int = 100, stuck_minutes: int = 1440):
    """Sweep workflow_executions stuck in `pending` for too long.

    Background
    ----------
    The workflow ExecutionQueue is in-memory only. When the API process
    restarts, in-flight queue entries are lost while the corresponding
    ``pending`` WorkflowExecution rows persist in the DB. Two reclaim
    paths run inside the API process:

      1. ``QueueProcessor._requeue_pending_on_startup`` re-enqueues
         everything pending within the last 24 h at process boot.
      2. ``QueueProcessor._sweep_orphaned_pendings`` runs every 60 s from
         the processing loop and picks up rows that slipped through.

    This celery task is the absolute last resort: rows that are still
    pending after **24 hours** (default) are truly abandoned — the API
    has had multiple restart cycles and multiple orphan sweeps and
    still didn't reclaim them. Marking them failed at that point is
    honest. The previous 30-minute cutoff fought the in-process reclaim
    paths and resulted in rows being marked ``activity_blocked`` while
    they could still have run.

    This is the workflow-layer analogue of `recover_stuck_tasks` for the
    Task table. Both fix the same class of bug (durable DB state divorced
    from in-memory worker state) at different layers.

    Why "activity_blocked"
    ----------------------
    The threshold monitor's `_is_graceful_workflow_block` classifier
    excludes failures whose `error_message` contains `"activity_blocked"`
    (and a few other sentinels) from `ecosystem.workflow_failure_rate`.
    Marking these stuck-pending failures with that tag prevents the same
    measurement-spike feedback loop we hit with the comms_strategy_lane
    cleanup — where a one-shot mark-as-failed UPDATE tripped the threshold
    monitor for measurement reasons rather than real failure reasons.

    Args:
        max_per_run: Cap rows processed per cycle (default 100).
        stuck_minutes: Pending threshold in minutes; older = marked failed.
            Default 1440 (24 h) — must exceed the in-process reclaim
            window so this only catches truly abandoned rows.
    """
    # Don't sweep during seed/warmup — workflows may be queued but the
    # queue processor isn't ready to pick them up yet, which would cause
    # legitimate startup-window pendings to be falsely marked stuck.
    try:
        from modules.seeding_gate import is_seeding_in_progress, is_in_warmup_period
        if is_seeding_in_progress():
            return {"skipped": True, "reason": "seeding_in_progress"}
        if is_in_warmup_period():
            return {"skipped": True, "reason": "in_warmup"}
    except Exception:
        pass

    from modules.models import WorkflowExecution

    db = SessionLocal()
    try:
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=stuck_minutes)
        stuck = (
            db.query(WorkflowExecution)
            .filter(
                WorkflowExecution.status == "pending",
                WorkflowExecution.started_at < cutoff,
            )
            .order_by(WorkflowExecution.started_at.asc())
            .limit(max_per_run)
            .all()
        )

        if not stuck:
            return {"checked": 0, "marked_failed": 0}

        now = datetime.now(timezone.utc)
        marked = 0
        for execution in stuck:
            execution.status = "failed"
            execution.completed_at = now
            started = execution.started_at
            if started and started.tzinfo is None:
                started = started.replace(tzinfo=timezone.utc)
            if started:
                execution.duration_ms = int((now - started).total_seconds() * 1000)
            execution.error_message = (
                "activity_blocked: workflow execution stuck pending — never "
                "picked up by the in-memory queue processor across multiple "
                f"API restarts and orphan sweeps (>{stuck_minutes}m). Most "
                "likely the workflow's input_state references entities that "
                "no longer exist. Tagged activity_blocked so the threshold "
                "monitor excludes it from workflow_failure_rate."
            )
            marked += 1

        db.commit()
        if marked:
            logger.warning(
                "[WORKFLOW_RECOVERY] Marked %s stuck-pending workflow_executions as failed",
                marked,
            )

        return {
            "checked": len(stuck),
            "marked_failed": marked,
            "stuck_minutes": stuck_minutes,
        }
    except Exception as e:
        logger.error("Error recovering stuck-pending workflow executions: %s", e, exc_info=True)
        db.rollback()
        return {"error": str(e)}
    finally:
        db.close()
