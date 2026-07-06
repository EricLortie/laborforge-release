"""
Trigger abstractions for the LaborForge unified task scheduler.

This module provides flexible trigger systems following APScheduler patterns,
enabling complex scheduling scenarios beyond basic cron expressions.
"""

from .base import Trigger
from .date import DateTrigger
from .interval import IntervalTrigger
from .cron import CronTrigger
from .combining import OrTrigger, AndTrigger
from .jitter import JitteredTrigger, apply_jitter, create_jittered_trigger
from .serialization import (
    serialize_trigger,
    deserialize_trigger,
    trigger_from_cron,
    trigger_to_cron,
    migrate_task_to_trigger,
    get_trigger_for_task
)

__all__ = [
    # Base classes
    "Trigger",
    
    # Concrete triggers
    "DateTrigger",
    "IntervalTrigger",
    "CronTrigger",
    
    # Combining triggers
    "OrTrigger",
    "AndTrigger",
    
    # Jitter
    "JitteredTrigger",
    "apply_jitter",
    "create_jittered_trigger",
    
    # Serialization
    "serialize_trigger",
    "deserialize_trigger",
    "trigger_from_cron",
    "trigger_to_cron",
    "migrate_task_to_trigger",
    "get_trigger_for_task",
]

