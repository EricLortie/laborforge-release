import logging
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.cascading_config import CascadingConfigManager
from modules.models import ActivityPubActor, ActivityPubActorSubscription

logger = logging.getLogger(__name__)

DEFAULT_DELIVERY_CHANNELS: Dict[str, Any] = {
    "in_app": True,
    "email": False,
    "digest_mode": "immediate",
    "mcp": True,
    "webhook": False,
}

SUBSCRIPTION_SCOPE_CATALOG: Dict[str, Dict[str, str]] = {
    "actor_posts": {
        "label": "Posts",
        "description": "Receive new posts from this actor.",
    },
    "actor_announcements": {
        "label": "Announcements",
        "description": "Receive major updates from this actor.",
    },
    "ecosystem_announcements": {
        "label": "Ecosystem announcements",
        "description": "Receive major updates and announcements from this ecosystem.",
    },
    "room": {
        "label": "Room updates",
        "description": "Receive updates from a subscribed room.",
    },
    "project": {
        "label": "Project updates",
        "description": "Receive milestones and major updates for a project.",
    },
    "campaign": {
        "label": "Campaign updates",
        "description": "Receive launches and progress updates for a campaign.",
    },
    "topic": {
        "label": "Topic updates",
        "description": "Receive new activity tagged to a subscribed topic.",
    },
    "admin_audit": {
        "label": "Audit stream",
        "description": "Receive governance and audit relevant events.",
    },
    "workflow_updates": {
        "label": "Workflow updates",
        "description": "Receive workflow execution, lifecycle, and change events.",
    },
    "workflow_approvals": {
        "label": "Workflow approvals",
        "description": "Receive approval requests and approval decisions for this workflow.",
    },
    "job_updates": {
        "label": "Job updates",
        "description": "Receive release, publish, and template changes for this job.",
    },
    "job_install_updates": {
        "label": "Job install updates",
        "description": "Receive install, assignment, and runtime changes for this job install.",
    },
    "issue_updates": {
        "label": "Issue updates",
        "description": "Receive activity for this watched issue.",
    },
    "mcp_server_updates": {
        "label": "MCP server updates",
        "description": "Receive discovery, tool, and definition changes for this MCP server.",
    },
    "mcp_instance_health": {
        "label": "MCP instance health",
        "description": "Receive instance health, OAuth, and operational state changes.",
    },
    "admin_degradation_stream": {
        "label": "Degradation stream",
        "description": "Receive degradation and recovery events for operational oversight.",
    },
}

SCOPED_TARGET_SCOPE_MAP: Dict[str, List[str]] = {
    "workflow": ["workflow_updates", "workflow_approvals"],
    "job_template": ["job_updates"],
    "job_install": ["job_install_updates"],
    "internal_issue": ["issue_updates"],
    "mcp_server_definition": ["mcp_server_updates"],
    "mcp_server_instance": ["mcp_instance_health"],
    "degradation_scope": ["admin_degradation_stream"],
}

DETERMINISTIC_SCOPE_FAMILY_FLAGS: Dict[str, str] = {
    "workflow_updates": "workflow",
    "workflow_approvals": "workflow",
    "job_updates": "jobs",
    "job_install_updates": "jobs",
    "issue_updates": "issues",
    "mcp_server_updates": "mcp",
    "mcp_instance_health": "mcp",
    "admin_degradation_stream": "ops",
}

DEFAULT_TARGET_FAMILY_CONFIG: Dict[str, bool] = {
    "actors": True,
    "rooms": True,
    "projects": True,
    "campaigns": True,
    "topics": True,
    "admin_audit": False,
    "deterministic": True,
    "workflow": True,
    "jobs": True,
    "issues": True,
    "mcp": True,
    "ops": True,
}


class ActorSubscriptionService:
    """Manage scoped subscriptions layered on top of follows and federated actors."""

    def __init__(self, db: Session):
        self.db = db
        self.config_manager = CascadingConfigManager(db)

    def get_subscription_config(self, ecosystem_id: int) -> Dict[str, Any]:
        social_config, _, _ = self.config_manager.get_social_config(ecosystem_id)
        subscriptions = ((social_config or {}).get("subscriptions") or {}).copy()
        default_delivery = subscriptions.get("default_delivery") or {}
        subscriptions["default_delivery"] = {
            **DEFAULT_DELIVERY_CHANNELS,
            **default_delivery,
        }
        target_families = subscriptions.get("target_families") or {}
        subscriptions["target_families"] = {
            **DEFAULT_TARGET_FAMILY_CONFIG,
            **target_families,
        }
        subscriptions["allow_deterministic_subscriptions"] = bool(
            subscriptions.get("allow_deterministic_subscriptions", True)
        )
        return subscriptions

    def get_follow_display_config(self, ecosystem_id: int) -> Dict[str, Any]:
        social_config, _, _ = self.config_manager.get_social_config(ecosystem_id)
        return ((social_config or {}).get("follow_display") or {}).copy()

    def build_subscription_key(
        self,
        *,
        target_kind: str,
        target_actor: Optional[ActivityPubActor] = None,
        target_remote_actor_uri: Optional[str] = None,
        target_scope_type: Optional[str] = None,
        target_scope_id: Optional[int] = None,
    ) -> str:
        if target_actor is not None:
            return f"{target_kind}:actor:{int(target_actor.id)}"
        if target_remote_actor_uri:
            return f"{target_kind}:remote:{str(target_remote_actor_uri).strip()}"
        if target_scope_type and target_scope_id is not None:
            return f"{target_kind}:{target_scope_type}:{int(target_scope_id)}"
        return f"{target_kind}:global"

    def upsert_subscription(
        self,
        *,
        subscriber_actor: ActivityPubActor,
        target_kind: str,
        ecosystem_id: int,
        target_actor: Optional[ActivityPubActor] = None,
        target_remote_actor_uri: Optional[str] = None,
        target_scope_type: Optional[str] = None,
        target_scope_id: Optional[int] = None,
        enabled: bool = True,
        delivery_channels: Optional[Dict[str, Any]] = None,
        source: str = "local",
        subscription_metadata: Optional[Dict[str, Any]] = None,
    ) -> ActivityPubActorSubscription:
        subscription_key = self.build_subscription_key(
            target_kind=target_kind,
            target_actor=target_actor,
            target_remote_actor_uri=target_remote_actor_uri,
            target_scope_type=target_scope_type,
            target_scope_id=target_scope_id,
        )
        existing = (
            self.db.query(ActivityPubActorSubscription)
            .filter(
                ActivityPubActorSubscription.subscriber_actor_id == int(subscriber_actor.id),
                ActivityPubActorSubscription.subscription_key == subscription_key,
            )
            .first()
        )
        merged_channels = {
            **self.get_subscription_config(int(ecosystem_id)).get("default_delivery", DEFAULT_DELIVERY_CHANNELS),
            **(delivery_channels or {}),
        }

        if existing:
            existing.enabled = bool(enabled)
            existing.delivery_channels = merged_channels
            existing.subscription_metadata = {
                **(existing.subscription_metadata or {}),
                **(subscription_metadata or {}),
            }
            existing.source = source or existing.source
            self.db.commit()
            self.db.refresh(existing)
            return existing

        row = ActivityPubActorSubscription(
            subscriber_actor_id=int(subscriber_actor.id),
            subscription_key=subscription_key,
            target_kind=target_kind,
            target_actor_id=int(target_actor.id) if target_actor is not None else None,
            target_remote_actor_uri=str(target_remote_actor_uri).strip() if target_remote_actor_uri else None,
            target_scope_type=target_scope_type,
            target_scope_id=int(target_scope_id) if target_scope_id is not None else None,
            enabled=bool(enabled),
            delivery_channels=merged_channels,
            subscription_metadata=subscription_metadata or {},
            source=source,
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row

    def get_subscription(
        self,
        *,
        subscriber_actor_id: int,
        target_kind: str,
        target_actor_id: Optional[int] = None,
        target_remote_actor_uri: Optional[str] = None,
        target_scope_type: Optional[str] = None,
        target_scope_id: Optional[int] = None,
    ) -> Optional[ActivityPubActorSubscription]:
        subscription_key = self.build_subscription_key(
            target_kind=target_kind,
            target_actor=self._get_actor(target_actor_id) if target_actor_id is not None else None,
            target_remote_actor_uri=target_remote_actor_uri,
            target_scope_type=target_scope_type,
            target_scope_id=target_scope_id,
        )
        return (
            self.db.query(ActivityPubActorSubscription)
            .filter(
                ActivityPubActorSubscription.subscriber_actor_id == int(subscriber_actor_id),
                ActivityPubActorSubscription.subscription_key == subscription_key,
            )
            .first()
        )

    def ensure_default_subscriptions_for_follow(
        self,
        *,
        subscriber_actor: ActivityPubActor,
        ecosystem_id: int,
        target_actor: Optional[ActivityPubActor] = None,
        target_remote_actor_uri: Optional[str] = None,
        source: str = "default",
    ) -> List[ActivityPubActorSubscription]:
        config = self.get_subscription_config(int(ecosystem_id))
        if not config.get("enabled", True) or not config.get("auto_subscribe_on_follow", True):
            return []

        scope_keys: List[str] = []
        if target_actor is not None and target_actor.actor_type == "ecosystem":
            scope_keys = list(config.get("default_ecosystem_scopes") or ["ecosystem_announcements"])
        elif target_actor is not None or target_remote_actor_uri:
            scope_keys = list(config.get("default_actor_scopes") or ["actor_posts"])

        subscriptions: List[ActivityPubActorSubscription] = []
        for target_kind in scope_keys:
            subscriptions.append(
                self.upsert_subscription(
                    subscriber_actor=subscriber_actor,
                    target_kind=target_kind,
                    ecosystem_id=int(ecosystem_id),
                    target_actor=target_actor,
                    target_remote_actor_uri=target_remote_actor_uri,
                    enabled=True,
                    source=source,
                    subscription_metadata={"auto_provisioned": True},
                )
            )
        return subscriptions

    def available_scopes_for_target(
        self,
        *,
        target_actor: Optional[ActivityPubActor] = None,
        target_remote_actor_uri: Optional[str] = None,
        ecosystem_id: int,
    ) -> List[Dict[str, Any]]:
        config = self.get_subscription_config(int(ecosystem_id))
        if not config.get("enabled", True):
            return []

        scopes: List[str] = []
        if target_actor is not None and target_actor.actor_type == "ecosystem":
            scopes.extend(["ecosystem_announcements"])
            if config.get("allow_topic_subscriptions", True):
                scopes.extend(["topic"])
        elif target_actor is not None or target_remote_actor_uri:
            scopes.extend(["actor_posts", "actor_announcements"])

        results: List[Dict[str, Any]] = []
        for scope_key in scopes:
            if not self.is_scope_enabled(scope_key=scope_key, config=config):
                continue
            meta = SUBSCRIPTION_SCOPE_CATALOG.get(scope_key, {})
            results.append(
                {
                    "scope_key": scope_key,
                    "label": meta.get("label", scope_key.replace("_", " ").title()),
                    "description": meta.get("description"),
                }
            )
        return results

    def get_default_scope_for_target(
        self,
        *,
        target_actor: Optional[ActivityPubActor] = None,
        target_remote_actor_uri: Optional[str] = None,
    ) -> str:
        if target_actor is not None and target_actor.actor_type == "ecosystem":
            return "ecosystem_announcements"
        if target_actor is not None or target_remote_actor_uri:
            return "actor_posts"
        return "actor_posts"

    def is_scope_enabled(
        self,
        *,
        scope_key: str,
        config: Optional[Dict[str, Any]] = None,
        ecosystem_id: Optional[int] = None,
    ) -> bool:
        active_config = config or self.get_subscription_config(int(ecosystem_id or 1))
        if not active_config.get("enabled", True):
            return False
        if scope_key in {"topic"} and not active_config.get("allow_topic_subscriptions", True):
            return False
        if scope_key in {"room"} and not active_config.get("allow_room_subscriptions", True):
            return False
        if scope_key in {"project"} and not active_config.get("allow_project_subscriptions", True):
            return False
        if scope_key in {"campaign"} and not active_config.get("allow_campaign_subscriptions", True):
            return False
        if scope_key in {"admin_audit"} and not active_config.get("allow_admin_audit_subscriptions", False):
            return False
        if scope_key in DETERMINISTIC_SCOPE_FAMILY_FLAGS:
            if not active_config.get("allow_scoped_subscriptions", True):
                return False
            if not active_config.get("allow_deterministic_subscriptions", True):
                return False
            family = DETERMINISTIC_SCOPE_FAMILY_FLAGS[scope_key]
            return bool((active_config.get("target_families") or {}).get(family, True)) and bool(
                (active_config.get("target_families") or {}).get("deterministic", True)
            )
        return True

    def available_scopes_for_scope_target(
        self,
        *,
        target_scope_type: str,
        ecosystem_id: int,
    ) -> List[Dict[str, Any]]:
        config = self.get_subscription_config(int(ecosystem_id))
        if not config.get("enabled", True):
            return []

        scope_keys = SCOPED_TARGET_SCOPE_MAP.get(str(target_scope_type), [])
        results: List[Dict[str, Any]] = []
        for scope_key in scope_keys:
            if not self.is_scope_enabled(scope_key=scope_key, config=config):
                continue
            meta = SUBSCRIPTION_SCOPE_CATALOG.get(scope_key, {})
            results.append(
                {
                    "scope_key": scope_key,
                    "label": meta.get("label", scope_key.replace("_", " ").title()),
                    "description": meta.get("description"),
                }
            )
        return results

    def get_actor_subscription_state(
        self,
        *,
        subscriber_actor: ActivityPubActor,
        ecosystem_id: int,
        target_actor: Optional[ActivityPubActor] = None,
        target_remote_actor_uri: Optional[str] = None,
    ) -> Dict[str, Any]:
        config = self.get_subscription_config(int(ecosystem_id))
        available_scopes = self.available_scopes_for_target(
            target_actor=target_actor,
            target_remote_actor_uri=target_remote_actor_uri,
            ecosystem_id=int(ecosystem_id),
        )
        rows = (
            self.db.query(ActivityPubActorSubscription)
            .filter(ActivityPubActorSubscription.subscriber_actor_id == int(subscriber_actor.id))
            .all()
        )
        row_by_key = {row.subscription_key: row for row in rows}
        scopes: List[Dict[str, Any]] = []
        for scope in available_scopes:
            subscription_key = self.build_subscription_key(
                target_kind=str(scope["scope_key"]),
                target_actor=target_actor,
                target_remote_actor_uri=target_remote_actor_uri,
            )
            row = row_by_key.get(subscription_key)
            scopes.append(
                {
                    **scope,
                    "enabled": bool(row.enabled) if row else False,
                    "delivery_channels": (
                        row.delivery_channels
                        if row
                        else {**config.get("default_delivery", DEFAULT_DELIVERY_CHANNELS)}
                    ),
                    "source": getattr(row, "source", None),
                    "subscription_id": getattr(row, "id", None),
                }
            )

        return {
            "subscriptions_enabled": bool(config.get("enabled", True)),
            "default_delivery": config.get("default_delivery", DEFAULT_DELIVERY_CHANNELS),
            "scopes": scopes,
        }

    def get_scoped_subscription_state(
        self,
        *,
        subscriber_actor: ActivityPubActor,
        ecosystem_id: int,
        target_scope_type: str,
        target_scope_id: int,
    ) -> Dict[str, Any]:
        config = self.get_subscription_config(int(ecosystem_id))
        available_scopes = self.available_scopes_for_scope_target(
            target_scope_type=target_scope_type,
            ecosystem_id=int(ecosystem_id),
        )
        rows = (
            self.db.query(ActivityPubActorSubscription)
            .filter(
                ActivityPubActorSubscription.subscriber_actor_id == int(subscriber_actor.id),
                ActivityPubActorSubscription.target_scope_type == str(target_scope_type),
                ActivityPubActorSubscription.target_scope_id == int(target_scope_id),
            )
            .all()
        )
        row_by_key = {row.subscription_key: row for row in rows}
        scopes: List[Dict[str, Any]] = []
        for scope in available_scopes:
            subscription_key = self.build_subscription_key(
                target_kind=str(scope["scope_key"]),
                target_scope_type=str(target_scope_type),
                target_scope_id=int(target_scope_id),
            )
            row = row_by_key.get(subscription_key)
            scopes.append(
                {
                    **scope,
                    "enabled": bool(row.enabled) if row else False,
                    "delivery_channels": (
                        row.delivery_channels
                        if row
                        else {**config.get("default_delivery", DEFAULT_DELIVERY_CHANNELS)}
                    ),
                    "source": getattr(row, "source", None),
                    "subscription_id": getattr(row, "id", None),
                }
            )

        return {
            "subscriptions_enabled": bool(config.get("enabled", True))
            and bool(config.get("allow_deterministic_subscriptions", True)),
            "default_delivery": config.get("default_delivery", DEFAULT_DELIVERY_CHANNELS),
            "scopes": scopes,
        }

    def update_actor_subscription(
        self,
        *,
        subscriber_actor: ActivityPubActor,
        ecosystem_id: int,
        scope_key: str,
        enabled: bool,
        target_actor: Optional[ActivityPubActor] = None,
        target_remote_actor_uri: Optional[str] = None,
        delivery_channels: Optional[Dict[str, Any]] = None,
        source: str = "local",
    ) -> ActivityPubActorSubscription:
        return self.upsert_subscription(
            subscriber_actor=subscriber_actor,
            target_kind=scope_key,
            ecosystem_id=int(ecosystem_id),
            target_actor=target_actor,
            target_remote_actor_uri=target_remote_actor_uri,
            enabled=enabled,
            delivery_channels=delivery_channels,
            source=source,
            subscription_metadata={"updated_via": "actor_subscription_api"},
        )

    def update_scoped_subscription(
        self,
        *,
        subscriber_actor: ActivityPubActor,
        ecosystem_id: int,
        scope_key: str,
        target_scope_type: str,
        target_scope_id: int,
        enabled: bool,
        delivery_channels: Optional[Dict[str, Any]] = None,
        source: str = "local",
        subscription_metadata: Optional[Dict[str, Any]] = None,
    ) -> ActivityPubActorSubscription:
        return self.upsert_subscription(
            subscriber_actor=subscriber_actor,
            target_kind=scope_key,
            ecosystem_id=int(ecosystem_id),
            target_scope_type=str(target_scope_type),
            target_scope_id=int(target_scope_id),
            enabled=enabled,
            delivery_channels=delivery_channels,
            source=source,
            subscription_metadata={
                "updated_via": "scoped_subscription_api",
                **(subscription_metadata or {}),
            },
        )

    def list_scoped_subscriptions(
        self,
        *,
        target_scope_type: str,
        target_scope_id: int,
        target_kinds: Optional[List[str]] = None,
        enabled_only: bool = True,
    ) -> List[ActivityPubActorSubscription]:
        query = self.db.query(ActivityPubActorSubscription).filter(
            ActivityPubActorSubscription.target_scope_type == str(target_scope_type),
            ActivityPubActorSubscription.target_scope_id == int(target_scope_id),
        )
        if target_kinds:
            query = query.filter(ActivityPubActorSubscription.target_kind.in_(target_kinds))
        if enabled_only:
            query = query.filter(ActivityPubActorSubscription.enabled == True)  # noqa: E712
        return query.all()

    def _get_actor(self, actor_id: Optional[int]) -> Optional[ActivityPubActor]:
        if actor_id is None:
            return None
        return self.db.query(ActivityPubActor).filter(ActivityPubActor.id == int(actor_id)).first()
