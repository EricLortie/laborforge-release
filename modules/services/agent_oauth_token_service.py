"""
Agent OAuth Token Service

Provides token resolution for agents with multiple OAuth-connected accounts.

When an agent needs to access an external service (Gmail, Calendar, etc.),
this service determines which account's token to use based on:
1. Account alias specified in the request
2. Primary account for the agent
3. Agent's identity account (if accessing its own email)
4. Delegated account (if accessing human's email)

Token Storage Keys:
- Agent accounts: oauth:agent:{agent_id}:account:{account_email}:access_token
- MCP instance accounts: oauth:mcp:{instance_id}:account:{account_email}:access_token
"""

import logging
from typing import Optional, Dict, Any, List
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from modules.models import (
    Agent,
    AgentExternalAccount,
    ConnectedAccount,
    MCPServerInstance,
    MCPServerOAuthConnection,
)
from modules.providers.secrets import SecretsProviderFactory
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


class AgentOAuthTokenService:
    """
    Service for resolving and retrieving OAuth tokens for agents.

    Handles the complexity of multi-account OAuth where an agent may have:
    - Its own identity account (e.g., buddy@laborforge.io)
    - Delegated access to human accounts (e.g., eric@gmail.com)
    - Multiple accounts per service (work vs personal)
    """

    # Token key patterns (must match MCPOAuthService)
    AGENT_ACCESS_TOKEN_KEY = "oauth:agent:{agent_id}:account:{account_identifier}:access_token"
    AGENT_REFRESH_TOKEN_KEY = "oauth:agent:{agent_id}:account:{account_identifier}:refresh_token"
    AGENT_TOKEN_METADATA_KEY = "oauth:agent:{agent_id}:account:{account_identifier}:token_metadata"

    def __init__(self, db: Session, ecosystem_id: Optional[int] = None):
        self.db = db
        self.ecosystem_id = ecosystem_id or ADMIN_ECOSYSTEM_ID

    def get_access_token_for_agent(
        self,
        agent_id: int,
        provider: str,
        account_alias: Optional[str] = None,
        account_email: Optional[str] = None,
        relationship_type: Optional[str] = None
    ) -> Optional[str]:
        """
        Get an OAuth access token for an agent's external account.

        Resolution order:
        1. If account_email specified, use that exact account
        2. If account_alias specified, find account by alias
        3. If relationship_type specified, find matching account
        4. Fall back to primary account for the provider

        Args:
            agent_id: Agent ID
            provider: OAuth provider (e.g., "google")
            account_alias: Optional account alias (e.g., "eric-personal")
            account_email: Optional specific email address
            relationship_type: Optional "identity" or "delegated"

        Returns:
            Access token string or None if not found/expired
        """
        # Get the agent
        agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
        if not agent:
            logger.warning(f"Agent {agent_id} not found")
            return None

        # Resolve the account
        binding = self._resolve_account(
            agent=agent,
            provider=provider,
            account_alias=account_alias,
            account_email=account_email,
            relationship_type=relationship_type
        )

        if not binding:
            logger.warning(
                f"No matching account found for agent {agent_id}, provider {provider}"
            )
            return None

        connected = binding.connected_account
        if not connected:
            return None

        # Get the token
        return self._get_token(agent.id, connected.account_email, agent.ecosystem_id)

    def _resolve_account(
        self,
        agent: Agent,
        provider: str,
        account_alias: Optional[str] = None,
        account_email: Optional[str] = None,
        relationship_type: Optional[str] = None
    ) -> Optional[AgentExternalAccount]:
        """
        Resolve which account to use based on provided criteria.
        """
        query = self.db.query(AgentExternalAccount).join(ConnectedAccount).filter(
            AgentExternalAccount.agent_id == agent.id,
            AgentExternalAccount.enabled == True,
            ConnectedAccount.provider_type == provider
        )

        # Filter by specific criteria
        if account_email:
            query = query.filter(ConnectedAccount.account_email == account_email)
        elif account_alias:
            query = query.filter(AgentExternalAccount.account_alias == account_alias)
        elif relationship_type:
            query = query.filter(AgentExternalAccount.relationship_type == relationship_type)

        # Try to find a match
        binding = query.first()

        # If no specific match, fall back to primary
        if not binding:
            binding = self.db.query(AgentExternalAccount).join(ConnectedAccount).filter(
                AgentExternalAccount.agent_id == agent.id,
                AgentExternalAccount.enabled == True,
                AgentExternalAccount.is_primary == True,
                ConnectedAccount.provider_type == provider
            ).first()

        # Last resort: any account for this provider
        if not binding:
            binding = self.db.query(AgentExternalAccount).join(ConnectedAccount).filter(
                AgentExternalAccount.agent_id == agent.id,
                AgentExternalAccount.enabled == True,
                ConnectedAccount.provider_type == provider
            ).first()

        return binding

    def _get_token(
        self,
        agent_id: int,
        account_email: str,
        ecosystem_id: int
    ) -> Optional[str]:
        """
        Get the access token from secrets storage.
        """
        secrets_provider = SecretsProviderFactory.get_provider(ecosystem_id, self.db)

        access_key = self.AGENT_ACCESS_TOKEN_KEY.format(
            agent_id=agent_id,
            account_identifier=account_email
        )

        token = secrets_provider.get_secret(access_key)

        if token:
            # Check if token is expired
            metadata_key = self.AGENT_TOKEN_METADATA_KEY.format(
                agent_id=agent_id,
                account_identifier=account_email
            )
            # Note: metadata retrieval would need to be implemented in secrets provider
            # For now, return the token and rely on external refresh logic

            # SEC-021: Audit OAuth token retrieval for agents
            try:
                from modules.security.audit_service import SecurityAudit, SecurityEventType
                import hashlib

                # Create token hash for tracking (don't log actual token)
                token_hash = hashlib.sha256(token.encode()).hexdigest()[:16]

                SecurityAudit.log_sync(
                    event_type=SecurityEventType.OAUTH_TOKEN_RETRIEVED,
                    db=self.db,
                    ecosystem_id=ecosystem_id,
                    resource_type="agent_oauth_account",
                    resource_id=agent_id,
                    details={
                        "agent_id": agent_id,
                        "account_email": account_email,
                        "token_hash": token_hash,
                    }
                )
            except Exception as audit_error:
                logger.debug(f"Failed to log OAuth token retrieval audit: {audit_error}")

            return token

        return None

    def list_available_accounts(
        self,
        agent_id: int,
        provider: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        List all available OAuth accounts for an agent.

        Args:
            agent_id: Agent ID
            provider: Optional provider filter

        Returns:
            List of account info dicts with token status
        """
        query = self.db.query(AgentExternalAccount).join(ConnectedAccount).filter(
            AgentExternalAccount.agent_id == agent_id,
            AgentExternalAccount.enabled == True
        )

        if provider:
            query = query.filter(ConnectedAccount.provider_type == provider)

        bindings = query.all()
        accounts = []

        for binding in bindings:
            connected = binding.connected_account
            if not connected:
                continue

            # Check token availability
            has_token = self._get_token(
                agent_id,
                connected.account_email,
                connected.ecosystem_id
            ) is not None

            accounts.append({
                "external_account_id": binding.id,
                "account_email": connected.account_email,
                "provider": connected.provider_type,
                "relationship_type": binding.relationship_type,
                "alias": binding.account_alias,
                "is_primary": binding.is_primary,
                "has_valid_token": has_token,
                "permissions": binding.permissions
            })

        return accounts

    def get_identity_account(self, agent_id: int, provider: str) -> Optional[Dict[str, Any]]:
        """
        Get the agent's identity account for a provider.

        Returns the account where relationship_type='identity'.
        """
        binding = self.db.query(AgentExternalAccount).join(ConnectedAccount).filter(
            AgentExternalAccount.agent_id == agent_id,
            AgentExternalAccount.relationship_type == "identity",
            AgentExternalAccount.enabled == True,
            ConnectedAccount.provider_type == provider
        ).first()

        if not binding:
            return None

        connected = binding.connected_account
        has_token = self._get_token(
            agent_id,
            connected.account_email,
            connected.ecosystem_id
        ) is not None

        return {
            "external_account_id": binding.id,
            "account_email": connected.account_email,
            "provider": connected.provider_type,
            "has_valid_token": has_token
        }

    def get_delegated_accounts(self, agent_id: int, provider: str) -> List[Dict[str, Any]]:
        """
        Get all delegated accounts for an agent and provider.

        Returns accounts where relationship_type='delegated'.
        """
        bindings = self.db.query(AgentExternalAccount).join(ConnectedAccount).filter(
            AgentExternalAccount.agent_id == agent_id,
            AgentExternalAccount.relationship_type == "delegated",
            AgentExternalAccount.enabled == True,
            ConnectedAccount.provider_type == provider
        ).all()

        accounts = []
        for binding in bindings:
            connected = binding.connected_account
            if not connected:
                continue

            has_token = self._get_token(
                agent_id,
                connected.account_email,
                connected.ecosystem_id
            ) is not None

            accounts.append({
                "external_account_id": binding.id,
                "account_email": connected.account_email,
                "alias": binding.account_alias,
                "permissions": binding.permissions,
                "has_valid_token": has_token
            })

        return accounts


def get_agent_oauth_token(
    db: Session,
    agent_id: int,
    provider: str,
    account_alias: Optional[str] = None,
    account_email: Optional[str] = None
) -> Optional[str]:
    """
    Convenience function to get an OAuth token for an agent.

    This is the primary entry point for MCP tool execution to get tokens.

    Args:
        db: Database session
        agent_id: Agent making the request
        provider: OAuth provider (e.g., "google")
        account_alias: Optional alias for specific account
        account_email: Optional specific email address

    Returns:
        Access token or None
    """
    service = AgentOAuthTokenService(db)
    return service.get_access_token_for_agent(
        agent_id=agent_id,
        provider=provider,
        account_alias=account_alias,
        account_email=account_email
    )
