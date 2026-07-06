"""
Agent Timeline System

Provides unified timeline visualization of agent actions across the platform.
Aggregates events from multiple sources (messages, tasks, tool_calls, etc.)
into a single view with parent-child relationships for branching visualization.

Components:
- event_aggregator: Normalizes events from source tables into AgentEvent format
- broadcaster: WebSocket broadcasting for real-time updates
- emitters: Convenience functions for emitting events from code paths
"""

from .event_aggregator import (
    EventAggregator,
    normalize_message_events,
    normalize_task_event,
    normalize_tool_call_event,
    normalize_memory_event,
    emit_timeline_event,
)

from .emitters import (
    emit_message_event,
    emit_task_event,
    emit_tool_call_event,
    emit_checkin_event,
    emit_workflow_event,
    emit_memory_event,
)

__all__ = [
    "EventAggregator",
    "normalize_message_events",
    "normalize_task_event",
    "normalize_tool_call_event",
    "normalize_memory_event",
    "emit_timeline_event",
    "emit_message_event",
    "emit_task_event",
    "emit_tool_call_event",
    "emit_checkin_event",
    "emit_workflow_event",
    "emit_memory_event",
]

