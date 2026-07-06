"""
Credential Rotation Service

Manages automatic and manual rotation of provider API keys and credentials.
Extends the MCP rotation pattern to all credential types (OpenAI, Anthropic, etc.).

Features:
- Scheduled automatic rotation based on policy
- Manual rotation with old key retention during grace period
- Pre-rotation alerts via diagnostic events
- Rotation audit trail
- Validation before rotation commits
- Automatic rollback on validation failure

Usage:
    from modules.services.credential_rotation_service import CredentialRotationService

    service = CredentialRotationService(db, ecosystem_id)

    # Check rotation status
    status = service.check_rotation_needed("openai")

    # Rotate a credential
    result = service.rotate_credential("openai", new_key="sk-...", rotated_by="admin")

    # Get rotation history
    history = service.get_rotation_history(provider="openai")
"""
from __future__ import annotations

import hashlib
import logging
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from modules.models import EcosystemSecret, EcosystemAPIKey, ProviderModel

logger = logging.getLogger(__name__)


class RotationPolicy(str, Enum):
    """Credential rotation policy types."""
    MANUAL = "manual"        # Only rotate when manually triggered
    MONTHLY = "monthly"      # Rotate every 30 days
    QUARTERLY = "quarterly"  # Rotate every 90 days
    BIANNUAL = "biannual"    # Rotate every 180 days
    ANNUAL = "annual"        # Rotate every 365 days
    CUSTOM = "custom"        # Custom rotation interval


class RotationStatus(str, Enum):
    """Status of a rotation operation."""
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    ROLLED_BACK = "rolled_back"


class AlertLevel(str, Enum):
    """Alert level for rotation warnings."""
    NONE = "none"
    INFO = "info"
    WARNING = "warning"
    URGENT = "urgent"
    EXPIRED = "expired"


@dataclass
class RotationConfig:
    """Configuration for credential rotation."""
    policy: RotationPolicy = RotationPolicy.QUARTERLY
    custom_days: Optional[int] = None
    grace_period_days: int = 7
    alert_days_before: int = 14
    auto_rotate: bool = False
    require_approval: bool = True
    validate_before_commit: bool = True

    @property
    def rotation_interval_days(self) -> Optional[int]:
        intervals = {
            RotationPolicy.MANUAL: None,
            RotationPolicy.MONTHLY: 30,
            RotationPolicy.QUARTERLY: 90,
            RotationPolicy.BIANNUAL: 180,
            RotationPolicy.ANNUAL: 365,
            RotationPolicy.CUSTOM: self.custom_days,
        }
        return intervals.get(self.policy)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "policy": self.policy.value,
            "custom_days": self.custom_days,
            "grace_period_days": self.grace_period_days,
            "alert_days_before": self.alert_days_before,
            "auto_rotate": self.auto_rotate,
            "require_approval": self.require_approval,
            "validate_before_commit": self.validate_before_commit,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "RotationConfig":
        return cls(
            policy=RotationPolicy(data.get("policy", "quarterly")),
            custom_days=data.get("custom_days"),
            grace_period_days=data.get("grace_period_days", 7),
            alert_days_before=data.get("alert_days_before", 14),
            auto_rotate=data.get("auto_rotate", False),
            require_approval=data.get("require_approval", True),
            validate_before_commit=data.get("validate_before_commit", True),
        )


@dataclass
class RotationRecord:
    """Record of a credential rotation event."""
    provider: str
    ecosystem_id: int
    status: RotationStatus
    rotated_at: datetime
    rotated_by: Optional[str] = None
    old_key_hash: Optional[str] = None
    new_key_hash: Optional[str] = None
    grace_period_ends: Optional[datetime] = None
    error: Optional[str] = None
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "provider": self.provider,
            "ecosystem_id": self.ecosystem_id,
            "status": self.status.value,
            "rotated_at": self.rotated_at.isoformat(),
            "rotated_by": self.rotated_by,
            "old_key_hash": self.old_key_hash,
            "new_key_hash": self.new_key_hash,
            "grace_period_ends": self.grace_period_ends.isoformat() if self.grace_period_ends else None,
            "error": self.error,
            "details": self.details,
        }


@dataclass
class RotationStatus:
    """Current rotation status for a credential."""
    provider: str
    ecosystem_id: int
    needs_rotation: bool
    alert_level: AlertLevel
    days_until_rotation: Optional[int]
    last_rotated: Optional[datetime]
    last_rotated_by: Optional[str]
    rotation_config: RotationConfig
    message: str


class CredentialRotationService:
    """
    Manages credential rotation for provider API keys.

    Stores rotation config in EcosystemSecret.secret_metadata under:
    {
        "rotation": {
            "config": {...},
            "last_rotated": "2024-01-15T00:00:00Z",
            "last_rotated_by": "admin",
            "history": [...],  # Last 10 rotations
        }
    }
    """

    # Default rotation configs per provider type
    DEFAULT_CONFIGS = {
        "openai": RotationConfig(policy=RotationPolicy.QUARTERLY),
        "anthropic": RotationConfig(policy=RotationPolicy.QUARTERLY),
        "google": RotationConfig(policy=RotationPolicy.BIANNUAL),
        "openrouter": RotationConfig(policy=RotationPolicy.QUARTERLY),
        "azure": RotationConfig(policy=RotationPolicy.MONTHLY),
        "default": RotationConfig(policy=RotationPolicy.QUARTERLY),
    }

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id

    def _hash_key(self, key: str) -> str:
        """Create a hash of a key for audit purposes (not storing actual key)."""
        return hashlib.sha256(key.encode()).hexdigest()[:16]

    def _get_secret_key(self, provider: str) -> str:
        """Get the secret key name for a provider."""
        return f"api:{provider}:api_key"

    def _get_secret(
        self, provider: str, *, lock: bool = False
    ) -> Optional[EcosystemSecret]:
        """Get the EcosystemSecret for a provider.

        Args:
            provider: Provider name (openai, anthropic, etc.)
            lock: When ``True``, acquire a ``SELECT … FOR UPDATE`` row lock
                so that concurrent rotation attempts against the same
                provider serialize instead of interleaving.  Callers that
                are about to mutate the row should pass ``lock=True``.
        """
        secret_key = self._get_secret_key(provider)
        query = self.db.query(EcosystemSecret).filter(
            EcosystemSecret.ecosystem_id == self.ecosystem_id,
            EcosystemSecret.secret_key == secret_key,
        )
        if lock:
            query = query.with_for_update()
        return query.first()

    def _get_backup_key(self, provider: str) -> str:
        """Get the backup secret key name (for grace period)."""
        return f"api:{provider}:api_key_old"

    def _secrets_provider(self):
        """Return the configured secrets provider for this ecosystem.

        Uses ``SecretsProviderFactory`` so platform ecosystems that are
        configured with a cloud secret manager (GCP Secret Manager, AWS
        Secrets Manager, Vault, etc.) rotate against their actual backend
        instead of silently drifting from local DB state.
        """
        from modules.providers.secrets.factory import SecretsProviderFactory
        return SecretsProviderFactory.get_provider(self.ecosystem_id, self.db)

    def get_rotation_config(self, provider: str) -> RotationConfig:
        """Get rotation config for a provider, with defaults."""
        secret = self._get_secret(provider)
        if secret and secret.secret_metadata:
            rotation_data = secret.secret_metadata.get("rotation", {})
            config_data = rotation_data.get("config", {})
            if config_data:
                return RotationConfig.from_dict(config_data)

        # Return provider-specific or general default
        return self.DEFAULT_CONFIGS.get(provider, self.DEFAULT_CONFIGS["default"])

    def set_rotation_config(self, provider: str, config: RotationConfig) -> bool:
        """Set rotation config for a provider."""
        secret = self._get_secret(provider)
        if not secret:
            logger.warning(f"No secret found for provider {provider}")
            return False

        metadata = secret.secret_metadata or {}
        rotation = metadata.get("rotation", {})
        rotation["config"] = config.to_dict()
        metadata["rotation"] = rotation
        secret.secret_metadata = metadata

        self.db.commit()
        logger.info(f"Updated rotation config for {provider}: {config.policy.value}")
        return True

    def check_rotation_needed(self, provider: str) -> RotationStatus:
        """Check if a credential needs rotation."""
        secret = self._get_secret(provider)
        config = self.get_rotation_config(provider)

        if not secret:
            return RotationStatus(
                provider=provider,
                ecosystem_id=self.ecosystem_id,
                needs_rotation=False,
                alert_level=AlertLevel.NONE,
                days_until_rotation=None,
                last_rotated=None,
                last_rotated_by=None,
                rotation_config=config,
                message=f"No credential configured for {provider}",
            )

        rotation_data = (secret.secret_metadata or {}).get("rotation", {})
        last_rotated_str = rotation_data.get("last_rotated")
        last_rotated = None
        if last_rotated_str:
            try:
                last_rotated = datetime.fromisoformat(last_rotated_str.replace("Z", "+00:00"))
            except ValueError:
                pass

        # If never rotated, use created_at
        if not last_rotated:
            last_rotated = secret.created_at
            if last_rotated and last_rotated.tzinfo is None:
                last_rotated = last_rotated.replace(tzinfo=timezone.utc)

        # Manual policy never needs rotation
        if config.policy == RotationPolicy.MANUAL:
            return RotationStatus(
                provider=provider,
                ecosystem_id=self.ecosystem_id,
                needs_rotation=False,
                alert_level=AlertLevel.NONE,
                days_until_rotation=None,
                last_rotated=last_rotated,
                last_rotated_by=rotation_data.get("last_rotated_by"),
                rotation_config=config,
                message="Manual rotation policy - no automatic rotation",
            )

        # Calculate days since rotation
        now = datetime.now(timezone.utc)
        days_since = (now - last_rotated).days if last_rotated else 999
        interval = config.rotation_interval_days or 90

        days_until = interval - days_since

        # Determine alert level
        if days_until <= 0:
            alert_level = AlertLevel.EXPIRED
            needs_rotation = True
            message = f"Rotation overdue by {abs(days_until)} days"
        elif days_until <= 3:
            alert_level = AlertLevel.URGENT
            needs_rotation = True
            message = f"Rotation needed in {days_until} days (urgent)"
        elif days_until <= config.alert_days_before:
            alert_level = AlertLevel.WARNING
            needs_rotation = False
            message = f"Rotation recommended in {days_until} days"
        else:
            alert_level = AlertLevel.NONE
            needs_rotation = False
            message = f"Next rotation in {days_until} days"

        return RotationStatus(
            provider=provider,
            ecosystem_id=self.ecosystem_id,
            needs_rotation=needs_rotation,
            alert_level=alert_level,
            days_until_rotation=days_until,
            last_rotated=last_rotated,
            last_rotated_by=rotation_data.get("last_rotated_by"),
            rotation_config=config,
            message=message,
        )

    def get_providers_needing_rotation(self) -> List[Dict[str, Any]]:
        """Get all providers that need rotation."""
        results = []

        # Find all api:* secrets for this ecosystem
        secrets = (
            self.db.query(EcosystemSecret)
            .filter(
                EcosystemSecret.ecosystem_id == self.ecosystem_id,
                EcosystemSecret.secret_key.like("api:%:api_key"),
            )
            .all()
        )

        for secret in secrets:
            # Extract provider from key (api:{provider}:api_key)
            parts = secret.secret_key.split(":")
            if len(parts) >= 2:
                provider = parts[1]
                status = self.check_rotation_needed(provider)
                if status.needs_rotation or status.alert_level in (AlertLevel.WARNING, AlertLevel.URGENT):
                    results.append({
                        "provider": provider,
                        "alert_level": status.alert_level.value,
                        "days_until_rotation": status.days_until_rotation,
                        "last_rotated": status.last_rotated.isoformat() if status.last_rotated else None,
                        "message": status.message,
                        "needs_rotation": status.needs_rotation,
                    })

        return sorted(results, key=lambda x: x.get("days_until_rotation") or -999)

    async def validate_credential(self, provider: str, api_key: str) -> Tuple[bool, str]:
        """
        Validate that a credential works before committing rotation.

        Returns (is_valid, message).
        """
        try:
            from modules.services.credential_service import UnifiedCredentialService

            cred_service = UnifiedCredentialService(self.db, self.ecosystem_id)
            result = await cred_service.test_provider_credentials_async(provider, api_key)

            if result.get("success"):
                return True, "Credential validated successfully"
            else:
                return False, result.get("error", "Validation failed")

        except Exception as e:
            logger.error(f"Credential validation failed: {e}")
            return False, str(e)

    def rotate_credential(
        self,
        provider: str,
        new_key: str,
        rotated_by: str = "system",
        skip_validation: bool = False,
        auto_rollback_on_failure: bool = True,
    ) -> RotationRecord:
        """
        Rotate a provider credential with automatic rollback on failure.

        Steps:
        1. Validate new key (unless skip_validation)
        2. Store old key as backup (for grace period)
        3. Update main key to new value
        4. Record rotation in audit trail
        5. Update metadata
        6. If any step after backup fails and auto_rollback_on_failure is True, restore the old key

        Args:
            provider: Provider name (openai, anthropic, etc.)
            new_key: The new API key
            rotated_by: Who initiated the rotation (user ID or "system")
            skip_validation: Skip credential validation (use with caution)
            auto_rollback_on_failure: Automatically restore old key if rotation fails (default: True)

        Returns:
            RotationRecord with status and details
        """
        now = datetime.now(timezone.utc)
        # Acquire a row lock on the secret for the duration of this
        # rotation.  Without this, two concurrent rotations for the same
        # provider can both read the same old key, both write conflicting
        # backups and new keys, and leave the hash/metadata inconsistent
        # with whichever write landed last.
        secret = self._get_secret(provider, lock=True)
        config = self.get_rotation_config(provider)

        if not secret:
            return RotationRecord(
                provider=provider,
                ecosystem_id=self.ecosystem_id,
                status=RotationStatus.FAILED,
                rotated_at=now,
                rotated_by=rotated_by,
                error=f"No credential found for provider {provider}",
            )

        # Get old key for backup
        old_key = None
        old_key_hash = None
        try:
            secrets_provider = self._secrets_provider()
            old_key = secrets_provider.get_secret(secret.secret_key)
            old_key_hash = self._hash_key(old_key) if old_key else None
        except Exception as e:
            logger.error(f"Failed to get old key: {e}")

        new_key_hash = self._hash_key(new_key)

        # Create rotation record
        record = RotationRecord(
            provider=provider,
            ecosystem_id=self.ecosystem_id,
            status=RotationStatus.IN_PROGRESS,
            rotated_at=now,
            rotated_by=rotated_by,
            old_key_hash=old_key_hash,
            new_key_hash=new_key_hash,
            grace_period_ends=now + timedelta(days=config.grace_period_days),
        )

        # Track whether key was written (for rollback decision)
        key_written = False
        backup_created = False

        try:
            # Step 1: Validate new key (if enabled)
            if config.validate_before_commit and not skip_validation:
                import asyncio
                is_valid, message = asyncio.run(self.validate_credential(provider, new_key))
                if not is_valid:
                    record.status = RotationStatus.FAILED
                    record.error = f"Validation failed: {message}"
                    self._add_to_history(provider, record)
                    return record

            # Step 2: Store old key as backup (critical for rollback).
            # If this step fails we must NOT proceed: rollback becomes
            # impossible without a backup, and a later failure would leave
            # the tenant with no working credential.
            if old_key:
                backup_key = self._get_backup_key(provider)
                try:
                    secrets_provider = self._secrets_provider()
                    secrets_provider.set_secret(
                        backup_key,
                        old_key,
                        metadata={
                            "backup_of": secret.secret_key,
                            "backed_up_at": now.isoformat(),
                            "expires_at": record.grace_period_ends.isoformat(),
                            "rotated_by": rotated_by,
                        }
                    )
                    backup_created = True
                except Exception as e:
                    logger.error(f"Failed to create backup key during rotation: {e}")
                    record.status = RotationStatus.FAILED
                    record.error = f"Backup creation failed: {e}"
                    self._add_to_history(provider, record)
                    return record

            # Step 3: Update main key (using the ecosystem's configured
            # secrets backend, which may be a cloud provider).
            secrets_provider = self._secrets_provider()
            secrets_provider.set_secret(secret.secret_key, new_key)
            key_written = True

            # Step 4: Update metadata
            metadata = secret.secret_metadata or {}
            rotation = metadata.get("rotation", {})
            rotation["last_rotated"] = now.isoformat()
            rotation["last_rotated_by"] = rotated_by
            rotation["version"] = secret.version + 1
            metadata["rotation"] = rotation
            secret.secret_metadata = metadata
            secret.version += 1

            self.db.commit()

            # Step 5: Record success
            record.status = RotationStatus.COMPLETED
            record.details["message"] = "Rotation completed successfully"
            record.details["backup_created"] = backup_created
            self._add_to_history(provider, record)

            logger.info(
                f"Rotated credential for {provider} in ecosystem {self.ecosystem_id} "
                f"(by {rotated_by}, grace period ends {record.grace_period_ends})"
            )

            # Send notification (non-critical, don't rollback on notification failure)
            try:
                self._send_rotation_notification(provider, record)
            except Exception as notif_err:
                logger.warning(f"Failed to send rotation notification: {notif_err}")

            return record

        except Exception as e:
            logger.error(f"Rotation failed: {e}", exc_info=True)
            record.status = RotationStatus.FAILED
            record.error = str(e)

            # Automatic rollback if key was written but something failed
            if key_written and auto_rollback_on_failure and old_key:
                logger.warning(
                    f"Rotation failed after key write for {provider}. "
                    f"Attempting automatic rollback..."
                )
                try:
                    # Restore old key directly (not using rollback_rotation to avoid recursion)
                    secrets_provider = self._secrets_provider()
                    secrets_provider.set_secret(secret.secret_key, old_key)
                    self.db.commit()

                    record.status = RotationStatus.ROLLED_BACK
                    record.error = f"Failed: {str(e)}. Automatically rolled back to previous credential."
                    record.details["auto_rollback"] = True
                    record.details["rollback_reason"] = str(e)
                    logger.info(f"Successfully auto-rolled back credential for {provider}")
                except Exception as rollback_err:
                    logger.error(
                        f"Auto-rollback failed for {provider}: {rollback_err}. "
                        f"Manual intervention required!"
                    )
                    record.error = (
                        f"CRITICAL: Rotation failed ({str(e)}) AND auto-rollback failed ({str(rollback_err)}). "
                        f"Manual intervention required!"
                    )
                    record.details["auto_rollback_failed"] = True
                    record.details["rollback_error"] = str(rollback_err)

                    # Send critical alert
                    try:
                        from modules.services.diagnostic_alert_service import DiagnosticAlertService
                        alert_service = DiagnosticAlertService(self.db)
                        alert_service.create_alert(
                            title=f"CRITICAL: Credential Rotation Failure - {provider}",
                            message=(
                                f"Rotation AND auto-rollback both failed for {provider}. "
                                f"Original error: {str(e)}. Rollback error: {str(rollback_err)}. "
                                f"Manual intervention required!"
                            ),
                            severity="critical",
                            ecosystem_id=self.ecosystem_id,
                            category="security",
                            metadata=record.to_dict(),
                        )
                    except Exception:
                        pass  # Already in error state, can't do more

            self._add_to_history(provider, record)
            return record

    def _add_to_history(self, provider: str, record: RotationRecord) -> None:
        """Add rotation record to history (keep last 10)."""
        secret = self._get_secret(provider)
        if not secret:
            return

        metadata = secret.secret_metadata or {}
        rotation = metadata.get("rotation", {})
        history = rotation.get("history", [])

        # Add new record
        history.insert(0, record.to_dict())

        # Keep only last 10
        rotation["history"] = history[:10]
        metadata["rotation"] = rotation
        secret.secret_metadata = metadata

        self.db.commit()

    def _send_rotation_notification(self, provider: str, record: RotationRecord) -> None:
        """Send notification about rotation event."""
        try:
            from modules.services.diagnostic_alert_service import DiagnosticAlertService

            alert_service = DiagnosticAlertService(self.db)

            if record.status == RotationStatus.COMPLETED:
                alert_service.create_alert(
                    title=f"Credential Rotated: {provider}",
                    message=(
                        f"API key for {provider} was rotated by {record.rotated_by}. "
                        f"Old key valid until {record.grace_period_ends.strftime('%Y-%m-%d')}."
                    ),
                    severity="info",
                    ecosystem_id=self.ecosystem_id,
                    category="security",
                    metadata=record.to_dict(),
                )
            elif record.status == RotationStatus.FAILED:
                alert_service.create_alert(
                    title=f"Credential Rotation Failed: {provider}",
                    message=f"Failed to rotate API key for {provider}: {record.error}",
                    severity="error",
                    ecosystem_id=self.ecosystem_id,
                    category="security",
                    metadata=record.to_dict(),
                )
        except Exception as e:
            logger.error(f"Failed to send rotation notification: {e}")

    def get_rotation_history(
        self, provider: Optional[str] = None, limit: int = 50
    ) -> List[Dict[str, Any]]:
        """Get rotation history for a provider or all providers."""
        results = []

        if provider:
            secret = self._get_secret(provider)
            if secret and secret.secret_metadata:
                history = secret.secret_metadata.get("rotation", {}).get("history", [])
                results.extend(history)
        else:
            # Get history from all providers
            secrets = (
                self.db.query(EcosystemSecret)
                .filter(
                    EcosystemSecret.ecosystem_id == self.ecosystem_id,
                    EcosystemSecret.secret_key.like("api:%:api_key"),
                )
                .all()
            )

            for secret in secrets:
                if secret.secret_metadata:
                    history = secret.secret_metadata.get("rotation", {}).get("history", [])
                    results.extend(history)

        # Sort by date and limit
        results.sort(key=lambda x: x.get("rotated_at", ""), reverse=True)
        return results[:limit]

    def cleanup_expired_backups(self) -> Dict[str, Any]:
        """Remove backup keys that have passed their grace period."""
        now = datetime.now(timezone.utc)
        cleaned = 0
        errors = []

        # Find all backup keys
        backups = (
            self.db.query(EcosystemSecret)
            .filter(
                EcosystemSecret.ecosystem_id == self.ecosystem_id,
                EcosystemSecret.secret_key.like("api:%:api_key_old"),
            )
            .all()
        )

        for backup in backups:
            metadata = backup.secret_metadata or {}
            expires_at_str = metadata.get("expires_at")

            if expires_at_str:
                try:
                    expires_at = datetime.fromisoformat(expires_at_str.replace("Z", "+00:00"))
                    if now > expires_at:
                        self.db.delete(backup)
                        cleaned += 1
                        logger.info(f"Cleaned up expired backup: {backup.secret_key}")
                except Exception as e:
                    errors.append(f"Error processing {backup.secret_key}: {e}")

        self.db.commit()

        return {
            "cleaned": cleaned,
            "errors": errors,
            "timestamp": now.isoformat(),
        }

    def rollback_rotation(
        self,
        provider: str,
        rolled_back_by: str = "system",
        reason: Optional[str] = None,
    ) -> RotationRecord:
        """
        Rollback a credential rotation by restoring the backup key.

        This should be used when:
        - A rotation completed but the new key doesn't work in production
        - There's an issue discovered after rotation that requires reverting

        Args:
            provider: Provider name
            rolled_back_by: Who initiated the rollback
            reason: Reason for the rollback

        Returns:
            RotationRecord with rollback status
        """
        now = datetime.now(timezone.utc)

        # Create rollback record
        record = RotationRecord(
            provider=provider,
            ecosystem_id=self.ecosystem_id,
            status=RotationStatus.IN_PROGRESS,
            rotated_at=now,
            rotated_by=rolled_back_by,
            details={"reason": reason or "Manual rollback requested"},
        )

        try:
            secrets_provider = self._secrets_provider()
            backup_key = self._get_backup_key(provider)
            main_key = self._get_secret_key(provider)

            # Get backup credential
            backup_value = secrets_provider.get_secret(backup_key)
            if not backup_value:
                record.status = RotationStatus.FAILED
                record.error = f"No backup credential found for {provider}. Cannot rollback."
                self._add_to_history(provider, record)
                return record

            # Get current key for audit
            current_value = secrets_provider.get_secret(main_key)
            current_hash = self._hash_key(current_value) if current_value else None

            # Restore backup as main key
            secrets_provider.set_secret(main_key, backup_value)

            # Update record hashes
            record.old_key_hash = current_hash  # The "new" key we're rolling back from
            record.new_key_hash = self._hash_key(backup_value)  # The backup we're restoring

            # Update secret metadata
            secret = self._get_secret(provider)
            if secret:
                metadata = secret.secret_metadata or {}
                rotation = metadata.get("rotation", {})
                rotation["last_rollback"] = now.isoformat()
                rotation["last_rollback_by"] = rolled_back_by
                rotation["rollback_reason"] = reason
                # Don't update last_rotated - keep it at the original rotation time
                metadata["rotation"] = rotation
                secret.secret_metadata = metadata

            self.db.commit()

            record.status = RotationStatus.ROLLED_BACK
            record.details["message"] = f"Successfully rolled back {provider} to previous credential"
            self._add_to_history(provider, record)

            logger.warning(
                f"Rolled back credential for {provider} in ecosystem {self.ecosystem_id} "
                f"(by {rolled_back_by}, reason: {reason})"
            )

            # Send notification
            self._send_rollback_notification(provider, record, reason)

            return record

        except Exception as e:
            logger.error(f"Rollback failed for {provider}: {e}", exc_info=True)
            record.status = RotationStatus.FAILED
            record.error = f"Rollback failed: {str(e)}"
            self._add_to_history(provider, record)
            return record

    def _send_rollback_notification(
        self, provider: str, record: RotationRecord, reason: Optional[str]
    ) -> None:
        """Send notification about a credential rollback."""
        try:
            from modules.services.diagnostic_alert_service import DiagnosticAlertService

            alert_service = DiagnosticAlertService(self.db)

            if record.status == RotationStatus.ROLLED_BACK:
                alert_service.create_alert(
                    title=f"Credential Rolled Back: {provider}",
                    message=(
                        f"API key for {provider} was rolled back to previous version "
                        f"by {record.rotated_by}. Reason: {reason or 'Not specified'}"
                    ),
                    severity="warning",
                    ecosystem_id=self.ecosystem_id,
                    category="security",
                    metadata=record.to_dict(),
                )
            elif record.status == RotationStatus.FAILED:
                alert_service.create_alert(
                    title=f"Credential Rollback Failed: {provider}",
                    message=f"Failed to rollback API key for {provider}: {record.error}",
                    severity="error",
                    ecosystem_id=self.ecosystem_id,
                    category="security",
                    metadata=record.to_dict(),
                )
        except Exception as e:
            logger.error(f"Failed to send rollback notification: {e}")

    def has_backup_available(self, provider: str) -> bool:
        """Check if a backup credential is available for rollback."""
        try:
            secrets_provider = self._secrets_provider()
            backup_key = self._get_backup_key(provider)
            backup_value = secrets_provider.get_secret(backup_key)
            return backup_value is not None
        except Exception:
            return False

    def get_backup_info(self, provider: str) -> Optional[Dict[str, Any]]:
        """Get information about the backup credential (without exposing the key)."""
        backup_key = self._get_backup_key(provider)
        backup_secret = (
            self.db.query(EcosystemSecret)
            .filter(
                EcosystemSecret.ecosystem_id == self.ecosystem_id,
                EcosystemSecret.secret_key == backup_key,
            )
            .first()
        )

        if not backup_secret:
            return None

        metadata = backup_secret.secret_metadata or {}
        return {
            "exists": True,
            "backed_up_at": metadata.get("backed_up_at"),
            "expires_at": metadata.get("expires_at"),
            "rotated_by": metadata.get("rotated_by"),
            "backup_of": metadata.get("backup_of"),
        }

    def get_rotation_summary(self) -> Dict[str, Any]:
        """Get a summary of rotation status for all credentials."""
        secrets = (
            self.db.query(EcosystemSecret)
            .filter(
                EcosystemSecret.ecosystem_id == self.ecosystem_id,
                EcosystemSecret.secret_key.like("api:%:api_key"),
            )
            .all()
        )

        summary = {
            "total_credentials": len(secrets),
            "needs_rotation": 0,
            "warnings": 0,
            "healthy": 0,
            "providers": [],
        }

        for secret in secrets:
            parts = secret.secret_key.split(":")
            if len(parts) >= 2:
                provider = parts[1]
                status = self.check_rotation_needed(provider)

                provider_info = {
                    "provider": provider,
                    "alert_level": status.alert_level.value,
                    "days_until_rotation": status.days_until_rotation,
                    "last_rotated": status.last_rotated.isoformat() if status.last_rotated else None,
                    "policy": status.rotation_config.policy.value,
                }
                summary["providers"].append(provider_info)

                if status.needs_rotation:
                    summary["needs_rotation"] += 1
                elif status.alert_level == AlertLevel.WARNING:
                    summary["warnings"] += 1
                else:
                    summary["healthy"] += 1

        return summary
