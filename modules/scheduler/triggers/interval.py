"""
Interval trigger for recurring task execution at fixed intervals.

APScheduler Pattern: Run tasks at regular intervals (every N seconds/minutes/hours).
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from .base import Trigger

logger = logging.getLogger(__name__)


class IntervalTrigger(Trigger):
    """
    Fixed interval scheduling (every N time units).
    
    APScheduler Pattern: Run a task repeatedly at fixed intervals.
    Perfect for:
    - Periodic polling
    - Regular maintenance tasks
    - Data collection
    - Health checks
    
    Examples:
        >>> # Run every 30 minutes
        >>> trigger = IntervalTrigger(minutes=30)
        
        >>> # Run every 2 hours
        >>> trigger = IntervalTrigger(hours=2)
        
        >>> # Run every 5 seconds
        >>> trigger = IntervalTrigger(seconds=5)
        
        >>> # Start at specific time
        >>> from datetime import datetime, timezone
        >>> start = datetime(2025, 10, 10, 9, 0, tzinfo=timezone.utc)
        >>> trigger = IntervalTrigger(hours=1, start_time=start)
    """
    
    def __init__(
        self,
        weeks: int = 0,
        days: int = 0,
        hours: int = 0,
        minutes: int = 0,
        seconds: int = 0,
        start_time: Optional[datetime] = None
    ):
        """
        Initialize interval trigger.
        
        Args:
            weeks: Number of weeks between runs
            days: Number of days between runs
            hours: Number of hours between runs
            minutes: Number of minutes between runs
            seconds: Number of seconds between runs
            start_time: When to start (None = now)
            
        Raises:
            ValueError: If interval is zero or negative
            ValueError: If start_time is not timezone-aware
        """
        # Calculate total interval in seconds
        self.interval = timedelta(
            weeks=weeks,
            days=days,
            hours=hours,
            minutes=minutes,
            seconds=seconds
        )
        
        if self.interval.total_seconds() <= 0:
            raise ValueError("Interval must be positive")
        
        if start_time and start_time.tzinfo is None:
            raise ValueError("start_time must be timezone-aware")
        
        self.start_time = start_time
        
        logger.debug(
            f"IntervalTrigger created: interval={self.interval}, "
            f"start_time={start_time.isoformat() if start_time else 'now'}"
        )
    
    def next(self, previous_fire_time: Optional[datetime] = None) -> Optional[datetime]:
        """
        Calculate next fire time based on interval.
        
        Returns:
            Next scheduled fire time
        """
        if previous_fire_time is None:
            # First run
            if self.start_time:
                next_time = self.start_time
            else:
                next_time = datetime.now(timezone.utc)
            
            logger.debug(f"IntervalTrigger: First fire at {next_time.isoformat()}")
            return next_time
        
        # Subsequent runs: add interval to previous fire time
        next_time = previous_fire_time + self.interval
        logger.debug(f"IntervalTrigger: Next fire at {next_time.isoformat()}")
        return next_time
    
    def __getstate__(self) -> dict:
        """Serialize trigger state."""
        return {
            'interval_seconds': self.interval.total_seconds(),
            'start_time': self.start_time.isoformat() if self.start_time else None
        }
    
    def __setstate__(self, state: dict):
        """Deserialize trigger state."""
        self.interval = timedelta(seconds=state['interval_seconds'])
        start_time_str = state.get('start_time')
        self.start_time = datetime.fromisoformat(start_time_str) if start_time_str else None
    
    def __repr__(self) -> str:
        return f"IntervalTrigger(interval={self.interval})"


