"""
Centralized event bus for real-time monitoring.

Emits events for:
- Agent task lifecycle (started, running, completed, failed)
- Conversation turns
- Tool calls
- Cost accumulation
- Resource quotas
- System metrics
"""

from typing import Dict, Optional, Any, Callable
import asyncio
import logging
from datetime import datetime, timezone
from enum import Enum

logger = logging.getLogger(__name__)


class MonitoringEventType(Enum):
    """Types of monitoring events."""
    # Task events
    TASK_CREATED = "task_created"
    TASK_STARTED = "task_started"
    TASK_RUNNING = "task_running"
    TASK_COMPLETED = "task_completed"
    TASK_FAILED = "task_failed"
    
    # Agent events
    AGENT_INVOKED = "agent_invoked"
    AGENT_THINKING = "agent_thinking"
    AGENT_TOOL_CALL = "agent_tool_call"
    AGENT_RESPONSE = "agent_response"
    AGENT_ERROR = "agent_error"
    AGENT_RESUMED_AFTER_ERROR = "agent_resumed_after_error"  # resume-after-bug (B1c)
    AGENT_MODE_ENTERED = "agent_mode_entered"  # operating-mode transition (A6)
    AGENT_MODE_EXITED = "agent_mode_exited"  # operating-mode transition (A6)
    AGENT_MODE_ESCALATION_REQUESTED = "agent_mode_escalation_requested"  # C-2: agent asks for a wider mode
    AGENT_MODE_ESCALATION_APPROVED = "agent_mode_escalation_approved"  # C-2: operator approved
    AGENT_MODE_ESCALATION_DENIED = "agent_mode_escalation_denied"  # C-2: operator denied
    AGENT_MODE_LOCKED = "agent_mode_locked"  # C-3: incident lockdown to read-only
    AGENT_MODE_LOCKDOWN_LIFTED = "agent_mode_lockdown_lifted"  # C-3: lockdown lifted

    # Tool events
    TOOL_STARTED = "tool_started"
    TOOL_COMPLETED = "tool_completed"
    TOOL_FAILED = "tool_failed"
    
    # Workflow events
    WORKFLOW_STARTED = "workflow_started"
    WORKFLOW_NODE_STARTED = "workflow_node_started"
    WORKFLOW_NODE_COMPLETED = "workflow_node_completed"
    WORKFLOW_NODE_FAILED = "workflow_node_failed"
    WORKFLOW_PAUSED = "workflow_paused"
    WORKFLOW_CANCELLED = "workflow_cancelled"
    WORKFLOW_COMPLETED = "workflow_completed"
    WORKFLOW_FAILED = "workflow_failed"
    
    # Cost events
    COST_ACCRUED = "cost_accrued"
    QUOTA_WARNING = "quota_warning"
    QUOTA_EXCEEDED = "quota_exceeded"
    
    # System events
    CONVERSATION_TURN = "conversation_turn"
    MEMORY_SAVED = "memory_saved"
    DOCUMENT_PROCESSED = "document_processed"
    
    # Logging events (from logging system)
    LOG_ERROR = "log_error"
    LOG_CRITICAL = "log_critical"
    LOG_WARNING = "log_warning"
    
    # Social events
    SOCIAL_POST_CREATED = "social_post_created"
    SOCIAL_COMMENT_ADDED = "social_comment_added"
    SOCIAL_REACTION = "social_reaction"
    
    # Model observability events (catalog + pricing research)
    MODEL_PRICING_MISSING_DETECTED = "model_pricing_missing_detected"
    MODEL_RESEARCH_TASK_ENQUEUED = "model_research_task_enqueued"
    MODEL_PRICING_UPDATED = "model_pricing_updated"
    LLM_COST_RECONCILED = "llm_cost_reconciled"

    # Security scan events (Cisco AI Defense Skill Scanner)
    SECURITY_SCAN_STARTED = "security_scan_started"
    SECURITY_SCAN_COMPLETED = "security_scan_completed"
    SECURITY_SCAN_FAILED = "security_scan_failed"
    SECURITY_FINDING_DETECTED = "security_finding_detected"
    SECURITY_TOOL_BLOCKED = "security_tool_blocked"

    # Skill events
    SKILL_EXECUTION_STARTED = "skill_execution_started"
    SKILL_EXECUTION_COMPLETED = "skill_execution_completed"
    SKILL_EXECUTION_FAILED = "skill_execution_failed"
    SKILL_CREATED = "skill_created"
    SKILL_UPDATED = "skill_updated"
    SKILL_FORKED = "skill_forked"

    # External comms events (Phase 0 plumbing across email/sms/whatsapp/etc.)
    # See docs/architecture/EXTERNAL_COMMS_PHASE0_PLUMBING.md
    COMMS_SEND_SUCCEEDED = "comms_send_succeeded"
    COMMS_SEND_FAILED = "comms_send_failed"
    COMMS_SEND_DEFERRED_TO_DLQ = "comms_send_deferred_to_dlq"
    COMMS_PERMANENT_FAILURE = "comms_permanent_failure"
    COMMS_PROVIDER_DEGRADED = "comms_provider_degraded"
    COMMS_PROVIDER_RECOVERED = "comms_provider_recovered"

    # LLM provider observability — circuit-breaker transitions that
    # cause upstream paths (e.g. inbound communication dispatch) to
    # short-circuit gracefully instead of persisting orphan rows that
    # will never get a reply. Emitted from
    # ``InboundCommunicationService.process_inbound_message`` when the
    # ecosystem's configured LLM provider is in the "open" state.
    LLM_BREAKER_OPEN = "llm_breaker_open"
    COMMS_RATE_ANOMALY = "comms_rate_anomaly"
    COMMS_BUDGET_WARNING = "comms_budget_warning"
    COMMS_BUDGET_EXCEEDED = "comms_budget_exceeded"


class MonitoringEvent:
    """Standard event structure with trace correlation."""
    def __init__(
        self,
        event_type: MonitoringEventType,
        ecosystem_id: Optional[int],
        agent_id: Optional[int],
        data: Dict[str, Any],
        trace_context: Optional[Dict[str, Any]] = None
    ):
        self.event_type = event_type
        self.ecosystem_id = ecosystem_id
        self.agent_id = agent_id
        self.data = data
        self.timestamp = datetime.now(timezone.utc).isoformat()

        # Include trace context for correlation with Jaeger traces
        if trace_context is None:
            # Get unified trace context from both systems
            try:
                from modules.telemetry import get_unified_trace_context
                self.trace_context = get_unified_trace_context()
            except Exception:
                self.trace_context = {}
        else:
            self.trace_context = trace_context

    def to_dict(self) -> Dict[str, Any]:
        result = {
            "event_type": self.event_type.value,
            "ecosystem_id": self.ecosystem_id,
            "agent_id": self.agent_id,
            "timestamp": self.timestamp,
            "data": self.data
        }

        # Include trace context if available
        if self.trace_context:
            result["trace_context"] = self.trace_context

        return result


class MonitoringEventBus:
    """
    Central event bus for real-time monitoring.
    
    Publishers (throughout codebase):
    - Scheduler (task events)
    - GraphExecutor (agent events)
    - QuotaManager (cost events)
    - Various services (system events)
    
    Subscribers:
    - WebSocket connections (UI clients)
    - Metrics aggregator (analytics)
    - Alert system (notifications)
    - Audit logger (compliance)
    """
    
    _instance = None
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._subscribers = {}
            # Lazily bound — see _get_async_lock (same idea as
            # ConversationExecutionLimiter._get_primitives for Celery + asyncio.run()).
            cls._instance._async_lock = None
            cls._instance._bound_loop = None
        return cls._instance

    def _get_async_lock(self) -> asyncio.Lock:
        """
        Return an asyncio lock for the *current* running event loop.

        Celery tasks often use a fresh `asyncio.run()` per job, so a singleton
        `asyncio.Lock()` created once would stay bound to the first loop. Recreate
        when `get_running_loop()` changes, without clearing _subscribers (unlike
        the execution limiter, subscriber entries stay valid across loops).
        """
        try:
            current_loop = asyncio.get_running_loop()
        except RuntimeError as e:
            raise RuntimeError(
                "MonitoringEventBus must be used from a coroutine (running event loop required)"
            ) from e
        if current_loop is not self._bound_loop or self._async_lock is None:
            if self._bound_loop is not None:
                logger.debug(
                    "Event loop changed, recreating asyncio Lock for MonitoringEventBus"
                )
            self._async_lock = asyncio.Lock()
            self._bound_loop = current_loop
        return self._async_lock

    async def subscribe(
        self,
        subscriber_id: str,
        callback: Callable,
        filters: Optional[Dict[str, Any]] = None
    ):
        """
        Subscribe to monitoring events.
        
        Args:
            subscriber_id: Unique ID for this subscription
            callback: Async function to call with events
            filters: Optional filters (ecosystem_id, agent_id, event_type)
        """
        lock = self._get_async_lock()
        async with lock:
            self._subscribers[subscriber_id] = {
                "callback": callback,
                "filters": filters or {}
            }
            logger.info(f"Subscriber {subscriber_id} registered with filters: {filters}")
    
    async def unsubscribe(self, subscriber_id: str):
        """Remove subscription."""
        lock = self._get_async_lock()
        async with lock:
            self._subscribers.pop(subscriber_id, None)
            logger.info(f"Subscriber {subscriber_id} unregistered")
    
    async def publish(self, event: MonitoringEvent):
        """
        Publish event to all matching subscribers.
        
        Applies filters to only send relevant events.
        """
        lock = self._get_async_lock()
        async with lock:
            subscribers = list(self._subscribers.items())
        
        if not subscribers:
            # No subscribers, skip
            return
        
        for sub_id, sub_data in subscribers:
            # Check filters
            filters = sub_data["filters"]
            
            if "ecosystem_id" in filters and filters["ecosystem_id"] != event.ecosystem_id:
                continue
            
            if "agent_id" in filters and filters["agent_id"] != event.agent_id:
                continue
            
            if "event_types" in filters and event.event_type not in filters["event_types"]:
                continue
            
            # Call subscriber
            try:
                await sub_data["callback"](event)
            except Exception as e:
                logger.error(f"Error in monitoring subscriber {sub_id}: {e}", exc_info=True)


# Global singleton
event_bus = MonitoringEventBus()


# Convenience functions for publishers
async def emit_task_event(
    event_type: MonitoringEventType,
    task_id: str,
    ecosystem_id: int,
    agent_id: Optional[int],
    **data
):
    """Emit task lifecycle event."""
    event = MonitoringEvent(
        event_type=event_type,
        ecosystem_id=ecosystem_id,
        agent_id=agent_id,
        data={"task_id": task_id, **data}
    )
    await event_bus.publish(event)

    # Persist failures to database-backed logging so /logging can act as an incident ledger.
    # The Monitoring timeline is transient; LogEntry is the durable query surface.
    if event_type == MonitoringEventType.TASK_FAILED:
        try:
            import uuid
            import logging as _logging
            from modules.database import SessionLocal
            from modules.models import LogEntry, DetailedLogContext

            message = (
                data.get("error")
                or data.get("message")
                or "Scheduled task failed"
            )

            log_id = str(uuid.uuid4())
            db = SessionLocal()
            try:
                entry = LogEntry(
                    log_id=log_id,
                    timestamp=datetime.now(timezone.utc),
                    level=_logging.ERROR,
                    message=str(message),
                    logger="monitoring.event_bus",
                    category="task",
                    severity="high",
                    error_type="task_failed",
                    ecosystem_id=ecosystem_id,
                    log_scope="ecosystem",
                    tenant_isolated=True,
                    operation_name="scheduled_task",
                    agent_id=agent_id,
                    task_id=str(task_id),
                    success=False,
                    context={
                        "event_type": event_type.value,
                        "task_id": task_id,
                        **(data or {}),
                    },
                    has_details=True,
                )
                db.add(entry)
                db.add(
                    DetailedLogContext(
                        log_id=log_id,
                        detailed_context={
                            "event": event.to_dict(),
                            "data": data or {},
                        },
                        traceback=None,
                    )
                )
                db.commit()
            finally:
                db.close()
        except Exception as e:
            # Never break monitoring emission because logging persistence failed.
            logger.debug("Failed to persist TASK_FAILED to LogEntry: %s", e)


async def emit_agent_event(
    event_type: MonitoringEventType,
    agent_id: int,
    ecosystem_id: int,
    trace_context: Optional[Dict[str, Any]] = None,
    **data
):
    """Emit agent execution event with optional trace context."""
    event = MonitoringEvent(
        event_type=event_type,
        ecosystem_id=ecosystem_id,
        agent_id=agent_id,
        data=data,
        trace_context=trace_context
    )
    await event_bus.publish(event)

    # Persist key agent/tool failures into LogEntry so /logging reflects real platform instability.
    if event_type in (MonitoringEventType.AGENT_ERROR, MonitoringEventType.TOOL_FAILED):
        try:
            import uuid
            import logging as _logging
            from modules.database import SessionLocal
            from modules.models import LogEntry, DetailedLogContext

            message = (
                data.get("error")
                or data.get("message")
                or ("Tool failed" if event_type == MonitoringEventType.TOOL_FAILED else "Agent error")
            )

            category = "tool" if event_type == MonitoringEventType.TOOL_FAILED else "agent"
            error_type = "tool_failed" if event_type == MonitoringEventType.TOOL_FAILED else "agent_error"
            level = _logging.ERROR

            log_id = str(uuid.uuid4())
            db = SessionLocal()
            try:
                entry = LogEntry(
                    log_id=log_id,
                    timestamp=datetime.now(timezone.utc),
                    level=level,
                    message=str(message),
                    logger="monitoring.event_bus",
                    category=category,
                    severity="high",
                    error_type=error_type,
                    ecosystem_id=ecosystem_id,
                    log_scope="ecosystem",
                    tenant_isolated=True,
                    operation_name="agent_execution" if category == "agent" else "tool_execution",
                    agent_id=agent_id,
                    tool_name=data.get("tool_name") if category == "tool" else None,
                    conversation_id=data.get("conversation_id"),
                    success=False,
                    context={
                        "event_type": event_type.value,
                        "agent_id": agent_id,
                        **(data or {}),
                    },
                    has_details=True,
                )
                db.add(entry)
                db.add(
                    DetailedLogContext(
                        log_id=log_id,
                        detailed_context={
                            "event": event.to_dict(),
                            "data": data or {},
                        },
                        traceback=None,
                    )
                )
                db.commit()
            finally:
                db.close()
        except Exception as e:
            logger.debug("Failed to persist agent/tool failure to LogEntry: %s", e)


async def emit_model_monitoring_event(
    event_type: MonitoringEventType,
    ecosystem_id: int,
    provider: str,
    model_name: Optional[str] = None,
    **data
):
    """
    Emit model-related monitoring event.
    """
    event = MonitoringEvent(
        event_type=event_type,
        ecosystem_id=ecosystem_id,
        agent_id=data.pop("agent_id", None),
        data={
            "provider": provider,
            "model_name": model_name,
            **data,
        },
    )
    await event_bus.publish(event)


async def emit_cost_event(
    event_type: MonitoringEventType,
    ecosystem_id: int,
    cost: float,
    **data
):
    """Emit cost tracking event."""
    event = MonitoringEvent(
        event_type=event_type,
        ecosystem_id=ecosystem_id,
        agent_id=None,
        data={"cost": cost, **data}
    )
    await event_bus.publish(event)


async def emit_workflow_event(
    event_type: MonitoringEventType,
    workflow_id: int,
    execution_id: int,
    ecosystem_id: int,
    **data
):
    """Emit workflow execution event."""
    event = MonitoringEvent(
        event_type=event_type,
        ecosystem_id=ecosystem_id,
        agent_id=None,
        data={
            "workflow_id": workflow_id,
            "execution_id": execution_id,
            **data
        }
    )
    await event_bus.publish(event)

    # Persist workflow failures to database-backed logging so /logging is a durable incident ledger.
    if event_type in (MonitoringEventType.WORKFLOW_FAILED, MonitoringEventType.WORKFLOW_NODE_FAILED):
        try:
            import uuid
            import logging as _logging
            from modules.database import SessionLocal
            from modules.models import LogEntry, DetailedLogContext

            message = (
                data.get("error")
                or data.get("message")
                or ("Workflow node failed" if event_type == MonitoringEventType.WORKFLOW_NODE_FAILED else "Workflow failed")
            )

            error_type = "workflow_node_failed" if event_type == MonitoringEventType.WORKFLOW_NODE_FAILED else "workflow_failed"
            severity = "high" if event_type == MonitoringEventType.WORKFLOW_NODE_FAILED else "critical"

            log_id = str(uuid.uuid4())
            db = SessionLocal()
            try:
                entry = LogEntry(
                    log_id=log_id,
                    timestamp=datetime.now(timezone.utc),
                    level=_logging.CRITICAL if severity == "critical" else _logging.ERROR,
                    message=str(message),
                    logger="monitoring.event_bus",
                    category="workflow",
                    severity=severity,
                    error_type=error_type,
                    ecosystem_id=ecosystem_id,
                    log_scope="ecosystem",
                    tenant_isolated=True,
                    operation_name="workflow_execution",
                    workflow_id=str(workflow_id),
                    success=False,
                    context={
                        "event_type": event_type.value,
                        "workflow_id": workflow_id,
                        "execution_id": execution_id,
                        **(data or {}),
                    },
                    has_details=True,
                )
                db.add(entry)
                db.add(
                    DetailedLogContext(
                        log_id=log_id,
                        detailed_context={
                            "event": event.to_dict(),
                            "data": data or {},
                        },
                        traceback=None,
                    )
                )
                db.commit()
            finally:
                db.close()
        except Exception as e:
            logger.debug("Failed to persist workflow failure to LogEntry: %s", e)


async def emit_social_event_monitoring(
    event_type: MonitoringEventType,
    ecosystem_id: int,
    agent_id: Optional[int] = None,
    user_id: Optional[int] = None,
    post_id: Optional[int] = None,
    **data
):
    """
    Emit social activity event for real-time monitoring.

    Use for: SOCIAL_POST_CREATED, SOCIAL_COMMENT_ADDED, SOCIAL_REACTION
    """
    event = MonitoringEvent(
        event_type=event_type,
        ecosystem_id=ecosystem_id,
        agent_id=agent_id,
        data={
            "user_id": user_id,
            "post_id": post_id,
            **data
        }
    )
    await event_bus.publish(event)


async def emit_skill_event(
    event_type: MonitoringEventType,
    skill_id: int,
    ecosystem_id: int,
    agent_id: Optional[int] = None,
    execution_id: Optional[int] = None,
    **data
):
    """
    Emit skill-related event for real-time monitoring.

    Use for: SKILL_EXECUTION_STARTED, SKILL_EXECUTION_COMPLETED, SKILL_EXECUTION_FAILED,
             SKILL_CREATED, SKILL_UPDATED, SKILL_FORKED
    """
    event = MonitoringEvent(
        event_type=event_type,
        ecosystem_id=ecosystem_id,
        agent_id=agent_id,
        data={
            "skill_id": skill_id,
            "execution_id": execution_id,
            **data
        }
    )
    await event_bus.publish(event)

    # Persist skill execution failures to LogEntry
    if event_type == MonitoringEventType.SKILL_EXECUTION_FAILED:
        try:
            import uuid
            import logging as _logging
            from modules.database import SessionLocal
            from modules.models import LogEntry, DetailedLogContext

            message = (
                data.get("error")
                or data.get("message")
                or "Skill execution failed"
            )

            log_id = str(uuid.uuid4())
            db = SessionLocal()
            try:
                entry = LogEntry(
                    log_id=log_id,
                    timestamp=datetime.now(timezone.utc),
                    level=_logging.ERROR,
                    message=str(message),
                    logger="monitoring.event_bus",
                    category="skill",
                    severity="high",
                    error_type="skill_execution_failed",
                    ecosystem_id=ecosystem_id,
                    log_scope="ecosystem",
                    tenant_isolated=True,
                    operation_name="skill_execution",
                    agent_id=agent_id,
                    success=False,
                    context={
                        "event_type": event_type.value,
                        "skill_id": skill_id,
                        "execution_id": execution_id,
                        **(data or {}),
                    },
                    has_details=True,
                )
                db.add(entry)
                db.add(
                    DetailedLogContext(
                        log_id=log_id,
                        detailed_context={
                            "event": event.to_dict(),
                            "data": data or {},
                        },
                        traceback=None,
                    )
                )
                db.commit()
            finally:
                db.close()
        except Exception as e:
            logger.debug("Failed to persist skill execution failure to LogEntry: %s", e)


# Synchronous wrapper for non-async contexts
class EventBus:
    """
    Synchronous wrapper for the async MonitoringEventBus.

    Provides a simple emit() method that handles asyncio event loop
    management for use in non-async code (like the SkillExecutionService).
    """

    def __init__(self):
        self._event_bus = event_bus

    def emit(self, event_type: str, data: Dict[str, Any]) -> None:
        """
        Emit an event synchronously.

        Args:
            event_type: Event type string (matches MonitoringEventType values)
            data: Event data dictionary
        """
        import asyncio

        # Map string to enum if needed
        if isinstance(event_type, str):
            try:
                event_type_enum = MonitoringEventType(event_type.lower())
            except ValueError:
                logger.warning(f"Unknown event type: {event_type}")
                return
        else:
            event_type_enum = event_type

        # Create event
        event = MonitoringEvent(
            event_type=event_type_enum,
            ecosystem_id=data.get("ecosystem_id"),
            agent_id=data.get("agent_id"),
            data=data
        )

        # Publish event (handle async context)
        try:
            loop = asyncio.get_running_loop()
            # Already in async context, create task
            loop.create_task(self._event_bus.publish(event))
        except RuntimeError:
            # No running loop, create new one
            try:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                loop.run_until_complete(self._event_bus.publish(event))
            except Exception as e:
                logger.debug(f"Failed to emit event {event_type}: {e}")
            finally:
                try:
                    loop.close()
                except Exception:
                    pass

