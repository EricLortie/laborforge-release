"""
Priority-Based LLM Concurrency Manager

This module provides a multi-queue priority-based dispatcher for LLM requests.
It ensures interactive chat (CRITICAL) always gets resources first, while
background tasks are processed based on available capacity.

Features:
- Separate queues per priority level
- Slot reservation per priority tier
- Starvation prevention for low-priority tasks
- Integration with action point system
- Comprehensive metrics and observability

Usage:
    # Async context manager with priority
    async with get_priority_llm_slot(LLMPriority.CRITICAL):
        response = await llm.ainvoke(messages)
    
    # Decorator for background tasks
    @with_llm_priority(LLMPriority.LOW)
    async def process_document():
        ...
"""

import asyncio
import threading
import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Optional, Dict, Any, Callable, TypeVar, List
from collections import deque
from dataclasses import dataclass, field
from contextlib import asynccontextmanager, contextmanager
from functools import wraps
from enum import Enum

from modules.providers.llm_priority import (
    LLMPriority,
    PrioritySlotConfig,
    get_priority_slot_config,
    get_priority_for_source,
)

logger = logging.getLogger(__name__)

T = TypeVar('T')


@dataclass
class LLMRequest:
    """Represents a queued LLM request."""
    id: str
    priority: LLMPriority
    source: str
    agent_id: Optional[int]
    ecosystem_id: Optional[int]
    queued_at: datetime
    timeout: Optional[float] = None
    event: asyncio.Event = field(default_factory=asyncio.Event)
    acquired: bool = False
    cancelled: bool = False
    
    def wait_time_ms(self) -> float:
        """Calculate time spent waiting in queue."""
        return (datetime.now(timezone.utc) - self.queued_at).total_seconds() * 1000


@dataclass
class PriorityQueueMetrics:
    """Metrics for a single priority queue."""
    queued: int = 0
    active: int = 0
    completed_total: int = 0
    completed_1h: int = 0
    total_wait_time_ms: float = 0
    max_wait_time_ms: float = 0
    timeouts: int = 0
    starvation_promotions: int = 0  # Times promoted due to starvation prevention


class PriorityLLMManager:
    """
    Multi-queue priority-based LLM concurrency manager.
    
    This replaces the simple FIFO semaphore with a priority-aware system
    that ensures interactive chat always gets resources first.
    
    Architecture:
    - Each priority level has its own queue
    - Slots are reserved per priority tier (configurable percentages)
    - Higher priority requests can use lower priority's reserved slots
    - Starvation prevention ensures low-priority eventually runs
    
    Thread Safety:
    - Uses asyncio.Lock for async operations
    - Uses threading.Lock for sync operations
    - Separate semaphores for async and sync contexts
    """
    
    def __init__(self, total_slots: int = 1, config: Optional[PrioritySlotConfig] = None):
        """
        Initialize the priority manager.
        
        Args:
            total_slots: Total concurrent LLM calls allowed
            config: Priority slot configuration (uses defaults if None)
        """
        self.total_slots = total_slots
        self.config = config or get_priority_slot_config()
        
        # Calculate reserved slots per priority
        self.reserved_slots = self.config.calculate_slots(total_slots)
        
        # Queues per priority level
        self.queues: Dict[LLMPriority, deque] = {
            priority: deque() for priority in LLMPriority
        }
        
        # Currently active requests per priority
        self.active: Dict[LLMPriority, int] = {
            priority: 0 for priority in LLMPriority
        }
        
        # Metrics per priority
        self.metrics: Dict[LLMPriority, PriorityQueueMetrics] = {
            priority: PriorityQueueMetrics() for priority in LLMPriority
        }
        
        # Completion history for 1h metrics
        self._completion_history: List[tuple] = []  # (timestamp, priority, wait_time_ms)
        
        # Locks.
        #
        # IMPORTANT: ``_async_lock`` is bound LAZILY per running event loop.
        # ``PriorityLLMManager`` is a module-level singleton; Celery prefork
        # workers run tasks via ``asyncio.run()``, which creates a fresh event
        # loop per task. An ``asyncio.Lock()`` created once stays bound to
        # whichever loop instantiated it, and using it from a later loop
        # raises ``RuntimeError: <Lock> is bound to a different event loop``.
        # That bug killed Summarizer turns in dev (asyncio.locks.Lock object
        # at 0x... is bound to a different event loop). The lazy-bind pattern
        # below mirrors ``modules.monitoring.event_bus.MonitoringEventBus._get_async_lock``.
        self._async_lock: Optional[asyncio.Lock] = None
        self._async_lock_bound_loop: Optional[asyncio.AbstractEventLoop] = None
        self._sync_lock = threading.Lock()
        
        # For sync context
        self._sync_semaphore = threading.Semaphore(total_slots)
        self._sync_active = 0
        
        # Processing flag
        self._processor_running = False
        self._processor_task: Optional[asyncio.Task] = None
        
        logger.info(
            f"PriorityLLMManager initialized: total_slots={total_slots}, "
            f"reserved={self.reserved_slots}"
        )
    
    # =========================================================================
    # Slot Availability Logic
    # =========================================================================
    
    def _get_async_lock(self) -> asyncio.Lock:
        """Return an ``asyncio.Lock`` bound to the *current* event loop.

        Recreates the lock if the event loop has changed (Celery + asyncio.run
        pattern). See ``__init__`` for full rationale.
        """
        try:
            current_loop = asyncio.get_running_loop()
        except RuntimeError as e:
            raise RuntimeError(
                "PriorityLLMManager async API must be used from a coroutine "
                "(running event loop required)"
            ) from e
        if current_loop is not self._async_lock_bound_loop or self._async_lock is None:
            if self._async_lock_bound_loop is not None:
                logger.debug(
                    "Event loop changed, recreating asyncio Lock for PriorityLLMManager"
                )
            self._async_lock = asyncio.Lock()
            self._async_lock_bound_loop = current_loop
        return self._async_lock

    def _get_total_active(self) -> int:
        """Get total number of active requests across all priorities."""
        return sum(self.active.values())
    
    def _can_acquire_slot(self, priority: LLMPriority) -> bool:
        """
        Check if a request with given priority can acquire a slot.
        
        Rules:
        1. If total active < total_slots, check priority-specific rules
        2. Higher priority can use lower priority's reserved slots
        3. DEFERRED only runs when no other work is pending
        """
        total_active = self._get_total_active()
        
        # Hard limit: can't exceed total slots
        if total_active >= self.total_slots:
            return False
        
        # CRITICAL always gets through if slots available
        if priority == LLMPriority.CRITICAL:
            return True
        
        # DEFERRED only runs when system is idle (no other queued work)
        if priority == LLMPriority.DEFERRED:
            has_other_work = any(
                len(self.queues[p]) > 0 
                for p in LLMPriority 
                if p != LLMPriority.DEFERRED
            )
            return not has_other_work
        
        # For other priorities, check if higher priorities have enough slots
        # Higher priority = lower enum value
        slots_used_by_higher = sum(
            self.active[p] for p in LLMPriority if p.value < priority.value
        )
        
        # Reserved for higher priorities
        reserved_for_higher = sum(
            self.reserved_slots.get(p, 0) for p in LLMPriority if p.value < priority.value
        )
        
        # Available slots after reserving for higher priorities
        available = self.total_slots - max(slots_used_by_higher, reserved_for_higher)
        
        return available > 0
    
    def _get_next_request(self) -> Optional[LLMRequest]:
        """
        Get the next request to process based on priority.
        
        Checks queues in priority order (CRITICAL first).
        Also handles starvation prevention for long-waiting requests.
        """
        now = datetime.now(timezone.utc)
        
        # First, check for starvation (requests waiting too long)
        for priority in reversed(list(LLMPriority)):  # Start from lowest
            if priority == LLMPriority.DEFERRED:
                continue  # DEFERRED has no starvation protection
            
            max_wait = self.config.get_max_wait_seconds(priority)
            if max_wait is None:
                continue
            
            queue = self.queues[priority]
            for request in queue:
                wait_seconds = (now - request.queued_at).total_seconds()
                if wait_seconds > max_wait and self._can_acquire_slot(LLMPriority.CRITICAL):
                    # Promote to CRITICAL priority (starvation prevention)
                    queue.remove(request)
                    self.metrics[priority].starvation_promotions += 1
                    logger.warning(
                        f"Starvation prevention: promoting {priority.name} request "
                        f"{request.id} after {wait_seconds:.1f}s wait"
                    )
                    return request
        
        # Normal priority-based selection
        for priority in LLMPriority:
            if self.queues[priority] and self._can_acquire_slot(priority):
                return self.queues[priority].popleft()
        
        return None
    
    # =========================================================================
    # Async Interface
    # =========================================================================
    
    async def acquire_async(
        self,
        priority: LLMPriority = LLMPriority.NORMAL,
        source: str = "unknown",
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        timeout: Optional[float] = None,
    ) -> str:
        """
        Acquire an LLM slot with the given priority.
        
        Args:
            priority: Request priority level
            source: Source of the request (for logging/metrics)
            agent_id: Agent making the request (optional)
            ecosystem_id: Ecosystem context (optional)
            timeout: Maximum time to wait for slot
            
        Returns:
            Request ID for release tracking
            
        Raises:
            asyncio.TimeoutError: If timeout exceeded
            asyncio.CancelledError: If request was cancelled
        """
        request = LLMRequest(
            id=str(uuid.uuid4()),
            priority=priority,
            source=source,
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            queued_at=datetime.now(timezone.utc),
            timeout=timeout,
        )
        
        _lock = self._get_async_lock()
        async with _lock:
            # Try immediate acquisition
            if self._can_acquire_slot(priority):
                self.active[priority] += 1
                request.acquired = True
                self.metrics[priority].active += 1
                logger.debug(
                    f"Immediate slot acquisition: {priority.name} request {request.id}"
                )
                return request.id

            # Queue the request
            self.queues[priority].append(request)
            self.metrics[priority].queued += 1

        # Wait for slot
        try:
            if timeout is not None:
                await asyncio.wait_for(request.event.wait(), timeout=timeout)
            else:
                await request.event.wait()

            if request.cancelled:
                raise asyncio.CancelledError("Request was cancelled")

            return request.id

        except asyncio.TimeoutError:
            async with self._get_async_lock():
                if request in self.queues[priority]:
                    self.queues[priority].remove(request)
                    self.metrics[priority].queued -= 1
                self.metrics[priority].timeouts += 1
            raise
    
    async def release_async(
        self,
        request_id: str,
        priority: LLMPriority = LLMPriority.NORMAL,
    ):
        """
        Release an LLM slot.
        
        Args:
            request_id: The request ID returned from acquire_async
            priority: The priority level of the request
        """
        wait_time_ms = 0

        async with self._get_async_lock():
            if self.active[priority] > 0:
                self.active[priority] -= 1
                self.metrics[priority].active -= 1
            
            self.metrics[priority].completed_total += 1
            
            # Record completion for 1h metrics
            now = datetime.now(timezone.utc)
            self._completion_history.append((now, priority, wait_time_ms))
            self._cleanup_completion_history()
            
            # Wake up next waiting request
            await self._process_queue()
        
        logger.debug(f"Released slot: {priority.name} request {request_id}")
    
    async def _process_queue(self):
        """Process queued requests and grant slots."""
        while True:
            request = self._get_next_request()
            if request is None:
                break
            
            # Update metrics
            wait_time_ms = request.wait_time_ms()
            self.metrics[request.priority].queued -= 1
            self.metrics[request.priority].active += 1
            self.metrics[request.priority].total_wait_time_ms += wait_time_ms
            self.metrics[request.priority].max_wait_time_ms = max(
                self.metrics[request.priority].max_wait_time_ms,
                wait_time_ms
            )
            
            # Grant the slot
            self.active[request.priority] += 1
            request.acquired = True
            request.event.set()
            
            if wait_time_ms > 100:
                logger.debug(
                    f"Granted slot after {wait_time_ms:.1f}ms: "
                    f"{request.priority.name} request {request.id}"
                )
    
    @asynccontextmanager
    async def slot(
        self,
        priority: LLMPriority = LLMPriority.NORMAL,
        source: str = "unknown",
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        timeout: Optional[float] = None,
    ):
        """
        Async context manager for acquiring an LLM slot.
        
        Usage:
            async with manager.slot(LLMPriority.CRITICAL, source="chat"):
                response = await llm.ainvoke(messages)
        """
        request_id = await self.acquire_async(
            priority=priority,
            source=source,
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            timeout=timeout,
        )
        try:
            yield
        finally:
            await self.release_async(request_id, priority)
    
    # =========================================================================
    # Sync Interface (for non-async code paths)
    # =========================================================================
    
    def acquire_sync(
        self,
        priority: LLMPriority = LLMPriority.NORMAL,
        timeout: Optional[float] = None,
    ) -> str:
        """
        Acquire an LLM slot synchronously.
        
        Note: Sync interface uses a simpler semaphore without full priority
        support. For full priority support, use the async interface.
        
        Args:
            priority: Request priority (used for metrics only in sync mode)
            timeout: Maximum time to wait
            
        Returns:
            Request ID
        """
        request_id = str(uuid.uuid4())
        
        acquired = self._sync_semaphore.acquire(blocking=True, timeout=timeout)
        if not acquired:
            raise TimeoutError(f"Timeout waiting for LLM slot after {timeout}s")
        
        with self._sync_lock:
            self._sync_active += 1
            self.metrics[priority].active += 1
        
        logger.debug(f"Sync slot acquired: {priority.name} request {request_id}")
        return request_id
    
    def release_sync(self, request_id: str, priority: LLMPriority = LLMPriority.NORMAL):
        """Release a sync LLM slot."""
        with self._sync_lock:
            self._sync_active -= 1
            if self.metrics[priority].active > 0:
                self.metrics[priority].active -= 1
            self.metrics[priority].completed_total += 1
        
        self._sync_semaphore.release()
        logger.debug(f"Sync slot released: {priority.name} request {request_id}")
    
    @contextmanager
    def slot_sync(
        self,
        priority: LLMPriority = LLMPriority.NORMAL,
        timeout: Optional[float] = None,
    ):
        """
        Sync context manager for acquiring an LLM slot.
        
        Usage:
            with manager.slot_sync(LLMPriority.LOW):
                response = llm.invoke(messages)
        """
        request_id = self.acquire_sync(priority=priority, timeout=timeout)
        try:
            yield
        finally:
            self.release_sync(request_id, priority)
    
    # =========================================================================
    # Metrics and Observability
    # =========================================================================
    
    def _cleanup_completion_history(self):
        """Remove completion records older than 1 hour."""
        cutoff = datetime.now(timezone.utc).timestamp() - 3600
        self._completion_history = [
            (ts, p, w) for ts, p, w in self._completion_history
            if ts.timestamp() > cutoff
        ]
        
        # Update 1h metrics
        for priority in LLMPriority:
            self.metrics[priority].completed_1h = sum(
                1 for ts, p, w in self._completion_history if p == priority
            )
    
    def get_metrics(self) -> Dict[str, Any]:
        """
        Get comprehensive metrics for all priority queues.
        
        Returns:
            Dict with queue stats, slot allocation, and wait times
        """
        self._cleanup_completion_history()
        
        queues = {}
        for priority in LLMPriority:
            m = self.metrics[priority]
            avg_wait = (
                m.total_wait_time_ms / m.completed_total
                if m.completed_total > 0 else 0
            )
            queues[priority.name.lower()] = {
                "queued": len(self.queues[priority]),
                "active": self.active[priority],
                "completed_total": m.completed_total,
                "completed_1h": m.completed_1h,
                "avg_wait_ms": round(avg_wait, 2),
                "max_wait_ms": round(m.max_wait_time_ms, 2),
                "timeouts": m.timeouts,
                "starvation_promotions": m.starvation_promotions,
            }
        
        total_active = self._get_total_active()
        total_queued = sum(len(q) for q in self.queues.values())
        
        return {
            "queues": queues,
            "slots": {
                "total": self.total_slots,
                "active": total_active,
                "available": self.total_slots - total_active,
                "reserved": {
                    p.name.lower(): s for p, s in self.reserved_slots.items()
                },
            },
            "totals": {
                "queued": total_queued,
                "active": total_active,
                "completed_1h": sum(m.completed_1h for m in self.metrics.values()),
            },
            "config": {
                "allow_preemption": self.config.allow_preemption,
                "critical_percent": self.config.critical_percent,
                "high_percent": self.config.high_percent,
                "normal_percent": self.config.normal_percent,
                "low_percent": self.config.low_percent,
            },
        }
    
    def reconfigure(self, total_slots: int, config: Optional[PrioritySlotConfig] = None):
        """
        Reconfigure the manager with new settings.
        
        Warning: Should only be called during low traffic periods.
        """
        with self._sync_lock:
            self.total_slots = total_slots
            if config:
                self.config = config
            self.reserved_slots = self.config.calculate_slots(total_slots)
            self._sync_semaphore = threading.Semaphore(total_slots)
            
            logger.info(
                f"PriorityLLMManager reconfigured: total_slots={total_slots}, "
                f"reserved={self.reserved_slots}"
            )


# =========================================================================
# Global Instance and Helper Functions
# =========================================================================

_global_manager: Optional[PriorityLLMManager] = None


def get_priority_llm_manager() -> PriorityLLMManager:
    """Get or create the global priority LLM manager."""
    global _global_manager
    
    if _global_manager is None:
        from modules.concurrency_config import get_concurrency_config
        config = get_concurrency_config()
        _global_manager = PriorityLLMManager(
            total_slots=config.llm_semaphore_limit,
            config=get_priority_slot_config(),
        )
    
    return _global_manager


def initialize_priority_llm_manager(
    total_slots: Optional[int] = None,
    config: Optional[PrioritySlotConfig] = None,
):
    """
    Initialize the global priority LLM manager.
    
    Should be called once at application startup.
    """
    global _global_manager
    
    if total_slots is None:
        from modules.concurrency_config import get_concurrency_config
        concurrency_config = get_concurrency_config()
        total_slots = concurrency_config.llm_semaphore_limit
    
    _global_manager = PriorityLLMManager(
        total_slots=total_slots,
        config=config or get_priority_slot_config(),
    )
    
    logger.info(f"Initialized global priority LLM manager (total_slots={total_slots})")


@asynccontextmanager
async def get_priority_llm_slot(
    priority: LLMPriority = LLMPriority.NORMAL,
    source: str = "unknown",
    agent_id: Optional[int] = None,
    ecosystem_id: Optional[int] = None,
    timeout: Optional[float] = None,
):
    """
    Async context manager for LLM slot with priority.
    
    Usage:
        async with get_priority_llm_slot(LLMPriority.CRITICAL, source="chat"):
            response = await llm.ainvoke(messages)
    """
    manager = get_priority_llm_manager()
    async with manager.slot(
        priority=priority,
        source=source,
        agent_id=agent_id,
        ecosystem_id=ecosystem_id,
        timeout=timeout,
    ):
        yield


@contextmanager
def get_priority_llm_slot_sync(
    priority: LLMPriority = LLMPriority.NORMAL,
    timeout: Optional[float] = None,
):
    """
    Sync context manager for LLM slot with priority.
    
    Usage:
        with get_priority_llm_slot_sync(LLMPriority.LOW):
            response = llm.invoke(messages)
    """
    manager = get_priority_llm_manager()
    with manager.slot_sync(priority=priority, timeout=timeout):
        yield


def with_llm_priority(
    priority: LLMPriority = LLMPriority.NORMAL,
    source: Optional[str] = None,
    timeout: Optional[float] = None,
):
    """
    Decorator for async functions that make LLM calls.
    
    Usage:
        @with_llm_priority(LLMPriority.LOW, source="rag_processing")
        async def process_document():
            response = await llm.ainvoke(messages)
    """
    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @wraps(func)
        async def wrapper(*args, **kwargs) -> T:
            src = source or func.__name__
            async with get_priority_llm_slot(priority=priority, source=src, timeout=timeout):
                return await func(*args, **kwargs)
        return wrapper
    return decorator


def with_llm_priority_sync(
    priority: LLMPriority = LLMPriority.NORMAL,
    timeout: Optional[float] = None,
):
    """
    Decorator for sync functions that make LLM calls.
    
    Usage:
        @with_llm_priority_sync(LLMPriority.LOW)
        def process_document():
            response = llm.invoke(messages)
    """
    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @wraps(func)
        def wrapper(*args, **kwargs) -> T:
            with get_priority_llm_slot_sync(priority=priority, timeout=timeout):
                return func(*args, **kwargs)
        return wrapper
    return decorator


def get_priority_llm_metrics() -> Dict[str, Any]:
    """Get metrics from the priority LLM manager."""
    manager = get_priority_llm_manager()
    return manager.get_metrics()


