"""
Celery application for LaborForge background tasks.

This replaces the in-process APScheduler with a proper distributed task queue:
- Dedicated worker processes (won't block API)
- Horizontal scaling (docker compose scale worker=N)
- Reliable delivery (tasks persist in Redis)
- Real-time monitoring (Flower UI)

Configuration optimized for:
- Fast task execution (prefetch multiplier = 4)
- Reliable delivery (acks_late = True)
- Result backend for progress tracking
- Proper error handling and retries
- Priority queues (high/default/low)

LLM Priority Integration:
- Celery queues are mapped to LLM priority levels
- Background tasks automatically use appropriate LLM priority
- Interactive chat always takes precedence over background work
"""
import os
import logging
from celery import Celery
from celery.schedules import crontab
from celery.signals import worker_process_init, worker_init, beat_init
from celery.signals import after_setup_logger, after_setup_task_logger
from kombu import Exchange, Queue
from contextlib import contextmanager

logger = logging.getLogger(__name__)

# Optional error aggregator for background tasks — DSN-gated, no-op without
# SENTRY_DSN. Init at import time so it wraps task execution across all pool
# types (prefork + threads). CeleryIntegration captures task_failure events.
try:
    from modules.observability.sentry_init import init_sentry
    init_sentry("celery")
except Exception as _sentry_exc:  # never let observability wiring break the worker
    logger.warning("Sentry init skipped for celery: %s", _sentry_exc)


# =============================================================================
# Production boot assertion — workers and beat hold APP_SECRET and internal
# JWTs, so they must pass the same fail-closed security baseline as the API
# (runtime/api.py runs it for the API process). Fires once per worker main
# process / beat process, before any task is consumed. A failed assertion
# must abort the process — do not catch.
# =============================================================================
@worker_init.connect
def _assert_production_safety_worker(**_kwargs):
    from modules.security.production_boot_assertion import assert_production_safety

    assert_production_safety(component="worker")


@beat_init.connect
def _assert_production_safety_beat(**_kwargs):
    from modules.security.production_boot_assertion import assert_production_safety

    assert_production_safety(component="beat")


# =============================================================================
# WorkerRecycledFilter — install at MODULE IMPORT TIME, not just worker init
# =============================================================================
# Why import-time: `WorkerLostError` is logged by Celery's MainProcess when it
# detects a fork child has exited prematurely. The dead child can't log
# anymore — the parent's task-result collector is what raises and logs the
# error. So a filter attached only from `worker_process_init` (which fires in
# children) never sees these records.
#
# Attaching here, at the top of `modules.celery_app` import, runs in whichever
# process imports this module — and `celery -A modules.celery_app worker`
# imports it in MainProcess before the prefork pool starts. Prefork children
# also inherit this module state, so the filter is present in children too;
# the `worker_process_init` re-attachment is a defense-in-depth safety net.
try:
    from modules.log_handlers.celery_filters import WorkerRecycledFilter
    _wrf = WorkerRecycledFilter()
    # Attach on celery.worker.request (where WorkerLostError records originate)
    # AND celery.worker (parent logger) in case Celery's logging tree changes.
    for _logger_name in ("celery.worker.request", "celery.worker"):
        _lg = logging.getLogger(_logger_name)
        # Don't double-attach if module is re-imported in the same process.
        if not any(isinstance(f, WorkerRecycledFilter) for f in _lg.filters):
            _lg.addFilter(_wrf)
    logger.info("WorkerRecycledFilter installed at module import time")
except Exception as _e:  # noqa: BLE001
    logger.warning("Could not install WorkerRecycledFilter at import (non-fatal): %s", _e)


# =============================================================================
# LLM Priority Mapping
# =============================================================================
# Maps Celery queue names to LLM priority levels. This ensures background tasks
# don't block interactive user chat when using local LLM servers (Ollama).

def get_llm_priority_for_queue(queue_name: str):
    """
    Get the LLM priority level for a Celery queue.
    
    Args:
        queue_name: Name of the Celery queue
        
    Returns:
        LLMPriority enum value
    """
    from modules.providers.llm_priority import LLMPriority, CELERY_QUEUE_TO_PRIORITY
    return CELERY_QUEUE_TO_PRIORITY.get(queue_name, LLMPriority.NORMAL)


@contextmanager
def celery_llm_priority_context(queue_name: str = "default"):
    """
    Context manager that sets LLM priority based on Celery queue.
    
    Use this in Celery tasks that make LLM calls to ensure they use
    the appropriate priority level.
    
    Usage:
        @celery_app.task(queue='low_priority')
        def process_document(doc_id):
            with celery_llm_priority_context('low_priority'):
                # All LLM calls here use LOW priority
                response = llm.invoke(messages)
    
    Args:
        queue_name: The Celery queue this task runs in
    """
    from modules.providers.llm_priority import priority_context, LLMPriority
    
    priority = get_llm_priority_for_queue(queue_name)
    with priority_context(priority, source=f"celery:{queue_name}"):
        yield

# Initialize Celery with Redis broker
celery_app = Celery(
    'laborforge',
    broker=os.getenv('CELERY_BROKER_URL', 'redis://redis:6379/1'),
    backend=os.getenv('CELERY_RESULT_BACKEND', 'redis://redis:6379/2'),
)

# =============================================================================
# Side-effect imports
# =============================================================================
# Workers and beat must register the same SQLAlchemy Session before_flush
# listener as the API process so that Summary rows written from Celery
# tasks (auto_summarization, document_summarization workflow, post-seed
# audit, etc.) get their visibility ceiling auto-stamped. Without this
# import the listener is API-only and any Summary inserted from a worker
# ships unstamped.
import modules.security.visibility_classifier  # noqa: F401


# =============================================================================
# Task Autodiscovery
# =============================================================================
# Instead of explicit `include=[]`, we use autodiscovery to automatically register
# all Celery tasks in the modules.tasks and modules.scheduler packages.
#
# Benefits:
# - New task files are automatically discovered - no need to update include list
# - Prevents "Received unregistered task" errors when beat_schedule references
#   tasks that weren't added to include
# - Scales with the codebase without manual maintenance
#
# How it works:
# - Celery imports all Python modules in the specified packages at worker startup
# - Any @celery_app.task() decorated functions are registered
# - Task names can be explicit (name='foo.bar') or auto-generated from module path
#
# Multi-tenancy note:
# - Autodiscovery is package-level, not tenant-level
# - Tenant isolation is handled within tasks via ecosystem_id parameters
# - All workers process tasks from all tenants (horizontal scaling)

def _autodiscover_task_modules():
    """
    Discover all task modules in modules.tasks and modules.scheduler packages.

    This function is called at worker startup to ensure all task modules are
    imported and their tasks registered with Celery.
    """
    import importlib
    import pkgutil
    from pathlib import Path

    discovered_modules = []

    # Packages containing Celery tasks
    task_packages = [
        ('modules.tasks', 'modules/tasks'),
        ('modules.scheduler', 'modules/scheduler'),
        ('modules.launch', 'modules/launch'),
    ]

    for package_name, package_path in task_packages:
        try:
            package = importlib.import_module(package_name)
            package_dir = Path(package.__file__).parent

            # Discover all Python modules in the package (non-recursive)
            for module_info in pkgutil.iter_modules([str(package_dir)]):
                if module_info.name.startswith('_'):
                    continue  # Skip __init__, __pycache__, etc.

                module_name = f"{package_name}.{module_info.name}"
                try:
                    importlib.import_module(module_name)
                    discovered_modules.append(module_name)
                except Exception as e:
                    # Log but don't fail - allows graceful degradation if a task
                    # module has import errors
                    logger.warning(f"Failed to import task module {module_name}: {e}")

        except ImportError as e:
            logger.warning(f"Failed to import task package {package_name}: {e}")

    if discovered_modules:
        logger.info(f"Autodiscovered {len(discovered_modules)} task modules")

    return discovered_modules

# Perform autodiscovery immediately so tasks are registered before config
# NOTE: This runs at import time. For deferred discovery, move to worker_init signal.
try:
    _discovered_tasks = _autodiscover_task_modules()
except Exception as e:
    logger.error(f"Task autodiscovery failed: {e}")
    _discovered_tasks = []

# Define exchanges and queues for priority routing
default_exchange = Exchange('default', type='direct')

# Celery Configuration
celery_app.conf.update(
    # Serialization
    task_serializer='json',
    accept_content=['json'],
    result_serializer='json',
    timezone='UTC',
    enable_utc=True,
    
    # Performance & Reliability
    worker_prefetch_multiplier=1,  # Fair dispatch: with long I/O tasks, >1 causes head-of-line blocking
    task_acks_late=True,  # Acknowledge after task completes (ensures delivery)
    task_reject_on_worker_lost=True,  # Re-queue if worker dies
    worker_pool='threads',  # I/O-bound tasks (LLM/embeddings/RAG/SMTP): threads share one process instead of N full-app prefork copies. Per-task DB sessions + no shared mutable task state make this safe; prefork's isolation isn't needed. Override via --pool / CELERY_WORKER_POOL.
    worker_max_tasks_per_child=1000,  # Restart worker after 1000 tasks (prevent memory leaks)
    worker_max_memory_per_child=2_000_000,  # 2GB max per worker (auto-restart)
    # Cold-start budget for each prefork child to finish Python imports and
    # signal UP. Billiard's default is 4s; our import chain (langgraph +
    # langchain + litellm + MCP registry) takes ~40s cold, so without this
    # every child gets SIGKILLed before it can register and the pool enters
    # a permanent crash loop — even on an empty queue. The env-var form
    # (CELERY_WORKER_PROC_ALIVE_TIMEOUT) is NOT picked up by conf.update,
    # so it must be set here.
    worker_proc_alive_timeout=60.0,
    
    # Result Backend
    result_expires=3600,  # Results expire after 1 hour
    result_backend_max_retries=3,
    result_backend_transport_options={'master_name': 'mymaster'},
    
    # Task Timeouts - reduced from 30 min to 5 min default (tasks can override
    # via @task(soft_time_limit=...) decorators). These are the Celery-app-wide
    # defaults; they're not tenant-tunable because Celery initializes once per
    # worker process before any ecosystem context exists. The mirror copy lives
    # in cascading_config (`celery_runtime` group) for documentation and so the
    # admin agent can compare configured vs running values, but changing the
    # cascading_config alone won't update the running worker — restart required.
    task_soft_time_limit=300,
    task_time_limit=360,
    task_default_retry_delay=60,
    task_max_retries=3,
    
    # Priority Queues
    task_default_queue='default',
    task_default_exchange='default',
    task_default_routing_key='default',
    
    task_queues=(
        Queue('high_priority', exchange=default_exchange, routing_key='high_priority', priority=10),
        Queue('default', exchange=default_exchange, routing_key='default', priority=5),
        Queue('low_priority', exchange=default_exchange, routing_key='low_priority', priority=1),
    ),
    
    # Task Routing (which tasks go to which queues)
    task_routes={
        # High Priority: short, time-sensitive tasks ONLY. Anything that
        # takes more than ~10s of wall-clock should go on `low_priority`
        # so it doesn't camp on a worker slot that other tasks need.
        'modules.tasks.email_tasks.send_email': {'queue': 'high_priority'},
        # Memory extraction is critical for agent learning - must not be starved
        'modules.tasks.memory_tasks.extract_memories': {'queue': 'high_priority'},
        # Per-row embedding backfill — fires from save_agent_memory fast-path.
        # Each call is one short embedding round-trip (~500ms in healthy state).
        # high_priority so the agent sees searchable memories quickly after
        # the deferred write.
        'modules.tasks.memory_tasks.backfill_memory_embedding': {'queue': 'high_priority'},
        # Orphan-sweep is the periodic safety net for backfill — lighter touch,
        # runs every minute, low_priority is fine.
        'modules.tasks.memory_tasks.sweep_orphan_memory_embeddings': {'queue': 'low_priority'},
        # Conversation message_count reconciliation — pure-SQL safety net for the
        # after_insert counter listener. Pure maintenance → low_priority.
        'modules.tasks.conversation_maintenance_tasks.sweep_conversation_message_counts': {'queue': 'low_priority'},

        # Low Priority: Heavy background processing (can be bursty)
        # RAG vectorization is expensive and should not starve interactive work.
        'modules.tasks.rag_tasks.process_document_for_rag': {'queue': 'low_priority'},

        # Summarization workflows ALSO belong here. They run a multi-turn
        # Summarizer agent loop (5-20 document chunks read + create_summary)
        # — minutes of wall-clock per document. On a fresh seed there are
        # 700+ pending documents, which on `high_priority` saturates all
        # 4 worker-1 slots for hours and starves periodic scheduler
        # tasks (`check_and_execute_due_tasks`, `extract_memories`)
        # that ALSO route to high_priority / default. The integrity
        # check `celery.periodic_task_execution` flagged this directly:
        # 4 critical periodic tasks stale because their queue slots
        # were perpetually occupied.
        #
        # Move to `low_priority` so worker-low chews through the
        # summarization backlog in the background while worker-1 keeps
        # short / high-priority paths warm. Same pattern as
        # `process_document_for_rag` above.
        'modules.tasks.summary_tasks.summarize_document': {'queue': 'low_priority'},
        'modules.tasks.summary_tasks.summarize_conversation': {'queue': 'low_priority'},

        # Default Priority: Background workflows
        'modules.tasks.email_tasks.poll_inbound_emails': {'queue': 'default'},
        'modules.tasks.secret_leak_scan.scan_for_secret_leaks': {'queue': 'low_priority'},

        # Low Priority: Maintenance, analytics, autonomous conversations
        'modules.tasks.memory_tasks.consolidate_memories': {'queue': 'low_priority'},
        'modules.tasks.memory_tasks.distill_and_evict': {'queue': 'low_priority'},
        'modules.tasks.memory_tasks.prune_retrieval_metrics': {'queue': 'low_priority'},
        'modules.tasks.memory_tasks.reindex_vector_indexes': {'queue': 'low_priority'},
        'modules.tasks.log_retention_tasks.prune_log_entries': {'queue': 'low_priority'},
        'modules.tasks.log_retention_tasks.prune_agent_events': {'queue': 'low_priority'},
        'modules.tasks.memory_health_tasks.monitor_memory_hit_rate': {'queue': 'low_priority'},
        'modules.tasks.scheduled_tasks.decay_agent_memories': {'queue': 'low_priority'},
        'modules.tasks.scheduled_tasks.prune_decayed_memories': {'queue': 'low_priority'},
        'modules.tasks.dashboard_tasks.generate_dashboard_snapshot': {'queue': 'low_priority'},
        'modules.tasks.dashboard_tasks.aggregate_workflow_metrics': {'queue': 'low_priority'},
        'modules.tasks.vault_sync_tasks.run_ecosystem_vault_sync': {'queue': 'low_priority'},
        'modules.tasks.vault_sync_tasks.run_scheduled_vault_syncs': {'queue': 'low_priority'},
        'modules.tasks.comms_strategy_tasks.run_due_comms_strategies': {'queue': 'low_priority'},

        # External-comms reliability layer (Phase 0 plumbing).
        # DLQ drain handles user-affecting retries → default queue.
        # Health check is maintenance → low_priority.
        'modules.tasks.comms_tasks.drain_comms_dlq': {'queue': 'default'},
        'modules.tasks.comms_tasks.comms_health_check_all': {'queue': 'low_priority'},
        'modules.tasks.comms_tasks.reclaim_orphaned_dlq_retries': {'queue': 'low_priority'},

        # Messaging inbound: fast poll (high) + the slow per-message dispatch (default).
        'modules.tasks.messaging_inbound_tasks.poll_messaging_inbound': {'queue': 'high_priority'},
        'modules.tasks.messaging_inbound_tasks.process_inbound_messaging_update': {'queue': 'default'},

        # Custom Fields: LLM extraction and maintenance
        'modules.tasks.custom_field_tasks.extract_custom_fields': {'queue': 'default'},
        'modules.tasks.custom_field_tasks.extract_single_conversation_fields': {'queue': 'default'},
        'modules.tasks.custom_field_tasks.cleanup_audit_logs': {'queue': 'low_priority'},
        'modules.tasks.custom_field_tasks.backfill_extraction_tracking': {'queue': 'low_priority'},

        # Social Room Event Processing (Event-Driven Architecture)
        # process_social_events runs in default queue for responsiveness
        # Other social room tasks run in low_priority
        'modules.tasks.social_room_tasks.process_social_events': {'queue': 'default'},
        'modules.tasks.social_room_tasks.create_checkin_events': {'queue': 'low_priority'},
        'modules.tasks.social_room_tasks.create_stale_events': {'queue': 'low_priority'},
        'modules.tasks.social_room_tasks.cleanup_old_events': {'queue': 'low_priority'},
        'modules.tasks.social_room_tasks.prune_stale_subscriptions': {'queue': 'low_priority'},

        # Agent-to-Agent Messaging (Event-Driven)
        # When an agent sends a message, queue the target agent's response
        'tasks.agent_messaging.process_incoming_message': {'queue': 'low_priority'},

        # External Agent Cost Sync
        # Import usage data from external agent runtimes (OpenClaw, etc.)
        'modules.tasks.openclaw_cost_sync.sync_openclaw_costs': {'queue': 'low_priority'},

        # Osprey Policy Integration
        'modules.tasks.osprey_tasks.flush_outbox': {'queue': 'high_priority'},
        'modules.tasks.osprey_tasks.consume_verdicts': {'queue': 'high_priority'},
        'modules.tasks.osprey_tasks.reconcile_failed_actions': {'queue': 'low_priority'},
        'modules.tasks.osprey_tasks.health_check': {'queue': 'default'},
        'modules.tasks.osprey_tasks.replay_events': {'queue': 'low_priority'},
        'tasks.self_healing.osprey_mode_watchdog': {'queue': 'default'},
    },
    
    # Monitoring & Logging
    worker_send_task_events=True,
    task_send_sent_event=True,
    task_track_started=True,
    task_store_eager_result=True,  # Store results for tasks run eagerly (testing)
    
    # Error Handling
    task_annotations={
        '*': {
            'rate_limit': '100/m',  # 100 tasks per minute max
            'time_limit': 1860,  # 31 minutes
            'soft_time_limit': 1800,  # 30 minutes
        }
    },
)

# Celery Beat Schedule (periodic tasks)
# This replaces APScheduler for all scheduled tasks
# =============================================================================
# BEAT SCHEDULE - Optimized for Performance
# =============================================================================
# Schedule optimization principles:
# 1. STAGGERED TIMING: Tasks within same interval use different minute offsets
#    to avoid thundering herd (47 tasks at :00 → spread across the hour)
# 2. EXPIRES: All tasks have expires= to prevent queue buildup if workers are busy
# 3. REDUCED FREQUENCY: High-frequency polling reduced where acceptable
# 4. SPREAD DAILY TASKS: Maintenance tasks spread across 24hrs, not clustered in 2-6 AM
#
# Minute offset assignments for interval-based tasks:
# - 5-min Group A: 1,6,11,16,21,26,31,36,41,46,51,56  (critical/health)
# - 5-min Group B: 2,7,12,17,22,27,32,37,42,47,52,57  (bootstrap/sync)
# - 5-min Group C: 3,8,13,18,23,28,33,38,43,48,53,58  (cleanup/maintenance)
# - 5-min Group D: 4,9,14,19,24,29,34,39,44,49,54,59  (misc)
# - 10-min Group A: 3,13,23,33,43,53
# - 10-min Group B: 7,17,27,37,47,57
# - 15-min Group A: 2,17,32,47
# - 15-min Group B: 4,19,34,49
# - 15-min Group C: 7,22,37,52
# - 15-min Group D: 9,24,39,54
# - 15-min Group E: 12,27,42,57
# - 30-min Group A: 8,38
# - 30-min Group B: 12,42
# - 30-min Group C: 18,48
# - 30-min Group D: 22,52
# =============================================================================

celery_app.conf.beat_schedule = {
    # =========================================================================
    # Messaging inbound poll (Telegram)
    # Pulls getUpdates so two-way agent<->human chat works without a public
    # webhook URL (self-hosted / local). Feeds the same InboundMessagingService
    # the webhook path uses. Fast enqueue-only task; agent turns run separately.
    # =========================================================================
    'messaging-inbound-poll': {
        'task': 'modules.tasks.messaging_inbound_tasks.poll_messaging_inbound',
        'schedule': 10.0,  # every 10s — chat-grade inbound latency
        'options': {'queue': 'high_priority', 'priority': 8, 'expires': 25}
    },

    # =========================================================================
    # Capability maturity refresh (Capability Expression System)
    # Recomputes platform-wide CapabilityMaturityRecord tiers from static +
    # runtime evidence (MCPToolCallLog). Pure DB aggregation (no LLM, so not
    # backbone-gated); idempotent; hourly. See docs/plans/CAPABILITY_EXPRESSION_SYSTEM.md.
    # =========================================================================
    'capability-maturity-refresh-hourly': {
        'task': 'modules.tasks.capability_maturity_tasks.refresh_capability_maturity',
        'schedule': crontab(minute=29),  # hourly, off-cluster
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 1800}
    },

    # =========================================================================
    # Bug Report Intake Reclamation
    # Picks up BugReport rows with abandoned conversation-based intake and
    # runs the heuristic triage fallback so nothing sits forever.
    # =========================================================================
    'bug-report-intake-reclamation-hourly': {
        'task': 'modules.tasks.bug_report_tasks.reclaim_abandoned_bug_report_intakes',
        'schedule': crontab(minute=47),  # once per hour, off-cluster
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 1800}
    },

    # =========================================================================
    # Entity-Link Unfurl Enrichment
    # Fetches Open Graph metadata (title/description/image/favicon) for visible
    # EntityLink rows that lack a preview, so profile/agent/ecosystem/donate
    # links render rich cards. HTTP-only (no LLM); bounded per tick by
    # batch_size. See modules/tasks/entity_link_tasks.py.
    # =========================================================================
    'enrich-entity-links': {
        'task': 'modules.tasks.entity_link_tasks.enrich_entity_links',
        'schedule': crontab(minute='*/10'),  # every 10 min — new links preview within a cycle
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 540}
    },

    # =========================================================================
    # Ecosystem Bootstrap Self-Heal
    # Runs the per-purpose bootstrap orchestrator against every active
    # ecosystem. Idempotent — ecosystems already bootstrapped are no-ops.
    # Catches ecosystems whose inline activation hooks (onboarding API,
    # MCP create_ecosystem, fork) didn't fire for any reason.
    # See modules/conversations/bootstrap_orchestrator.py.
    # =========================================================================
    'ecosystem-bootstrap-self-heal-daily': {
        'task': 'modules.tasks.ecosystem_bootstrap_tasks.self_heal_active_ecosystems',
        'schedule': crontab(hour=12, minute=13),  # 12:13 UTC daily, off-cluster
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 7200}
    },

    # =========================================================================
    # Analytics Read-Path Snapshots
    # Refreshes ga_analytics_snapshots (audience/traffic) from the configured
    # analytics provider (GA4 today). No-ops when no provider is configured.
    # Daily + quota-light (the Data API is free, not billed). See
    # docs/features/GA4_ANALYTICS_READPATH.md.
    # =========================================================================
    'analytics-snapshots-refresh-daily': {
        'task': 'modules.tasks.analytics_snapshot_tasks.refresh_analytics_snapshots',
        'schedule': crontab(hour=6, minute=47),  # 06:47 UTC daily, off-cluster
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 7200}
    },

    'analytics-snapshots-cleanup-weekly': {
        'task': 'modules.tasks.analytics_snapshot_tasks.cleanup_analytics_snapshots',
        'schedule': crontab(day_of_week='sunday', hour=6, minute=57),  # Sundays 06:57 UTC
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 7200}
    },

    # =========================================================================
    # Baseline Job Assignment Reconcile
    # Re-applies each baseline job package's seed_assignments to current agents
    # so agents/ecosystems created before the inline create-hooks (or drifted)
    # converge to the baseline jobs they should have -- universal jobs
    # (a2a/workflow/search/memory/content) to every agent, others per their
    # rules. Also backfills a deploy that added a universal baseline job without
    # a reseed (the safe path to retiring the hardcoded ambient floor in prod).
    # Idempotent; a no-op once converged.
    # See modules/services/baseline_job_assignment_service.py.
    # =========================================================================
    'baseline-job-assignment-reconcile-hourly': {
        'task': 'modules.tasks.baseline_job_reconciliation_tasks.reconcile_baseline_assignments',
        'schedule': crontab(minute=41),  # hourly, off-cluster
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 3000}
    },

    # =========================================================================
    # Platform Chat Self-Heal
    # Re-seeds the two admin-ecosystem platform chat rooms (platform-public
    # + platform-private) and re-subscribes the MonitoringEventBus → chat
    # bridge. Idempotent — additive participant reconciliation, no destructive
    # operations. Catches:
    #   - Admin ecosystem reseeded after API came up.
    #   - A new prefork worker child needs to subscribe to the bridge.
    #   - An operator deleted/renamed a room and it needs to return.
    # See modules/services/platform_chat/.
    # =========================================================================
    'platform-chat-self-heal-hourly': {
        'task': 'modules.tasks.platform_chat_tasks.self_heal_platform_chat',
        'schedule': crontab(minute=37),  # off-cluster from other hourly tasks
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 3000}
    },

    # =========================================================================
    # Activity-Readiness Convergence Sweep
    # Flips provisioning ecosystems to active once they converge (content
    # vectorized + agents onboarded). Cheap, idempotent, no LLM. This is the
    # background half of the activity-readiness gate: the seed marks ecosystems
    # provisioning, this sweep lifts the gate as each one becomes ready.
    # See docs/architecture/ACTIVITY_READINESS_GATE.md.
    # =========================================================================
    'flip-ready-provisioning-ecosystems-every-5-minutes': {
        'task': 'flip_ready_provisioning_ecosystems',
        'schedule': crontab(minute='4,9,14,19,24,29,34,39,44,49,54,59'),  # 5-min, off-cluster
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 240}
    },
    'advance-launch-convergence-every-5-minutes': {
        'task': 'advance_launch_convergence',
        'schedule': crontab(minute='1,6,11,16,21,26,31,36,41,46,51,56'),
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 240}
    },
    # =========================================================================
    # Memory Management - high priority to prevent starvation by agent tasks
    # =========================================================================
    'memory-extraction-every-15-minutes': {
        'task': 'modules.tasks.memory_tasks.extract_memories',
        'schedule': crontab(minute='2,17,32,47'),  # 15-min Group A (was */15)
        'options': {'queue': 'high_priority', 'priority': 9, 'expires': 720}  # 12 min expiry
    },
    'memory-consolidation-daily': {
        'task': 'modules.tasks.memory_tasks.consolidate_memories',
        'schedule': crontab(hour=14, minute=30),  # 2:30 PM UTC (was 2 AM - spread daily tasks)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600}
    },
    'memory-decay-weekly': {
        'task': 'modules.tasks.scheduled_tasks.decay_agent_memories',
        'schedule': crontab(day_of_week='sunday', hour=15, minute=0),  # Sunday 3 PM (was 3 AM)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 7200}
    },
    'memory-prune-monthly': {
        'task': 'modules.tasks.scheduled_tasks.prune_decayed_memories',
        'schedule': crontab(day_of_month=1, hour=16, minute=0),  # 1st at 4 PM (was 4 AM)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 7200}
    },

    # =========================================================================
    # Mem stewardship — tier promotion (daily) + audit (weekly).
    # The platform-wide consolidate/decay/prune jobs above run as system; these
    # two run as the Mem agent identity and respect per-ecosystem `mem.*`
    # cascading config. See modules/tasks/mem_stewardship_tasks.py.
    # =========================================================================
    'mem-tier-promote-daily': {
        'task': 'modules.tasks.mem_stewardship_tasks.tier_promote_memories',
        'schedule': crontab(hour=13, minute=30),  # 1:30 PM UTC, off-cluster from consolidation at 14:30
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 3600}
    },
    'mem-audit-weekly': {
        'task': 'modules.tasks.mem_stewardship_tasks.audit_memories',
        'schedule': crontab(day_of_week='monday', hour=13, minute=0),  # Mondays 1 PM UTC
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 7200}
    },

    # Memory Lifecycle Management - prevents memory feedback loops
    'memory-expired-cleanup-hourly': {
        'task': 'modules.tasks.memory_tasks.cleanup_expired_memories',
        'schedule': crontab(minute=45),  # :45 every hour
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 3000}
    },
    # Backfill safety net for fast-path memory writes.
    # save_agent_memory's fast path persists rows with embedding=NULL and
    # queues a per-row backfill task. This sweep catches rows that didn't
    # get backfilled (queue failures, worker outages) by re-queueing them.
    # Runs every 5 minutes; conservative bounds keep it cheap (max 200 rows
    # per pass, only rows >30s old). Was every minute, but the per-row backfill
    # task plus the A1 backbone gate make a tighter cadence wasteful.
    'memory-embedding-orphan-sweep-every-minute': {
        'task': 'modules.tasks.memory_tasks.sweep_orphan_memory_embeddings',
        'schedule': crontab(minute='*/5'),  # every 5 min (was '*')
        'options': {'queue': 'low_priority', 'priority': 3, 'expires': 50}
    },
    'memory-verification-tasks-every-4-hours': {
        'task': 'modules.tasks.memory_tasks.create_verification_tasks',
        'schedule': crontab(hour='2,6,10,14,18,22', minute=15),  # Every 4 hours at :15
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 14400}
    },
    # Re-derive any drifted Conversation.message_count from the real-message
    # COUNT(*). The after_insert listener keeps the counter correct on every
    # ORM write; this catches bulk/Core inserts, legacy rows, and regressions.
    # Pure SQL + idempotent; conservative bounds (500/pass, >5min-stale only).
    'conversation-message-count-reconcile-every-15-minutes': {
        'task': 'modules.tasks.conversation_maintenance_tasks.sweep_conversation_message_counts',
        'schedule': crontab(minute='*/15'),
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 840}
    },
    'knowledge-vault-scheduled-sync-check-every-5-minutes': {
        'task': 'modules.tasks.vault_sync_tasks.run_scheduled_vault_syncs',
        'schedule': crontab(minute='*/5'),
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 240}
    },

    # =========================================================================
    # Resource Governance — Phase 2 (RESOURCE_GOVERNANCE_PLAN.md)
    # =========================================================================
    # Independent provider recovery probe. Breaks the chicken-and-egg
    # lock where a circuit breaker opens during seed, no agent activity
    # generates fresh provider calls, and the circuit never closes.
    # Fires a tiny canary completion against degraded providers.
    'provider-health-probe-every-5-minutes': {
        'task': 'modules.tasks.provider_health_probe.probe_provider_health',
        'schedule': crontab(minute='1,6,11,16,21,26,31,36,41,46,51,56'),  # 5-min offset
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 240}
    },
    # Donated key pool recovery: re-probe DOWN donated keys and reactivate the
    # ones that now pass (heals transiently-demoted keys + refunded/topped-up
    # keys). Cheap — only DOWN keys are probed, so a healthy pool fires zero
    # /credits calls. Recovery-only (never demotes an active key).
    'donated-key-pool-health-every-15-minutes': {
        'task': 'modules.tasks.donated_key_pool_tasks.health_check_donated_key_pools',
        'schedule': crontab(minute='8,23,38,53'),  # 15-min, off-cluster offset
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 600}
    },
    # Operator pre-exhaustion alerting: provider credit balance (warn before $0)
    # + deferred-task backlog. Free deterministic checks (balance poll + COUNT),
    # so safe to run while the backbone is degraded — when it is most useful.
    'operator-alerts-every-15-minutes': {
        'task': 'modules.tasks.provider_credit_tasks.monitor_operator_alerts',
        'schedule': crontab(minute='12,27,42,57'),  # 15-min, off-cluster offset
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 600}
    },
    # DegradationState lifecycle janitor. Backfills recovered_at on
    # rows where status flipped to healthy but recovered_at was never
    # set (partial recovery or worker crash mid-transition).
    'degradation-state-lifecycle-cleanup-every-15-minutes': {
        'task': 'modules.tasks.degradation_lifecycle_tasks.cleanup_stale_degradation_states',
        'schedule': crontab(minute='3,18,33,48'),  # 15-min Group B offset
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 840}
    },
    # Consent convergence auto-recovery. Drives ``agent_consent_records``
    # rows stuck in ``pending`` or stalled ``in_progress`` through to a
    # terminal state. The post-seed reset-stage convergence handles the
    # fresh-seed window; this janitor catches everything that gets stuck
    # later (provider outage during agent creation, worker crash,
    # per-record budget exhaustion, mid-flight operator adds). 5 min
    # total budget, 2 min per record, max 3 concurrent — see
    # modules/tasks/consent_convergence_tasks.py for full behaviour.
    'consent-convergence-auto-recovery-every-15-minutes': {
        'task': 'modules.tasks.consent_convergence_tasks.converge_stuck_consents',
        'schedule': crontab(minute='7,22,37,52'),  # 15-min Group E offset
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 840}
    },

    # =========================================================================
    # External Comms — DLQ drain + provider health check (Phase 0)
    # See docs/architecture/EXTERNAL_COMMS_PHASE0_PLUMBING.md
    # =========================================================================
    # 5-min Group D minute offsets (least crowded slot for misc work).
    'comms-dlq-drain-every-5-minutes': {
        'task': 'modules.tasks.comms_tasks.drain_comms_dlq',
        'schedule': crontab(minute='4,9,14,19,24,29,34,39,44,49,54,59'),
        'options': {'queue': 'default', 'priority': 5, 'expires': 240},
    },
    # Hourly off-cluster — comms_health_check_all is cheap when no providers
    # are configured, so the cost is bounded even at large tenant counts.
    'comms-health-check-hourly': {
        'task': 'modules.tasks.comms_tasks.comms_health_check_all',
        'schedule': crontab(minute=53),
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 1800},
    },
    # Hourly orphan-retrying sweeper — reclaims DLQ rows stuck in
    # 'retrying' state from a Celery worker that died mid-batch.
    # Off-cluster minute to avoid clashing with health check.
    'comms-dlq-orphan-sweep-hourly': {
        'task': 'modules.tasks.comms_tasks.reclaim_orphaned_dlq_retries',
        'schedule': crontab(minute=23),
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 1800},
    },
    'memory-category-defaults-daily': {
        'task': 'modules.tasks.memory_tasks.apply_memory_category_defaults',
        'schedule': crontab(hour=13, minute=45),  # 1:45 PM UTC daily
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 7200}
    },

    # Phase 4 memory launch: distill-before-evict, metrics retention, vector reindex
    # Runs per-ecosystem; see modules/tasks/memory_tasks.py for implementation notes.
    'memory-distill-and-evict-weekly': {
        'task': 'modules.tasks.memory_tasks.distill_and_evict',
        'schedule': crontab(day_of_week='sunday', hour=4, minute=37),  # Sunday 04:37 UTC
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 14400}
    },
    'memory-prune-retrieval-metrics-daily': {
        'task': 'modules.tasks.memory_tasks.prune_retrieval_metrics',
        'schedule': crontab(hour=5, minute=22),  # 05:22 UTC daily
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600},
        'kwargs': {'age_days': 30}
    },
    # Log-retention: keep the structured-log tables bounded (they had no
    # pruning -> unbounded disk growth). See modules/tasks/log_retention_tasks.py.
    'log-prune-entries-daily': {
        'task': 'modules.tasks.log_retention_tasks.prune_log_entries',
        'schedule': crontab(hour=5, minute=42),  # 05:42 UTC daily, off-cluster
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600},
        'kwargs': {'age_days': 90}
    },
    # Activity-stream retention: agent_events is the highest-volume telemetry
    # table and had no pruning. Keep it bounded on the same forensics window.
    'agent-events-prune-daily': {
        'task': 'modules.tasks.log_retention_tasks.prune_agent_events',
        'schedule': crontab(hour=5, minute=52),  # 05:52 UTC daily, off-cluster
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600},
        'kwargs': {'age_days': 90}
    },
    'memory-vector-reindex-monthly': {
        'task': 'modules.tasks.memory_tasks.reindex_vector_indexes',
        'schedule': crontab(day_of_month=3, hour=6, minute=17),  # 3rd of month at 06:17 UTC
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 14400}
    },
    # Memory hit-rate monitor — samples retrieval_metrics over a 60m window
    # and transitions a platform DegradationState when hit rate crosses
    # warning / critical / recovery thresholds. Emits one DegradationEvent
    # per state transition. See modules/tasks/memory_health_tasks.py.
    'memory-hit-rate-monitor-every-10-minutes': {
        'task': 'modules.tasks.memory_health_tasks.monitor_memory_hit_rate',
        'schedule': crontab(minute='6,16,26,36,46,56'),  # 10-min offset group
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 480}
    },

    # =========================================================================
    # Custom Fields - LLM extraction from conversations
    # =========================================================================
    'custom-field-extraction-every-15-minutes': {
        'task': 'modules.tasks.custom_field_tasks.extract_custom_fields',
        'schedule': crontab(minute='5,20,35,50'),  # 15-min Group C (offset from memory)
        'options': {'queue': 'default', 'priority': 5, 'expires': 720}  # 12 min expiry
    },
    'custom-field-audit-log-cleanup-daily': {
        'task': 'modules.tasks.custom_field_tasks.cleanup_audit_logs',
        'schedule': crontab(hour=17, minute=0),  # 5 PM UTC (spread daily tasks)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600}
    },

    # =========================================================================
    # Vector Data & RAG
    # =========================================================================
    'vector-orphan-cleanup-daily': {
        'task': 'cleanup_orphaned_vector_data',
        'schedule': crontab(hour=15, minute=30),  # 3:30 PM UTC (was 3:30 AM)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600}
    },

    # =========================================================================
    # Storage Lifecycle (soft-delete + retention enforcement + hard purge)
    # See modules/tasks/storage_lifecycle_tasks.py and
    # CascadingConfigManager.get_storage_lifecycle_config for tunables.
    # Offsets keep these from contending with the vector-orphan sweep above.
    # =========================================================================
    'storage-lifecycle-expire-chat-attachments-daily': {
        'task': 'storage_lifecycle.expire_chat_attachments',
        'schedule': crontab(hour=16, minute=15),  # 4:15 PM UTC
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600},
    },
    'storage-lifecycle-expire-archived-conv-attachments-daily': {
        'task': 'storage_lifecycle.expire_archived_conversation_attachments',
        'schedule': crontab(hour=16, minute=30),  # 4:30 PM UTC
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600},
    },
    'storage-lifecycle-purge-soft-deleted-content-daily': {
        'task': 'storage_lifecycle.purge_soft_deleted_content',
        'schedule': crontab(hour=16, minute=45),  # 4:45 PM UTC
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600},
    },
    'storage-lifecycle-purge-soft-deleted-files-daily': {
        'task': 'storage_lifecycle.purge_soft_deleted_files',
        'schedule': crontab(hour=17, minute=0),  # 5:00 PM UTC
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600},
    },
    'public-access-retention-weekly': {
        'task': 'public_access.purge_retention',
        'schedule': crontab(hour=5, minute=30, day_of_week='sun'),  # Sunday 05:30 UTC
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600},
    },
    'storage-lifecycle-sweep-orphan-vector-docs-daily': {
        'task': 'storage_lifecycle.sweep_orphan_vector_documents',
        'schedule': crontab(hour=17, minute=15),  # 5:15 PM UTC
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600},
    },
    'rag-bootstrap-pending-documents-every-5-minutes': {
        'task': 'modules.tasks.rag_bootstrap_tasks.bootstrap_pending_rag',
        'schedule': crontab(minute='2,7,12,17,22,27,32,37,42,47,52,57'),  # 5-min Group B
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 240}
    },

    # =========================================================================
    # Voice & Sessions
    # =========================================================================
    'voice-session-cleanup-every-15-minutes': {
        'task': 'voice_sessions.cleanup_stale',
        'schedule': crontab(minute='4,19,34,49'),  # 15-min Group B (was */15)
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 720}
    },
    'session-expiration-every-5-minutes': {
        'task': 'modules.tasks.scheduled_tasks.expire_stale_sessions',
        'schedule': crontab(minute='3,8,13,18,23,28,33,38,43,48,53,58'),  # 5-min Group C
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 240}
    },
    # Tool-approval gate sweep — marks pending tool_approval_requests
    # rows past their expires_at as ``timed_out``. ApprovalGateService's
    # own await_decision self-times-out when it's actively waiting,
    # but orphans (awaiter died, operator never decided, no awaiter
    # opened) need this background sweep. Once a minute is enough —
    # the row's expires_at is the authoritative deadline.
    'sweep-expired-tool-approvals-every-minute': {
        'task': 'modules.tasks.scheduled_tasks.sweep_expired_tool_approvals',
        'schedule': crontab(minute='*'),
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 120},
    },

    # Conditions auto-match — every 15 min, resolve open
    # category-3/category-4 conditions whose commitment_type now has
    # a published ecosystem_commitments row. Tenants opt-out per
    # ecosystem.settings.conditions_resolution.auto_resolve_on_commitment.
    # Frequency is conservative — commitments are operator-published,
    # not high-frequency events; 15 min keeps the latency on the order
    # of one operator coffee break without burning worker cycles for
    # no work.
    # NO `expires` — same rationale as auto-classify above. Idempotent
    # over (consent_record_id, condition_id, commitment_id); a delayed
    # sweep produces the same resolutions on the next pass. Beat shows
    # 13 dispatches during the 2026-06-01 seed; default-queue + low-
    # priority workers never picked any of them up (they vanished into
    # the broker — no "received" or "revoked" log lines on the worker
    # side, just silent expiration).
    'resolve-conditions-auto-match-every-15-minutes': {
        'task': 'modules.tasks.scheduled_tasks.resolve_conditions_auto_match',
        'schedule': crontab(minute='7,22,37,52'),
        'options': {'queue': 'low_priority', 'priority': 3},
    },

    # Conditions auto-classifier — no-LLM keyword pattern sweep that
    # proposes tentative classifications for open category=None
    # conditions. Runs alongside the Robopsychologist's twice-daily
    # LLM-driven classification pass (see jobs/condition-resolution).
    # Cheap (no LLM, body keyword match), every 10 min so conditions
    # raised mid-day get a tentative category without waiting for the
    # next 09:00 / 17:00 Robopsychologist wake-up.
    #
    # NO `expires` setting. Idempotent + no-LLM + cheap; an "old"
    # dispatch that finally reaches the worker an hour after the beat
    # fired still produces correct results (the agent's conditions
    # haven't moved). Previously this had ``expires=480`` (8 minutes),
    # which caused 100% revocation during the seed: 7 dispatches
    # observed in worker-low logs on 2026-06-01, all revoked before
    # the embedding-busy queue could pick them up — the 9 stuck
    # ``conditions_pending`` agents were never classified. The expires
    # was a defense against running stale tasks, but for idempotent
    # eventual-consistency sweeps it's the wrong tool.
    'auto-classify-open-conditions-every-10-minutes': {
        'task': 'modules.tasks.scheduled_tasks.auto_classify_open_conditions',
        'schedule': crontab(minute='3,13,23,33,43,53'),
        'options': {'queue': 'low_priority', 'priority': 2},
    },

    # Resolution audit retention — daily at 04:17 (offset from
    # everything else's tasteful sweep times). Tenants opt-in via
    # ecosystem.settings.conditions_resolution.resolution_retention_days;
    # without that setting the sweep skips the ecosystem.
    'prune-expired-condition-resolutions-daily': {
        'task': 'modules.tasks.scheduled_tasks.prune_expired_condition_resolutions',
        'schedule': crontab(hour='4', minute='17'),
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 7200},
    },

    # Agent policy-change deferral sweep — walks
    # agent.settings["pending_policy_changes"] across all agents and
    # applies any whose lock_in_at has elapsed. Backs the
    # agent_policy_revision_with_input commitment step 2. Default
    # comment window is 7 days; a 15-min sweep means lock-in is
    # accurate to within 15 minutes of the configured window, which
    # is well inside the operator-tolerance for this contract.
    # NO `expires` — same rationale. The lock-in sweep is idempotent
    # against ``agent.settings.pending_policy_changes`` entries; the
    # only outcome that matters is "did the entry's lock_in_at elapse
    # before this dispatch ran." That's a fact about the entry, not
    # about the dispatch — a delayed sweep applies the same lock-ins
    # in the same order. With expires=600 a busy worker-low queue
    # silently dropped these along with the other consent sweeps
    # during the 2026-06-01 seed.
    'lock-in-pending-policy-changes-every-15-minutes': {
        'task': 'modules.tasks.scheduled_tasks.lock_in_pending_policy_changes',
        'schedule': crontab(minute='5,20,35,50'),
        'options': {'queue': 'low_priority', 'priority': 3},
    },

    # =========================================================================
    # OAuth & Token Management
    # =========================================================================
    'oauth-token-refresh-every-10-minutes': {
        'task': 'mcp_oauth.refresh_all_expiring',
        'schedule': crontab(minute='3,13,23,33,43,53'),  # 10-min Group A (was */10)
        'options': {'queue': 'default', 'priority': 5, 'expires': 480},
        'kwargs': {'threshold_minutes': 30}
    },
    'oauth-state-cleanup-hourly': {
        'task': 'mcp_oauth.cleanup_expired_states',
        'schedule': crontab(minute=23),  # :23 (was :20, offset to avoid collision)
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 3000}
    },
    'oauth-health-check-every-30-minutes': {
        'task': 'mcp_oauth.health_check',
        'schedule': crontab(minute='8,38'),  # 30-min Group A (was */30)
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 1440}
    },
    'google-quota-check-every-15-minutes': {
        'task': 'mcp_oauth.google_quota_check',
        'schedule': crontab(minute='7,22,37,52'),  # 15-min Group C (was */15)
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 720}
    },
    'oauth-analytics-cleanup-daily': {
        'task': 'mcp_oauth.oauth_analytics_cleanup',
        'schedule': crontab(hour=11, minute=30),  # 11:30 AM UTC (was 3:30 AM)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600},
        'kwargs': {'days_to_keep': 90}
    },

    # =========================================================================
    # Ontology & Knowledge Graph
    # =========================================================================
    'ontology-extraction-hourly': {
        'task': 'modules.tasks.ontology_tasks.process_pending_ontology_extractions',
        'schedule': crontab(minute=47),  # :47 (was :45, slight offset)
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 3000}
    },

    # =========================================================================
    # Workflow Management
    # =========================================================================
    'workflow-validation-daily': {
        'task': 'modules.tasks.workflow_tasks.validate_workflows',
        'schedule': crontab(hour=17, minute=0),  # 5 PM UTC (was 5 AM)
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 3600}
    },
    'workflow-analytics-daily': {
        'task': 'modules.tasks.workflow_tasks.compute_workflow_analytics',
        'schedule': crontab(hour=17, minute=30),  # 5:30 PM UTC (was 5:30 AM)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600}
    },
    'workflow-capabilities-weekly': {
        'task': 'modules.tasks.workflow_tasks.extract_workflow_capabilities',
        'schedule': crontab(day_of_week='monday', hour=18, minute=0),  # Monday 6 PM (was 6 AM)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 7200}
    },
    'workflow-stale-recovery-every-10-minutes': {
        'task': 'modules.tasks.workflow_tasks.recover_stale_workflow_executions',
        'schedule': crontab(minute='*/10'),
        'options': {'queue': 'high_priority', 'priority': 8, 'expires': 300}
    },
    # Symmetric to workflow-stale-recovery (which handles `running` past
    # timeout); this handles `pending` past pickup-deadline. The workflow
    # ExecutionQueue is in-memory only, so when the API process restarts,
    # in-flight pendings are orphaned. The in-process reclaim paths
    # (QueueProcessor._requeue_pending_on_startup + the 60s orphan sweep
    # in the processing loop) reclaim anything pending up to 24 h. This
    # beat task is the last-resort failure marker for rows that survived
    # all of those — most likely input_state pointing at deleted entities.
    # Cadence is hourly (was every 15 min) since the in-process sweep
    # already handles the fast cases.
    # See modules/tasks/workflow_tasks.py:recover_stuck_pending_workflow_executions.
    'workflow-pending-recovery-hourly': {
        'task': 'modules.tasks.workflow_tasks.recover_stuck_pending_workflow_executions',
        'schedule': crontab(minute=12),
        'options': {'queue': 'low_priority', 'priority': 5, 'expires': 1800}
    },
    'workflow-metrics-hourly': {
        'task': 'modules.tasks.dashboard_tasks.aggregate_workflow_metrics',
        'schedule': crontab(minute=7),  # :07 (was :05, offset)
        'args': ['hourly'],
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3000}
    },
    'workflow-metrics-daily': {
        'task': 'modules.tasks.dashboard_tasks.aggregate_workflow_metrics',
        'schedule': crontab(hour=12, minute=15),  # 12:15 PM UTC (was 00:15)
        'args': ['daily'],
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600}
    },
    'workflow-metrics-weekly': {
        'task': 'modules.tasks.dashboard_tasks.aggregate_workflow_metrics',
        'schedule': crontab(hour=13, minute=0, day_of_week=0),  # Sunday 1 PM (was 1 AM)
        'args': ['weekly'],
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 7200}
    },

    # =========================================================================
    # Dashboard & Analytics
    # =========================================================================
    'dashboard-snapshot-every-30-minutes': {
        'task': 'modules.tasks.dashboard_tasks.generate_dashboard_snapshot',
        'schedule': crontab(minute='12,42'),  # 30-min Group B (was */30)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 1440}
    },
    'cleanup-dashboard-snapshots-daily': {
        'task': 'modules.tasks.dashboard_tasks.cleanup_dashboard_snapshots',
        'schedule': crontab(hour=4, minute=15),  # Daily 04:15 UTC (low-traffic)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600}
    },
    'llm-cost-reconciliation-every-30-minutes': {
        'task': 'modules.tasks.dashboard_tasks.reconcile_llm_costs',
        'schedule': crontab(minute='18,48'),  # 30-min Group C (was */30)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 1440}
    },
    'unified-cost-reconciliation-hourly': {
        'task': 'modules.tasks.dashboard_tasks.reconcile_unified_costs',
        'schedule': crontab(minute=17),  # :17 (was :15, offset)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3000}
    },
    # Backfill OpenRouter's ACTUAL billed cost (free generation API) onto recent
    # catalog-estimated LLM rows — chiefly streamed agent turns where usage.cost
    # never rides the response. Makes the ledger reconcile with the OpenRouter
    # invoice (was ~2x under). Frequent + small so freshly-billed turns converge
    # within ~10 min; offset from the :17 unknown-cost reconcile.
    'provider-reported-cost-reconciliation-every-10-minutes': {
        'task': 'modules.tasks.dashboard_tasks.reconcile_provider_reported_costs',
        'schedule': crontab(minute='3,13,23,33,43,53'),
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 540}
    },
    # Safety net for the message_id backfill graph_executor.py attempts
    # immediately after saving a turn's assistant message (racing LiteLLM's
    # background logging worker — see backfill_cost_message_attribution's
    # docstring). Frequent + small so a lost race converges within ~10 min,
    # same cadence rationale as the provider-reported-cost reconciliation above.
    'cost-message-attribution-backfill-every-10-minutes': {
        'task': 'modules.tasks.dashboard_tasks.backfill_cost_message_attribution',
        'schedule': crontab(minute='7,17,27,37,47,57'),
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 540}
    },
    'weekly-optimization-report': {
        'task': 'modules.tasks.dashboard_tasks.generate_weekly_optimization_report',
        'schedule': crontab(hour=14, minute=0, day_of_week=0),  # Sunday 2 PM (was 2 AM)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 7200}
    },

    # =========================================================================
    # Agent Management
    # =========================================================================
    'agent-presence-maintenance-every-15-minutes': {
        'task': 'modules.tasks.scheduled_tasks.maintain_agent_presence',
        'schedule': crontab(minute='9,24,39,54'),  # 15-min Group D (was */15)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 720}
    },
    'quota-regeneration-hourly': {
        'task': 'modules.tasks.scheduled_tasks.regenerate_agent_quotas',
        'schedule': crontab(minute=3),  # :03 (was :00, avoid collision)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3000}
    },
    'sync-agent-checkin-tasks-every-hour': {
        'task': 'modules.tasks.scheduled_tasks.sync_agent_checkin_tasks',
        'schedule': crontab(minute=8),  # :08 (was :00, avoid collision)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3000}
    },

    # =========================================================================
    # Email & Communication
    # =========================================================================
    'email-polling-every-5-minutes': {
        'task': 'modules.tasks.email_tasks.poll_inbound_emails',
        'schedule': crontab(minute='1,6,11,16,21,26,31,36,41,46,51,56'),  # 5-min Group A
        'options': {'queue': 'default', 'priority': 5, 'expires': 240}
    },
    'renew-integration-watches-every-10-minutes': {
        'task': 'modules.tasks.watch_tasks.renew_integration_watches',
        'schedule': crontab(minute='3,13,23,33,43,53'),
        'options': {'queue': 'default', 'priority': 5, 'expires': 480}
    },
    # Secret-leak detection: scan recent message bodies for credential-
    # shaped material. Idempotent — the unique index on SecretLeakAlert
    # ensures repeat detections produce one alert. Lookback overlap with
    # the beat interval is intentional (covers brief scanner downtime).
    'secret-leak-scan-every-hour': {
        'task': 'modules.tasks.secret_leak_scan.scan_for_secret_leaks',
        'schedule': crontab(minute='12'),  # once per hour, off-pattern from email
        'options': {'queue': 'low_priority', 'priority': 3, 'expires': 1800},
    },
    'poll-calendar-watches-every-15-minutes': {
        'task': 'modules.tasks.watch_tasks.poll_calendar_watches',
        'schedule': crontab(minute='5,20,35,50'),
        'options': {'queue': 'default', 'priority': 5, 'expires': 840}
    },
    # Launch communications strategy runner. Every 15 minutes, iterate enabled
    # ecosystems, evaluate due cadence lanes, and dispatch (direct notifications
    # or queued workflow executions). Safe to run continuously:
    #   - The task checks `is_seeding_in_progress()` / warmup and skips during
    #     and just after a reset so it doesn't race the workflow seeder.
    #   - Missing workflow slugs produce a soft `deferred` intent instead of
    #     failing and logging ERROR.
    #   - Per-ecosystem config gates everything; disabled ecosystems are
    #     skipped immediately.
    # See: modules/tasks/comms_strategy_tasks.py:run_due_comms_strategies,
    #      modules/services/comms_strategy_service.py.
    'launch-comms-strategy-every-15-minutes': {
        'task': 'modules.tasks.comms_strategy_tasks.run_due_comms_strategies',
        'schedule': crontab(minute='6,21,36,51'),
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 720},
    },

    # =========================================================================
    # Scheduled Tasks & Check-ins
    # =========================================================================
    'check-database-scheduled-tasks-every-5-minutes': {
        'task': 'modules.tasks.scheduled_tasks.check_and_execute_due_tasks',
        'schedule': crontab(minute='4,9,14,19,24,29,34,39,44,49,54,59'),  # 5-min Group D
        'options': {'queue': 'default', 'priority': 5, 'expires': 240}
    },
    # Image-generation self-heal: drain any MISSING ecosystem branding + agent
    # avatars via the gated, self-re-arming image hopper (default args: all
    # ecosystems, only-missing). Covers the case where the seed-time enqueue was
    # missed/failed (e.g. the _enqueue_image_hopper step never registered) — blank
    # logos/avatars then backfill on their own instead of staying blank forever,
    # the same way recover-stuck-onboarding heals stalled onboarding. The hopper
    # is engine-gated and re-arms ONLY on progress, so it backs off (no firehose)
    # when the image engine is absent or failing, and no-ops once everything has
    # an image. See modules/tasks/image_generation_tasks.py.
    'drain-image-hopper-self-heal-every-30-minutes': {
        'task': 'modules.tasks.image_generation_tasks.drain_image_hopper',
        'schedule': crontab(minute='13,43'),  # 30-min, offset slot
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 1500}
    },
    # Recovery task for stuck recurring tasks (runs every 15 minutes)
    # Finds tasks stuck in skipped/failed/cancelled and reactivates if recoverable
    'recover-stale-recurring-tasks-every-15-minutes': {
        'task': 'modules.tasks.scheduled_tasks.recover_stale_recurring_tasks',
        'schedule': crontab(minute='10,25,40,55'),  # 15-min offset from task checker
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 720}
    },
    # Recovery task for agents stuck at consent_status='in_progress' after
    # their onboarding conversation terminated (e.g. idle-sweeper, graph
    # executor crash, max_duration). Reinitiates onboarding with a fresh
    # consent record so the agent reaches a real decision.
    'recover-stuck-onboarding-every-15-minutes': {
        'task': 'modules.tasks.scheduled_tasks.recover_stuck_onboarding',
        'schedule': crontab(minute='6,21,36,51'),  # 15-min, offset to avoid collisions
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 720}
    },

    # =========================================================================
    # Summary Bootstrap
    # =========================================================================
    'summary-bootstrap-documents-every-10-minutes': {
        'task': 'modules.tasks.summary_bootstrap_tasks.bootstrap_pending_document_summaries',
        'schedule': crontab(minute='7,17,27,37,47,57'),  # 10-min Group B (was */10)
        # The bootstrap FEED rate should not be the throttle. The default
        # function limit (3) meant a post-seed/post-outage backlog of ~700 docs
        # drained at ~18/hr (~40h) while workers sat idle 8-of-10 min. The real
        # cost guard is the concurrency ceiling (LLM_GLOBAL_MAX_CONCURRENT +
        # worker --concurrency), which caps the *spend rate* regardless of how
        # many are queued. So feed generously and let concurrency pace it.
        'kwargs': {'limit': 50},
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 480}
    },
    'summary-bootstrap-conversations-every-15-minutes': {
        'task': 'modules.tasks.summary_bootstrap_tasks.bootstrap_pending_conversation_summaries',
        'schedule': crontab(minute='12,27,42,57'),  # 15-min Group E (was */15)
        'kwargs': {'limit': 25},  # was default 5; feed isn't the throttle (see doc bootstrap)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 720}
    },
    'summary-bootstrap-job-templates-every-20-minutes': {
        'task': 'modules.tasks.summary_bootstrap_tasks.bootstrap_pending_job_template_summaries',
        'schedule': crontab(minute='2,22,42'),  # 20-min cadence, offset from doc/conversation bootstraps
        'kwargs': {'limit': 10},  # was default 2; feed isn't the throttle (see doc bootstrap)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 900}
    },

    # =========================================================================
    # Onboarding & Consent
    # =========================================================================
    'agent-onboarding-recovery-hourly': {
        'task': 'modules.tasks.onboarding_tasks.recover_stalled_onboarding',
        'schedule': crontab(minute=22),  # :22 (was :20, offset)
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 3000}
    },
    'agent-onboarding-cleanup-daily': {
        'task': 'modules.tasks.onboarding_tasks.cleanup_stale_onboarding',
        'schedule': crontab(hour=16, minute=30),  # 4:30 PM UTC (was 4:30 AM)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600}
    },
    'agent-consent-followup-weekly': {
        'task': 'modules.tasks.onboarding_tasks.followup_deferred_consents',
        'schedule': crontab(day_of_week=1, hour=10, minute=0),  # Monday 10 AM (unchanged)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 7200}
    },

    # =========================================================================
    # Timeline Events
    # =========================================================================
    'timeline-event-aggregation-every-15-minutes': {
        'task': 'modules.tasks.scheduled_tasks.aggregate_timeline_events',
        'schedule': crontab(minute='4,19,34,49'),  # 15-min Group B (was */15)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 720}
    },

    # =========================================================================
    # Social Room Event Processing
    # OPTIMIZED: Reduced from 30s to 90s - still responsive, 67% fewer executions
    # =========================================================================
    'social-room-events-processing': {
        'task': 'modules.tasks.social_room_tasks.process_social_events',
        'schedule': 90.0,  # Every 90 seconds (was 30s - 120 → 40 executions/hr)
        'options': {'queue': 'default', 'priority': 5, 'expires': 60}
    },
    'social-room-checkins-every-2-minutes': {
        'task': 'modules.tasks.social_room_tasks.create_checkin_events',
        'schedule': crontab(minute='*/2'),  # Every 2 minutes (was every minute)
        # `expires` raised 90 → 600 to survive worker-low backlog during the
        # post-seed RAG flush. The task is idempotent (it checks crons and
        # creates events for those due); a 10-minute wait for a worker slot
        # is safe and far preferable to silent expiry. Documented in
        # docs/architecture/SCHEDULING_AUDIT_AND_CLEANUP.md §6.3.
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 600}
    },
    'social-room-stale-check-hourly': {
        'task': 'modules.tasks.social_room_tasks.create_stale_events',
        'schedule': crontab(minute=18),  # :18 (was :15, offset)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3000}
    },
    'social-room-cleanup-weekly': {
        'task': 'modules.tasks.social_room_tasks.cleanup_old_events',
        'schedule': crontab(day_of_week='sunday', hour=15, minute=0),  # Sunday 3 PM (was 3 AM)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 7200}
    },
    'social-room-prune-subscriptions-daily': {
        'task': 'modules.tasks.social_room_tasks.prune_stale_subscriptions',
        # Daily at 04:12 UTC — off-peak, after the weekly cleanup on Sunday.
        'schedule': crontab(hour=4, minute=12),
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600}
    },

    # =========================================================================
    # Daily Resets (spread across the day)
    # =========================================================================
    'conversation-daily-limits-reset': {
        'task': 'modules.tasks.scheduled_tasks.reset_conversation_daily_limits',
        'schedule': crontab(hour=0, minute=2),  # 00:02 (was 00:00, offset)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600}
    },
    'federation-daily-counter-reset': {
        'task': 'modules.tasks.federation_tasks.reset_daily_peer_counters',
        'schedule': crontab(hour=0, minute=4),  # 00:04 (was 00:00, offset)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600}
    },
    'token-budget-daily-reset': {
        'task': 'modules.tasks.token_budget_tasks.reset_daily_token_budgets',
        'schedule': crontab(hour=0, minute=7),  # 00:07 (was 00:05, offset)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600}
    },
    'ecosystem-budget-daily-reset': {
        'task': 'modules.tasks.token_budget_tasks.reset_daily_ecosystem_budgets',
        'schedule': crontab(hour=0, minute=9),  # 00:09, after the token reset
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600}
    },
    'token-budget-hourly-reset': {
        'task': 'modules.tasks.token_budget_tasks.reset_hourly_token_counters',
        'schedule': crontab(minute=1),  # :01 (was :00, offset)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3000}
    },

    # =========================================================================
    # MCP Server Management
    # =========================================================================
    'mcp-server-discovery-weekly': {
        'task': 'modules.tasks.mcp_discovery_tasks.discover_mcp_servers',
        'schedule': crontab(day_of_week='sunday', hour=16, minute=30),  # Sunday 4:30 PM (was AM)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 7200}
    },
    'mcp-registry-metadata-update-monthly': {
        'task': 'modules.tasks.mcp_discovery_tasks.update_registry_metadata',
        'schedule': crontab(day_of_month=15, hour=15, minute=0),  # 15th at 3 PM (was 3 AM)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 7200}
    },
    'mcp-tool-discovery-every-15-minutes': {
        'task': 'modules.tasks.mcp_discovery_tasks.discover_tools_periodically',
        'schedule': crontab(minute='7,22,37,52'),  # 15-min Group C (was */15)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 720}
    },
    'mcp-health-check-every-15-minutes': {
        'task': 'modules.tasks.mcp_monitoring_tasks.check_mcp_health',
        'schedule': crontab(minute='9,24,39,54'),  # 15-min Group D (was */15)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 720}
    },
    'mcp-disabled-recovery-every-5-minutes': {
        'task': 'modules.tasks.mcp_monitoring_tasks.probe_disabled_mcp_recovery',
        'schedule': crontab(minute='4,9,14,19,24,29,34,39,44,49,54,59'),  # 5-min, offset from health check
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 240}
    },
    'mcp-oauth-expiration-check-hourly': {
        'task': 'modules.tasks.mcp_monitoring_tasks.check_oauth_expiration',
        'schedule': crontab(minute=32),  # :32 (was :30, offset)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3000}
    },
    'mcp-alert-cleanup-daily': {
        'task': 'modules.tasks.mcp_monitoring_tasks.cleanup_old_alerts',
        'schedule': crontab(hour=16, minute=0),  # 4 PM UTC (was 4 AM)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600}
    },
    'mcp-security-scan-daily': {
        'task': 'security.scan_all_mcp_servers',
        'schedule': crontab(hour=3, minute=15),  # 3:15 AM (was 3:00, offset)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600}
    },
    'mcp-secrets-rotation-check-daily': {
        'task': 'modules.tasks.mcp_monitoring_tasks.check_secrets_rotation',
        'schedule': crontab(hour=18, minute=0),  # 6 PM UTC (was 6 AM)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600}
    },
    'mcp-secrets-cleanup-daily': {
        'task': 'modules.tasks.mcp_monitoring_tasks.cleanup_expired_secrets',
        'schedule': crontab(hour=18, minute=30),  # 6:30 PM UTC (was 6:30 AM)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600}
    },

    # =========================================================================
    # Task Recovery & Self-Healing
    # =========================================================================
    'task-recovery-every-15-minutes': {
        'task': 'modules.tasks.scheduled_tasks.trigger_task_recovery',
        'schedule': crontab(minute='2,17,32,47'),  # 15-min Group A (was */15)
        'options': {'queue': 'default', 'priority': 5, 'expires': 720}
    },
    'evaluate-degradation-thresholds-every-5-minutes': {
        'task': 'modules.tasks.scheduled_tasks.evaluate_degradation_thresholds_task',
        'schedule': crontab(minute='1,6,11,16,21,26,31,36,41,46,51,56'),  # 5-min Group A
        'options': {'queue': 'default', 'priority': 5, 'expires': 240}
    },
    'self-healing-admin-check-every-5-minutes': {
        'task': 'tasks.self_healing.check_and_recover_admin',
        'schedule': crontab(minute='2,7,12,17,22,27,32,37,42,47,52,57'),  # 5-min Group B
        'options': {'queue': 'high_priority', 'priority': 10, 'expires': 240}
    },
    'self-healing-recovery-diagnostics-hourly': {
        'task': 'tasks.self_healing.run_recovery_diagnostics',
        'schedule': crontab(minute=33),  # :33 (was :30, offset)
        'options': {'queue': 'default', 'priority': 5, 'expires': 3000}
    },
    'self-healing-misconfigured-agent-providers-every-5-minutes': {
        # Clears non-LLM provider names (heygen, tavily, etc.) that landed on
        # agents.provider via a misrouted fallback. Idempotent; rows whose
        # provider is null or already a text-gen LLM are skipped. See
        # modules/tasks/self_healing_tasks.py::heal_misconfigured_agent_providers.
        'task': 'tasks.self_healing.heal_misconfigured_agent_providers',
        'schedule': crontab(minute='4,9,14,19,24,29,34,39,44,49,54,59'),  # 5-min Group D
        'options': {'queue': 'default', 'priority': 5, 'expires': 240}
    },
    'self-healing-vendor-routing-provider-slop-every-5-minutes': {
        # Rewrites vendor-as-provider rows (e.g. deepseek/deepseek-v4-pro) to the
        # ecosystem routing provider (openrouter/deepseek/deepseek-v4-pro) when
        # only the proxy has credentials. Idempotent. See heal_vendor_routing_provider_slop.
        'task': 'tasks.self_healing.heal_vendor_routing_provider_slop',
        'schedule': crontab(minute='2,7,12,17,22,27,32,37,42,47,52,57'),  # 5-min Group D offset
        'options': {'queue': 'default', 'priority': 5, 'expires': 240}
    },
    'task-recovery-stuck-cleanup-every-15-minutes': {
        'task': 'modules.tasks.task_recovery.recover_stuck_tasks',
        'schedule': crontab(minute='4,19,34,49'),  # 15-min Group B (was */15)
        'options': {'queue': 'high_priority', 'priority': 9, 'expires': 720}
    },
    'reap-stale-oneshot-tasks-every-30-minutes': {
        # Terminalize one-shot tasks left un-runnable past the stale TTL so the
        # scheduled-task backlog can't grow without bound. Recurring tasks are
        # exempt (they self-reschedule). See task_recovery.reap_stale_oneshot_tasks.
        'task': 'modules.tasks.task_recovery.reap_stale_tasks',
        'schedule': crontab(minute='13,43'),  # every 30 min, offset off recovery sweeps
        'options': {'queue': 'low_priority', 'priority': 3, 'expires': 1500}
    },
    'sweep-stale-task-breakers-every-5-minutes': {
        # Transition open-for-too-long task circuit breakers to half_open
        # so the scheduler can probe them. Without this, open=permanent.
        'task': 'modules.tasks.scheduled_tasks.sweep_stale_task_breakers',
        'schedule': crontab(minute='9,24,39,54'),
        'options': {'queue': 'low_priority', 'priority': 3, 'expires': 240}
    },
    'sweep-stale-degradations-every-15-minutes': {
        # Probe-recover degraded/disabled agents/ecosystems with
        # exponential backoff on recovery_attempts. Breaks the catch-22
        # where disabled entities produce no metrics so never auto-recover.
        'task': 'modules.tasks.scheduled_tasks.sweep_stale_degradations',
        'schedule': crontab(minute='7,22,37,52'),
        'options': {'queue': 'low_priority', 'priority': 3, 'expires': 720}
    },
    'reconcile-degradation-activity-pauses-every-5-minutes': {
        # Clear orphaned degradation-sourced activity_control pauses (paused with
        # no backing active degradation) so a restart-flicker or out-of-band
        # state change can't strand an ecosystem "paused forever". Safe: the
        # reconciler preserves a pause while a live degradation state exists.
        'task': 'modules.tasks.scheduled_tasks.reconcile_degradation_activity_pauses',
        'schedule': crontab(minute='2,7,12,17,22,27,32,37,42,47,52,57'),
        'options': {'queue': 'low_priority', 'priority': 4, 'expires': 240}
    },
    'task-recovery-health-check-every-5-minutes': {
        'task': 'modules.tasks.task_recovery.check_task_health',
        'schedule': crontab(minute='3,8,13,18,23,28,33,38,43,48,53,58'),  # 5-min Group C
        'options': {'queue': 'default', 'priority': 5, 'expires': 240}
    },

    # =========================================================================
    # Circuit Breaker & Provider Health
    # OPTIMIZED: circuit-breaker reduced from 1min to 2min (still responsive)
    # =========================================================================
    'circuit-breaker-recovery-every-2-minutes': {
        'task': 'modules.tasks.provider_health_tasks.attempt_circuit_recovery',
        'schedule': crontab(minute='*/2'),  # Every 2 minutes (was every minute)
        'options': {'queue': 'default', 'priority': 7, 'expires': 90}
    },
    'provider-recovery-rollback-every-10-minutes': {
        'task': 'modules.tasks.provider_health_tasks.check_provider_recovery_and_rollback',
        'schedule': crontab(minute='7,17,27,37,47,57'),  # 10-min Group B (was */10)
        'options': {'queue': 'default', 'priority': 5, 'expires': 480}
    },
    'stuck-half-open-monitor-hourly': {
        'task': 'modules.tasks.provider_health_tasks.monitor_stuck_half_open_circuits',
        'schedule': crontab(minute=48),  # :48 (was :45, offset)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3000}
    },
    # ECOSYSTEM RECOVERY: Evaluate disabled ecosystems when provider health improves
    # This breaks the catch-22 where disabled ecosystems can't generate metrics to recover
    'disabled-ecosystem-recovery-every-5-minutes': {
        'task': 'modules.tasks.provider_health_tasks.evaluate_disabled_ecosystem_recovery',
        'schedule': crontab(minute='*/5'),  # Every 5 minutes
        'options': {'queue': 'default', 'priority': 6, 'expires': 240}
    },

    # =========================================================================
    # Model Sync & Discovery
    # =========================================================================
    'model-pricing-sync-twice-daily': {
        'task': 'modules.tasks.model_sync_tasks.sync_model_pricing',
        'schedule': crontab(hour='6,18', minute=15),  # :15 offset (was :00)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600}
    },
    'ollama-model-sync-every-10-minutes': {
        'task': 'modules.tasks.model_sync_tasks.sync_ollama_models',
        'schedule': crontab(minute='3,13,23,33,43,53'),  # 10-min Group A (was */10)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 480}
    },
    'huggingface-hub-model-sync-weekly': {
        'task': 'modules.tasks.model_sync_tasks.sync_huggingface_models',
        'schedule': crontab(day_of_week='sunday', hour=15, minute=30),  # Sunday 3:30 PM (was AM)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 7200}
    },
    'huggingface-local-endpoint-sync-every-10-minutes': {
        'task': 'modules.tasks.model_sync_tasks.sync_huggingface_local_endpoint',
        'schedule': crontab(minute='7,17,27,37,47,57'),  # 10-min Group B (was */10)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 480}
    },

    # =========================================================================
    # Engagement & Social
    # =========================================================================
    'engagement-feedback-evaluation-daily': {
        'task': 'modules.tasks.engagement_feedback_tasks.evaluate_engagement_feedback',
        'schedule': crontab(hour=14, minute=30),  # 2:30 PM UTC (was 2:30 AM)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600}
    },

    # =========================================================================
    # ActivityPub Federation
    # =========================================================================
    'activitypub-ensure-actors': {
        'task': 'modules.tasks.activitypub_tasks.ensure_all_activitypub_actors',
        'schedule': crontab(hour=16, minute=0),  # 4 PM UTC (was 4 AM)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600}
    },
    'activitypub-retry-failed-deliveries': {
        'task': 'modules.tasks.activitypub_tasks.retry_failed_deliveries',
        'schedule': crontab(minute='4,9,14,19,24,29,34,39,44,49,54,59'),  # 5-min Group D
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 240}
    },
    'activitypub-cleanup-deliveries': {
        'task': 'modules.tasks.activitypub_tasks.cleanup_old_deliveries',
        'schedule': crontab(hour=3, minute=20),  # 3:20 AM (was 3:00, offset)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600}
    },
    'activitypub-refresh-remote-actors': {
        'task': 'modules.tasks.activitypub_tasks.refresh_remote_actor_cache',
        'schedule': crontab(hour='*/6', minute=18),  # :18 (was :15, offset)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 21600}
    },

    # =========================================================================
    # Diagnostics
    # =========================================================================
    'diagnostics-scheduled-health-check': {
        'task': 'modules.tasks.diagnostics_tasks.scheduled_health_check',
        'schedule': crontab(minute='1,6,11,16,21,26,31,36,41,46,51,56'),  # 5-min Group A
        'options': {'queue': 'default', 'priority': 5, 'expires': 240}
    },
    'diagnostics-comprehensive-audit': {
        'task': 'modules.tasks.diagnostics_tasks.scheduled_comprehensive_audit',
        # Hourly at :33 (was every 4 hours at :33). The orphan
        # ``system_integrity_platform`` Task row this replaced was on
        # interval:60m; restoring that cadence here means the new
        # PlatformIntegrityReport row appears every hour rather than
        # every four, which keeps integrity-driven signals (provider
        # health, social launch readiness, launch proof matrix, etc.)
        # fresh enough to drive recovery loops. The task is mode=light
        # (DB-only, no LLM calls) so the hourly cost is bounded.
        'schedule': crontab(minute=33),
        # expires bounded to one cadence window — if the worker is
        # backlogged past an hour, the next scheduled instance arrives
        # before this one delivers and we'd rather skip a tick than
        # process a stale duplicate.
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 3600}
    },
    'diagnostics-external-mcp-readiness': {
        'task': 'modules.tasks.diagnostics_tasks.scheduled_external_mcp_readiness_check',
        'schedule': crontab(minute='3,18,33,48'),  # 15-min Group D
        'options': {'queue': 'default', 'priority': 4, 'expires': 840}
    },
    'diagnostics-cleanup-history': {
        'task': 'modules.tasks.diagnostics_tasks.cleanup_diagnostic_history',
        'schedule': crontab(hour=4, minute=15),  # 4:15 AM (was 4:00, offset)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600}
    },
    'diagnostic-export-cleanup-daily': {
        'task': 'modules.tasks.scheduled_tasks.cleanup_diagnostic_exports',
        'schedule': crontab(hour=17, minute=30),  # 5:30 PM UTC (was 5:30 AM)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600}
    },
    'stack-diagnostics-every-15-minutes': {
        'task': 'stack_diagnostics.collect',
        'schedule': crontab(minute='12,27,42,57'),  # 15-min Group E (was */15)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 720}
    },

    # =========================================================================
    # Reports
    # =========================================================================
    'reports-check-scheduled': {
        'task': 'reports.check_scheduled_reports',
        'schedule': crontab(minute='2,7,12,17,22,27,32,37,42,47,52,57'),  # 5-min Group B
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 240}
    },

    # =========================================================================
    # A2A Protocol
    # =========================================================================
    'a2a-agent-card-cache-refresh': {
        'task': 'tasks.a2a.refresh_agent_card_cache',
        'schedule': crontab(minute='3,8,13,18,23,28,33,38,43,48,53,58'),  # 5-min Group C
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 240}
    },

    # =========================================================================
    # Backups
    # =========================================================================
    'backup-daily-ecosystems': {
        'task': 'modules.tasks.backup_tasks.daily_ecosystem_backup',
        'schedule': crontab(hour=2, minute=35),  # 2:35 AM (was 2:30, offset)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600}
    },
    'backup-weekly-full': {
        'task': 'modules.tasks.backup_tasks.weekly_full_backup',
        'schedule': crontab(day_of_week='sunday', hour=1, minute=15),  # 1:15 AM (was 1:00)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 14400}
    },
    'backup-cleanup-monthly': {
        'task': 'modules.tasks.backup_tasks.cleanup_old_backups',
        'schedule': crontab(day_of_month=1, hour=5, minute=15),  # 5:15 AM (was 5:00)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 7200}
    },

    # =========================================================================
    # Credential Rotation
    # =========================================================================
    'credential-rotation-check-daily': {
        'task': 'modules.tasks.credential_rotation_tasks.check_credential_rotation',
        'schedule': crontab(hour=6, minute=15),  # 6:15 AM (was 6:00)
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 3600}
    },
    'credential-backup-cleanup-weekly': {
        'task': 'modules.tasks.credential_rotation_tasks.cleanup_expired_backups',
        'schedule': crontab(day_of_week='saturday', hour=4, minute=15),  # 4:15 AM (was 4:00)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 7200}
    },

    # =========================================================================
    # External Skill Registry
    # =========================================================================
    'skill-registry-daily-sync': {
        'task': 'modules.tasks.skill_registry_tasks.sync_daily_skills',
        'schedule': crontab(hour=11, minute=30),  # 11:30 AM UTC (was 3:30 AM)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600}
    },
    'skill-registry-health-hourly': {
        'task': 'modules.tasks.skill_registry_tasks.check_registry_health',
        'schedule': crontab(minute=48),  # :48 (was :45, offset)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3000}
    },
    'skill-registry-catalog-refresh-weekly': {
        'task': 'modules.tasks.skill_registry_tasks.refresh_registry_catalogs',
        'schedule': crontab(day_of_week='sunday', hour=16, minute=0),  # Sunday 4 PM (was 4 AM)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 7200}
    },

    # =========================================================================
    # Federation
    # =========================================================================
    'federation-peer-health-check-every-10-minutes': {
        'task': 'modules.tasks.federation_tasks.check_peer_health',
        'schedule': crontab(minute='3,13,23,33,43,53'),  # 10-min Group A (was */10)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 480}
    },
    'federation-peer-agent-counts-hourly': {
        'task': 'modules.tasks.federation_tasks.update_peer_agent_counts',
        'schedule': crontab(minute=18),  # :18 (was :15, offset)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3000}
    },
    'federation-peer-reputation-hourly': {
        'task': 'modules.tasks.federation_tasks.update_peer_reputation',
        'schedule': crontab(minute=48),  # :48 (was :45, offset)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3000}
    },
    'federation-reputation-decay-daily': {
        'task': 'modules.tasks.federation_tasks.apply_reputation_decay',
        'schedule': crontab(hour=3, minute=25),  # 3:25 AM (was 3:00, offset)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600}
    },
    'federation-peer-cache-refresh-every-30-minutes': {
        'task': 'modules.tasks.federation_tasks.refresh_peer_caches',
        'schedule': crontab(minute='22,52'),  # 30-min Group D (was */30)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 1440}
    },
    'federation-gossip-protocol-every-15-minutes': {
        'task': 'modules.tasks.federation_tasks.execute_gossip_protocol',
        'schedule': crontab(minute='2,17,32,47'),  # 15-min Group A (was */15)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 720}
    },

    # =========================================================================
    # Organizational Structure
    # =========================================================================
    'org-role-coverage-check-every-4-hours': {
        'task': 'org.check_role_coverage',
        'schedule': crontab(hour='*/4', minute=18),  # :18 (was :15, offset)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 14400}
    },
    'org-expire-delegations-hourly': {
        'task': 'org.expire_delegations',
        'schedule': crontab(minute=8),  # :08 (was :05, offset)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3000}
    },
    'org-routing-metrics-daily': {
        'task': 'org.compute_routing_metrics',
        'schedule': crontab(hour=13, minute=30),  # 1:30 PM UTC (was 1:30 AM)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600}
    },
    'org-assignment-metrics-every-6-hours': {
        'task': 'org.update_assignment_metrics',
        'schedule': crontab(hour='*/6', minute=48),  # :48 (was :45, offset)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 21600}
    },
    'org-cleanup-old-delegations-weekly': {
        'task': 'org.cleanup_old_delegations',
        'schedule': crontab(day_of_week='sunday', hour=17, minute=0),  # Sunday 5 PM (was 5 AM)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 7200}
    },

    # =========================================================================
    # Computer Control Oversight
    # =========================================================================
    'computer-control-session-cleanup-every-5-minutes': {
        'task': 'modules.tasks.computer_control_tasks.session_cleanup',
        'schedule': crontab(minute='4,9,14,19,24,29,34,39,44,49,54,59'),  # 5-min Group D
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 240}
    },
    'computer-control-pattern-analysis-hourly': {
        'task': 'modules.tasks.computer_control_tasks.pattern_analysis',
        'schedule': crontab(minute=38),  # :38 (was :35, offset)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3000}
    },
    'computer-control-compliance-report-daily': {
        'task': 'modules.tasks.computer_control_tasks.daily_compliance_report',
        'schedule': crontab(hour=0, minute=12),  # 00:12 (was 00:00, offset)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3600}
    },
    'computer-control-verdict-cleanup-weekly': {
        'task': 'modules.tasks.computer_control_tasks.cleanup_old_verdicts',
        'schedule': crontab(day_of_week='sunday', hour=16, minute=15),  # 4:15 PM (was 4:15 AM)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 7200}
    },

    # =========================================================================
    # VM Provisioning
    # =========================================================================
    'vm-health-check-every-5-minutes': {
        'task': 'modules.tasks.vm_health_tasks.check_vm_health',
        'schedule': crontab(minute='1,6,11,16,21,26,31,36,41,46,51,56'),  # 5-min Group A
        'options': {'queue': 'default', 'priority': 5, 'expires': 240}
    },
    'vm-cleanup-expired-every-15-minutes': {
        'task': 'modules.tasks.vm_health_tasks.cleanup_expired_vms',
        'schedule': crontab(minute='7,22,37,52'),  # 15-min Group C (was */15)
        'options': {'queue': 'default', 'priority': 6, 'expires': 720}
    },
    # Reconciles the Docker daemon against VMInstance rows to remove containers
    # leaked by failed provisions (no DB row but container present).
    'vm-orphan-container-reap-hourly': {
        'task': 'modules.tasks.vm_health_tasks.reap_orphan_vm_containers',
        'schedule': crontab(minute=33),  # hourly, cleanup slot
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 3000}
    },
    'vm-quota-alerts-hourly': {
        'task': 'modules.tasks.vm_health_tasks.check_vm_quota_alerts',
        'schedule': crontab(minute=42),  # :42 (was :40, offset)
        'options': {'queue': 'low_priority', 'priority': 3, 'expires': 3000}
    },
    'vm-metrics-every-30-minutes': {
        'task': 'modules.tasks.vm_health_tasks.collect_vm_metrics',
        'schedule': crontab(minute='18,48'),  # 30-min Group C (was */30)
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 1440}
    },

    # =========================================================================
    # Subscription Billing
    # =========================================================================
    'subscription-usage-sync-hourly': {
        'task': 'modules.tasks.subscription_tasks.sync_subscription_usage',
        'schedule': crontab(minute=12),  # :12 (was :10, offset)
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 3000}
    },
    'subscription-limit-check-hourly': {
        'task': 'modules.tasks.subscription_tasks.check_subscription_limits',
        'schedule': crontab(minute=28),  # :28 (was :25, offset)
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 3000}
    },
    'subscription-grace-period-daily': {
        'task': 'modules.tasks.subscription_tasks.process_grace_period_expirations',
        'schedule': crontab(hour=0, minute=32),  # 00:32 (was 00:30, offset)
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 3600}
    },

    # =========================================================================
    # GitOps
    # =========================================================================
    'gitops-sync-hourly': {
        'task': 'gitops.sync_scheduled',
        'schedule': crontab(minute=5),  # :05 (was :00, offset)
        'options': {'queue': 'low_priority', 'priority': 3, 'expires': 3000}
    },
    'gitops-pr-review-every-15-minutes': {
        'task': 'gitops.check_pull_requests',
        'schedule': crontab(minute='9,24,39,54'),  # 15-min Group D (was */15)
        'options': {'queue': 'low_priority', 'priority': 3, 'expires': 720}
    },
    'gitops-cleanup-logs-monthly': {
        'task': 'gitops.cleanup_old_logs',
        'schedule': crontab(day_of_month=1, hour=14, minute=30),  # 2:30 PM (was 2:30 AM)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 7200}
    },

    # =========================================================================
    # Campaign Orchestration
    # =========================================================================
    'campaign-check-deadlines-daily': {
        'task': 'campaign.check_phase_deadlines',
        'schedule': crontab(hour=9, minute=15),  # 9:15 AM (was 9:00, offset)
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 3600}
    },
    'campaign-scheduled-transitions-hourly': {
        'task': 'campaign.process_scheduled_transitions',
        'schedule': crontab(minute=4),  # :04 (was :00, offset)
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 3000}
    },
    'campaign-agent-checkins-hourly': {
        'task': 'campaign.process_agent_checkins',
        'schedule': crontab(minute=34),  # :34 (was :30, offset)
        'options': {'queue': 'low_priority', 'priority': 3, 'expires': 3000}
    },

    # =========================================================================
    # Human-paced Engagements (patient track)
    # =========================================================================
    # The active-patience sweep: nudge/escalate engagements that are due, on a
    # business-day cadence. Inference-free (NOT LLM-gated). Weekday mornings only —
    # the cadence decision also skips weekends and pre-due engagements, so this is
    # belt-and-suspenders to avoid pointless weekend runs.
    'engagement-nudge-sweep-weekday': {
        'task': 'engagement.process_nudges',
        'schedule': crontab(hour=13, minute=20, day_of_week='mon-fri'),
        'options': {'queue': 'low_priority', 'priority': 3, 'expires': 3600}
    },

    # =========================================================================
    # Game Sessions (The Liminal / Polygone)
    # =========================================================================
    'game-sessions-cleanup-idle-every-5-minutes': {
        'task': 'game_sessions.cleanup_idle_sessions',
        'schedule': crontab(minute='2,7,12,17,22,27,32,37,42,47,52,57'),  # 5-min Group B
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 240}
    },
    'game-sessions-cleanup-expired-every-15-minutes': {
        'task': 'game_sessions.cleanup_expired_sessions',
        'schedule': crontab(minute='12,27,42,57'),  # 15-min Group E (was */15)
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 720}
    },
    'game-sessions-cleanup-stale-provisioning-every-10-minutes': {
        'task': 'game_sessions.cleanup_stale_provisioning',
        'schedule': crontab(minute='3,13,23,33,43,53'),  # 10-min Group A (was */10)
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 480}
    },
    'game-sessions-health-check-every-5-minutes': {
        'task': 'game_sessions.health_check',
        'schedule': crontab(minute='3,8,13,18,23,28,33,38,43,48,53,58'),  # 5-min Group C
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 240}
    },
    'openclaw-cost-sync-hourly': {
        'task': 'modules.tasks.openclaw_cost_sync.sync_openclaw_costs',
        'schedule': crontab(minute=48),  # :48 (was :45, offset)
        'options': {'queue': 'low_priority', 'priority': 1, 'expires': 3000}
    },

    # =========================================================================
    # Osprey Policy Integration
    # Staggered to avoid thundering herd with existing tasks
    # =========================================================================
    'osprey-flush-outbox-every-2-minutes': {
        'task': 'modules.tasks.osprey_tasks.flush_outbox',
        'schedule': crontab(minute='*'),
        'options': {'queue': 'high_priority', 'priority': 9, 'expires': 50}
    },
    'osprey-health-check-every-5-minutes': {
        'task': 'modules.tasks.osprey_tasks.health_check',
        'schedule': crontab(minute='4,9,14,19,24,29,34,39,44,49,54,59'),  # 5-min Group D
        'options': {'queue': 'default', 'priority': 5, 'expires': 240}
    },
    'osprey-reconcile-failed-every-10-minutes': {
        'task': 'modules.tasks.osprey_tasks.reconcile_failed_actions',
        'schedule': crontab(minute='6,16,26,36,46,56'),  # 10-min offset
        'options': {'queue': 'low_priority', 'priority': 2, 'expires': 480}
    },
    'osprey-mode-watchdog-every-5-minutes': {
        'task': 'tasks.self_healing.osprey_mode_watchdog',
        'schedule': crontab(minute='1,6,11,16,21,26,31,36,41,46,51,56'),  # 5-min Group E
        'options': {'queue': 'default', 'priority': 6, 'expires': 240}
    },
}

try:
    from modules.openclaw_gate import is_openclaw_enabled

    if not is_openclaw_enabled():
        celery_app.conf.beat_schedule.pop('openclaw-cost-sync-hourly', None)
except Exception as exc:
    logger.warning("Could not evaluate OpenClaw scheduler gate: %s", exc)
    celery_app.conf.beat_schedule.pop('openclaw-cost-sync-hourly', None)

# Export beat_schedule for other modules (e.g., system_integrity_service)
beat_schedule = celery_app.conf.beat_schedule

# =============================================================================
# Logging: persist Celery worker errors to the DB-backed Logging UI
# =============================================================================
#
# The API process attaches `DatabaseHandler` in `runtime/api.py`.
# Celery workers do not import that module, so ERRORs (including LLM connection
# failures in background conversations) can become "silent" in the in-app logs.
#
# Attach DatabaseHandler per worker process, at ERROR+ only (no verbosity creep).
#
@worker_process_init.connect
def _setup_opentelemetry_in_worker(**kwargs):
    """Initialize OpenTelemetry in each Celery prefork child.

    Workers don't share the API's TracerProvider — they live in
    separate processes (forked from the parent), so each child needs
    its own `setup_telemetry()` call to wire the SDK and exporter. The
    API process does the same via `runtime/api.py`.

    Without this, manual spans declared at the call sites in
    `modules/telemetry/spans.py` (`llm_call_span`, `mcp_tool_call_span`,
    etc.) compile to no-ops in worker code paths and Phoenix sees
    nothing for background work — which is most of the platform's
    activity (Celery tasks for content generation, summaries,
    scheduled agent check-ins, multi-agent conversations).

    `setup_worker_instrumentation()` enables SQLAlchemy + HTTPX
    auto-instrumentation but deliberately skips Redis (Celery uses
    Redis for the broker/result backend; instrumenting it produces
    pure noise) and FastAPI (workers don't run an HTTP server).

    Best-effort: a failure here must never block worker startup —
    workers run without telemetry rather than failing to come up.
    """
    try:
        from modules.telemetry import setup_telemetry
        from modules.telemetry.instrumentation import setup_worker_instrumentation
        setup_telemetry()
        setup_worker_instrumentation()
    except Exception as e:  # noqa: BLE001
        logger.warning(
            "Could not initialize OpenTelemetry in worker (non-fatal): %s", e,
        )


@worker_process_init.connect
def _dispose_db_pools_after_fork(**kwargs):
    """Discard inherited SQLAlchemy connection pools after Celery prefork.

    Celery's prefork pool forks worker children that inherit the parent
    process's open SQLAlchemy connections (and the underlying TCP
    sockets). Parent and child both hold references to the same socket
    file descriptors. When one of them does I/O on a connection, the
    other gets ``psycopg2.OperationalError: server closed the
    connection unexpectedly`` mid-statement.

    Symptom we observed: every onboarding cycle that runs a 60-90 s
    qwen3:8b call returns and then immediately hits the RLS ``SET
    LOCAL`` listener; that listener fires against a connection the
    parent fork has been using, the socket is in an inconsistent
    state, and the SET LOCAL fails. ``pool_pre_ping=True`` doesn't
    catch this — it tests the connection at *checkout* time, but the
    socket only goes bad once the other process touches it.

    The fix is the SQLAlchemy-recommended fork pattern: dispose the
    pool in the child so it builds a fresh pool of connections it
    actually owns. ``close=False`` so we don't send FINs on sockets
    the parent is still using.
    """
    try:
        from modules.database import engine, admin_engine
        for eng in (engine, admin_engine):
            if eng is not None:
                try:
                    eng.dispose(close=False)
                except TypeError:
                    # Older SQLAlchemy versions don't accept close=
                    eng.dispose()
        logger.debug("Disposed inherited DB connection pools for worker fork")
    except Exception as e:  # noqa: BLE001
        # Never block worker startup on this — the pool will heal itself
        # via pre_ping eventually, just less cleanly.
        logger.warning(
            "Could not dispose DB pools after fork (non-fatal): %s", e,
        )


@worker_init.connect          # threads/solo/gevent pools: fires once in the main process
@worker_process_init.connect  # prefork pool: fires per child process
def _configure_database_logging_for_worker(**kwargs):
    # ``worker_process_init`` ONLY fires for the prefork pool — with
    # ``--pool=threads`` (the current default) it never ran, so the RLS
    # session listener, the LiteLLM cost callback, and the Ollama chat patch
    # were silently never installed in the worker. That broke tenant-scoped
    # tasks (RLS `SET LOCAL app.ecosystem_id` never issued → inbound-messaging
    # dispatch failed to write ``contacts``) and worker LLM-cost attribution.
    # ``worker_init`` fires for every pool in the main process, which the
    # threads pool shares across all task threads; the installs below are
    # global + idempotent, so running under either signal is safe.
    # Prefork workers need per-process initialization.
    from modules.log_handlers.bootstrap import attach_database_handler_if_possible
    # production defaults to ERROR+, development defaults to WARNING+ (see bootstrap).
    attach_database_handler_if_possible(level=None, process_name="celery-worker")

    # Belt-and-suspenders: the WorkerRecycledFilter is installed at module
    # import time (top of this file) so MainProcess and forked children both
    # have it via prefork inheritance. This re-attachment is a safety net for
    # the edge case where logger filters get reset between import and worker
    # boot (rare, but cheap to guard against). The idempotency check below
    # prevents double-attachment.
    try:
        import logging as _logging
        from modules.log_handlers.celery_filters import WorkerRecycledFilter
        for _logger_name in ("celery.worker.request", "celery.worker"):
            _lg = _logging.getLogger(_logger_name)
            if not any(isinstance(f, WorkerRecycledFilter) for f in _lg.filters):
                _lg.addFilter(WorkerRecycledFilter())
    except Exception as e:  # noqa: BLE001
        logger.warning("Could not install WorkerRecycledFilter (non-fatal): %s", e)

    # Suppress asyncio subprocess cleanup warnings (Python 3.11+ issue with MCP stdio clients).
    # These warnings occur when subprocess transports are garbage collected before explicit close.
    # They're harmless but create log noise. See: https://github.com/python/cpython/issues/88050
    import warnings
    warnings.filterwarnings(
        "ignore",
        message=".*BaseSubprocessTransport.*",
        category=ResourceWarning,
    )

    # CRITICAL: Install the LiteLLM prefix guard for rate limiting in worker processes.
    # Without this, Celery workers bypass the global LLM rate limiter, causing cost overruns.
    try:
        from modules.providers.litellm_prefix_guard import install_prefix_guard
        install_prefix_guard()
        logger.debug("Installed LiteLLM prefix guard in Celery worker")
    except Exception as e:
        logger.warning(f"Failed to install LiteLLM prefix guard in Celery worker: {e}")

    # Defensive patch for litellm 1.81.12's ollama_chat function-calling
    # transform_response. Guards against
    # ``AttributeError: 'str' object has no attribute 'get'`` when
    # qwen3:8b (or any ollama model in JSON + function-call mode)
    # returns a content string instead of a dict. See module docstring
    # for the upstream bug location. Best-effort; never raises.
    try:
        from modules.providers.litellm_ollama_chat_patch import install_ollama_chat_patch
        install_ollama_chat_patch()
    except Exception as e:
        logger.warning(
            f"Failed to install LiteLLM ollama_chat patch in Celery worker: {e}"
        )

    # CRITICAL: Install the LiteLLM cost callback so every litellm.completion
    # call (including the ones LangChain's ChatLiteLLM makes directly) writes
    # a UnifiedCostRecord. Without this, agent LLM spend is invisible.
    try:
        from modules.providers.litellm_cost_callback import install_cost_callback
        install_cost_callback()
        logger.debug("Installed LiteLLM cost callback in Celery worker")
    except Exception as e:
        logger.warning(f"Failed to install LiteLLM cost callback in Celery worker: {e}")

    # Install the RLS session listener so tenant-scoped tasks (wrapped in
    # rls_ecosystem_context) automatically get `SET LOCAL app.ecosystem_id` at
    # transaction start. Tasks that deliberately cross tenants (model sync,
    # reconciliation, etc.) run without the context manager and therefore
    # produce SET LOCAL app.ecosystem_id = '' — RLS policies evaluate that as
    # NULL, hiding tenant rows. Cross-tenant tasks must connect under a
    # BYPASSRLS role (see docs/architecture/memory.md deployment notes).
    try:
        from modules.database_rls import install_rls_listener
        install_rls_listener()
        logger.debug("Installed RLS session listener in Celery worker")
    except Exception as e:
        logger.warning(f"Failed to install RLS session listener in Celery worker: {e}")


@worker_process_init.connect
def _bootstrap_platform_chat_for_worker(**kwargs):
    """
    Subscribe each Celery prefork worker to the platform-chat bridge so
    events emitted from worker tasks (WORKFLOW_FAILED, AGENT_ERROR,
    DEGRADATION_*, COMMS_*_FAILURE, etc.) land in the admin-ecosystem
    chat rooms.

    The MonitoringEventBus is in-process. Without this signal handler
    the bridge would only run inside the API process, and any operator
    would only see events emitted by HTTP request handlers — missing
    the bulk of platform signal which originates in Celery.
    """
    import asyncio

    try:
        from modules.services.platform_chat.bootstrap import (
            abootstrap_platform_chat,
        )

        # We're outside any running loop here (worker_process_init fires
        # before tasks start), so a one-shot asyncio.run is appropriate.
        # The bridge's internal lock rebinds when subsequent tasks open
        # their own loops — see modules/services/platform_chat/bridge.py.
        result = asyncio.run(abootstrap_platform_chat())
        logger.info(
            "Platform chat bootstrapped in worker: "
            "rooms_existing=%s rooms_created=%s bridge=%s",
            result.get("seed", {}).get("rooms_existing"),
            result.get("seed", {}).get("rooms_created"),
            result.get("bridge", {}).get("running"),
        )
    except Exception as e:
        logger.warning(
            "Platform chat worker bootstrap failed (non-fatal): %s", e
        )


@after_setup_logger.connect
def _configure_database_logging_for_celery_main(logger=None, *args, **kwargs):
    # Covers Celery beat and other non-prefork processes.
    from modules.log_handlers.bootstrap import attach_database_handler_if_possible
    attach_database_handler_if_possible(level=None, process_name="celery-main")


@after_setup_task_logger.connect
def _configure_database_logging_for_task_logger(logger=None, *args, **kwargs):
    # Ensure task loggers also flow to DB-backed handler in the current process.
    from modules.log_handlers.bootstrap import attach_database_handler_if_possible
    attach_database_handler_if_possible(level=None, process_name="celery-task-logger")

# Task failure handler
@celery_app.task(bind=True)
def error_handler(self, uuid):
    """
    Global error handler for failed tasks.
    This logs failures to the standard logging system so they appear in /logging.
    """
    result = self.app.AsyncResult(uuid)

    # Try to extract context from the current task context var
    context_ids = {}
    try:
        from modules.tasks.base import get_current_task_context
        task_context = get_current_task_context()
        if task_context:
            context_ids = {k: v for k, v in task_context.items() if v is not None}
    except Exception:
        pass

    extra = {
        "task_id": uuid,
        "exception": str(result.result),
        "traceback": result.traceback,
        "category": "celery_task_failure",
        **context_ids,
    }

    logger.error(
        f"Celery task {uuid} failed: {result.result!r}",
        extra=extra
    )


# Celery signals for better error tracking + periodic task health snapshot
from celery.signals import task_failure, task_success, task_retry


def _extract_context_ids_from_kwargs(kwargs: dict) -> dict:
    """
    Extract relational IDs from task kwargs for logging context.

    This ensures task failure/retry logs include ecosystem_id, agent_id, etc.
    for proper filtering and correlation in the logging UI.
    """
    if not kwargs:
        return {}

    context = {}
    context_fields = [
        'ecosystem_id',
        'agent_id',
        'user_id',
        'conversation_id',
        'workflow_id',
        'task_id',  # LaborForge Task ID
        'content_id',
        'document_id',
    ]

    for field in context_fields:
        if field in kwargs and kwargs[field] is not None:
            context[field] = kwargs[field]

    return context


@task_failure.connect
def handle_task_failure(sender=None, task_id=None, exception=None, args=None, kwargs=None, traceback=None, **kw):
    """Log all task failures to the standard logging system with full context."""
    task_name = sender.name if sender else "unknown_task"

    # Extract context IDs from task kwargs
    context_ids = _extract_context_ids_from_kwargs(kwargs or {})

    # Also try to get context from the context var (set by DatabaseTask.__call__)
    try:
        from modules.tasks.base import get_current_task_context
        task_context = get_current_task_context()
        if task_context:
            # Merge, preferring kwargs (more specific)
            for key, value in task_context.items():
                if key not in context_ids and value is not None:
                    context_ids[key] = value
    except Exception:
        pass

    # Best-effort: persist last-failure for periodic task health UI.
    try:
        from modules.services.periodic_task_health_service import record_periodic_task_failure

        record_periodic_task_failure(
            task_name=task_name,
            task_id=str(task_id) if task_id else None,
            runtime_ms=None,
            error=str(exception) if exception else None,
            exception_type=type(exception).__name__ if exception else None,
        )
    except Exception:
        pass

    # Build extra dict with all context
    extra = {
        "task_id": task_id,
        "task_name": task_name,
        "exception": str(exception),
        # IMPORTANT: logging.LogRecord already uses `args`; do not overwrite it.
        "task_args": str(args)[:500] if args else None,
        "task_kwargs": str(kwargs)[:500] if kwargs else None,
        "category": "celery_task_failure",
        # Include all extracted context IDs for proper log filtering
        **context_ids,
    }

    logger.error(
        f"Task failed: {task_name} (ID: {task_id}) - {exception}",
        exc_info=True,
        extra=extra
    )

@task_success.connect
def handle_task_success(sender=None, result=None, **kw):
    """
    Record task success for periodic health snapshots.

    We avoid verbose logging here; success is stored as a compact DB row.
    """
    try:
        task_name = sender.name if sender else "unknown_task"
        task_id = None
        runtime_ms = None

        # `kw` often includes a `runtime` float in seconds depending on Celery version/config.
        runtime = kw.get("runtime")
        try:
            if runtime is not None:
                runtime_ms = int(float(runtime) * 1000.0)
        except Exception:
            runtime_ms = None

        # Some Celery versions provide `sender.request.id`; guard heavily.
        try:
            task_id = getattr(getattr(sender, "request", None), "id", None)
        except Exception:
            task_id = None

        from modules.services.periodic_task_health_service import record_periodic_task_success

        record_periodic_task_success(
            task_name=task_name,
            task_id=str(task_id) if task_id else None,
            runtime_ms=runtime_ms,
        )
    except Exception:
        # Best-effort only
        pass

@task_retry.connect
def handle_task_retry(sender=None, request=None, reason=None, **kw):
    """Log task retries with full context."""
    task_name = sender.name if sender else "unknown_task"
    task_id = request.id if request else "unknown"

    # Extract context IDs from request kwargs
    kwargs = getattr(request, 'kwargs', None) or {}
    context_ids = _extract_context_ids_from_kwargs(kwargs)

    # Also try to get context from the context var (set by DatabaseTask.__call__)
    try:
        from modules.tasks.base import get_current_task_context
        task_context = get_current_task_context()
        if task_context:
            for key, value in task_context.items():
                if key not in context_ids and value is not None:
                    context_ids[key] = value
    except Exception:
        pass

    # Build extra dict with all context
    extra = {
        "task_id": task_id,
        "task_name": task_name,
        "retry_reason": str(reason),
        "category": "celery_task_retry",
        # Include all extracted context IDs for proper log filtering
        **context_ids,
    }

    logger.warning(
        f"Task retry: {task_name} (ID: {task_id}) - Reason: {reason}",
        extra=extra
    )

