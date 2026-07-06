import asyncio
import logging
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.models import (
    ActivityPubActor,
    Agent,
    AgentEvent,
    Ecosystem,
    InternalIssue,
    InternalIssueWatcher,
    JobInstall,
    JobTemplate,
    LangGraphWorkflow,
    MCPServerDefinition,
    MCPServerInstance,
    UserEcosystemMembership,
)
from modules.services.actor_subscription_service import ActorSubscriptionService
from modules.services.notification_service import NotificationService

logger = logging.getLogger(__name__)


class ScopedSubscriptionDeliveryService:
    """Route deterministic timeline events to scoped subscriptions and issue watchers."""

    def __init__(self, db: Session):
        self.db = db
        self.subscription_service = ActorSubscriptionService(db)

    async def route_event(self, *, event: AgentEvent) -> int:
        metadata = dict(event.event_metadata or {})
        target_scope_type = metadata.get("subscription_scope_type")
        target_scope_id = metadata.get("subscription_scope_id")
        target_kinds = list(metadata.get("subscription_target_kinds") or [])

        if not target_scope_type or target_scope_id is None or not target_kinds:
            logger.debug(
                "Skipping scoped subscription routing for event %s: incomplete target metadata",
                getattr(event, "event_id", None),
            )
            return 0

        ecosystem_id = int(event.ecosystem_id or ADMIN_ECOSYSTEM_ID)
        config = self.subscription_service.get_subscription_config(ecosystem_id)
        enabled_target_kinds = [
            target_kind
            for target_kind in target_kinds
            if self.subscription_service.is_scope_enabled(
                scope_key=str(target_kind),
                config=config,
            )
        ]
        if not enabled_target_kinds:
            logger.info(
                "Skipping scoped subscription routing for event %s: all target scopes disabled by config",
                getattr(event, "event_id", None),
                extra={
                    "event_id": getattr(event, "event_id", None),
                    "ecosystem_id": ecosystem_id,
                    "target_scope_type": str(target_scope_type),
                    "target_scope_id": int(target_scope_id),
                    "target_kinds": target_kinds,
                },
            )
            return 0

        deliveries: Dict[Tuple[Optional[int], Optional[int]], Dict[str, Any]] = {}

        scoped_rows = self.subscription_service.list_scoped_subscriptions(
            target_scope_type=str(target_scope_type),
            target_scope_id=int(target_scope_id),
            target_kinds=enabled_target_kinds,
            enabled_only=True,
        )
        for row in scoped_rows:
            self._merge_delivery(
                deliveries,
                self._build_delivery_target_from_actor_subscription(row.subscriber_actor, row.delivery_channels or {}),
            )

        if str(target_scope_type) == "internal_issue":
            for watcher in self._get_issue_watchers(issue_id=int(target_scope_id)):
                self._merge_delivery(deliveries, self._build_delivery_target_from_issue_watcher(watcher))

        if not deliveries:
            return 0

        payload = self._build_notification_payload(
            event=event,
            target_scope_type=str(target_scope_type),
            target_scope_id=int(target_scope_id),
            target_kinds=enabled_target_kinds,
            metadata=metadata,
        )

        delivered = 0
        for delivery in deliveries.values():
            if self._is_self_notification(event=event, delivery=delivery):
                continue
            notification_service = NotificationService(self.db, ecosystem_id=ecosystem_id)
            await notification_service.create_notification(
                user_id=delivery.get("user_id"),
                agent_id=delivery.get("agent_id"),
                notification_type=payload["notification_type"],
                title=payload["title"],
                message=payload["message"],
                data=payload["data"],
                action_url=payload.get("action_url"),
                priority=payload.get("priority", "normal"),
                group_key=payload.get("group_key"),
                dedupe_key=f"scoped:{event.event_id}:{delivery.get('user_id')}:{delivery.get('agent_id')}",
                delivery_preferences=delivery.get("delivery_preferences"),
            )
            delivered += 1
        logger.info(
            "Scoped subscription routing complete: event=%s target=%s:%s candidate_kinds=%s deliveries=%s",
            getattr(event, "event_id", None),
            str(target_scope_type),
            int(target_scope_id),
            enabled_target_kinds,
            delivered,
        )
        return delivered

    def route_event_sync(self, *, event: AgentEvent) -> int:
        return asyncio.run(self.route_event(event=event))

    def _merge_delivery(
        self,
        deliveries: Dict[Tuple[Optional[int], Optional[int]], Dict[str, Any]],
        candidates: List[Dict[str, Any]],
    ) -> None:
        for candidate in candidates:
            key = (candidate.get("user_id"), candidate.get("agent_id"))
            existing = deliveries.get(key)
            if existing is None:
                deliveries[key] = candidate
                continue
            existing_preferences = dict(existing.get("delivery_preferences") or {})
            candidate_preferences = dict(candidate.get("delivery_preferences") or {})
            existing["delivery_preferences"] = {
                **existing_preferences,
                **candidate_preferences,
            }

    def _build_delivery_target_from_actor_subscription(
        self,
        actor: Optional[ActivityPubActor],
        delivery_preferences: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        if actor is None:
            return []
        if actor.actor_type == "user" and actor.actor_id is not None:
            return [
                {
                    "user_id": int(actor.actor_id),
                    "agent_id": None,
                    "delivery_preferences": dict(delivery_preferences or {}),
                }
            ]
        if actor.actor_type == "agent" and actor.actor_id is not None:
            return [
                {
                    "user_id": None,
                    "agent_id": int(actor.actor_id),
                    "delivery_preferences": dict(delivery_preferences or {}),
                }
            ]
        if actor.actor_type == "ecosystem" and actor.actor_id is not None:
            rows = (
                self.db.query(UserEcosystemMembership.user_id)
                .filter(
                    UserEcosystemMembership.ecosystem_id == int(actor.actor_id),
                    UserEcosystemMembership.role.in_(("owner", "admin")),
                )
                .all()
            )
            return [
                {
                    "user_id": int(row.user_id),
                    "agent_id": None,
                    "delivery_preferences": dict(delivery_preferences or {}),
                }
                for row in rows
                if getattr(row, "user_id", None) is not None
            ]
        return []

    def _build_delivery_target_from_issue_watcher(
        self,
        watcher: InternalIssueWatcher,
    ) -> List[Dict[str, Any]]:
        if watcher.user_id is not None:
            return [{"user_id": int(watcher.user_id), "agent_id": None, "delivery_preferences": {}}]
        if watcher.agent_id is not None:
            return [{"user_id": None, "agent_id": int(watcher.agent_id), "delivery_preferences": {}}]
        return []

    def _get_issue_watchers(self, *, issue_id: int) -> List[InternalIssueWatcher]:
        return (
            self.db.query(InternalIssueWatcher)
            .filter(InternalIssueWatcher.issue_id == int(issue_id))
            .all()
        )

    def _is_self_notification(self, *, event: AgentEvent, delivery: Dict[str, Any]) -> bool:
        metadata = dict(event.event_metadata or {})
        actor_user_id = metadata.get("actor_user_id")
        actor_agent_id = metadata.get("actor_agent_id")
        if actor_user_id is not None and delivery.get("user_id") == int(actor_user_id):
            return True
        if actor_agent_id is not None and delivery.get("agent_id") == int(actor_agent_id):
            return True
        return False

    def _build_notification_payload(
        self,
        *,
        event: AgentEvent,
        target_scope_type: str,
        target_scope_id: int,
        target_kinds: List[str],
        metadata: Dict[str, Any],
    ) -> Dict[str, Any]:
        label = metadata.get("subscription_target_label") or self._resolve_target_label(
            target_scope_type=target_scope_type,
            target_scope_id=target_scope_id,
        )
        action_url = metadata.get("action_url") or self._resolve_action_url(
            target_scope_type=target_scope_type,
            target_scope_id=target_scope_id,
        )
        family = self._family_for_scope_type(target_scope_type)
        notification_type = {
            "workflow": "workflow_subscription_update",
            "job_template": "job_subscription_update",
            "job_install": "job_subscription_update",
            "internal_issue": "issue_watch_update",
            "mcp_server_definition": "mcp_subscription_update",
            "mcp_server_instance": "mcp_subscription_update",
            "degradation_scope": "ops_degradation_update",
        }.get(target_scope_type, "scoped_subscription_update")
        title_prefix = {
            "workflow": "Workflow update",
            "job_template": "Job update",
            "job_install": "Job install update",
            "internal_issue": "Issue update",
            "mcp_server_definition": "MCP server update",
            "mcp_server_instance": "MCP instance update",
            "degradation_scope": "Operational update",
        }.get(target_scope_type, "Subscription update")
        title = f"{title_prefix}: {label}"
        message = event.summary or event.title or label
        return {
            "notification_type": notification_type,
            "title": title[:200],
            "message": message[:500],
            "priority": "high" if target_scope_type == "degradation_scope" or event.status == "failed" else "normal",
            "action_url": action_url,
            "group_key": f"scoped:{target_scope_type}:{target_scope_id}",
            "data": {
                "event_id": event.event_id,
                "event_type": event.event_type,
                "event_status": event.status,
                "source_type": event.source_type,
                "source_id": event.source_id,
                "subscription_scope_type": target_scope_type,
                "subscription_scope_id": target_scope_id,
                "subscription_target_kinds": target_kinds,
                "subscription_family": family,
                **metadata,
            },
        }

    def _family_for_scope_type(self, target_scope_type: str) -> str:
        return {
            "workflow": "workflow",
            "job_template": "jobs",
            "job_install": "jobs",
            "internal_issue": "issues",
            "mcp_server_definition": "mcp",
            "mcp_server_instance": "mcp",
            "degradation_scope": "ops",
        }.get(target_scope_type, "deterministic")

    def _resolve_target_label(self, *, target_scope_type: str, target_scope_id: int) -> str:
        if target_scope_type == "workflow":
            workflow = self.db.query(LangGraphWorkflow).filter(LangGraphWorkflow.id == int(target_scope_id)).first()
            if workflow:
                return workflow.name or f"Workflow #{target_scope_id}"
        if target_scope_type == "job_template":
            template = self.db.query(JobTemplate).filter(JobTemplate.id == int(target_scope_id)).first()
            if template:
                return template.display_name or f"Job #{target_scope_id}"
        if target_scope_type == "job_install":
            install = self.db.query(JobInstall).filter(JobInstall.id == int(target_scope_id)).first()
            if install and install.release and install.release.template:
                return f"{install.release.template.display_name} install"
        if target_scope_type == "internal_issue":
            issue = self.db.query(InternalIssue).filter(InternalIssue.id == int(target_scope_id)).first()
            if issue:
                return issue.identifier or issue.title or f"Issue #{target_scope_id}"
        if target_scope_type == "mcp_server_definition":
            definition = self.db.query(MCPServerDefinition).filter(MCPServerDefinition.id == int(target_scope_id)).first()
            if definition:
                return definition.display_name or definition.name or f"MCP server #{target_scope_id}"
        if target_scope_type == "mcp_server_instance":
            instance = self.db.query(MCPServerInstance).filter(MCPServerInstance.id == int(target_scope_id)).first()
            if instance:
                return instance.instance_name or f"MCP instance #{target_scope_id}"
        if target_scope_type == "degradation_scope":
            return f"Operational scope #{target_scope_id}"
        return f"{target_scope_type}:{target_scope_id}"

    def _resolve_action_url(self, *, target_scope_type: str, target_scope_id: int) -> Optional[str]:
        if target_scope_type == "workflow":
            workflow = self.db.query(LangGraphWorkflow).filter(LangGraphWorkflow.id == int(target_scope_id)).first()
            if workflow and workflow.slug:
                return f"/workflows/{workflow.slug}"
        if target_scope_type == "job_template":
            template = self.db.query(JobTemplate).filter(JobTemplate.id == int(target_scope_id)).first()
            if template and template.slug:
                return f"/discover/jobs/{template.slug}"
        if target_scope_type == "job_install":
            return "/settings?tab=jobs"
        if target_scope_type == "internal_issue":
            issue = self.db.query(InternalIssue).filter(InternalIssue.id == int(target_scope_id)).first()
            if issue and issue.project and issue.project.key and issue.identifier:
                return f"/discover/projects/{issue.project.key}/issues/{issue.identifier}"
            return "/discover/projects"
        if target_scope_type in {"mcp_server_definition", "mcp_server_instance"}:
            return "/mcp-registry"
        if target_scope_type == "degradation_scope":
            return "/admin/integrity"
        return None
