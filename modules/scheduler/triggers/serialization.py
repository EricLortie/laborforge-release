"""
Trigger serialization and deserialization for database storage.

APScheduler Pattern: Serialize triggers to JSON for storage in the
task.trigger_config field, enabling complex triggers to be persisted
and restored.
"""

import logging
from typing import Any, Dict, Optional

from .base import Trigger
from .date import DateTrigger
from .interval import IntervalTrigger
from .cron import CronTrigger
from .combining import OrTrigger, AndTrigger
from .jitter import JitteredTrigger

logger = logging.getLogger(__name__)


# Registry of trigger types
TRIGGER_REGISTRY = {
    'DateTrigger': DateTrigger,
    'IntervalTrigger': IntervalTrigger,
    'CronTrigger': CronTrigger,
    'OrTrigger': OrTrigger,
    'AndTrigger': AndTrigger,
    'JitteredTrigger': JitteredTrigger
}


def serialize_trigger(trigger: Trigger) -> Dict[str, Any]:
    """
    Serialize a trigger to JSON-compatible dict.
    
    APScheduler Pattern: Convert trigger to dict that can be stored
    in database JSON field.
    
    Args:
        trigger: Trigger instance to serialize
        
    Returns:
        Dict containing trigger type and state
        
    Examples:
        >>> from .interval import IntervalTrigger
        >>> trigger = IntervalTrigger(minutes=30)
        >>> serialized = serialize_trigger(trigger)
        >>> serialized
        {
            'type': 'IntervalTrigger',
            'state': {'interval_seconds': 1800, 'start_time': None}
        }
    """
    trigger_type = trigger.__class__.__name__
    trigger_state = trigger.__getstate__()
    
    result = {
        'type': trigger_type,
        'state': trigger_state
    }
    
    logger.debug(f"Serialized trigger: {trigger_type}")
    return result


def deserialize_trigger(data: Dict[str, Any]) -> Optional[Trigger]:
    """
    Deserialize a trigger from JSON-compatible dict.
    
    APScheduler Pattern: Restore trigger from database storage.
    
    Args:
        data: Dict containing trigger type and state
        
    Returns:
        Reconstructed Trigger instance or None if error
        
    Examples:
        >>> data = {
        ...     'type': 'IntervalTrigger',
        ...     'state': {'interval_seconds': 1800, 'start_time': None}
        ... }
        >>> trigger = deserialize_trigger(data)
        >>> isinstance(trigger, IntervalTrigger)
        True
    """
    try:
        trigger_type = data.get('type')
        trigger_state = data.get('state')
        
        if not trigger_type or not trigger_state:
            logger.error("Invalid trigger data: missing type or state")
            return None
        
        # Look up trigger class
        trigger_class = TRIGGER_REGISTRY.get(trigger_type)
        if not trigger_class:
            logger.error(f"Unknown trigger type: {trigger_type}")
            return None
        
        # Create instance and restore state
        trigger = trigger_class.__new__(trigger_class)
        trigger.__setstate__(trigger_state)
        
        logger.debug(f"Deserialized trigger: {trigger_type}")
        return trigger
        
    except Exception as e:
        logger.error(f"Error deserializing trigger: {e}", exc_info=True)
        return None


def trigger_from_cron(cron_expression: str) -> CronTrigger:
    """
    Convert legacy cron expression to CronTrigger.
    
    This provides backward compatibility for tasks that use
    the old cron_expression field.
    
    Args:
        cron_expression: Cron expression string
        
    Returns:
        CronTrigger instance
        
    Example:
        >>> trigger = trigger_from_cron('0 9 * * 1-5')
        >>> isinstance(trigger, CronTrigger)
        True
    """
    return CronTrigger.from_crontab(cron_expression)


def trigger_to_cron(trigger: Trigger) -> Optional[str]:
    """
    Extract cron expression from trigger if possible.
    
    This provides backward compatibility for code that expects
    a cron expression string.
    
    Args:
        trigger: Trigger instance
        
    Returns:
        Cron expression string or None if not a CronTrigger
        
    Example:
        >>> trigger = CronTrigger.from_crontab('0 9 * * 1-5')
        >>> trigger_to_cron(trigger)
        '0 0 9 * * 1-5'
    """
    if isinstance(trigger, CronTrigger):
        return trigger.cron_expression
    
    # For JitteredTrigger, try to unwrap
    if isinstance(trigger, JitteredTrigger):
        return trigger_to_cron(trigger.trigger)
    
    return None


def migrate_task_to_trigger(task_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Migrate a task from legacy cron_expression to trigger_config.
    
    This helper function converts old task definitions to the new
    trigger system.
    
    Args:
        task_data: Dict containing task fields
        
    Returns:
        Updated task_data with trigger_config added
        
    Example:
        >>> task = {
        ...     'task_id': 'daily_report',
        ...     'cron_expression': '0 9 * * *',
        ...     'status': 'pending'
        ... }
        >>> migrated = migrate_task_to_trigger(task)
        >>> 'trigger_config' in migrated
        True
    """
    # Check if already has trigger_config
    if 'trigger_config' in task_data and task_data['trigger_config']:
        logger.debug("Task already has trigger_config")
        return task_data
    
    # Check for legacy cron_expression
    cron_expression = task_data.get('cron_expression')
    if not cron_expression:
        logger.warning("Task has no cron_expression or trigger_config")
        return task_data
    
    # Convert to CronTrigger
    try:
        trigger = trigger_from_cron(cron_expression)
        trigger_config = serialize_trigger(trigger)
        
        task_data['trigger_config'] = trigger_config
        logger.info(
            f"Migrated task {task_data.get('task_id')} "
            f"from cron_expression to trigger_config"
        )
        
    except Exception as e:
        logger.error(
            f"Error migrating task {task_data.get('task_id')}: {e}",
            exc_info=True
        )
    
    return task_data


def get_trigger_for_task(task_data: Dict[str, Any]) -> Optional[Trigger]:
    """
    Get the trigger for a task, handling both new and legacy formats.
    
    This is the main function to use when loading a task's schedule.
    It handles:
    - New trigger_config format
    - Legacy cron_expression format
    - Migration between formats
    
    Args:
        task_data: Dict containing task fields
        
    Returns:
        Trigger instance or None if no valid trigger found
        
    Example:
        >>> task = {'cron_expression': '0 9 * * *'}
        >>> trigger = get_trigger_for_task(task)
        >>> isinstance(trigger, CronTrigger)
        True
    """
    # Try new trigger_config first
    trigger_config = task_data.get('trigger_config')
    if trigger_config:
        trigger = deserialize_trigger(trigger_config)
        if trigger:
            return trigger
    
    # Fall back to legacy cron_expression
    cron_expression = task_data.get('cron_expression')
    if cron_expression:
        logger.debug("Using legacy cron_expression for trigger")
        return trigger_from_cron(cron_expression)
    
    logger.warning("Task has no valid trigger configuration")
    return None


