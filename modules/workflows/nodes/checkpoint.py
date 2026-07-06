"""
Checkpoint Nodes for LangGraph Workflows

Provides nodes for workflow state persistence and restoration.
"""

import json
import logging
import hashlib
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional

from .base import WorkflowNode
from modules.workflows.state import WorkflowState

logger = logging.getLogger(__name__)


class CheckpointNode(WorkflowNode):
    """
    Save a checkpoint of the current workflow state.

    Checkpoints allow workflows to be resumed from a specific point,
    enabling long-running processes and recovery from failures.

    Config:
        checkpoint_id: str = None
            Custom checkpoint ID. If not provided, auto-generated.
            Supports Jinja2 interpolation.

        state_keys: List[str] = None
            Specific state keys to checkpoint. None = all keys.

        storage: str = "database"
            Storage backend: "database" or "redis".

        ttl_seconds: int = None
            Time-to-live for checkpoint (redis only). None = no expiry.

        metadata: Dict = None
            Additional metadata to store with checkpoint.

        output_key: str = "checkpoint"
            State key where the checkpoint info will be stored.

    Output State:
        {output_key}:
            checkpoint_id: str
            created_at: str (ISO timestamp)
            state_keys_saved: [str]
            size_bytes: int
    """

    def __init__(
        self,
        node_id: str,
        config: Dict[str, Any],
        label: Optional[str] = None
    ):
        super().__init__(node_id, "checkpoint", config, label)

    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        checkpoint_id_template = self._get_config_value("checkpoint_id")
        state_keys = self._get_config_value("state_keys")
        storage = self._get_config_value("storage", "database")
        ttl_seconds = self._get_config_value("ttl_seconds")
        metadata = self._get_config_value("metadata", {})
        output_key = self._get_config_value("output_key", "checkpoint")

        # Generate checkpoint ID
        if checkpoint_id_template:
            checkpoint_id = self._interpolate(checkpoint_id_template, state)
        else:
            workflow_id = getattr(state, 'workflow_id', 0)
            execution_id = getattr(state, 'execution_id', 0)
            timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            checkpoint_id = f"wf-{workflow_id}-exec-{execution_id}-{self.node_id}-{timestamp}"

        # Get state data to checkpoint
        if hasattr(state, 'state') and isinstance(state.state, dict):
            if state_keys:
                state_data = {k: state.state.get(k) for k in state_keys if k in state.state}
            else:
                state_data = dict(state.state)
        else:
            state_data = {}

        # Build checkpoint record
        now = datetime.now(timezone.utc)
        checkpoint_record = {
            "checkpoint_id": checkpoint_id,
            "workflow_id": getattr(state, 'workflow_id', None),
            "execution_id": getattr(state, 'execution_id', None),
            "ecosystem_id": getattr(state, 'ecosystem_id', None),
            "node_id": self.node_id,
            "state_data": state_data,
            "state_keys_saved": list(state_data.keys()),
            "created_at": now.isoformat(),
            "metadata": self._interpolate_dict(metadata, state) if metadata else {},
        }

        # Calculate size
        try:
            serialized = json.dumps(checkpoint_record, default=str)
            size_bytes = len(serialized.encode('utf-8'))
        except:
            size_bytes = 0

        # Save checkpoint
        if storage == "redis":
            success = await self._save_to_redis(checkpoint_id, checkpoint_record, ttl_seconds)
        else:
            success = await self._save_to_database(checkpoint_record)

        if not success:
            return {
                "state": {
                    output_key: {
                        "checkpoint_id": checkpoint_id,
                        "error": f"Failed to save checkpoint to {storage}",
                    }
                },
                "errors": [{"node_id": self.node_id, "error": "Checkpoint save failed"}],
            }

        result = {
            "checkpoint_id": checkpoint_id,
            "created_at": now.isoformat(),
            "state_keys_saved": checkpoint_record["state_keys_saved"],
            "size_bytes": size_bytes,
            "storage": storage,
        }

        logger.info(
            f"CheckpointNode: Saved checkpoint {checkpoint_id} "
            f"({len(checkpoint_record['state_keys_saved'])} keys, {size_bytes} bytes)"
        )

        return {
            "state": {output_key: result},
            "logs": [f"Checkpoint saved: {checkpoint_id} ({size_bytes} bytes)"],
        }

    async def _save_to_redis(
        self,
        checkpoint_id: str,
        record: Dict,
        ttl_seconds: Optional[int],
    ) -> bool:
        """Save checkpoint to Redis."""
        try:
            from modules.redis_client import get_redis_client
            redis = get_redis_client()

            key = f"workflow:checkpoint:{checkpoint_id}"
            data = json.dumps(record, default=str)

            if ttl_seconds:
                redis.setex(key, ttl_seconds, data)
            else:
                redis.set(key, data)

            return True
        except Exception as e:
            logger.error(f"CheckpointNode: Redis save failed: {e}")
            return False

    async def _save_to_database(self, record: Dict) -> bool:
        """Save checkpoint to database."""
        try:
            from modules.database import SessionLocal
            from modules.models import WorkflowCheckpoint

            db = SessionLocal()
            try:
                checkpoint = WorkflowCheckpoint(
                    checkpoint_id=record["checkpoint_id"],
                    workflow_id=record.get("workflow_id"),
                    execution_id=record.get("execution_id"),
                    state_data=record["state_data"],
                    checkpoint_metadata=record.get("metadata"),
                )
                db.add(checkpoint)
                db.commit()
                return True
            finally:
                db.close()
        except ImportError:
            logger.debug("WorkflowCheckpoint model not found, skipping DB save")
            return False
        except Exception as e:
            logger.error(f"CheckpointNode: Database save failed: {e}")
            return False


class RestoreNode(WorkflowNode):
    """
    Restore workflow state from a checkpoint.

    Config:
        checkpoint_id: str (required)
            ID of the checkpoint to restore. Supports Jinja2 interpolation.

        merge_strategy: str = "replace"
            How to merge restored state:
            - "replace": Replace entire state with checkpoint
            - "merge_shallow": Shallow merge (checkpoint wins on conflicts)
            - "merge_deep": Deep merge for nested dicts

        state_keys: List[str] = None
            Specific state keys to restore. None = all keys.

        storage: str = "database"
            Storage backend to read from: "database" or "redis".

        fail_on_not_found: bool = True
            If True, fail workflow when checkpoint not found.

        output_key: str = "restore"
            State key where the restore result will be stored.

    Output State:
        {output_key}:
            checkpoint_id: str
            restored_at: str (ISO timestamp)
            keys_restored: [str]
            merge_strategy: str

        Plus all restored state keys merged according to merge_strategy.
    """

    def __init__(
        self,
        node_id: str,
        config: Dict[str, Any],
        label: Optional[str] = None
    ):
        super().__init__(node_id, "restore", config, label)

    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        checkpoint_id_template = self._get_config_value("checkpoint_id", required=True)
        merge_strategy = self._get_config_value("merge_strategy", "replace")
        state_keys = self._get_config_value("state_keys")
        storage = self._get_config_value("storage", "database")
        fail_on_not_found = self._get_config_value("fail_on_not_found", True)
        output_key = self._get_config_value("output_key", "restore")

        # Interpolate checkpoint ID
        checkpoint_id = self._interpolate(checkpoint_id_template, state)

        # Load checkpoint
        if storage == "redis":
            checkpoint_data = await self._load_from_redis(checkpoint_id)
        else:
            checkpoint_data = await self._load_from_database(checkpoint_id)

        if checkpoint_data is None:
            error_msg = f"Checkpoint '{checkpoint_id}' not found in {storage}"
            if fail_on_not_found:
                return {
                    "state": {
                        output_key: {
                            "checkpoint_id": checkpoint_id,
                            "error": error_msg,
                        }
                    },
                    "errors": [{"node_id": self.node_id, "error": error_msg}],
                    "should_stop": True,
                }
            else:
                return {
                    "state": {
                        output_key: {
                            "checkpoint_id": checkpoint_id,
                            "restored": False,
                            "error": error_msg,
                        }
                    },
                    "logs": [f"Checkpoint not found: {checkpoint_id}"],
                }

        # Get state data from checkpoint
        restored_state = checkpoint_data.get("state_data", {})

        # Filter to specific keys if requested
        if state_keys:
            restored_state = {k: v for k, v in restored_state.items() if k in state_keys}

        # Get current state for merging
        current_state = dict(state.state) if hasattr(state, 'state') and isinstance(state.state, dict) else {}

        # Apply merge strategy
        if merge_strategy == "replace":
            merged_state = restored_state
        elif merge_strategy == "merge_shallow":
            merged_state = {**current_state, **restored_state}
        elif merge_strategy == "merge_deep":
            merged_state = self._deep_merge(current_state, restored_state)
        else:
            merged_state = restored_state

        # Add restore metadata
        now = datetime.now(timezone.utc)
        merged_state[output_key] = {
            "checkpoint_id": checkpoint_id,
            "restored_at": now.isoformat(),
            "keys_restored": list(restored_state.keys()),
            "merge_strategy": merge_strategy,
            "checkpoint_created_at": checkpoint_data.get("created_at"),
        }

        logger.info(
            f"RestoreNode: Restored checkpoint {checkpoint_id} "
            f"({len(restored_state)} keys, strategy={merge_strategy})"
        )

        return {
            "state": merged_state,
            "logs": [f"Restored {len(restored_state)} keys from checkpoint: {checkpoint_id}"],
        }

    async def _load_from_redis(self, checkpoint_id: str) -> Optional[Dict]:
        """Load checkpoint from Redis."""
        try:
            from modules.redis_client import get_redis_client
            redis = get_redis_client()

            key = f"workflow:checkpoint:{checkpoint_id}"
            data = redis.get(key)

            if data:
                return json.loads(data)
            return None
        except Exception as e:
            logger.error(f"RestoreNode: Redis load failed: {e}")
            return None

    async def _load_from_database(self, checkpoint_id: str) -> Optional[Dict]:
        """Load checkpoint from database."""
        try:
            from modules.database import SessionLocal
            from modules.models import WorkflowCheckpoint

            db = SessionLocal()
            try:
                checkpoint = db.query(WorkflowCheckpoint).filter(
                    WorkflowCheckpoint.checkpoint_id == checkpoint_id
                ).first()

                if checkpoint:
                    return {
                        "checkpoint_id": checkpoint.checkpoint_id,
                        "state_data": checkpoint.state_data or {},
                        "created_at": checkpoint.created_at.isoformat() if checkpoint.created_at else None,
                        "metadata": checkpoint.checkpoint_metadata or {},
                    }
                return None
            finally:
                db.close()
        except ImportError:
            logger.debug("WorkflowCheckpoint model not found")
            return None
        except Exception as e:
            logger.error(f"RestoreNode: Database load failed: {e}")
            return None

    def _deep_merge(self, base: Dict, override: Dict) -> Dict:
        """Deep merge two dictionaries."""
        result = dict(base)
        for key, value in override.items():
            if key in result and isinstance(result[key], dict) and isinstance(value, dict):
                result[key] = self._deep_merge(result[key], value)
            else:
                result[key] = value
        return result
