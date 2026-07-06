"""
Dashboard Snapshot Tasks

Background tasks for pre-computing dashboard statistics and analytics.
"""
import logging
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional
from decimal import Decimal

from modules.celery_app import celery_app
from modules.tasks.base import (
    AdminDatabaseTask,
    DatabaseTask,
    acquire_task_lock,
    release_task_lock,
)

logger = logging.getLogger(__name__)


# Dashboard snapshot tasks aggregate across all ecosystems and read RLS-protected
# tables (agent_memories, memory_extraction_tracking, retrieval_metrics — see
# alembic 7a1e9c0b2d4f). Running under the standard `laborforge_app` role without
# an `app.ecosystem_id` session variable causes RLS to fail-closed and silently
# return zero rows, producing 0s for memories_total and any metric derived from
# them. AdminDatabaseTask uses `laborforge_admin` (BYPASSRLS) and is the
# documented home for memory metric aggregation.
@celery_app.task(
    base=AdminDatabaseTask,
    bind=True,
    name='modules.tasks.dashboard_tasks.generate_ecosystem_snapshot',
    max_retries=2,
    soft_time_limit=60,  # 1 minute per ecosystem
    time_limit=90
)
def generate_ecosystem_snapshot(self, ecosystem_id: int) -> Dict[str, Any]:
    """
    Generate snapshot for a single ecosystem.

    This task is called by generate_dashboard_snapshot for fan-out parallelism.

    Args:
        ecosystem_id: ID of ecosystem to generate snapshot for

    Returns:
        Dict with snapshot generation result
    """
    try:
        from modules.services.dashboard_snapshot_service import DashboardSnapshotService
        from modules.models import Ecosystem

        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if not ecosystem:
            return {'success': False, 'error': 'Ecosystem not found', 'ecosystem_id': ecosystem_id}

        snapshot_service = DashboardSnapshotService(self.db)
        snapshot_data = snapshot_service.generate_ecosystem_snapshot(ecosystem_id)
        snapshot = snapshot_service.save_snapshot(snapshot_data)

        if snapshot:
            logger.debug(f"[DASHBOARD] Generated snapshot for ecosystem {ecosystem.slug}")
            return {
                'success': True,
                'ecosystem_id': ecosystem_id,
                'ecosystem_slug': ecosystem.slug,
                'snapshot_id': snapshot.id,
                'snapshot_at': snapshot.snapshot_at.isoformat()
            }
        return {'success': False, 'error': 'Snapshot generation returned None', 'ecosystem_id': ecosystem_id}

    except Exception as e:
        logger.error(f"[DASHBOARD] Snapshot generation failed for ecosystem {ecosystem_id}: {e}")
        return {'success': False, 'error': str(e), 'ecosystem_id': ecosystem_id}


@celery_app.task(
    base=AdminDatabaseTask,
    bind=True,
    name='modules.tasks.dashboard_tasks.generate_dashboard_snapshot',
    max_retries=2,
    soft_time_limit=120,  # 2 minutes for orchestration
    time_limit=180
)
def generate_dashboard_snapshot(self) -> Dict[str, Any]:
    """
    Orchestrate dashboard snapshot generation across all ecosystems.

    Runs every 30 minutes via Celery Beat
    (`dashboard-snapshot-every-30-minutes`, at :12 and :42 past the hour).
    Fans out to per-ecosystem tasks for parallelism.

    Returns:
        Dict with snapshot generation statistics
    """
    # Acquire distributed lock to prevent duplicate task execution
    lock_acquired, lock_key = acquire_task_lock("dashboard_snapshot", ttl=1800)  # 30 min lock
    if not lock_acquired:
        logger.info("[DASHBOARD] Task already running, skipping (lock held)")
        return {"skipped": True, "reason": "lock_held"}

    try:
        logger.info("[DASHBOARD] Starting dashboard snapshot generation (fan-out)")

        from celery import group
        from modules.models import Ecosystem
        from modules.services.dashboard_snapshot_service import DashboardSnapshotService

        snapshot_service = DashboardSnapshotService(self.db)
        platform_snapshot = None
        try:
            platform_snapshot_data = snapshot_service.generate_platform_snapshot()
            platform_snapshot = snapshot_service.save_snapshot(platform_snapshot_data)
            logger.info(
                "[DASHBOARD] Saved platform snapshot (id=%s, generated_at=%s)",
                getattr(platform_snapshot, "id", None),
                getattr(platform_snapshot, "snapshot_at", None),
            )
        except Exception as e:
            logger.error("[DASHBOARD] Platform snapshot generation failed: %s", e, exc_info=True)
            raise

        # Get all active ecosystems
        ecosystems = self.db.query(Ecosystem).filter(Ecosystem.is_active == True).all()

        if not ecosystems:
            logger.info("[DASHBOARD] No active ecosystems found")
            return {'success': True, 'total_snapshots': 0, 'ecosystems_queued': 0}

        # Fan out to per-ecosystem tasks for parallel processing
        job = group([
            generate_ecosystem_snapshot.s(eco.id) for eco in ecosystems
        ])
        async_result = job.apply_async()

        logger.info(f"[DASHBOARD] Queued {len(ecosystems)} ecosystem snapshot tasks")

        # Wait for all tasks to complete (with timeout)
        try:
            results = async_result.get(timeout=300)  # 5 minute timeout
            successful = sum(1 for r in results if r.get('success'))
            failed = len(results) - successful

            logger.info(
                f"[DASHBOARD] Completed: {successful} succeeded, {failed} failed out of {len(ecosystems)}"
            )

            return {
                'success': failed == 0,
                'platform_snapshot_id': getattr(platform_snapshot, "id", None),
                'total_snapshots': successful,
                'ecosystems_processed': len(ecosystems),
                'failed': failed,
                'results': results,
                'generated_at': datetime.now(timezone.utc).isoformat()
            }
        except Exception as e:
            logger.warning(f"[DASHBOARD] Timeout or error waiting for results: {e}")
            return {
                'success': True,  # Tasks are still running
                'platform_snapshot_id': getattr(platform_snapshot, "id", None),
                'ecosystems_queued': len(ecosystems),
                'note': 'Tasks queued, results not awaited',
                'generated_at': datetime.now(timezone.utc).isoformat()
            }

    except Exception as e:
        logger.error(f"[DASHBOARD] Dashboard snapshot generation failed: {e}")
        logger.exception("Full traceback:")
        raise self.retry(exc=e)

    finally:
        # Always release the lock when done
        release_task_lock(lock_key)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.dashboard_tasks.reconcile_llm_costs',
    max_retries=2,
    soft_time_limit=240,  # 4 minutes
    time_limit=300  # 5 minutes
)
def reconcile_llm_costs(self, days: int = None, limit: int = None) -> Dict[str, Any]:
    """
    Reconcile LLM cost records for recent messages.

    Runs periodically via Celery Beat.
    Computes costs for messages that have token data but no cost records,
    using pricing from the provider_models catalog.

    Args:
        days: Lookback window in days. Defaults to LLM_COST_RECONCILE_DAYS env var or 7.
        limit: Max messages to process. Defaults to LLM_COST_RECONCILE_LIMIT env var or 5000.

    Returns:
        Dict with reconciliation statistics
    """
    import os

    try:
        logger.info("[COSTS] Starting LLM cost reconciliation")

        from modules.services.llm_cost_service import reconcile_recent_llm_cost_records

        # Use provided args, then env vars, then defaults
        reconcile_days = days or int(os.getenv('LLM_COST_RECONCILE_DAYS', '7'))
        reconcile_limit = limit or int(os.getenv('LLM_COST_RECONCILE_LIMIT', '5000'))

        result = reconcile_recent_llm_cost_records(
            self.db,
            days=reconcile_days,
            limit=reconcile_limit
        )

        self.db.commit()

        logger.info(
            f"[COSTS] Reconciliation complete: {result.get('updated', 0)} records, "
            f"{result.get('known', 0)} with known costs, {result.get('unknown', 0)} unknown"
        )

        return result

    except Exception as e:
        logger.error(f"[COSTS] LLM cost reconciliation failed: {e}")
        logger.exception("Full traceback:")
        raise self.retry(exc=e)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.dashboard_tasks.reconcile_unified_costs',
    max_retries=2,
    soft_time_limit=240,  # 4 minutes
    time_limit=300  # 5 minutes
)
def reconcile_unified_costs(self, previous_result: Any = None, days: int = None, limit: int = None) -> Dict[str, Any]:
    """
    Reconcile unified cost records for all modalities.

    Runs periodically via Celery Beat, or chained after model sync.
    Backfills costs for records that have usage data but no pricing (pricing_status='unknown'),
    using pricing from the provider_models catalog.

    This is the successor to reconcile_llm_costs, handling all modalities:
    - LLM (text completion)
    - Embedding
    - TTS (text-to-speech)
    - STT (speech-to-text)
    - Image generation/analysis
    - Video generation

    Args:
        previous_result: Result from previous task in chain (ignored, for chaining compatibility)
        days: Lookback window in days. Defaults to UNIFIED_COST_RECONCILE_DAYS env var or 7.
        limit: Max records to process. Defaults to UNIFIED_COST_RECONCILE_LIMIT env var or 1000.

    Returns:
        Dict with reconciliation statistics
    """
    # previous_result is ignored - it's just for Celery chain compatibility
    import os
    from datetime import datetime, timedelta, timezone

    try:
        logger.info("[UNIFIED_COSTS] Starting unified cost reconciliation")

        from modules.services.unified_cost_service import UnifiedCostService

        # Use provided args, then env vars, then defaults
        reconcile_days = days or int(os.getenv('UNIFIED_COST_RECONCILE_DAYS', '7'))
        reconcile_limit = limit or int(os.getenv('UNIFIED_COST_RECONCILE_LIMIT', '1000'))

        since = datetime.now(timezone.utc) - timedelta(days=reconcile_days)

        service = UnifiedCostService(self.db)
        result = service.reconcile_unknown_costs(since=since, limit=reconcile_limit)

        self.db.commit()

        logger.info(
            f"[UNIFIED_COSTS] Reconciliation complete: {result.get('processed', 0)} processed, "
            f"{result.get('reconciled', 0)} reconciled, {result.get('still_unknown', 0)} still unknown"
        )

        return result

    except Exception as e:
        logger.error(f"[UNIFIED_COSTS] Unified cost reconciliation failed: {e}")
        logger.exception("Full traceback:")
        raise self.retry(exc=e)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.dashboard_tasks.backfill_cost_message_attribution',
    max_retries=2,
    soft_time_limit=120,
    time_limit=180,
)
def backfill_cost_message_attribution(self, lookback_hours: int = 6, limit: int = 500) -> Dict[str, Any]:
    """Safety-net backfill for UnifiedCostRecord.message_id / ProviderCallAttempt.message_id.

    The cost callback (modules/providers/litellm_cost_callback.py) fires via
    LiteLLM's GLOBAL_LOGGING_WORKER.ensure_initialized_and_enqueue (see
    litellm/utils.py:_client_async_logging_helper) — a background worker queue
    that is NOT awaited before the turn's response returns. graph_executor.py's
    immediate post-save backfill (reading `emitted_cost_record_ids` off the
    shared LiteLLM call context right after saving the assistant message) is a
    fast path that wins the race most of the time, but under load the logging
    worker can still be mid-write when that immediate check runs — a real,
    observed gap (2026-07-06: one message in a conversation linked correctly,
    the next several in the same conversation silently didn't, as activity
    increased — the worker fell behind).

    Because the write can land either before OR after the check (it's a race,
    not a fixed lag), this sweep matches each unlinked row to the CLOSEST
    assistant Message in the same conversation by wall-clock distance, not the
    next one after it — the record's own created_at is when the deferred
    worker got to it, not when the underlying call happened. Bounded to
    lookback_hours so a long-abandoned unattributed row is never grabbed by a
    much later, unrelated turn.
    """
    from sqlalchemy import func

    from modules.models import Message, ProviderCallAttempt, UnifiedCostRecord

    since = datetime.now(timezone.utc) - timedelta(hours=lookback_hours)
    window = timedelta(minutes=10)
    examined = 0
    linked_cost_records = 0
    linked_attempts = 0

    try:
        rows = (
            self.db.query(UnifiedCostRecord)
            .filter(
                UnifiedCostRecord.conversation_id.isnot(None),
                UnifiedCostRecord.message_id.is_(None),
                UnifiedCostRecord.created_at >= since,
            )
            .order_by(UnifiedCostRecord.created_at.asc())
            .limit(limit)
            .all()
        )

        for row in rows:
            examined += 1
            candidate = (
                self.db.query(Message)
                .filter(
                    Message.conversation_id == row.conversation_id,
                    Message.role == "assistant",
                    Message.created_at >= row.created_at - window,
                    Message.created_at <= row.created_at + window,
                )
                .order_by(func.abs(func.extract("epoch", Message.created_at - row.created_at)))
                .first()
            )
            if candidate is None:
                continue
            row.message_id = candidate.id
            linked_cost_records += 1
            updated = (
                self.db.query(ProviderCallAttempt)
                .filter(
                    ProviderCallAttempt.cost_record_id == row.id,
                    ProviderCallAttempt.message_id.is_(None),
                )
                .update({ProviderCallAttempt.message_id: candidate.id}, synchronize_session=False)
            )
            linked_attempts += updated

        self.db.commit()
        logger.info(
            "[COST_MSG_BACKFILL] examined=%s linked_cost_records=%s linked_attempts=%s",
            examined, linked_cost_records, linked_attempts,
        )
        return {
            "examined": examined,
            "linked_cost_records": linked_cost_records,
            "linked_attempts": linked_attempts,
        }
    except Exception as e:
        logger.error(f"[COST_MSG_BACKFILL] backfill sweep failed: {e}")
        logger.exception("Full traceback:")
        raise self.retry(exc=e)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.dashboard_tasks.reconcile_provider_reported_costs',
    max_retries=2,
    soft_time_limit=240,  # 4 minutes
    time_limit=300  # 5 minutes
)
def reconcile_provider_reported_costs(self, previous_result: Any = None, hours: int = None, limit: int = None) -> Dict[str, Any]:
    """
    Backfill OpenRouter's ACTUAL billed cost onto catalog-estimated LLM rows.

    Runs periodically via Celery Beat. Unlike reconcile_unified_costs (which
    re-prices pricing_status='unknown' rows from the LOCAL catalog), this pass
    queries OpenRouter's free generation API for the authoritative total_cost
    of rows that carry a captured generation id but were priced from the local
    catalog — chiefly streamed agent turns, where usage.cost never reaches the
    cost callback. It rewrites those rows to pricing_source='provider_reported'
    so the ledger reconciles with the OpenRouter invoice.

    Args:
        previous_result: Result from previous task in a chain (ignored).
        hours: Lookback window. Defaults to PROVIDER_COST_RECONCILE_HOURS or 24.
        limit: Max rows per pass. Defaults to PROVIDER_COST_RECONCILE_LIMIT or 200.

    Returns:
        Dict with reconciliation statistics.
    """
    import os
    from datetime import datetime, timedelta, timezone

    try:
        logger.info("[PROVIDER_COST] Starting provider-reported cost reconciliation")

        from modules.services.unified_cost_service import UnifiedCostService

        lookback_hours = hours or int(os.getenv('PROVIDER_COST_RECONCILE_HOURS', '24'))
        reconcile_limit = limit or int(os.getenv('PROVIDER_COST_RECONCILE_LIMIT', '200'))
        since = datetime.now(timezone.utc) - timedelta(hours=lookback_hours)

        service = UnifiedCostService(self.db)
        result = service.reconcile_provider_reported_costs(since=since, limit=reconcile_limit)

        self.db.commit()

        # Don't let a skip/error masquerade as a healthy 0-reconcile run —
        # silent no-ops are how cost accuracy quietly regresses. Surface the
        # actionable condition loudly and distinctly.
        if result.get("skipped"):
            logger.warning(
                "[PROVIDER_COST] SKIPPED (%s) — LLM cost rows will stay "
                "catalog-estimated (NOT provider-authoritative). Configure the "
                "platform OPENROUTER_API_KEY in the worker environment.",
                result.get("skipped"),
            )
        elif result.get("error"):
            logger.error("[PROVIDER_COST] Reconciliation errored: %s", result.get("error"))
        else:
            logger.info(
                f"[PROVIDER_COST] Reconciliation complete: {result.get('reconciled', 0)} reconciled, "
                f"{result.get('pending', 0)} pending, net correction ${result.get('net_correction_usd', 0)}"
            )

        return result

    except Exception as e:
        logger.error(f"[PROVIDER_COST] Provider-reported cost reconciliation failed: {e}")
        logger.exception("Full traceback:")
        raise self.retry(exc=e)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.dashboard_tasks.generate_weekly_optimization_report',
    max_retries=1,
    soft_time_limit=300,  # 5 minutes
    time_limit=360  # 6 minutes
)
def generate_weekly_optimization_report(self) -> Dict[str, Any]:
    """
    Generate weekly platform optimization recommendations.

    Analyzes the last 7 days of performance data and generates
    actionable recommendations for tuning rate limits, budgets,
    and capacity settings.

    Runs weekly via Celery Beat (Sunday 2:00 AM).

    Returns:
        Dict with analysis results and recommendations
    """
    from sqlalchemy import func, Float, cast
    from modules.models import (
        Message, Conversation, ProviderCircuitBreaker,
        EcosystemBudget, DegradationEvent, Ecosystem
    )

    try:
        logger.info("[OPTIMIZATION] Starting weekly optimization analysis")

        now = datetime.now(timezone.utc)
        week_ago = now - timedelta(days=7)

        recommendations: List[Dict[str, Any]] = []
        metrics: Dict[str, Any] = {}

        # 1. Response Time Analysis (P50, P95, P99)
        latency_query = (
            self.db.query(
                func.percentile_cont(0.5).within_group(Message.response_time_ms).label('p50'),
                func.percentile_cont(0.95).within_group(Message.response_time_ms).label('p95'),
                func.percentile_cont(0.99).within_group(Message.response_time_ms).label('p99'),
                func.avg(Message.response_time_ms).label('avg'),
                func.count(Message.id).label('count'),
            )
            .filter(
                Message.created_at >= week_ago,
                Message.response_time_ms.isnot(None),
                Message.response_time_ms > 0,
            )
        ).first()

        if latency_query and latency_query.count and latency_query.count > 0:
            metrics['latency'] = {
                'p50_ms': round(float(latency_query.p50 or 0), 1),
                'p95_ms': round(float(latency_query.p95 or 0), 1),
                'p99_ms': round(float(latency_query.p99 or 0), 1),
                'avg_ms': round(float(latency_query.avg or 0), 1),
                'sample_count': int(latency_query.count),
            }

            # Flag if P95 > 5 seconds
            if latency_query.p95 and float(latency_query.p95) > 5000:
                recommendations.append({
                    'category': 'performance',
                    'severity': 'warning',
                    'title': 'High P95 latency detected',
                    'detail': f"P95 response time is {metrics['latency']['p95_ms']}ms. Consider increasing LLM_GLOBAL_MAX_CONCURRENT or upgrading VM.",
                    'metric': 'p95_latency_ms',
                    'value': metrics['latency']['p95_ms'],
                    'threshold': 5000,
                })

        # 2. Circuit Breaker Analysis
        circuit_trips = (
            self.db.query(
                ProviderCircuitBreaker.provider,
                func.count(ProviderCircuitBreaker.id).label('trip_count'),
            )
            .filter(
                ProviderCircuitBreaker.opened_at >= week_ago,
                ProviderCircuitBreaker.state.in_(['open', 'half_open']),
            )
            .group_by(ProviderCircuitBreaker.provider)
            .all()
        )

        if circuit_trips:
            metrics['circuit_breakers'] = {
                row.provider: int(row.trip_count) for row in circuit_trips
            }
            total_trips = sum(int(row.trip_count) for row in circuit_trips)

            if total_trips > 10:
                worst_provider = max(circuit_trips, key=lambda x: x.trip_count)
                recommendations.append({
                    'category': 'reliability',
                    'severity': 'warning',
                    'title': 'Frequent circuit breaker trips',
                    'detail': f"{total_trips} circuit breaker trips this week. Provider '{worst_provider.provider}' had {worst_provider.trip_count} trips. Consider adding fallback providers or reducing load.",
                    'metric': 'circuit_trips_weekly',
                    'value': total_trips,
                    'threshold': 10,
                })

        # 3. Budget Utilization Analysis
        budgets = (
            self.db.query(EcosystemBudget)
            .join(Ecosystem, EcosystemBudget.ecosystem_id == Ecosystem.id)
            .filter(Ecosystem.is_active == True)
            .all()
        )

        budget_issues = []
        for budget in budgets:
            # Check if frequently hitting limits
            if budget.daily_limit_usd and budget.daily_limit_usd > 0:
                daily_pct = float(budget.daily_spent_usd or 0) / float(budget.daily_limit_usd) * 100
                if daily_pct > 80:
                    budget_issues.append({
                        'ecosystem_id': budget.ecosystem_id,
                        'type': 'daily',
                        'usage_pct': round(daily_pct, 1),
                    })

            if budget.monthly_limit_usd and budget.monthly_limit_usd > 0:
                monthly_pct = float(budget.monthly_spent_usd or 0) / float(budget.monthly_limit_usd) * 100
                if monthly_pct > 70:
                    budget_issues.append({
                        'ecosystem_id': budget.ecosystem_id,
                        'type': 'monthly',
                        'usage_pct': round(monthly_pct, 1),
                    })

        if budget_issues:
            metrics['budget_pressure'] = budget_issues
            recommendations.append({
                'category': 'cost',
                'severity': 'info',
                'title': 'Budget utilization is high',
                'detail': f"{len(budget_issues)} ecosystem(s) using >70% of budget limits. Review allocation or increase limits before they block API calls.",
                'metric': 'high_budget_ecosystems',
                'value': len(budget_issues),
                'threshold': 0,
            })

        # 4. Degradation Events Analysis
        degradation_count = (
            self.db.query(func.count(DegradationEvent.id))
            .filter(DegradationEvent.created_at >= week_ago)
            .scalar() or 0
        )

        if degradation_count > 0:
            metrics['degradation_events'] = int(degradation_count)

            if degradation_count > 5:
                recommendations.append({
                    'category': 'stability',
                    'severity': 'warning',
                    'title': 'Multiple degradation events',
                    'detail': f"{degradation_count} degradation events this week. Check DegradationEvent table for patterns. May indicate provider instability or configuration issues.",
                    'metric': 'degradation_events_weekly',
                    'value': degradation_count,
                    'threshold': 5,
                })

        # 5. Token Usage by Provider (for cost optimization)
        token_usage = (
            self.db.query(
                Message.provider_used,
                func.sum(Message.tokens_used).label('total_tokens'),
                func.count(Message.id).label('request_count'),
            )
            .filter(
                Message.created_at >= week_ago,
                Message.tokens_used.isnot(None),
                Message.tokens_used > 0,
            )
            .group_by(Message.provider_used)
            .all()
        )

        if token_usage:
            metrics['token_usage'] = {
                (row.provider_used or 'unknown'): {
                    'total_tokens': int(row.total_tokens or 0),
                    'request_count': int(row.request_count or 0),
                }
                for row in token_usage
            }

        # Generate summary
        result = {
            'success': True,
            'generated_at': now.isoformat(),
            'period': {
                'start': week_ago.isoformat(),
                'end': now.isoformat(),
                'days': 7,
            },
            'metrics': metrics,
            'recommendations': recommendations,
            'recommendation_count': len(recommendations),
        }

        # Log recommendations
        if recommendations:
            logger.info(f"[OPTIMIZATION] Generated {len(recommendations)} recommendations")
            for rec in recommendations:
                logger.info(f"[OPTIMIZATION] [{rec['severity'].upper()}] {rec['title']}: {rec['detail']}")

            # Send alert if there are warnings
            warnings = [r for r in recommendations if r['severity'] == 'warning']
            if warnings:
                _send_optimization_alert(warnings, self.db)
        else:
            logger.info("[OPTIMIZATION] No optimization recommendations this week")

        return result

    except Exception as e:
        logger.error(f"[OPTIMIZATION] Weekly optimization analysis failed: {e}")
        logger.exception("Full traceback:")
        return {
            'success': False,
            'error': str(e),
            'generated_at': datetime.now(timezone.utc).isoformat(),
        }


def _send_optimization_alert(warnings: List[Dict[str, Any]], db) -> None:
    """Send alert for optimization warnings to superusers via NotificationService."""
    import asyncio
    from modules.models import User
    from modules.services.notification_service import NotificationService

    try:
        # Get superusers to notify
        superusers = db.query(User).filter(User.is_superuser == True).all()
        if not superusers:
            logger.warning("[OPTIMIZATION] No superusers found to notify")
            return

        title = f"Weekly Optimization: {len(warnings)} issue(s) detected"
        message_lines = ["Weekly platform analysis found the following issues:", ""]

        for w in warnings:
            message_lines.append(f"• {w['title']}")
            message_lines.append(f"  {w['detail']}")
            message_lines.append("")

        message_lines.append("Review metrics at /metrics/genai-observability or via admin MCP server.")
        message = "\n".join(message_lines)

        # Send notification to each superuser (admin ecosystem = 1)
        notification_service = NotificationService(db, ecosystem_id=1)

        async def send_notifications():
            for user in superusers:
                try:
                    await notification_service.create_notification(
                        user_id=user.id,
                        notification_type="system_optimization_report",
                        title=title,
                        message=message,
                        data={"warnings": warnings, "warning_count": len(warnings)},
                        priority="high" if len(warnings) > 2 else "normal",
                        group_key="weekly_optimization",
                        dedupe_key=f"weekly_optimization:{user.id}",
                    )
                    logger.info(f"[OPTIMIZATION] Sent notification to superuser {user.email}")
                except Exception as e:
                    logger.error(f"[OPTIMIZATION] Failed to notify {user.email}: {e}")

        # Run async in sync context
        asyncio.run(send_notifications())

    except Exception as e:
        logger.error(f"[OPTIMIZATION] Failed to send optimization alert: {e}")


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.dashboard_tasks.aggregate_workflow_metrics',
    max_retries=2,
    soft_time_limit=300,  # 5 minutes
    time_limit=360  # 6 minutes
)
def aggregate_workflow_metrics(
    self,
    period_type: str = "hourly",
    ecosystem_id: Optional[int] = None,
    workflow_id: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Aggregate workflow execution metrics into periodic snapshots.

    Creates WorkflowMetricsSnapshot records for trend analysis,
    performance monitoring, and capacity planning.

    Runs via Celery Beat:
    - Hourly: Every hour at :05
    - Daily: Every day at 00:15 UTC
    - Weekly: Every Sunday at 01:00 UTC

    Args:
        period_type: "hourly", "daily", or "weekly"
        ecosystem_id: Optional specific ecosystem (None = all)
        workflow_id: Optional specific workflow (None = all)

    Returns:
        Dict with aggregation statistics
    """
    try:
        logger.info(f"[WORKFLOW_METRICS] Starting {period_type} metrics aggregation")

        from modules.services.workflow_metrics_service import WorkflowMetricsService

        service = WorkflowMetricsService(self.db, ecosystem_id=ecosystem_id)

        snapshots = service.create_snapshot(
            period_type=period_type,
            workflow_id=workflow_id,
        )

        logger.info(
            f"[WORKFLOW_METRICS] Created {len(snapshots)} {period_type} snapshots"
        )

        return {
            'success': True,
            'period_type': period_type,
            'snapshots_created': len(snapshots),
            'ecosystem_id': ecosystem_id,
            'workflow_id': workflow_id,
            'aggregated_at': datetime.now(timezone.utc).isoformat(),
        }

    except Exception as e:
        logger.error(f"[WORKFLOW_METRICS] Metrics aggregation failed: {e}")
        logger.exception("Full traceback:")
        raise self.retry(exc=e)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.dashboard_tasks.cleanup_dashboard_snapshots',
    max_retries=2,
    soft_time_limit=120,  # 2 minutes
    time_limit=180,
)
def cleanup_dashboard_snapshots(self, keep_last_n: int = 100) -> Dict[str, Any]:
    """
    Prune old dashboard snapshots, keeping the most recent N per
    (scope, ecosystem_id) combination.

    Runs daily via Celery Beat (`cleanup-dashboard-snapshots-daily`).
    Without this, the `dashboard_snapshots` table grows unbounded — at the
    30-minute cadence that is ~17,500 platform rows plus N × 17,500 per
    ecosystem per year.
    """
    try:
        from modules.services.dashboard_snapshot_service import DashboardSnapshotService

        logger.info(f"[SNAPSHOT_CLEANUP] Starting cleanup (keep_last_n={keep_last_n})")

        service = DashboardSnapshotService(self.db)
        deleted = service.cleanup_old_snapshots(keep_last_n=keep_last_n)

        logger.info(f"[SNAPSHOT_CLEANUP] Deleted {deleted} old snapshots")

        return {
            'success': True,
            'deleted_count': deleted,
            'keep_last_n': keep_last_n,
            'completed_at': datetime.now(timezone.utc).isoformat(),
        }

    except Exception as e:
        logger.error(f"[SNAPSHOT_CLEANUP] Cleanup failed: {e}")
        logger.exception("Full traceback:")
        raise self.retry(exc=e)

