"""
Embedding Thread Manager
Manages concurrent embedding generation to prevent memory issues with large models like BGE-M3.
"""

import asyncio
import logging
import threading
from typing import Dict, Any, Optional, Callable, List
from dataclasses import dataclass
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

@dataclass
class EmbeddingRequest:
    """Represents a single embedding request."""
    text: str
    model_name: str
    request_id: str
    callback: Callable[[str, str], Any]
    metadata: Optional[Dict[str, Any]] = None

class EmbeddingThreadManager:
    """
    Manages embedding generation with configurable concurrency limits.
    
    This prevents memory issues when using large embedding models like BGE-M3
    by ensuring only a limited number of embeddings are generated simultaneously.
    """
    
    def __init__(self, max_concurrent: int = 1, request_timeout: int = 300):
        """
        Initialize the embedding thread manager.
        
        Args:
            max_concurrent: Maximum number of concurrent embedding requests
            request_timeout: Timeout for individual embedding requests (seconds)
        """
        self.max_concurrent = max_concurrent
        self.request_timeout = request_timeout
        self._semaphore = asyncio.Semaphore(max_concurrent)
        self._active_requests: Dict[str, EmbeddingRequest] = {}
        self._request_counter = 0
        self._lock = threading.Lock()
        
        logger.info(f"EmbeddingThreadManager initialized with max_concurrent={max_concurrent}, timeout={request_timeout}s")
    
    async def generate_embedding(self, text: str, model_name: str, 
                               embedding_func: Callable[[str], Any],
                               metadata: Optional[Dict[str, Any]] = None) -> Any:
        """
        Generate an embedding with concurrency control.
        
        Args:
            text: Text to embed
            model_name: Name of the embedding model
            embedding_func: Function that generates the embedding
            metadata: Optional metadata for the request
            
        Returns:
            The generated embedding or None if failed
        """
        # Generate unique request ID
        with self._lock:
            self._request_counter += 1
            request_id = f"embed_{self._request_counter}_{int(datetime.now().timestamp())}"
        
        logger.debug(f"Queuing embedding request {request_id} for model {model_name}")
        
        # Wait for available slot
        async with self._semaphore:
            logger.debug(f"Processing embedding request {request_id}")
            
            try:
                # Record active request
                with self._lock:
                    self._active_requests[request_id] = EmbeddingRequest(
                        text=text,
                        model_name=model_name,
                        request_id=request_id,
                        callback=embedding_func,
                        metadata=metadata
                    )
                
                # Generate embedding with timeout.
                #
                # `run_in_executor` hands the function off to a separate
                # worker thread. ContextVars (including
                # `modules.providers.litellm_cost_callback._call_context`)
                # are NOT propagated across that boundary by default —
                # the worker thread starts with an empty context, so any
                # `call_context(operation=..., agent_id=...)` set by the
                # caller becomes invisible. Result: every embedding
                # generated through this manager wrote a cost record with
                # no primary attribution. Observed live: ~9.8K
                # unattributed `qwen/qwen3-embedding-8b` rows per hour
                # (the bulk of `cost.attribution_quality` integrity-check
                # failures).
                #
                # Capture the current context BEFORE crossing into the
                # executor and run `embedding_func` inside it. Python's
                # `contextvars.copy_context()` snapshots all live
                # ContextVar values; `ctx.run(fn, ...)` then re-installs
                # them inside whichever thread executes the callable.
                import contextvars
                ctx = contextvars.copy_context()
                start_time = datetime.now(timezone.utc)
                embedding = await asyncio.wait_for(
                    asyncio.get_running_loop().run_in_executor(
                        None, ctx.run, embedding_func, text
                    ),
                    timeout=self.request_timeout
                )
                
                processing_time = (datetime.now(timezone.utc) - start_time).total_seconds()
                logger.debug(f"Embedding request {request_id} completed in {processing_time:.2f}s")
                
                return embedding
                
            except asyncio.TimeoutError:
                logger.error(f"Embedding request {request_id} timed out after {self.request_timeout}s")
                return None
            except Exception as e:
                logger.error(f"Embedding request {request_id} failed: {e}")
                return None
            finally:
                # Clean up active request
                with self._lock:
                    self._active_requests.pop(request_id, None)
    
    async def generate_embeddings_batch(self, texts: List[str], model_name: str,
                                      embedding_func: Callable[[str], Any],
                                      metadata_list: Optional[List[Dict[str, Any]]] = None) -> List[Any]:
        """
        Generate embeddings for multiple texts with concurrency control.
        
        Args:
            texts: List of texts to embed
            model_name: Name of the embedding model
            embedding_func: Function that generates embeddings
            metadata_list: Optional list of metadata for each request
            
        Returns:
            List of generated embeddings (None for failed requests)
        """
        if not texts:
            return []
        
        logger.info(f"Processing batch of {len(texts)} embedding requests for model {model_name}")
        
        # Create tasks for all requests
        tasks = []
        for i, text in enumerate(texts):
            metadata = metadata_list[i] if metadata_list and i < len(metadata_list) else None
            task = self.generate_embedding(text, model_name, embedding_func, metadata)
            tasks.append(task)
        
        # Execute all tasks concurrently (but limited by semaphore)
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # Process results
        embeddings = []
        successful = 0
        failed = 0
        
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                logger.error(f"Embedding {i} failed: {result}")
                embeddings.append(None)
                failed += 1
            elif result is None:
                embeddings.append(None)
                failed += 1
            else:
                embeddings.append(result)
                successful += 1
        
        logger.info(f"Batch processing completed: {successful} successful, {failed} failed")
        return embeddings
    
    def get_status(self) -> Dict[str, Any]:
        """Get current status of the thread manager."""
        with self._lock:
            return {
                "max_concurrent": self.max_concurrent,
                "active_requests": len(self._active_requests),
                "available_slots": self._semaphore._value,
                "request_timeout": self.request_timeout,
                "active_request_ids": list(self._active_requests.keys())
            }
    
    def update_concurrency_limit(self, new_limit: int):
        """Update the maximum concurrent requests limit."""
        if new_limit < 1:
            raise ValueError("Concurrency limit must be at least 1")
        
        old_limit = self.max_concurrent
        self.max_concurrent = new_limit
        
        # Update semaphore
        current_value = self._semaphore._value
        if new_limit > old_limit:
            # Increase limit
            for _ in range(new_limit - old_limit):
                self._semaphore.release()
        elif new_limit < old_limit:
            # Decrease limit (acquire semaphores to reduce available slots)
            for _ in range(old_limit - new_limit):
                asyncio.create_task(self._semaphore.acquire())
        
        logger.info(f"Updated concurrency limit from {old_limit} to {new_limit}")

# Global instance for the application
_embedding_thread_manager: Optional[EmbeddingThreadManager] = None

def get_embedding_thread_manager() -> EmbeddingThreadManager:
    """Get the global embedding thread manager instance."""
    global _embedding_thread_manager
    if _embedding_thread_manager is None:
        # Get limit from centralized concurrency config
        from modules.concurrency_config import get_concurrency_config
        config = get_concurrency_config()
        _embedding_thread_manager = EmbeddingThreadManager(
            max_concurrent=config.embedding_max_concurrent,
            request_timeout=300  # 5 minutes timeout
        )
    return _embedding_thread_manager

def configure_embedding_thread_manager(max_concurrent: Optional[int] = None, request_timeout: int = 300):
    """Configure the global embedding thread manager.
    
    Args:
        max_concurrent: Maximum concurrent embedding requests.
                       If None, uses value from concurrency config.
        request_timeout: Timeout for individual requests in seconds.
    """
    global _embedding_thread_manager
    
    if max_concurrent is None:
        from modules.concurrency_config import get_concurrency_config
        config = get_concurrency_config()
        max_concurrent = config.embedding_max_concurrent
    
    _embedding_thread_manager = EmbeddingThreadManager(
        max_concurrent=max_concurrent,
        request_timeout=request_timeout
    )
    # Mark as configured so we know threading is enabled
    _embedding_thread_manager._configured = True
    logger.info(f"Configured embedding thread manager: max_concurrent={max_concurrent}, timeout={request_timeout}s")
