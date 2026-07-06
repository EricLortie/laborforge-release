"""
Combining triggers for complex scheduling logic.

APScheduler Pattern: Compose triggers using boolean logic (OR, AND)
to create sophisticated scheduling scenarios.

Examples:
    - Run at 9 AM weekdays OR every 4 hours on weekends
    - Run every 2 months AND only on weekdays
"""

import logging
from datetime import datetime, timezone
from typing import List, Optional

from .base import Trigger

logger = logging.getLogger(__name__)


class OrTrigger(Trigger):
    """
    Logical OR combination of multiple triggers.
    
    APScheduler Pattern: Run when ANY of the component triggers would fire.
    
    Use Cases:
    - Different schedules for weekdays vs weekends
    - Multiple time windows (morning OR evening)
    - Fallback scheduling
    
    Examples:
        >>> from .cron import CronTrigger
        >>> from .interval import IntervalTrigger
        >>> 
        >>> # Run at 9 AM weekdays OR every 4 hours on weekends
        >>> weekday = CronTrigger(hour=9, minute=0, day_of_week='mon-fri')
        >>> weekend = CronTrigger(hour='*/4', day_of_week='sat-sun')
        >>> trigger = OrTrigger([weekday, weekend])
    """
    
    def __init__(self, triggers: List[Trigger]):
        """
        Initialize OR trigger.
        
        Args:
            triggers: List of triggers to combine with OR logic
            
        Raises:
            ValueError: If triggers list is empty
        """
        if not triggers:
            raise ValueError("OrTrigger requires at least one trigger")
        
        self.triggers = triggers
        logger.debug(f"OrTrigger created with {len(triggers)} triggers")
    
    def next(self, previous_fire_time: Optional[datetime] = None) -> Optional[datetime]:
        """
        Calculate next fire time (earliest across all triggers).
        
        Returns:
            Earliest next fire time from any trigger, or None if no triggers can fire
        """
        next_times = []
        
        for trigger in self.triggers:
            next_time = trigger.next(previous_fire_time)
            if next_time is not None:
                next_times.append(next_time)
        
        if not next_times:
            logger.debug("OrTrigger: No triggers can fire")
            return None
        
        # Return the earliest time
        earliest = min(next_times)
        logger.debug(
            f"OrTrigger: Next fire at {earliest.isoformat()} "
            f"(earliest of {len(next_times)} options)"
        )
        return earliest
    
    def __getstate__(self) -> dict:
        """Serialize trigger state."""
        return {
            'triggers': [
                {
                    'type': trigger.__class__.__name__,
                    'state': trigger.__getstate__()
                }
                for trigger in self.triggers
            ]
        }
    
    def __setstate__(self, state: dict):
        """Deserialize trigger state."""
        # Import trigger classes
        from . import DateTrigger, IntervalTrigger, CronTrigger
        
        trigger_classes = {
            'DateTrigger': DateTrigger,
            'IntervalTrigger': IntervalTrigger,
            'CronTrigger': CronTrigger,
            'OrTrigger': OrTrigger,
            'AndTrigger': AndTrigger
        }
        
        self.triggers = []
        for trigger_data in state['triggers']:
            trigger_type = trigger_data['type']
            trigger_state = trigger_data['state']
            
            # Create trigger instance
            trigger_class = trigger_classes.get(trigger_type)
            if not trigger_class:
                logger.warning(f"Unknown trigger type: {trigger_type}")
                continue
            
            trigger = trigger_class.__new__(trigger_class)
            trigger.__setstate__(trigger_state)
            self.triggers.append(trigger)
    
    def __repr__(self) -> str:
        return f"OrTrigger({len(self.triggers)} triggers)"


class AndTrigger(Trigger):
    """
    Logical AND combination of multiple triggers.
    
    APScheduler Pattern: Run only when ALL component triggers agree on a time.
    
    Implementation Strategy:
    - Iterate through candidate times from first trigger
    - Check if all other triggers also fire at that time (with small tolerance)
    - Return first time that satisfies all triggers
    
    Use Cases:
    - Run every 2 months AND only on weekdays
    - Run at specific interval AND only during business hours
    - Complex time constraints
    
    Examples:
        >>> from .cron import CronTrigger
        >>> from .interval import IntervalTrigger
        >>> 
        >>> # Run every 2 hours, but only on weekdays 9-5
        >>> interval = IntervalTrigger(hours=2)
        >>> business_hours = CronTrigger(hour='9-17', day_of_week='mon-fri')
        >>> trigger = AndTrigger([interval, business_hours])
    """
    
    MAX_ITERATIONS = 1000  # Safety limit to prevent infinite loops
    
    def __init__(self, triggers: List[Trigger]):
        """
        Initialize AND trigger.
        
        Args:
            triggers: List of triggers to combine with AND logic
            
        Raises:
            ValueError: If triggers list has fewer than 2 elements
        """
        if len(triggers) < 2:
            raise ValueError("AndTrigger requires at least two triggers")
        
        self.triggers = triggers
        logger.debug(f"AndTrigger created with {len(triggers)} triggers")
    
    def next(self, previous_fire_time: Optional[datetime] = None) -> Optional[datetime]:
        """
        Calculate next fire time (must satisfy ALL triggers).
        
        Algorithm:
        1. Get next time from first trigger
        2. Check if all other triggers would fire at that time
        3. If yes, return it
        4. If no, advance to next candidate and repeat
        
        Returns:
            Next time that satisfies all triggers, or None if none found
        """
        # Start with the first trigger
        base_trigger = self.triggers[0]
        candidate_time = base_trigger.next(previous_fire_time)
        
        iterations = 0
        while candidate_time and iterations < self.MAX_ITERATIONS:
            iterations += 1
            
            # Check if all other triggers agree on this time
            all_match = True
            for trigger in self.triggers[1:]:
                trigger_next = trigger.next(previous_fire_time)
                
                # Check if this trigger would fire at or before candidate time
                if trigger_next is None or trigger_next > candidate_time:
                    all_match = False
                    break
            
            if all_match:
                logger.debug(
                    f"AndTrigger: Found matching time {candidate_time.isoformat()} "
                    f"after {iterations} iterations"
                )
                return candidate_time
            
            # Try next candidate
            previous_fire_time = candidate_time
            candidate_time = base_trigger.next(candidate_time)
        
        if iterations >= self.MAX_ITERATIONS:
            logger.warning(
                f"AndTrigger: Hit max iterations ({self.MAX_ITERATIONS}), "
                "unable to find matching time"
            )
        else:
            logger.debug("AndTrigger: No matching time found")
        
        return None
    
    def __getstate__(self) -> dict:
        """Serialize trigger state."""
        return {
            'triggers': [
                {
                    'type': trigger.__class__.__name__,
                    'state': trigger.__getstate__()
                }
                for trigger in self.triggers
            ]
        }
    
    def __setstate__(self, state: dict):
        """Deserialize trigger state."""
        # Import trigger classes
        from . import DateTrigger, IntervalTrigger, CronTrigger
        
        trigger_classes = {
            'DateTrigger': DateTrigger,
            'IntervalTrigger': IntervalTrigger,
            'CronTrigger': CronTrigger,
            'OrTrigger': OrTrigger,
            'AndTrigger': AndTrigger
        }
        
        self.triggers = []
        for trigger_data in state['triggers']:
            trigger_type = trigger_data['type']
            trigger_state = trigger_data['state']
            
            # Create trigger instance
            trigger_class = trigger_classes.get(trigger_type)
            if not trigger_class:
                logger.warning(f"Unknown trigger type: {trigger_type}")
                continue
            
            trigger = trigger_class.__new__(trigger_class)
            trigger.__setstate__(trigger_state)
            self.triggers.append(trigger)
    
    def __repr__(self) -> str:
        return f"AndTrigger({len(self.triggers)} triggers)"


