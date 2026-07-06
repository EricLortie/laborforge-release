"""
Human Contact Workflow Node

Workflow node for agent-to-human communication.
Enables workflows to request human input, send notifications, or escalate issues.

NOTE: This node now uses the Human Interaction MCP Server instead of legacy tools.
"""

import logging
import httpx
import os
from typing import Dict, Any, List, Optional
from modules.workflows.nodes.base import WorkflowNode

logger = logging.getLogger(__name__)


class ContactHumanNode(WorkflowNode):
    """
    Workflow node for contacting human users.
    
    Use Cases:
    - Human-in-the-loop approval gates
    - Escalation workflows
    - Status update broadcasts
    - Scheduled check-ins
    
    Configuration:
        user_identifier: User to contact ("superadmin", "creator", email, or ID)
        message_template: Message with variable substitution
        subject_template: Optional subject with variable substitution
        priority: "low" | "normal" | "high" | "critical"
        requires_response: Boolean - wait for human response
        wait_timeout: Seconds to wait if requires_response (default: 86400 = 24 hours)
    
    Input Variables:
        Any variables for template substitution
    
    Output:
        conversation_id: ID of created conversation
        notification_id: ID of sent notification
        user_contacted: Email of contacted user
        response: User's response (if requires_response=True and received)
    """
    
    node_type = "contact_human"
    
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.user_identifier = self.config.get("user_identifier", "superadmin")
        self.message_template = self.config.get("message_template", "")
        self.subject_template = self.config.get("subject_template")
        self.priority = self.config.get("priority", "normal")
        self.requires_response = self.config.get("requires_response", False)
        self.wait_timeout = self.config.get("wait_timeout", 86400)  # 24 hours
        self.action_buttons = self.config.get("action_buttons", [])
    
    async def execute(self, input_data: Dict[str, Any], context: Dict[str, Any]) -> Dict[str, Any]:
        """
        Execute contact human node.
        
        Flow:
        1. Resolve user identifier
        2. Render message template with input variables
        3. Send message and notification
        4. If requires_response, wait for user response (with timeout)
        5. Return result
        """
        try:
            # Get ecosystem and agent from context
            ecosystem_id = context.get("ecosystem_id")
            agent_id = context.get("agent_id") or context.get("workflow_agent_id")
            
            if not ecosystem_id:
                raise ValueError("ecosystem_id required in context")
            if not agent_id:
                raise ValueError("agent_id required in context")
            
            # Render templates with input variables
            message = self._render_template(self.message_template, input_data)
            subject = self._render_template(self.subject_template, input_data) if self.subject_template else None
            
            # Resolve user identifier (supports variables)
            user_identifier = self._render_template(str(self.user_identifier), input_data)
            
            # Contact human via Human Interaction MCP Server
            from modules.utils.api_base_url import get_api_base_url
            api_base = get_api_base_url()
            
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    f"{api_base}/api/internal/human-interaction/contact-human",
                    headers={
                        "X-Ecosystem-ID": str(ecosystem_id),
                        "Content-Type": "application/json"
                    },
                    json={
                        "user_identifier": user_identifier,
                        "message": message,
                        "agent_id": agent_id,
                        "subject": subject,
                        "priority": self.priority,
                        "requires_response": self.requires_response,
                        "action_buttons": self.action_buttons,
                        "metadata": {
                            "workflow_id": context.get("workflow_id"),
                            "workflow_run_id": context.get("workflow_run_id"),
                            "node_id": self.node_id
                        }
                    }
                )
                response.raise_for_status()
                result = response.json()
            
            if not result["success"]:
                raise Exception(result.get("error", "Failed to contact human"))
            
            # If requires response, wait for it
            if self.requires_response:
                logger.info(f"Waiting up to {self.wait_timeout}s for user response...")
                response = await self._wait_for_response(
                    conversation_id=result["conversation_id"],
                    timeout=self.wait_timeout
                )
                result["user_response"] = response
            
            return {
                "success": True,
                "conversation_id": result["conversation_id"],
                "notification_id": result["notification_id"],
                "user_contacted": result["user_email"],
                "requires_response": self.requires_response,
                "response_received": "user_response" in result,
                "user_response": result.get("user_response")
            }
            
        except Exception as e:
            logger.error(f"ContactHumanNode failed: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e)
            }
    
    def _render_template(self, template: str, variables: Dict[str, Any]) -> str:
        """Render template with variable substitution."""
        if not template:
            return ""
        
        # Simple variable substitution using {variable_name} syntax
        result = template
        for key, value in variables.items():
            placeholder = "{" + key + "}"
            result = result.replace(placeholder, str(value))
        
        return result
    
    async def _wait_for_response(
        self,
        conversation_id: int,
        timeout: int = 86400
    ) -> Optional[str]:
        """
        Wait for user to respond to the message.
        
        Polls the conversation for new user messages.
        Returns user's response content or None if timeout.
        """
        from modules.database import SessionLocal
        from modules.models import Message
        from datetime import datetime, timezone, timedelta
        import asyncio
        
        db = SessionLocal()
        try:
            start_time = datetime.now(timezone.utc)
            deadline = start_time + timedelta(seconds=timeout)
            
            # Get count of existing messages
            initial_count = db.query(Message).filter(
                Message.conversation_id == conversation_id
            ).count()
            
            # Poll for new user message
            while datetime.now(timezone.utc) < deadline:
                # Check for new messages
                messages = db.query(Message).filter(
                    Message.conversation_id == conversation_id,
                    Message.sender == "user"
                ).order_by(Message.created_at.desc()).all()
                
                if len(messages) > 0:
                    # Found user response
                    latest_message = messages[0]
                    if latest_message.created_at > start_time:
                        logger.info(f"Received user response in conversation {conversation_id}")
                        return latest_message.content
                
                # Wait before polling again (exponential backoff)
                await asyncio.sleep(min(60, (datetime.now(timezone.utc) - start_time).seconds / 10))
                db.expire_all()  # Refresh session
            
            logger.warning(f"Timeout waiting for user response in conversation {conversation_id}")
            return None
            
        finally:
            db.close()


# Register node with workflow engine
def register_contact_human_node():
    """Register ContactHumanNode with workflow engine."""
    from modules.workflows.registry import workflow_node_registry
    
    workflow_node_registry.register("contact_human", ContactHumanNode)
    logger.info("✅ Registered contact_human workflow node")

