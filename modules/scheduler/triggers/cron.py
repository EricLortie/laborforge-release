"""
Cron trigger for cron-style scheduling.

APScheduler Pattern: Use cron expressions for complex scheduling.
"""

import logging
from datetime import datetime, timezone
from typing import Optional

from croniter import croniter

from .base import Trigger

logger = logging.getLogger(__name__)


class CronTrigger(Trigger):
    """
    Cron-style scheduling with cron expressions.
    
    APScheduler Pattern: Use traditional cron syntax for scheduling.
    Perfect for:
    - Business hours scheduling
    - Specific day-of-week tasks
    - Complex time patterns
    
    Cron Format: minute hour day month day_of_week
    
    Examples:
        >>> # Run at 9 AM every weekday
        >>> trigger = CronTrigger(hour=9, minute=0, day_of_week='mon-fri')
        
        >>> # Run every 15 minutes
        >>> trigger = CronTrigger.from_crontab('*/15 * * * *')
        
        >>> # Run at midnight on the 1st of every month
        >>> trigger = CronTrigger(hour=0, minute=0, day=1)
        
        >>> # Run at 2:30 PM on Fridays
        >>> trigger = CronTrigger(hour=14, minute=30, day_of_week='fri')
    """
    
    def __init__(
        self,
        minute: str = '*',
        hour: str = '*',
        day: str = '*',
        month: str = '*',
        day_of_week: str = '*',
        second: str = '0'
    ):
        """
        Initialize cron trigger.
        
        Args:
            minute: Minute (0-59) or '*'
            hour: Hour (0-23) or '*'
            day: Day of month (1-31) or '*'
            month: Month (1-12) or '*'
            day_of_week: Day of week (0-6 or mon-sun) or '*'
            second: Second (0-59) or '*' (default: 0)
            
        Raises:
            ValueError: If cron expression is invalid
        """
        # Build cron expression
        self.cron_expression = f"{second} {minute} {hour} {day} {month} {day_of_week}"
        
        # Validate by creating a croniter
        try:
            croniter(self.cron_expression, datetime.now(timezone.utc))
        except Exception as e:
            raise ValueError(f"Invalid cron expression: {e}")
        
        logger.debug(f"CronTrigger created: {self.cron_expression}")
    
    @classmethod
    def from_crontab(cls, crontab_expression: str) -> 'CronTrigger':
        """
        Create trigger from standard 5-field crontab expression.
        
        Args:
            crontab_expression: Standard crontab format (minute hour day month day_of_week)
            
        Returns:
            CronTrigger instance
            
        Example:
            >>> trigger = CronTrigger.from_crontab('0 9 * * 1-5')  # 9 AM weekdays
        """
        parts = crontab_expression.split()
        if len(parts) != 5:
            raise ValueError(
                "Crontab expression must have 5 fields: "
                "minute hour day month day_of_week"
            )
        
        minute, hour, day, month, day_of_week = parts
        return cls(
            minute=minute,
            hour=hour,
            day=day,
            month=month,
            day_of_week=day_of_week
        )
    
    def next(self, previous_fire_time: Optional[datetime] = None) -> Optional[datetime]:
        """
        Calculate next fire time using cron expression.
        
        Returns:
            Next scheduled fire time
        """
        if previous_fire_time is None:
            base_time = datetime.now(timezone.utc)
        else:
            base_time = previous_fire_time
        
        # Use croniter to calculate next fire time
        cron = croniter(self.cron_expression, base_time)
        next_time = cron.get_next(datetime)
        
        logger.debug(f"CronTrigger: Next fire at {next_time.isoformat()}")
        return next_time
    
    def __getstate__(self) -> dict:
        """Serialize trigger state."""
        return {
            'cron_expression': self.cron_expression
        }
    
    def __setstate__(self, state: dict):
        """Deserialize trigger state."""
        self.cron_expression = state['cron_expression']
    
    def __repr__(self) -> str:
        return f"CronTrigger('{self.cron_expression}')"


