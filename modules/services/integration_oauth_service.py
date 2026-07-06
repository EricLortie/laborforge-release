"""
Integration OAuth Service

Handles OAuth 2.0 authentication flows for integration providers (calendars, projects, etc.).
Follows the multi-tenant pattern established by SSO and LLM provider systems.

Key Design Patterns:
- Provider Registry: All supported providers registered with their OAuth metadata
- Multi-tenant credential storage via UnifiedCredentialService
- Ecosystem-level and agent-specific OAuth connections
- Token refresh handling with automatic retry
"""

import asyncio
import hashlib
import hmac
import json
import logging
import os
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

import httpx
from authlib.integrations.httpx_client import AsyncOAuth2Client
from sqlalchemy.orm import Session

from modules.security.oauth_scope_policy import OAuthScopePolicy
from modules.services.credential_service import UnifiedCredentialService
from modules.tasks.base import acquire_task_lock, release_task_lock

logger = logging.getLogger(__name__)

# OAuth state cache TTL (10 minutes)
OAUTH_STATE_TTL = 600

# Small clock-skew window: timestamps a few seconds in the "future"
# (between issue and validate) are tolerated. Anything past this margin
# is rejected as forged.
_OAUTH_STATE_CLOCK_SKEW_SECONDS = 5


def _get_oauth_state_secret() -> bytes:
    """Return the HMAC key used to sign OAuth state tokens.

    Reuses ``INTERNAL_SERVICE_JWT_SECRET`` (the platform's service-to-
    service signing material) so we don't introduce a new operator-facing
    safety knob — consistent with the ``feedback_no_operator_env_knobs``
    principle. Raises if the secret isn't configured: an unsigned state
    token would be forgeable by anyone holding a random_key that happens
    to match a cached entry.
    """
    secret = os.environ.get("INTERNAL_SERVICE_JWT_SECRET")
    if not secret:
        raise RuntimeError(
            "INTERNAL_SERVICE_JWT_SECRET must be set to issue OAuth state tokens"
        )
    return secret.encode("utf-8")


def _build_oauth_state(random_key: str) -> str:
    """Build a self-verifiable OAuth state token.

    Format: ``<random_key>.<unix_timestamp>.<hmac_sha256_hex>``

    The HMAC binds ``(random_key, timestamp)`` under the platform's
    internal-service secret. An attacker who doesn't hold that secret
    cannot forge a state token that matches an arbitrary cached
    ``random_key``. The timestamp embeds the issue time so the TTL
    window is enforceable even when the cache layer is offline (B-9).

    Critically, the client-visible state contains ONLY the random_key
    plus the timestamp + signature — provider_id, ecosystem_id, and
    agent_id stay server-side keyed by random_key. A tampered state
    cannot lie about its provider/ecosystem because those values aren't
    in the wire format at all (B-4).
    """
    timestamp = int(datetime.now(timezone.utc).timestamp())
    payload = f"{random_key}.{timestamp}"
    digest = hmac.new(
        _get_oauth_state_secret(),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{random_key}.{timestamp}.{digest}"


def _parse_oauth_state(state_str: str, ttl: int = OAUTH_STATE_TTL) -> str:
    """Verify the state token's structure + signature + TTL.

    Returns the embedded ``random_key`` on success. Raises ``ValueError``
    on any failure mode (malformed, expired, tampered). The caller is
    responsible for the cache lookup that resolves random_key →
    (provider_id, ecosystem_id, ...).

    Constant-time HMAC comparison via ``hmac.compare_digest`` so a
    near-miss attacker can't progressively guess valid signatures via
    timing.
    """
    if not state_str or not isinstance(state_str, str):
        raise ValueError("OAuth state is required")
    parts = state_str.split(".")
    if len(parts) != 3:
        raise ValueError("Invalid OAuth state format")
    random_key, timestamp_str, digest = parts
    if not random_key or not digest:
        raise ValueError("Invalid OAuth state: missing component")
    try:
        timestamp = int(timestamp_str)
    except ValueError:
        raise ValueError("Invalid OAuth state: malformed timestamp")
    now = int(datetime.now(timezone.utc).timestamp())
    if timestamp > now + _OAUTH_STATE_CLOCK_SKEW_SECONDS or timestamp < now - ttl:
        raise ValueError("OAuth state expired or invalid")
    expected = hmac.new(
        _get_oauth_state_secret(),
        f"{random_key}.{timestamp}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(digest, expected):
        raise ValueError("OAuth state signature mismatch")
    return random_key


def _store_oauth_state(
    random_key: str, state_data: Dict[str, Any], ttl: int
) -> None:
    """Store OAuth state server-side keyed by ``random_key``.

    The signed token issued to the client (see ``_build_oauth_state``)
    contains only the random_key — the binding context (provider_id,
    ecosystem_id, etc.) lives only here, server-side. A tampered state
    can't lie about its provider/ecosystem because those values aren't
    in the wire format.
    """
    try:
        from modules.cache_manager import cache_manager

        key = cache_manager.build_key("oauth_state", random_key)
        cache_manager.set_json(key, state_data, ttl=ttl)
    except Exception as e:
        logger.warning("Failed to store OAuth state (Redis unavailable): %s", e)


def _validate_oauth_state(
    state_str: str, provider_id: int, ecosystem_id: int
) -> None:
    """Validate the OAuth callback state.

    Two layers of defense:

    1. **Cryptographic** — ``_parse_oauth_state`` verifies the state is
       structurally well-formed, was issued by the platform (HMAC), and
       falls inside the TTL window. This holds even if the cache layer
       is offline (B-9 defense-in-depth).
    2. **Authoritative binding** — the cached entry keyed by random_key
       is the source of truth for which provider_id + ecosystem_id the
       OAuth flow was issued for. The client never sees these values
       (B-4), so a forged or tampered state can't claim a different
       binding. Cache miss → reject.

    On success: deletes the cache entry (single-use). Raises
    ``ValueError`` on any failure path.
    """
    random_key = _parse_oauth_state(state_str)

    try:
        from modules.cache_manager import cache_manager

        key = cache_manager.build_key("oauth_state", random_key)
        stored = cache_manager.get_json(key)
    except Exception as e:
        logger.warning("OAuth state cache lookup failed: %s", e)
        raise ValueError("OAuth state validation failed") from e

    if not stored:
        raise ValueError("OAuth state expired or invalid")
    if int(stored.get("p", 0)) != int(provider_id):
        raise ValueError("OAuth state mismatch: provider_id")
    if int(stored.get("e", 0)) != int(ecosystem_id):
        raise ValueError("OAuth state mismatch: ecosystem_id")
    # One-time use: delete after successful validation
    try:
        cache_manager.delete(key)
    except Exception:
        logger.debug("OAuth state cache delete failed; entry will expire via TTL")


@dataclass
class IntegrationOAuthConfig:
    """OAuth configuration for an integration provider."""
    provider_type: str  # "project", "calendar", or "email"
    provider_name: str  # "linear", "google_calendar", etc.
    authorization_endpoint: str
    token_endpoint: str
    userinfo_endpoint: Optional[str]
    default_scopes: List[str]
    supports_refresh: bool = True
    token_format: str = "bearer"  # "bearer" or "basic"
    additional_params: Dict[str, Any] = None

    def __post_init__(self):
        if self.additional_params is None:
            self.additional_params = {}


# Provider registry - maps provider names to OAuth configurations
INTEGRATION_OAUTH_CONFIGS: Dict[str, IntegrationOAuthConfig] = {
    # Project Management Providers
    "linear": IntegrationOAuthConfig(
        provider_type="project",
        provider_name="linear",
        authorization_endpoint="https://linear.app/oauth/authorize",
        token_endpoint="https://api.linear.app/oauth/token",
        userinfo_endpoint=None,  # Uses GraphQL API
        default_scopes=["read", "write", "issues:create", "comments:create"],
        supports_refresh=True,
        additional_params={
            "response_type": "code",
            "prompt": "consent",
        },
    ),
    "jira": IntegrationOAuthConfig(
        provider_type="project",
        provider_name="jira",
        authorization_endpoint="https://auth.atlassian.com/authorize",
        token_endpoint="https://auth.atlassian.com/oauth/token",
        userinfo_endpoint="https://api.atlassian.com/me",
        default_scopes=[
            "read:jira-work",
            "write:jira-work",
            "read:jira-user",
            "offline_access",
        ],
        supports_refresh=True,
        additional_params={
            "audience": "api.atlassian.com",
            "prompt": "consent",
        },
    ),
    "github_issues": IntegrationOAuthConfig(
        provider_type="project",
        provider_name="github_issues",
        authorization_endpoint="https://github.com/login/oauth/authorize",
        token_endpoint="https://github.com/login/oauth/access_token",
        userinfo_endpoint="https://api.github.com/user",
        default_scopes=["repo", "read:user"],
        supports_refresh=False,  # GitHub doesn't use refresh tokens
        token_format="bearer",
    ),

    # Calendar Providers
    "google_calendar": IntegrationOAuthConfig(
        provider_type="calendar",
        provider_name="google_calendar",
        authorization_endpoint="https://accounts.google.com/o/oauth2/v2/auth",
        token_endpoint="https://oauth2.googleapis.com/token",
        userinfo_endpoint="https://openidconnect.googleapis.com/v1/userinfo",
        default_scopes=[
            "https://www.googleapis.com/auth/calendar",
            "https://www.googleapis.com/auth/calendar.events",
            "openid",
            "email",
            "profile",
        ],
        supports_refresh=True,
        additional_params={
            "access_type": "offline",
            "prompt": "consent",
        },
    ),
    "microsoft_outlook": IntegrationOAuthConfig(
        provider_type="calendar",
        provider_name="microsoft_outlook",
        authorization_endpoint="https://login.microsoftonline.com/common/oauth2/v2.0/authorize",
        token_endpoint="https://login.microsoftonline.com/common/oauth2/v2.0/token",
        userinfo_endpoint="https://graph.microsoft.com/v1.0/me",
        default_scopes=[
            "Calendars.ReadWrite",
            "User.Read",
            "offline_access",
        ],
        supports_refresh=True,
    ),
    "google_mail": IntegrationOAuthConfig(
        provider_type="email",
        provider_name="google_mail",
        authorization_endpoint="https://accounts.google.com/o/oauth2/v2/auth",
        token_endpoint="https://oauth2.googleapis.com/token",
        userinfo_endpoint="https://openidconnect.googleapis.com/v1/userinfo",
        default_scopes=[
            "https://www.googleapis.com/auth/gmail.send",
            "https://www.googleapis.com/auth/gmail.modify",
            "openid",
            "email",
            "profile",
        ],
        supports_refresh=True,
        additional_params={
            "access_type": "offline",
            "prompt": "consent",
        },
    ),
    "microsoft_mail": IntegrationOAuthConfig(
        provider_type="email",
        provider_name="microsoft_mail",
        authorization_endpoint="https://login.microsoftonline.com/common/oauth2/v2.0/authorize",
        token_endpoint="https://login.microsoftonline.com/common/oauth2/v2.0/token",
        userinfo_endpoint="https://graph.microsoft.com/v1.0/me",
        default_scopes=[
            "Mail.ReadWrite",
            "Mail.Send",
            "User.Read",
            "offline_access",
        ],
        supports_refresh=True,
    ),

    # Communication Providers
    #
    # Discord bot install — not a standard OAuth code flow.
    #
    # Discord's bot install is a URL-redirect flow: the operator clicks
    # the authorize URL, picks a guild, grants the bot the requested
    # permissions, and Discord redirects to ``redirect_uri`` with
    # ``?guild_id=...&permissions=...`` (NO ``code`` parameter for the
    # bot-only flow). There's no token exchange — the bot's authentication
    # is the bot_token, which the operator pastes into
    # ``store_integration_credential`` separately.
    #
    # ``token_endpoint`` is left as the public token URL so the existing
    # ``IntegrationOAuthService.get_authorization_url`` machinery (state
    # token, scope filter, etc.) still works. The
    # ``integration_self.complete_oauth`` tool checks ``provider_name``
    # and skips the code-exchange step for Discord, marking the install
    # complete after a successful guild_id callback.
    "discord_bot": IntegrationOAuthConfig(
        provider_type="communication",
        provider_name="discord_bot",
        authorization_endpoint="https://discord.com/api/oauth2/authorize",
        token_endpoint="https://discord.com/api/oauth2/token",
        userinfo_endpoint=None,
        default_scopes=["bot", "applications.commands"],
        supports_refresh=False,
        additional_params={
            # Discord's bot-permission bits — operator passes
            # ``additional_params={"permissions": "<int>"}`` from the
            # install proposal to override this default of "read
            # messages + send messages" (1024 + 2048 = 3072).
            "permissions": "3072",
        },
    ),

    # Slack OAuth v2 — installs a Slack app into a workspace. The token
    # exchange response has a top-level ``access_token`` (the bot token
    # for ``xoxb-...``) plus a nested ``authed_user.access_token`` for
    # the installing user's user-token (``xoxp-...``). The platform's
    # ``IntegrationOAuthService`` writes the bot token to the
    # ``access_token`` slot on the proposal; the user token is captured
    # separately for kinds that need it (DM-on-behalf-of, etc.).
    #
    # supports_refresh defaults to False — Slack workspace tokens don't
    # expire. Slack offers token-rotation (opt-in on the app); enabling
    # it on the platform is a future PR that flips this flag + adds
    # rotation handling in agent_oauth_token_service.
    "slack": IntegrationOAuthConfig(
        provider_type="communication",
        provider_name="slack",
        authorization_endpoint="https://slack.com/oauth/v2/authorize",
        token_endpoint="https://slack.com/api/oauth.v2.access",
        userinfo_endpoint=None,  # Slack returns identity in the token response.
        default_scopes=[
            # Bot scopes (the bot identity the agent inherits)
            "app_mentions:read",
            "channels:read",
            "channels:history",
            "chat:write",
            "chat:write.public",
            "commands",
            "im:history",
            "im:read",
            "im:write",
            "users:read",
        ],
        supports_refresh=False,
        token_format="bearer",
    ),
}


def get_oauth_config(provider_name: str) -> Optional[IntegrationOAuthConfig]:
    """Get OAuth configuration for a provider."""
    return INTEGRATION_OAUTH_CONFIGS.get(provider_name)


def list_oauth_providers(provider_type: Optional[str] = None) -> List[Dict[str, Any]]:
    """
    List all registered OAuth providers.

    Args:
            provider_type: Filter by type ("project", "calendar", or "email")

    Returns:
        List of provider info dicts
    """
    result = []
    for name, config in INTEGRATION_OAUTH_CONFIGS.items():
        if provider_type and config.provider_type != provider_type:
            continue
        result.append({
            "provider_name": name,
            "provider_type": config.provider_type,
            "display_name": name.replace("_", " ").title(),
            "scopes": config.default_scopes,
            "supports_refresh": config.supports_refresh,
        })
    return result


class IntegrationOAuthService:
    """
    Service for handling OAuth flows for integration providers.

    Supports:
    - Linear OAuth 2.0
    - Google Calendar OAuth 2.0
    - Microsoft Outlook OAuth 2.0
    - Jira OAuth 2.0
    - GitHub OAuth 2.0

    Usage:
        service = IntegrationOAuthService(db, ecosystem_id)

        # Get authorization URL
        url, state = await service.get_authorization_url(
            provider_name="linear",
            redirect_uri="https://app.example.com/oauth/callback",
            provider_id=1,
        )

        # Handle callback
        tokens = await service.exchange_code(
            provider_name="linear",
            code="auth_code_from_callback",
            redirect_uri="https://app.example.com/oauth/callback",
            provider_id=1,
        )
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        agent_id: Optional[int] = None,
    ):
        """
        Initialize the OAuth service.

        Args:
            db: Database session
            ecosystem_id: Ecosystem ID for credential storage
            agent_id: Optional agent ID for agent-specific credentials
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.agent_id = agent_id
        self._credential_service = None

    @property
    def credential_service(self) -> UnifiedCredentialService:
        """Lazy-load credential service."""
        if self._credential_service is None:
            self._credential_service = UnifiedCredentialService(self.db, self.ecosystem_id)
        return self._credential_service

    def _get_client_credentials(
        self,
        provider_name: str,
    ) -> tuple[str, str]:
        """
        Get client credentials for a provider.

        Client credentials are stored in the credential service with keys:
        - integration:{provider_name}:client_id
        - integration:{provider_name}:client_secret

        Args:
            provider_name: Provider name

        Returns:
            Tuple of (client_id, client_secret)
        """
        provider_aliases = {
            "google_mail": ["google_mail", "google_calendar"],
            "microsoft_mail": ["microsoft_mail", "microsoft_outlook"],
        }
        candidate_provider_names = provider_aliases.get(provider_name, [provider_name])

        client_id = None
        client_secret = None

        for candidate_name in candidate_provider_names:
            client_id_key = f"integration:{candidate_name}:client_id"
            client_secret_key = f"integration:{candidate_name}:client_secret"

            client_id = self.credential_service.provider.get_secret(client_id_key)
            client_secret = self.credential_service.provider.get_secret(client_secret_key)

            if (client_id and client_secret) or not self.credential_service.admin_provider:
                if client_id and client_secret:
                    break
            if self.credential_service.admin_provider:
                client_id = client_id or self.credential_service.admin_provider.get_secret(client_id_key)
                client_secret = client_secret or self.credential_service.admin_provider.get_secret(client_secret_key)
                if client_id and client_secret:
                    break

        if not client_id or not client_secret:
            raise ValueError(
                f"OAuth credentials not configured for provider '{provider_name}'. "
                f"Please configure integration:{provider_name}:client_id and "
                f"integration:{provider_name}:client_secret in ecosystem secrets."
            )

        return client_id, client_secret

    def _build_credential_key(
        self,
        provider_name: str,
        provider_id: int,
    ) -> str:
        """
        Build the credential key prefix for storing OAuth tokens.

        Format: oauth:{provider_name}:provider_{provider_id}[:agent_{agent_id}]

        Args:
            provider_name: Provider name
            provider_id: Provider database ID

        Returns:
            Credential key prefix
        """
        key = f"{provider_name}:provider_{provider_id}"
        if self.agent_id:
            key += f":agent_{self.agent_id}"
        return key

    def _connected_account_provider_type(self, provider_name: str) -> Optional[str]:
        mapping = {
            "google_calendar": "google",
            "microsoft_outlook": "microsoft",
            "google_mail": "google",
            "microsoft_mail": "microsoft",
        }
        return mapping.get(provider_name)

    def _scope_policy_provider_name(self, provider_name: str) -> str:
        """Normalize provider names to the policy namespace used by OAuth restrictions."""
        return self._connected_account_provider_type(provider_name) or provider_name

    async def _fetch_account_profile(
        self,
        provider_name: str,
        access_token: str,
    ) -> Optional[Dict[str, Any]]:
        oauth_config = get_oauth_config(provider_name)
        if not oauth_config or not oauth_config.userinfo_endpoint:
            return None

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.get(
                    oauth_config.userinfo_endpoint,
                    headers={"Authorization": f"Bearer {access_token}"},
                )
            if response.status_code != 200:
                logger.warning(
                    "Failed to fetch userinfo for %s: %s",
                    provider_name,
                    response.status_code,
                )
                return None

            payload = response.json()
            account_email = (
                payload.get("email")
                or payload.get("mail")
                or payload.get("userPrincipalName")
            )
            if not account_email:
                return None

            return {
                "account_email": account_email,
                "account_name": payload.get("name") or payload.get("displayName"),
                "account_id_external": payload.get("sub") or payload.get("id"),
                "account_photo_url": payload.get("picture"),
                "raw_profile": payload,
            }
        except Exception as exc:
            logger.warning("Failed to fetch OAuth account profile for %s: %s", provider_name, exc)
            return None

    def _link_provider_connected_account(
        self,
        *,
        provider_name: str,
        provider_id: int,
        user_id: Optional[int],
        scopes: List[str],
        profile: Dict[str, Any],
    ) -> None:
        provider_type = self._connected_account_provider_type(provider_name)
        if not provider_type:
            return

        oauth_config = get_oauth_config(provider_name)
        if not oauth_config or oauth_config.provider_type not in {"calendar", "email"}:
            return

        from modules.models import ConnectedAccount

        if oauth_config.provider_type == "calendar":
            from modules.models import CalendarProvider as ProviderModel
        else:
            from modules.models import EmailProvider as ProviderModel

        provider = self.db.query(ProviderModel).filter(
            ProviderModel.id == provider_id,
            ProviderModel.ecosystem_id == self.ecosystem_id,
        ).first()
        if not provider:
            return

        enabled_services = [oauth_config.provider_type]
        existing_services = set()

        connected = self.db.query(ConnectedAccount).filter(
            ConnectedAccount.ecosystem_id == self.ecosystem_id,
            ConnectedAccount.provider_type == provider_type,
            ConnectedAccount.account_email == profile["account_email"],
        ).first()

        if not connected:
            connected = ConnectedAccount(
                ecosystem_id=self.ecosystem_id,
                provider_type=provider_type,
                account_email=profile["account_email"],
                account_name=profile.get("account_name"),
                account_id_external=profile.get("account_id_external"),
                account_photo_url=profile.get("account_photo_url"),
                granted_scopes=scopes,
                enabled_services=enabled_services,
                connection_metadata={"integration_provider_name": provider_name, **(profile.get("raw_profile") or {})},
                created_by_user_id=user_id,
                is_active=True,
            )
            self.db.add(connected)
            self.db.flush()
        else:
            existing_services = set(connected.enabled_services or [])
            connected.account_name = profile.get("account_name") or connected.account_name
            connected.account_id_external = profile.get("account_id_external") or connected.account_id_external
            connected.account_photo_url = profile.get("account_photo_url") or connected.account_photo_url
            connected.granted_scopes = sorted(set((connected.granted_scopes or []) + list(scopes)))
            connected.enabled_services = sorted(existing_services.union(enabled_services))
            connected.connection_metadata = {
                **(connected.connection_metadata or {}),
                "integration_provider_name": provider_name,
                **(profile.get("raw_profile") or {}),
            }
            connected.is_active = True

        connected.token_expires_at = provider.oauth_expires_at
        connected.last_refresh_at = datetime.now(timezone.utc)
        connected.token_refresh_error = None

        provider.connected_account_id = connected.id
        provider.display_name = provider.display_name or profile.get("account_name") or profile["account_email"]
        self.db.commit()

    async def get_authorization_url(
        self,
        provider_name: str,
        redirect_uri: str,
        provider_id: int,
        additional_scopes: Optional[List[str]] = None,
    ) -> tuple[str, str]:
        """
        Generate OAuth authorization URL.

        Args:
            provider_name: Provider name ("linear", "google_calendar", etc.)
            redirect_uri: OAuth callback URI
            provider_id: Provider database ID (CalendarProvider.id or ProjectProvider.id)
            additional_scopes: Additional OAuth scopes

        Returns:
            Tuple of (authorization_url, state)
        """
        oauth_config = get_oauth_config(provider_name)
        if not oauth_config:
            raise ValueError(f"Unknown OAuth provider: {provider_name}")

        client_id, client_secret = self._get_client_credentials(provider_name)

        # Build scopes
        scopes = list(oauth_config.default_scopes)
        if additional_scopes:
            scopes.extend(additional_scopes)

        # Filter scopes through ecosystem policy before generating the consent URL.
        scope_policy = OAuthScopePolicy(self.db)
        filter_result = scope_policy.filter_scopes(
            ecosystem_id=self.ecosystem_id,
            provider=self._scope_policy_provider_name(provider_name),
            requested_scopes=scopes,
        )
        scopes = filter_result.allowed_scopes
        if filter_result.restricted:
            logger.info(
                "OAuth scopes filtered for %s in ecosystem %s: allowed=%s denied=%s",
                provider_name,
                self.ecosystem_id,
                filter_result.allowed_scopes,
                filter_result.denied_scopes,
            )
        if not scopes:
            raise ValueError(
                f"OAuth scope policy denied all requested scopes for provider '{provider_name}'"
            )

        # Generate signed state token for CSRF protection.
        #
        # The client-visible state contains only the random_key plus a
        # timestamp and HMAC signature — the binding context (provider_id,
        # ecosystem_id, agent_id) stays server-side keyed by random_key.
        # A tampered state token cannot lie about its provider/ecosystem
        # because those values aren't in the wire format (B-4); the
        # signature + timestamp prove the platform issued this state
        # inside the TTL window even when the cache layer is offline
        # (B-9).
        random_key = secrets.token_urlsafe(16)
        state_data = {
            "p": provider_id,  # Provider ID
            "e": self.ecosystem_id,  # Ecosystem ID
            "a": self.agent_id,  # Agent ID (if any)
            "t": provider_name,  # Provider type
        }
        _store_oauth_state(random_key, state_data, OAUTH_STATE_TTL)
        state = _build_oauth_state(random_key)

        # Build authorization URL
        params = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": " ".join(scopes),
            "state": state,
            "response_type": "code",
        }

        # Add provider-specific params
        params.update(oauth_config.additional_params)

        auth_url = f"{oauth_config.authorization_endpoint}?{urlencode(params)}"

        logger.info(
            f"Generated OAuth URL for {provider_name} "
            f"(ecosystem={self.ecosystem_id}, provider_id={provider_id})"
        )

        return auth_url, state

    async def exchange_code(
        self,
        provider_name: str,
        code: str,
        redirect_uri: str,
        provider_id: int,
        user_id: Optional[int] = None,
        state: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Exchange authorization code for access tokens.

        Stores tokens via UnifiedCredentialService and updates provider status.
        Validates OAuth state for CSRF protection.

        Args:
            provider_name: Provider name
            code: Authorization code from callback
            redirect_uri: OAuth callback URI (must match)
            provider_id: Provider database ID
            user_id: User who initiated the OAuth flow
            state: OAuth state from callback (required for CSRF validation)

        Returns:
            Token response dict

        Raises:
            ValueError: If state is missing or invalid
        """
        _validate_oauth_state(
            state or "", provider_id, self.ecosystem_id
        )
        oauth_config = get_oauth_config(provider_name)
        if not oauth_config:
            raise ValueError(f"Unknown OAuth provider: {provider_name}")

        client_id, client_secret = self._get_client_credentials(provider_name)

        # Exchange code for tokens
        async with AsyncOAuth2Client(
            client_id=client_id,
            client_secret=client_secret,
        ) as client:
            token_response = await client.fetch_token(
                url=oauth_config.token_endpoint,
                code=code,
                redirect_uri=redirect_uri,
            )

        # Extract token components
        access_token = token_response.get("access_token")
        refresh_token = token_response.get("refresh_token")
        expires_in = token_response.get("expires_in", 3600)
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)
        scope = token_response.get("scope", "")
        granted_scopes = scope.split() if isinstance(scope, str) else list(scope or [])

        if not access_token:
            raise ValueError("No access token in OAuth response")

        scope_policy = OAuthScopePolicy(self.db)
        scope_result = scope_policy.filter_scopes(
            ecosystem_id=self.ecosystem_id,
            provider=self._scope_policy_provider_name(provider_name),
            requested_scopes=granted_scopes,
            log_audit=False,
        )
        if scope_result.denied_scopes:
            raise ValueError(
                f"OAuth callback returned disallowed scopes for provider '{provider_name}': "
                f"{', '.join(scope_result.denied_scopes)}"
            )

        profile = await self._fetch_account_profile(provider_name, access_token)
        # Store tokens via credential service
        credential_key = self._build_credential_key(provider_name, provider_id)

        success = self.credential_service.store_oauth_tokens(
            provider=credential_key,
            access_token=access_token,
            refresh_token=refresh_token,
            token_type=token_response.get("token_type", "Bearer"),
            expires_at=expires_at,
            scope=" ".join(granted_scopes),
            created_by_user_id=user_id,
        )

        if not success:
            raise Exception("Failed to store OAuth tokens")

        # Update provider status in database
        await self._update_provider_oauth_status(
            provider_name=provider_name,
            provider_id=provider_id,
            oauth_status="authenticated",
            oauth_user_id=user_id,
            oauth_connected_at=datetime.now(timezone.utc),
            oauth_expires_at=expires_at,
            oauth_scopes=granted_scopes,
            credential_key_prefix=f"oauth:{credential_key}",
        )

        logger.info(
            f"OAuth tokens stored for {provider_name} "
            f"(ecosystem={self.ecosystem_id}, provider_id={provider_id})"
        )

        if profile:
            self._link_provider_connected_account(
                provider_name=provider_name,
                provider_id=provider_id,
                user_id=user_id,
                scopes=granted_scopes,
                profile=profile,
            )

        return {
            "access_token": "***",  # Don't expose in response
            "refresh_token_present": bool(refresh_token),
            "expires_at": expires_at.isoformat(),
            "scopes": granted_scopes,
        }

    async def refresh_token(
        self,
        provider_name: str,
        provider_id: int,
    ) -> bool:
        """
        Refresh OAuth token for a provider.

        Args:
            provider_name: Provider name
            provider_id: Provider database ID

        Returns:
            True if refresh successful
        """
        oauth_config = get_oauth_config(provider_name)
        if not oauth_config or not oauth_config.supports_refresh:
            return False

        credential_key = self._build_credential_key(provider_name, provider_id)
        lock_acquired, lock_key = acquire_task_lock(
            "integration_oauth_refresh",
            lock_suffix=credential_key,
            ttl=60,
        )
        if not lock_acquired:
            for _ in range(5):
                await asyncio.sleep(1)
                tokens = self.credential_service.get_oauth_tokens(credential_key)
                if tokens and not tokens.is_expired():
                    logger.debug(
                        "OAuth refresh lock busy; using refreshed token for %s provider %s",
                        provider_name,
                        provider_id,
                    )
                    return True
            logger.warning("OAuth refresh lock busy for %s provider %s", provider_name, provider_id)
            return False

        tokens = self.credential_service.get_oauth_tokens(credential_key)

        if not tokens or not tokens.refresh_token:
            logger.warning(f"No refresh token available for {provider_name} provider {provider_id}")
            release_task_lock(lock_key)
            return False

        client_id, client_secret = self._get_client_credentials(provider_name)

        try:
            async with AsyncOAuth2Client(
                client_id=client_id,
                client_secret=client_secret,
            ) as client:
                token_response = await client.refresh_token(
                    url=oauth_config.token_endpoint,
                    refresh_token=tokens.refresh_token,
                )

            # Extract new token components
            access_token = token_response.get("access_token")
            refresh_token = token_response.get("refresh_token", tokens.refresh_token)
            expires_in = token_response.get("expires_in", 3600)
            expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)

            # Store updated tokens
            self.credential_service.store_oauth_tokens(
                provider=credential_key,
                access_token=access_token,
                refresh_token=refresh_token,
                token_type=token_response.get("token_type", "Bearer"),
                expires_at=expires_at,
                scope=tokens.scope,
            )

            # Update provider expires_at
            await self._update_provider_oauth_status(
                provider_name=provider_name,
                provider_id=provider_id,
                oauth_expires_at=expires_at,
            )

            logger.info(f"OAuth token refreshed for {provider_name} provider {provider_id}")
            return True

        except Exception as e:
            logger.error(f"Failed to refresh OAuth token for {provider_name}: {e}")
            return False
        finally:
            release_task_lock(lock_key)

    async def revoke_token(
        self,
        provider_name: str,
        provider_id: int,
    ) -> bool:
        """
        Revoke OAuth tokens and clear stored credentials.

        Args:
            provider_name: Provider name
            provider_id: Provider database ID

        Returns:
            True if revocation successful
        """
        credential_key = self._build_credential_key(provider_name, provider_id)

        # Delete stored tokens
        success = self.credential_service.delete_oauth_tokens(credential_key)

        # Update provider status
        await self._update_provider_oauth_status(
            provider_name=provider_name,
            provider_id=provider_id,
            oauth_status="needs_auth",
            oauth_user_id=None,
            oauth_connected_at=None,
            oauth_expires_at=None,
            oauth_scopes=[],
            credential_key_prefix=None,
        )

        logger.info(f"OAuth tokens revoked for {provider_name} provider {provider_id}")
        return success

    async def _update_provider_oauth_status(
        self,
        provider_name: str,
        provider_id: int,
        oauth_status: Optional[str] = None,
        oauth_user_id: Optional[int] = None,
        oauth_connected_at: Optional[datetime] = None,
        oauth_expires_at: Optional[datetime] = None,
        oauth_scopes: Optional[List[str]] = None,
        credential_key_prefix: Optional[str] = None,
    ):
        """
        Update OAuth status fields on a provider record.

        Args:
            provider_name: Provider name (determines model type)
            provider_id: Provider database ID
            oauth_status: New OAuth status
            oauth_user_id: User who connected
            oauth_connected_at: Connection timestamp
            oauth_expires_at: Token expiration
            oauth_scopes: Granted scopes
            credential_key_prefix: Credential key for token lookup
        """
        oauth_config = get_oauth_config(provider_name)
        if not oauth_config:
            return

        # Determine model based on provider type
        if oauth_config.provider_type == "calendar":
            from modules.models import CalendarProvider as ProviderModel
        elif oauth_config.provider_type == "project":
            from modules.models import ProjectProvider as ProviderModel
        elif oauth_config.provider_type == "email":
            from modules.models import EmailProvider as ProviderModel
        else:
            logger.warning(f"Unknown provider type: {oauth_config.provider_type}")
            return

        provider = self.db.query(ProviderModel).filter(
            ProviderModel.id == provider_id,
            ProviderModel.ecosystem_id == self.ecosystem_id,
        ).first()

        if not provider:
            logger.warning(f"Provider {provider_id} not found in ecosystem {self.ecosystem_id}")
            return

        if oauth_status is not None:
            provider.oauth_status = oauth_status
        if oauth_user_id is not None or oauth_status == "needs_auth":
            provider.oauth_user_id = oauth_user_id
        if oauth_connected_at is not None or oauth_status == "needs_auth":
            provider.oauth_connected_at = oauth_connected_at
        if oauth_expires_at is not None or oauth_status == "needs_auth":
            provider.oauth_expires_at = oauth_expires_at
        if oauth_scopes is not None:
            provider.oauth_scopes = oauth_scopes
        if credential_key_prefix is not None or oauth_status == "needs_auth":
            provider.credential_key_prefix = credential_key_prefix

        self.db.commit()


async def get_integration_oauth_service(
    db: Session,
    ecosystem_id: int,
    agent_id: Optional[int] = None,
) -> IntegrationOAuthService:
    """
    Factory function for creating IntegrationOAuthService instances.

    Args:
        db: Database session
        ecosystem_id: Ecosystem ID
        agent_id: Optional agent ID for agent-specific OAuth

    Returns:
        IntegrationOAuthService instance
    """
    return IntegrationOAuthService(db, ecosystem_id, agent_id)
