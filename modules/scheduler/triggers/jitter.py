"""
Jitter implementation for load spreading.

APScheduler Pattern: Add random delays to scheduled execution times
to prevent thundering herd problems when many tasks are scheduled
for the same time.

Use Cases:
- Prevent API rate limiting (spread requests)
- Distribute database load
- Avoid resource contention
- Smooth out traffic spikes
"""

import logging
import random
from datetime import datetime, timedelta
from typing import Optional

from .base import Trigger

logger = logging.getLogger(__name__)


def apply_jitter(
    fire_time: datetime,
    max_jitter: timedelta
) -> datetime:
    """
    Add random jitter to a fire time.
    
    APScheduler Pattern: Randomly delay execution by 0 to max_jitter
    to spread load across time.
    
    Args:
        fire_time: Original scheduled fire time
        max_jitter: Maximum random delay to add
        
    Returns:
        Fire time with random jitter applied
        
    Examples:
        >>> from datetime import datetime, timedelta, timezone
        >>> fire_time = datetime(2025, 10, 9, 14, 0, tzinfo=timezone.utc)
        >>> max_jitter = timedelta(seconds=30)
        >>> jittered = apply_jitter(fire_time, max_jitter)
        >>> # Result will be between 14:00:00 and 14:00:30
    """
    if max_jitter.total_seconds() <= 0:
        return fire_time
    
    # Generate random jitter between 0 and max_jitter
    jitter_seconds = random.uniform(0, max_jitter.total_seconds())
    jitter = timedelta(seconds=jitter_seconds)
    
    jittered_time = fire_time + jitter
    
    logger.debug(
        f"Applied jitter: {fire_time.isoformat()} -> "
        f"{jittered_time.isoformat()} "
        f"(+{jitter_seconds:.2f}s)"
    )
    
    return jittered_time


class JitteredTrigger(Trigger):
    """
    Wrapper that adds jitter to any trigger.
    
    APScheduler Pattern: Decorator pattern to add jitter to existing triggers
    without modifying their logic.
    
    Benefits:
    - Prevents thundering herd (many tasks at once)
    - Spreads load over time
    - Reduces resource contention
    - Improves system stability
    
    Examples:
        >>> from .interval import IntervalTrigger
        >>> from datetime import timedelta
        >>> 
        >>> # Run every hour with up to 5 minutes of random jitter
        >>> base_trigger = IntervalTrigger(hours=1)
        >>> trigger = JitteredTrigger(base_trigger, max_jitter=timedelta(minutes=5))
        >>> 
        >>> # If base trigger says "run at 14:00",
        >>> # jittered trigger might say "run at 14:02:37"
    """
    
    def __init__(self, trigger: Trigger, max_jitter: timedelta):
        """
        Initialize jittered trigger.
        
        Args:
            trigger: Base trigger to wrap
            max_jitter: Maximum random delay to add (positive timedelta)
            
        Raises:
            ValueError: If max_jitter is negative
        """
        if max_jitter.total_seconds() < 0:
            raise ValueError("max_jitter must be non-negative")
        
        self.trigger = trigger
        self.max_jitter = max_jitter
        
        logger.debug(
            f"JitteredTrigger created: base={trigger}, "
            f"max_jitter={max_jitter.total_seconds()}s"
        )
    
    def next(self, previous_fire_time: Optional[datetime] = None) -> Optional[datetime]:
        """
        Calculate next fire time with jitter applied.
        
        Returns:
            Next fire time from base trigger, plus random jitter
        """
        # Get base fire time
        base_fire_time = self.trigger.next(previous_fire_time)
        
        if base_fire_time is None:
            return None
        
        # Apply jitter
        return apply_jitter(base_fire_time, self.max_jitter)
    
    def __getstate__(self) -> dict:
        """Serialize trigger state."""
        return {
            'trigger': {
                'type': self.trigger.__class__.__name__,
                'state': self.trigger.__getstate__()
            },
            'max_jitter_seconds': self.max_jitter.total_seconds()
        }
    
    def __setstate__(self, state: dict):
        """Deserialize trigger state."""
        # Import trigger classes
        from . import DateTrigger, IntervalTrigger, CronTrigger, OrTrigger, AndTrigger
        
        trigger_classes = {
            'DateTrigger': DateTrigger,
            'IntervalTrigger': IntervalTrigger,
            'CronTrigger': CronTrigger,
            'OrTrigger': OrTrigger,
            'AndTrigger': AndTrigger,
            'JitteredTrigger': JitteredTrigger
        }
        
        # Restore base trigger
        trigger_data = state['trigger']
        trigger_type = trigger_data['type']
        trigger_state = trigger_data['state']
        
        trigger_class = trigger_classes.get(trigger_type)
        if not trigger_class:
            raise ValueError(f"Unknown trigger type: {trigger_type}")
        
        self.trigger = trigger_class.__new__(trigger_class)
        self.trigger.__setstate__(trigger_state)
        
        # Restore max_jitter
        self.max_jitter = timedelta(seconds=state['max_jitter_seconds'])
    
    def __repr__(self) -> str:
        return f"JitteredTrigger({self.trigger}, max_jitter={self.max_jitter})"


def create_jittered_trigger(
    base_trigger: Trigger,
    enable_jitter: bool,
    max_jitter: timedelta
) -> Trigger:
    """
    Convenience function to conditionally add jitter to a trigger.
    
    APScheduler Pattern: Factory function for creating triggers with
    optional jitter based on configuration.
    
    Args:
        base_trigger: The base trigger to potentially wrap
        enable_jitter: Whether to apply jitter
        max_jitter: Maximum jitter to apply (if enabled)
        
    Returns:
        JitteredTrigger if enabled, otherwise base_trigger unchanged
        
    Example:
        >>> from .interval import IntervalTrigger
        >>> from datetime import timedelta
        >>> 
        >>> base = IntervalTrigger(minutes=30)
        >>> 
        >>> # With jitter
        >>> trigger = create_jittered_trigger(base, True, timedelta(seconds=60))
        >>> isinstance(trigger, JitteredTrigger)  # True
        >>> 
        >>> # Without jitter
        >>> trigger = create_jittered_trigger(base, False, timedelta(seconds=60))
        >>> isinstance(trigger, JitteredTrigger)  # False
    """
    if enable_jitter and max_jitter.total_seconds() > 0:
        logger.debug(f"Creating jittered trigger with max_jitter={max_jitter}")
        return JitteredTrigger(base_trigger, max_jitter)
    
    return base_trigger


