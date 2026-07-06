"""
Date trigger for one-time task execution.

APScheduler Pattern: Schedule a task to run once at a specific date/time.
"""

import logging
from datetime import datetime, timezone
from typing import Optional

from .base import Trigger

logger = logging.getLogger(__name__)


class DateTrigger(Trigger):
    """
    One-time execution at a specific date/time.
    
    APScheduler Pattern: Run a task once at a specific moment.
    Perfect for:
    - Reminders
    - One-off tasks
    - Scheduled events
    
    Examples:
        >>> from datetime import datetime, timedelta, timezone
        >>> run_time = datetime.now(timezone.utc) + timedelta(hours=1)
        >>> trigger = DateTrigger(run_time=run_time)
        >>> trigger.next()  # Returns run_time
        >>> trigger.next(run_time)  # Returns None (already fired)
    """
    
    def __init__(self, run_time: datetime):
        """
        Initialize date trigger.
        
        Args:
            run_time: When to run the task (timezone-aware datetime)
            
        Raises:
            ValueError: If run_time is not timezone-aware
        """
        if run_time.tzinfo is None:
            raise ValueError("run_time must be timezone-aware")
        
        self.run_time = run_time
        self._has_fired = False
        
        logger.debug(f"DateTrigger created for {run_time.isoformat()}")
    
    def next(self, previous_fire_time: Optional[datetime] = None) -> Optional[datetime]:
        """
        Calculate next fire time (once only).
        
        Returns:
            run_time if not yet fired, None otherwise
        """
        if previous_fire_time is None:
            # First run - return the scheduled time if it's in the future
            now = datetime.now(timezone.utc)
            if self.run_time > now:
                logger.debug(f"DateTrigger: Next fire at {self.run_time.isoformat()}")
                return self.run_time
            else:
                logger.warning(
                    f"DateTrigger: run_time {self.run_time.isoformat()} is in the past"
                )
                return None
        
        # Already fired, no more runs
        logger.debug("DateTrigger: Already fired, no more runs")
        return None
    
    def __getstate__(self) -> dict:
        """Serialize trigger state."""
        return {
            'run_time': self.run_time.isoformat(),
            'has_fired': self._has_fired
        }
    
    def __setstate__(self, state: dict):
        """Deserialize trigger state."""
        self.run_time = datetime.fromisoformat(state['run_time'])
        self._has_fired = state.get('has_fired', False)
    
    def __repr__(self) -> str:
        return f"DateTrigger(run_time={self.run_time.isoformat()})"


