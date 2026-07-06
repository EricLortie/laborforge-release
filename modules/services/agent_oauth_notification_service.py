"""
Agent OAuth Notification Service

Creates and manages notifications for agent external accounts that need OAuth setup.

When agents are seeded with external_accounts configuration, this service creates
notifications alerting administrators that manual OAuth authorization is required.
"""

import logging
from typing import List, Optional, Dict, Any
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from modules.models import (
    Notification,
    Agent,
    AgentExternalAccount,
    ConnectedAccount,
    User,
    UserEcosystemMembership,
    Ecosystem,
    AgentEmailBinding,
    AgentCalendarBinding,
    AgentProjectBinding,
    AgentCommunicationBinding,
    AgentMCPPermission,
)
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


class AgentOAuthNotificationService:
    """
    Service for managing OAuth-related notifications for agents.

    Creates notifications when:
    - External accounts are seeded that need OAuth setup
    - OAuth tokens expire and need re-authorization
    - OAuth errors occur that require manual intervention
    """

    # Notification types
    NOTIFICATION_TYPE_OAUTH_REQUIRED = "agent_oauth_required"
    NOTIFICATION_TYPE_OAUTH_EXPIRED = "agent_oauth_expired"
    NOTIFICATION_TYPE_OAUTH_ERROR = "agent_oauth_error"
    NOTIFICATION_TYPE_PROVIDER_OAUTH_REQUIRED = "integration_provider_oauth_required"
    NOTIFICATION_TYPE_PROVIDER_AGENT_BLOCKED = "integration_provider_agent_auth_required"

    # Verification notification types — parallel surface for non-OAuth
    # providers (IMAP / app-password / API-key) that need a connection
    # test before LaborForge can use them. Mutually exclusive with the
    # OAuth notifications above — sync_provider_verification_notifications
    # skips when the provider is OAuth-blocked.
    NOTIFICATION_TYPE_PROVIDER_VERIFICATION_REQUIRED = "integration_provider_verification_required"
    NOTIFICATION_TYPE_PROVIDER_AGENT_VERIFICATION_BLOCKED = "integration_provider_agent_verification_required"

    NOTIFICATION_CATEGORY = "system"

    def __init__(self, db: Session, ecosystem_id: Optional[int] = None):
        self.db = db
        self.ecosystem_id = ecosystem_id or ADMIN_ECOSYSTEM_ID

    def _resolve_recipient_user_ids(
        self,
        notify_user_id: Optional[int] = None,
        connected_account: Optional[ConnectedAccount] = None,
        include_ecosystem_admins: bool = True,
    ) -> List[int]:
        """Resolve the relevant human recipients for OAuth-action notifications."""
        recipient_ids: set[int] = set()

        if notify_user_id:
            recipient_ids.add(int(notify_user_id))

        if connected_account and connected_account.created_by_user_id:
            recipient_ids.add(int(connected_account.created_by_user_id))

        if include_ecosystem_admins:
            memberships = (
                self.db.query(UserEcosystemMembership)
                .filter(UserEcosystemMembership.ecosystem_id == self.ecosystem_id)
                .all()
            )
            for membership in memberships:
                user = membership.user
                if not user or not user.is_active:
                    continue
                if membership.effective_access_tier in {"owner", "admin"}:
                    recipient_ids.add(int(membership.user_id))

        superusers = (
            self.db.query(User)
            .filter(
                User.is_superuser == True,  # noqa: E712
                User.is_active == True,  # noqa: E712
            )
            .all()
        )
        for user in superusers:
            recipient_ids.add(int(user.id))

        return sorted(recipient_ids)

    def _upsert_user_notification(
        self,
        *,
        user_id: int,
        notification_type: str,
        title: str,
        message: str,
        data: Dict[str, Any],
        action_url: Optional[str],
        action_buttons: Optional[List[Dict[str, Any]]],
        priority: str,
        group_key: str,
        dedupe_key: str,
    ) -> Notification:
        existing = (
            self.db.query(Notification)
            .filter(
                Notification.user_id == user_id,
                Notification.ecosystem_id == self.ecosystem_id,
                Notification.type == notification_type,
                Notification.dedupe_key == dedupe_key,
                Notification.is_archived == False,  # noqa: E712
            )
            .first()
        )

        if existing:
            existing.title = title
            existing.message = message
            existing.priority = priority
            existing.data = data
            existing.action_url = action_url
            existing.action_buttons = action_buttons or []
            existing.group_key = group_key
            existing.is_read = False
            existing.read_at = None
            existing.updated_at = datetime.now(timezone.utc)
            notification = existing
        else:
            notification = Notification(
                user_id=user_id,
                ecosystem_id=self.ecosystem_id,
                type=notification_type,
                category=self.NOTIFICATION_CATEGORY,
                priority=priority,
                title=title,
                message=message,
                data=data,
                action_url=action_url,
                action_buttons=action_buttons or [],
                group_key=group_key,
                dedupe_key=dedupe_key,
                last_event_at=datetime.now(timezone.utc),
            )
            self.db.add(notification)

        self.db.commit()
        self.db.refresh(notification)
        return notification

    def _archive_notifications(
        self,
        *,
        notification_types: List[str],
        match_data: Dict[str, Any],
    ) -> int:
        notifications = (
            self.db.query(Notification)
            .filter(
                Notification.ecosystem_id == self.ecosystem_id,
                Notification.type.in_(notification_types),
                Notification.is_archived == False,  # noqa: E712
            )
            .all()
        )

        count = 0
        for notification in notifications:
            data = notification.data or {}
            if any(data.get(key) != value for key, value in match_data.items()):
                continue
            notification.is_read = True
            notification.read_at = datetime.now(timezone.utc)
            notification.is_archived = True
            notification.archived_at = datetime.now(timezone.utc)
            count += 1

        if count:
            self.db.commit()
        return count

    def _provider_settings_url(self, provider_type: str) -> Optional[str]:
        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == self.ecosystem_id).first()
        if not ecosystem:
            return None
        tab_map = {
            "email": "email",
            "calendar": "calendar",
            "project": "projects",
            "communication": "communication",
            "mcp": "mcp",
        }
        tab = tab_map.get(provider_type)
        if not tab:
            return None
        return f"/ecosystem/{ecosystem.slug}/settings/{tab}"

    def _dependent_agents_for_provider(self, provider_type: str, provider_id: int) -> List[Agent]:
        if provider_type == "email":
            bindings = (
                self.db.query(AgentEmailBinding)
                .filter(
                    (AgentEmailBinding.email_provider_id == provider_id)
                    | (AgentEmailBinding.provider_override_id == provider_id)
                )
                .all()
            )
        elif provider_type == "calendar":
            bindings = (
                self.db.query(AgentCalendarBinding)
                .filter(
                    (AgentCalendarBinding.calendar_provider_id == provider_id)
                    | (AgentCalendarBinding.provider_override_id == provider_id)
                )
                .all()
            )
        elif provider_type == "project":
            bindings = (
                self.db.query(AgentProjectBinding)
                .filter(
                    (AgentProjectBinding.project_provider_id == provider_id)
                    | (AgentProjectBinding.provider_override_id == provider_id)
                )
                .all()
            )
        elif provider_type == "communication":
            bindings = (
                self.db.query(AgentCommunicationBinding)
                .filter(
                    (AgentCommunicationBinding.communication_provider_id == provider_id)
                    | (AgentCommunicationBinding.provider_override_id == provider_id)
                )
                .all()
            )
        elif provider_type == "mcp":
            bindings = (
                self.db.query(AgentMCPPermission)
                .filter(
                    AgentMCPPermission.mcp_instance_id == provider_id,
                    AgentMCPPermission.enabled == True,  # noqa: E712
                )
                .all()
            )
        else:
            return []

        seen_agent_ids: set[int] = set()
        agents: List[Agent] = []
        for binding in bindings:
            if not binding.agent or binding.agent_id in seen_agent_ids:
                continue
            seen_agent_ids.add(int(binding.agent_id))
            agents.append(binding.agent)
        return agents

    def create_oauth_required_notification(
        self,
        agent: Agent,
        external_account: AgentExternalAccount,
        connected_account: ConnectedAccount,
        notify_user_id: Optional[int] = None
    ) -> Optional[Notification]:
        """
        Create a notification indicating OAuth setup is required.

        Args:
            agent: Agent that needs OAuth setup
            external_account: The external account binding
            connected_account: The connected account record
            notify_user_id: Optional user ID to notify (defaults to ecosystem admins)

        Returns:
            Created Notification
        """
        account_email = connected_account.account_email
        provider = connected_account.provider_type
        relationship = external_account.relationship_type

        # Build title and message
        if relationship == "identity":
            title = f"OAuth Required: {agent.name}'s Identity Account"
            message = (
                f"Agent '{agent.name}' needs OAuth authorization for its identity account "
                f"({account_email} via {provider.title()}). "
                f"Complete the OAuth flow to enable email, calendar, and drive access."
            )
        else:
            title = f"OAuth Required: Delegated Access for {agent.name}"
            message = (
                f"Agent '{agent.name}' needs OAuth authorization to access "
                f"{account_email} via {provider.title()}. "
                f"Complete the OAuth flow to enable delegated access."
            )

        # Build action URL
        action_url = f"/agents/{agent.id}/settings/oauth?account_id={external_account.id}"

        # Build action buttons
        action_buttons = [
            {
                "label": "Authorize",
                "action": "navigate",
                "url": action_url
            },
            {
                "label": "Dismiss",
                "action": "dismiss"
            }
        ]

        recipients = self._resolve_recipient_user_ids(
            notify_user_id=notify_user_id,
            connected_account=connected_account,
        )
        notification_data = {
            "agent_id": agent.id,
            "agent_name": agent.name,
            "agent_slug": agent.slug,
            "external_account_id": external_account.id,
            "connected_account_id": connected_account.id,
            "account_email": account_email,
            "provider": provider,
            "relationship_type": relationship,
            "requires_action": True,
            "action_type": "oauth_authorization",
        }

        first_notification: Optional[Notification] = None
        for user_id in recipients:
            notification = self._upsert_user_notification(
                user_id=user_id,
                notification_type=self.NOTIFICATION_TYPE_OAUTH_REQUIRED,
                title=title,
                message=message,
                data={**notification_data, "recipient_user_id": user_id},
                action_url=action_url,
                action_buttons=action_buttons,
                priority="high",
                group_key=f"agent_oauth:{agent.id}:user:{user_id}",
                dedupe_key=f"oauth_required:{agent.id}:{connected_account.id}:user:{user_id}",
            )
            if first_notification is None:
                first_notification = notification

        logger.info(
            "Created OAuth notification for agent %s -> %s (%s recipients)",
            agent.name,
            account_email,
            len(recipients),
        )

        return first_notification

    def create_oauth_expired_notification(
        self,
        agent: Agent,
        external_account: AgentExternalAccount,
        connected_account: ConnectedAccount,
        notify_user_id: Optional[int] = None
    ) -> Optional[Notification]:
        """
        Create a notification indicating OAuth tokens have expired.

        Args:
            agent: Agent whose tokens expired
            external_account: The external account binding
            connected_account: The connected account record
            notify_user_id: Optional user ID to notify

        Returns:
            Created Notification
        """
        account_email = connected_account.account_email
        provider = connected_account.provider_type

        title = f"OAuth Expired: {account_email}"
        message = (
            f"OAuth tokens for {account_email} ({provider.title()}) have expired. "
            f"Agent '{agent.name}' cannot access this account until re-authorized."
        )

        action_url = f"/agents/{agent.id}/settings/oauth?account_id={external_account.id}&reauthorize=true"

        action_buttons = [
            {
                "label": "Re-authorize",
                "action": "navigate",
                "url": action_url
            }
        ]

        recipients = self._resolve_recipient_user_ids(
            notify_user_id=notify_user_id,
            connected_account=connected_account,
        )
        notification_data = {
            "agent_id": agent.id,
            "agent_name": agent.name,
            "external_account_id": external_account.id,
            "account_email": account_email,
            "provider": provider,
            "requires_action": True,
            "action_type": "oauth_reauthorization",
        }

        first_notification: Optional[Notification] = None
        for user_id in recipients:
            notification = self._upsert_user_notification(
                user_id=user_id,
                notification_type=self.NOTIFICATION_TYPE_OAUTH_EXPIRED,
                title=title,
                message=message,
                data={**notification_data, "recipient_user_id": user_id},
                action_url=action_url,
                action_buttons=action_buttons,
                priority="high",
                group_key=f"agent_oauth:{agent.id}:user:{user_id}",
                dedupe_key=f"oauth_expired:{agent.id}:{connected_account.id}:user:{user_id}",
            )
            if first_notification is None:
                first_notification = notification

        logger.info(
            "Created OAuth expired notification for agent %s -> %s (%s recipients)",
            agent.name,
            account_email,
            len(recipients),
        )

        return first_notification

    def sync_provider_oauth_notifications(
        self,
        *,
        provider_type: str,
        provider: Any,
    ) -> List[Notification]:
        """
        Synchronize provider-level OAuth notifications for seeded/configured integrations.

        - `needs_auth` / `expired` / `error`: create human-visible action items
        - `authenticated` / `connected` / `not_required`: archive stale auth notifications
        """
        provider_id = getattr(provider, "id", None)
        if provider_id is None:
            return []

        provider_status = getattr(provider, "oauth_status", None)
        if provider_status not in {"needs_auth", "expired", "error"}:
            self.cleanup_provider_oauth_notifications(provider_type=provider_type, provider_id=int(provider_id))
            return []

        recipients = self._resolve_recipient_user_ids(
            notify_user_id=getattr(provider, "oauth_user_id", None),
            connected_account=getattr(provider, "connected_account", None),
        )
        if not recipients:
            return []

        display_name = (
            getattr(provider, "display_name", None)
            or getattr(provider, "instance_name", None)
            or getattr(provider, "provider_name", provider_type)
        )
        settings_url = self._provider_settings_url(provider_type)
        title = f"Authorization Required: {display_name}"
        if provider_status == "expired":
            message = (
                f"The {provider_type} integration '{display_name}' was previously authorized, "
                "but its OAuth credentials have expired and must be refreshed or re-authorized."
            )
        elif provider_status == "error":
            message = (
                f"The {provider_type} integration '{display_name}' hit an OAuth error and "
                "needs operator attention before LaborForge can use it again."
            )
        else:
            message = (
                f"The {provider_type} integration '{display_name}' is configured but still needs "
                f"OAuth authorization before LaborForge can use it."
            )
        action_buttons = [{"label": "Open Settings", "action": "navigate", "url": settings_url}] if settings_url else []
        dependent_agents = self._dependent_agents_for_provider(provider_type, int(provider_id))

        created: List[Notification] = []
        for user_id in recipients:
            created.append(
                self._upsert_user_notification(
                    user_id=user_id,
                    notification_type=self.NOTIFICATION_TYPE_PROVIDER_OAUTH_REQUIRED,
                    title=title,
                    message=message,
                    data={
                        "provider_type": provider_type,
                        "provider_name": getattr(provider, "provider_name", None),
                        "provider_id": int(provider_id),
                        "display_name": display_name,
                        "provider_status": provider_status,
                        "requires_action": True,
                        "action_type": "provider_oauth_authorization",
                        "recipient_user_id": user_id,
                        "dependent_agent_ids": [agent.id for agent in dependent_agents],
                    },
                    action_url=settings_url,
                    action_buttons=action_buttons,
                    priority="high",
                    group_key=f"provider_oauth:{provider_type}:{provider_id}:user:{user_id}",
                    dedupe_key=f"provider_oauth_required:{provider_type}:{provider_id}:user:{user_id}",
                )
            )

        for agent in dependent_agents:
            agent_title = f"Agent Blocked By Authorization: {agent.name}"
            agent_message = (
                f"Agent '{agent.name}' depends on {provider_type} integration '{display_name}', "
                "which still needs OAuth authorization."
            )
            for user_id in recipients:
                created.append(
                    self._upsert_user_notification(
                        user_id=user_id,
                        notification_type=self.NOTIFICATION_TYPE_PROVIDER_AGENT_BLOCKED,
                        title=agent_title,
                        message=agent_message,
                        data={
                            "provider_type": provider_type,
                            "provider_name": getattr(provider, "provider_name", None),
                            "provider_id": int(provider_id),
                            "agent_id": agent.id,
                            "agent_name": agent.name,
                            "provider_status": provider_status,
                            "requires_action": True,
                            "action_type": "provider_oauth_authorization",
                            "recipient_user_id": user_id,
                        },
                        action_url=settings_url,
                        action_buttons=action_buttons,
                        priority="high",
                        group_key=f"provider_oauth_agent:{provider_type}:{provider_id}:agent:{agent.id}:user:{user_id}",
                        dedupe_key=f"provider_oauth_agent_blocked:{provider_type}:{provider_id}:agent:{agent.id}:user:{user_id}",
                    )
                )

        logger.info(
            "Synced provider OAuth notifications for %s provider %s (%s recipients, %s dependent agents)",
            provider_type,
            provider_id,
            len(recipients),
            len(dependent_agents),
        )
        return created

    def cleanup_provider_oauth_notifications(
        self,
        *,
        provider_type: str,
        provider_id: int,
    ) -> int:
        return self._archive_notifications(
            notification_types=[
                self.NOTIFICATION_TYPE_PROVIDER_OAUTH_REQUIRED,
                self.NOTIFICATION_TYPE_PROVIDER_AGENT_BLOCKED,
            ],
            match_data={
                "provider_type": provider_type,
                "provider_id": provider_id,
            },
        )

    # ------------------------------------------------------------------
    # Verification notifications — parallel to the OAuth flow above,
    # for non-OAuth providers (IMAP / SMTP / app-password / API-key
    # setups). Mutually exclusive: if a provider is OAuth-blocked
    # (oauth_status in needs_auth/expired/error), the OAuth
    # notification fires and verification skips. If OAuth is fine
    # but verification hasn't been done, the verification notification
    # fires instead.
    # ------------------------------------------------------------------

    def sync_provider_verification_notifications(
        self,
        *,
        provider_type: str,
        provider: Any,
    ) -> List[Notification]:
        """Synchronize verification notifications for a provider.

        Reads ``provider.verification_status`` and:

          - ``"unverified"`` / ``"failed"`` → create/update notifications
            for ecosystem admins + superusers asking them to verify
            the connection.
          - ``"verified"`` (or any other terminal-OK state) → archive
            any stale verification notifications.

        Skips entirely if the provider is in an OAuth-blocked state
        (``oauth_status`` in ``needs_auth`` / ``expired`` / ``error``)
        — that case is handled by ``sync_provider_oauth_notifications``
        and we don't want double-notifications.
        """
        provider_id = getattr(provider, "id", None)
        if provider_id is None:
            return []

        # OAuth gate: if the provider is in an OAuth-blocking state,
        # the OAuth flow owns the notification surface; we silently
        # cleanup any verification rows that may have been left and
        # return.
        oauth_status = getattr(provider, "oauth_status", None)
        if oauth_status in {"needs_auth", "expired", "error"}:
            self.cleanup_provider_verification_notifications(
                provider_type=provider_type, provider_id=int(provider_id),
            )
            return []

        verification_status = getattr(provider, "verification_status", None)
        if verification_status not in {"unverified", "failed"}:
            self.cleanup_provider_verification_notifications(
                provider_type=provider_type, provider_id=int(provider_id),
            )
            return []

        recipients = self._resolve_recipient_user_ids(
            notify_user_id=getattr(provider, "oauth_user_id", None),
            connected_account=getattr(provider, "connected_account", None),
        )
        if not recipients:
            return []

        display_name = (
            getattr(provider, "display_name", None)
            or getattr(provider, "instance_name", None)
            or getattr(provider, "provider_name", provider_type)
        )
        settings_url = self._provider_settings_url(provider_type)

        if verification_status == "failed":
            title = f"Connection Failed: {display_name}"
            verification_error = getattr(provider, "verification_error", None) or "no error detail recorded"
            message = (
                f"The {provider_type} integration '{display_name}' was tested "
                f"and failed: {verification_error}. Re-check the credentials "
                f"or provider configuration and re-run verification."
            )
        else:
            title = f"Verify Connection: {display_name}"
            message = (
                f"The {provider_type} integration '{display_name}' is configured "
                "but its connection hasn't been verified yet. Click verify to "
                "run a connection test."
            )

        verify_url = self._provider_verify_url(provider_type, int(provider_id))
        action_buttons = []
        if verify_url:
            action_buttons.append({
                "label": "Verify Connection",
                "action": "post",
                "url": verify_url,
            })
        if settings_url:
            action_buttons.append({
                "label": "Open Settings",
                "action": "navigate",
                "url": settings_url,
            })

        dependent_agents = self._dependent_agents_for_provider(provider_type, int(provider_id))
        created: List[Notification] = []

        for user_id in recipients:
            created.append(
                self._upsert_user_notification(
                    user_id=user_id,
                    notification_type=self.NOTIFICATION_TYPE_PROVIDER_VERIFICATION_REQUIRED,
                    title=title,
                    message=message,
                    data={
                        "provider_type": provider_type,
                        "provider_name": getattr(provider, "provider_name", None),
                        "provider_id": int(provider_id),
                        "display_name": display_name,
                        "verification_status": verification_status,
                        "verification_error": getattr(provider, "verification_error", None),
                        "requires_action": True,
                        "action_type": "provider_verification",
                        "recipient_user_id": user_id,
                        "dependent_agent_ids": [agent.id for agent in dependent_agents],
                    },
                    action_url=verify_url or settings_url,
                    action_buttons=action_buttons,
                    # 'failed' is more urgent than 'unverified' — an
                    # actual error means an agent is currently broken.
                    priority="high" if verification_status == "failed" else "normal",
                    group_key=f"provider_verification:{provider_type}:{provider_id}:user:{user_id}",
                    dedupe_key=(
                        f"provider_verification_{verification_status}:"
                        f"{provider_type}:{provider_id}:user:{user_id}"
                    ),
                )
            )

        # Dependent-agent rollup: each agent that depends on this
        # provider gets its own notification too so the operator sees
        # which agents are blocked by the unverified connection.
        for agent in dependent_agents:
            agent_title = f"Agent Blocked: {agent.name}"
            if verification_status == "failed":
                agent_message = (
                    f"Agent '{agent.name}' depends on {provider_type} "
                    f"integration '{display_name}', which failed verification "
                    f"and is currently unusable."
                )
            else:
                agent_message = (
                    f"Agent '{agent.name}' depends on {provider_type} "
                    f"integration '{display_name}', which hasn't been "
                    f"verified yet."
                )
            for user_id in recipients:
                created.append(
                    self._upsert_user_notification(
                        user_id=user_id,
                        notification_type=self.NOTIFICATION_TYPE_PROVIDER_AGENT_VERIFICATION_BLOCKED,
                        title=agent_title,
                        message=agent_message,
                        data={
                            "provider_type": provider_type,
                            "provider_name": getattr(provider, "provider_name", None),
                            "provider_id": int(provider_id),
                            "agent_id": agent.id,
                            "agent_name": agent.name,
                            "verification_status": verification_status,
                            "requires_action": True,
                            "action_type": "provider_verification",
                            "recipient_user_id": user_id,
                        },
                        action_url=verify_url or settings_url,
                        action_buttons=action_buttons,
                        priority="high" if verification_status == "failed" else "normal",
                        group_key=(
                            f"provider_verification_agent:{provider_type}:{provider_id}"
                            f":agent:{agent.id}:user:{user_id}"
                        ),
                        dedupe_key=(
                            f"provider_verification_agent_blocked:{provider_type}:"
                            f"{provider_id}:agent:{agent.id}:user:{user_id}"
                        ),
                    )
                )

        logger.info(
            "Synced provider verification notifications for %s provider %s "
            "(%s recipients, %s dependent agents, status=%s)",
            provider_type, provider_id, len(recipients),
            len(dependent_agents), verification_status,
        )
        return created

    def cleanup_provider_verification_notifications(
        self,
        *,
        provider_type: str,
        provider_id: int,
    ) -> int:
        """Archive any verification notifications for this provider.

        Called when a verification succeeds (or when a provider
        transitions out of a verification-needed state for any other
        reason — e.g., is_active=False meaning the operator disabled
        it). Mirrors cleanup_provider_oauth_notifications.
        """
        return self._archive_notifications(
            notification_types=[
                self.NOTIFICATION_TYPE_PROVIDER_VERIFICATION_REQUIRED,
                self.NOTIFICATION_TYPE_PROVIDER_AGENT_VERIFICATION_BLOCKED,
            ],
            match_data={
                "provider_type": provider_type,
                "provider_id": provider_id,
            },
        )

    def _provider_verify_url(
        self,
        provider_type: str,
        provider_id: int,
    ) -> Optional[str]:
        """Build the verification-action URL for the given provider.

        Today only email providers have a verification endpoint. As
        other provider types (calendar, communication, project) grow
        verification surfaces, extend the tab_map.
        """
        tab_map = {
            "email": f"/api/email-providers/{provider_id}/verify",
        }
        return tab_map.get(provider_type)

    def get_pending_oauth_notifications(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> List[Notification]:
        """
        Get all pending OAuth notifications.

        Args:
            ecosystem_id: Filter by ecosystem
            agent_id: Filter by agent

        Returns:
            List of unread OAuth notifications
        """
        query = self.db.query(Notification).filter(
            Notification.type.in_([
                self.NOTIFICATION_TYPE_OAUTH_REQUIRED,
                self.NOTIFICATION_TYPE_OAUTH_EXPIRED,
                self.NOTIFICATION_TYPE_OAUTH_ERROR,
                self.NOTIFICATION_TYPE_PROVIDER_OAUTH_REQUIRED,
                self.NOTIFICATION_TYPE_PROVIDER_AGENT_BLOCKED,
            ]),
            Notification.is_read == False,
            Notification.is_archived == False
        )

        if ecosystem_id:
            query = query.filter(Notification.ecosystem_id == ecosystem_id)

        if agent_id:
            query = query.filter(Notification.data['agent_id'].astext == str(agent_id))

        return query.order_by(Notification.created_at.desc()).all()

    def get_agents_needing_oauth_setup(
        self,
        ecosystem_id: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """
        Get list of agents with external accounts needing OAuth setup.

        Returns list of dicts with agent info and accounts needing setup.
        """
        query = self.db.query(AgentExternalAccount).filter(
            AgentExternalAccount.enabled == True
        )

        if ecosystem_id:
            query = query.join(Agent).filter(Agent.ecosystem_id == ecosystem_id)

        bindings = query.all()
        agents_needing_oauth = {}

        for binding in bindings:
            connected = binding.connected_account
            if not connected:
                continue

            # Check if OAuth is set up (has token expiry indicates tokens exist)
            if connected.token_expires_at is None:
                agent = binding.agent
                if agent.id not in agents_needing_oauth:
                    agents_needing_oauth[agent.id] = {
                        "agent_id": agent.id,
                        "agent_name": agent.name,
                        "agent_slug": agent.slug,
                        "ecosystem_id": agent.ecosystem_id,
                        "accounts_needing_setup": []
                    }

                agents_needing_oauth[agent.id]["accounts_needing_setup"].append({
                    "external_account_id": binding.id,
                    "account_email": connected.account_email,
                    "provider": connected.provider_type,
                    "relationship_type": binding.relationship_type,
                    "alias": binding.account_alias,
                    "authorize_url": f"/api/agents/{agent.id}/oauth/{connected.provider_type}/authorize?account_email={connected.account_email}"
                })

        return list(agents_needing_oauth.values())

    def dismiss_oauth_notification(
        self,
        notification_id: int,
        user_id: Optional[int] = None
    ) -> bool:
        """
        Mark an OAuth notification as read/dismissed.

        Args:
            notification_id: Notification ID
            user_id: User dismissing (for audit)

        Returns:
            True if dismissed, False if not found
        """
        notification = self.db.query(Notification).filter(
            Notification.id == notification_id
        ).first()

        if not notification:
            return False

        notification.is_read = True
        notification.read_at = datetime.now(timezone.utc)
        self.db.commit()

        return True

    def cleanup_completed_oauth_notifications(
        self,
        agent_id: int,
        account_email: str
    ) -> int:
        """
        Archive notifications for an account that has completed OAuth.

        Called after successful OAuth authorization to clean up pending notifications.

        Args:
            agent_id: Agent ID
            account_email: Account email that was authorized

        Returns:
            Number of notifications archived
        """
        notifications = self.db.query(Notification).filter(
            Notification.type.in_([
                self.NOTIFICATION_TYPE_OAUTH_REQUIRED,
                self.NOTIFICATION_TYPE_OAUTH_EXPIRED
            ]),
            Notification.data['agent_id'].astext == str(agent_id),
            Notification.data['account_email'].astext == account_email,
            Notification.is_archived == False
        ).all()

        count = 0
        for notification in notifications:
            notification.is_read = True
            notification.read_at = datetime.now(timezone.utc)
            notification.is_archived = True
            notification.archived_at = datetime.now(timezone.utc)
            count += 1

        if count > 0:
            self.db.commit()
            logger.info(
                f"Archived {count} OAuth notifications for agent {agent_id}, account {account_email}"
            )

        return count
