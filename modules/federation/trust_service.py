"""
Federation Trust Service

Central service for managing federation trust, permissions, reputation,
and the master kill switch. This is the control plane for all federation activity.
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, func
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


class FederationTrustService:
    """
    Manages federation trust, permissions, and system controls.

    Responsibilities:
    - Master kill switch and maintenance mode
    - Trust-based permission gating
    - Automatic trust demotion on failures
    - Reputation score calculation
    - Abuse reporting and auto-blocking
    - Circuit breaker pattern for failing peers
    """

    # Trust level hierarchy (higher = more trusted)
    TRUST_LEVELS = {
        "blocked": 0,
        "unknown": 1,
        "verified": 2,
        "trusted": 3,
    }

    # Linked environment permissions (auto-granted)
    LINKED_ENV_PERMISSIONS = {
        "allow_agent_migration": True,
        "allow_data_sync": True,
        "allow_config_push": True,
        "allow_schema_compare": True,
    }

    def __init__(self, db: Session):
        self.db = db
        self._config_cache = None
        self._config_cache_time = None
        self._cache_ttl_seconds = 60  # Refresh config every 60 seconds

    # =========================================================================
    # Configuration Management
    # =========================================================================

    def get_config(self, force_refresh: bool = False) -> "FederationConfig":
        """
        Get the active federation configuration.

        Uses caching to avoid repeated DB queries.
        """
        from modules.models import FederationConfig

        now = datetime.now(timezone.utc)

        # Return cached config if still valid
        if (
            not force_refresh
            and self._config_cache is not None
            and self._config_cache_time is not None
            and (now - self._config_cache_time).total_seconds() < self._cache_ttl_seconds
        ):
            return self._config_cache

        # Fetch from DB
        config = self.db.query(FederationConfig).filter(
            FederationConfig.is_active == True
        ).first()

        if not config:
            # Create default config if none exists
            config = self._create_default_config()

        self._config_cache = config
        self._config_cache_time = now

        return config

    def _create_default_config(self) -> "FederationConfig":
        """Create default federation config from YAML settings."""
        from modules.models import FederationConfig
        from modules.seeding.seed_federation_settings import federation_config_fields_from_yaml

        fields = federation_config_fields_from_yaml()
        config = FederationConfig(**fields)

        self.db.add(config)
        self.db.commit()
        self.db.refresh(config)

        logger.info("[FederationTrust] Created FederationConfig from YAML defaults")
        return config

    def update_config(self, updates: Dict[str, Any], user_id: Optional[int] = None) -> "FederationConfig":
        """Update federation configuration."""
        config = self.get_config(force_refresh=True)

        for key, value in updates.items():
            if hasattr(config, key):
                setattr(config, key, value)

        config.updated_at = datetime.now(timezone.utc)
        self.db.commit()
        self.db.refresh(config)

        # Clear cache
        self._config_cache = None

        logger.info(f"[FederationTrust] Config updated: {list(updates.keys())}")
        return config

    # =========================================================================
    # Kill Switch and Maintenance Mode
    # =========================================================================

    def activate_kill_switch(
        self,
        reason: str,
        user_id: Optional[int] = None,
    ) -> "FederationConfig":
        """
        Activate the federation kill switch.

        This immediately disables ALL federation activity including:
        - Inbound A2A requests
        - Outbound agent invocations
        - Federated search
        - Gossip protocol

        Args:
            reason: Why federation is being disabled
            user_id: ID of user activating the switch (or None for system)

        Returns:
            Updated config
        """
        config = self.get_config(force_refresh=True)

        config.federation_enabled = False
        config.kill_switch_reason = reason
        config.kill_switch_at = datetime.now(timezone.utc)
        config.kill_switch_by_id = user_id

        self.db.commit()
        self._config_cache = None

        logger.warning(f"[FederationTrust] KILL SWITCH ACTIVATED: {reason}")
        return config

    def deactivate_kill_switch(self, user_id: Optional[int] = None) -> "FederationConfig":
        """Deactivate the federation kill switch and re-enable federation."""
        config = self.get_config(force_refresh=True)

        previous_reason = config.kill_switch_reason

        config.federation_enabled = True
        config.kill_switch_reason = None
        config.kill_switch_at = None
        config.kill_switch_by_id = None

        self.db.commit()
        self._config_cache = None

        logger.info(f"[FederationTrust] Kill switch deactivated (was: {previous_reason})")
        return config

    def enable_maintenance_mode(
        self,
        message: str,
        end_time: Optional[datetime] = None,
    ) -> "FederationConfig":
        """Enable maintenance mode for federation."""
        config = self.get_config(force_refresh=True)

        config.maintenance_mode = True
        config.maintenance_message = message
        config.maintenance_end_at = end_time

        self.db.commit()
        self._config_cache = None

        logger.info(f"[FederationTrust] Maintenance mode enabled: {message}")
        return config

    def disable_maintenance_mode(self) -> "FederationConfig":
        """Disable maintenance mode."""
        config = self.get_config(force_refresh=True)

        config.maintenance_mode = False
        config.maintenance_message = None
        config.maintenance_end_at = None

        self.db.commit()
        self._config_cache = None

        logger.info("[FederationTrust] Maintenance mode disabled")
        return config

    def is_federation_enabled(self) -> Tuple[bool, Optional[str]]:
        """
        Check if federation is currently enabled.

        Returns:
            (enabled, reason_if_disabled)
        """
        config = self.get_config()

        if not config.federation_enabled:
            return False, config.kill_switch_reason or "Federation disabled"

        if config.maintenance_mode:
            return False, config.maintenance_message or "Maintenance mode"

        return True, None

    # =========================================================================
    # Permission Checking
    # =========================================================================

    def check_inbound_permission(
        self,
        instance_id: str,
        operation: str,
        peer: Optional["FederatedPeer"] = None,
    ) -> Tuple[bool, Optional[str]]:
        """
        Check if an inbound operation from a remote instance is allowed.

        Args:
            instance_id: Remote instance ID
            operation: Operation type (invoke, search, content_access, etc.)
            peer: Optional cached FederatedPeer object

        Returns:
            (allowed, error_message)
        """
        from modules.models import FederatedPeer

        # Check master switch
        enabled, reason = self.is_federation_enabled()
        if not enabled:
            return False, reason

        config = self.get_config()

        # Check inbound enabled
        if not config.inbound_settings.get("enabled", True):
            return False, "Inbound federation disabled"

        # Get peer if not provided
        if peer is None:
            peer = self.db.query(FederatedPeer).filter(
                FederatedPeer.instance_id == instance_id
            ).first()

        # Check peer trust level
        if peer:
            if peer.trust_level == "blocked":
                return False, "Peer is blocked"

            # Linked environments get elevated permissions automatically
            if peer.is_linked_environment and peer.trust_level == "trusted":
                # Linked environments bypass most permission checks
                logger.debug(f"[FederationTrust] Linked environment {peer.instance_id[:8]} granted {operation}")
                return True, None

            # Check operation-specific settings
            if operation in ("invoke", "send_message"):
                if not peer.allow_inbound_invocations:
                    return False, "Inbound invocations disabled for this peer"

                # Check if trusted required
                a2a_settings = config.inbound_settings.get("a2a", {})
                if a2a_settings.get("require_authentication", True):
                    if peer.trust_level not in ("verified", "trusted"):
                        return False, f"Trust level '{peer.trust_level}' insufficient for invocation"

            elif operation in ("search",):
                if not peer.allow_inbound_search:
                    return False, "Inbound search disabled for this peer"

            elif operation in ("content_access", "content_read", "content_rag"):
                content_settings = config.inbound_settings.get("content_access", {})
                if not content_settings.get("enabled", True):
                    return False, "Content access disabled"
                if content_settings.get("require_trusted_peer", True):
                    if peer.trust_level not in ("verified", "trusted"):
                        return False, "Trusted peer required for content access"

            # Linked environment specific operations
            elif operation in ("agent_migration", "data_sync", "config_push", "schema_compare"):
                return self.verify_linked_environment_permission(peer, operation)

        else:
            # Unknown peer - check if anonymous allowed
            a2a_settings = config.inbound_settings.get("a2a", {})
            if operation == "discovery":
                if not a2a_settings.get("allow_anonymous_discovery", True):
                    return False, "Anonymous discovery disabled"
            else:
                if a2a_settings.get("require_authentication", True):
                    return False, "Authentication required"

        return True, None

    def check_outbound_permission(
        self,
        instance_id: str,
        operation: str,
        peer: Optional["FederatedPeer"] = None,
    ) -> Tuple[bool, Optional[str]]:
        """
        Check if an outbound operation to a remote instance is allowed.

        Args:
            instance_id: Remote instance ID
            operation: Operation type
            peer: Optional cached FederatedPeer object

        Returns:
            (allowed, error_message)
        """
        from modules.models import FederatedPeer

        # Check master switch
        enabled, reason = self.is_federation_enabled()
        if not enabled:
            return False, reason

        config = self.get_config()

        # Check outbound enabled
        if not config.outbound_settings.get("enabled", True):
            return False, "Outbound federation disabled"

        # Get peer if not provided
        if peer is None:
            peer = self.db.query(FederatedPeer).filter(
                FederatedPeer.instance_id == instance_id
            ).first()

        if not peer:
            return False, "Unknown peer"

        if peer.trust_level == "blocked":
            return False, "Peer is blocked"

        if not peer.is_reachable:
            return False, "Peer is unreachable"

        # Linked environments get elevated permissions automatically
        if peer.is_linked_environment and peer.trust_level == "trusted":
            # Linked environments bypass most permission checks
            logger.debug(f"[FederationTrust] Linked environment {peer.instance_id[:8]} granted outbound {operation}")
            return True, None

        # Check operation-specific
        if operation in ("invoke",):
            inv_settings = config.outbound_settings.get("invocation", {})
            if not inv_settings.get("enabled", True):
                return False, "Outbound invocation disabled"
            if not peer.allow_outbound_invocations:
                return False, "Outbound invocations disabled for this peer"
            if inv_settings.get("require_trusted_peer", True):
                if peer.trust_level != "trusted":
                    return False, "Trusted peer required for invocation"

        elif operation in ("search",):
            search_settings = config.outbound_settings.get("search", {})
            if not search_settings.get("enabled", True):
                return False, "Outbound search disabled"
            if not peer.allow_outbound_search:
                return False, "Outbound search disabled for this peer"

        elif operation in ("gossip",):
            gossip_settings = config.outbound_settings.get("gossip", {})
            if not gossip_settings.get("enabled", True):
                return False, "Gossip protocol disabled"

        # Linked environment specific operations
        elif operation in ("agent_migration", "data_sync", "config_push", "schema_compare"):
            return self.verify_linked_environment_permission(peer, operation)

        return True, None

    # =========================================================================
    # Trust Management
    # =========================================================================

    def set_trust_level(
        self,
        peer_id: int,
        trust_level: str,
        notes: Optional[str] = None,
        user_id: Optional[int] = None,
    ) -> Optional["FederatedPeer"]:
        """
        Manually set trust level for a peer.

        Args:
            peer_id: Peer database ID
            trust_level: New trust level
            notes: Optional notes explaining the change
            user_id: ID of user making the change

        Returns:
            Updated peer or None if not found
        """
        from modules.models import FederatedPeer

        if trust_level not in self.TRUST_LEVELS:
            raise ValueError(f"Invalid trust level: {trust_level}")

        peer = self.db.query(FederatedPeer).filter(FederatedPeer.id == peer_id).first()
        if not peer:
            return None

        old_level = peer.trust_level
        peer.trust_level = trust_level
        peer.trust_notes = notes
        peer.trust_changed_at = datetime.now(timezone.utc)
        peer.trust_changed_by_id = user_id

        self.db.commit()

        logger.info(f"[FederationTrust] Peer {peer.instance_id[:8]} trust: {old_level} -> {trust_level}")
        return peer

    def record_interaction_result(
        self,
        peer_id: int,
        success: bool,
        response_time_ms: Optional[int] = None,
    ) -> None:
        """
        Record the result of an interaction with a peer.

        Updates reputation score and checks for auto-demotion.
        """
        from modules.models import FederatedPeer

        peer = self.db.query(FederatedPeer).filter(FederatedPeer.id == peer_id).first()
        if not peer:
            return

        config = self.get_config()
        trust_settings = config.trust_settings or {}
        reputation_settings = trust_settings.get("reputation", {})

        # Update reputation if enabled
        if reputation_settings.get("enabled", True):
            if success:
                weight = reputation_settings.get("success_weight", 0.1)
                peer.reputation_score = min(
                    reputation_settings.get("max_score", 1.0),
                    (peer.reputation_score or 0.5) + weight
                )
                peer.consecutive_failures = 0
            else:
                weight = reputation_settings.get("failure_weight", 0.2)
                peer.reputation_score = max(
                    reputation_settings.get("min_score", 0.0),
                    (peer.reputation_score or 0.5) - weight
                )
                peer.consecutive_failures = (peer.consecutive_failures or 0) + 1

            peer.reputation_updated_at = datetime.now(timezone.utc)

        # Check for auto-demotion
        demotion_settings = trust_settings.get("demotion", {})
        if demotion_settings.get("enabled", True) and not success:
            threshold = demotion_settings.get("consecutive_failures_threshold", 5)
            if peer.consecutive_failures >= threshold:
                demote_to = demotion_settings.get("demote_to", "unknown")
                if self.TRUST_LEVELS.get(peer.trust_level, 0) > self.TRUST_LEVELS.get(demote_to, 0):
                    self._demote_peer(peer, demote_to, f"Auto-demoted after {threshold} consecutive failures")

        self.db.commit()

    def _demote_peer(self, peer: "FederatedPeer", new_level: str, reason: str) -> None:
        """Demote a peer to a lower trust level."""
        old_level = peer.trust_level
        peer.trust_level = new_level
        peer.trust_notes = reason
        peer.trust_changed_at = datetime.now(timezone.utc)

        logger.warning(f"[FederationTrust] Auto-demoted peer {peer.instance_id[:8]}: {old_level} -> {new_level} ({reason})")

    # =========================================================================
    # Linked Environment Trust (Organization-based)
    # =========================================================================

    def check_and_apply_linked_environment_trust(
        self,
        instance_card: Dict[str, Any],
        peer: Optional["FederatedPeer"] = None,
    ) -> Tuple[bool, Optional["FederatedPeer"], Optional[str]]:
        """
        Check if an Instance Card represents a linked environment and auto-trust.

        Called when receiving an Instance Card from a remote instance to check
        if they belong to the same organization. If they do, the peer is
        automatically elevated to 'trusted' status with linked environment
        permissions.

        Args:
            instance_card: The Instance Card JSON payload
            peer: Optional existing FederatedPeer record

        Returns:
            Tuple of (is_linked, peer_record, error_message)
        """
        from modules.models import FederatedPeer
        from modules.services.organization_identity_service import OrganizationIdentityService

        try:
            org_service = OrganizationIdentityService(self.db)

            # Check if we're a member of any organization
            if not org_service.is_organization_member():
                return False, peer, "Not a member of any organization"

            # Verify org membership in the Instance Card
            is_linked, env_role, error = org_service.verify_organization_membership(instance_card)

            if not is_linked:
                return False, peer, error

            # Get or create peer record
            instance_id = instance_card.get("instance_id")
            if not peer:
                peer = self.db.query(FederatedPeer).filter(
                    FederatedPeer.instance_id == instance_id
                ).first()

            # Get our org info
            org = org_service.get_organization()
            org_block = instance_card.get("organization", {})

            now = datetime.now(timezone.utc)

            if peer:
                # Update existing peer with linked environment info
                peer.is_linked_environment = True
                peer.linked_org_id = org.org_id
                peer.linked_env_role = env_role
                peer.linked_env_name = org_block.get("environment_name")
                peer.linked_env_verified_at = now
                peer.linked_org_signature = org_block.get("org_signature")

                # Auto-trust linked environments
                if peer.trust_level != "trusted":
                    old_level = peer.trust_level
                    peer.trust_level = "trusted"
                    peer.trust_notes = f"Auto-trusted: verified linked environment ({env_role})"
                    peer.trust_changed_at = now
                    logger.info(
                        f"[FederationTrust] Auto-trusted linked environment: "
                        f"{peer.instance_id[:8]} ({env_role}) {old_level} -> trusted"
                    )

                # Grant linked environment permissions
                peer.linked_allow_agent_migration = self.LINKED_ENV_PERMISSIONS.get("allow_agent_migration", True)
                peer.linked_allow_data_sync = self.LINKED_ENV_PERMISSIONS.get("allow_data_sync", True)
                peer.linked_allow_config_push = self.LINKED_ENV_PERMISSIONS.get("allow_config_push", True)
                peer.linked_allow_schema_compare = self.LINKED_ENV_PERMISSIONS.get("allow_schema_compare", True)

                # Also update standard permissions
                peer.allow_inbound_invocations = True
                peer.allow_outbound_invocations = True
                peer.allow_inbound_search = True
                peer.allow_outbound_search = True

            else:
                # Create new peer as trusted linked environment
                peer = FederatedPeer(
                    instance_id=instance_id,
                    base_url=instance_card.get("endpoints", {}).get("a2a_base"),
                    public_key=instance_card.get("public_key"),
                    key_version=instance_card.get("key_version", 1),
                    display_name=org_block.get("environment_name"),
                    trust_level="trusted",
                    trust_notes=f"Auto-trusted: verified linked environment ({env_role})",
                    trust_changed_at=now,
                    last_verified=now,
                    last_seen=now,
                    is_reachable=True,
                    is_linked_environment=True,
                    linked_org_id=org.org_id,
                    linked_env_role=env_role,
                    linked_env_name=org_block.get("environment_name"),
                    linked_env_verified_at=now,
                    linked_org_signature=org_block.get("org_signature"),
                    linked_allow_agent_migration=True,
                    linked_allow_data_sync=True,
                    linked_allow_config_push=True,
                    linked_allow_schema_compare=True,
                    allow_inbound_invocations=True,
                    allow_outbound_invocations=True,
                    allow_inbound_search=True,
                    allow_outbound_search=True,
                    added_by="org_enrollment",
                )
                self.db.add(peer)

                logger.info(
                    f"[FederationTrust] Created trusted linked environment peer: "
                    f"{instance_id[:8]} ({env_role})"
                )

            self.db.commit()
            return True, peer, None

        except Exception as e:
            logger.error(f"[FederationTrust] Error checking linked environment: {e}")
            return False, peer, str(e)

    def verify_linked_environment_permission(
        self,
        peer: "FederatedPeer",
        operation: str,
    ) -> Tuple[bool, Optional[str]]:
        """
        Check if a linked environment operation is permitted.

        Linked environments can perform special operations like agent migration,
        data sync, config push, and schema comparison.

        Args:
            peer: The FederatedPeer record
            operation: Operation type (agent_migration, data_sync, config_push, schema_compare)

        Returns:
            (allowed, error_message)
        """
        if not peer.is_linked_environment:
            return False, "Not a linked environment"

        # Map operations to permission fields
        permission_map = {
            "agent_migration": peer.linked_allow_agent_migration,
            "data_sync": peer.linked_allow_data_sync,
            "config_push": peer.linked_allow_config_push,
            "schema_compare": peer.linked_allow_schema_compare,
        }

        permission = permission_map.get(operation)
        if permission is None:
            return False, f"Unknown linked environment operation: {operation}"

        if not permission:
            return False, f"Operation '{operation}' not permitted for this linked environment"

        return True, None

    def get_linked_environments(self) -> List["FederatedPeer"]:
        """Get all linked environment peers."""
        from modules.models import FederatedPeer

        return self.db.query(FederatedPeer).filter(
            FederatedPeer.is_linked_environment == True,
            FederatedPeer.trust_level != "blocked",
        ).all()

    def revoke_linked_environment_trust(
        self,
        instance_id: str,
        reason: str,
        user_id: Optional[int] = None,
    ) -> Tuple[bool, Optional[str]]:
        """
        Revoke linked environment status for a peer.

        This demotes the peer from automatic trust and removes linked
        environment permissions. The peer remains in the directory but
        is treated as a normal federated peer.

        Args:
            instance_id: Instance ID to revoke
            reason: Reason for revocation
            user_id: User performing the revocation

        Returns:
            (success, error_message)
        """
        from modules.models import FederatedPeer

        peer = self.db.query(FederatedPeer).filter(
            FederatedPeer.instance_id == instance_id
        ).first()

        if not peer:
            return False, "Peer not found"

        if not peer.is_linked_environment:
            return False, "Peer is not a linked environment"

        now = datetime.now(timezone.utc)

        # Clear linked environment status
        peer.is_linked_environment = False
        peer.linked_env_verified_at = None
        peer.linked_org_signature = None
        peer.linked_allow_agent_migration = False
        peer.linked_allow_data_sync = False
        peer.linked_allow_config_push = False
        peer.linked_allow_schema_compare = False

        # Demote trust level
        old_level = peer.trust_level
        peer.trust_level = "verified"
        peer.trust_notes = f"Linked environment status revoked: {reason}"
        peer.trust_changed_at = now
        peer.trust_changed_by_id = user_id

        self.db.commit()

        logger.warning(
            f"[FederationTrust] Revoked linked environment trust for "
            f"{instance_id[:8]}: {old_level} -> verified ({reason})"
        )

        return True, None

    # =========================================================================
    # Abuse Reporting
    # =========================================================================

    def report_abuse(
        self,
        instance_id: str,
        category: str,
        description: Optional[str] = None,
        severity: str = "medium",
        evidence: Optional[Dict] = None,
        trace_id: Optional[str] = None,
        reported_by_user_id: Optional[int] = None,
        reported_by_agent_id: Optional[int] = None,
        reported_by_system: bool = False,
    ) -> "FederationAbuseReport":
        """
        File an abuse report against a federated peer.

        May trigger automatic blocking if threshold reached.
        """
        from modules.models import FederationAbuseReport, FederatedPeer

        # Get peer
        peer = self.db.query(FederatedPeer).filter(
            FederatedPeer.instance_id == instance_id
        ).first()

        report = FederationAbuseReport(
            peer_id=peer.id if peer else None,
            instance_id=instance_id,
            category=category,
            severity=severity,
            description=description,
            evidence=evidence or {},
            trace_id=trace_id,
            reported_by_user_id=reported_by_user_id,
            reported_by_agent_id=reported_by_agent_id,
            reported_by_system=reported_by_system,
            status="open",
        )
        self.db.add(report)
        self.db.commit()

        logger.info(f"[FederationTrust] Abuse report filed: {category} against {instance_id[:8]}")

        # Check for auto-block
        self._check_auto_block(instance_id, peer)

        return report

    def _check_auto_block(self, instance_id: str, peer: Optional["FederatedPeer"]) -> None:
        """Check if peer should be auto-blocked based on abuse reports."""
        from modules.models import FederationAbuseReport

        config = self.get_config()
        auto_block = config.trust_settings.get("auto_block", {})

        if not auto_block.get("enabled", True):
            return

        threshold = auto_block.get("abuse_reports_threshold", 3)

        # Count open reports
        open_reports = self.db.query(func.count(FederationAbuseReport.id)).filter(
            and_(
                FederationAbuseReport.instance_id == instance_id,
                FederationAbuseReport.status == "open",
            )
        ).scalar() or 0

        if open_reports >= threshold:
            if peer and peer.trust_level != "blocked":
                old_level = peer.trust_level
                peer.trust_level = "blocked"
                peer.trust_notes = f"Auto-blocked: {open_reports} abuse reports"
                peer.trust_changed_at = datetime.now(timezone.utc)
                self.db.commit()

                logger.warning(f"[FederationTrust] Auto-blocked peer {instance_id[:8]} ({open_reports} abuse reports)")

    def resolve_abuse_report(
        self,
        report_id: int,
        resolution: str,
        notes: Optional[str] = None,
        action: Optional[str] = None,
        user_id: Optional[int] = None,
    ) -> Optional["FederationAbuseReport"]:
        """Resolve an abuse report."""
        from modules.models import FederationAbuseReport

        report = self.db.query(FederationAbuseReport).filter(
            FederationAbuseReport.id == report_id
        ).first()

        if not report:
            return None

        report.status = "resolved"
        report.resolution = resolution
        report.resolution_notes = notes
        report.action_taken = action
        report.resolved_by_id = user_id
        report.resolved_at = datetime.now(timezone.utc)

        self.db.commit()

        logger.info(f"[FederationTrust] Abuse report {report_id} resolved: {resolution}")
        return report

    # =========================================================================
    # Reputation Management
    # =========================================================================

    def update_all_reputation_scores(self) -> Dict[str, int]:
        """
        Update reputation scores for all peers.

        Called by scheduled task to apply decay and recalculate scores.
        """
        from modules.models import FederatedPeer

        config = self.get_config()
        reputation_settings = config.trust_settings.get("reputation", {})

        if not reputation_settings.get("enabled", True):
            return {"updated": 0, "skipped": 0}

        decay_rate = reputation_settings.get("decay_rate_per_day", 0.01)
        baseline = 0.5  # Scores decay toward 0.5

        peers = self.db.query(FederatedPeer).filter(
            FederatedPeer.trust_level != "blocked"
        ).all()

        updated = 0
        for peer in peers:
            current_score = peer.reputation_score or 0.5

            # Apply decay toward baseline
            if current_score > baseline:
                peer.reputation_score = max(baseline, current_score - decay_rate)
                updated += 1
            elif current_score < baseline:
                peer.reputation_score = min(baseline, current_score + decay_rate)
                updated += 1

        self.db.commit()

        logger.info(f"[FederationTrust] Updated reputation scores for {updated} peers")
        return {"updated": updated, "total_peers": len(peers)}

    # =========================================================================
    # Statistics and Reporting
    # =========================================================================

    def get_federation_status(self) -> Dict[str, Any]:
        """Get comprehensive federation status for admin dashboard."""
        from modules.models import FederatedPeer, FederationAbuseReport, A2ATask, OrganizationIdentity

        config = self.get_config()

        # Peer stats
        total_peers = self.db.query(func.count(FederatedPeer.id)).scalar() or 0
        trusted_peers = self.db.query(func.count(FederatedPeer.id)).filter(
            FederatedPeer.trust_level == "trusted"
        ).scalar() or 0
        blocked_peers = self.db.query(func.count(FederatedPeer.id)).filter(
            FederatedPeer.trust_level == "blocked"
        ).scalar() or 0
        reachable_peers = self.db.query(func.count(FederatedPeer.id)).filter(
            FederatedPeer.is_reachable == True
        ).scalar() or 0

        # Linked environment stats
        linked_peers = self.db.query(func.count(FederatedPeer.id)).filter(
            FederatedPeer.is_linked_environment == True,
            FederatedPeer.trust_level != "blocked",
        ).scalar() or 0

        # Abuse stats
        open_reports = self.db.query(func.count(FederationAbuseReport.id)).filter(
            FederationAbuseReport.status == "open"
        ).scalar() or 0

        # A2A task stats
        active_tasks = self.db.query(func.count(A2ATask.id)).filter(
            A2ATask.status.in_(["submitted", "working"])
        ).scalar() or 0

        # Organization info
        org = self.db.query(OrganizationIdentity).first()
        org_info = None
        if org:
            org_info = {
                "org_id": org.org_id,
                "display_name": org.display_name,
                "is_root": org.is_root_instance,
                "our_role": org.our_env_role,
                "our_name": org.our_env_name,
                "enrolled": org.our_membership_signature is not None,
            }

        return {
            "enabled": config.federation_enabled,
            "maintenance_mode": config.maintenance_mode,
            "maintenance_message": config.maintenance_message,
            "kill_switch_active": not config.federation_enabled,
            "kill_switch_reason": config.kill_switch_reason,
            "kill_switch_at": config.kill_switch_at.isoformat() if config.kill_switch_at else None,
            "peers": {
                "total": total_peers,
                "trusted": trusted_peers,
                "blocked": blocked_peers,
                "reachable": reachable_peers,
                "linked_environments": linked_peers,
            },
            "organization": org_info,
            "abuse_reports": {
                "open": open_reports,
            },
            "tasks": {
                "active": active_tasks,
            },
            "settings": {
                "inbound_enabled": config.inbound_settings.get("enabled", True),
                "outbound_enabled": config.outbound_settings.get("enabled", True),
            },
        }


def get_trust_service(db: Session) -> FederationTrustService:
    """Factory function for trust service."""
    return FederationTrustService(db)
