"""
Trigger Nodes for LangGraph Workflows

Trigger nodes initiate workflow execution. They are typically the first node
in a workflow and set up the initial state.
"""

import logging
from typing import Dict, Any
from datetime import datetime, timezone

from modules.workflows.nodes.base import WorkflowNode, NodeExecutionError

logger = logging.getLogger(__name__)


class ScheduleTriggerNode(WorkflowNode):
    """
    Start workflow on a cron schedule.
    
    Config:
        cron: Cron expression (e.g., "0 2 * * *")
        timezone: Timezone (e.g., "UTC", "America/New_York")
        enabled: Enable/disable schedule
    
    Output State:
        triggered_at: ISO timestamp of trigger
        trigger_type: "scheduled"
        cron_expression: The cron expression used
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "schedule_trigger", config, label)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        cron = self._get_config_value("cron", required=True)
        # Use a distinct name so the configured tz string does not shadow the
        # imported ``datetime.timezone`` used for the timestamp below.
        tz_name = self._get_config_value("timezone", default="UTC")
        enabled = self._get_config_value("enabled", default=True)

        if not enabled:
            return {
                "state": {
                    "trigger_skipped": True,
                    "reason": "Schedule trigger is disabled"
                },
                "logs": ["Schedule trigger is disabled"]
            }

        return {
            "state": {
                "triggered_at": datetime.now(timezone.utc).isoformat(),
                "trigger_type": "scheduled",
                "cron_expression": cron,
                "timezone": tz_name
            }
        }


class ManualTriggerNode(WorkflowNode):
    """
    User-initiated workflow execution.
    
    Config:
        require_confirmation: Whether to require user confirmation
        confirmation_message: Message to show for confirmation
        initial_data: Optional initial data to inject into state
    
    Output State:
        triggered_by_user_id: User who triggered (from workflow context)
        triggered_at: ISO timestamp
        trigger_type: "manual"
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "manual_trigger", config, label)
    
    async def execute(self, state: "WorkflowState") -> Dict[str, Any]:
        initial_data = self._get_config_value("initial_data", default={})
        
        # Get user ID from workflow execution context
        # This would be set when the workflow is invoked
        triggered_by = state.state.get("triggered_by_user_id", "unknown")
        
        result_data = {
            "triggered_at": datetime.now(timezone.utc).isoformat(),
            "trigger_type": "manual",
            "triggered_by_user_id": triggered_by
        }
        
        # Merge in any initial data
        result_data.update(initial_data)

        return {
            "state": result_data
        }


class WebhookTriggerNode(WorkflowNode):
    """
    Start workflow from external HTTP webhook.
    
    Config:
        webhook_url: Generated webhook URL (read-only, set by system)
        authentication:
            type: "none" | "api_key" | "hmac"
            secret: Secret for authentication
        payload_validation:
            schema: JSON schema for validation (optional)
        extract_fields: List of field paths to extract from payload
    
    Output State:
        triggered_at: ISO timestamp
        trigger_type: "webhook"
        webhook_payload: The raw webhook payload
        extracted_data: Extracted fields based on extract_fields config
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "webhook_trigger", config, label)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        # Webhook payload is injected into the dynamic state dict (state.state)
        # when the workflow is invoked -- not under a phantom "data" key.
        payload = self._get_input_value(state, "webhook_payload", {})

        extract_fields = self._get_config_value("extract_fields", default=[])

        # Extract specified fields from payload
        extracted_data = {}
        for field_path in extract_fields:
            value = self._extract_nested_field(payload, field_path)
            if value is not None:
                # Use the last part of the path as the key
                key = field_path.split(".")[-1]
                extracted_data[key] = value

        return {
            "state": {
                "triggered_at": datetime.now(timezone.utc).isoformat(),
                "trigger_type": "webhook",
                "webhook_payload": payload,
                "extracted_data": extracted_data
            }
        }
    
    def _extract_nested_field(self, data: Dict[str, Any], field_path: str) -> Any:
        """Extract a nested field using dot notation (e.g., 'user.profile.name')"""
        parts = field_path.split(".")
        current = data
        
        for part in parts:
            if isinstance(current, dict) and part in current:
                current = current[part]
            else:
                return None
        
        return current


class EventTriggerNode(WorkflowNode):
    """
    Start workflow when a system event occurs.
    
    Config:
        event_type: Type of event to listen for
            - "document_uploaded"
            - "task_completed"
            - "agent_response"
            - "model_updated"
        event_filters: Dict of filters to match against event data
        extract_event_data: Whether to extract event data into state
    
    Output State:
        triggered_at: ISO timestamp
        trigger_type: "event"
        event_type: The event type that triggered
        event_data: The event payload
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "event_trigger", config, label)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        event_type = self._get_config_value("event_type", required=True)
        extract_event_data = self._get_config_value("extract_event_data", default=True)

        # Event data is injected into the dynamic state dict (state.state) when
        # the workflow is invoked by the event system -- not under a "data" key.
        event_data = self._get_input_value(state, "event_data", {})

        result_data = {
            "triggered_at": datetime.now(timezone.utc).isoformat(),
            "trigger_type": "event",
            "event_type": event_type
        }

        if extract_event_data:
            result_data["event_data"] = event_data

        return {
            "state": result_data
        }
