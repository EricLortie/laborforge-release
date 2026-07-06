"""
LLM Priority System - Priority Levels and Constants

This module defines the unified priority levels used across all LLM-calling
systems in LaborForge:
- Interactive chat (CRITICAL)
- Background Celery tasks
- Scheduled workflows
- RAG processing

Priority ensures interactive user chat always gets resources first,
while background tasks are processed opportunistically.

The module also provides context variables for threading priority through
async and sync code paths without modifying every function signature.
"""

from enum import IntEnum
from dataclasses import dataclass
from typing import Dict, Optional
from contextvars import ContextVar
import os
import threading
import logging

from modules.utils import safe_int_env

logger = logging.getLogger(__name__)


class LLMPriority(IntEnum):
    """
    Priority levels for LLM requests.
    
    Lower number = higher priority (processed first).
    
    Slot allocation defaults (configurable via environment):
    - CRITICAL: 60% of available slots (interactive chat)
    - HIGH: 20% of slots (time-sensitive automation)
    - NORMAL: 15% of slots (scheduled tasks)
    - LOW: 5% of slots (background processing)
    - DEFERRED: 0% reserved, opportunistic only
    """
    CRITICAL = 1   # Interactive chat, voice - user waiting
    HIGH = 2       # Email responses, urgent notifications
    NORMAL = 3     # Scheduled tasks, agent check-ins
    LOW = 4        # RAG vectorization, memory extraction
    DEFERRED = 5   # Analytics, dashboard snapshots - can wait indefinitely


@dataclass
class PrioritySlotConfig:
    """Configuration for priority-based slot allocation."""
    
    # Percentage of total slots reserved for each priority
    critical_percent: int = 60
    high_percent: int = 20
    normal_percent: int = 15
    low_percent: int = 5
    deferred_percent: int = 0  # Opportunistic only
    
    # Maximum wait times before forced execution (starvation prevention)
    # None = wait indefinitely
    critical_max_wait_seconds: Optional[float] = 5.0
    high_max_wait_seconds: Optional[float] = 30.0
    normal_max_wait_seconds: Optional[float] = 120.0
    low_max_wait_seconds: Optional[float] = 600.0  # 10 minutes
    deferred_max_wait_seconds: Optional[float] = None  # Indefinite
    
    # Preemption settings (advanced)
    allow_preemption: bool = False
    preemption_grace_ms: int = 1000
    
    def get_slot_percent(self, priority: LLMPriority) -> int:
        """Get slot percentage for a priority level."""
        mapping = {
            LLMPriority.CRITICAL: self.critical_percent,
            LLMPriority.HIGH: self.high_percent,
            LLMPriority.NORMAL: self.normal_percent,
            LLMPriority.LOW: self.low_percent,
            LLMPriority.DEFERRED: self.deferred_percent,
        }
        return mapping.get(priority, 0)
    
    def get_max_wait_seconds(self, priority: LLMPriority) -> Optional[float]:
        """Get maximum wait time for a priority level."""
        mapping = {
            LLMPriority.CRITICAL: self.critical_max_wait_seconds,
            LLMPriority.HIGH: self.high_max_wait_seconds,
            LLMPriority.NORMAL: self.normal_max_wait_seconds,
            LLMPriority.LOW: self.low_max_wait_seconds,
            LLMPriority.DEFERRED: self.deferred_max_wait_seconds,
        }
        return mapping.get(priority)
    
    def calculate_slots(self, total_slots: int) -> Dict[LLMPriority, int]:
        """
        Calculate actual slot counts from percentages.
        
        Ensures at least 1 slot for CRITICAL, and remaining slots
        are distributed proportionally.
        """
        slots = {}
        
        # CRITICAL always gets at least 1 slot
        critical_slots = max(1, int(total_slots * self.critical_percent / 100))
        slots[LLMPriority.CRITICAL] = critical_slots
        
        remaining = total_slots - critical_slots
        
        # Distribute remaining slots (may round down)
        if remaining > 0:
            other_total = self.high_percent + self.normal_percent + self.low_percent
            if other_total > 0:
                slots[LLMPriority.HIGH] = max(0, int(remaining * self.high_percent / other_total))
                slots[LLMPriority.NORMAL] = max(0, int(remaining * self.normal_percent / other_total))
                slots[LLMPriority.LOW] = max(0, int(remaining * self.low_percent / other_total))
            else:
                slots[LLMPriority.HIGH] = 0
                slots[LLMPriority.NORMAL] = 0
                slots[LLMPriority.LOW] = 0
        else:
            slots[LLMPriority.HIGH] = 0
            slots[LLMPriority.NORMAL] = 0
            slots[LLMPriority.LOW] = 0
        
        # DEFERRED never gets reserved slots
        slots[LLMPriority.DEFERRED] = 0
        
        return slots


def get_priority_slot_config() -> PrioritySlotConfig:
    """
    Get priority slot configuration from environment variables.
    
    Environment variables:
    - LLM_PRIORITY_CRITICAL_PERCENT (default: 60)
    - LLM_PRIORITY_HIGH_PERCENT (default: 20)
    - LLM_PRIORITY_NORMAL_PERCENT (default: 15)
    - LLM_PRIORITY_LOW_PERCENT (default: 5)
    - LLM_PRIORITY_ALLOW_PREEMPTION (default: false)
    """
    return PrioritySlotConfig(
        critical_percent=safe_int_env("LLM_PRIORITY_CRITICAL_PERCENT", 60),
        high_percent=safe_int_env("LLM_PRIORITY_HIGH_PERCENT", 20),
        normal_percent=safe_int_env("LLM_PRIORITY_NORMAL_PERCENT", 15),
        low_percent=safe_int_env("LLM_PRIORITY_LOW_PERCENT", 5),
        allow_preemption=os.getenv("LLM_PRIORITY_ALLOW_PREEMPTION", "false").lower() == "true",
    )


# Mapping from Celery queue names to LLM priorities
CELERY_QUEUE_TO_PRIORITY: Dict[str, LLMPriority] = {
    "high_priority": LLMPriority.HIGH,
    "default": LLMPriority.NORMAL,
    "low_priority": LLMPriority.LOW,
}


# Mapping from source types to default priorities
SOURCE_TO_DEFAULT_PRIORITY: Dict[str, LLMPriority] = {
    "chat": LLMPriority.CRITICAL,
    "voice": LLMPriority.CRITICAL,
    "api_invoke": LLMPriority.CRITICAL,
    "email_response": LLMPriority.HIGH,
    "webhook": LLMPriority.HIGH,
    "scheduled_task": LLMPriority.NORMAL,
    "agent_checkin": LLMPriority.NORMAL,
    "rag_processing": LLMPriority.LOW,
    "memory_extraction": LLMPriority.LOW,
    "memory_consolidation": LLMPriority.DEFERRED,
    "analytics": LLMPriority.DEFERRED,
    "dashboard": LLMPriority.DEFERRED,
}


def get_priority_for_source(source: str) -> LLMPriority:
    """
    Get the default priority for a request source.
    
    Args:
        source: The source of the LLM request (e.g., "chat", "rag_processing")
        
    Returns:
        The appropriate LLMPriority level
    """
    return SOURCE_TO_DEFAULT_PRIORITY.get(source, LLMPriority.NORMAL)


# =========================================================================
# Context Variables for Threading Priority
# =========================================================================
# These allow priority to be set at the start of a request and automatically
# picked up by LLM calls deep in the call stack.

# For async code paths
_async_priority_context: ContextVar[LLMPriority] = ContextVar(
    'llm_priority', 
    default=LLMPriority.NORMAL
)

# For sync code paths (thread-local)
_sync_priority_context = threading.local()


def set_current_priority(priority: LLMPriority) -> None:
    """
    Set the current LLM priority for this execution context.
    
    Call this at the start of a request/task to set the priority that
    will be used by all subsequent LLM calls in this context.
    
    Args:
        priority: The priority level for LLM calls in this context
    """
    # Set for async context
    _async_priority_context.set(priority)
    # Set for sync/thread context
    _sync_priority_context.priority = priority


def get_current_priority() -> LLMPriority:
    """
    Get the current LLM priority for this execution context.
    
    Returns:
        The priority level set for this context, or NORMAL if not set
    """
    # Try async context first
    try:
        return _async_priority_context.get()
    except LookupError:
        pass
    
    # Fall back to thread-local
    return getattr(_sync_priority_context, 'priority', LLMPriority.NORMAL)


def reset_current_priority() -> None:
    """Reset the current priority to default (NORMAL)."""
    _async_priority_context.set(LLMPriority.NORMAL)
    _sync_priority_context.priority = LLMPriority.NORMAL


class priority_context:
    """
    Context manager for setting LLM priority for a block of code.
    
    Usage:
        with priority_context(LLMPriority.CRITICAL):
            # All LLM calls in this block use CRITICAL priority
            response = await agent.invoke(messages)
        
        # Or for async:
        async with priority_context(LLMPriority.LOW):
            response = await process_document()
    """
    
    def __init__(self, priority: LLMPriority, source: str = "unknown"):
        self.priority = priority
        self.source = source
        self._previous_priority: Optional[LLMPriority] = None
        self._token = None
    
    def __enter__(self):
        self._previous_priority = get_current_priority()
        set_current_priority(self.priority)
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        if self._previous_priority is not None:
            set_current_priority(self._previous_priority)
        else:
            reset_current_priority()
        return False
    
    async def __aenter__(self):
        self._previous_priority = get_current_priority()
        self._token = _async_priority_context.set(self.priority)
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self._token is not None:
            try:
                _async_priority_context.reset(self._token)
            except ValueError:
                # Tokens are only valid in the same asyncio context/Task that issued
                # ContextVar.set(). Streaming generators, cancellation, timeouts, or
                # subprocess/worker teardown can invalidate them and asyncio logs
                # "Task exception was never retrieved" + ValueError on reset.
                logger.warning(
                    "llm_priority async reset failed (invalid ContextVar token); "
                    "restoring previous priority explicitly (source=%s)",
                    self.source,
                )
                if self._previous_priority is not None:
                    set_current_priority(self._previous_priority)
                else:
                    reset_current_priority()
        elif self._previous_priority is not None:
            set_current_priority(self._previous_priority)
        else:
            reset_current_priority()
        return False

