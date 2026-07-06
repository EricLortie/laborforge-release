"""
SSO Provider Service

Handles OAuth 2.0/OIDC authentication flows for SSO providers (Google, Microsoft, Apple).
Uses authlib for industry-standard OAuth implementation.
"""

import logging
import json
import hashlib
from typing import Dict, Any, Optional, Tuple
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urlparse, parse_qs
from sqlalchemy.orm import Session
import sqlalchemy as sa

from authlib.integrations.requests_client import OAuth2Session
from authlib.oidc.core import UserInfo

from modules.models import OAuthProviderConfig, User, Ecosystem
from modules.services.credential_service import UnifiedCredentialService

logger = logging.getLogger(__name__)


def _oauth_subject_fingerprint(provider_user_id: Optional[str]) -> Optional[str]:
    """
    Stable, non-reversible fingerprint for the OAuth subject (`sub`).

    We intentionally do NOT log raw provider_user_id values. This fingerprint allows
    correlating SSO callback logs with user-linking behavior in production logs.
    """
    if not provider_user_id:
        return None
    try:
        return hashlib.sha256(provider_user_id.encode("utf-8")).hexdigest()[:12]
    except Exception:
        return None

# OAuth provider metadata
PROVIDER_METADATA = {
    "google": {
        "authorization_endpoint": "https://accounts.google.com/o/oauth2/v2/auth",
        "token_endpoint": "https://oauth2.googleapis.com/token",
        "userinfo_endpoint": "https://openidconnect.googleapis.com/v1/userinfo",
        "issuer": "https://accounts.google.com",
        "scopes": ["openid", "email", "profile"],
    },
    "microsoft": {
        "authorization_endpoint": "https://login.microsoftonline.com/common/oauth2/v2.0/authorize",
        "token_endpoint": "https://login.microsoftonline.com/common/oauth2/v2.0/token",
        "userinfo_endpoint": "https://graph.microsoft.com/oidc/userinfo",
        "issuer": "https://login.microsoftonline.com/{tenant_id}/v2.0",
        "scopes": ["openid", "email", "profile"],
    },
    "apple": {
        "authorization_endpoint": "https://appleid.apple.com/auth/authorize",
        "token_endpoint": "https://appleid.apple.com/auth/token",
        "userinfo_endpoint": None,  # Apple uses ID token for user info
        "issuer": "https://appleid.apple.com",
        "scopes": ["openid", "email", "name"],
    },
}


class SSOProviderService:
    """
    Service for handling SSO OAuth provider operations.
    
    Supports:
    - Google OAuth 2.0/OIDC
    - Microsoft Azure AD OAuth 2.0/OIDC
    - Apple Sign In (OAuth 2.0)
    """
    
    def __init__(self, db: Session, ecosystem_id: Optional[int] = None):
        """
        Initialize SSO provider service.
        
        Args:
            db: Database session
            ecosystem_id: Ecosystem ID for provider config lookup (None = system-wide)
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self._credential_service = None
    
    @property
    def credential_service(self) -> UnifiedCredentialService:
        """Lazy-load credential service."""
        if self._credential_service is None:
            # Use admin ecosystem (ID 1) for system-wide configs
            eco_id = self.ecosystem_id or 1
            self._credential_service = UnifiedCredentialService(self.db, eco_id)
        return self._credential_service
    
    def get_provider_config(
        self, 
        provider_name: str, 
        ecosystem_id: Optional[int] = None
    ) -> Optional[OAuthProviderConfig]:
        """
        Get OAuth provider configuration with cascading.
        
        Cascading order:
        1. Ecosystem-specific config
        2. System-wide config (ecosystem_id=None)
        
        Args:
            provider_name: Provider name ("google", "microsoft", "apple")
            ecosystem_id: Ecosystem ID (None = system-wide)
            
        Returns:
            OAuthProviderConfig or None
        """
        # Try ecosystem-specific first
        if ecosystem_id:
            config = self.db.query(OAuthProviderConfig).filter(
                OAuthProviderConfig.ecosystem_id == ecosystem_id,
                OAuthProviderConfig.provider_name == provider_name,
                OAuthProviderConfig.is_active == True
            ).first()
            if config:
                return config
        
        # Fall back to system-wide
        config = self.db.query(OAuthProviderConfig).filter(
            OAuthProviderConfig.ecosystem_id == None,
            OAuthProviderConfig.provider_name == provider_name,
            OAuthProviderConfig.is_active == True
        ).first()
        
        return config
    
    def get_client_secret_decrypted(self, config: OAuthProviderConfig) -> str:
        """
        Get decrypted client secret from credential service.
        
        Args:
            config: OAuthProviderConfig instance
            
        Returns:
            Decrypted client secret
        """
        # Store client secret in credential service with key: sso:{provider}:client_secret
        key = f"sso:{config.provider_name}:client_secret"
        
        # Use ecosystem-specific credential service or admin ecosystem
        eco_id = config.ecosystem_id or 1
        cred_service = UnifiedCredentialService(self.db, eco_id)
        
        secret = cred_service.provider.get_secret(key)
        if secret:
            return secret
        
        # Fallback: if not in credential service, assume it's stored directly (legacy)
        # In production, all secrets should be migrated to credential service
        return config.client_secret
    
    def build_authorization_url(
        self,
        provider_name: str,
        redirect_uri: str,
        state: str,
        ecosystem_id: Optional[int] = None,
        additional_scopes: Optional[list] = None
    ) -> str:
        """
        Build OAuth authorization URL.
        
        Args:
            provider_name: Provider name ("google", "microsoft", "apple")
            redirect_uri: OAuth redirect URI
            state: CSRF state token (JWT)
            ecosystem_id: Ecosystem ID for config lookup
            additional_scopes: Additional OAuth scopes
            
        Returns:
            Authorization URL
        """
        config = self.get_provider_config(provider_name, ecosystem_id)
        if not config:
            raise ValueError(f"OAuth provider '{provider_name}' not configured")
        
        metadata = PROVIDER_METADATA.get(provider_name)
        if not metadata:
            raise ValueError(f"Unknown OAuth provider: {provider_name}")
        
        # Merge scopes
        scopes = list(config.scopes) if config.scopes else metadata["scopes"]
        if additional_scopes:
            scopes.extend(additional_scopes)
        
        # Get client secret (decrypted)
        client_secret = self.get_client_secret_decrypted(config)
        
        # Create OAuth2 session
        oauth = OAuth2Session(
            client_id=config.client_id,
            client_secret=client_secret,
            scope=scopes,
            redirect_uri=redirect_uri
        )
        
        # Build authorization URL
        # Authlib's OAuth2Session uses create_authorization_url(). Some older patterns use
        # authorization_url() (requests-oauthlib). Support both to avoid runtime failures.
        if hasattr(oauth, "create_authorization_url"):
            auth_url, _ = oauth.create_authorization_url(
                metadata["authorization_endpoint"],
                state=state,
            )
        elif hasattr(oauth, "authorization_url"):
            auth_url, _ = oauth.authorization_url(  # type: ignore[attr-defined]
                metadata["authorization_endpoint"],
                state=state,
            )
        else:
            raise AttributeError("OAuth2Session missing create_authorization_url/authorization_url")
        
        return auth_url
    
    def exchange_code_for_tokens(
        self,
        provider_name: str,
        code: str,
        redirect_uri: str,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Exchange authorization code for access token and ID token.
        
        Args:
            provider_name: Provider name
            code: Authorization code from callback
            redirect_uri: OAuth redirect URI (must match)
            ecosystem_id: Ecosystem ID for config lookup
            
        Returns:
            Dict with access_token, id_token, refresh_token, etc.
        """
        config = self.get_provider_config(provider_name, ecosystem_id)
        if not config:
            raise ValueError(f"OAuth provider '{provider_name}' not configured")
        
        metadata = PROVIDER_METADATA.get(provider_name)
        if not metadata:
            raise ValueError(f"Unknown OAuth provider: {provider_name}")
        
        # Get client secret (decrypted)
        client_secret = self.get_client_secret_decrypted(config)
        
        # Create OAuth2 session
        oauth = OAuth2Session(
            client_id=config.client_id,
            client_secret=client_secret,
            redirect_uri=redirect_uri
        )
        
        # Exchange code for tokens
        token_response = oauth.fetch_token(
            metadata["token_endpoint"],
            code=code,
            method="POST"
        )
        
        return token_response
    
    def get_user_info(
        self,
        provider_name: str,
        access_token: str,
        id_token: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Get user information from OAuth provider.
        
        Args:
            provider_name: Provider name
            access_token: OAuth access token
            id_token: OIDC ID token (optional, used for Apple)
            
        Returns:
            User info dict with email, name, sub (provider user ID), etc.
        """
        metadata = PROVIDER_METADATA.get(provider_name)
        if not metadata:
            raise ValueError(f"Unknown OAuth provider: {provider_name}")
        
        # Apple uses ID token for user info (no userinfo endpoint)
        if provider_name == "apple" and id_token:
            try:
                import jwt
                # Decode ID token (no verification needed for user info extraction)
                # In production, verify signature with Apple's public keys
                decoded = jwt.decode(id_token, options={"verify_signature": False})
                return {
                    "sub": decoded.get("sub"),
                    "email": decoded.get("email"),
                    "email_verified": decoded.get("email_verified", False),
                    "name": decoded.get("name", {}).get("fullName") if isinstance(decoded.get("name"), dict) else None,
                    "picture": None,  # Apple doesn't provide profile pictures
                }
            except Exception as e:
                logger.error(f"Failed to decode Apple ID token: {e}")
                raise ValueError(f"Invalid Apple ID token: {e}")
        
        # Google and Microsoft: use userinfo endpoint
        if metadata["userinfo_endpoint"]:
            oauth = OAuth2Session(token={"access_token": access_token})
            userinfo = oauth.get(metadata["userinfo_endpoint"]).json()
            return userinfo
        
        raise ValueError(f"No userinfo endpoint for provider: {provider_name}")
    
    def find_or_create_user_from_oauth(
        self,
        provider_name: str,
        provider_user_id: str,
        email: str,
        name: Optional[str] = None,
        email_verified: bool = True,
        picture_url: Optional[str] = None
    ) -> Tuple[User, bool]:
        """
        Find existing user or create new user from OAuth info.

        Args:
            provider_name: OAuth provider name
            provider_user_id: Provider's user ID (sub claim)
            email: User email from OAuth provider
            name: User's full name (optional)
            email_verified: Whether email is verified by provider
            picture_url: Profile picture URL from OAuth provider (optional)

        Returns:
            Tuple of (User, is_new_user)
        """
        # Normalize email for stable matching (SSO providers sometimes vary casing/whitespace).
        email = (email or "").strip()
        email_norm = email.lower()
        sub_fp = _oauth_subject_fingerprint(provider_user_id)

        # First, try to find user by OAuth provider + provider_user_id
        user = self.db.query(User).filter(
            User.oauth_provider == provider_name,
            User.oauth_provider_id == provider_user_id
        ).first()
        
        if user:
            # IMPORTANT:
            # If this OAuth identity was previously linked to a different user row (common after reseeds,
            # email changes, or partial resets), we must prefer the canonical user row found by email.
            #
            # Otherwise: SSO will *always* return the old linked row and never reach the seeded user,
            # even if the seeded user exists and is_superuser=True.
            if email_norm:
                canonical = (
                    self.db.query(User)
                    .filter(sa.func.lower(sa.func.trim(User.email)) == email_norm)
                    .first()
                )
                if canonical and canonical.id != user.id:
                    try:
                        logger.warning(
                            "SSO oauth relink needed: provider=%s sub_fp=%s email_norm=%s from_user_id=%s from_email=%s "
                            "from_is_superuser=%s to_user_id=%s to_email=%s to_is_superuser=%s",
                            provider_name,
                            sub_fp,
                            email_norm,
                            getattr(user, "id", None),
                            getattr(user, "email", None),
                            bool(getattr(user, "is_superuser", False)),
                            getattr(canonical, "id", None),
                            getattr(canonical, "email", None),
                            bool(getattr(canonical, "is_superuser", False)),
                        )
                    except Exception:
                        pass
                    # Avoid clobbering an account already linked to a different provider.
                    if canonical.oauth_provider and canonical.oauth_provider != provider_name:
                        raise ValueError(
                            f"User '{canonical.email}' is already linked to provider '{canonical.oauth_provider}', "
                            f"cannot re-link '{provider_name}'."
                        )
                    # Avoid ambiguous duplicate links.
                    other = (
                        self.db.query(User)
                        .filter(
                            User.oauth_provider == provider_name,
                            User.oauth_provider_id == provider_user_id,
                            User.id != user.id,
                            User.id != canonical.id,
                        )
                        .first()
                    )
                    if other:
                        raise ValueError(
                            f"OAuth identity '{provider_name}:{provider_user_id}' is already linked to another user."
                        )

                    # Move the OAuth linkage to the canonical user.
                    canonical.oauth_provider = provider_name
                    canonical.oauth_provider_id = provider_user_id
                    canonical.oauth_provider_email = email_norm
                    canonical.oauth_linked_at = datetime.now(timezone.utc)

                    # Clear linkage from the old row to satisfy uq_user_oauth_provider.
                    user.oauth_provider = None
                    user.oauth_provider_id = None
                    user.oauth_provider_email = None
                    user.oauth_linked_at = None

                    # Best-effort: keep the canonical email normalized.
                    canonical.email = email_norm

                    # Track login on canonical user (this is the effective principal).
                    canonical.last_login_at = datetime.now(timezone.utc)
                    canonical.login_count = (canonical.login_count or 0) + 1
                    self.db.commit()
                    try:
                        logger.info(
                            "SSO oauth relink committed: provider=%s sub_fp=%s canonical_user_id=%s canonical_email=%s",
                            provider_name,
                            sub_fp,
                            getattr(canonical, "id", None),
                            getattr(canonical, "email", None),
                        )
                    except Exception:
                        pass
                    return canonical, False

            # Keep email fields consistent when providers report casing changes or the account email changed.
            # This helps reset+seed workflows converge even if an OAuth login happened before seeding.
            try:
                current_email = (user.email or "").strip().lower()
                if email_norm and current_email and current_email != email_norm:
                    # Only update if the new email isn't already taken (email is unique).
                    clash = (
                        self.db.query(User)
                        .filter(sa.func.lower(sa.func.trim(User.email)) == email_norm, User.id != user.id)
                        .first()
                    )
                    if not clash:
                        user.email = email_norm
                if email_norm and (user.oauth_provider_email or "").strip().lower() != email_norm:
                    user.oauth_provider_email = email_norm
            except Exception:
                # Best-effort only; don't block login for a metadata sync issue.
                pass

            # Update last login
            user.last_login_at = datetime.now(timezone.utc)
            user.login_count = (user.login_count or 0) + 1
            self.db.commit()
            return user, False
        
        # If not found, check if user exists by email (match-by-email auto-linking).
        #
        # Production requirement: allow seeded (or pre-created) users to sign in via Google
        # by matching on email and auto-linking the OAuth identity, instead of routing to
        # the not-yet-implemented linking endpoint.
        existing_user = (
            self.db.query(User)
            .filter(sa.func.lower(sa.func.trim(User.email)) == email_norm)
            .first()
        )
        if existing_user:
            try:
                logger.info(
                    "SSO match-by-email: provider=%s sub_fp=%s email_norm=%s user_id=%s is_superuser=%s",
                    provider_name,
                    sub_fp,
                    email_norm,
                    getattr(existing_user, "id", None),
                    bool(getattr(existing_user, "is_superuser", False)),
                )
            except Exception:
                pass
            # Safety: avoid clobbering an already-linked account or creating ambiguous links.
            if existing_user.oauth_provider and existing_user.oauth_provider != provider_name:
                raise ValueError(
                    f"User '{email}' is already linked to provider '{existing_user.oauth_provider}', "
                    f"cannot auto-link '{provider_name}'."
                )

            if existing_user.oauth_provider == provider_name:
                # Already linked to this provider: ensure subject matches or populate missing subject.
                if existing_user.oauth_provider_id and existing_user.oauth_provider_id != provider_user_id:
                    raise ValueError(
                        f"User '{email}' is already linked to '{provider_name}' with a different provider user id."
                    )
                if not existing_user.oauth_provider_id:
                    # Populate missing subject
                    other = self.db.query(User).filter(
                        User.oauth_provider == provider_name,
                        User.oauth_provider_id == provider_user_id,
                        User.id != existing_user.id,
                    ).first()
                    if other:
                        raise ValueError(
                            f"OAuth identity '{provider_name}:{provider_user_id}' is already linked to another user."
                        )
                    existing_user.oauth_provider_id = provider_user_id
            else:
                # Not linked yet: link by email.
                other = self.db.query(User).filter(
                    User.oauth_provider == provider_name,
                    User.oauth_provider_id == provider_user_id,
                    User.id != existing_user.id,
                ).first()
                if other:
                    raise ValueError(
                        f"OAuth identity '{provider_name}:{provider_user_id}' is already linked to another user."
                    )

                existing_user.oauth_provider = provider_name
                existing_user.oauth_provider_id = provider_user_id
                existing_user.oauth_provider_email = email_norm
                existing_user.oauth_linked_at = datetime.now(timezone.utc)

            # Update login tracking
            existing_user.last_login_at = datetime.now(timezone.utc)
            existing_user.login_count = (existing_user.login_count or 0) + 1
            self.db.commit()
            return existing_user, False

        # Creation gate: auto-provisioning a brand-new account via OAuth is a
        # form of self-signup, so it honors the same ``public_signup_enabled``
        # flag as POST /auth/register. When public signup is closed (launch
        # lockdown), refuse to mint a new user — EXISTING users still sign in,
        # they returned above via subject- or email-match. Default False is the
        # secure/restrictive default, matching the register endpoint.
        from modules.cascading_config import CascadingConfigManager
        from modules.constants import ADMIN_ECOSYSTEM_ID

        signup_flags, _, _ = CascadingConfigManager(self.db).get_feature_flags(
            ADMIN_ECOSYSTEM_ID
        )
        if not signup_flags.get("registration", {}).get("public_signup_enabled", False):
            raise ValueError(
                "New-user registration is disabled. An existing account is "
                "required to sign in with this provider."
            )

        # Create new user
        from slugify import slugify
        
        # Generate username from email
        username = email.split('@')[0]
        counter = 1
        original_username = username
        while self.db.query(User).filter(User.username == username).first():
            username = f"{original_username}{counter}"
            counter += 1
        
        # Parse name if provided
        first_name = None
        last_name = None
        if name:
            name_parts = name.split(' ', 1)
            first_name = name_parts[0]
            if len(name_parts) > 1:
                last_name = name_parts[1]
        
        user = User(
            email=email_norm,
            username=username,
            first_name=first_name,
            last_name=last_name,
            avatar_url=picture_url,  # Profile picture from OAuth provider
            hashed_password=None,  # OAuth users don't have passwords
            oauth_provider=provider_name,
            oauth_provider_id=provider_user_id,
            oauth_provider_email=email_norm,
            oauth_linked_at=datetime.now(timezone.utc),
            is_active=True,
            is_superuser=False,
            timezone="UTC",
            language_preference="en",
            ui_theme="light",
            notification_preferences={
                "email_notifications": True,
                "push_notifications": True,
                "task_updates": True
            },
            privacy_settings={
                "profile_public": False,
                "show_online_status": False,
                "activity_visible": False,
                "data_analytics": True
            },
            login_count=1,
            last_login_at=datetime.now(timezone.utc)
        )
        
        self.db.add(user)
        self.db.commit()
        self.db.refresh(user)
        
        logger.info(f"Created new user from OAuth: {user.email} (provider: {provider_name})")
        
        return user, True


