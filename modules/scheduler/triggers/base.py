"""
Base trigger interface for the unified task scheduler.

Following APScheduler's Trigger pattern, this provides a clean abstraction
for different scheduling strategies.

APScheduler Best Practices:
- Abstract base class defines the contract
- Implementations must be serializable (for database storage)
- next() method calculates next fire time
- State management via __getstate__/__setstate__
"""

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Optional


class Trigger(ABC):
    """
    Abstract base for schedule triggers.
    
    This interface follows APScheduler's Trigger pattern, enabling
    different scheduling strategies to be composed and reused.
    
    Key Design Principles:
    - Stateless calculation of next fire time
    - Serializable state for database persistence
    - Timezone-aware datetime handling
    - No duplicate or backwards fire times
    
    APScheduler Pattern: Triggers are responsible for calculating
    when a task should run next, given the previous fire time.
    """
    
    @abstractmethod
    def next(self, previous_fire_time: Optional[datetime] = None) -> Optional[datetime]:
        """
        Calculate the next fire time.
        
        This is the core method that determines when a task should run next.
        
        Args:
            previous_fire_time: When the task last fired (None for first run)
            
        Returns:
            Next fire time (timezone-aware datetime) or None if no more runs
            
        Rules:
        - MUST return timezone-aware datetime or None
        - MUST NOT return a time <= previous_fire_time
        - MUST NOT return duplicate times
        - Returning None means task should not run again
        
        Examples:
            >>> trigger = IntervalTrigger(minutes=30)
            >>> trigger.next(None)  # First run
            datetime(2025, 10, 9, 14, 0, tzinfo=timezone.utc)
            >>> trigger.next(datetime(2025, 10, 9, 14, 0, tzinfo=timezone.utc))
            datetime(2025, 10, 9, 14, 30, tzinfo=timezone.utc)
        """
        pass
    
    @abstractmethod
    def __getstate__(self) -> dict:
        """
        Serialize trigger state for database persistence.
        
        APScheduler Pattern: Triggers must be serializable so they can
        be stored in the database alongside task definitions.
        
        Returns:
            Dict containing all state needed to reconstruct the trigger
            
        Example:
            >>> trigger = IntervalTrigger(minutes=30)
            >>> trigger.__getstate__()
            {'interval_seconds': 1800, 'start_time': None}
        """
        pass
    
    @abstractmethod
    def __setstate__(self, state: dict):
        """
        Deserialize trigger state from database.
        
        APScheduler Pattern: Restore trigger from serialized state.
        
        Args:
            state: Dict returned by __getstate__()
            
        Example:
            >>> state = {'interval_seconds': 1800, 'start_time': None}
            >>> trigger = IntervalTrigger.__new__(IntervalTrigger)
            >>> trigger.__setstate__(state)
        """
        pass
    
    def __repr__(self) -> str:
        """String representation for debugging."""
        return f"{self.__class__.__name__}()"


