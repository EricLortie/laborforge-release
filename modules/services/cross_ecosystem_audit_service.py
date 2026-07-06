"""
Cross-Ecosystem Audit Service

Tracks operations that affect multiple ecosystems:
- Cascading config propagation from admin to other ecosystems
- Credential access across ecosystem boundaries
- Cross-ecosystem resource sharing

Week 2 Operational Improvement: 4.3 Audit Trail for Cross-Ecosystem Operations
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from modules.models import SettingsChangeLog
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


class CrossEcosystemAuditService:
    """
    Service for auditing cross-ecosystem operations.

    Logs when:
    - Config cascades from admin ecosystem to others
    - Credentials are accessed cross-ecosystem
    - Settings are inherited across ecosystem boundaries
    """

    def __init__(self, db: Session):
        self.db = db
        self._enabled = True  # Can be disabled for bulk operations

    def log_config_cascade(
        self,
        target_ecosystem_id: int,
        config_type: str,
        config_key: str,
        source_ecosystem_id: int = ADMIN_ECOSYSTEM_ID,
        resolved_value: Any = None,
        inherited: bool = True,
        user_id: Optional[int] = None,
        request_id: Optional[str] = None,
    ) -> None:
        """
        Log when config cascades from one ecosystem to another.

        Args:
            target_ecosystem_id: Ecosystem receiving the config
            config_type: Type of config (provider_config, rate_limit, etc.)
            config_key: Specific config key being resolved
            source_ecosystem_id: Ecosystem providing the config
            resolved_value: The resolved value (optional, may be omitted for secrets)
            inherited: True if value came from inheritance chain
            user_id: User who triggered this resolution (if applicable)
            request_id: Request correlation ID
        """
        if not self._enabled:
            return

        # Only log cross-ecosystem cascades (not same-ecosystem access)
        if target_ecosystem_id == source_ecosystem_id:
            return

        try:
            log_entry = SettingsChangeLog(
                entity_type="ecosystem",
                entity_id=target_ecosystem_id,
                ecosystem_id=target_ecosystem_id,
                setting_path=f"{config_type}.{config_key}",
                setting_category=config_type,
                old_value=None,  # Cascade doesn't modify, just resolves
                new_value={
                    "source_ecosystem_id": source_ecosystem_id,
                    "inherited": inherited,
                    "cascade_type": "read",
                    # Only include value for non-sensitive config
                    "value_preview": self._safe_preview(resolved_value)
                    if config_type not in ("api_keys", "secrets", "credentials")
                    else "[REDACTED]",
                },
                change_source="cascade",
                changed_at=datetime.now(timezone.utc),
                changed_by=user_id,
                change_reason=f"Inherited from ecosystem {source_ecosystem_id}",
                request_id=request_id,
            )
            self.db.add(log_entry)
            self.db.flush()

            logger.debug(
                f"Audit: Config cascade {config_type}.{config_key} "
                f"from ecosystem {source_ecosystem_id} to {target_ecosystem_id}"
            )
        except Exception as e:
            # Don't fail the operation on audit failure
            logger.warning(f"Failed to log config cascade: {e}")

    def log_credential_access(
        self,
        ecosystem_id: int,
        provider: str,
        access_type: str,
        source_ecosystem_id: Optional[int] = None,
        success: bool = True,
        user_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        request_id: Optional[str] = None,
    ) -> None:
        """
        Log credential access, especially cross-ecosystem access.

        Args:
            ecosystem_id: Ecosystem making the access
            provider: Provider name (openai, anthropic, etc.)
            access_type: Type of access (read, rotate, validate)
            source_ecosystem_id: Where credential came from (if different)
            success: Whether access succeeded
            user_id: User who triggered access
            agent_id: Agent that triggered access
            request_id: Request correlation ID
        """
        if not self._enabled:
            return

        # Always log cross-ecosystem credential access
        is_cross_ecosystem = source_ecosystem_id and source_ecosystem_id != ecosystem_id

        if not is_cross_ecosystem and access_type == "read":
            # Don't log same-ecosystem reads (too noisy)
            return

        try:
            log_entry = SettingsChangeLog(
                entity_type="credential",
                entity_id=ecosystem_id,
                ecosystem_id=ecosystem_id,
                setting_path=f"credentials.{provider}",
                setting_category="credentials",
                old_value=None,
                new_value={
                    "access_type": access_type,
                    "provider": provider,
                    "success": success,
                    "cross_ecosystem": is_cross_ecosystem,
                    "source_ecosystem_id": source_ecosystem_id,
                    "agent_id": agent_id,
                },
                change_source="credential_access",
                changed_at=datetime.now(timezone.utc),
                changed_by=user_id,
                change_reason=(
                    f"Cross-ecosystem credential access from {source_ecosystem_id}"
                    if is_cross_ecosystem
                    else f"Credential {access_type}"
                ),
                request_id=request_id,
            )
            self.db.add(log_entry)
            self.db.flush()

            if is_cross_ecosystem:
                logger.info(
                    f"Audit: Cross-ecosystem credential access - {provider} "
                    f"from ecosystem {source_ecosystem_id} to {ecosystem_id}"
                )
        except Exception as e:
            logger.warning(f"Failed to log credential access: {e}")

    def log_setting_propagation(
        self,
        source_ecosystem_id: int,
        setting_type: str,
        setting_name: str,
        affected_ecosystems: list[int],
        old_value: Any = None,
        new_value: Any = None,
        user_id: Optional[int] = None,
        request_id: Optional[str] = None,
    ) -> None:
        """
        Log when an admin setting change propagates to multiple ecosystems.

        Args:
            source_ecosystem_id: Admin ecosystem making the change
            setting_type: Type of setting
            setting_name: Name of setting
            affected_ecosystems: List of ecosystems that will inherit this change
            old_value: Previous value
            new_value: New value
            user_id: User making the change
            request_id: Request correlation ID
        """
        if not self._enabled:
            return

        if not affected_ecosystems:
            return

        try:
            log_entry = SettingsChangeLog(
                entity_type="ecosystem",
                entity_id=source_ecosystem_id,
                ecosystem_id=source_ecosystem_id,
                setting_path=f"{setting_type}.{setting_name}",
                setting_category=setting_type,
                old_value=self._safe_preview(old_value),
                new_value={
                    "value": self._safe_preview(new_value),
                    "propagation": {
                        "type": "cascade_update",
                        "affected_count": len(affected_ecosystems),
                        "affected_ecosystems": affected_ecosystems[:10],  # Limit for large deployments
                    },
                },
                change_source="admin_propagation",
                changed_at=datetime.now(timezone.utc),
                changed_by=user_id,
                change_reason=f"Admin setting change propagating to {len(affected_ecosystems)} ecosystem(s)",
                request_id=request_id,
            )
            self.db.add(log_entry)
            self.db.flush()

            logger.info(
                f"Audit: Setting propagation {setting_type}.{setting_name} "
                f"from admin to {len(affected_ecosystems)} ecosystem(s)"
            )
        except Exception as e:
            logger.warning(f"Failed to log setting propagation: {e}")

    def get_cross_ecosystem_audit_log(
        self,
        ecosystem_id: Optional[int] = None,
        setting_type: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Dict[str, Any]]:
        """
        Retrieve cross-ecosystem audit log entries.

        Args:
            ecosystem_id: Filter by ecosystem
            setting_type: Filter by setting type
            limit: Max entries to return
            offset: Pagination offset

        Returns:
            List of audit log entries
        """
        query = self.db.query(SettingsChangeLog).filter(
            SettingsChangeLog.change_source.in_(
                ["cascade", "credential_access", "admin_propagation"]
            )
        )

        if ecosystem_id:
            query = query.filter(SettingsChangeLog.ecosystem_id == ecosystem_id)

        if setting_type:
            query = query.filter(SettingsChangeLog.setting_category == setting_type)

        query = query.order_by(SettingsChangeLog.changed_at.desc())
        query = query.offset(offset).limit(limit)

        results = []
        for entry in query.all():
            results.append({
                "id": entry.id,
                "entity_type": entry.entity_type,
                "entity_id": entry.entity_id,
                "ecosystem_id": entry.ecosystem_id,
                "setting_path": entry.setting_path,
                "setting_category": entry.setting_category,
                "old_value": entry.old_value,
                "new_value": entry.new_value,
                "change_source": entry.change_source,
                "changed_at": entry.changed_at.isoformat() if entry.changed_at else None,
                "changed_by": entry.changed_by,
                "change_reason": entry.change_reason,
                "request_id": entry.request_id,
            })

        return results

    def _safe_preview(self, value: Any, max_length: int = 100) -> Any:
        """Create a safe preview of a value for logging."""
        if value is None:
            return None

        if isinstance(value, dict):
            # Redact sensitive keys
            sensitive_keys = {"password", "secret", "key", "token", "credential", "api_key"}
            safe_dict = {}
            for k, v in value.items():
                if any(s in k.lower() for s in sensitive_keys):
                    safe_dict[k] = "[REDACTED]"
                else:
                    safe_dict[k] = self._safe_preview(v, max_length)
            return safe_dict

        if isinstance(value, str) and len(value) > max_length:
            return value[:max_length] + "..."

        return value

    def disable(self) -> None:
        """Disable audit logging (for bulk operations)."""
        self._enabled = False

    def enable(self) -> None:
        """Re-enable audit logging."""
        self._enabled = True


def get_cross_ecosystem_audit_service(db: Session) -> CrossEcosystemAuditService:
    """Get instance of cross-ecosystem audit service."""
    return CrossEcosystemAuditService(db)
