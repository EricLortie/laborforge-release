"""
LLM Call Concurrency Control

This module provides backward-compatible concurrency control for LLM API calls.
It now delegates to the priority-based PriorityLLMManager for full priority
support while maintaining the existing API.

For new code, prefer using the priority-aware functions from priority_llm_manager.py:
    from modules.providers.priority_llm_manager import (
        get_priority_llm_slot,
        with_llm_priority,
        LLMPriority,
    )

Legacy Usage (still supported):
    # Async context manager (uses NORMAL priority)
    async with get_llm_semaphore():
        response = await llm.ainvoke(messages)
    
    # Sync version (for non-async code paths)
    with get_llm_semaphore_sync():
        response = llm.invoke(messages)

Priority-Aware Usage (recommended):
    from modules.providers.llm_priority import LLMPriority
    
    # Interactive chat (CRITICAL priority)
    async with get_llm_semaphore(priority=LLMPriority.CRITICAL):
        response = await llm.ainvoke(messages)
    
    # Background task (LOW priority)
    async with get_llm_semaphore(priority=LLMPriority.LOW):
        response = await llm.ainvoke(messages)
"""

import asyncio
import threading
import logging
import time
from typing import TypeVar, Callable, Any, Optional, Dict
from contextlib import contextmanager, asynccontextmanager
from functools import wraps
from dataclasses import dataclass
from datetime import datetime, timezone

from modules.providers.llm_priority import LLMPriority

logger = logging.getLogger(__name__)

T = TypeVar('T')


@dataclass
class LLMCallMetrics:
    """Metrics for LLM call tracking (legacy format)."""
    total_calls: int = 0
    active_calls: int = 0
    queued_calls: int = 0
    total_wait_time_ms: float = 0
    max_wait_time_ms: float = 0
    last_call_time: Optional[datetime] = None


class LLMConcurrencyManager:
    """
    Legacy LLM concurrency manager - now delegates to PriorityLLMManager.
    
    This class is maintained for backward compatibility. New code should use
    PriorityLLMManager directly for full priority support.
    """
    
    def __init__(self, max_concurrent: int = 1):
        """
        Initialize the concurrency manager.
        
        Args:
            max_concurrent: Maximum number of concurrent LLM calls
        """
        self.max_concurrent = max_concurrent
        self._priority_manager = None
        self._lock = threading.Lock()
        self._metrics = LLMCallMetrics()
        
        logger.info(f"LLMConcurrencyManager initialized with max_concurrent={max_concurrent}")
    
    def _get_priority_manager(self):
        """Get or create the priority manager (lazy initialization)."""
        if self._priority_manager is None:
            from modules.providers.priority_llm_manager import (
                PriorityLLMManager,
                get_priority_slot_config,
            )
            self._priority_manager = PriorityLLMManager(
                total_slots=self.max_concurrent,
                config=get_priority_slot_config(),
            )
        return self._priority_manager
    
    @asynccontextmanager
    async def acquire_async(
        self,
        timeout: Optional[float] = None,
        priority: LLMPriority = LLMPriority.NORMAL,
        source: str = "legacy",
    ):
        """
        Async context manager for acquiring LLM call slot.
        
        Args:
            timeout: Maximum time to wait for slot (None = wait forever)
            priority: Request priority level (default: NORMAL for backward compat)
            source: Source identifier for metrics
            
        Yields:
            None (just provides the slot)
            
        Raises:
            asyncio.TimeoutError: If timeout exceeded
        """
        manager = self._get_priority_manager()
        start_time = time.monotonic()
        
        async with manager.slot(
            priority=priority,
            source=source,
            timeout=timeout,
        ):
            # Track legacy metrics
            wait_time_ms = (time.monotonic() - start_time) * 1000
            with self._lock:
                self._metrics.total_calls += 1
                self._metrics.total_wait_time_ms += wait_time_ms
                self._metrics.max_wait_time_ms = max(self._metrics.max_wait_time_ms, wait_time_ms)
                self._metrics.last_call_time = datetime.now(timezone.utc)
            
            yield
    
    @contextmanager
    def acquire_sync(
        self,
        timeout: Optional[float] = None,
        priority: LLMPriority = LLMPriority.NORMAL,
    ):
        """
        Sync context manager for acquiring LLM call slot.
        
        Args:
            timeout: Maximum time to wait for slot (None = wait forever)
            priority: Request priority level
            
        Yields:
            None (just provides the slot)
            
        Raises:
            TimeoutError: If timeout exceeded
        """
        manager = self._get_priority_manager()
        start_time = time.monotonic()
        
        with manager.slot_sync(priority=priority, timeout=timeout):
            # Track legacy metrics
            wait_time_ms = (time.monotonic() - start_time) * 1000
            with self._lock:
                self._metrics.total_calls += 1
                self._metrics.total_wait_time_ms += wait_time_ms
                self._metrics.max_wait_time_ms = max(self._metrics.max_wait_time_ms, wait_time_ms)
                self._metrics.last_call_time = datetime.now(timezone.utc)
            
            yield
    
    def get_metrics(self) -> dict:
        """
        Get metrics - combines legacy format with priority manager metrics.
        """
        manager = self._get_priority_manager()
        priority_metrics = manager.get_metrics()
        
        with self._lock:
            legacy_metrics = {
                "max_concurrent": self.max_concurrent,
                "total_calls": self._metrics.total_calls,
                "active_calls": priority_metrics["totals"]["active"],
                "queued_calls": priority_metrics["totals"]["queued"],
                "total_wait_time_ms": self._metrics.total_wait_time_ms,
                "max_wait_time_ms": self._metrics.max_wait_time_ms,
                "avg_wait_time_ms": (
                    self._metrics.total_wait_time_ms / self._metrics.total_calls
                    if self._metrics.total_calls > 0 else 0
                ),
                "last_call_time": (
                    self._metrics.last_call_time.isoformat()
                    if self._metrics.last_call_time else None
                ),
            }
        
        # Include priority-specific metrics
        legacy_metrics["priority"] = priority_metrics
        
        return legacy_metrics
    
    def reconfigure(self, max_concurrent: int):
        """
        Reconfigure the concurrency limit.
        
        Args:
            max_concurrent: New maximum concurrent calls
        """
        with self._lock:
            self.max_concurrent = max_concurrent
            if self._priority_manager is not None:
                from modules.providers.priority_llm_manager import get_priority_slot_config
                self._priority_manager.reconfigure(max_concurrent, get_priority_slot_config())
            logger.info(f"LLMConcurrencyManager reconfigured to max_concurrent={max_concurrent}")


# Global singleton instance
_global_manager: Optional[LLMConcurrencyManager] = None


def _get_manager() -> LLMConcurrencyManager:
    """Get or create the global concurrency manager."""
    global _global_manager
    
    if _global_manager is None:
        from modules.concurrency_config import get_concurrency_config
        config = get_concurrency_config()
        _global_manager = LLMConcurrencyManager(max_concurrent=config.llm_semaphore_limit)
    
    return _global_manager


def get_llm_concurrency_manager() -> LLMConcurrencyManager:
    """
    Get the global LLM concurrency manager.
    
    This is an alias for _get_manager() for external use.
    """
    return _get_manager()


def initialize_llm_concurrency(max_concurrent: Optional[int] = None):
    """
    Initialize the global LLM concurrency manager.
    
    Should be called once at application startup.
    
    Args:
        max_concurrent: Override the limit from config (optional)
    """
    global _global_manager
    
    if max_concurrent is None:
        from modules.concurrency_config import get_concurrency_config
        config = get_concurrency_config()
        max_concurrent = config.llm_semaphore_limit
    
    _global_manager = LLMConcurrencyManager(max_concurrent=max_concurrent)
    logger.info(f"Initialized global LLM concurrency manager (max_concurrent={max_concurrent})")


@asynccontextmanager
async def get_llm_semaphore(
    timeout: Optional[float] = None,
    priority: LLMPriority = LLMPriority.NORMAL,
    source: str = "unknown",
):
    """
    Async context manager for LLM call concurrency control.
    
    Usage:
        # Default (NORMAL priority)
        async with get_llm_semaphore():
            response = await llm.ainvoke(messages)
        
        # With priority
        async with get_llm_semaphore(priority=LLMPriority.CRITICAL):
            response = await llm.ainvoke(messages)
    
    Args:
        timeout: Maximum time to wait for slot (default: None = wait forever)
        priority: Request priority level (default: NORMAL)
        source: Source identifier for metrics/logging
    """
    manager = _get_manager()
    async with manager.acquire_async(timeout=timeout, priority=priority, source=source):
        yield


@contextmanager
def get_llm_semaphore_sync(
    timeout: Optional[float] = None,
    priority: LLMPriority = LLMPriority.NORMAL,
):
    """
    Sync context manager for LLM call concurrency control.
    
    Usage:
        # Default (NORMAL priority)
        with get_llm_semaphore_sync():
            response = llm.invoke(messages)
        
        # With priority
        with get_llm_semaphore_sync(priority=LLMPriority.LOW):
            response = llm.invoke(messages)
    
    Args:
        timeout: Maximum time to wait for slot (default: None = wait forever)
        priority: Request priority level (default: NORMAL)
    """
    manager = _get_manager()
    with manager.acquire_sync(timeout=timeout, priority=priority):
        yield


async def call_llm_with_concurrency_control(
    llm_func: Callable[..., T],
    *args,
    timeout: Optional[float] = None,
    priority: LLMPriority = LLMPriority.NORMAL,
    **kwargs
) -> T:
    """
    Call an async LLM function with concurrency control.
    
    Usage:
        response = await call_llm_with_concurrency_control(
            llm.ainvoke, 
            messages,
            timeout=60.0,
            priority=LLMPriority.CRITICAL
        )
    
    Args:
        llm_func: Async function to call
        *args: Positional arguments for the function
        timeout: Maximum time to wait for slot
        priority: Request priority level
        **kwargs: Keyword arguments for the function
        
    Returns:
        Result from llm_func
    """
    async with get_llm_semaphore(timeout=timeout, priority=priority):
        return await llm_func(*args, **kwargs)


def call_llm_with_concurrency_control_sync(
    llm_func: Callable[..., T],
    *args,
    timeout: Optional[float] = None,
    priority: LLMPriority = LLMPriority.NORMAL,
    **kwargs
) -> T:
    """
    Call a sync LLM function with concurrency control.
    
    Usage:
        response = call_llm_with_concurrency_control_sync(
            llm.invoke, 
            messages,
            timeout=60.0,
            priority=LLMPriority.LOW
        )
    
    Args:
        llm_func: Sync function to call
        *args: Positional arguments for the function
        timeout: Maximum time to wait for slot
        priority: Request priority level
        **kwargs: Keyword arguments for the function
        
    Returns:
        Result from llm_func
    """
    with get_llm_semaphore_sync(timeout=timeout, priority=priority):
        return llm_func(*args, **kwargs)


def get_llm_concurrency_metrics() -> dict:
    """Get metrics from the LLM concurrency manager."""
    manager = _get_manager()
    return manager.get_metrics()


def with_llm_concurrency(
    timeout: Optional[float] = None,
    priority: LLMPriority = LLMPriority.NORMAL,
):
    """
    Decorator for async functions that make LLM calls.
    
    Usage:
        @with_llm_concurrency(timeout=60.0, priority=LLMPriority.LOW)
        async def my_llm_function(messages):
            return await llm.ainvoke(messages)
    
    Args:
        timeout: Maximum time to wait for slot
        priority: Request priority level
    """
    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @wraps(func)
        async def wrapper(*args, **kwargs) -> T:
            async with get_llm_semaphore(timeout=timeout, priority=priority):
                return await func(*args, **kwargs)
        return wrapper
    return decorator


def with_llm_concurrency_sync(
    timeout: Optional[float] = None,
    priority: LLMPriority = LLMPriority.NORMAL,
):
    """
    Decorator for sync functions that make LLM calls.
    
    Usage:
        @with_llm_concurrency_sync(timeout=60.0, priority=LLMPriority.LOW)
        def my_llm_function(messages):
            return llm.invoke(messages)
    
    Args:
        timeout: Maximum time to wait for slot
        priority: Request priority level
    """
    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @wraps(func)
        def wrapper(*args, **kwargs) -> T:
            with get_llm_semaphore_sync(timeout=timeout, priority=priority):
                return func(*args, **kwargs)
        return wrapper
    return decorator


# Re-export priority types for convenience
__all__ = [
    'LLMPriority',
    'LLMConcurrencyManager',
    'get_llm_semaphore',
    'get_llm_semaphore_sync',
    'get_llm_concurrency_manager',
    'get_llm_concurrency_metrics',
    'initialize_llm_concurrency',
    'call_llm_with_concurrency_control',
    'call_llm_with_concurrency_control_sync',
    'with_llm_concurrency',
    'with_llm_concurrency_sync',
]
