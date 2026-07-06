"""
Conversation Execution Limiter

Provides concurrency control for multi-agent conversation execution.
Prevents system overload by limiting how many conversations can execute simultaneously.
"""

import asyncio
import logging
from typing import Set, Optional
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


class ConversationExecutionLimiter:
    """
    Limit concurrent multi-agent conversation executions.

    This is a critical protection mechanism that prevents system overload
    by ensuring only N conversations can execute simultaneously.

    Note: Asyncio primitives (Semaphore, Lock) are created lazily to ensure
    they're bound to the correct event loop when used from Celery tasks,
    which create new event loops via asyncio.run().

    Example:
        limiter = ConversationExecutionLimiter(max_concurrent=3)

        if await limiter.acquire(conversation_id):
            try:
                await execute_conversation(conversation_id)
            finally:
                await limiter.release(conversation_id)
    """

    def __init__(self, max_concurrent: int = 3):
        """
        Initialize the limiter.

        Args:
            max_concurrent: Maximum number of conversations that can execute at once
        """
        self.max_concurrent = max_concurrent
        self._semaphore: Optional[asyncio.Semaphore] = None
        self._lock: Optional[asyncio.Lock] = None
        self._bound_loop: Optional[asyncio.AbstractEventLoop] = None
        self.active_conversations: Set[int] = set()

        logger.info(
            f"ConversationExecutionLimiter initialized with max_concurrent={max_concurrent}"
        )

    def _get_primitives(self) -> tuple[asyncio.Semaphore, asyncio.Lock]:
        """
        Get asyncio primitives, creating new ones if the event loop changed.

        This handles the case where Celery workers call asyncio.run() which
        creates a new event loop each time, making previously-created
        Semaphores/Locks invalid.
        """
        try:
            current_loop = asyncio.get_running_loop()
        except RuntimeError:
            current_loop = None

        # If loop changed or primitives don't exist, create new ones
        if current_loop is not self._bound_loop or self._semaphore is None:
            if self._bound_loop is not None:
                logger.debug(
                    "Event loop changed, recreating asyncio primitives for limiter"
                )
            self._semaphore = asyncio.Semaphore(self.max_concurrent)
            self._lock = asyncio.Lock()
            self._bound_loop = current_loop
            # Reset active conversations tracking since we have a new semaphore
            self.active_conversations = set()

        return self._semaphore, self._lock
    
    async def acquire(self, conversation_id: int, timeout: Optional[float] = None) -> bool:
        """
        Acquire execution slot for a conversation.

        Args:
            conversation_id: ID of conversation to execute
            timeout: Maximum time to wait for slot (None = wait forever)

        Returns:
            True if slot acquired, False if already executing or timeout
        """
        semaphore, lock = self._get_primitives()

        async with lock:
            # Check if already executing
            if conversation_id in self.active_conversations:
                logger.warning(
                    f"Conversation {conversation_id} already executing, skipping"
                )
                return False

        try:
            # Try to acquire semaphore slot
            if timeout is not None:
                acquired = await asyncio.wait_for(
                    semaphore.acquire(),
                    timeout=timeout
                )
            else:
                await semaphore.acquire()
                acquired = True

            if acquired:
                async with lock:
                    self.active_conversations.add(conversation_id)
                logger.info(
                    f"Acquired execution slot for conversation {conversation_id} "
                    f"({len(self.active_conversations)}/{self.max_concurrent} active)"
                )

            return acquired

        except asyncio.TimeoutError:
            logger.warning(
                f"Timeout waiting for execution slot for conversation {conversation_id}"
            )
            return False
    
    async def release(self, conversation_id: int):
        """
        Release execution slot for a conversation.

        Args:
            conversation_id: ID of conversation that finished executing
        """
        semaphore, lock = self._get_primitives()

        async with lock:
            if conversation_id in self.active_conversations:
                self.active_conversations.remove(conversation_id)
                semaphore.release()
                logger.info(
                    f"Released execution slot for conversation {conversation_id} "
                    f"({len(self.active_conversations)}/{self.max_concurrent} active)"
                )
            else:
                logger.warning(
                    f"Attempted to release conversation {conversation_id} but it was not active"
                )
    
    def is_executing(self, conversation_id: int) -> bool:
        """
        Check if a conversation is currently executing.
        
        Args:
            conversation_id: ID of conversation to check
        
        Returns:
            True if conversation is currently executing
        """
        return conversation_id in self.active_conversations
    
    def get_active_count(self) -> int:
        """
        Get number of currently executing conversations.
        
        Returns:
            Count of active conversations
        """
        return len(self.active_conversations)
    
    def get_active_conversations(self) -> Set[int]:
        """
        Get set of currently executing conversation IDs.
        
        Returns:
            Set of conversation IDs
        """
        return self.active_conversations.copy()


# Global instance (configured in runtime/api.py)
_global_limiter: Optional[ConversationExecutionLimiter] = None


def get_conversation_limiter() -> ConversationExecutionLimiter:
    """
    Get the global conversation execution limiter.
    
    Returns:
        Global ConversationExecutionLimiter instance
    
    Raises:
        RuntimeError: If limiter not initialized
    """
    global _global_limiter
    if _global_limiter is None:
        # Get limit from centralized concurrency config
        from modules.concurrency_config import get_concurrency_config
        config = get_concurrency_config()
        _global_limiter = ConversationExecutionLimiter(
            max_concurrent=config.conversation_max_concurrent
        )
    return _global_limiter


def initialize_conversation_limiter(max_concurrent: Optional[int] = None):
    """
    Initialize the global conversation execution limiter.
    
    Should be called once at application startup.
    
    Args:
        max_concurrent: Maximum number of concurrent conversations.
                       If None, uses value from concurrency config.
    """
    global _global_limiter
    
    if max_concurrent is None:
        from modules.concurrency_config import get_concurrency_config
        config = get_concurrency_config()
        max_concurrent = config.conversation_max_concurrent
    
    _global_limiter = ConversationExecutionLimiter(max_concurrent=max_concurrent)
    logger.info(f"Initialized global conversation limiter (max_concurrent={max_concurrent})")

