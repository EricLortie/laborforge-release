"""
VM Bootstrap Service.

Handles secure token generation and consumption for VM bootstrap.
Tokens are one-time use and cryptographically signed.

Security Features:
- HMAC-SHA256 signed tokens with full-length signatures
- One-time use with consumption tracking
- Rate limiting on creation and validation
- Failed attempt logging for security monitoring
- Per-ecosystem token limits
- Timing-safe comparison for all checks
"""

import hashlib
import hmac
import json
import logging
import secrets
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session
from sqlalchemy import func

from modules.cascading_config import CascadingConfigManager
from modules.models import VMBootstrapToken, VMInstance, Ecosystem

logger = logging.getLogger(__name__)

# Token constants
TOKEN_PREFIX = "lf_vm_"
TOKEN_LENGTH = 32  # bytes (256 bits of entropy)
SIGNATURE_LENGTH = 32  # Full SHA256 signature (64 hex chars)
DEFAULT_TOKEN_EXPIRY_MINUTES = 30
DEFAULT_CONTROL_MODE = "supervised"
DEFAULT_ALLOWED_ACTIONS = ["screenshot", "click", "type", "scroll", "key", "wait"]

# Security limits
MAX_ACTIVE_TOKENS_PER_ECOSYSTEM = 100  # Prevent token flooding
MAX_TOKENS_PER_VM = 5  # Max active tokens per VM
MAX_VALIDATION_ATTEMPTS_PER_MINUTE = 10  # Rate limit per IP
MAX_CREATION_ATTEMPTS_PER_MINUTE = 5  # Rate limit per ecosystem

# In-memory rate limiting (simple, per-process)
# For production, use Redis or similar
_rate_limit_lock = Lock()
_validation_attempts: Dict[str, List[float]] = defaultdict(list)
_creation_attempts: Dict[int, List[float]] = defaultdict(list)


@dataclass
class BootstrapTokenResult:
    """Result of bootstrap token creation."""
    success: bool
    token_id: Optional[str] = None
    raw_token: Optional[str] = None  # Only returned on creation
    expires_at: Optional[datetime] = None
    error: Optional[str] = None
    bootstrap_url: Optional[str] = None


@dataclass
class TokenValidationResult:
    """Result of token validation/consumption."""
    valid: bool
    token_id: Optional[str] = None
    ecosystem_id: Optional[int] = None
    vm_instance_id: Optional[int] = None
    control_mode: Optional[str] = None
    allowed_agents: Optional[List[str]] = None
    allowed_actions: Optional[List[str]] = None
    extra_data: Optional[Dict[str, Any]] = None
    error: Optional[str] = None


class VMBootstrapService:
    """
    Service for managing VM bootstrap tokens.

    Bootstrap tokens are one-time use tokens that VMs use to connect
    to the LaborForge platform and establish computer control sessions.
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        signing_secret: Optional[str] = None,
    ):
        """
        Initialize the bootstrap service.

        Args:
            db: Database session
            ecosystem_id: Ecosystem for multi-tenant isolation
            signing_secret: Secret for HMAC signing. If not provided,
                           fetched from cascading config or env.
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self._signing_secret = signing_secret
        self._config_manager = None

    def _check_creation_rate_limit(self) -> bool:
        """Check if token creation is rate limited."""
        with _rate_limit_lock:
            now = time.time()
            cutoff = now - 60  # 1 minute window

            # Clean old entries
            _creation_attempts[self.ecosystem_id] = [
                t for t in _creation_attempts[self.ecosystem_id] if t > cutoff
            ]

            if len(_creation_attempts[self.ecosystem_id]) >= MAX_CREATION_ATTEMPTS_PER_MINUTE:
                return False

            _creation_attempts[self.ecosystem_id].append(now)
            return True

    def _check_validation_rate_limit(self, client_ip: str) -> bool:
        """Check if token validation is rate limited for this IP."""
        if not client_ip:
            return True  # Allow if no IP (internal calls)

        with _rate_limit_lock:
            now = time.time()
            cutoff = now - 60  # 1 minute window

            # Clean old entries
            _validation_attempts[client_ip] = [
                t for t in _validation_attempts[client_ip] if t > cutoff
            ]

            if len(_validation_attempts[client_ip]) >= MAX_VALIDATION_ATTEMPTS_PER_MINUTE:
                return False

            _validation_attempts[client_ip].append(now)
            return True

    def _check_token_limits(self, vm_instance_id: Optional[int] = None) -> Optional[str]:
        """Check if token creation would exceed limits."""
        # Check ecosystem limit
        active_count = self.db.query(func.count(VMBootstrapToken.id)).filter(
            VMBootstrapToken.ecosystem_id == self.ecosystem_id,
            VMBootstrapToken.consumed == False,  # noqa: E712
            VMBootstrapToken.expires_at > datetime.now(timezone.utc),
        ).scalar()

        if active_count >= MAX_ACTIVE_TOKENS_PER_ECOSYSTEM:
            return f"Maximum active tokens ({MAX_ACTIVE_TOKENS_PER_ECOSYSTEM}) reached for ecosystem"

        # Check per-VM limit if applicable
        if vm_instance_id:
            vm_token_count = self.db.query(func.count(VMBootstrapToken.id)).filter(
                VMBootstrapToken.vm_instance_id == vm_instance_id,
                VMBootstrapToken.consumed == False,  # noqa: E712
                VMBootstrapToken.expires_at > datetime.now(timezone.utc),
            ).scalar()

            if vm_token_count >= MAX_TOKENS_PER_VM:
                return f"Maximum active tokens ({MAX_TOKENS_PER_VM}) reached for this VM"

        return None  # No limit exceeded

    @property
    def signing_secret(self) -> str:
        """Get signing secret from config or environment."""
        if self._signing_secret:
            return self._signing_secret

        # Try cascading config
        try:
            if self._config_manager is None:
                self._config_manager = CascadingConfigManager(self.db)

            settings = self._config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
            vm_settings = settings.get("vm_provisioning", {})
            secret = vm_settings.get("bootstrap_signing_secret")
            if secret:
                return secret
        except Exception as e:
            logger.debug(f"Could not get signing secret from config: {e}")

        # Fall back to environment or generate deterministic secret
        import os
        secret = os.environ.get("LABORFORGE_VM_BOOTSTRAP_SECRET")
        if secret:
            return secret

        # Check for SECRET_KEY, fail fast in production if not set
        secret = os.environ.get("SECRET_KEY")
        if not secret:
            environment = os.environ.get("ENVIRONMENT", "development").lower()
            if environment == "production":
                raise RuntimeError(
                    "SECURITY: LABORFORGE_VM_BOOTSTRAP_SECRET or SECRET_KEY must be set in production. "
                    "Generate a secure secret with: python -c \"import secrets; print(secrets.token_urlsafe(32))\""
                )
            logger.warning("Using default VM bootstrap secret - DO NOT USE IN PRODUCTION")
            secret = "laborforge-default-dev-secret"
        return f"vm-bootstrap-{secret}"

    def create_token(
        self,
        requested_by: str,
        vm_instance_id: Optional[int] = None,
        control_mode: Optional[str] = None,
        allowed_agents: Optional[List[str]] = None,
        allowed_actions: Optional[List[str]] = None,
        expiry_minutes: Optional[int] = None,
        extra_data: Optional[Dict[str, Any]] = None,
    ) -> BootstrapTokenResult:
        """
        Create a new bootstrap token.

        Args:
            requested_by: Who requested the token ("agent:slug" or "user:id")
            vm_instance_id: Optional VM instance this token is for
            control_mode: Control mode (supervised, auto_approve, per_action)
            allowed_agents: List of agent slugs allowed to control the VM
            allowed_actions: List of allowed computer control actions
            expiry_minutes: Minutes until token expires
            extra_data: Additional metadata to include

        Returns:
            BootstrapTokenResult with token details or error
        """
        try:
            # Security: Check rate limit
            if not self._check_creation_rate_limit():
                logger.warning(
                    f"[SECURITY] Token creation rate limit exceeded for ecosystem {self.ecosystem_id}, "
                    f"requested_by={requested_by}"
                )
                return BootstrapTokenResult(
                    success=False,
                    error="Rate limit exceeded. Please wait before creating more tokens."
                )

            # Security: Check token limits
            limit_error = self._check_token_limits(vm_instance_id)
            if limit_error:
                logger.warning(
                    f"[SECURITY] Token limit exceeded for ecosystem {self.ecosystem_id}: {limit_error}"
                )
                return BootstrapTokenResult(
                    success=False,
                    error=limit_error
                )

            # Security: Validate control_mode
            valid_control_modes = {"supervised", "auto_approve", "per_action"}
            if control_mode and control_mode not in valid_control_modes:
                return BootstrapTokenResult(
                    success=False,
                    error=f"Invalid control_mode. Must be one of: {valid_control_modes}"
                )

            # Security: Validate allowed_actions
            valid_actions = {"screenshot", "click", "type", "scroll", "key", "wait", "mouse_move", "drag"}
            if allowed_actions:
                invalid_actions = set(allowed_actions) - valid_actions
                if invalid_actions:
                    return BootstrapTokenResult(
                        success=False,
                        error=f"Invalid actions: {invalid_actions}. Valid: {valid_actions}"
                    )

            # Verify ecosystem exists
            ecosystem = self.db.query(Ecosystem).filter(
                Ecosystem.id == self.ecosystem_id
            ).first()
            if not ecosystem:
                return BootstrapTokenResult(
                    success=False,
                    error=f"Ecosystem {self.ecosystem_id} not found"
                )

            # Verify VM instance if provided
            if vm_instance_id:
                vm_instance = self.db.query(VMInstance).filter(
                    VMInstance.id == vm_instance_id,
                    VMInstance.ecosystem_id == self.ecosystem_id,
                ).first()
                if not vm_instance:
                    return BootstrapTokenResult(
                        success=False,
                        error=f"VM instance {vm_instance_id} not found in ecosystem"
                    )

            # Generate token components
            token_id = f"vmtok_{secrets.token_urlsafe(16)}"
            raw_secret = secrets.token_urlsafe(TOKEN_LENGTH)

            # Create signed token
            raw_token = self._sign_token(token_id, raw_secret)
            token_hash = self._hash_token(raw_token)

            # Determine expiry
            if expiry_minutes is None:
                expiry_minutes = self._get_default_expiry()
            expires_at = datetime.now(timezone.utc) + timedelta(minutes=expiry_minutes)

            # Apply defaults
            if control_mode is None:
                control_mode = self._get_default_control_mode()
            if allowed_actions is None:
                allowed_actions = self._get_default_allowed_actions()
            if allowed_agents is None:
                allowed_agents = []

            # Create token record
            token = VMBootstrapToken(
                token_id=token_id,
                token_hash=token_hash,
                ecosystem_id=self.ecosystem_id,
                vm_instance_id=vm_instance_id,
                requested_by=requested_by,
                control_mode=control_mode,
                allowed_agents=allowed_agents,
                allowed_actions=allowed_actions,
                expires_at=expires_at,
                extra_data=extra_data or {},
            )

            self.db.add(token)
            self.db.commit()

            # Generate bootstrap URL
            bootstrap_url = self._generate_bootstrap_url(raw_token, ecosystem.slug)

            logger.info(
                f"Created bootstrap token {token_id} for {requested_by} "
                f"in ecosystem {self.ecosystem_id}, expires {expires_at}"
            )

            return BootstrapTokenResult(
                success=True,
                token_id=token_id,
                raw_token=raw_token,
                expires_at=expires_at,
                bootstrap_url=bootstrap_url,
            )

        except Exception as e:
            logger.error(f"Failed to create bootstrap token: {e}")
            self.db.rollback()
            return BootstrapTokenResult(
                success=False,
                error=str(e)
            )

    def validate_token(
        self,
        raw_token: str,
        consume: bool = False,
        client_ip: Optional[str] = None,
    ) -> TokenValidationResult:
        """
        Validate a bootstrap token.

        Args:
            raw_token: The raw token string to validate
            consume: If True, mark the token as consumed
            client_ip: IP address of the client (for logging)

        Returns:
            TokenValidationResult with token data or error
        """
        try:
            # Security: Check rate limit
            if not self._check_validation_rate_limit(client_ip or "unknown"):
                logger.warning(
                    f"[SECURITY] Token validation rate limit exceeded for IP {client_ip}"
                )
                return TokenValidationResult(
                    valid=False,
                    error="Rate limit exceeded. Please wait before retrying."
                )

            # Security: Basic input validation
            if not raw_token or len(raw_token) > 500:
                logger.warning(f"[SECURITY] Invalid token length from IP {client_ip}")
                return TokenValidationResult(
                    valid=False,
                    error="Invalid token format"
                )

            # Extract token_id from signed token
            token_id = self._extract_token_id(raw_token)
            if not token_id:
                logger.warning(f"[SECURITY] Failed to extract token_id from IP {client_ip}")
                return TokenValidationResult(
                    valid=False,
                    error="Invalid token format"
                )

            # Find token record
            token = self.db.query(VMBootstrapToken).filter(
                VMBootstrapToken.token_id == token_id
            ).first()

            if not token:
                logger.warning(
                    f"[SECURITY] Token not found: {token_id[:20]}... from IP {client_ip}"
                )
                return TokenValidationResult(
                    valid=False,
                    error="Token not found"
                )

            # Check if already consumed
            if token.consumed:
                logger.warning(
                    f"[SECURITY] Attempt to reuse consumed token {token_id} from IP {client_ip}"
                )
                return TokenValidationResult(
                    valid=False,
                    token_id=token_id,
                    error="Token already consumed"
                )

            # Check expiration
            if token.expires_at < datetime.now(timezone.utc):
                logger.info(f"[SECURITY] Expired token {token_id} from IP {client_ip}")
                return TokenValidationResult(
                    valid=False,
                    token_id=token_id,
                    error="Token expired"
                )

            # Verify signature (constant-time comparison)
            expected_hash = self._hash_token(raw_token)
            if not hmac.compare_digest(token.token_hash, expected_hash):
                logger.warning(
                    f"[SECURITY] Invalid signature for token {token_id} from IP {client_ip}"
                )
                return TokenValidationResult(
                    valid=False,
                    token_id=token_id,
                    error="Invalid token signature"
                )

            # Consume if requested
            if consume:
                token.consumed = True
                token.consumed_at = datetime.now(timezone.utc)
                token.consumed_by_ip = client_ip
                self.db.commit()
                logger.info(
                    f"[SECURITY] Consumed bootstrap token {token_id} from IP {client_ip}, "
                    f"ecosystem={token.ecosystem_id}, vm={token.vm_instance_id}"
                )

            return TokenValidationResult(
                valid=True,
                token_id=token_id,
                ecosystem_id=token.ecosystem_id,
                vm_instance_id=token.vm_instance_id,
                control_mode=token.control_mode,
                allowed_agents=token.allowed_agents,
                allowed_actions=token.allowed_actions,
                extra_data=token.extra_data,
            )

        except Exception as e:
            logger.error(f"Failed to validate bootstrap token: {e}")
            return TokenValidationResult(
                valid=False,
                error=str(e)
            )

    def consume_token(
        self,
        raw_token: str,
        client_ip: Optional[str] = None,
    ) -> TokenValidationResult:
        """
        Validate and consume a bootstrap token in one operation.

        Args:
            raw_token: The raw token string
            client_ip: IP address of the client

        Returns:
            TokenValidationResult with token data or error
        """
        return self.validate_token(raw_token, consume=True, client_ip=client_ip)

    def revoke_token(self, token_id: str) -> bool:
        """
        Revoke an unconsumed token.

        Args:
            token_id: The token ID to revoke

        Returns:
            True if revoked, False if not found or already consumed
        """
        try:
            token = self.db.query(VMBootstrapToken).filter(
                VMBootstrapToken.token_id == token_id,
                VMBootstrapToken.ecosystem_id == self.ecosystem_id,
            ).first()

            if not token:
                return False

            if token.consumed:
                logger.warning(f"Cannot revoke already consumed token {token_id}")
                return False

            # Mark as consumed with revocation flag
            token.consumed = True
            token.consumed_at = datetime.now(timezone.utc)
            token.extra_data = {**token.extra_data, "revoked": True}
            self.db.commit()

            logger.info(f"Revoked bootstrap token {token_id}")
            return True

        except Exception as e:
            logger.error(f"Failed to revoke token {token_id}: {e}")
            self.db.rollback()
            return False

    def list_active_tokens(
        self,
        vm_instance_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """
        List active (unconsumed, unexpired) tokens.

        Args:
            vm_instance_id: Optional filter by VM instance

        Returns:
            List of token info dicts (without sensitive data)
        """
        query = self.db.query(VMBootstrapToken).filter(
            VMBootstrapToken.ecosystem_id == self.ecosystem_id,
            VMBootstrapToken.consumed == False,  # noqa: E712
            VMBootstrapToken.expires_at > datetime.now(timezone.utc),
        )

        if vm_instance_id:
            query = query.filter(VMBootstrapToken.vm_instance_id == vm_instance_id)

        tokens = query.all()

        return [
            {
                "token_id": t.token_id,
                "vm_instance_id": t.vm_instance_id,
                "requested_by": t.requested_by,
                "control_mode": t.control_mode,
                "expires_at": t.expires_at.isoformat(),
                "created_at": t.created_at.isoformat(),
            }
            for t in tokens
        ]

    def cleanup_expired_tokens(self) -> int:
        """
        Delete expired tokens.

        Returns:
            Number of tokens deleted
        """
        try:
            # Delete tokens expired more than 24 hours ago
            cutoff = datetime.now(timezone.utc) - timedelta(hours=24)

            result = self.db.query(VMBootstrapToken).filter(
                VMBootstrapToken.expires_at < cutoff,
            ).delete(synchronize_session=False)

            self.db.commit()

            if result > 0:
                logger.info(f"Cleaned up {result} expired bootstrap tokens")

            return result

        except Exception as e:
            logger.error(f"Failed to cleanup expired tokens: {e}")
            self.db.rollback()
            return 0

    def _sign_token(self, token_id: str, secret_part: str) -> str:
        """Create a signed token string with full HMAC-SHA256 signature."""
        payload = f"{token_id}:{secret_part}"
        signature = hmac.new(
            self.signing_secret.encode(),
            payload.encode(),
            hashlib.sha256
        ).hexdigest()  # Full 64-character signature for 256-bit security

        return f"{TOKEN_PREFIX}{token_id}.{secret_part}.{signature}"

    def _hash_token(self, raw_token: str) -> str:
        """Create a hash of the full token for storage."""
        return hashlib.sha256(
            f"{raw_token}:{self.signing_secret}".encode()
        ).hexdigest()

    def _extract_token_id(self, raw_token: str) -> Optional[str]:
        """Extract token_id from a signed token string."""
        if not raw_token.startswith(TOKEN_PREFIX):
            return None

        try:
            # Format: lf_vm_<token_id>.<secret>.<signature>
            parts = raw_token[len(TOKEN_PREFIX):].split(".")
            if len(parts) != 3:
                return None
            return parts[0]
        except Exception:
            return None

    def _generate_bootstrap_url(self, raw_token: str, ecosystem_slug: str) -> str:
        """Generate the bootstrap command/URL for the VM."""
        import os

        platform_url = os.environ.get(
            "LABORFORGE_PLATFORM_URL",
            "http://localhost:8000"
        )

        # The CLI command the VM should run
        return f"lf computer connect --token {raw_token} --platform {platform_url}"

    def _get_default_expiry(self) -> int:
        """Get default token expiry from config."""
        try:
            if self._config_manager is None:
                self._config_manager = CascadingConfigManager(self.db)

            settings = self._config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
            vm_settings = settings.get("vm_provisioning", {})
            return vm_settings.get("bootstrap_token_expiry_minutes", DEFAULT_TOKEN_EXPIRY_MINUTES)
        except Exception:
            return DEFAULT_TOKEN_EXPIRY_MINUTES

    def _get_default_control_mode(self) -> str:
        """Get default control mode from config."""
        try:
            if self._config_manager is None:
                self._config_manager = CascadingConfigManager(self.db)

            settings = self._config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
            vm_settings = settings.get("vm_provisioning", {})
            return vm_settings.get("default_control_mode", DEFAULT_CONTROL_MODE)
        except Exception:
            return DEFAULT_CONTROL_MODE

    def _get_default_allowed_actions(self) -> List[str]:
        """Get default allowed actions from config."""
        try:
            if self._config_manager is None:
                self._config_manager = CascadingConfigManager(self.db)

            settings = self._config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
            vm_settings = settings.get("vm_provisioning", {})
            return vm_settings.get("default_allowed_actions", DEFAULT_ALLOWED_ACTIONS)
        except Exception:
            return DEFAULT_ALLOWED_ACTIONS
