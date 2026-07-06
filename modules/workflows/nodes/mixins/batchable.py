"""
Batchable Mixin for Workflow Nodes

Provides batch processing capabilities with rate limiting and parallel execution.
"""

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Coroutine, List, Optional, TypeVar, TYPE_CHECKING

from .base import NodeMixin

if TYPE_CHECKING:
    from modules.workflows.state import WorkflowState

logger = logging.getLogger(__name__)

T = TypeVar('T')
R = TypeVar('R')


@dataclass
class BatchItemResult:
    """Result for a single batch item."""
    item_index: int
    success: bool
    result: Optional[Any] = None
    error: Optional[str] = None
    error_type: Optional[str] = None
    duration_ms: int = 0


@dataclass
class BatchResult:
    """Result of a batch processing operation."""
    total_items: int
    processed: int
    succeeded: int
    failed: int
    results: List[BatchItemResult] = field(default_factory=list)
    duration_ms: int = 0

    def to_dict(self) -> dict:
        """Convert to dictionary for state storage."""
        return {
            "total_items": self.total_items,
            "processed": self.processed,
            "succeeded": self.succeeded,
            "failed": self.failed,
            "results": [
                {
                    "item_index": r.item_index,
                    "success": r.success,
                    "result": r.result,
                    "error": r.error,
                    "error_type": r.error_type,
                    "duration_ms": r.duration_ms,
                }
                for r in self.results
            ],
            "duration_ms": self.duration_ms,
        }


class BatchableMixin(NodeMixin):
    """
    Mixin that provides batch processing capabilities for workflow nodes.

    Processes items in batches with optional rate limiting and parallel execution.

    Configuration (under 'batch' namespace):
        size: int = 10
            Number of items to process per batch

        rate_limit: float = None
            Maximum items per second (None for no limit)

        parallel: bool = False
            Process batches in parallel (within batch, items are concurrent)

        max_parallel: int = 5
            Maximum concurrent items when parallel=True

        fail_fast: bool = True
            Stop processing on first error

        collect_results: bool = True
            Whether to collect and return individual item results

        progress_interval: int = 10
            Log progress every N items

    Usage:
        class MyNode(WorkflowNode, BatchableMixin):
            async def execute(self, state):
                items = state.state.get("items", [])

                result = await self._process_batch(
                    items,
                    processor=self._process_single_item
                )

                return {
                    "state": {"batch_result": result.to_dict()},
                    "logs": [f"Processed {result.processed}/{result.total_items} items"]
                }

            async def _process_single_item(self, item, index, state):
                # Process individual item
                return {"processed": item}
    """

    CONFIG_NAMESPACE = "batch"

    async def _process_batch(
        self,
        items: List[T],
        processor: Callable[[T, int, "WorkflowState"], Coroutine[Any, Any, R]],
        state: Optional["WorkflowState"] = None,
        batch_size: Optional[int] = None,
        max_items: Optional[int] = None,
    ) -> BatchResult:
        """
        Process items in batches.

        Args:
            items: List of items to process
            processor: Async function to process each item (item, index, state) -> result
            state: Optional workflow state to pass to processor
            batch_size: Override batch size from config
            max_items: Maximum items to process (None for all)

        Returns:
            BatchResult with processing statistics and results
        """
        start_time = time.time()

        # Apply max_items limit
        config_max = self._get_mixin_config_int("max_items", 0)
        if max_items is None and config_max > 0:
            max_items = config_max
        if max_items is not None:
            items = items[:max_items]

        total_items = len(items)
        if total_items == 0:
            return BatchResult(
                total_items=0,
                processed=0,
                succeeded=0,
                failed=0,
                duration_ms=0,
            )

        # Get configuration
        size = batch_size or self._get_mixin_config_int("size", 10)
        parallel = self._get_mixin_config_bool("parallel", False)
        max_parallel = self._get_mixin_config_int("max_parallel", 5)
        fail_fast = self._get_mixin_config_bool("fail_fast", True)
        collect_results = self._get_mixin_config_bool("collect_results", True)
        progress_interval = self._get_mixin_config_int("progress_interval", 10)

        results: List[BatchItemResult] = []
        processed = 0
        succeeded = 0
        failed = 0

        # Split into batches
        batches = [items[i:i + size] for i in range(0, total_items, size)]

        for batch_idx, batch in enumerate(batches):
            batch_start_idx = batch_idx * size

            if parallel:
                # Process batch items in parallel
                batch_results = await self._process_batch_parallel(
                    batch,
                    processor,
                    state,
                    batch_start_idx,
                    max_parallel,
                )
            else:
                # Process batch items sequentially
                batch_results = await self._process_batch_sequential(
                    batch,
                    processor,
                    state,
                    batch_start_idx,
                )

            # Collect results
            for item_result in batch_results:
                processed += 1
                if item_result.success:
                    succeeded += 1
                else:
                    failed += 1

                if collect_results:
                    results.append(item_result)

                # Fail fast
                if fail_fast and not item_result.success:
                    self._log_mixin(
                        "error",
                        f"Batch processing stopped at item {item_result.item_index}: {item_result.error}"
                    )
                    break

                # Progress logging
                if processed % progress_interval == 0:
                    self._log_mixin(
                        "info",
                        f"Batch progress: {processed}/{total_items} items "
                        f"({succeeded} succeeded, {failed} failed)"
                    )

            # Rate limiting between batches
            await self._rate_limit_wait()

            # Check if we should stop
            if fail_fast and failed > 0:
                break

        duration_ms = int((time.time() - start_time) * 1000)

        self._log_mixin(
            "info",
            f"Batch processing complete: {processed}/{total_items} items "
            f"({succeeded} succeeded, {failed} failed) in {duration_ms}ms"
        )

        return BatchResult(
            total_items=total_items,
            processed=processed,
            succeeded=succeeded,
            failed=failed,
            results=results,
            duration_ms=duration_ms,
        )

    async def _process_batch_sequential(
        self,
        batch: List[T],
        processor: Callable[[T, int, "WorkflowState"], Coroutine[Any, Any, R]],
        state: Optional["WorkflowState"],
        start_idx: int,
    ) -> List[BatchItemResult]:
        """Process batch items sequentially."""
        results = []

        for i, item in enumerate(batch):
            item_idx = start_idx + i
            item_start = time.time()

            try:
                result = await processor(item, item_idx, state)
                duration_ms = int((time.time() - item_start) * 1000)
                results.append(BatchItemResult(
                    item_index=item_idx,
                    success=True,
                    result=result,
                    duration_ms=duration_ms,
                ))
            except Exception as e:
                duration_ms = int((time.time() - item_start) * 1000)
                results.append(BatchItemResult(
                    item_index=item_idx,
                    success=False,
                    error=str(e),
                    error_type=type(e).__name__,
                    duration_ms=duration_ms,
                ))

            # Rate limiting between items
            await self._rate_limit_wait()

        return results

    async def _process_batch_parallel(
        self,
        batch: List[T],
        processor: Callable[[T, int, "WorkflowState"], Coroutine[Any, Any, R]],
        state: Optional["WorkflowState"],
        start_idx: int,
        max_parallel: int,
    ) -> List[BatchItemResult]:
        """Process batch items in parallel with concurrency limit."""
        semaphore = asyncio.Semaphore(max_parallel)
        results: List[BatchItemResult] = [None] * len(batch)  # type: ignore

        async def process_with_semaphore(item: T, idx: int) -> None:
            async with semaphore:
                item_start = time.time()
                try:
                    result = await processor(item, start_idx + idx, state)
                    duration_ms = int((time.time() - item_start) * 1000)
                    results[idx] = BatchItemResult(
                        item_index=start_idx + idx,
                        success=True,
                        result=result,
                        duration_ms=duration_ms,
                    )
                except Exception as e:
                    duration_ms = int((time.time() - item_start) * 1000)
                    results[idx] = BatchItemResult(
                        item_index=start_idx + idx,
                        success=False,
                        error=str(e),
                        error_type=type(e).__name__,
                        duration_ms=duration_ms,
                    )

        tasks = [
            process_with_semaphore(item, idx)
            for idx, item in enumerate(batch)
        ]

        await asyncio.gather(*tasks, return_exceptions=True)

        return results

    async def _rate_limit_wait(self) -> None:
        """Apply rate limiting delay if configured."""
        rate_limit = self._get_mixin_config_float("rate_limit", 0)
        if rate_limit > 0:
            delay = 1.0 / rate_limit
            await asyncio.sleep(delay)
