"""
Batch Processing Nodes for LangGraph Workflows

Provides nodes for processing items in batches with rate limiting.
"""

import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Callable, Coroutine

from .base import WorkflowNode
from modules.workflows.state import WorkflowState

logger = logging.getLogger(__name__)


class BatchProcessNode(WorkflowNode):
    """
    Process a list of items in batches with optional rate limiting.

    This node iterates over items and can either:
    1. Call a subworkflow for each item
    2. Call a function for each item
    3. Transform items using a template

    Config:
        items_key: str (required)
            State key containing the list of items to process.

        processor_type: str = "transform"
            How to process each item:
            - "transform": Apply a template transformation
            - "function": Call a Python function
            - "subworkflow": Execute a subworkflow (not yet implemented)

        transform_template: Dict = None
            Template for transforming each item (when processor_type="transform").
            Supports Jinja2 interpolation with {{item}} and {{index}}.

        function: str = None
            Python function path (when processor_type="function").
            Example: "modules.utils.process_item"

        function_args: Dict = None
            Additional arguments to pass to function.

        batch_size: int = 10
            Number of items to process per batch.

        rate_limit_per_second: float = None
            Maximum items per second (None for no limit).

        parallel: bool = False
            Process items within a batch in parallel.

        max_parallel: int = 5
            Maximum concurrent items when parallel=True.

        fail_fast: bool = True
            Stop processing on first error.

        max_items: int = None
            Maximum total items to process (None for all).

        output_key: str = "batch_result"
            State key where the batch result will be stored.

    Output State:
        {output_key}:
            total_items: int
            processed: int
            succeeded: int
            failed: int
            results: [{item_index, success, result, error, duration_ms}]
            duration_ms: int
    """

    def __init__(
        self,
        node_id: str,
        config: Dict[str, Any],
        label: Optional[str] = None
    ):
        super().__init__(node_id, "batch_process", config, label)

    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        items_key = self._get_config_value("items_key", required=True)
        processor_type = self._get_config_value("processor_type", "transform")
        transform_template = self._get_config_value("transform_template")
        function_path = self._get_config_value("function")
        function_args = self._get_config_value("function_args", {})
        batch_size = self._get_config_value("batch_size", 10)
        rate_limit = self._get_config_value("rate_limit_per_second")
        parallel = self._get_config_value("parallel", False)
        max_parallel = self._get_config_value("max_parallel", 5)
        fail_fast = self._get_config_value("fail_fast", True)
        max_items = self._get_config_value("max_items")
        output_key = self._get_config_value("output_key", "batch_result")

        # Get items
        if hasattr(state, 'state') and isinstance(state.state, dict):
            items = state.state.get(items_key, [])
        else:
            items = []

        if not isinstance(items, list):
            return {
                "state": {
                    output_key: {
                        "total_items": 0,
                        "processed": 0,
                        "succeeded": 0,
                        "failed": 0,
                        "results": [],
                        "error": f"Items at '{items_key}' is not a list",
                    }
                },
                "errors": [{"node_id": self.node_id, "error": f"Items at '{items_key}' is not a list"}],
            }

        # Apply max_items limit
        if max_items is not None and max_items > 0:
            items = items[:max_items]

        total_items = len(items)
        if total_items == 0:
            return {
                "state": {
                    output_key: {
                        "total_items": 0,
                        "processed": 0,
                        "succeeded": 0,
                        "failed": 0,
                        "results": [],
                        "duration_ms": 0,
                    }
                },
                "logs": ["No items to process"],
            }

        # Get processor function
        processor = await self._get_processor(
            processor_type=processor_type,
            transform_template=transform_template,
            function_path=function_path,
            function_args=function_args,
            state=state,
        )

        if processor is None:
            return {
                "state": {
                    output_key: {
                        "total_items": total_items,
                        "processed": 0,
                        "succeeded": 0,
                        "failed": 0,
                        "results": [],
                        "error": "No valid processor configured",
                    }
                },
                "errors": [{"node_id": self.node_id, "error": "No valid processor"}],
            }

        # Process items
        start_time = time.time()
        results = []
        processed = 0
        succeeded = 0
        failed = 0
        should_stop = False

        # Split into batches
        batches = [items[i:i + batch_size] for i in range(0, total_items, batch_size)]

        for batch_idx, batch in enumerate(batches):
            if should_stop:
                break

            batch_start_idx = batch_idx * batch_size

            if parallel:
                batch_results = await self._process_parallel(
                    batch, processor, batch_start_idx, max_parallel
                )
            else:
                batch_results = await self._process_sequential(
                    batch, processor, batch_start_idx, rate_limit
                )

            for item_result in batch_results:
                results.append(item_result)
                processed += 1

                if item_result["success"]:
                    succeeded += 1
                else:
                    failed += 1
                    if fail_fast:
                        should_stop = True
                        break

            # Rate limiting between batches
            if rate_limit and not should_stop:
                await asyncio.sleep(1.0 / rate_limit)

        duration_ms = int((time.time() - start_time) * 1000)

        batch_result = {
            "total_items": total_items,
            "processed": processed,
            "succeeded": succeeded,
            "failed": failed,
            "results": results,
            "duration_ms": duration_ms,
        }

        log_message = (
            f"Batch processing complete: {processed}/{total_items} items "
            f"({succeeded} succeeded, {failed} failed) in {duration_ms}ms"
        )

        response = {
            "state": {output_key: batch_result},
            "logs": [log_message],
        }

        if failed > 0 and fail_fast:
            response["errors"] = [{"node_id": self.node_id, "error": f"{failed} items failed"}]

        return response

    async def _get_processor(
        self,
        processor_type: str,
        transform_template: Optional[Dict],
        function_path: Optional[str],
        function_args: Dict,
        state: WorkflowState,
    ) -> Optional[Callable]:
        """Get the processor function based on type."""

        if processor_type == "transform" and transform_template:
            async def transform_processor(item: Any, index: int) -> Any:
                # Build context with item and index
                context = {
                    "item": item,
                    "index": index,
                    "state": state.state if hasattr(state, 'state') else {},
                }

                # Apply template
                result = {}
                for key, value_template in transform_template.items():
                    if isinstance(value_template, str):
                        result[key] = self._interpolate_with_context(value_template, context)
                    else:
                        result[key] = value_template
                return result

            return transform_processor

        elif processor_type == "function" and function_path:
            try:
                # Import the function
                module_path, func_name = function_path.rsplit(".", 1)
                import importlib
                module = importlib.import_module(module_path)
                func = getattr(module, func_name)

                async def function_processor(item: Any, index: int) -> Any:
                    args = {
                        "item": item,
                        "index": index,
                        **function_args,
                    }

                    if asyncio.iscoroutinefunction(func):
                        return await func(**args)
                    else:
                        return func(**args)

                return function_processor

            except Exception as e:
                logger.error(f"BatchProcessNode: Failed to load function '{function_path}': {e}")
                return None

        return None

    def _interpolate_with_context(self, template: str, context: Dict) -> Any:
        """Interpolate template with custom context."""
        if not isinstance(template, str) or '{{' not in template:
            return template

        try:
            from jinja2.sandbox import SandboxedEnvironment

            env = SandboxedEnvironment()
            rendered = env.from_string(template).render(**context)

            # Try to parse as JSON
            if rendered and rendered[0] in '0123456789-[{':
                try:
                    import json
                    return json.loads(rendered)
                except:
                    pass

            return rendered
        except Exception as e:
            logger.warning(f"BatchProcessNode: Template interpolation failed: {e}")
            return template

    async def _process_sequential(
        self,
        batch: List[Any],
        processor: Callable,
        start_idx: int,
        rate_limit: Optional[float],
    ) -> List[Dict]:
        """Process batch items sequentially."""
        results = []

        for i, item in enumerate(batch):
            item_idx = start_idx + i
            item_start = time.time()

            try:
                result = await processor(item, item_idx)
                duration_ms = int((time.time() - item_start) * 1000)
                results.append({
                    "item_index": item_idx,
                    "success": True,
                    "result": result,
                    "duration_ms": duration_ms,
                })
            except Exception as e:
                duration_ms = int((time.time() - item_start) * 1000)
                results.append({
                    "item_index": item_idx,
                    "success": False,
                    "error": str(e),
                    "error_type": type(e).__name__,
                    "duration_ms": duration_ms,
                })

            # Rate limiting
            if rate_limit:
                await asyncio.sleep(1.0 / rate_limit)

        return results

    async def _process_parallel(
        self,
        batch: List[Any],
        processor: Callable,
        start_idx: int,
        max_parallel: int,
    ) -> List[Dict]:
        """Process batch items in parallel with concurrency limit."""
        semaphore = asyncio.Semaphore(max_parallel)
        results: List[Dict] = [None] * len(batch)  # type: ignore

        async def process_with_semaphore(item: Any, idx: int) -> None:
            async with semaphore:
                item_start = time.time()
                try:
                    result = await processor(item, start_idx + idx)
                    duration_ms = int((time.time() - item_start) * 1000)
                    results[idx] = {
                        "item_index": start_idx + idx,
                        "success": True,
                        "result": result,
                        "duration_ms": duration_ms,
                    }
                except Exception as e:
                    duration_ms = int((time.time() - item_start) * 1000)
                    results[idx] = {
                        "item_index": start_idx + idx,
                        "success": False,
                        "error": str(e),
                        "error_type": type(e).__name__,
                        "duration_ms": duration_ms,
                    }

        tasks = [
            process_with_semaphore(item, idx)
            for idx, item in enumerate(batch)
        ]

        await asyncio.gather(*tasks, return_exceptions=True)

        return results
