"""
Dispatch normalized inbound events into existing LaborForge execution paths.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict

from sqlalchemy.orm import Session

from modules.models import (
    Agent,
    Conversation,
    EmailProvider,
    InboundEvent,
    IntegrationWatchDelivery,
    LangGraphWorkflow,
    Message,
    User,
    UserEcosystemMembership,
    WorkflowExecution,
)
from modules.constants import UserEcosystemRole
from modules.services.agent_email_routing_service import find_inbound_email_route
from modules.services.comms_strategy_service import CommsStrategyService
from modules.services.inbound_email_service import InboundEmailService
from modules.services.notification_service import NotificationService
from modules.services.watch_subscription_service import deserialize_inbound_email

logger = logging.getLogger(__name__)


from modules.base import utc_now


class WatchEventDispatcher:
    """Route watch events to service callbacks, workflows, and agents."""

    def __init__(self, db: Session):
        self.db = db

    async def dispatch_event(self, event: InboundEvent | int) -> Dict[str, Any]:
        if isinstance(event, int):
            event = self.db.query(InboundEvent).filter(InboundEvent.id == event).first()
            if not event:
                raise ValueError(f"Inbound event {event} not found")

        watch = event.watch
        deliveries = [delivery for delivery in (watch.deliveries if watch else []) if delivery.is_active]

        event.processing_status = "processing"
        self.db.add(event)
        self.db.commit()
        self.db.refresh(event)

        successes = []
        failures = []

        if not deliveries and event.provider_type == "email":
            result = await self._dispatch_default_email(event)
            (successes if result.get("success") else failures).append(result)
        else:
            for delivery in deliveries:
                try:
                    result = await self._dispatch_delivery(event, delivery)
                    (successes if result.get("success") else failures).append(result)
                except Exception as exc:
                    logger.error("Watch delivery failed: %s", exc, exc_info=True)
                    failures.append(
                        {
                            "success": False,
                            "delivery_id": delivery.id,
                            "delivery_type": delivery.delivery_type,
                            "error": str(exc),
                        }
                    )

        event.processed_at = utc_now()
        event.processing_result = {
            "successes": successes,
            "failures": failures,
        }
        if failures and not successes:
            event.processing_status = "failed"
            event.error_message = failures[0].get("error")
        else:
            event.processing_status = "completed"
            event.error_message = None

        self.db.add(event)
        self.db.commit()
        self.db.refresh(event)
        return event.processing_result

    async def _dispatch_delivery(self, event: InboundEvent, delivery: IntegrationWatchDelivery) -> Dict[str, Any]:
        if delivery.delivery_type == "service":
            if delivery.target_service == "inbound_email":
                return await self._dispatch_default_email(event)
            return {
                "success": False,
                "delivery_id": delivery.id,
                "delivery_type": delivery.delivery_type,
                "error": f"Unsupported service target '{delivery.target_service}'",
            }

        if delivery.delivery_type == "workflow" and delivery.target_workflow_id:
            return await self._dispatch_workflow(event, delivery)

        if delivery.delivery_type == "agent" and delivery.target_agent_id:
            return await self._dispatch_agent(event, delivery)

        if delivery.delivery_type == "notification":
            return await self._dispatch_notification(event, delivery)

        return {
            "success": False,
            "delivery_id": delivery.id,
            "delivery_type": delivery.delivery_type,
            "error": "Unsupported delivery target",
        }

    async def _dispatch_default_email(self, event: InboundEvent) -> Dict[str, Any]:
        provider = self.db.query(EmailProvider).filter(
            EmailProvider.id == event.provider_id,
            EmailProvider.ecosystem_id == event.ecosystem_id,
        ).first()
        if not provider:
            return {"success": False, "error": "Email provider missing for inbound event"}

        inbound_payload = (event.normalized_payload or {}).get("inbound_email") or {}
        inbound_email = deserialize_inbound_email(inbound_payload)
        route = find_inbound_email_route(
            self.db,
            int(event.ecosystem_id),
            inbound_email.to_email,
            provider_name=provider.provider_name,
        )
        if not route:
            return {
                "success": False,
                "status": "no_agent",
                "to_email": inbound_email.to_email,
            }

        conversation = await InboundEmailService(self.db, int(event.ecosystem_id)).process_inbound_email(
            route.agent,
            inbound_email,
            mailbox_binding_id=route.binding.id,
            email_provider_id=route.provider.id,
        )
        return {
            "success": True,
            "delivery_type": "service",
            "target_service": "inbound_email",
            "conversation_id": conversation.id,
            "agent_id": route.agent.id,
        }

    async def _dispatch_workflow(self, event: InboundEvent, delivery: IntegrationWatchDelivery) -> Dict[str, Any]:
        workflow = self.db.query(LangGraphWorkflow).filter(
            LangGraphWorkflow.id == delivery.target_workflow_id
        ).first()
        if not workflow:
            return {"success": False, "error": "Workflow target not found"}

        input_state = {
            "ecosystem_id": event.ecosystem_id,
            "watch_id": event.watch_id,
            "event_id": event.id,
            "event_type": event.event_type,
            "provider_type": event.provider_type,
            "provider_name": event.provider_name,
            "resource_type": event.resource_type,
            "resource_id": event.resource_id,
            "connected_account_id": event.connected_account_id,
            "raw_payload": event.raw_payload,
            "normalized_payload": event.normalized_payload,
            "_trigger_context": {
                "trigger_source": "watch",
                "watch_id": event.watch_id,
                "event_id": event.id,
            },
        }
        input_state.update((delivery.delivery_config or {}).get("input_overrides") or {})

        execution = WorkflowExecution(
            workflow_id=workflow.id,
            ecosystem_id=event.ecosystem_id,
            status="pending",
            trigger_type="watch",
            triggered_by_user_id=None,
            input_state=input_state,
        )
        self.db.add(execution)
        self.db.commit()
        self.db.refresh(execution)

        from modules.workflows.queue import QueuePriority, get_execution_queue

        queue = get_execution_queue()
        queue_item_id = await queue.enqueue(
            workflow_id=workflow.id,
            workflow_name=workflow.name,
            input_state=input_state,
            trigger_type="watch",
            triggered_by_user_id=None,
            priority=QueuePriority.NORMAL,
            max_retries=workflow.max_retries or 0,
            existing_execution_id=execution.id,
        )
        return {
            "success": True,
            "delivery_type": "workflow",
            "workflow_id": workflow.id,
            "workflow_execution_id": execution.id,
            "queue_item_id": queue_item_id,
        }

    async def _dispatch_notification(self, event: InboundEvent, delivery: IntegrationWatchDelivery) -> Dict[str, Any]:
        config = (delivery.delivery_config or {})
        target_users = config.get("target_user_ids") or []
        audience = config.get("audience") or "operators"

        comms_service = CommsStrategyService(self.db)
        payload = comms_service.build_watch_notification_payload(
            int(event.ecosystem_id),
            {
                "title": config.get("title"),
                "message": config.get("message"),
                "event_type": event.event_type,
                "provider_name": event.provider_name,
                "resource_type": event.resource_type,
                "dedupe_key": event.dedupe_key,
            },
        )

        if not target_users:
            query = (
                self.db.query(User.id)
                .join(UserEcosystemMembership, UserEcosystemMembership.user_id == User.id)
                .filter(
                    UserEcosystemMembership.ecosystem_id == event.ecosystem_id,
                    UserEcosystemMembership.role.in_(UserEcosystemRole.admin_roles()),
                )
            )
            target_users = [row[0] for row in query.all()]

        notification_service = NotificationService(self.db, int(event.ecosystem_id))
        deliveries = []
        for user_id in target_users:
            notification = await notification_service.create_notification(
                user_id=int(user_id),
                notification_type="integration_watch_event",
                title=payload["title"],
                message=payload["message"],
                data={
                    "watch_id": event.watch_id,
                    "event_id": event.id,
                    "provider_name": event.provider_name,
                    "resource_type": event.resource_type,
                    "workflow_slug": payload.get("workflow_slug"),
                    "audience": audience,
                },
                priority="high",
                dedupe_key=event.dedupe_key,
                group_key=payload.get("group_key"),
            )
            deliveries.append({"user_id": int(user_id), "notification_id": notification.id})

        return {
            "success": True,
            "delivery_type": "notification",
            "audience": audience,
            "delivery_count": len(deliveries),
            "deliveries": deliveries,
        }

    async def _dispatch_agent(self, event: InboundEvent, delivery: IntegrationWatchDelivery) -> Dict[str, Any]:
        agent = self.db.query(Agent).filter(
            Agent.id == delivery.target_agent_id,
            Agent.ecosystem_id == event.ecosystem_id,
        ).first()
        if not agent:
            return {"success": False, "error": "Agent target not found"}

        message_text = self._compose_agent_message(event, delivery)
        conversation = Conversation(
            ecosystem_id=event.ecosystem_id,
            agent_id=agent.id,
            title=f"{event.event_type} · {event.resource_type}",
            status="active",
            conversation_type="agent-task",  # canonical ConversationType.AGENT_TASK.value
            langgraph_thread_id=str(uuid.uuid4()),
            conversation_metadata={
                "channel": "integration_watch",
                "watch": {
                    "watch_id": event.watch_id,
                    "event_id": event.id,
                    "provider_type": event.provider_type,
                    "provider_name": event.provider_name,
                    "resource_type": event.resource_type,
                    "resource_id": event.resource_id,
                },
            },
        )
        self.db.add(conversation)
        self.db.flush()

        message = Message(
            conversation_id=conversation.id,
            sender="system",
            role="user",
            content=message_text,
            sender_type="integration_watch",
            content_type="text",
            message_metadata={
                "watch_id": event.watch_id,
                "inbound_event_id": event.id,
                "provider_type": event.provider_type,
                "provider_name": event.provider_name,
                "resource_type": event.resource_type,
                "resource_id": event.resource_id,
                "normalized_payload": event.normalized_payload,
            },
            created_at=utc_now(),
        )
        self.db.add(message)
        self.db.commit()
        self.db.refresh(conversation)
        self.db.refresh(message)

        from modules.conversations.graph_executor import ConversationGraphExecutor
        from modules.providers.llm_priority import LLMPriority

        executor = ConversationGraphExecutor(self.db)
        response_parts: list[str] = []
        blocked = False
        async for chunk in executor.execute_turn(
            conversation=conversation,
            user_message=message.content,
            user=None,
            metadata={
                "activity_category": "integration_watch",
                "watch": {
                    "watch_id": event.watch_id,
                    "event_id": event.id,
                    "provider_type": event.provider_type,
                    "provider_name": event.provider_name,
                },
            },
            priority=LLMPriority.LOW,
        ):
            if not isinstance(chunk, dict):
                continue
            if chunk.get("type") == "activity_blocked":
                blocked = True
            if chunk.get("type") in ("message", "content") and isinstance(chunk.get("content"), str):
                response_parts.append(chunk["content"])
            if chunk.get("type") == "streaming_complete":
                if chunk.get("success") is False:
                    blocked = True
                break

        return {
            "success": not blocked,
            "delivery_type": "agent",
            "agent_id": agent.id,
            "conversation_id": conversation.id,
            "response_preview": "".join(response_parts).strip()[:240],
        }

    def _compose_agent_message(self, event: InboundEvent, delivery: IntegrationWatchDelivery) -> str:
        prompt_prefix = (delivery.delivery_config or {}).get("prompt_prefix")
        normalized_payload = event.normalized_payload or {}
        if "message_text" in normalized_payload:
            content = str(normalized_payload["message_text"])
        elif "inbound_email" in normalized_payload:
            inbound_email = normalized_payload["inbound_email"]
            subject = inbound_email.get("subject") or "(no subject)"
            body = inbound_email.get("body_text") or ""
            content = (
                f"Inbound email event from {inbound_email.get('from_email')} to {inbound_email.get('to_email')}\n"
                f"Subject: {subject}\n\n{body}"
            )
        else:
            content = json.dumps(normalized_payload, indent=2, sort_keys=True)

        base = (
            f"Integration watch event received.\n"
            f"Event type: {event.event_type}\n"
            f"Provider: {event.provider_name}\n"
            f"Resource: {event.resource_type}::{event.resource_id}\n\n"
            f"{content}"
        )
        if prompt_prefix:
            return f"{prompt_prefix}\n\n{base}"
        return base
