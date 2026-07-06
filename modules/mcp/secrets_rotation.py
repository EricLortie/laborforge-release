"""
MCP Secrets Rotation Service

Manages automatic and manual rotation of MCP server secrets (API keys, tokens).
Supports configurable rotation policies, grace periods, and alert generation.

Features:
- Scheduled automatic rotation based on policy
- Manual rotation triggers with old secret retention
- Pre-rotation alerts (warnings before expiration)
- Rotation audit trail
- Integration with notification system
"""

import logging
import os
import secrets
import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Any, Optional
from enum import Enum

from sqlalchemy.orm import Session
from sqlalchemy import and_

from modules.models import MCPServerInstance, MCPServerDefinition
from modules.database import SessionLocal

logger = logging.getLogger(__name__)


class RotationPolicy(str, Enum):
    """Secret rotation policy types."""
    MANUAL = "manual"  # Only rotate when manually triggered
    MONTHLY = "monthly"  # Rotate every 30 days
    QUARTERLY = "quarterly"  # Rotate every 90 days
    ANNUAL = "annual"  # Rotate every 365 days
    CUSTOM = "custom"  # Custom rotation interval


class RotationStatus(str, Enum):
    """Status of a rotation operation."""
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    ROLLED_BACK = "rolled_back"


@dataclass
class RotationConfig:
    """Configuration for secret rotation."""
    policy: RotationPolicy = RotationPolicy.MANUAL
    custom_days: Optional[int] = None  # For CUSTOM policy
    grace_period_days: int = 7  # Keep old secret valid for N days
    alert_days_before: int = 7  # Alert N days before rotation
    auto_rotate: bool = False  # Automatically rotate on schedule
    require_approval: bool = True  # Require admin approval for auto-rotate

    @property
    def rotation_interval_days(self) -> Optional[int]:
        """Get the rotation interval in days."""
        if self.policy == RotationPolicy.MANUAL:
            return None
        elif self.policy == RotationPolicy.MONTHLY:
            return 30
        elif self.policy == RotationPolicy.QUARTERLY:
            return 90
        elif self.policy == RotationPolicy.ANNUAL:
            return 365
        elif self.policy == RotationPolicy.CUSTOM:
            return self.custom_days
        return None


@dataclass
class RotationRecord:
    """Record of a secret rotation event."""
    server_id: int
    server_name: str
    secret_name: str
    status: RotationStatus
    rotated_at: datetime
    rotated_by: Optional[str] = None  # User ID or "system"
    old_secret_hash: Optional[str] = None  # Hash of old secret for audit
    new_secret_hash: Optional[str] = None  # Hash of new secret for audit
    grace_period_ends: Optional[datetime] = None
    error: Optional[str] = None
    details: Dict[str, Any] = field(default_factory=dict)


class MCPSecretsRotationService:
    """
    Manages secret rotation for MCP servers.

    Provides:
    - Rotation policy management
    - Manual and automatic rotation
    - Audit trail
    - Alert generation
    """

    # In-memory storage for rotation records and configs
    _rotation_records: List[RotationRecord] = []
    _rotation_configs: Dict[int, RotationConfig] = {}

    def __init__(self, db: Optional[Session] = None):
        self.db = db

    def _get_db(self) -> Session:
        """Get database session."""
        if self.db is None:
            return SessionLocal()
        return self.db

    def _hash_secret(self, secret: str) -> str:
        """Generate a hash of a secret for audit purposes."""
        return hashlib.sha256(secret.encode()).hexdigest()[:16]

    def get_rotation_config(self, server_id: int) -> RotationConfig:
        """Get rotation configuration for a server."""
        if server_id in self._rotation_configs:
            return self._rotation_configs[server_id]
        # Return default config
        return RotationConfig()

    def set_rotation_config(self, server_id: int, config: RotationConfig) -> None:
        """Set rotation configuration for a server."""
        self._rotation_configs[server_id] = config
        logger.info(f"[SECRETS_ROTATION] Updated rotation config for server {server_id}: {config.policy.value}")

    def get_next_rotation_date(self, server_id: int) -> Optional[datetime]:
        """
        Calculate the next rotation date based on policy.

        Returns None if manual rotation only or no rotation history.
        """
        config = self.get_rotation_config(server_id)
        interval = config.rotation_interval_days

        if interval is None:
            return None

        # Find last rotation for this server
        last_rotation = None
        for record in reversed(self._rotation_records):
            if record.server_id == server_id and record.status == RotationStatus.COMPLETED:
                last_rotation = record.rotated_at
                break

        if last_rotation is None:
            # No rotation history - use server creation date or now
            db = self._get_db()
            close_session = self.db is None
            try:
                server = db.query(MCPServerInstance).filter(
                    MCPServerInstance.id == server_id
                ).first()
                if server:
                    last_rotation = server.created_at.replace(tzinfo=timezone.utc) if server.created_at else datetime.now(timezone.utc)
                else:
                    return None
            finally:
                if close_session:
                    db.close()

        return last_rotation + timedelta(days=interval)

    def check_rotation_needed(self, server_id: int) -> Dict[str, Any]:
        """
        Check if a server needs secret rotation.

        Returns:
            Dict with:
            - needs_rotation: bool
            - days_until_rotation: int or None
            - alert_level: 'none', 'warning', 'urgent'
        """
        config = self.get_rotation_config(server_id)
        next_rotation = self.get_next_rotation_date(server_id)

        if next_rotation is None:
            return {
                "needs_rotation": False,
                "days_until_rotation": None,
                "alert_level": "none",
                "message": "Manual rotation policy - no scheduled rotation"
            }

        now = datetime.now(timezone.utc)
        days_until = (next_rotation - now).days

        if days_until <= 0:
            return {
                "needs_rotation": True,
                "days_until_rotation": 0,
                "alert_level": "urgent",
                "message": "Rotation is overdue"
            }
        elif days_until <= config.alert_days_before:
            return {
                "needs_rotation": False,
                "days_until_rotation": days_until,
                "alert_level": "warning",
                "message": f"Rotation due in {days_until} days"
            }
        else:
            return {
                "needs_rotation": False,
                "days_until_rotation": days_until,
                "alert_level": "none",
                "message": f"Next rotation in {days_until} days"
            }

    async def rotate_secret(
        self,
        server_id: int,
        secret_name: str,
        new_secret: Optional[str] = None,
        rotated_by: str = "system",
        skip_validation: bool = False
    ) -> RotationRecord:
        """
        Rotate a secret for an MCP server.

        Args:
            server_id: ID of the MCP server instance
            secret_name: Name of the secret to rotate (key in secrets dict)
            new_secret: New secret value (generated if not provided)
            rotated_by: User ID or "system" for audit
            skip_validation: Skip validation of new secret

        Returns:
            RotationRecord with rotation result
        """
        db = self._get_db()
        close_session = self.db is None

        try:
            server = db.query(MCPServerInstance).filter(
                MCPServerInstance.id == server_id
            ).first()

            if not server:
                raise ValueError(f"Server {server_id} not found")

            definition = db.query(MCPServerDefinition).filter(
                MCPServerDefinition.id == server.definition_id
            ).first()
            server_name = definition.name if definition else "unknown"

            # Get current secrets
            current_secrets = server.secrets or {}
            old_secret = current_secrets.get(secret_name)
            old_secret_hash = self._hash_secret(old_secret) if old_secret else None

            # Generate new secret if not provided
            if new_secret is None:
                new_secret = secrets.token_urlsafe(32)

            new_secret_hash = self._hash_secret(new_secret)

            # Start rotation record
            config = self.get_rotation_config(server_id)
            record = RotationRecord(
                server_id=server_id,
                server_name=server_name,
                secret_name=secret_name,
                status=RotationStatus.IN_PROGRESS,
                rotated_at=datetime.now(timezone.utc),
                rotated_by=rotated_by,
                old_secret_hash=old_secret_hash,
                new_secret_hash=new_secret_hash,
                grace_period_ends=datetime.now(timezone.utc) + timedelta(days=config.grace_period_days)
            )

            try:
                # Update secrets
                new_secrets = dict(current_secrets)
                new_secrets[secret_name] = new_secret

                # Store old secret during grace period
                if old_secret and config.grace_period_days > 0:
                    new_secrets[f"_old_{secret_name}"] = old_secret
                    new_secrets[f"_old_{secret_name}_expires"] = (
                        datetime.now(timezone.utc) + timedelta(days=config.grace_period_days)
                    ).isoformat()

                server.secrets = new_secrets
                server.updated_at = datetime.now(timezone.utc)

                # Validate new secret works if not skipped
                if not skip_validation:
                    # Import here to avoid circular imports
                    from modules.mcp.client_manager import get_mcp_client_manager
                    client_manager = get_mcp_client_manager()

                    # Try to connect with new secret
                    try:
                        tools = await client_manager.discover_tools(server_id)
                        if not tools:
                            logger.warning(f"[SECRETS_ROTATION] New secret validated but no tools discovered")
                    except Exception as e:
                        # Rollback
                        server.secrets = current_secrets
                        record.status = RotationStatus.ROLLED_BACK
                        record.error = f"Validation failed: {e}"
                        self._rotation_records.append(record)
                        db.commit()
                        logger.error(f"[SECRETS_ROTATION] Rotation failed for {server_id}: {e}")
                        return record

                db.commit()

                record.status = RotationStatus.COMPLETED
                record.details["validation_skipped"] = skip_validation
                self._rotation_records.append(record)

                logger.info(
                    f"[SECRETS_ROTATION] Successfully rotated {secret_name} for server {server_id} "
                    f"(grace period ends: {record.grace_period_ends.isoformat()})"
                )

                # Send notification
                self._notify_rotation(record)

                return record

            except Exception as e:
                record.status = RotationStatus.FAILED
                record.error = str(e)
                self._rotation_records.append(record)
                db.rollback()
                logger.error(f"[SECRETS_ROTATION] Rotation failed for {server_id}: {e}")
                return record

        finally:
            if close_session:
                db.close()

    def cleanup_expired_old_secrets(self) -> Dict[str, Any]:
        """
        Remove old secrets that have passed their grace period.

        Should be called periodically (e.g., daily).

        Returns:
            Dict with cleanup statistics
        """
        db = self._get_db()
        close_session = self.db is None

        try:
            now = datetime.now(timezone.utc)
            cleaned = 0
            servers_cleaned = []

            servers = db.query(MCPServerInstance).filter(
                MCPServerInstance.secrets.isnot(None)
            ).all()

            for server in servers:
                secrets_dict = server.secrets or {}
                keys_to_remove = []

                for key, value in secrets_dict.items():
                    if key.endswith("_expires") and key.startswith("_old_"):
                        try:
                            expires = datetime.fromisoformat(value)
                            if expires.tzinfo is None:
                                expires = expires.replace(tzinfo=timezone.utc)
                            if expires < now:
                                # This old secret has expired
                                secret_key = key.replace("_expires", "")
                                keys_to_remove.extend([key, secret_key])
                        except (ValueError, TypeError):
                            pass

                if keys_to_remove:
                    new_secrets = {k: v for k, v in secrets_dict.items() if k not in keys_to_remove}
                    server.secrets = new_secrets
                    server.updated_at = now
                    cleaned += len(keys_to_remove) // 2  # Each old secret has 2 keys
                    servers_cleaned.append(server.id)

            if cleaned > 0:
                db.commit()
                logger.info(f"[SECRETS_ROTATION] Cleaned up {cleaned} expired old secrets from {len(servers_cleaned)} servers")

            return {
                "success": True,
                "secrets_cleaned": cleaned,
                "servers_affected": len(servers_cleaned),
                "server_ids": servers_cleaned
            }

        except Exception as e:
            db.rollback()
            logger.error(f"[SECRETS_ROTATION] Cleanup failed: {e}")
            return {
                "success": False,
                "error": str(e)
            }

        finally:
            if close_session:
                db.close()

    def get_rotation_history(
        self,
        server_id: Optional[int] = None,
        limit: int = 100
    ) -> List[RotationRecord]:
        """Get rotation history with optional filtering."""
        records = self._rotation_records

        if server_id is not None:
            records = [r for r in records if r.server_id == server_id]

        # Sort by date, newest first
        records.sort(key=lambda r: r.rotated_at, reverse=True)

        return records[:limit]

    def get_servers_needing_rotation(self) -> List[Dict[str, Any]]:
        """Get all servers that need rotation or have warnings."""
        db = self._get_db()
        close_session = self.db is None

        try:
            results = []
            servers = db.query(MCPServerInstance).filter(
                MCPServerInstance.enabled == True
            ).all()

            for server in servers:
                status = self.check_rotation_needed(server.id)
                if status["alert_level"] in ("warning", "urgent"):
                    definition = db.query(MCPServerDefinition).filter(
                        MCPServerDefinition.id == server.definition_id
                    ).first()

                    results.append({
                        "server_id": server.id,
                        "instance_name": server.instance_name,
                        "server_name": definition.name if definition else "unknown",
                        **status
                    })

            return results

        finally:
            if close_session:
                db.close()

    def _notify_rotation(self, record: RotationRecord) -> None:
        """Send notification about rotation."""
        try:
            from modules.services.notification_service import send_admin_notification

            if record.status == RotationStatus.COMPLETED:
                send_admin_notification(
                    title="MCP Secret Rotated",
                    message=f"Secret '{record.secret_name}' rotated for server '{record.server_name}'",
                    severity="info",
                    category="mcp_secrets_rotation",
                    details={
                        "server_id": record.server_id,
                        "secret_name": record.secret_name,
                        "rotated_by": record.rotated_by,
                        "grace_period_ends": record.grace_period_ends.isoformat() if record.grace_period_ends else None
                    }
                )
            elif record.status in (RotationStatus.FAILED, RotationStatus.ROLLED_BACK):
                send_admin_notification(
                    title="MCP Secret Rotation Failed",
                    message=f"Failed to rotate '{record.secret_name}' for '{record.server_name}': {record.error}",
                    severity="error",
                    category="mcp_secrets_rotation",
                    details={
                        "server_id": record.server_id,
                        "secret_name": record.secret_name,
                        "error": record.error
                    }
                )
        except ImportError:
            logger.debug("Notification service not available")
        except Exception as e:
            logger.warning(f"Failed to send rotation notification: {e}")


# Global singleton instance
_secrets_rotation_service: Optional[MCPSecretsRotationService] = None


def get_secrets_rotation_service() -> MCPSecretsRotationService:
    """Get the global secrets rotation service instance."""
    global _secrets_rotation_service
    if _secrets_rotation_service is None:
        _secrets_rotation_service = MCPSecretsRotationService()
    return _secrets_rotation_service
