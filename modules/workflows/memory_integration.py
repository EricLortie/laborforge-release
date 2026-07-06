"""
Workflow Memory Integration

Bridges the workflow execution system with LaborForge's memory store,
enabling workflows to persist and recall memories across executions.

Features:
- Automatic extraction of insights from workflow execution
- Recall of relevant memories during execution
- Workflow-specific memory categories
- Cross-workflow memory sharing within ecosystems

Memory Categories for Workflows:
- workflow_execution: Execution metadata and outcomes
- workflow_insight: Extracted insights from successful runs
- workflow_context: User-provided context and preferences
- workflow_error: Error patterns for learning
"""

import logging
import uuid
from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from modules.conversations.memory_store import LaborForgeMemoryStore, get_memory_store
from modules.models import LangGraphWorkflow, WorkflowExecution

logger = logging.getLogger(__name__)


# Memory categories for workflows
WORKFLOW_MEMORY_CATEGORIES = {
    "workflow_execution": "Execution metadata and outcomes",
    "workflow_insight": "Extracted insights from successful runs",
    "workflow_context": "User-provided context and preferences",
    "workflow_error": "Error patterns for learning",
    "workflow_result": "Key results from workflow outputs",
}


class WorkflowMemoryManager:
    """
    Manages long-term memory for workflows using the platform's memory store.

    This integrates with the existing LaborForgeMemoryStore to provide
    workflow-specific memory operations.

    Usage:
        manager = WorkflowMemoryManager(db, ecosystem_id=1)

        # Store insight from completed workflow
        manager.store_insight(
            workflow_id=5,
            execution_id=123,
            insight="User prefers JSON output format",
            importance=0.8
        )

        # Recall relevant memories before execution
        memories = manager.recall_for_execution(
            workflow_id=5,
            input_context="Generate a report for quarterly data"
        )
    """

    def __init__(self, db: Session, ecosystem_id: int):
        """
        Initialize workflow memory manager.

        Args:
            db: SQLAlchemy database session
            ecosystem_id: Ecosystem ID for memory isolation
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self._store = get_memory_store(db, ecosystem_id)

    def _workflow_namespace(
        self,
        workflow_id: int,
        category: str
    ) -> Tuple[int, str, int, str]:
        """
        Create namespace tuple for workflow memories.

        Args:
            workflow_id: Workflow ID
            category: Memory category

        Returns:
            Namespace tuple (ecosystem_id, "workflow", workflow_id, category)
        """
        return (self.ecosystem_id, "workflow", workflow_id, category)

    def store_insight(
        self,
        workflow_id: int,
        execution_id: int,
        insight: str,
        importance: float = 0.5,
        metadata: Optional[Dict[str, Any]] = None
    ) -> str:
        """
        Store an insight extracted from workflow execution.

        Args:
            workflow_id: Workflow ID
            execution_id: Execution ID that produced the insight
            insight: Text description of the insight
            importance: Importance score (0.0-1.0, higher = more important)
            metadata: Additional metadata to store

        Returns:
            Memory ID of the stored insight
        """
        namespace = self._workflow_namespace(workflow_id, "workflow_insight")
        memory_id = str(uuid.uuid4())

        value = {
            "text": insight,
            "importance": importance,
            "source_execution_id": execution_id,
            "extracted_at": datetime.now(timezone.utc).isoformat(),
            **(metadata or {})
        }

        self._store.put(
            namespace=namespace,
            memory_id=memory_id,
            value=value,
            source_conversation_id=None
        )

        logger.info(
            f"Stored workflow insight: {memory_id[:8]}... for workflow {workflow_id}",
            extra={
                "workflow_id": workflow_id,
                "execution_id": execution_id,
                "memory_id": memory_id,
                "importance": importance,
            }
        )

        return memory_id

    def store_execution_summary(
        self,
        workflow_id: int,
        execution_id: int,
        summary: str,
        status: str,
        duration_ms: int,
        nodes_executed: int,
        key_outputs: Optional[Dict[str, Any]] = None
    ) -> str:
        """
        Store a summary of workflow execution for later recall.

        Args:
            workflow_id: Workflow ID
            execution_id: Execution ID
            summary: Human-readable summary of what happened
            status: Execution status (completed, failed, etc.)
            duration_ms: Execution duration in milliseconds
            nodes_executed: Number of nodes executed
            key_outputs: Important outputs to remember

        Returns:
            Memory ID
        """
        namespace = self._workflow_namespace(workflow_id, "workflow_execution")
        memory_id = f"exec-{execution_id}"

        # Importance based on status and duration
        importance = 0.5
        if status == "completed":
            importance = 0.6
        elif status == "failed":
            importance = 0.7  # Failures are important to remember

        value = {
            "text": summary,
            "importance": importance,
            "execution_id": execution_id,
            "status": status,
            "duration_ms": duration_ms,
            "nodes_executed": nodes_executed,
            "key_outputs": key_outputs or {},
            "executed_at": datetime.now(timezone.utc).isoformat(),
        }

        self._store.put(
            namespace=namespace,
            memory_id=memory_id,
            value=value
        )

        return memory_id

    def store_error_pattern(
        self,
        workflow_id: int,
        execution_id: int,
        error_message: str,
        error_node: Optional[str] = None,
        resolution: Optional[str] = None
    ) -> str:
        """
        Store error pattern for learning and prevention.

        Args:
            workflow_id: Workflow ID
            execution_id: Execution ID where error occurred
            error_message: Error message
            error_node: Node that caused the error (if known)
            resolution: How the error was resolved (if known)

        Returns:
            Memory ID
        """
        namespace = self._workflow_namespace(workflow_id, "workflow_error")
        memory_id = str(uuid.uuid4())

        value = {
            "text": f"Error in workflow: {error_message}",
            "importance": 0.8,  # Errors are important
            "execution_id": execution_id,
            "error_message": error_message,
            "error_node": error_node,
            "resolution": resolution,
            "occurred_at": datetime.now(timezone.utc).isoformat(),
        }

        self._store.put(
            namespace=namespace,
            memory_id=memory_id,
            value=value
        )

        return memory_id

    def recall_for_execution(
        self,
        workflow_id: int,
        input_context: str,
        limit: int = 5,
        include_errors: bool = True,
        min_importance: float = 0.3
    ) -> Dict[str, List[Dict[str, Any]]]:
        """
        Recall relevant memories before workflow execution.

        Args:
            workflow_id: Workflow ID to execute
            input_context: Text description of execution context/inputs
            limit: Maximum memories per category
            include_errors: Whether to include error patterns
            min_importance: Minimum importance threshold

        Returns:
            Dict with memories by category:
            {
                "insights": [...],
                "executions": [...],
                "errors": [...],  # if include_errors
            }
        """
        result = {
            "insights": [],
            "executions": [],
        }

        # Recall insights
        try:
            insights = self._store.search(
                namespace=self._workflow_namespace(workflow_id, "workflow_insight"),
                query=input_context,
                limit=limit
            )
            result["insights"] = [
                m for m in insights
                if m.get("importance", 0) >= min_importance
            ]
        except Exception as e:
            logger.warning(f"Failed to recall insights: {e}")

        # Recall recent executions
        try:
            executions = self._store.search(
                namespace=self._workflow_namespace(workflow_id, "workflow_execution"),
                query=input_context,
                limit=limit
            )
            result["executions"] = [
                m for m in executions
                if m.get("importance", 0) >= min_importance
            ]
        except Exception as e:
            logger.warning(f"Failed to recall executions: {e}")

        # Recall error patterns
        if include_errors:
            try:
                errors = self._store.search(
                    namespace=self._workflow_namespace(workflow_id, "workflow_error"),
                    query=input_context,
                    limit=3  # Fewer errors
                )
                result["errors"] = errors
            except Exception as e:
                logger.warning(f"Failed to recall errors: {e}")

        total = sum(len(v) for v in result.values())
        logger.info(
            f"Recalled {total} memories for workflow {workflow_id}",
            extra={
                "workflow_id": workflow_id,
                "insights_count": len(result.get("insights", [])),
                "executions_count": len(result.get("executions", [])),
                "errors_count": len(result.get("errors", [])),
            }
        )

        return result

    def recall_cross_workflow(
        self,
        query: str,
        limit: int = 10,
        workflow_ids: Optional[List[int]] = None
    ) -> List[Dict[str, Any]]:
        """
        Search for memories across multiple workflows in the ecosystem.

        Useful for finding relevant patterns or insights from other workflows.

        Args:
            query: Search query
            limit: Maximum results
            workflow_ids: Specific workflows to search (None = all)

        Returns:
            List of memories with workflow_id included
        """
        from modules.models import AgentMemory
        from sqlalchemy import and_
        import json

        # Get relevant workflows
        if workflow_ids:
            workflows = self.db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.id.in_(workflow_ids),
                LangGraphWorkflow.ecosystem_id == self.ecosystem_id
            ).all()
        else:
            workflows = self.db.query(LangGraphWorkflow).filter(
                LangGraphWorkflow.ecosystem_id == self.ecosystem_id,
                LangGraphWorkflow.is_active == True
            ).limit(20).all()  # Limit to prevent scanning too many

        if not workflows:
            return []

        # Generate query embedding
        query_embedding = self._store._get_embedding(query)

        all_memories = []
        for workflow in workflows:
            # Search insights for this workflow
            try:
                memories = self._store.search(
                    namespace=self._workflow_namespace(workflow.id, "workflow_insight"),
                    query=query,
                    limit=limit // len(workflows) + 1
                )
                for m in memories:
                    m["workflow_id"] = workflow.id
                    m["workflow_slug"] = workflow.slug
                all_memories.extend(memories)
            except Exception as e:
                logger.debug(f"Failed to search workflow {workflow.id}: {e}")
                continue

        # Sort by score and return top results
        all_memories.sort(key=lambda x: x.get("score", 0), reverse=True)
        return all_memories[:limit]

    def prune_old_memories(
        self,
        workflow_id: int,
        importance_threshold: float = 0.3,
        age_days: int = 180
    ) -> int:
        """
        Remove old, low-importance memories for a workflow.

        Args:
            workflow_id: Workflow ID
            importance_threshold: Delete memories below this score
            age_days: Only delete memories older than this

        Returns:
            Total number of memories deleted
        """
        total_deleted = 0

        for category in WORKFLOW_MEMORY_CATEGORIES.keys():
            namespace = self._workflow_namespace(workflow_id, category)
            deleted = self._store.prune_low_importance(
                namespace=namespace,
                importance_threshold=importance_threshold,
                age_days=age_days
            )
            total_deleted += deleted

        if total_deleted > 0:
            logger.info(
                f"Pruned {total_deleted} memories for workflow {workflow_id}",
                extra={
                    "workflow_id": workflow_id,
                    "memories_pruned": total_deleted,
                    "importance_threshold": importance_threshold,
                    "age_days": age_days,
                }
            )

        return total_deleted


def extract_insights_from_execution(
    db: Session,
    execution: WorkflowExecution,
    max_insights: int = 3
) -> List[str]:
    """
    Extract insights from a completed workflow execution.

    Analyzes the execution output state to identify valuable insights
    worth remembering for future executions.

    Args:
        db: Database session
        execution: Completed WorkflowExecution
        max_insights: Maximum number of insights to extract

    Returns:
        List of insight memory IDs
    """
    if execution.status != "completed":
        return []

    output_state = execution.output_state or {}
    insight_ids = []

    manager = WorkflowMemoryManager(db, execution.ecosystem_id)

    # Extract insights based on output content
    # Look for common patterns in output that indicate useful information

    # 1. If there's a summary or conclusion
    for key in ["summary", "conclusion", "result", "output", "answer"]:
        if key in output_state and output_state[key]:
            value = output_state[key]
            if isinstance(value, str) and len(value) > 20:
                insight_id = manager.store_insight(
                    workflow_id=execution.workflow_id,
                    execution_id=execution.id,
                    insight=f"Workflow produced: {value[:500]}",
                    importance=0.6,
                    metadata={"source_key": key}
                )
                insight_ids.append(insight_id)
                if len(insight_ids) >= max_insights:
                    break

    # 2. Store execution summary
    manager.store_execution_summary(
        workflow_id=execution.workflow_id,
        execution_id=execution.id,
        summary=f"Executed successfully with {execution.nodes_executed or 0} nodes",
        status=execution.status,
        duration_ms=execution.duration_ms or 0,
        nodes_executed=execution.nodes_executed or 0,
        key_outputs={
            k: v for k, v in list(output_state.items())[:5]
            if isinstance(v, (str, int, float, bool))
        }
    )

    return insight_ids


async def inject_memories_to_state(
    db: Session,
    workflow: LangGraphWorkflow,
    input_state: Dict[str, Any]
) -> Dict[str, Any]:
    """
    Inject relevant memories into workflow initial state.

    Call this before executing a workflow to provide memory context.

    Args:
        db: Database session
        workflow: Workflow to execute
        input_state: Initial input state

    Returns:
        Enhanced input state with __memories__ key
    """
    # Build context from input state for memory search
    context_parts = []
    for key, value in input_state.items():
        if isinstance(value, str) and len(value) > 5:
            context_parts.append(f"{key}: {value[:200]}")

    context = " ".join(context_parts) if context_parts else workflow.name

    # Recall relevant memories
    manager = WorkflowMemoryManager(db, workflow.ecosystem_id)
    memories = manager.recall_for_execution(
        workflow_id=workflow.id,
        input_context=context,
        limit=5
    )

    # Inject memories if found
    if any(memories.values()):
        input_state["__memories__"] = memories
        logger.info(
            f"Injected {sum(len(v) for v in memories.values())} memories into workflow state"
        )

    return input_state
