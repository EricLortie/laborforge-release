"""
I/O Nodes for LangGraph Workflows

These nodes handle input/output operations including file writing,
HTTP responses, email sending, and notifications.
"""

import logging
import json
from typing import Dict, Any
from datetime import datetime, timezone

from modules.workflows.nodes.base import WorkflowNode, ProviderAwareNode, NodeExecutionError

logger = logging.getLogger(__name__)


class FileWriteNode(ProviderAwareNode):
    """
    Write content to active file storage provider.
    
    Uses the ecosystem's configured default file storage provider (e.g., AWS S3, MinIO, Local)
    with optional override capability. This implements the "Active Provider" pattern.
    
    Config:
        content_key: State key containing content to write
        file_path: Destination file path (supports {{state.key}} interpolation)
        provider_override: Optional provider name to override default (e.g., "minio", "s3", "local")
        content_type: MIME type (default: "text/plain")
        encoding: Text encoding for string content (default: "utf-8")
        overwrite: Whether to overwrite existing file (default: true)
        output_key: Key to store file info (default: "file_info")
    
    Output State:
        <output_key>: Dict with file_path, size, provider, url
        <output_key>_metadata: Additional metadata about the write operation
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None, db=None):
        super().__init__(node_id, "file_write", config, label, db)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        # Get file storage service for this ecosystem
        storage_service = self._get_file_storage_service(state)
        
        # Get configuration
        content_key = self._get_config_value("content_key", required=True)
        file_path = self._get_config_value("file_path", required=True)
        file_path = self._interpolate(file_path, state)
        
        provider_override = self._get_config_value("provider_override")
        content_type = self._get_config_value("content_type", default="text/plain")
        encoding = self._get_config_value("encoding", default="utf-8")
        overwrite = self._get_config_value("overwrite", default=True)
        output_key = self._get_config_value("output_key", default="file_info")
        
        # Get content from state
        content = state.get("state", {}).get(content_key)
        if content is None:
            raise NodeExecutionError(
                self.node_id,
                f"Content key '{content_key}' not found in state"
            )
        
        # Convert content to bytes
        if isinstance(content, str):
            content_bytes = content.encode(encoding)
        elif isinstance(content, dict) or isinstance(content, list):
            content_bytes = json.dumps(content, indent=2).encode(encoding)
        elif isinstance(content, bytes):
            content_bytes = content
        else:
            content_bytes = str(content).encode(encoding)
        
        # Get provider instance (default or override)
        start_time = datetime.now(timezone.utc)
        
        try:
            provider_instance, provider_config = await storage_service._get_storage_provider_instance(provider_override)
            
            # Upload file
            file_url = await provider_instance.upload_file(
                file_path=file_path,
                file_data=content_bytes,
                content_type=content_type,
                overwrite=overwrite
            )
            
            duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)
            
            return {
                "state": {
                    output_key: {
                        "file_path": file_path,
                        "size_bytes": len(content_bytes),
                        "provider": provider_config.provider_name,
                        "url": file_url,
                        "content_type": content_type
                    },
                    f"{output_key}_metadata": {
                        "provider": provider_config.provider_name,
                        "provider_type": provider_config.provider_type,
                        "overwrite": overwrite,
                        "encoding": encoding,
                        "write_time_ms": duration_ms
                    }
                },
                "logs": [f"Wrote file to {provider_config.provider_name}: {file_path} ({len(content_bytes)} bytes, {duration_ms}ms)"]
            }
        
        except Exception as e:
            raise NodeExecutionError(
                self.node_id,
                f"File write failed: {str(e)}",
                original_error=e
            )


class HTTPResponseNode(WorkflowNode):
    """
    Send HTTP response (for webhook workflows).
    
    Config:
        response_key: State key containing response data
        status_code: HTTP status code (default: 200)
        headers: Dict of response headers
        content_type: Response content type (default: "application/json")
    
    Output State:
        http_response_sent: True
        response_status: Status code sent
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "http_response", config, label)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        # Get configuration
        response_key = self._get_config_value("response_key", required=True)
        status_code = self._get_config_value("status_code", default=200)
        headers = self._get_config_value("headers", default={})
        content_type = self._get_config_value("content_type", default="application/json")
        
        # Get response data from the dynamic state dict (state.state)
        response_data = self._get_input_value(state, response_key)
        if response_data is None:
            raise NodeExecutionError(
                self.node_id,
                f"Response key '{response_key}' not found in state"
            )

        # Store response info in state for workflow execution system to send
        # The actual HTTP response would be sent by the workflow executor
        return {
            "state": {
                "http_response_sent": True,
                "response_status": status_code,
                "response_data": response_data,
                "response_headers": {
                    **headers,
                    "Content-Type": content_type
                }
            },
            "logs": [f"HTTP response prepared: {status_code}"]
        }


class EmailSendNode(WorkflowNode):
    """
    Send email via SMTP.
    
    Config:
        to: Email recipient (supports {{state.key}} interpolation)
        subject: Email subject (supports interpolation)
        body_key: State key containing email body
        body_type: "text" | "html" (default: "text")
        from_address: Sender email (optional, uses system default)
        cc: CC recipients (optional)
        bcc: BCC recipients (optional)
        attachments: List of file paths to attach (optional)
    
    Output State:
        email_sent: True
        email_id: Message ID from SMTP server
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "email_send", config, label)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        import smtplib
        from email.mime.text import MIMEText
        from email.mime.multipart import MIMEMultipart
        
        # Get configuration
        to = self._get_config_value("to", required=True)
        to = self._interpolate(to, state)
        
        subject = self._get_config_value("subject", required=True)
        subject = self._interpolate(subject, state)
        
        body_key = self._get_config_value("body_key", required=True)
        body = self._get_input_value(state, body_key)
        if body is None:
            raise NodeExecutionError(
                self.node_id,
                f"Body key '{body_key}' not found in state"
            )
        
        body_type = self._get_config_value("body_type", default="text")
        from_address = self._get_config_value("from_address", default="noreply@laborforge.ai")
        cc = self._get_config_value("cc", default=[])
        bcc = self._get_config_value("bcc", default=[])
        
        # Create message
        msg = MIMEMultipart()
        msg["From"] = from_address
        msg["To"] = to
        msg["Subject"] = subject
        
        if cc:
            msg["Cc"] = ", ".join(cc)
        
        # Attach body
        mime_type = "html" if body_type == "html" else "plain"
        msg.attach(MIMEText(body, mime_type))
        
        # Send email using EmailService
        try:
            from modules.database import SessionLocal
            from modules.services.email_service import EmailService

            ecosystem_id = state.get("ecosystem_id", 1)
            db = SessionLocal()
            try:
                email_service = EmailService(db, ecosystem_id)

                result = await email_service.send_email(
                    to=[to],
                    subject=subject,
                    body=body if body_type == "text" else "",
                    body_html=body if body_type == "html" else None,
                    from_address=from_address,
                    cc=cc if cc else None,
                    bcc=bcc if bcc else None,
                    metadata={
                        "workflow_id": state.get("workflow_id"),
                        "execution_id": state.get("execution_id"),
                    }
                )

                email_sent = result.success if result else False
                email_id = result.message_id if result and result.message_id else f"workflow-{state.get('workflow_id', 'unknown')}-{datetime.now(timezone.utc).timestamp()}"

                if not email_sent:
                    logger.warning(f"Email send failed: {result.error_message if result else 'Unknown error'}")

                return {
                    "state": {
                        "email_sent": email_sent,
                        "email_id": email_id,
                        "recipient": to,
                        "subject": subject,
                        "error": result.error_message if result and not result.success else None
                    },
                    "logs": [f"Email {'sent to' if email_sent else 'failed for'} {to}: {subject}"]
                }
            finally:
                db.close()

        except Exception as e:
            logger.warning(f"EmailService not available, email not sent: {e}")
            return {
                "state": {
                    "email_sent": False,
                    "email_id": None,
                    "recipient": to,
                    "subject": subject,
                    "error": str(e)
                },
                "logs": [f"Email failed to send to {to}: {e}"]
            }


class NotificationNode(WorkflowNode):
    """
    Send system notification.
    
    Config:
        notification_type: "info" | "success" | "warning" | "error"
        title: Notification title (supports {{state.key}} interpolation)
        message_key: State key containing notification message
        recipients: List of user IDs to notify (optional, defaults to workflow creator)
        priority: "low" | "normal" | "high" (default: "normal")
        action_url: Optional URL for notification action
    
    Output State:
        notification_sent: True
        notification_id: ID of created notification
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "notification", config, label)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        from modules.database import SessionLocal
        from modules.services.notification_service import NotificationService
        
        # Get configuration
        notification_type = self._get_config_value("notification_type", default="info")
        title = self._get_config_value("title", required=True)
        title = self._interpolate(title, state)
        
        message_key = self._get_config_value("message_key", required=True)
        message = self._get_input_value(state, message_key)
        if message is None:
            raise NodeExecutionError(
                self.node_id,
                f"Message key '{message_key}' not found in state"
            )
        
        recipients = self._get_config_value("recipients", default=[])
        priority = self._get_config_value("priority", default="normal")
        action_url = self._get_config_value("action_url")
        
        # Determine ecosystem context (required by Notification model)
        ecosystem_id = state.get("ecosystem_id") or self._get_input_value(state, "ecosystem_id")
        if not ecosystem_id:
            raise NodeExecutionError(
                self.node_id,
                "ecosystem_id not found in workflow state"
            )

        # Create notification
        db = SessionLocal()
        try:
            # If no recipients specified, notify workflow creator
            if not recipients:
                # Get workflow creator from execution context
                recipients = [self._get_input_value(state, "triggered_by_user_id")]
            
            notification_ids = []
            for user_id in recipients:
                if user_id:
                    service = NotificationService(db, ecosystem_id)
                    notif = await service.create_notification(
                        user_id=user_id,
                        agent_id=None,
                        notification_type=notification_type,
                        title=title,
                        message=message,
                        priority=priority,
                        action_url=action_url,
                        data={
                            "workflow_node_id": self.node_id,
                            "workflow_notification": True,
                        },
                        group_key=f"workflow_notification:{notification_type}:{self.node_id}",
                        dedupe_key=f"workflow_notification:{notification_type}:{self.node_id}:user:{user_id}",
                    )
                    notification_ids.append(notif.id)
            
            return {
                "state": {
                    "notification_sent": True,
                    "notification_ids": notification_ids,
                    "recipient_count": len(notification_ids)
                },
                "logs": [f"Notification sent: {title} to {len(notification_ids)} users"]
            }
        
        except Exception as e:
            db.rollback()
            raise NodeExecutionError(
                self.node_id,
                f"Notification creation failed: {str(e)}",
                original_error=e
            )
        finally:
            db.close()
