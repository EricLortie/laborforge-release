"""
MCP OAuth Service

Handles OAuth2 authorization flows for MCP servers that require OAuth authentication.

Flow:
1. User initiates connection via /api/mcp/oauth/{provider}/authorize
2. System generates state + PKCE, stores in MCPOAuthState, redirects to provider
3. Provider redirects back to /api/mcp/oauth/callback with code
4. System exchanges code for tokens, stores encrypted in EcosystemSecret
5. MCP instance marked as 'authenticated'

Token storage patterns:
Legacy (single account per MCP instance):
- oauth:mcp:{instance_id}:access_token
- oauth:mcp:{instance_id}:refresh_token
- oauth:mcp:{instance_id}:token_metadata

Multi-account (per account identifier):
- oauth:mcp:{instance_id}:account:{account_identifier}:access_token
- oauth:mcp:{instance_id}:account:{account_identifier}:refresh_token
- oauth:mcp:{instance_id}:account:{account_identifier}:token_metadata

Agent-specific (for agent identity accounts):
- oauth:agent:{agent_id}:account:{account_identifier}:access_token
- oauth:agent:{agent_id}:account:{account_identifier}:refresh_token
- oauth:agent:{agent_id}:account:{account_identifier}:token_metadata
"""

import logging
import secrets
import hashlib
import base64
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, Optional, Tuple
from urllib.parse import urlencode
import httpx
from sqlalchemy.orm import Session
from sqlalchemy import and_

from modules.models import (
    MCPOAuthProvider,
    MCPOAuthState,
    MCPServerDefinition,
    MCPServerInstance,
    MCPServerOAuthConnection,
    ConnectedAccount,
    Agent,
    AgentExternalAccount,
    User,
)
from modules.providers.secrets import SecretsProviderFactory
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.services.oauth_analytics_service import OAuthAnalyticsService
from modules.services.agent_oauth_notification_service import AgentOAuthNotificationService
from modules.security.oauth_scope_policy import OAuthScopePolicy, ScopeFilterResult

logger = logging.getLogger(__name__)


class MCPOAuthService:
    """
    Service for handling MCP OAuth flows.

    Manages:
    - Authorization URL generation with PKCE
    - Token exchange (code -> tokens)
    - Token refresh
    - Token revocation
    - OAuth status management
    """

    # Token storage key patterns (legacy - single account per instance)
    ACCESS_TOKEN_KEY = "oauth:mcp:{instance_id}:access_token"
    REFRESH_TOKEN_KEY = "oauth:mcp:{instance_id}:refresh_token"
    TOKEN_METADATA_KEY = "oauth:mcp:{instance_id}:token_metadata"

    # Multi-account token storage patterns (per account identifier)
    ACCOUNT_ACCESS_TOKEN_KEY = "oauth:mcp:{instance_id}:account:{account_identifier}:access_token"
    ACCOUNT_REFRESH_TOKEN_KEY = "oauth:mcp:{instance_id}:account:{account_identifier}:refresh_token"
    ACCOUNT_TOKEN_METADATA_KEY = "oauth:mcp:{instance_id}:account:{account_identifier}:token_metadata"

    # Agent-specific token storage patterns (for agent identity accounts)
    AGENT_ACCESS_TOKEN_KEY = "oauth:agent:{agent_id}:account:{account_identifier}:access_token"
    AGENT_REFRESH_TOKEN_KEY = "oauth:agent:{agent_id}:account:{account_identifier}:refresh_token"
    AGENT_TOKEN_METADATA_KEY = "oauth:agent:{agent_id}:account:{account_identifier}:token_metadata"

    def __init__(self, db: Session):
        self.db = db
        self._analytics = OAuthAnalyticsService(db)

    def _sync_instance_notifications(self, instance: Optional[MCPServerInstance]) -> None:
        if not instance:
            return
        ecosystem_id = instance.ecosystem_id or ADMIN_ECOSYSTEM_ID
        AgentOAuthNotificationService(self.db, ecosystem_id).sync_provider_oauth_notifications(
            provider_type="mcp",
            provider=instance,
        )

    # =========================================================================
    # Provider Management
    # =========================================================================

    def get_provider(self, provider_name: str) -> Optional[MCPOAuthProvider]:
        """Get OAuth provider by name."""
        return self.db.query(MCPOAuthProvider).filter(
            MCPOAuthProvider.name == provider_name,
            MCPOAuthProvider.is_active == True
        ).first()

    def get_provider_by_id(self, provider_id: int) -> Optional[MCPOAuthProvider]:
        """Get OAuth provider by ID."""
        return self.db.query(MCPOAuthProvider).filter(
            MCPOAuthProvider.id == provider_id
        ).first()

    def list_providers(self, active_only: bool = True) -> list:
        """List all OAuth providers."""
        query = self.db.query(MCPOAuthProvider)
        if active_only:
            query = query.filter(MCPOAuthProvider.is_active == True)
        return query.all()

    def get_client_credentials(self, provider: MCPOAuthProvider) -> Tuple[str, str]:
        """
        Get client credentials from secrets provider.

        Returns:
            Tuple of (client_id, client_secret)
        """
        # OAuth provider credentials are stored in admin ecosystem
        secrets_provider = SecretsProviderFactory.get_provider(ADMIN_ECOSYSTEM_ID, self.db)

        client_id = secrets_provider.get_secret(provider.client_id_secret_key)
        client_secret = secrets_provider.get_secret(provider.client_secret_secret_key)

        if not client_id or not client_secret:
            raise ValueError(f"OAuth credentials not configured for provider {provider.name}")

        return client_id, client_secret

    # =========================================================================
    # Authorization Flow
    # =========================================================================

    def generate_authorization_url(
        self,
        provider: MCPOAuthProvider,
        ecosystem_id: int,
        user_id: int,
        redirect_uri: str,
        mcp_instance_id: Optional[int] = None,
        scopes: Optional[list] = None,
        final_redirect: Optional[str] = None,
        extra_state: Optional[Dict[str, Any]] = None
    ) -> Tuple[str, str]:
        """
        Generate OAuth authorization URL with PKCE.

        Args:
            provider: OAuth provider configuration
            ecosystem_id: Ecosystem requesting authorization
            user_id: User initiating the flow
            redirect_uri: Our callback URL
            mcp_instance_id: Optional MCP server instance to associate
            scopes: Scopes to request (defaults to provider's default_scopes)
            final_redirect: URL to redirect user after successful auth
            extra_state: Additional state for agent-specific OAuth flows
                         Schema: {"agent_id": int, "account_email": str, "external_account_id": int}

        Returns:
            Tuple of (authorization_url, state)
        """
        # Generate CSRF state token
        state = secrets.token_urlsafe(32)

        # Generate PKCE code verifier and challenge
        # SEC-020: OAuth 2.1 compliance - enforce S256 PKCE, reject plain method
        code_verifier = None
        code_challenge = None

        if provider.supports_pkce:
            code_verifier = secrets.token_urlsafe(43)  # 43 chars = 32 bytes base64

            # Always use S256 regardless of provider config (OAuth 2.1 requirement)
            if provider.pkce_method == 'plain':
                logger.warning(
                    f"Provider {provider.name} configured for plain PKCE - "
                    f"upgrading to S256 for OAuth 2.1 compliance"
                )

            # SHA256 hash of verifier, base64url encoded (S256 method)
            digest = hashlib.sha256(code_verifier.encode()).digest()
            code_challenge = base64.urlsafe_b64encode(digest).rstrip(b'=').decode()

        # Get client credentials
        client_id, _ = self.get_client_credentials(provider)

        # Determine scopes
        initial_scopes = scopes or provider.default_scopes or []

        # Filter scopes through ecosystem policy (SEC-021: Scope Restrictions)
        scope_policy = OAuthScopePolicy(self.db)
        filter_result = scope_policy.filter_scopes(
            ecosystem_id=ecosystem_id,
            provider=provider.name,
            requested_scopes=initial_scopes
        )

        request_scopes = filter_result.allowed_scopes

        if filter_result.restricted:
            logger.info(
                f"OAuth scopes filtered for {provider.name} in ecosystem {ecosystem_id}: "
                f"allowed={filter_result.allowed_scopes}, denied={filter_result.denied_scopes}"
            )

        # Store state for callback validation
        oauth_state = MCPOAuthState(
            state=state,
            code_verifier=code_verifier,
            provider_id=provider.id,
            ecosystem_id=ecosystem_id,
            mcp_instance_id=mcp_instance_id,
            user_id=user_id,
            redirect_uri=redirect_uri,
            final_redirect=final_redirect,
            scopes=request_scopes,
            extra_state=extra_state or {},
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=10)
        )
        self.db.add(oauth_state)
        self.db.commit()

        # Build authorization URL
        params = {
            'client_id': client_id,
            'redirect_uri': redirect_uri,
            'response_type': 'code',
            'state': state,
        }

        if request_scopes:
            params['scope'] = provider.scope_separator.join(request_scopes)

        if provider.supports_pkce and code_challenge:
            params['code_challenge'] = code_challenge
            # SEC-020: Always use S256 method (OAuth 2.1 compliance)
            params['code_challenge_method'] = 'S256'

        # Add any extra auth params
        if provider.extra_auth_params:
            params.update(provider.extra_auth_params)

        # Validate provider has authorization URL configured
        if not provider.authorization_url:
            raise ValueError(f"OAuth provider '{provider.name}' missing authorization_url configuration")

        auth_url = f"{provider.authorization_url}?{urlencode(params)}"

        logger.info(
            f"Generated OAuth authorization URL for provider {provider.name}, "
            f"ecosystem {ecosystem_id}, user {user_id}"
        )

        # Track auth initiated event
        try:
            self._analytics.track_auth_initiated(
                mcp_instance_id=mcp_instance_id,
                ecosystem_id=ecosystem_id,
                provider_id=provider.id,
                user_id=user_id,
                scopes=request_scopes
            )
        except Exception as e:
            logger.warning(f"Failed to track auth_initiated event: {e}")

        return auth_url, state

    def validate_state(self, state: str) -> Optional[MCPOAuthState]:
        """
        Validate OAuth state token and return state record.

        Args:
            state: State token from callback

        Returns:
            MCPOAuthState if valid and not expired, None otherwise
        """
        oauth_state = self.db.query(MCPOAuthState).filter(
            MCPOAuthState.state == state
        ).first()

        if not oauth_state:
            logger.warning(f"OAuth state not found: {state[:16]}...")
            return None

        if oauth_state.expires_at < datetime.now(timezone.utc):
            logger.warning(f"OAuth state expired: {state[:16]}...")
            # Clean up expired state
            self.db.delete(oauth_state)
            self.db.commit()
            return None

        return oauth_state

    async def exchange_code_for_tokens(
        self,
        code: str,
        state: str
    ) -> Dict[str, Any]:
        """
        Exchange authorization code for tokens.

        Args:
            code: Authorization code from provider
            state: State token for validation

        Returns:
            Dict with token info and success status
        """
        # Validate state
        oauth_state = self.validate_state(state)
        if not oauth_state:
            return {
                'success': False,
                'error': 'invalid_state',
                'error_description': 'Invalid or expired state token'
            }

        provider = self.get_provider_by_id(oauth_state.provider_id)
        if not provider:
            return {
                'success': False,
                'error': 'provider_not_found',
                'error_description': 'OAuth provider not found'
            }

        try:
            # Get client credentials
            client_id, client_secret = self.get_client_credentials(provider)

            # Build token request
            token_data = {
                'client_id': client_id,
                'client_secret': client_secret,
                'code': code,
                'redirect_uri': oauth_state.redirect_uri,
                'grant_type': 'authorization_code',
            }

            # Add PKCE verifier if used
            if oauth_state.code_verifier:
                token_data['code_verifier'] = oauth_state.code_verifier

            # Add extra token params
            if provider.extra_token_params:
                token_data.update(provider.extra_token_params)

            # Validate provider has token URL configured
            if not provider.token_url:
                return {
                    'success': False,
                    'error': 'provider_misconfigured',
                    'error_description': f"OAuth provider '{provider.name}' missing token_url configuration"
                }

            # Exchange code for tokens
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    provider.token_url,
                    data=token_data,
                    headers={'Accept': 'application/json'}
                )

            if response.status_code != 200:
                error_data = response.json() if response.headers.get('content-type', '').startswith('application/json') else {}
                logger.error(f"Token exchange failed: {response.status_code} - {response.text}")
                return {
                    'success': False,
                    'error': error_data.get('error', 'token_exchange_failed'),
                    'error_description': error_data.get('error_description', response.text)
                }

            token_response = response.json()

            # Store tokens
            await self._store_tokens(
                oauth_state=oauth_state,
                access_token=token_response.get('access_token'),
                refresh_token=token_response.get('refresh_token'),
                expires_in=token_response.get('expires_in', provider.access_token_expires_in),
                scopes=oauth_state.scopes,
                token_type=token_response.get('token_type', 'Bearer')
            )

            # Update MCP instance if associated
            if oauth_state.mcp_instance_id:
                instance = self.db.query(MCPServerInstance).filter(
                    MCPServerInstance.id == oauth_state.mcp_instance_id
                ).first()
                if instance:
                    instance.oauth_status = 'authenticated'
                    instance.oauth_user_id = oauth_state.user_id
                    instance.oauth_connected_at = datetime.now(timezone.utc)
                    instance.last_token_refresh = datetime.now(timezone.utc)
                    instance.oauth_error = None
                    self._sync_instance_notifications(instance)

            # Handle agent-specific OAuth flows
            extra = oauth_state.extra_state or {}
            agent_id = extra.get('agent_id')
            account_email = extra.get('account_email')
            external_account_id = extra.get('external_account_id')

            if agent_id and account_email:
                # Store tokens with agent-specific keys
                await self._store_agent_account_tokens(
                    agent_id=agent_id,
                    account_email=account_email,
                    ecosystem_id=oauth_state.ecosystem_id,
                    access_token=token_response.get('access_token'),
                    refresh_token=token_response.get('refresh_token'),
                    expires_in=token_response.get('expires_in', provider.access_token_expires_in),
                    scopes=oauth_state.scopes,
                    token_type=token_response.get('token_type', 'Bearer'),
                    user_id=oauth_state.user_id
                )

                # Update ConnectedAccount status
                connected = self.db.query(ConnectedAccount).filter(
                    ConnectedAccount.ecosystem_id == oauth_state.ecosystem_id,
                    ConnectedAccount.account_email == account_email
                ).first()

                if connected:
                    expires_in_sec = token_response.get('expires_in', provider.access_token_expires_in)
                    connected.token_expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in_sec)
                    connected.last_refresh_at = datetime.now(timezone.utc)
                    connected.token_refresh_error = None
                    connected.is_active = True
                AgentOAuthNotificationService(
                    self.db,
                    oauth_state.ecosystem_id,
                ).cleanup_completed_oauth_notifications(
                    agent_id=int(agent_id),
                    account_email=account_email,
                )

            # Clean up state record
            self.db.delete(oauth_state)
            self.db.commit()

            logger.info(
                f"OAuth tokens exchanged successfully for provider {provider.name}, "
                f"ecosystem {oauth_state.ecosystem_id}"
            )

            # Track auth completed event
            try:
                expires_in = token_response.get('expires_in', provider.access_token_expires_in)
                self._analytics.track_auth_completed(
                    mcp_instance_id=oauth_state.mcp_instance_id,
                    ecosystem_id=oauth_state.ecosystem_id,
                    provider_id=provider.id,
                    user_id=oauth_state.user_id,
                    scopes_granted=oauth_state.scopes,
                    token_expires_at=datetime.now(timezone.utc) + timedelta(seconds=expires_in),
                    has_refresh_token=bool(token_response.get('refresh_token'))
                )
            except Exception as e:
                logger.warning(f"Failed to track auth_completed event: {e}")

            return {
                'success': True,
                'ecosystem_id': oauth_state.ecosystem_id,
                'mcp_instance_id': oauth_state.mcp_instance_id,
                'final_redirect': oauth_state.final_redirect,
                'scopes': oauth_state.scopes
            }

        except Exception as e:
            logger.error(f"Token exchange error: {e}", exc_info=True)
            # Track auth failed event
            try:
                self._analytics.track_auth_failed(
                    mcp_instance_id=oauth_state.mcp_instance_id if oauth_state else None,
                    ecosystem_id=oauth_state.ecosystem_id if oauth_state else 1,
                    provider_id=provider.id if provider else None,
                    user_id=oauth_state.user_id if oauth_state else None,
                    error_code='token_exchange_error',
                    error_message=str(e)
                )
            except Exception as track_error:
                logger.warning(f"Failed to track auth_failed event: {track_error}")
            return {
                'success': False,
                'error': 'token_exchange_error',
                'error_description': str(e)
            }

    async def _store_tokens(
        self,
        oauth_state: MCPOAuthState,
        access_token: str,
        refresh_token: Optional[str],
        expires_in: int,
        scopes: list,
        token_type: str
    ):
        """Store OAuth tokens in secrets provider."""
        if not oauth_state.mcp_instance_id:
            logger.warning("No MCP instance ID - tokens not stored")
            return

        instance_id = oauth_state.mcp_instance_id
        ecosystem_id = oauth_state.ecosystem_id

        secrets_provider = SecretsProviderFactory.get_provider(ecosystem_id, self.db)

        # Store access token
        access_key = self.ACCESS_TOKEN_KEY.format(instance_id=instance_id)
        secrets_provider.set_secret(
            access_key,
            access_token,
            metadata={
                'token_type': token_type,
                'expires_at': (datetime.now(timezone.utc) + timedelta(seconds=expires_in)).isoformat()
            }
        )

        # Store refresh token if provided
        if refresh_token:
            refresh_key = self.REFRESH_TOKEN_KEY.format(instance_id=instance_id)
            secrets_provider.set_secret(refresh_key, refresh_token)

        # Store metadata
        metadata_key = self.TOKEN_METADATA_KEY.format(instance_id=instance_id)
        secrets_provider.set_secret(
            metadata_key,
            '',  # No actual secret value
            metadata={
                'token_type': token_type,
                'scopes': scopes,
                'expires_at': (datetime.now(timezone.utc) + timedelta(seconds=expires_in)).isoformat(),
                'has_refresh_token': bool(refresh_token),
                'connected_at': datetime.now(timezone.utc).isoformat(),
                'connected_by_user_id': oauth_state.user_id
            }
        )

        logger.info(f"Stored OAuth tokens for MCP instance {instance_id}")

    # =========================================================================
    # Token Refresh
    # =========================================================================

    async def refresh_tokens(self, mcp_instance: MCPServerInstance) -> Dict[str, Any]:
        """
        Refresh OAuth tokens for an MCP instance.

        Args:
            mcp_instance: MCP server instance with OAuth

        Returns:
            Dict with refresh status
        """
        if not mcp_instance.definition or mcp_instance.definition.auth_type != 'oauth':
            return {
                'success': False,
                'error': 'not_oauth',
                'error_description': 'MCP instance does not use OAuth'
            }

        provider = mcp_instance.definition.oauth_provider
        if not provider:
            return {
                'success': False,
                'error': 'no_provider',
                'error_description': 'OAuth provider not configured'
            }

        if not provider.refresh_token_supported:
            return {
                'success': False,
                'error': 'refresh_not_supported',
                'error_description': 'Provider does not support token refresh'
            }

        ecosystem_id = mcp_instance.ecosystem_id or 1
        secrets_provider = SecretsProviderFactory.get_provider(ecosystem_id, self.db)

        # Get refresh token
        refresh_key = self.REFRESH_TOKEN_KEY.format(instance_id=mcp_instance.id)
        refresh_token = secrets_provider.get_secret(refresh_key)

        if not refresh_token:
            mcp_instance.oauth_status = 'needs_auth'
            self.db.commit()
            self._sync_instance_notifications(mcp_instance)
            return {
                'success': False,
                'error': 'no_refresh_token',
                'error_description': 'No refresh token available - reauthorization required'
            }

        try:
            client_id, client_secret = self.get_client_credentials(provider)

            token_data = {
                'client_id': client_id,
                'client_secret': client_secret,
                'refresh_token': refresh_token,
                'grant_type': 'refresh_token',
            }

            # Validate provider has token URL configured
            if not provider.token_url:
                return {
                    'success': False,
                    'error': 'provider_misconfigured',
                    'error_description': f"OAuth provider '{provider.name}' missing token_url configuration"
                }

            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    provider.token_url,
                    data=token_data,
                    headers={'Accept': 'application/json'}
                )

            if response.status_code != 200:
                error_data = response.json() if response.headers.get('content-type', '').startswith('application/json') else {}

                # Mark as needing reauth
                mcp_instance.oauth_status = 'expired'
                mcp_instance.oauth_error = error_data.get('error_description', response.text)
                self.db.commit()
                self._sync_instance_notifications(mcp_instance)

                # Track refresh failure
                try:
                    self._analytics.track_token_refresh_failed(
                        mcp_instance_id=mcp_instance.id,
                        ecosystem_id=ecosystem_id,
                        provider_id=provider.id,
                        error_code=error_data.get('error', 'refresh_failed'),
                        error_message=error_data.get('error_description', response.text)
                    )
                except Exception as track_error:
                    logger.warning(f"Failed to track token_refresh_failed event: {track_error}")

                return {
                    'success': False,
                    'error': error_data.get('error', 'refresh_failed'),
                    'error_description': error_data.get('error_description', response.text)
                }

            token_response = response.json()

            # Store new tokens
            access_key = self.ACCESS_TOKEN_KEY.format(instance_id=mcp_instance.id)
            expires_in = token_response.get('expires_in', provider.access_token_expires_in)

            secrets_provider.set_secret(
                access_key,
                token_response['access_token'],
                metadata={
                    'token_type': token_response.get('token_type', 'Bearer'),
                    'expires_at': (datetime.now(timezone.utc) + timedelta(seconds=expires_in)).isoformat()
                }
            )

            # Update refresh token if new one provided
            new_refresh = token_response.get('refresh_token')
            if new_refresh:
                secrets_provider.set_secret(refresh_key, new_refresh)

            # Update instance status
            mcp_instance.oauth_status = 'authenticated'
            mcp_instance.last_token_refresh = datetime.now(timezone.utc)
            mcp_instance.oauth_error = None
            self.db.commit()
            self._sync_instance_notifications(mcp_instance)

            logger.info(f"Refreshed OAuth tokens for MCP instance {mcp_instance.id}")

            # Track refresh success
            try:
                self._analytics.track_token_refresh_success(
                    mcp_instance_id=mcp_instance.id,
                    ecosystem_id=ecosystem_id,
                    provider_id=provider.id,
                    token_expires_at=datetime.now(timezone.utc) + timedelta(seconds=expires_in),
                    has_new_refresh_token=bool(new_refresh)
                )
            except Exception as track_error:
                logger.warning(f"Failed to track token_refresh_success event: {track_error}")

            return {'success': True}

        except Exception as e:
            logger.error(f"Token refresh error: {e}", exc_info=True)
            mcp_instance.oauth_status = 'error'
            mcp_instance.oauth_error = str(e)
            self.db.commit()
            self._sync_instance_notifications(mcp_instance)
            # Track refresh error
            try:
                self._analytics.track_token_refresh_failed(
                    mcp_instance_id=mcp_instance.id,
                    ecosystem_id=mcp_instance.ecosystem_id or 1,
                    provider_id=provider.id if provider else None,
                    error_code='refresh_error',
                    error_message=str(e)
                )
            except Exception as track_error:
                logger.warning(f"Failed to track token_refresh_failed event: {track_error}")
            return {
                'success': False,
                'error': 'refresh_error',
                'error_description': str(e)
            }

    # =========================================================================
    # Token Access
    # =========================================================================

    def get_access_token(self, mcp_instance: MCPServerInstance) -> Optional[str]:
        """
        Get access token for an MCP instance.

        Returns None if not available or expired.
        """
        if not mcp_instance.ecosystem_id:
            ecosystem_id = ADMIN_ECOSYSTEM_ID
        else:
            ecosystem_id = mcp_instance.ecosystem_id

        secrets_provider = SecretsProviderFactory.get_provider(ecosystem_id, self.db)
        access_key = self.ACCESS_TOKEN_KEY.format(instance_id=mcp_instance.id)

        return secrets_provider.get_secret(access_key)

    def get_token_metadata(self, mcp_instance: MCPServerInstance) -> Optional[Dict]:
        """Get token metadata for an MCP instance."""
        if not mcp_instance.ecosystem_id:
            ecosystem_id = ADMIN_ECOSYSTEM_ID
        else:
            ecosystem_id = mcp_instance.ecosystem_id

        secrets_provider = SecretsProviderFactory.get_provider(ecosystem_id, self.db)
        metadata_key = self.TOKEN_METADATA_KEY.format(instance_id=mcp_instance.id)

        return secrets_provider.get_secret_metadata(metadata_key)

    def is_token_expiring_soon(
        self,
        mcp_instance: MCPServerInstance,
        threshold_minutes: int = 15
    ) -> bool:
        """Check if token is expiring within threshold."""
        metadata = self.get_token_metadata(mcp_instance)
        if not metadata or 'expires_at' not in metadata:
            return True  # Assume expired if no metadata

        try:
            expires_at = datetime.fromisoformat(metadata['expires_at'])
            threshold = datetime.now(timezone.utc) + timedelta(minutes=threshold_minutes)
            return expires_at < threshold
        except (ValueError, TypeError):
            return True

    # =========================================================================
    # Revocation
    # =========================================================================

    async def revoke_oauth(self, mcp_instance: MCPServerInstance) -> Dict[str, Any]:
        """
        Revoke OAuth tokens and disconnect MCP instance.

        Args:
            mcp_instance: MCP server instance to disconnect

        Returns:
            Dict with revocation status
        """
        ecosystem_id = mcp_instance.ecosystem_id or 1
        secrets_provider = SecretsProviderFactory.get_provider(ecosystem_id, self.db)

        # Delete stored tokens
        for key_pattern in [self.ACCESS_TOKEN_KEY, self.REFRESH_TOKEN_KEY, self.TOKEN_METADATA_KEY]:
            key = key_pattern.format(instance_id=mcp_instance.id)
            try:
                secrets_provider.delete_secret(key)
            except Exception as e:
                logger.warning(f"Could not delete secret {key}: {e}")

        # Optionally revoke at provider (if supported)
        if mcp_instance.definition and mcp_instance.definition.oauth_provider:
            provider = mcp_instance.definition.oauth_provider
            if provider.revoke_url:
                try:
                    access_token = self.get_access_token(mcp_instance)
                    if access_token:
                        client_id, client_secret = self.get_client_credentials(provider)
                        async with httpx.AsyncClient(timeout=10.0) as client:
                            await client.post(
                                provider.revoke_url,
                                data={
                                    'client_id': client_id,
                                    'client_secret': client_secret,
                                    'token': access_token
                                }
                            )
                except Exception as e:
                    logger.warning(f"Could not revoke token at provider: {e}")

        # Get provider ID before clearing
        provider_id = None
        if mcp_instance.definition and mcp_instance.definition.oauth_provider:
            provider_id = mcp_instance.definition.oauth_provider.id

        # Update instance status
        mcp_instance.oauth_status = 'needs_auth'
        mcp_instance.oauth_user_id = None
        mcp_instance.oauth_connected_at = None
        mcp_instance.last_token_refresh = None
        mcp_instance.oauth_error = None
        self.db.commit()
        self._sync_instance_notifications(mcp_instance)

        logger.info(f"Revoked OAuth for MCP instance {mcp_instance.id}")

        # Track revocation
        try:
            self._analytics.track_token_revoked(
                mcp_instance_id=mcp_instance.id,
                ecosystem_id=ecosystem_id,
                provider_id=provider_id
            )
        except Exception as track_error:
            logger.warning(f"Failed to track token_revoked event: {track_error}")

        return {'success': True}

    # =========================================================================
    # Cleanup
    # =========================================================================

    def cleanup_expired_states(self) -> int:
        """
        Delete expired OAuth state records.

        Returns:
            Number of records deleted
        """
        deleted = self.db.query(MCPOAuthState).filter(
            MCPOAuthState.expires_at < datetime.now(timezone.utc)
        ).delete()
        self.db.commit()

        if deleted > 0:
            logger.info(f"Cleaned up {deleted} expired OAuth states")

        return deleted

    # =========================================================================
    # Multi-Account OAuth Support
    # =========================================================================

    def get_oauth_connection(
        self,
        mcp_instance_id: int,
        account_identifier: str
    ) -> Optional[MCPServerOAuthConnection]:
        """
        Get an OAuth connection for a specific account on an MCP instance.

        Args:
            mcp_instance_id: MCP server instance ID
            account_identifier: Account email or unique identifier

        Returns:
            MCPServerOAuthConnection or None
        """
        return self.db.query(MCPServerOAuthConnection).filter(
            MCPServerOAuthConnection.mcp_instance_id == mcp_instance_id,
            MCPServerOAuthConnection.account_identifier == account_identifier,
            MCPServerOAuthConnection.enabled == True
        ).first()

    def list_oauth_connections(
        self,
        mcp_instance_id: int,
        agent_id: Optional[int] = None
    ) -> list:
        """
        List all OAuth connections for an MCP instance.

        Args:
            mcp_instance_id: MCP server instance ID
            agent_id: Optionally filter by agent ID

        Returns:
            List of MCPServerOAuthConnection records
        """
        query = self.db.query(MCPServerOAuthConnection).filter(
            MCPServerOAuthConnection.mcp_instance_id == mcp_instance_id,
            MCPServerOAuthConnection.enabled == True
        )
        if agent_id is not None:
            query = query.filter(MCPServerOAuthConnection.agent_id == agent_id)
        return query.all()

    def create_oauth_connection(
        self,
        mcp_instance_id: int,
        account_identifier: str,
        agent_id: Optional[int] = None,
        connected_account_id: Optional[int] = None,
        is_default: bool = False
    ) -> MCPServerOAuthConnection:
        """
        Create a new OAuth connection for an MCP instance.

        Args:
            mcp_instance_id: MCP server instance ID
            account_identifier: Account email or unique identifier
            agent_id: Optional agent ID for agent-owned connections
            connected_account_id: Optional linked ConnectedAccount ID
            is_default: Whether this is the default connection for the instance

        Returns:
            Created MCPServerOAuthConnection
        """
        # If setting as default, unset other defaults for this instance
        if is_default:
            self.db.query(MCPServerOAuthConnection).filter(
                MCPServerOAuthConnection.mcp_instance_id == mcp_instance_id,
                MCPServerOAuthConnection.is_default == True
            ).update({"is_default": False})

        connection = MCPServerOAuthConnection(
            mcp_instance_id=mcp_instance_id,
            account_identifier=account_identifier,
            agent_id=agent_id,
            connected_account_id=connected_account_id,
            oauth_status='pending',
            is_default=is_default,
            enabled=True
        )
        self.db.add(connection)
        self.db.commit()

        logger.info(
            f"Created OAuth connection for account {account_identifier} "
            f"on MCP instance {mcp_instance_id}"
        )
        return connection

    def get_account_access_token(
        self,
        mcp_instance: MCPServerInstance,
        account_identifier: str
    ) -> Optional[str]:
        """
        Get access token for a specific account on an MCP instance.

        Args:
            mcp_instance: MCP server instance
            account_identifier: Account email or unique identifier

        Returns:
            Access token string or None
        """
        ecosystem_id = mcp_instance.ecosystem_id or ADMIN_ECOSYSTEM_ID
        secrets_provider = SecretsProviderFactory.get_provider(ecosystem_id, self.db)

        access_key = self.ACCOUNT_ACCESS_TOKEN_KEY.format(
            instance_id=mcp_instance.id,
            account_identifier=account_identifier
        )
        return secrets_provider.get_secret(access_key)

    def get_agent_access_token(
        self,
        agent_id: int,
        account_identifier: str,
        ecosystem_id: int
    ) -> Optional[str]:
        """
        Get access token for an agent's identity account.

        Args:
            agent_id: Agent ID
            account_identifier: Account email or unique identifier
            ecosystem_id: Ecosystem ID for secret storage

        Returns:
            Access token string or None
        """
        secrets_provider = SecretsProviderFactory.get_provider(ecosystem_id, self.db)

        access_key = self.AGENT_ACCESS_TOKEN_KEY.format(
            agent_id=agent_id,
            account_identifier=account_identifier
        )
        return secrets_provider.get_secret(access_key)

    async def store_account_tokens(
        self,
        mcp_instance_id: int,
        account_identifier: str,
        ecosystem_id: int,
        access_token: str,
        refresh_token: Optional[str],
        expires_in: int,
        scopes: list,
        token_type: str,
        agent_id: Optional[int] = None,
        connected_by_user_id: Optional[int] = None
    ) -> None:
        """
        Store OAuth tokens for a specific account.

        Uses account-specific key patterns for multi-account support.
        """
        secrets_provider = SecretsProviderFactory.get_provider(ecosystem_id, self.db)

        # Store access token with account-specific key
        access_key = self.ACCOUNT_ACCESS_TOKEN_KEY.format(
            instance_id=mcp_instance_id,
            account_identifier=account_identifier
        )
        secrets_provider.set_secret(
            access_key,
            access_token,
            metadata={
                'token_type': token_type,
                'expires_at': (datetime.now(timezone.utc) + timedelta(seconds=expires_in)).isoformat()
            }
        )

        # Store refresh token if provided
        if refresh_token:
            refresh_key = self.ACCOUNT_REFRESH_TOKEN_KEY.format(
                instance_id=mcp_instance_id,
                account_identifier=account_identifier
            )
            secrets_provider.set_secret(refresh_key, refresh_token)

        # Store metadata
        metadata_key = self.ACCOUNT_TOKEN_METADATA_KEY.format(
            instance_id=mcp_instance_id,
            account_identifier=account_identifier
        )
        secrets_provider.set_secret(
            metadata_key,
            '',
            metadata={
                'token_type': token_type,
                'scopes': scopes,
                'expires_at': (datetime.now(timezone.utc) + timedelta(seconds=expires_in)).isoformat(),
                'has_refresh_token': bool(refresh_token),
                'connected_at': datetime.now(timezone.utc).isoformat(),
                'connected_by_user_id': connected_by_user_id,
                'agent_id': agent_id
            }
        )

        # Update or create MCPServerOAuthConnection
        connection = self.get_oauth_connection(mcp_instance_id, account_identifier)
        if connection:
            connection.oauth_status = 'authenticated'
            connection.oauth_connected_at = datetime.now(timezone.utc)
            connection.last_token_refresh = datetime.now(timezone.utc)
            connection.oauth_error = None
        else:
            self.create_oauth_connection(
                mcp_instance_id=mcp_instance_id,
                account_identifier=account_identifier,
                agent_id=agent_id
            )
            connection = self.get_oauth_connection(mcp_instance_id, account_identifier)
            if connection:
                connection.oauth_status = 'authenticated'
                connection.oauth_connected_at = datetime.now(timezone.utc)

        self.db.commit()
        logger.info(
            f"Stored OAuth tokens for account {account_identifier} "
            f"on MCP instance {mcp_instance_id}"
        )

    async def revoke_account_oauth(
        self,
        mcp_instance: MCPServerInstance,
        account_identifier: str
    ) -> Dict[str, Any]:
        """
        Revoke OAuth tokens for a specific account on an MCP instance.

        Args:
            mcp_instance: MCP server instance
            account_identifier: Account email or unique identifier

        Returns:
            Dict with revocation status
        """
        ecosystem_id = mcp_instance.ecosystem_id or ADMIN_ECOSYSTEM_ID
        secrets_provider = SecretsProviderFactory.get_provider(ecosystem_id, self.db)

        # Delete stored tokens
        for key_pattern in [
            self.ACCOUNT_ACCESS_TOKEN_KEY,
            self.ACCOUNT_REFRESH_TOKEN_KEY,
            self.ACCOUNT_TOKEN_METADATA_KEY
        ]:
            key = key_pattern.format(
                instance_id=mcp_instance.id,
                account_identifier=account_identifier
            )
            try:
                secrets_provider.delete_secret(key)
            except Exception as e:
                logger.warning(f"Could not delete secret {key}: {e}")

        # Update connection status
        connection = self.get_oauth_connection(mcp_instance.id, account_identifier)
        if connection:
            connection.oauth_status = 'needs_auth'
            connection.oauth_connected_at = None
            connection.last_token_refresh = None
            connection.oauth_error = None
            self.db.commit()

        logger.info(
            f"Revoked OAuth for account {account_identifier} "
            f"on MCP instance {mcp_instance.id}"
        )
        return {'success': True}

    def get_default_connection(
        self,
        mcp_instance_id: int
    ) -> Optional[MCPServerOAuthConnection]:
        """
        Get the default OAuth connection for an MCP instance.

        Falls back to the first authenticated connection if no default is set.
        """
        # Try to find explicit default
        default = self.db.query(MCPServerOAuthConnection).filter(
            MCPServerOAuthConnection.mcp_instance_id == mcp_instance_id,
            MCPServerOAuthConnection.is_default == True,
            MCPServerOAuthConnection.enabled == True
        ).first()

        if default:
            return default

        # Fall back to first authenticated connection
        return self.db.query(MCPServerOAuthConnection).filter(
            MCPServerOAuthConnection.mcp_instance_id == mcp_instance_id,
            MCPServerOAuthConnection.oauth_status == 'authenticated',
            MCPServerOAuthConnection.enabled == True
        ).first()

    async def _store_agent_account_tokens(
        self,
        agent_id: int,
        account_email: str,
        ecosystem_id: int,
        access_token: str,
        refresh_token: Optional[str],
        expires_in: int,
        scopes: list,
        token_type: str,
        user_id: Optional[int] = None
    ) -> None:
        """
        Store OAuth tokens for an agent's external account.

        Uses agent-specific key patterns for multi-account support.
        """
        secrets_provider = SecretsProviderFactory.get_provider(ecosystem_id, self.db)

        # Store access token with agent-specific key
        access_key = self.AGENT_ACCESS_TOKEN_KEY.format(
            agent_id=agent_id,
            account_identifier=account_email
        )
        secrets_provider.set_secret(
            access_key,
            access_token,
            metadata={
                'token_type': token_type,
                'expires_at': (datetime.now(timezone.utc) + timedelta(seconds=expires_in)).isoformat()
            }
        )

        # Store refresh token if provided
        if refresh_token:
            refresh_key = self.AGENT_REFRESH_TOKEN_KEY.format(
                agent_id=agent_id,
                account_identifier=account_email
            )
            secrets_provider.set_secret(refresh_key, refresh_token)

        # Store metadata
        metadata_key = self.AGENT_TOKEN_METADATA_KEY.format(
            agent_id=agent_id,
            account_identifier=account_email
        )
        secrets_provider.set_secret(
            metadata_key,
            '',
            metadata={
                'token_type': token_type,
                'scopes': scopes,
                'expires_at': (datetime.now(timezone.utc) + timedelta(seconds=expires_in)).isoformat(),
                'has_refresh_token': bool(refresh_token),
                'connected_at': datetime.now(timezone.utc).isoformat(),
                'connected_by_user_id': user_id,
                'agent_id': agent_id,
                'account_email': account_email
            }
        )

        logger.info(
            f"Stored OAuth tokens for agent {agent_id}, account {account_email}"
        )

    async def revoke_account_oauth_by_email(
        self,
        agent_id: int,
        account_email: str,
        ecosystem_id: int
    ) -> Dict[str, Any]:
        """
        Revoke OAuth tokens for an agent's external account by email.

        Args:
            agent_id: Agent ID
            account_email: Account email address
            ecosystem_id: Ecosystem ID

        Returns:
            Dict with revocation status
        """
        secrets_provider = SecretsProviderFactory.get_provider(ecosystem_id, self.db)

        # Delete stored tokens
        for key_pattern in [
            self.AGENT_ACCESS_TOKEN_KEY,
            self.AGENT_REFRESH_TOKEN_KEY,
            self.AGENT_TOKEN_METADATA_KEY
        ]:
            key = key_pattern.format(
                agent_id=agent_id,
                account_identifier=account_email
            )
            try:
                secrets_provider.delete_secret(key)
            except Exception as e:
                logger.warning(f"Could not delete secret {key}: {e}")

        # Update ConnectedAccount status
        connected = self.db.query(ConnectedAccount).filter(
            ConnectedAccount.ecosystem_id == ecosystem_id,
            ConnectedAccount.account_email == account_email
        ).first()

        if connected:
            connected.token_expires_at = None
            connected.last_refresh_at = None
            self.db.commit()
            agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
            external_account = self.db.query(AgentExternalAccount).filter(
                AgentExternalAccount.agent_id == agent_id,
                AgentExternalAccount.connected_account_id == connected.id,
            ).first()
            if agent and external_account:
                AgentOAuthNotificationService(self.db, ecosystem_id).create_oauth_required_notification(
                    agent=agent,
                    external_account=external_account,
                    connected_account=connected,
                )

        logger.info(
            f"Revoked OAuth for agent {agent_id}, account {account_email}"
        )
        return {'success': True}

    def get_agent_accounts_needing_oauth(
        self,
        agent_id: int,
        ecosystem_id: int
    ) -> list:
        """
        Get list of agent's external accounts that need OAuth setup.

        Returns accounts where OAuth is not yet authenticated.
        """
        from modules.models import AgentExternalAccount

        bindings = self.db.query(AgentExternalAccount).filter(
            AgentExternalAccount.agent_id == agent_id,
            AgentExternalAccount.enabled == True
        ).all()

        needs_oauth = []
        for binding in bindings:
            connected = binding.connected_account
            if not connected:
                continue

            # Check if we have a valid token
            access_key = self.AGENT_ACCESS_TOKEN_KEY.format(
                agent_id=agent_id,
                account_identifier=connected.account_email
            )
            secrets_provider = SecretsProviderFactory.get_provider(ecosystem_id, self.db)
            token = secrets_provider.get_secret(access_key)

            if not token:
                needs_oauth.append({
                    'external_account_id': binding.id,
                    'account_email': connected.account_email,
                    'provider_type': connected.provider_type,
                    'relationship_type': binding.relationship_type,
                    'alias': binding.account_alias
                })

        return needs_oauth
