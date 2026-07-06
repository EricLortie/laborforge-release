"""
Workflow Memory Nodes

Nodes for interacting with the platform's memory system during workflow execution.
These integrate with the existing LaborForgeMemoryStore for semantic memory operations.

Node Types:
- MemoryRecallNode: Search and retrieve relevant memories
- MemorySaveNode: Store insights and results to memory
- MemoryContextNode: Inject memory context into state
"""

import logging
import uuid
from typing import Dict, Any, Optional
from datetime import datetime, timezone

from modules.workflows.nodes.base import WorkflowNode, NodeExecutionError
from modules.workflows.state import WorkflowState

logger = logging.getLogger(__name__)


class MemoryRecallNode(WorkflowNode):
    """
    Recall relevant memories from the platform's memory store.

    Performs semantic search to find memories relevant to the current
    workflow execution context.

    Config:
        query: Search query (can use {{state.variable}} interpolation)
        entity_type: Type of entity to search ("workflow", "agent", "user")
        entity_id: ID of entity (can use {{state.variable}}, defaults to workflow_id)
        category: Memory category to search (default: "workflow_insight")
        limit: Maximum memories to return (default: 5)
        cross_category: Search across all categories (default: False)
        output_key: State key to store results (default: "recalled_memories")

    Output State:
        <output_key>: List of recalled memories with scores
        memory_recall_count: Number of memories found

    Usage:
        {
            "type": "memory_recall",
            "config": {
                "query": "{{state.user_question}}",
                "entity_type": "workflow",
                "category": "workflow_insight",
                "limit": 5
            }
        }
    """

    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "memory_recall", config, label)

    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        """Recall memories relevant to the query."""

        from modules.database import SessionLocal
        from modules.conversations.memory_store import get_memory_store

        query_template = self._get_config_value("query", required=True)
        entity_type = self._get_config_value("entity_type", default="workflow")
        entity_id_raw = self._get_config_value("entity_id")
        category = self._get_config_value("category", default="workflow_insight")
        limit = self._get_config_value("limit", default=5)
        cross_category = self._get_config_value("cross_category", default=False)
        output_key = self._get_config_value("output_key", default="recalled_memories")

        # Interpolate query
        query = self._interpolate(query_template, state)
        if not query:
            return {
                "state": {
                    output_key: [],
                    "memory_recall_count": 0,
                },
                "logs": ["No query provided for memory recall"],
            }

        # Resolve entity_id
        if entity_id_raw:
            entity_id = int(self._interpolate(str(entity_id_raw), state))
        elif entity_type == "workflow":
            entity_id = state.workflow_id
        else:
            entity_id = state.state.get("agent_id") or state.state.get("user_id") or 0

        db = SessionLocal()
        try:
            store = get_memory_store(db, state.ecosystem_id)
            namespace = (state.ecosystem_id, entity_type, entity_id, category)

            logger.info(
                f"[{self.node_id}] Recalling memories: query='{query[:50]}...', "
                f"namespace={namespace}"
            )

            memories = store.search(
                namespace=namespace,
                query=query,
                limit=limit,
                cross_category=cross_category
            )

            return {
                "state": {
                    output_key: memories,
                    "memory_recall_count": len(memories),
                },
                "logs": [
                    f"Recalled {len(memories)} memories from {entity_type}/{entity_id}/{category}",
                    f"Top score: {memories[0]['score']:.3f}" if memories else "No matches found",
                ],
            }

        except Exception as e:
            logger.error(f"[{self.node_id}] Memory recall failed: {e}", exc_info=True)
            return {
                "state": {
                    output_key: [],
                    "memory_recall_count": 0,
                    "memory_recall_error": str(e),
                },
                "logs": [f"Memory recall failed: {e}"],
            }
        finally:
            db.close()


class MemorySaveNode(WorkflowNode):
    """
    Save an insight or result to the platform's memory store.

    Stores data with semantic embeddings for later retrieval.

    Config:
        content: Text content to store (can use {{state.variable}} interpolation)
        entity_type: Type of entity to store for ("workflow", "agent", "user")
        entity_id: ID of entity (defaults to workflow_id for workflow type)
        category: Memory category (default: "workflow_insight")
        importance: Importance score 0.0-1.0 (default: 0.5)
        metadata: Additional metadata dict to store

    Output State:
        memory_saved_id: ID of the saved memory
        memory_save_success: Boolean indicating success

    Usage:
        {
            "type": "memory_save",
            "config": {
                "content": "{{state.generated_summary}}",
                "category": "workflow_result",
                "importance": 0.7
            }
        }
    """

    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "memory_save", config, label)

    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        """Save content to memory store."""

        from modules.database import SessionLocal
        from modules.conversations.memory_store import get_memory_store

        content_template = self._get_config_value("content", required=True)
        entity_type = self._get_config_value("entity_type", default="workflow")
        entity_id_raw = self._get_config_value("entity_id")
        category = self._get_config_value("category", default="workflow_insight")
        importance = self._get_config_value("importance", default=0.5)
        metadata = self._get_config_value("metadata", default={})

        # Interpolate content
        content = self._interpolate(content_template, state)
        if not content:
            return {
                "state": {
                    "memory_saved_id": None,
                    "memory_save_success": False,
                },
                "logs": ["No content provided for memory save"],
            }

        # Resolve entity_id
        if entity_id_raw:
            entity_id = int(self._interpolate(str(entity_id_raw), state))
        elif entity_type == "workflow":
            entity_id = state.workflow_id
        else:
            entity_id = state.state.get("agent_id") or state.state.get("user_id") or 0

        db = SessionLocal()
        try:
            store = get_memory_store(db, state.ecosystem_id)
            namespace = (state.ecosystem_id, entity_type, entity_id, category)
            memory_id = str(uuid.uuid4())

            # Build value dict
            value = {
                "text": content,
                "importance": importance,
                "source_workflow_id": state.workflow_id,
                "source_execution_id": state.execution_id,
                "source_node_id": self.node_id,
                "saved_at": datetime.now(timezone.utc).isoformat(),
                **metadata
            }

            logger.info(
                f"[{self.node_id}] Saving memory: id={memory_id[:8]}..., "
                f"namespace={namespace}, importance={importance}"
            )

            store.put(
                namespace=namespace,
                memory_id=memory_id,
                value=value
            )

            return {
                "state": {
                    "memory_saved_id": memory_id,
                    "memory_save_success": True,
                },
                "logs": [
                    f"Saved memory {memory_id[:8]}... to {entity_type}/{entity_id}/{category}",
                    f"Content length: {len(content)} chars, importance: {importance}",
                ],
            }

        except Exception as e:
            logger.error(f"[{self.node_id}] Memory save failed: {e}", exc_info=True)
            return {
                "state": {
                    "memory_saved_id": None,
                    "memory_save_success": False,
                    "memory_save_error": str(e),
                },
                "errors": [{
                    "node_id": self.node_id,
                    "error": str(e),
                    "error_type": "memory_save_error",
                }],
                "logs": [f"Memory save failed: {e}"],
            }
        finally:
            db.close()


class MemoryContextNode(WorkflowNode):
    """
    Inject memory context into workflow state at the beginning of execution.

    Automatically recalls relevant memories based on input state and
    injects them for use by subsequent nodes.

    Config:
        context_keys: State keys to use for building search context (default: all string keys)
        entity_type: Entity type for memory lookup (default: "workflow")
        categories: Categories to search (default: ["workflow_insight", "workflow_result"])
        limit_per_category: Max memories per category (default: 3)
        output_key: State key for memory context (default: "__memory_context__")

    Output State:
        <output_key>: Dict of memories by category
        memory_context_loaded: Boolean indicating success

    Usage:
        {
            "type": "memory_context",
            "config": {
                "context_keys": ["user_query", "document_id"],
                "categories": ["workflow_insight"],
                "limit_per_category": 5
            }
        }
    """

    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "memory_context", config, label)

    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        """Load memory context from relevant sources."""

        from modules.database import SessionLocal
        from modules.workflows.memory_integration import WorkflowMemoryManager

        context_keys = self._get_config_value("context_keys")
        entity_type = self._get_config_value("entity_type", default="workflow")
        categories = self._get_config_value("categories", default=["workflow_insight", "workflow_result"])
        limit_per_category = self._get_config_value("limit_per_category", default=3)
        output_key = self._get_config_value("output_key", default="__memory_context__")

        # Build search context from state
        if context_keys:
            context_parts = [
                f"{k}: {state.state.get(k, '')}"
                for k in context_keys
                if state.state.get(k)
            ]
        else:
            # Use all string values from state
            context_parts = [
                f"{k}: {v[:200]}"
                for k, v in state.state.items()
                if isinstance(v, str) and len(v) > 5 and not k.startswith("_")
            ]

        context = " ".join(context_parts) if context_parts else f"workflow {state.workflow_id}"

        db = SessionLocal()
        try:
            manager = WorkflowMemoryManager(db, state.ecosystem_id)

            # Recall memories
            memories = manager.recall_for_execution(
                workflow_id=state.workflow_id,
                input_context=context,
                limit=limit_per_category * len(categories)
            )

            total_memories = sum(len(v) for v in memories.values())

            return {
                "state": {
                    output_key: memories,
                    "memory_context_loaded": True,
                    "memory_context_count": total_memories,
                },
                "logs": [
                    f"Loaded {total_memories} memories into context",
                    f"Categories: {list(memories.keys())}",
                ],
            }

        except Exception as e:
            logger.error(f"[{self.node_id}] Memory context load failed: {e}", exc_info=True)
            return {
                "state": {
                    output_key: {},
                    "memory_context_loaded": False,
                    "memory_context_error": str(e),
                },
                "logs": [f"Memory context load failed: {e}"],
            }
        finally:
            db.close()


# Node registry for compiler
MEMORY_NODE_REGISTRY = {
    "memory_recall": {
        "class": MemoryRecallNode,
        "category": "memory",
        "description": "Search and retrieve relevant memories",
        "config_schema": {
            "query": {"type": "string", "required": True, "description": "Search query"},
            "entity_type": {"type": "string", "default": "workflow", "enum": ["workflow", "agent", "user"]},
            "entity_id": {"type": "integer", "description": "Entity ID (defaults to workflow_id)"},
            "category": {"type": "string", "default": "workflow_insight"},
            "limit": {"type": "integer", "default": 5},
            "cross_category": {"type": "boolean", "default": False},
            "output_key": {"type": "string", "default": "recalled_memories"},
        },
        "outputs": ["recalled_memories", "memory_recall_count"],
    },
    "memory_save": {
        "class": MemorySaveNode,
        "category": "memory",
        "description": "Save insights and results to memory",
        "config_schema": {
            "content": {"type": "string", "required": True, "description": "Content to save"},
            "entity_type": {"type": "string", "default": "workflow"},
            "entity_id": {"type": "integer", "description": "Entity ID"},
            "category": {"type": "string", "default": "workflow_insight"},
            "importance": {"type": "number", "default": 0.5, "minimum": 0, "maximum": 1},
            "metadata": {"type": "object", "default": {}},
        },
        "outputs": ["memory_saved_id", "memory_save_success"],
    },
    "memory_context": {
        "class": MemoryContextNode,
        "category": "memory",
        "description": "Load memory context for workflow execution",
        "config_schema": {
            "context_keys": {"type": "array", "items": {"type": "string"}, "description": "State keys for context"},
            "entity_type": {"type": "string", "default": "workflow"},
            "categories": {"type": "array", "items": {"type": "string"}, "default": ["workflow_insight", "workflow_result"]},
            "limit_per_category": {"type": "integer", "default": 3},
            "output_key": {"type": "string", "default": "__memory_context__"},
        },
        "outputs": ["__memory_context__", "memory_context_loaded", "memory_context_count"],
    },
}
