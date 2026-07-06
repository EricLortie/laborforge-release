"""
Workflow Node Mixins

Reusable cross-cutting concerns that can be composed onto workflow nodes
using multiple inheritance.

Example:
    from modules.workflows.nodes.base import WorkflowNode
    from modules.workflows.nodes.mixins import CacheableMixin, RetryableMixin

    class MyNode(WorkflowNode, CacheableMixin, RetryableMixin):
        async def execute(self, state):
            # Check cache first
            cached = await self._cache_get(state)
            if cached:
                return {"state": {"result": cached}}

            # Execute with retry
            result = await self._with_retry(
                lambda: self._call_external_service()
            )

            # Cache result
            await self._cache_set(state, result)

            return {"state": {"result": result}}

Available Mixins:
    - NodeMixin: Base class for all mixins (provides config helpers)
    - CacheableMixin: Cache node outputs with configurable TTL
    - RetryableMixin: Retry failed operations with backoff strategies
    - ValidatableMixin: JSON Schema validation for inputs/outputs
    - AuditableMixin: Audit trail for tracking operations
    - BatchableMixin: Batch processing with rate limiting
    - ApprovalMixin: Human-in-the-loop approval gates
"""

from .base import NodeMixin
from .cacheable import CacheableMixin
from .retryable import RetryableMixin, RetryableError, RetryExhaustedError
from .validatable import ValidatableMixin, ValidationResult, ValidationError
from .auditable import AuditableMixin
from .batchable import BatchableMixin, BatchResult, BatchItemResult
from .approval import ApprovalMixin, ApprovalStatus

__all__ = [
    # Base
    "NodeMixin",
    # Caching
    "CacheableMixin",
    # Retry
    "RetryableMixin",
    "RetryableError",
    "RetryExhaustedError",
    # Validation
    "ValidatableMixin",
    "ValidationResult",
    "ValidationError",
    # Audit
    "AuditableMixin",
    # Batch
    "BatchableMixin",
    "BatchResult",
    "BatchItemResult",
    # Approval
    "ApprovalMixin",
    "ApprovalStatus",
]
