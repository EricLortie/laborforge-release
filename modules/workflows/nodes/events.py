"""
Event Nodes for LangGraph Workflows

Provides nodes for event emission and message queue publishing.
"""

import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional

from .base import WorkflowNode
from modules.workflows.state import WorkflowState

logger = logging.getLogger(__name__)


class EventEmitNode(WorkflowNode):
    """
    Emit an event to the event system.

    Events can be used to trigger other workflows, notify external systems,
    or create audit trails.

    Config:
        event_type: str (required)
            Type/category of the event.
            Example: "workflow.completed", "content.created", "user.action"

        payload_key: str = None
            State key containing the event payload.

        payload: Dict = None
            Inline payload (interpolated). payload_key takes precedence.

        target_ecosystems: List[int] = None
            List of ecosystem IDs to emit to. None = current ecosystem only.

        persist: bool = True
            Whether to persist the event to database.

        broadcast: bool = False
            Whether to broadcast via pub/sub (Redis).

        output_key: str = "event"
            State key where the emit result will be stored.

    Output State:
        {output_key}:
            event_id: str
            event_type: str
            emitted_at: str (ISO timestamp)
            target_count: int
    """

    def __init__(
        self,
        node_id: str,
        config: Dict[str, Any],
        label: Optional[str] = None
    ):
        super().__init__(node_id, "event_emit", config, label)

    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        event_type = self._get_config_value("event_type", required=True)
        payload_key = self._get_config_value("payload_key")
        inline_payload = self._get_config_value("payload", {})
        target_ecosystems = self._get_config_value("target_ecosystems")
        persist = self._get_config_value("persist", True)
        broadcast = self._get_config_value("broadcast", False)
        output_key = self._get_config_value("output_key", "event")

        # Get payload
        if payload_key and hasattr(state, 'state') and isinstance(state.state, dict):
            payload = state.state.get(payload_key, {})
        elif inline_payload:
            payload = self._interpolate_dict(inline_payload, state)
        else:
            payload = {}

        # Build event
        event_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)
        current_ecosystem = getattr(state, 'ecosystem_id', None)

        # Determine target ecosystems
        if target_ecosystems is None:
            targets = [current_ecosystem] if current_ecosystem else []
        else:
            targets = target_ecosystems

        event = {
            "event_id": event_id,
            "event_type": event_type,
            "payload": payload,
            "source": {
                "workflow_id": getattr(state, 'workflow_id', None),
                "execution_id": getattr(state, 'execution_id', None),
                "node_id": self.node_id,
                "ecosystem_id": current_ecosystem,
            },
            "target_ecosystems": targets,
            "emitted_at": now.isoformat(),
        }

        # Persist to database if configured
        if persist:
            await self._persist_event(event)

        # Broadcast via pub/sub if configured
        if broadcast:
            await self._broadcast_event(event)

        logger.info(
            f"EventEmitNode: Emitted event {event_id} ({event_type}) "
            f"to {len(targets)} ecosystem(s)"
        )

        result = {
            "event_id": event_id,
            "event_type": event_type,
            "emitted_at": now.isoformat(),
            "target_count": len(targets),
        }

        return {
            "state": {output_key: result},
            "logs": [f"Event emitted: {event_type} (id={event_id})"],
        }

    async def _persist_event(self, event: Dict) -> None:
        """Persist event to database."""
        try:
            from modules.database import SessionLocal
            from modules.models import LogEntry

            db = SessionLocal()
            try:
                for ecosystem_id in event.get("target_ecosystems", []):
                    log_entry = LogEntry(
                        log_id=str(uuid.uuid4()),
                        timestamp=datetime.now(timezone.utc),
                        level=20,  # INFO
                        message=event["event_type"],
                        logger="workflow.event_emit",
                        category=event["event_type"].split(".")[0]
                        if "." in event["event_type"]
                        else "event",
                        ecosystem_id=ecosystem_id,
                        log_scope="ecosystem",
                        tenant_isolated=True,
                        has_details=True,
                        context={
                            "event_id": event["event_id"],
                            "payload": event["payload"],
                            "source": event["source"],
                            "event_type": event["event_type"],
                        },
                    )
                    db.add(log_entry)
                db.commit()
            finally:
                db.close()
        except Exception as e:
            logger.warning(f"EventEmitNode: Failed to persist event: {e}")

    async def _broadcast_event(self, event: Dict) -> None:
        """Broadcast event via Redis pub/sub."""
        try:
            from modules.redis_client import get_redis_client
            redis = get_redis_client()

            channel = f"events:{event['event_type']}"
            message = json.dumps(event, default=str)
            redis.publish(channel, message)

            logger.debug(f"EventEmitNode: Broadcast event to channel {channel}")
        except Exception as e:
            logger.warning(f"EventEmitNode: Failed to broadcast event: {e}")


class QueuePublishNode(WorkflowNode):
    """
    Publish a message to a Celery task queue.

    This node allows workflows to trigger background tasks or
    communicate with other services via message queues.

    Config:
        queue: str = "default"
            Name of the queue to publish to.
            Available: "high_priority", "default", "low_priority"

        task_name: str = None
            Name of the Celery task to invoke.
            If not provided, message is published as raw data.

        message_key: str = None
            State key containing the message data.

        message: Dict = None
            Inline message data (interpolated). message_key takes precedence.

        priority: str = "normal"
            Message priority: "low", "normal", "high"

        delay_seconds: int = 0
            Delay before message is delivered (countdown).

        eta: str = None
            ISO timestamp for scheduled delivery.

        output_key: str = "queue_result"
            State key where the publish result will be stored.

    Output State:
        {output_key}:
            message_id: str
            task_id: str (if task_name provided)
            queue: str
            published_at: str (ISO timestamp)
            scheduled_delivery: str (if delayed)
    """

    def __init__(
        self,
        node_id: str,
        config: Dict[str, Any],
        label: Optional[str] = None
    ):
        super().__init__(node_id, "queue_publish", config, label)

    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        queue = self._get_config_value("queue", "default")
        task_name = self._get_config_value("task_name")
        message_key = self._get_config_value("message_key")
        inline_message = self._get_config_value("message", {})
        priority = self._get_config_value("priority", "normal")
        delay_seconds = self._get_config_value("delay_seconds", 0)
        eta_str = self._get_config_value("eta")
        output_key = self._get_config_value("output_key", "queue_result")

        # Get message data
        if message_key and hasattr(state, 'state') and isinstance(state.state, dict):
            message_data = state.state.get(message_key, {})
        elif inline_message:
            message_data = self._interpolate_dict(inline_message, state)
        else:
            message_data = {}

        # Add workflow context to message
        message_data["_workflow_context"] = {
            "workflow_id": getattr(state, 'workflow_id', None),
            "execution_id": getattr(state, 'execution_id', None),
            "ecosystem_id": getattr(state, 'ecosystem_id', None),
            "node_id": self.node_id,
        }

        message_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        # Calculate delivery time
        scheduled_delivery = None
        if eta_str:
            scheduled_delivery = eta_str
        elif delay_seconds > 0:
            from datetime import timedelta
            delivery_time = now + timedelta(seconds=delay_seconds)
            scheduled_delivery = delivery_time.isoformat()

        result = {
            "message_id": message_id,
            "queue": queue,
            "published_at": now.isoformat(),
        }

        if scheduled_delivery:
            result["scheduled_delivery"] = scheduled_delivery

        # Publish to Celery if task_name provided
        if task_name:
            task_result = await self._publish_to_celery(
                task_name=task_name,
                message_data=message_data,
                queue=queue,
                priority=priority,
                delay_seconds=delay_seconds,
                eta_str=eta_str,
            )
            if task_result:
                result["task_id"] = task_result.get("task_id")
                result["status"] = "queued"
            else:
                result["status"] = "failed"
                result["error"] = "Failed to queue task"
        else:
            # Just publish raw message to Redis
            await self._publish_raw_message(queue, message_id, message_data)
            result["status"] = "published"

        logger.info(
            f"QueuePublishNode: Published message {message_id} to queue '{queue}'"
            + (f" (task={task_name})" if task_name else "")
        )

        return {
            "state": {output_key: result},
            "logs": [f"Message published to queue: {queue}"],
        }

    async def _publish_to_celery(
        self,
        task_name: str,
        message_data: Dict,
        queue: str,
        priority: str,
        delay_seconds: int,
        eta_str: Optional[str],
    ) -> Optional[Dict]:
        """Publish task to Celery."""
        try:
            from modules.celery_app import celery_app

            # Map priority to Celery priority (lower = higher priority)
            priority_map = {
                "high": 3,
                "normal": 5,
                "low": 7,
            }
            celery_priority = priority_map.get(priority, 5)

            # Build task options
            options = {
                "queue": queue,
                "priority": celery_priority,
            }

            if delay_seconds > 0:
                options["countdown"] = delay_seconds
            elif eta_str:
                from datetime import datetime
                eta = datetime.fromisoformat(eta_str.replace("Z", "+00:00"))
                options["eta"] = eta

            # Send task
            result = celery_app.send_task(
                task_name,
                kwargs=message_data,
                **options,
            )

            return {
                "task_id": result.id,
            }

        except Exception as e:
            logger.error(f"QueuePublishNode: Celery publish failed: {e}")
            return None

    async def _publish_raw_message(
        self,
        queue: str,
        message_id: str,
        message_data: Dict,
    ) -> None:
        """Publish raw message to Redis list (simple queue)."""
        try:
            from modules.redis_client import get_redis_client
            redis = get_redis_client()

            message = {
                "id": message_id,
                "data": message_data,
                "published_at": datetime.now(timezone.utc).isoformat(),
            }

            redis.lpush(f"queue:{queue}", json.dumps(message, default=str))

        except Exception as e:
            logger.warning(f"QueuePublishNode: Redis publish failed: {e}")
