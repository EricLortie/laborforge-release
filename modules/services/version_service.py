"""
Version Service - Universal entity versioning for all platform entities.

Provides version history, diff computation, workspace-based deployment,
rollback support, and fork/clone with lineage tracking.

Usage:
    service = VersionService(db, user_id=current_user.id)

    # Create a version
    version = await service.create_version(
        entity_type="agent",
        entity_id=123,
        change_summary="Updated persona and instructions",
    )

    # Deploy to production
    deployment = await service.deploy_version(
        entity_type="agent",
        entity_id=123,
        version_number=version.version_number,
        target_workspace="production",
    )

    # Rollback if needed
    await service.rollback("agent", 123, workspace="production", reason="Bug detected")
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Type, Union

from sqlalchemy.orm import Session
from sqlalchemy import and_, desc, func

from modules.models import (
    EntityVersion,
    Workspace,
    Deployment,
    SettingsChangeLog,
    Agent,
    Ecosystem,
    Skill,
    LangGraphWorkflow,
    JobTemplate,
    OperatingMode,
    MCPServerDefinition,
    SystemPromptTemplate,
    TenantPlugin,
    User,
)
from modules.import_package.security import (
    validate_capabilities,
    validate_instructions,
    scan_for_prompt_injection,
)

logger = logging.getLogger(__name__)


# Entity type to model mapping
ENTITY_MODELS: Dict[str, Type] = {
    "agent": Agent,
    "ecosystem": Ecosystem,
    "skill": Skill,
    "workflow": LangGraphWorkflow,
    "job": JobTemplate,
    "mcp_server_definition": MCPServerDefinition,
    "system_prompt_template": SystemPromptTemplate,
    "operating_mode": OperatingMode,
    "plugin": TenantPlugin,
}

# Fields to snapshot per entity type
# Based on actual model fields from modules/models.py
SNAPSHOT_FIELDS: Dict[str, List[str]] = {
    "agent": [
        # Identity
        "slug", "canonical_id", "name", "email",
        # Status
        "enabled", "is_platform_agent",
        # Persona
        "persona", "instructions", "public_description",
        # Model config
        "provider", "model", "response_format", "confidence",
        # Capabilities
        "capabilities", "tools", "memory_scope",
        # Access policy
        "access_level", "access_config", "chat_policy", "chat_rate_limits",
        "fork_policy", "embed_policy", "listed", "featured", "tags",
        # Settings
        "settings", "avatar_config", "avatar_url", "avatar_enabled",
        "tool_prompt_template",
        # Lifecycle
        "lifecycle_enabled", "lifespan_days", "lifecycle_restrictions",
        # Federation
        "ap_federation_enabled", "ap_auto_publish_posts", "ap_auto_publish_summaries",
    ],
    "ecosystem": [
        # Identity
        "slug", "canonical_id", "name", "description", "tagline",
        # Status
        "is_active",
        # Settings (from JSONB settings column)
        "settings",
        # Branding
        "logo_url", "cover_photo_url",
        # Access
        "access_level", "listed", "interaction_policy",
        # Federation
        "ap_federation_enabled", "a2a_enabled",
        # Content
        "content_publicly_searchable",
    ],
    "skill": [
        # Identity
        "slug", "canonical_id", "name", "description", "category",
        # Definition
        "prompt_template", "input_schema", "output_schema", "output_format",
        # Requirements
        "required_tools", "required_capabilities",
        # Access
        "visibility", "is_published", "fork_policy",
        # Version
        "version",
    ],
    "workflow": [
        # Identity
        "slug", "canonical_id", "name", "description",
        # Category and scheduling
        "workflow_category", "schedule_cron",
        # Definition
        "reactflow_definition", "langgraph_definition",
        # Status
        "is_active", "is_public", "is_system", "version",
        # Execution config
        "timeout_seconds", "max_retries",
        # Multi-agent
        "conversation_integration", "participant_config",
        # Subworkflow
        "can_be_called_as_subworkflow", "input_schema", "output_schema",
    ],
    "job": [
        # Identity
        "slug", "canonical_id", "display_name", "description", "category",
        # Visibility and assignment
        "visibility", "assignability",
        # MCP and tool configuration
        "mcp_requirements", "tool_policy", "workflow_policy",
        # Publishing
        "is_published",
    ],
    "mcp_server_definition": [
        # Identity
        "name", "canonical_id", "display_name", "description",
        # Server configuration
        "docker_image", "transport_type", "scope",
        # Classification
        "is_official", "is_internal",
        # Authentication
        "auth_type", "oauth_scopes",
        # Configuration schemas
        "required_secrets", "config_schema", "default_permissions",
        # Capabilities
        "capability_metadata", "default_capability_tags",
        # Costs
        "default_action_point_cost",
    ],
    "system_prompt_template": [
        # Identity
        "template_key", "canonical_id", "template_type", "name", "description",
        # Content
        "content", "variables",
        # Classification
        "is_system_template",
    ],
    "operating_mode": [
        # Identity
        "slug", "canonical_id", "display_name", "description", "category",
        # Visibility and assignment
        "visibility", "assignability",
        # Scoping payload (modes narrow tools/jobs/workflows + prompt posture)
        "tool_policy", "capability_policy", "job_policy", "workflow_policy",
        "prompt_addition", "skill_slugs", "model_tier", "enforcement",
        # Publishing
        "is_published",
    ],
    "plugin": [
        # Identity
        "slug", "canonical_id", "name", "description",
        # The auditable contract (mirrors PluginPackageManifest)
        "runtime", "target_ecosystem", "is_platform_agent",
        "entry_points", "requested_capabilities", "egress_allowlist",
        "limits", "source_files", "source_checksum",
        # Audit / approval + lifecycle
        "risk_score", "approval_state", "is_active",
        # Version + store
        "version", "visibility", "is_published", "listed",
        "tags",
    ],
}


class VersionService:
    """
    Universal versioning service for all platform entities.

    Provides:
    - Version creation with config snapshots
    - Version history and diff computation
    - Workspace-based deployment (dev/staging/prod)
    - Rollback support with audit trail
    - Fork/clone with lineage tracking
    - Cross-instance sync support for linked environments
    """

    def __init__(
        self,
        db: Session,
        user_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ):
        self.db = db
        self.user_id = user_id
        self.ecosystem_id = ecosystem_id

    def _get_entity(self, entity_type: str, entity_id: int) -> Any:
        """Get entity by type and ID."""
        model = ENTITY_MODELS.get(entity_type)
        if not model:
            raise ValueError(f"Unknown entity type: {entity_type}")
        return self.db.query(model).filter(model.id == entity_id).first()

    def _create_snapshot(self, entity: Any, entity_type: str) -> Dict[str, Any]:
        """Create configuration snapshot for entity."""
        fields = SNAPSHOT_FIELDS.get(entity_type, [])
        snapshot = {}

        for field in fields:
            value = getattr(entity, field, None)
            # Serialize non-JSON-native types
            if isinstance(value, datetime):
                value = value.isoformat()
            elif hasattr(value, "__dict__") and not isinstance(value, (dict, list)):
                # SQLAlchemy relationship or complex object
                continue
            snapshot[field] = value

        # Add entity metadata
        snapshot["_meta"] = {
            "entity_id": entity.id,
            "entity_type": entity_type,
            "snapshot_at": datetime.now(timezone.utc).isoformat(),
        }

        return snapshot

    def _validate_snapshot_security(
        self,
        snapshot: Dict[str, Any],
        entity_type: str,
        entity_id: int,
    ) -> None:
        """
        Validate a version snapshot before restoring it to an entity.

        Reruns the same security checks that apply at import time to prevent
        rollback from reintroducing unsafe configurations (prompt injection,
        over-permissioned capabilities, excessive instructions, etc.).

        Raises ValueError if the snapshot fails validation.
        """
        if entity_type != "agent":
            # Currently only agent snapshots have security-sensitive fields.
            # Ecosystem/skill/workflow/job snapshots don't contain prompts
            # that bypass the normal edit-time checks.
            return

        entity_slug = snapshot.get("slug") or snapshot.get("name") or str(entity_id)

        # --- Prompt injection in persona ---
        persona = snapshot.get("persona")
        if persona:
            result = scan_for_prompt_injection(persona, f"agent '{entity_slug}' persona")
            if not result.is_valid:
                raise ValueError(
                    f"Snapshot blocked: prompt injection detected in persona "
                    f"for agent '{entity_slug}': {result.errors}"
                )

        # --- Instructions validation (length + prompt injection) ---
        instructions = snapshot.get("instructions")
        if instructions:
            result = validate_instructions(instructions, entity_slug)
            if not result.is_valid:
                raise ValueError(
                    f"Snapshot blocked: instructions validation failed "
                    f"for agent '{entity_slug}': {result.errors}"
                )

        # --- Capability validation ---
        capabilities = snapshot.get("capabilities")
        if capabilities and isinstance(capabilities, list):
            result = validate_capabilities(capabilities, entity_slug)
            if not result.is_valid:
                raise ValueError(
                    f"Snapshot blocked: capability validation failed "
                    f"for agent '{entity_slug}': {result.errors}"
                )

        logger.debug(
            f"Snapshot security validation passed for {entity_type}:{entity_id}"
        )

    def _compute_hash(self, snapshot: Dict[str, Any]) -> str:
        """Compute SHA-256 hash of snapshot for deduplication."""
        # Exclude meta from hash computation for consistency
        hash_snapshot = {k: v for k, v in snapshot.items() if not k.startswith("_")}
        serialized = json.dumps(hash_snapshot, sort_keys=True, default=str)
        return hashlib.sha256(serialized.encode()).hexdigest()

    def _compute_diff(
        self,
        old_snapshot: Optional[Dict[str, Any]],
        new_snapshot: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Compute JSON diff between two snapshots."""
        # Exclude meta fields from diff
        old_clean = {k: v for k, v in (old_snapshot or {}).items() if not k.startswith("_")}
        new_clean = {k: v for k, v in new_snapshot.items() if not k.startswith("_")}

        if not old_clean:
            return {
                "type": "initial",
                "changed_fields": list(new_clean.keys()),
            }

        changed_fields = []
        diff = {}

        all_keys = set(old_clean.keys()) | set(new_clean.keys())
        for key in all_keys:
            old_val = old_clean.get(key)
            new_val = new_clean.get(key)
            if old_val != new_val:
                changed_fields.append(key)
                diff[key] = {"old": old_val, "new": new_val}

        return {
            "type": "update" if changed_fields else "no_change",
            "changed_fields": changed_fields,
            "diff": diff,
        }

    async def create_version(
        self,
        entity_type: str,
        entity_id: int,
        change_summary: str,
        version_label: Optional[str] = None,
        workspace: str = "development",
        auto_activate: bool = True,
        git_sha: Optional[str] = None,
    ) -> EntityVersion:
        """
        Create a new version of an entity.

        Args:
            entity_type: Type of entity (agent, ecosystem, skill, workflow)
            entity_id: ID of the entity
            change_summary: Description of what changed
            version_label: Optional semantic version label (e.g., v1.0.0)
            workspace: Target workspace (development, staging, production)
            auto_activate: Whether to activate this version immediately
            git_sha: Optional git commit SHA if synced from git

        Returns:
            The created EntityVersion

        Raises:
            ValueError: If entity not found or unknown entity type
        """
        entity = self._get_entity(entity_type, entity_id)
        if not entity:
            raise ValueError(f"{entity_type} with ID {entity_id} not found")

        # Get current max version number
        max_version_result = self.db.query(func.max(EntityVersion.version_number)).filter(
            EntityVersion.entity_type == entity_type,
            EntityVersion.entity_id == entity_id,
        ).scalar()
        new_version_number = (max_version_result or 0) + 1

        # Create snapshot
        snapshot = self._create_snapshot(entity, entity_type)
        config_hash = self._compute_hash(snapshot)

        # Check for duplicate (no actual changes)
        existing = self.db.query(EntityVersion).filter(
            EntityVersion.entity_type == entity_type,
            EntityVersion.entity_id == entity_id,
            EntityVersion.config_hash == config_hash,
        ).first()

        if existing:
            logger.info(
                f"No changes detected for {entity_type}:{entity_id}, "
                f"returning existing version {existing.version_number}"
            )
            return existing

        # Get previous version for diff
        previous = self.db.query(EntityVersion).filter(
            EntityVersion.entity_type == entity_type,
            EntityVersion.entity_id == entity_id,
        ).order_by(desc(EntityVersion.version_number)).first()

        previous_snapshot = previous.config_snapshot if previous else None
        diff_result = self._compute_diff(previous_snapshot, snapshot)

        # Deactivate current active version in this workspace if auto_activate
        if auto_activate:
            self.db.query(EntityVersion).filter(
                EntityVersion.entity_type == entity_type,
                EntityVersion.entity_id == entity_id,
                EntityVersion.workspace == workspace,
                EntityVersion.is_active == True,
            ).update({"is_active": False})

        # Get ecosystem_id from entity (JobTemplate uses owner_ecosystem_id)
        ecosystem_id = getattr(entity, "ecosystem_id", None)
        if ecosystem_id is None:
            ecosystem_id = getattr(entity, "owner_ecosystem_id", self.ecosystem_id)
        entity_slug = getattr(entity, "slug", str(entity_id))

        # Create new version
        now = datetime.now(timezone.utc)
        version = EntityVersion(
            entity_type=entity_type,
            entity_id=entity_id,
            entity_slug=entity_slug,
            ecosystem_id=ecosystem_id,
            version_number=new_version_number,
            version_label=version_label or f"v{new_version_number}",
            git_sha=git_sha,
            config_snapshot=snapshot,
            config_hash=config_hash,
            change_summary=change_summary,
            changed_fields=diff_result.get("changed_fields"),
            diff_from_previous=diff_result,
            workspace=workspace,
            is_active=auto_activate,
            deployed_at=now if auto_activate else None,
            deployed_by=self.user_id if auto_activate else None,
            parent_version_id=previous.id if previous else None,
            created_by=self.user_id,
        )

        self.db.add(version)
        self.db.commit()
        self.db.refresh(version)

        logger.info(
            f"Created version {new_version_number} for {entity_type}:{entity_slug} "
            f"(hash: {config_hash[:8]}...)"
        )

        return version

    async def get_history(
        self,
        entity_type: str,
        entity_id: int,
        workspace: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> List[EntityVersion]:
        """Get version history for an entity."""
        query = self.db.query(EntityVersion).filter(
            EntityVersion.entity_type == entity_type,
            EntityVersion.entity_id == entity_id,
        )

        if workspace:
            query = query.filter(EntityVersion.workspace == workspace)

        return (
            query
            .order_by(desc(EntityVersion.version_number))
            .offset(offset)
            .limit(limit)
            .all()
        )

    async def get_version(
        self,
        entity_type: str,
        entity_id: int,
        version_number: int,
    ) -> Optional[EntityVersion]:
        """Get a specific version."""
        return self.db.query(EntityVersion).filter(
            EntityVersion.entity_type == entity_type,
            EntityVersion.entity_id == entity_id,
            EntityVersion.version_number == version_number,
        ).first()

    async def get_version_by_id(self, version_id: int) -> Optional[EntityVersion]:
        """Get a version by its ID."""
        return self.db.query(EntityVersion).filter(
            EntityVersion.id == version_id
        ).first()

    async def get_active_version(
        self,
        entity_type: str,
        entity_id: int,
        workspace: str = "production",
    ) -> Optional[EntityVersion]:
        """Get the currently active version in a workspace."""
        return self.db.query(EntityVersion).filter(
            EntityVersion.entity_type == entity_type,
            EntityVersion.entity_id == entity_id,
            EntityVersion.workspace == workspace,
            EntityVersion.is_active == True,
        ).first()

    async def compare_versions(
        self,
        entity_type: str,
        entity_id: int,
        from_version: int,
        to_version: int,
    ) -> Dict[str, Any]:
        """Compare two versions and return detailed diff."""
        v1 = await self.get_version(entity_type, entity_id, from_version)
        v2 = await self.get_version(entity_type, entity_id, to_version)

        if not v1 or not v2:
            raise ValueError("One or both versions not found")

        diff = self._compute_diff(v1.config_snapshot, v2.config_snapshot)
        diff["from_version"] = from_version
        diff["to_version"] = to_version
        diff["from_label"] = v1.version_label
        diff["to_label"] = v2.version_label

        return diff

    async def get_or_create_workspace(
        self,
        name: str,
        ecosystem_id: Optional[int] = None,
        workspace_type: Optional[str] = None,
    ) -> Workspace:
        """Get or create a workspace."""
        eco_id = ecosystem_id or self.ecosystem_id

        workspace = self.db.query(Workspace).filter(
            Workspace.ecosystem_id == eco_id,
            Workspace.name == name,
        ).first()

        if workspace:
            return workspace

        workspace = Workspace(
            ecosystem_id=eco_id,
            name=name,
            workspace_type=workspace_type or name,
        )
        self.db.add(workspace)
        self.db.flush()
        return workspace

    async def deploy_version(
        self,
        entity_type: str,
        entity_id: int,
        version_number: int,
        target_workspace: str = "production",
        require_approval: bool = False,
        deployment_notes: Optional[str] = None,
    ) -> Deployment:
        """
        Deploy a version to a workspace.

        Args:
            entity_type: Type of entity
            entity_id: ID of the entity
            version_number: Version to deploy
            target_workspace: Target workspace name
            require_approval: Whether to require approval before activation
            deployment_notes: Optional notes about this deployment

        Returns:
            Deployment record
        """
        version = await self.get_version(entity_type, entity_id, version_number)
        if not version:
            raise ValueError(f"Version {version_number} not found")

        # Get or create target workspace
        entity = self._get_entity(entity_type, entity_id)
        ecosystem_id = getattr(entity, "ecosystem_id", None)
        if ecosystem_id is None:
            ecosystem_id = getattr(entity, "owner_ecosystem_id", self.ecosystem_id)
        workspace = await self.get_or_create_workspace(target_workspace, ecosystem_id)

        # Get current active version
        current_active = await self.get_active_version(entity_type, entity_id, target_workspace)
        from_version_num = current_active.version_number if current_active else None

        # Determine initial status
        needs_approval = require_approval or workspace.requires_approval
        status = "pending" if needs_approval else "deployed"
        now = datetime.now(timezone.utc)

        # Create deployment record
        deployment = Deployment(
            source_workspace_id=None,  # Could be set if promoting from another workspace
            target_workspace_id=workspace.id,
            entity_type=entity_type,
            entity_id=entity_id,
            entity_version_id=version.id,
            from_version=from_version_num,
            to_version=version_number,
            status=status,
            requested_by=self.user_id,
            deployed_at=now if status == "deployed" else None,
            deployment_notes=deployment_notes,
        )
        self.db.add(deployment)

        if status == "deployed":
            # Deactivate ALL active versions for this entity in target workspace
            # (use a direct UPDATE query to ensure it happens atomically)
            self.db.query(EntityVersion).filter(
                EntityVersion.entity_type == entity_type,
                EntityVersion.entity_id == entity_id,
                EntityVersion.workspace == target_workspace,
                EntityVersion.is_active == True,
            ).update({"is_active": False})

            # Flush deactivation before activating new version
            # This prevents unique constraint violations on the partial index
            self.db.flush()

            # Activate new version in this workspace
            version.workspace = target_workspace
            version.is_active = True
            version.deployed_at = now
            version.deployed_by = self.user_id

            # Update workspace active_versions tracking
            entity_slug = getattr(entity, "slug", str(entity_id))
            active_versions = workspace.active_versions or {}
            active_versions[f"{entity_type}:{entity_slug}"] = version.id
            workspace.active_versions = active_versions

            logger.info(
                f"Deployed {entity_type}:{entity_slug} v{version_number} to {target_workspace}"
            )

        self.db.commit()
        self.db.refresh(deployment)
        return deployment

    async def approve_deployment(
        self,
        deployment_id: int,
        approved: bool = True,
        reason: Optional[str] = None,
    ) -> Deployment:
        """Approve or reject a pending deployment."""
        deployment = self.db.query(Deployment).filter(
            Deployment.id == deployment_id
        ).first()

        if not deployment:
            raise ValueError(f"Deployment {deployment_id} not found")

        if deployment.status != "pending":
            raise ValueError(f"Deployment is not pending (status: {deployment.status})")

        now = datetime.now(timezone.utc)

        if approved:
            deployment.status = "approved"
            deployment.approved_at = now
            deployment.approved_by = self.user_id

            # Actually deploy the version
            version = await self.get_version_by_id(deployment.entity_version_id)
            target_ws_name = deployment.target_workspace.name

            # Deactivate ALL active versions for this entity in target workspace
            self.db.query(EntityVersion).filter(
                EntityVersion.entity_type == deployment.entity_type,
                EntityVersion.entity_id == deployment.entity_id,
                EntityVersion.workspace == target_ws_name,
                EntityVersion.is_active == True,
            ).update({"is_active": False})

            # Flush deactivation before activating
            self.db.flush()

            version.workspace = target_ws_name
            version.is_active = True
            version.deployed_at = now
            version.deployed_by = self.user_id

            deployment.status = "deployed"
            deployment.deployed_at = now
        else:
            deployment.status = "rejected"
            deployment.rejected_at = now
            deployment.rejected_by = self.user_id
            deployment.rejection_reason = reason

        self.db.commit()
        self.db.refresh(deployment)
        return deployment

    async def rollback(
        self,
        entity_type: str,
        entity_id: int,
        target_version: Optional[int] = None,
        workspace: str = "production",
        reason: str = "",
    ) -> Deployment:
        """
        Rollback to a previous version.

        Args:
            entity_type: Type of entity
            entity_id: ID of the entity
            target_version: Version to rollback to (default: previous version)
            workspace: Workspace to rollback in
            reason: Reason for rollback

        Returns:
            Deployment record for the rollback
        """
        current = await self.get_active_version(entity_type, entity_id, workspace)
        if not current:
            raise ValueError(f"No active version in {workspace}")

        if target_version is None:
            # Rollback to previous version
            target_version = current.version_number - 1
            if target_version < 1:
                raise ValueError("No previous version to rollback to")

        target = await self.get_version(entity_type, entity_id, target_version)
        if not target:
            raise ValueError(f"Target version {target_version} not found")

        # Get the deployment that brought us to the current version
        current_deployment = self.db.query(Deployment).filter(
            Deployment.entity_type == entity_type,
            Deployment.entity_id == entity_id,
            Deployment.to_version == current.version_number,
            Deployment.status == "deployed",
        ).order_by(desc(Deployment.deployed_at)).first()

        # Deploy the rollback version
        deployment = await self.deploy_version(
            entity_type,
            entity_id,
            target_version,
            workspace,
            require_approval=False,
            deployment_notes=f"Rollback from v{current.version_number}: {reason}",
        )

        # Mark as rollback
        now = datetime.now(timezone.utc)
        deployment.rollback_reason = reason
        deployment.rolled_back_at = now
        deployment.rolled_back_by = self.user_id
        if current_deployment:
            deployment.rollback_to_deployment_id = current_deployment.id

        self.db.commit()
        self.db.refresh(deployment)

        logger.info(
            f"Rolled back {entity_type}:{entity_id} from v{current.version_number} "
            f"to v{target_version} in {workspace}: {reason}"
        )

        return deployment

    async def restore_from_version(
        self,
        entity_type: str,
        entity_id: int,
        version_number: int,
        fields: Optional[List[str]] = None,
    ) -> Any:
        """
        Restore an entity's configuration from a version snapshot.

        Args:
            entity_type: Type of entity
            entity_id: ID of the entity
            version_number: Version to restore from
            fields: Specific fields to restore (None = all fields)

        Returns:
            The updated entity
        """
        version = await self.get_version(entity_type, entity_id, version_number)
        if not version:
            raise ValueError(f"Version {version_number} not found")

        entity = self._get_entity(entity_type, entity_id)
        if not entity:
            raise ValueError(f"Entity {entity_type}:{entity_id} not found")

        snapshot = version.config_snapshot

        # Security gate: re-validate snapshot before restoring
        self._validate_snapshot_security(snapshot, entity_type, entity_id)

        restore_fields = fields or SNAPSHOT_FIELDS.get(entity_type, [])

        for field in restore_fields:
            if field in snapshot and not field.startswith("_"):
                setattr(entity, field, snapshot[field])

        self.db.commit()
        self.db.refresh(entity)

        logger.info(
            f"Restored {entity_type}:{entity_id} from version {version_number} "
            f"(fields: {', '.join(restore_fields)})"
        )

        return entity

    async def fork_version(
        self,
        entity_type: str,
        source_entity_id: int,
        source_version: int,
        new_slug: str,
        target_ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Fork an entity version to create a new entity.

        Args:
            entity_type: Type of entity
            source_entity_id: ID of the source entity
            source_version: Version number to fork from
            new_slug: Slug for the new entity
            target_ecosystem_id: Ecosystem for the new entity (default: same as source)

        Returns:
            Dict with 'entity', 'version', and 'forked_from' keys
        """
        source_version_obj = await self.get_version(entity_type, source_entity_id, source_version)
        if not source_version_obj:
            raise ValueError("Source version not found")

        # Get model class
        model = ENTITY_MODELS.get(entity_type)
        if not model:
            raise ValueError(f"Unknown entity type: {entity_type}")

        # Prepare snapshot for new entity
        snapshot = source_version_obj.config_snapshot.copy()

        # Security gate: re-validate snapshot before forking
        self._validate_snapshot_security(snapshot, entity_type, source_entity_id)

        snapshot.pop("_meta", None)
        snapshot["slug"] = new_slug

        # Handle ecosystem_id
        if target_ecosystem_id:
            snapshot["ecosystem_id"] = target_ecosystem_id
        elif "ecosystem_id" not in snapshot and self.ecosystem_id:
            snapshot["ecosystem_id"] = self.ecosystem_id

        # Remove fields that shouldn't be copied
        for field in ["id", "created_at", "updated_at"]:
            snapshot.pop(field, None)

        # Create new entity
        new_entity = model(**{k: v for k, v in snapshot.items()
                              if hasattr(model, k) and v is not None})
        self.db.add(new_entity)
        self.db.flush()

        # Create initial version with fork lineage
        version = await self.create_version(
            entity_type=entity_type,
            entity_id=new_entity.id,
            change_summary=f"Forked from {entity_type}:{source_entity_id} v{source_version}",
            workspace="development",
        )

        # Update fork lineage
        version.forked_from_version_id = source_version_obj.id
        self.db.commit()

        logger.info(
            f"Forked {entity_type}:{source_entity_id} v{source_version} "
            f"to new entity {new_slug} (id: {new_entity.id})"
        )

        return {
            "entity": new_entity,
            "version": version,
            "forked_from": source_version_obj,
        }

    async def log_setting_change(
        self,
        entity_type: str,
        entity_id: int,
        setting_path: str,
        old_value: Any,
        new_value: Any,
        change_source: str = "api",
        change_reason: Optional[str] = None,
        request_id: Optional[str] = None,
        ip_address: Optional[str] = None,
    ) -> SettingsChangeLog:
        """
        Log a single setting change for audit purposes.

        Args:
            entity_type: Type of entity
            entity_id: ID of the entity
            setting_path: Dot-notation path (e.g., model_config.temperature)
            old_value: Previous value
            new_value: New value
            change_source: Source of change (api, ui, migration, seed, workflow)
            change_reason: Optional reason for the change
            request_id: Optional request correlation ID
            ip_address: Optional IP address of requester

        Returns:
            SettingsChangeLog record
        """
        # Determine category from path
        setting_category = setting_path.split(".")[0] if "." in setting_path else None

        # Get ecosystem_id from entity (JobTemplate uses owner_ecosystem_id)
        entity = self._get_entity(entity_type, entity_id)
        if entity:
            ecosystem_id = getattr(entity, "ecosystem_id", None)
            if ecosystem_id is None:
                ecosystem_id = getattr(entity, "owner_ecosystem_id", self.ecosystem_id)
        else:
            ecosystem_id = None

        log_entry = SettingsChangeLog(
            entity_type=entity_type,
            entity_id=entity_id,
            ecosystem_id=ecosystem_id,
            setting_path=setting_path,
            setting_category=setting_category,
            old_value=old_value,
            new_value=new_value,
            change_source=change_source,
            changed_by=self.user_id,
            change_reason=change_reason,
            request_id=request_id,
            ip_address=ip_address,
        )

        self.db.add(log_entry)
        self.db.commit()
        self.db.refresh(log_entry)

        return log_entry

    async def get_setting_history(
        self,
        entity_type: str,
        entity_id: int,
        setting_path: Optional[str] = None,
        limit: int = 50,
    ) -> List[SettingsChangeLog]:
        """Get setting change history for an entity."""
        query = self.db.query(SettingsChangeLog).filter(
            SettingsChangeLog.entity_type == entity_type,
            SettingsChangeLog.entity_id == entity_id,
        )

        if setting_path:
            query = query.filter(SettingsChangeLog.setting_path == setting_path)

        return query.order_by(desc(SettingsChangeLog.changed_at)).limit(limit).all()


# Convenience functions for common operations
async def create_entity_version(
    db: Session,
    entity_type: str,
    entity_id: int,
    change_summary: str,
    user_id: Optional[int] = None,
    **kwargs,
) -> EntityVersion:
    """Convenience function to create an entity version."""
    service = VersionService(db, user_id=user_id)
    return await service.create_version(
        entity_type=entity_type,
        entity_id=entity_id,
        change_summary=change_summary,
        **kwargs,
    )


async def get_entity_version_history(
    db: Session,
    entity_type: str,
    entity_id: int,
    **kwargs,
) -> List[EntityVersion]:
    """Convenience function to get entity version history."""
    service = VersionService(db)
    return await service.get_history(entity_type, entity_id, **kwargs)


async def deploy_entity_version(
    db: Session,
    entity_type: str,
    entity_id: int,
    version_number: int,
    user_id: Optional[int] = None,
    **kwargs,
) -> Deployment:
    """Convenience function to deploy an entity version."""
    service = VersionService(db, user_id=user_id)
    return await service.deploy_version(
        entity_type=entity_type,
        entity_id=entity_id,
        version_number=version_number,
        **kwargs,
    )
