"""
Workflow Execution Queue System

Provides queuing and priority-based execution management:
- Queue management (add, remove, reorder)
- Priority-based execution
- Concurrent execution limits
- Queue status tracking
- Cancellation support
"""

import logging
import asyncio
from typing import Dict, Any, List, Optional, Set
from datetime import datetime, timezone
from enum import Enum
from dataclasses import dataclass, field
from collections import deque
import uuid

logger = logging.getLogger(__name__)


class QueuePriority(Enum):
    """Priority levels for queued executions."""
    CRITICAL = 1
    HIGH = 2
    NORMAL = 3
    LOW = 4
    DEFERRED = 5


class QueueStatus(Enum):
    """Status of queue items."""
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class QueuedExecution:
    """
    Represents a queued workflow execution.
    """
    id: str
    workflow_id: int
    workflow_name: str
    input_state: Dict[str, Any]
    trigger_type: str
    triggered_by_user_id: Optional[int]
    priority: QueuePriority
    queued_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    status: QueueStatus = QueueStatus.QUEUED
    execution_id: Optional[int] = None  # Set when execution starts
    existing_execution_id: Optional[int] = None  # Adopt this DB execution record when running
    error: Optional[str] = None
    retry_count: int = 0
    max_retries: int = 3
    config_overrides: Dict[str, Any] = field(default_factory=dict)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "id": self.id,
            "workflow_id": self.workflow_id,
            "workflow_name": self.workflow_name,
            "trigger_type": self.trigger_type,
            "triggered_by_user_id": self.triggered_by_user_id,
            "priority": self.priority.value,
            "queued_at": self.queued_at.isoformat(),
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "status": self.status.value,
            "execution_id": self.execution_id,
            "existing_execution_id": self.existing_execution_id,
            "error": self.error,
            "retry_count": self.retry_count,
            "max_retries": self.max_retries
        }


class ExecutionQueue:
    """
    Manages workflow execution queue with priority and concurrency control.
    
    Features:
    - Priority-based execution
    - Concurrent execution limits
    - Automatic retries
    - Cancellation support
    - Queue monitoring
    """
    
    def __init__(self, max_concurrent_executions: int = 10):
        """
        Initialize execution queue.
        
        Args:
            max_concurrent_executions: Maximum number of concurrent executions
        """
        self.max_concurrent_executions = max_concurrent_executions
        
        # Queues by priority
        self.queues: Dict[QueuePriority, deque] = {
            priority: deque() for priority in QueuePriority
        }
        
        # All items (for lookup)
        self.items: Dict[str, QueuedExecution] = {}
        
        # Currently running executions
        self.running: Set[str] = set()
        
        # Completed items (keep last 1000)
        self.completed: deque = deque(maxlen=1000)
        
        # Lock for thread safety
        self.lock = asyncio.Lock()
        
        # Processing flag
        self.is_processing = False
    
    async def enqueue(
        self,
        workflow_id: int,
        workflow_name: str,
        input_state: Dict[str, Any],
        trigger_type: str = "manual",
        triggered_by_user_id: Optional[int] = None,
        priority: QueuePriority = QueuePriority.NORMAL,
        max_retries: int = 3,
        config_overrides: Optional[Dict[str, Any]] = None,
        existing_execution_id: Optional[int] = None,
    ) -> str:
        """
        Add execution to queue.
        
        Args:
            workflow_id: ID of workflow to execute
            workflow_name: Name of workflow
            input_state: Initial state for execution
            trigger_type: Type of trigger
            triggered_by_user_id: User who triggered execution
            priority: Execution priority
            max_retries: Maximum retry attempts
            config_overrides: Configuration overrides
            
        Returns:
            Queue item ID
        """
        async with self.lock:
            # Create queue item
            item = QueuedExecution(
                id=str(uuid.uuid4()),
                workflow_id=workflow_id,
                workflow_name=workflow_name,
                input_state=input_state,
                trigger_type=trigger_type,
                triggered_by_user_id=triggered_by_user_id,
                priority=priority,
                queued_at=datetime.now(timezone.utc),
                max_retries=max_retries,
                config_overrides=config_overrides or {},
                execution_id=existing_execution_id,
                existing_execution_id=existing_execution_id,
            )
            
            # Add to queue
            self.queues[priority].append(item)
            self.items[item.id] = item
            
            logger.info(
                f"Enqueued workflow execution {item.id} for workflow {workflow_id} "
                f"with priority {priority.name}"
            )
            
            return item.id
    
    async def dequeue(self) -> Optional[QueuedExecution]:
        """
        Get next item from queue based on priority.
        
        Returns:
            Next queued item or None if queue is empty
        """
        async with self.lock:
            # Check each priority level in order
            for priority in QueuePriority:
                if self.queues[priority]:
                    item = self.queues[priority].popleft()
                    return item
            
            return None
    
    async def mark_running(self, item_id: str, execution_id: int):
        """
        Mark item as running.
        
        Args:
            item_id: Queue item ID
            execution_id: Execution ID from database
        """
        async with self.lock:
            if item_id in self.items:
                item = self.items[item_id]
                item.status = QueueStatus.RUNNING
                item.started_at = datetime.now(timezone.utc)
                item.execution_id = execution_id
                self.running.add(item_id)
                
                logger.info(f"Marked queue item {item_id} as running (execution {execution_id})")
    
    async def mark_completed(self, item_id: str, success: bool = True, error: Optional[str] = None):
        """
        Mark item as completed.
        
        Args:
            item_id: Queue item ID
            success: Whether execution succeeded
            error: Error message if failed
        """
        async with self.lock:
            if item_id in self.items:
                item = self.items[item_id]
                item.status = QueueStatus.COMPLETED if success else QueueStatus.FAILED
                item.completed_at = datetime.now(timezone.utc)
                item.error = error
                
                # Remove from running
                self.running.discard(item_id)
                
                # Move to completed
                self.completed.append(item)
                del self.items[item_id]
                
                logger.info(
                    f"Marked queue item {item_id} as "
                    f"{'completed' if success else 'failed'}"
                )
    
    async def cancel(self, item_id: str) -> bool:
        """
        Cancel a queued or running execution.
        
        Args:
            item_id: Queue item ID
            
        Returns:
            True if cancelled, False if not found or already completed
        """
        async with self.lock:
            if item_id not in self.items:
                return False
            
            item = self.items[item_id]
            
            # Can only cancel queued items
            if item.status == QueueStatus.QUEUED:
                # Remove from queue
                try:
                    self.queues[item.priority].remove(item)
                except ValueError:
                    pass
                
                # Mark as cancelled
                item.status = QueueStatus.CANCELLED
                item.completed_at = datetime.now(timezone.utc)
                
                # Move to completed
                self.completed.append(item)
                del self.items[item_id]
                
                logger.info(f"Cancelled queue item {item_id}")
                return True
            
            return False
    
    async def retry(self, item_id: str) -> bool:
        """
        Retry a failed execution.
        
        Args:
            item_id: Queue item ID
            
        Returns:
            True if requeued, False if max retries reached or not found
        """
        async with self.lock:
            # Check if item is in completed queue
            for item in self.completed:
                if item.id == item_id and item.status == QueueStatus.FAILED:
                    if item.retry_count >= item.max_retries:
                        logger.warning(
                            f"Cannot retry {item_id}: max retries ({item.max_retries}) reached"
                        )
                        return False
                    
                    # Create new queue item with incremented retry count
                    new_item = QueuedExecution(
                        id=str(uuid.uuid4()),
                        workflow_id=item.workflow_id,
                        workflow_name=item.workflow_name,
                        input_state=item.input_state,
                        trigger_type=item.trigger_type,
                        triggered_by_user_id=item.triggered_by_user_id,
                        priority=item.priority,
                        queued_at=datetime.now(timezone.utc),
                        retry_count=item.retry_count + 1,
                        max_retries=item.max_retries,
                        config_overrides=item.config_overrides
                    )
                    
                    # Add to queue
                    self.queues[new_item.priority].append(new_item)
                    self.items[new_item.id] = new_item
                    
                    logger.info(
                        f"Requeued failed execution {item_id} as {new_item.id} "
                        f"(retry {new_item.retry_count}/{new_item.max_retries})"
                    )
                    
                    return True
            
            return False
    
    def get_queue_status(self) -> Dict[str, Any]:
        """
        Get current queue status.
        
        Returns:
            Dict with queue statistics
        """
        queued_by_priority = {
            priority.name: len(queue) for priority, queue in self.queues.items()
        }
        
        total_queued = sum(queued_by_priority.values())
        
        return {
            "total_queued": total_queued,
            "queued_by_priority": queued_by_priority,
            "running": len(self.running),
            "max_concurrent": self.max_concurrent_executions,
            "available_slots": self.max_concurrent_executions - len(self.running),
            "completed_count": len(self.completed),
            "is_processing": self.is_processing
        }
    
    def get_queued_items(self, priority: Optional[QueuePriority] = None) -> List[Dict[str, Any]]:
        """
        Get list of queued items.
        
        Args:
            priority: Optional priority filter
            
        Returns:
            List of queued item dicts
        """
        items = []
        
        if priority:
            items = [item.to_dict() for item in self.queues[priority]]
        else:
            for queue in self.queues.values():
                items.extend([item.to_dict() for item in queue])
        
        return items
    
    def get_running_items(self) -> List[Dict[str, Any]]:
        """
        Get list of running items.
        
        Returns:
            List of running item dicts
        """
        return [
            self.items[item_id].to_dict() 
            for item_id in self.running 
            if item_id in self.items
        ]
    
    def get_completed_items(self, limit: int = 100) -> List[Dict[str, Any]]:
        """
        Get list of completed items.
        
        Args:
            limit: Maximum number of items to return
            
        Returns:
            List of completed item dicts
        """
        return [item.to_dict() for item in list(self.completed)[-limit:]]
    
    def get_item(self, item_id: str) -> Optional[Dict[str, Any]]:
        """
        Get specific queue item.
        
        Args:
            item_id: Queue item ID
            
        Returns:
            Item dict or None if not found
        """
        # Check active items
        if item_id in self.items:
            return self.items[item_id].to_dict()
        
        # Check completed items
        for item in self.completed:
            if item.id == item_id:
                return item.to_dict()
        
        return None
    
    def has_capacity(self) -> bool:
        """
        Check if queue has capacity for more running executions.

        Returns:
            True if capacity available
        """
        return len(self.running) < self.max_concurrent_executions

    def get_tracked_execution_ids(self) -> Set[int]:
        """Return DB ``WorkflowExecution`` IDs currently held in this process.

        Used by the queue processor's periodic orphan sweep to skip rows
        that *are* already in flight here. Reads without the asyncio lock —
        the snapshot is advisory; double-enqueue is filtered upstream by
        the sweep against this set, and a stale read just means one extra
        sweep iteration before the orphan settles.
        """
        tracked: Set[int] = set()
        for item in self.items.values():
            ex_id = getattr(item, "existing_execution_id", None) or getattr(item, "execution_id", None)
            if ex_id:
                tracked.add(ex_id)
        return tracked
    
    def clear_queue(self, priority: Optional[QueuePriority] = None):
        """
        Clear queue.
        
        Args:
            priority: Optional priority to clear, or None to clear all
        """
        if priority:
            self.queues[priority].clear()
        else:
            for queue in self.queues.values():
                queue.clear()
        
        # Clean up items dict
        self.items = {
            item_id: item 
            for item_id, item in self.items.items() 
            if item_id in self.running
        }
        
        logger.info(
            f"Cleared queue{f' (priority: {priority.name})' if priority else ''}"
        )


# Global execution queue instance
_execution_queue = ExecutionQueue(max_concurrent_executions=10)


def get_execution_queue() -> ExecutionQueue:
    """Get global execution queue instance."""
    return _execution_queue


def set_max_concurrent_executions(max_concurrent: int):
    """
    Set maximum concurrent executions.
    
    Args:
        max_concurrent: Maximum number of concurrent executions
    """
    global _execution_queue
    _execution_queue.max_concurrent_executions = max_concurrent
    logger.info(f"Set max concurrent executions to {max_concurrent}")

