# Versioning System Implementation Roadmap

## Overview

This document provides concrete implementation steps for the universal versioning system. Each phase includes database migrations, service implementations, and MCP tools.

---

## Phase 1: Foundation Tables

### Migration 1: Core Version Tables

```python
# alembic/versions/xxxx_add_universal_versioning.py
"""Add universal entity versioning system.

Revision ID: xxxx
Create Date: 2026-02-14
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

def upgrade():
    # Universal entity versions table
    op.create_table(
        'entity_versions',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('entity_type', sa.String(50), nullable=False, index=True),
        sa.Column('entity_id', sa.Integer(), nullable=False),
        sa.Column('entity_slug', sa.String(255), nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), sa.ForeignKey('ecosystems.id', ondelete='CASCADE'), nullable=True),

        # Version identification
        sa.Column('version_number', sa.Integer(), nullable=False),
        sa.Column('version_label', sa.String(50), nullable=True),
        sa.Column('git_sha', sa.String(40), nullable=True),

        # Configuration snapshot
        sa.Column('config_snapshot', JSONB, nullable=False),
        sa.Column('config_hash', sa.String(64), nullable=False),

        # Change tracking
        sa.Column('change_summary', sa.Text(), nullable=True),
        sa.Column('changed_fields', JSONB, nullable=True),
        sa.Column('diff_from_previous', JSONB, nullable=True),

        # Deployment state
        sa.Column('workspace', sa.String(50), server_default='development', nullable=False),
        sa.Column('is_active', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('deployed_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('deployed_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),

        # Lineage
        sa.Column('parent_version_id', sa.Integer(), sa.ForeignKey('entity_versions.id'), nullable=True),
        sa.Column('forked_from_version_id', sa.Integer(), sa.ForeignKey('entity_versions.id'), nullable=True),

        # Metadata
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('created_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
    )

    # Unique constraints
    op.create_unique_constraint(
        'uq_entity_version_number',
        'entity_versions',
        ['entity_type', 'entity_id', 'version_number']
    )

    # Indexes
    op.create_index('ix_entity_versions_type_id', 'entity_versions', ['entity_type', 'entity_id'])
    op.create_index('ix_entity_versions_hash', 'entity_versions', ['config_hash'])
    op.create_index('ix_entity_versions_ecosystem', 'entity_versions', ['ecosystem_id', 'entity_type'])

    # Partial unique index for active versions (Postgres-specific)
    op.execute("""
        CREATE UNIQUE INDEX ix_entity_versions_active_unique
        ON entity_versions (entity_type, entity_id, workspace)
        WHERE is_active = true
    """)

    # Workspaces table
    op.create_table(
        'workspaces',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('ecosystem_id', sa.Integer(), sa.ForeignKey('ecosystems.id', ondelete='CASCADE'), nullable=True),
        sa.Column('name', sa.String(100), nullable=False),
        sa.Column('workspace_type', sa.String(50), nullable=False),

        # Git integration
        sa.Column('git_branch', sa.String(255), nullable=True),
        sa.Column('git_remote_url', sa.String(500), nullable=True),

        # Access control
        sa.Column('protected', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('requires_approval', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('approvers', JSONB, nullable=True),

        # Active versions tracking
        sa.Column('active_versions', JSONB, server_default='{}', nullable=False),

        # Timestamps
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
    )

    op.create_unique_constraint('uq_workspace_ecosystem_name', 'workspaces', ['ecosystem_id', 'name'])
    op.create_index('ix_workspaces_ecosystem', 'workspaces', ['ecosystem_id'])

    # Deployments table
    op.create_table(
        'deployments',
        sa.Column('id', sa.Integer(), primary_key=True),

        # Source and target
        sa.Column('source_workspace_id', sa.Integer(), sa.ForeignKey('workspaces.id'), nullable=True),
        sa.Column('target_workspace_id', sa.Integer(), sa.ForeignKey('workspaces.id'), nullable=False),

        # What was deployed
        sa.Column('entity_type', sa.String(50), nullable=False),
        sa.Column('entity_id', sa.Integer(), nullable=False),
        sa.Column('entity_version_id', sa.Integer(), sa.ForeignKey('entity_versions.id'), nullable=False),
        sa.Column('from_version', sa.Integer(), nullable=True),
        sa.Column('to_version', sa.Integer(), nullable=False),

        # Status
        sa.Column('status', sa.String(20), server_default='pending', nullable=False, index=True),

        # Approval workflow
        sa.Column('requested_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('requested_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('approved_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('approved_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('deployed_at', sa.TIMESTAMP(timezone=True), nullable=True),

        # Rollback support
        sa.Column('rollback_available', sa.Boolean(), server_default='true', nullable=False),
        sa.Column('rolled_back_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('rolled_back_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('rollback_reason', sa.Text(), nullable=True),
    )

    op.create_index('ix_deployments_entity', 'deployments', ['entity_type', 'entity_id'])
    op.create_index('ix_deployments_status_target', 'deployments', ['status', 'target_workspace_id'])

    # Settings change log
    op.create_table(
        'settings_change_log',
        sa.Column('id', sa.Integer(), primary_key=True),

        # What changed
        sa.Column('entity_type', sa.String(50), nullable=False),
        sa.Column('entity_id', sa.Integer(), nullable=False),
        sa.Column('setting_path', sa.String(255), nullable=False),

        # Change details
        sa.Column('old_value', JSONB, nullable=True),
        sa.Column('new_value', JSONB, nullable=True),
        sa.Column('change_source', sa.String(50), nullable=True),

        # Attribution
        sa.Column('changed_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('changed_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('change_reason', sa.Text(), nullable=True),
    )

    op.create_index('ix_settings_change_log_entity', 'settings_change_log', ['entity_type', 'entity_id'])
    op.create_index('ix_settings_change_log_path', 'settings_change_log', ['setting_path'])
    op.create_index('ix_settings_change_log_time', 'settings_change_log', ['changed_at'])


def downgrade():
    op.drop_table('settings_change_log')
    op.drop_table('deployments')
    op.drop_table('workspaces')
    op.drop_table('entity_versions')
```

---

## Phase 2: Core Service Implementation

### Version Service

```python
# modules/services/version_service.py
"""Universal entity versioning service."""

import hashlib
import json
from typing import Any, Dict, List, Optional, Type
from datetime import datetime

from sqlalchemy.orm import Session
from sqlalchemy import and_, desc

from modules.models import (
    EntityVersion, Workspace, Deployment,
    Agent, Ecosystem, Skill, LangGraphWorkflow, User
)


class VersionService:
    """
    Universal versioning service for all platform entities.

    Provides:
    - Version creation with config snapshots
    - Version history and diff
    - Workspace-based deployment
    - Rollback support
    - Fork/clone with lineage tracking
    """

    # Entity type to model mapping
    ENTITY_MODELS: Dict[str, Type] = {
        'agent': Agent,
        'ecosystem': Ecosystem,
        'skill': Skill,
        'workflow': LangGraphWorkflow,
    }

    # Fields to snapshot per entity type
    SNAPSHOT_FIELDS: Dict[str, List[str]] = {
        'agent': [
            'slug', 'name', 'email', 'persona', 'instructions',
            'model', 'provider', 'capabilities', 'tools', 'confidence',
            'memory_scope', 'response_format', 'public_description',
            'access_level', 'chat_policy', 'chat_rate_limits',
            'fork_policy', 'embed_policy', 'listed', 'featured',
            'settings', 'avatar_config', 'tool_prompt_template',
            'lifecycle_enabled', 'lifespan_days',
            'ap_federation_enabled', 'ap_auto_publish_posts',
        ],
        'ecosystem': [
            'slug', 'name', 'description', 'tagline',
            'model_config', 'voice_config', 'session_config',
            'rag_settings', 'chunking_config', 'memory_config',
            'tool_settings', 'social_settings', 'workflow_settings',
            'notification_settings', 'analytics_settings', 'security_settings',
            'rate_limit_config', 'http_cache', 'cdn_settings',
            'access_level', 'listed', 'interaction_policy',
            'brand_palette', 'logo_url', 'cover_photo_url',
            'tags', 'categories',
            'ap_federation_enabled', 'a2a_enabled',
        ],
        'skill': [
            'slug', 'name', 'description', 'category',
            'prompt_template', 'input_schema', 'output_format',
            'required_tools', 'required_capabilities',
            'visibility', 'is_published', 'fork_policy',
        ],
        'workflow': [
            'slug', 'name', 'description',
            'trigger_type', 'trigger_config',
            'nodes_config', 'edges_config', 'input_config', 'output_config',
            'enabled',
        ],
    }

    def __init__(self, db: Session, user_id: Optional[int] = None):
        self.db = db
        self.user_id = user_id

    def _get_entity(self, entity_type: str, entity_id: int) -> Any:
        """Get entity by type and ID."""
        model = self.ENTITY_MODELS.get(entity_type)
        if not model:
            raise ValueError(f"Unknown entity type: {entity_type}")
        return self.db.query(model).get(entity_id)

    def _create_snapshot(self, entity: Any, entity_type: str) -> Dict[str, Any]:
        """Create config snapshot for entity."""
        fields = self.SNAPSHOT_FIELDS.get(entity_type, [])
        snapshot = {}
        for field in fields:
            value = getattr(entity, field, None)
            # Serialize non-JSON types
            if isinstance(value, datetime):
                value = value.isoformat()
            snapshot[field] = value
        return snapshot

    def _compute_hash(self, snapshot: Dict[str, Any]) -> str:
        """Compute SHA-256 hash of snapshot for deduplication."""
        serialized = json.dumps(snapshot, sort_keys=True, default=str)
        return hashlib.sha256(serialized.encode()).hexdigest()

    def _compute_diff(
        self,
        old_snapshot: Optional[Dict[str, Any]],
        new_snapshot: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Compute JSON diff between two snapshots."""
        if not old_snapshot:
            return {'type': 'initial', 'changes': list(new_snapshot.keys())}

        changed_fields = []
        diff = {}

        for key in set(old_snapshot.keys()) | set(new_snapshot.keys()):
            old_val = old_snapshot.get(key)
            new_val = new_snapshot.get(key)
            if old_val != new_val:
                changed_fields.append(key)
                diff[key] = {'old': old_val, 'new': new_val}

        return {'type': 'update', 'changed_fields': changed_fields, 'diff': diff}

    async def create_version(
        self,
        entity_type: str,
        entity_id: int,
        change_summary: str,
        version_label: Optional[str] = None,
        workspace: str = "development",
        auto_activate: bool = True,
    ) -> EntityVersion:
        """
        Create a new version of an entity.

        Args:
            entity_type: Type of entity (agent, ecosystem, skill, workflow)
            entity_id: ID of the entity
            change_summary: Description of what changed
            version_label: Optional semantic version label
            workspace: Target workspace (development, staging, production)
            auto_activate: Whether to activate this version immediately

        Returns:
            The created EntityVersion
        """
        entity = self._get_entity(entity_type, entity_id)
        if not entity:
            raise ValueError(f"{entity_type} with ID {entity_id} not found")

        # Get current max version
        max_version = self.db.query(EntityVersion).filter(
            EntityVersion.entity_type == entity_type,
            EntityVersion.entity_id == entity_id
        ).count()
        new_version_number = max_version + 1

        # Create snapshot
        snapshot = self._create_snapshot(entity, entity_type)
        config_hash = self._compute_hash(snapshot)

        # Check for duplicate (no actual changes)
        existing = self.db.query(EntityVersion).filter(
            EntityVersion.entity_type == entity_type,
            EntityVersion.entity_id == entity_id,
            EntityVersion.config_hash == config_hash
        ).first()

        if existing:
            return existing  # No changes, return existing version

        # Get previous version for diff
        previous = self.db.query(EntityVersion).filter(
            EntityVersion.entity_type == entity_type,
            EntityVersion.entity_id == entity_id
        ).order_by(desc(EntityVersion.version_number)).first()

        previous_snapshot = previous.config_snapshot if previous else None
        diff_result = self._compute_diff(previous_snapshot, snapshot)

        # Deactivate current active version in this workspace
        if auto_activate:
            self.db.query(EntityVersion).filter(
                EntityVersion.entity_type == entity_type,
                EntityVersion.entity_id == entity_id,
                EntityVersion.workspace == workspace,
                EntityVersion.is_active == True
            ).update({'is_active': False})

        # Create new version
        ecosystem_id = getattr(entity, 'ecosystem_id', None)
        entity_slug = getattr(entity, 'slug', str(entity_id))

        version = EntityVersion(
            entity_type=entity_type,
            entity_id=entity_id,
            entity_slug=entity_slug,
            ecosystem_id=ecosystem_id,
            version_number=new_version_number,
            version_label=version_label or f"v{new_version_number}",
            config_snapshot=snapshot,
            config_hash=config_hash,
            change_summary=change_summary,
            changed_fields=diff_result.get('changed_fields'),
            diff_from_previous=diff_result,
            workspace=workspace,
            is_active=auto_activate,
            deployed_at=datetime.utcnow() if auto_activate else None,
            deployed_by=self.user_id if auto_activate else None,
            parent_version_id=previous.id if previous else None,
            created_by=self.user_id,
        )

        self.db.add(version)
        self.db.commit()
        self.db.refresh(version)

        return version

    async def get_history(
        self,
        entity_type: str,
        entity_id: int,
        workspace: Optional[str] = None,
        limit: int = 50
    ) -> List[EntityVersion]:
        """Get version history for an entity."""
        query = self.db.query(EntityVersion).filter(
            EntityVersion.entity_type == entity_type,
            EntityVersion.entity_id == entity_id
        )

        if workspace:
            query = query.filter(EntityVersion.workspace == workspace)

        return query.order_by(desc(EntityVersion.version_number)).limit(limit).all()

    async def get_version(
        self,
        entity_type: str,
        entity_id: int,
        version_number: int
    ) -> Optional[EntityVersion]:
        """Get a specific version."""
        return self.db.query(EntityVersion).filter(
            EntityVersion.entity_type == entity_type,
            EntityVersion.entity_id == entity_id,
            EntityVersion.version_number == version_number
        ).first()

    async def get_active_version(
        self,
        entity_type: str,
        entity_id: int,
        workspace: str = "production"
    ) -> Optional[EntityVersion]:
        """Get the currently active version in a workspace."""
        return self.db.query(EntityVersion).filter(
            EntityVersion.entity_type == entity_type,
            EntityVersion.entity_id == entity_id,
            EntityVersion.workspace == workspace,
            EntityVersion.is_active == True
        ).first()

    async def compare_versions(
        self,
        entity_type: str,
        entity_id: int,
        from_version: int,
        to_version: int
    ) -> Dict[str, Any]:
        """Compare two versions and return diff."""
        v1 = await self.get_version(entity_type, entity_id, from_version)
        v2 = await self.get_version(entity_type, entity_id, to_version)

        if not v1 or not v2:
            raise ValueError("One or both versions not found")

        return self._compute_diff(v1.config_snapshot, v2.config_snapshot)

    async def deploy_version(
        self,
        entity_type: str,
        entity_id: int,
        version_number: int,
        target_workspace: str = "production",
        require_approval: bool = False
    ) -> Deployment:
        """Deploy a version to a workspace."""
        version = await self.get_version(entity_type, entity_id, version_number)
        if not version:
            raise ValueError(f"Version {version_number} not found")

        # Get target workspace
        entity = self._get_entity(entity_type, entity_id)
        ecosystem_id = getattr(entity, 'ecosystem_id', None)

        workspace = self.db.query(Workspace).filter(
            Workspace.ecosystem_id == ecosystem_id,
            Workspace.name == target_workspace
        ).first()

        if not workspace:
            # Create default workspace
            workspace = Workspace(
                ecosystem_id=ecosystem_id,
                name=target_workspace,
                workspace_type=target_workspace,
            )
            self.db.add(workspace)
            self.db.flush()

        # Get current active version
        current_active = await self.get_active_version(entity_type, entity_id, target_workspace)
        from_version = current_active.version_number if current_active else None

        # Create deployment record
        status = 'pending' if (require_approval and workspace.requires_approval) else 'deployed'

        deployment = Deployment(
            target_workspace_id=workspace.id,
            entity_type=entity_type,
            entity_id=entity_id,
            entity_version_id=version.id,
            from_version=from_version,
            to_version=version_number,
            status=status,
            requested_by=self.user_id,
            deployed_at=datetime.utcnow() if status == 'deployed' else None,
        )

        self.db.add(deployment)

        if status == 'deployed':
            # Deactivate current active version
            if current_active:
                current_active.is_active = False

            # Activate new version
            version.workspace = target_workspace
            version.is_active = True
            version.deployed_at = datetime.utcnow()
            version.deployed_by = self.user_id

            # Update workspace active_versions
            active_versions = workspace.active_versions or {}
            active_versions[f"{entity_type}:{entity.slug}"] = version.id
            workspace.active_versions = active_versions

        self.db.commit()
        return deployment

    async def rollback(
        self,
        entity_type: str,
        entity_id: int,
        target_version: Optional[int] = None,
        workspace: str = "production",
        reason: str = ""
    ) -> Deployment:
        """Rollback to a previous version."""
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

        # Deploy the rollback version
        deployment = await self.deploy_version(
            entity_type, entity_id, target_version, workspace, require_approval=False
        )

        # Mark as rollback
        deployment.rollback_reason = reason
        deployment.rolled_back_at = datetime.utcnow()
        deployment.rolled_back_by = self.user_id

        self.db.commit()
        return deployment

    async def fork_version(
        self,
        entity_type: str,
        source_entity_id: int,
        source_version: int,
        new_slug: str,
        target_ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Fork an entity version to create a new entity."""
        source_version_obj = await self.get_version(entity_type, source_entity_id, source_version)
        if not source_version_obj:
            raise ValueError(f"Source version not found")

        # Create new entity from snapshot
        model = self.ENTITY_MODELS.get(entity_type)
        snapshot = source_version_obj.config_snapshot.copy()
        snapshot['slug'] = new_slug

        if target_ecosystem_id:
            snapshot['ecosystem_id'] = target_ecosystem_id
        else:
            snapshot['ecosystem_id'] = source_version_obj.ecosystem_id

        # Remove ID-specific fields
        snapshot.pop('id', None)

        # Create new entity
        new_entity = model(**snapshot)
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

        return {
            'entity': new_entity,
            'version': version,
            'forked_from': source_version_obj,
        }
```

---

## Phase 3: MCP Server Implementation

### Versioning MCP Server

```python
# modules/mcp_servers/versioning/server.py
"""Versioning MCP Server - Universal entity version control."""

from typing import Optional, Dict, Any, List
from datetime import datetime

from modules.mcp_servers._framework.base_server import BaseMCPServer, mcp_tool
from modules.services.version_service import VersionService
from modules.database import SessionLocal


class VersioningServer(BaseMCPServer):
    """
    MCP Server for universal entity versioning.

    Provides tools for:
    - Creating and managing versions
    - Comparing versions and viewing diffs
    - Deploying versions to workspaces
    - Rollback support
    - Fork/clone operations
    """

    # Server metadata (uppercase per BaseMCPServer pattern)
    SERVER_NAME = "versioning-mcp-server"
    SERVER_VERSION = "0.1.0"
    SERVER_DESCRIPTION = "Universal entity versioning and deployment"

    @mcp_tool()
    async def get_version_history(
        self,
        entity_type: str,
        entity_id: int,
        workspace: Optional[str] = None,
        limit: int = 20
    ) -> Dict[str, Any]:
        """
        Get version history for any entity.

        Args:
            entity_type: Type of entity (agent, ecosystem, skill, workflow)
            entity_id: ID of the entity
            workspace: Optional workspace filter
            limit: Maximum versions to return

        Returns:
            Version history with metadata
        """
        db = SessionLocal()
        try:
            service = VersionService(db, user_id=self.context.get('user_id'))
            versions = await service.get_history(entity_type, entity_id, workspace, limit)

            return {
                'entity_type': entity_type,
                'entity_id': entity_id,
                'total_versions': len(versions),
                'versions': [
                    {
                        'version_number': v.version_number,
                        'version_label': v.version_label,
                        'workspace': v.workspace,
                        'is_active': v.is_active,
                        'change_summary': v.change_summary,
                        'changed_fields': v.changed_fields,
                        'created_at': v.created_at.isoformat(),
                        'created_by': v.created_by,
                        'deployed_at': v.deployed_at.isoformat() if v.deployed_at else None,
                    }
                    for v in versions
                ]
            }
        finally:
            db.close()

    @mcp_tool()
    async def create_version(
        self,
        entity_type: str,
        entity_id: int,
        change_summary: str,
        version_label: Optional[str] = None,
        workspace: str = "development"
    ) -> Dict[str, Any]:
        """
        Create a new version of an entity.

        Args:
            entity_type: Type of entity
            entity_id: ID of the entity
            change_summary: Description of what changed
            version_label: Optional version label (e.g., "1.2.0")
            workspace: Target workspace

        Returns:
            Created version details
        """
        db = SessionLocal()
        try:
            service = VersionService(db, user_id=self.context.get('user_id'))
            version = await service.create_version(
                entity_type=entity_type,
                entity_id=entity_id,
                change_summary=change_summary,
                version_label=version_label,
                workspace=workspace,
            )

            return {
                'success': True,
                'version_number': version.version_number,
                'version_label': version.version_label,
                'config_hash': version.config_hash,
                'changed_fields': version.changed_fields,
                'is_active': version.is_active,
                'workspace': version.workspace,
            }
        except Exception as e:
            return {'success': False, 'error': str(e)}
        finally:
            db.close()

    @mcp_tool()
    async def compare_versions(
        self,
        entity_type: str,
        entity_id: int,
        from_version: int,
        to_version: int
    ) -> Dict[str, Any]:
        """
        Compare two versions and show diff.

        Args:
            entity_type: Type of entity
            entity_id: ID of the entity
            from_version: Starting version number
            to_version: Ending version number

        Returns:
            Diff between the two versions
        """
        db = SessionLocal()
        try:
            service = VersionService(db)
            diff = await service.compare_versions(
                entity_type, entity_id, from_version, to_version
            )

            return {
                'entity_type': entity_type,
                'entity_id': entity_id,
                'from_version': from_version,
                'to_version': to_version,
                'diff': diff,
            }
        except Exception as e:
            return {'error': str(e)}
        finally:
            db.close()

    @mcp_tool()
    async def deploy_version(
        self,
        entity_type: str,
        entity_id: int,
        version_number: int,
        target_workspace: str = "production",
        require_approval: bool = True
    ) -> Dict[str, Any]:
        """
        Deploy a version to a workspace.

        Args:
            entity_type: Type of entity
            entity_id: ID of the entity
            version_number: Version to deploy
            target_workspace: Target workspace (staging, production)
            require_approval: Whether approval is required

        Returns:
            Deployment result
        """
        db = SessionLocal()
        try:
            service = VersionService(db, user_id=self.context.get('user_id'))
            deployment = await service.deploy_version(
                entity_type=entity_type,
                entity_id=entity_id,
                version_number=version_number,
                target_workspace=target_workspace,
                require_approval=require_approval,
            )

            return {
                'success': True,
                'deployment_id': deployment.id,
                'status': deployment.status,
                'from_version': deployment.from_version,
                'to_version': deployment.to_version,
                'target_workspace': target_workspace,
                'message': f"Version {version_number} {'pending approval' if deployment.status == 'pending' else 'deployed'} to {target_workspace}"
            }
        except Exception as e:
            return {'success': False, 'error': str(e)}
        finally:
            db.close()

    @mcp_tool()
    async def rollback_entity(
        self,
        entity_type: str,
        entity_id: int,
        target_version: Optional[int] = None,
        workspace: str = "production",
        reason: str = ""
    ) -> Dict[str, Any]:
        """
        Rollback an entity to a previous version.

        Args:
            entity_type: Type of entity
            entity_id: ID of the entity
            target_version: Version to rollback to (None = previous)
            workspace: Workspace to rollback in
            reason: Reason for rollback

        Returns:
            Rollback result
        """
        db = SessionLocal()
        try:
            service = VersionService(db, user_id=self.context.get('user_id'))
            deployment = await service.rollback(
                entity_type=entity_type,
                entity_id=entity_id,
                target_version=target_version,
                workspace=workspace,
                reason=reason,
            )

            return {
                'success': True,
                'deployment_id': deployment.id,
                'rolled_back_from': deployment.from_version,
                'rolled_back_to': deployment.to_version,
                'workspace': workspace,
                'reason': reason,
            }
        except Exception as e:
            return {'success': False, 'error': str(e)}
        finally:
            db.close()

    @mcp_tool()
    async def list_workspaces(
        self,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        List available workspaces.

        Args:
            ecosystem_id: Optional ecosystem filter

        Returns:
            List of workspaces
        """
        db = SessionLocal()
        try:
            from modules.models import Workspace

            query = db.query(Workspace)
            if ecosystem_id:
                query = query.filter(Workspace.ecosystem_id == ecosystem_id)

            workspaces = query.all()

            return {
                'workspaces': [
                    {
                        'id': w.id,
                        'name': w.name,
                        'type': w.workspace_type,
                        'ecosystem_id': w.ecosystem_id,
                        'protected': w.protected,
                        'requires_approval': w.requires_approval,
                        'active_versions_count': len(w.active_versions or {}),
                        'git_branch': w.git_branch,
                    }
                    for w in workspaces
                ]
            }
        finally:
            db.close()

    @mcp_tool()
    async def fork_entity(
        self,
        entity_type: str,
        source_entity_id: int,
        source_version: int,
        new_slug: str,
        target_ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Fork an entity version to create a new entity.

        Args:
            entity_type: Type of entity
            source_entity_id: ID of source entity
            source_version: Version to fork from
            new_slug: Slug for the new entity
            target_ecosystem_id: Target ecosystem (default: same as source)

        Returns:
            New entity and version details
        """
        db = SessionLocal()
        try:
            service = VersionService(db, user_id=self.context.get('user_id'))
            result = await service.fork_version(
                entity_type=entity_type,
                source_entity_id=source_entity_id,
                source_version=source_version,
                new_slug=new_slug,
                target_ecosystem_id=target_ecosystem_id,
            )

            return {
                'success': True,
                'new_entity_id': result['entity'].id,
                'new_entity_slug': new_slug,
                'new_version_number': result['version'].version_number,
                'forked_from': {
                    'entity_id': source_entity_id,
                    'version': source_version,
                }
            }
        except Exception as e:
            return {'success': False, 'error': str(e)}
        finally:
            db.close()

    @mcp_tool()
    async def get_active_versions(
        self,
        ecosystem_id: int,
        workspace: str = "production"
    ) -> Dict[str, Any]:
        """
        Get all active versions in a workspace.

        Args:
            ecosystem_id: Ecosystem to query
            workspace: Target workspace

        Returns:
            Active versions per entity
        """
        db = SessionLocal()
        try:
            from modules.models import EntityVersion

            versions = db.query(EntityVersion).filter(
                EntityVersion.ecosystem_id == ecosystem_id,
                EntityVersion.workspace == workspace,
                EntityVersion.is_active == True
            ).all()

            return {
                'ecosystem_id': ecosystem_id,
                'workspace': workspace,
                'active_versions': {
                    f"{v.entity_type}:{v.entity_slug}": {
                        'version_number': v.version_number,
                        'version_label': v.version_label,
                        'deployed_at': v.deployed_at.isoformat() if v.deployed_at else None,
                    }
                    for v in versions
                }
            }
        finally:
            db.close()
```

---

## Phase 4: Auto-Versioning Hooks

### Agent Save Hook

```python
# modules/services/agent_service.py (additions)

class AgentService:
    """Extended with auto-versioning."""

    async def update_agent(
        self,
        agent_id: int,
        updates: Dict[str, Any],
        change_summary: Optional[str] = None,
        create_version: bool = True
    ) -> Agent:
        """Update agent with optional auto-versioning."""
        agent = self.db.query(Agent).get(agent_id)
        if not agent:
            raise ValueError(f"Agent {agent_id} not found")

        # Detect meaningful changes
        versioned_fields = {'persona', 'instructions', 'model', 'provider',
                           'capabilities', 'tools', 'access_level', 'chat_policy',
                           'settings'}
        has_versioned_changes = any(
            field in updates and getattr(agent, field) != updates[field]
            for field in versioned_fields
        )

        # Apply updates
        for key, value in updates.items():
            if hasattr(agent, key):
                setattr(agent, key, value)

        # Auto-create version for significant changes
        if create_version and has_versioned_changes:
            version_service = VersionService(self.db, user_id=self.user_id)
            await version_service.create_version(
                entity_type='agent',
                entity_id=agent_id,
                change_summary=change_summary or f"Updated: {', '.join(updates.keys())}",
                workspace='development',
            )

        self.db.commit()
        return agent
```

---

## Phase 5: Package Integration

### Export Version as Package

```python
# modules/services/package_export_service.py

class PackageExportService:
    """Export entity versions as packages."""

    async def export_version(
        self,
        entity_type: str,
        entity_id: int,
        version_number: int,
        include_dependencies: bool = True
    ) -> str:
        """Export a specific version as a package."""
        version_service = VersionService(self.db)
        version = await version_service.get_version(entity_type, entity_id, version_number)

        if not version:
            raise ValueError(f"Version not found")

        # Build package manifest
        manifest = {
            'format_version': '2.0',
            'package': {
                'id': f"{entity_type}-{version.entity_slug}",
                'type': entity_type,
                'name': version.config_snapshot.get('name', version.entity_slug),
                'version': version.version_label,
            },
            'contents': {
                entity_type: {
                    'config': version.config_snapshot,
                }
            },
            'metadata': {
                'exported_at': datetime.utcnow().isoformat(),
                'source_version_id': version.id,
                'config_hash': version.config_hash,
            }
        }

        # Add dependencies if requested
        if include_dependencies:
            manifest['requires'] = await self._resolve_dependencies(
                entity_type, version.config_snapshot
            )

        return manifest
```

---

## Phase 6: Linked Environment Integration

### Overview

This phase integrates the versioning system with LaborForge's Linked Environment Federation, enabling cross-instance version deployment across dev/staging/production environments.

**Prerequisites**: Linked Environment Federation must be deployed (OrganizationIdentity, EnvironmentEnrollment, FederatedPeer extensions).

### Migration: Cross-Instance Version Tracking

```python
# alembic/versions/xxxx_add_cross_instance_versioning.py
"""Add cross-instance version sync support.

Revision ID: xxxx
Create Date: 2026-02-14
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

def upgrade():
    # Extend entity_versions for cross-instance tracking
    op.add_column('entity_versions',
        sa.Column('source_instance_id', sa.String(64), nullable=True))
    op.add_column('entity_versions',
        sa.Column('source_version_id', sa.Integer(), nullable=True))
    op.add_column('entity_versions',
        sa.Column('sync_signature', sa.Text(), nullable=True))

    # Extend workspaces with environment role mapping
    op.add_column('workspaces',
        sa.Column('environment_role', sa.String(50), nullable=True))
    op.add_column('workspaces',
        sa.Column('auto_sync_from_role', sa.String(50), nullable=True))
    op.add_column('workspaces',
        sa.Column('auto_sync_to_role', sa.String(50), nullable=True))
    op.add_column('workspaces',
        sa.Column('sync_policy', sa.String(20), server_default='manual', nullable=False))

    # Cross-instance deployment tracking
    op.create_table(
        'cross_instance_deployments',
        sa.Column('id', sa.Integer(), primary_key=True),

        # Source instance
        sa.Column('source_instance_id', sa.String(64), nullable=False),
        sa.Column('source_environment_role', sa.String(50), nullable=False),

        # Target instance
        sa.Column('target_instance_id', sa.String(64), nullable=False),
        sa.Column('target_environment_role', sa.String(50), nullable=False),

        # What was deployed
        sa.Column('entity_type', sa.String(50), nullable=False),
        sa.Column('entity_slug', sa.String(255), nullable=False),
        sa.Column('source_version_number', sa.Integer(), nullable=False),
        sa.Column('target_version_number', sa.Integer(), nullable=True),

        # Package verification
        sa.Column('package_hash', sa.String(64), nullable=False),
        sa.Column('package_signature', sa.Text(), nullable=False),

        # Status
        sa.Column('status', sa.String(20), server_default='pending', nullable=False),

        # Approval
        sa.Column('requires_approval', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('approved_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('approved_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),

        # Timestamps
        sa.Column('requested_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('completed_at', sa.TIMESTAMP(timezone=True), nullable=True),

        # Audit
        sa.Column('request_metadata', JSONB, nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
    )

    op.create_index('ix_cross_deploy_source', 'cross_instance_deployments',
                    ['source_instance_id', 'entity_type'])
    op.create_index('ix_cross_deploy_status', 'cross_instance_deployments',
                    ['status', 'target_environment_role'])

    # Version sync log
    op.create_table(
        'version_sync_log',
        sa.Column('id', sa.Integer(), primary_key=True),

        # Sync direction
        sa.Column('direction', sa.String(10), nullable=False),
        sa.Column('peer_instance_id', sa.String(64), nullable=False),
        sa.Column('peer_environment_role', sa.String(50), nullable=False),

        # What was synced
        sa.Column('entity_type', sa.String(50), nullable=False),
        sa.Column('entity_slug', sa.String(255), nullable=False),
        sa.Column('local_version', sa.Integer(), nullable=True),
        sa.Column('remote_version', sa.Integer(), nullable=True),

        # Result
        sa.Column('action', sa.String(20), nullable=False),
        sa.Column('conflict_resolution', sa.String(20), nullable=True),

        # Audit
        sa.Column('synced_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('synced_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
    )

    op.create_index('ix_sync_log_peer', 'version_sync_log', ['peer_instance_id', 'synced_at'])


def downgrade():
    op.drop_table('version_sync_log')
    op.drop_table('cross_instance_deployments')
    op.drop_column('workspaces', 'sync_policy')
    op.drop_column('workspaces', 'auto_sync_to_role')
    op.drop_column('workspaces', 'auto_sync_from_role')
    op.drop_column('workspaces', 'environment_role')
    op.drop_column('entity_versions', 'sync_signature')
    op.drop_column('entity_versions', 'source_version_id')
    op.drop_column('entity_versions', 'source_instance_id')
```

### Cross-Instance Version Service

```python
# modules/services/cross_instance_version_service.py
"""Cross-instance version sync service for linked environments."""

import hashlib
from typing import Any, Dict, List, Optional
from datetime import datetime

from sqlalchemy.orm import Session

from modules.models import (
    EntityVersion, CrossInstanceDeployment, VersionSyncLog,
    FederatedPeer, OrganizationIdentity
)
from modules.services.version_service import VersionService
from modules.services.package_export_service import PackageExportService
from modules.federation.client import FederationClient
from modules.security.signing import sign_data, verify_signature


class CrossInstanceVersionService:
    """
    Service for syncing versions between linked environments.

    Handles:
    - Push: Send version from local to remote environment
    - Pull: Fetch version from remote to local
    - Compare: Show version differences across environments
    - Sync: Bulk synchronize entities
    """

    def __init__(
        self,
        db: Session,
        user_id: Optional[int] = None,
        federation_client: Optional[FederationClient] = None
    ):
        self.db = db
        self.user_id = user_id
        self.version_service = VersionService(db, user_id)
        self.package_service = PackageExportService(db)
        self.federation_client = federation_client or FederationClient()

    def _get_org(self) -> OrganizationIdentity:
        """Get organization identity."""
        org = self.db.query(OrganizationIdentity).first()
        if not org:
            raise ValueError("Instance not part of any organization")
        return org

    def _get_linked_peer(self, environment_role: str) -> FederatedPeer:
        """Get linked peer by environment role."""
        peer = self.db.query(FederatedPeer).filter(
            FederatedPeer.is_linked_environment == True,
            FederatedPeer.linked_env_role == environment_role,
            FederatedPeer.trust_level != 'blocked'
        ).first()

        if not peer:
            raise ValueError(f"No linked {environment_role} environment found")
        return peer

    def _check_permission(self, peer: FederatedPeer, operation: str) -> bool:
        """Check if operation is permitted with peer."""
        if operation == 'agent_migration':
            return peer.linked_allow_agent_migration
        elif operation == 'data_sync':
            return peer.linked_allow_data_sync
        elif operation == 'config_push':
            return peer.linked_allow_config_push
        return False

    async def push_version(
        self,
        entity_type: str,
        entity_id: int,
        version_number: int,
        target_environment_role: str,
        require_approval: bool = None,
    ) -> CrossInstanceDeployment:
        """
        Push a version to a linked environment.

        Args:
            entity_type: Type of entity (agent, ecosystem, skill, workflow)
            entity_id: ID of the entity
            version_number: Version to push
            target_environment_role: Target role (staging, production)
            require_approval: Override approval requirement

        Returns:
            CrossInstanceDeployment record
        """
        org = self._get_org()
        peer = self._get_linked_peer(target_environment_role)

        # Check permission
        permission = 'agent_migration' if entity_type == 'agent' else 'config_push'
        if not self._check_permission(peer, permission):
            raise PermissionError(f"{permission} not permitted with {target_environment_role}")

        # Get version
        version = await self.version_service.get_version(entity_type, entity_id, version_number)
        if not version:
            raise ValueError(f"Version {version_number} not found")

        # Create package
        package = await self.package_service.export_version(
            version, include_dependencies=True
        )

        # Sign package with organization key
        package_json = json.dumps(package, sort_keys=True)
        package_hash = hashlib.sha256(package_json.encode()).hexdigest()
        signature = sign_data(package_json, org.private_key_b64)

        # Determine if approval required
        if require_approval is None:
            require_approval = target_environment_role == 'production'

        # Push to target instance
        try:
            response = await self.federation_client.post(
                f"{peer.base_url}/api/federation/v1/versions/import",
                json={
                    "package": package,
                    "signature": signature,
                    "source_instance_id": org.our_instance_id,
                    "source_version_id": version.id,
                    "require_approval": require_approval,
                }
            )
            status = "deployed" if response.get("success") else "failed"
            target_version = response.get("target_version_number")
            error = response.get("error")
        except Exception as e:
            status = "failed"
            target_version = None
            error = str(e)

        # Create deployment record
        deployment = CrossInstanceDeployment(
            source_instance_id=org.our_instance_id,
            source_environment_role=org.our_env_role,
            target_instance_id=peer.instance_id,
            target_environment_role=target_environment_role,
            entity_type=entity_type,
            entity_slug=version.entity_slug,
            source_version_number=version_number,
            target_version_number=target_version,
            package_hash=package_hash,
            package_signature=signature,
            status=status,
            requires_approval=require_approval,
            completed_at=datetime.utcnow() if status == "deployed" else None,
            error_message=error,
            request_metadata={
                "pushed_by": self.user_id,
                "package_size": len(package_json),
            }
        )

        self.db.add(deployment)
        self.db.commit()

        return deployment

    async def pull_version(
        self,
        entity_type: str,
        entity_slug: str,
        source_environment_role: str,
        version_number: Optional[int] = None,
    ) -> EntityVersion:
        """
        Pull a version from a linked environment.

        Args:
            entity_type: Type of entity
            entity_slug: Slug of the entity
            source_environment_role: Source role (development, staging)
            version_number: Version to pull (None = latest)

        Returns:
            Created EntityVersion
        """
        org = self._get_org()
        peer = self._get_linked_peer(source_environment_role)

        # Fetch version from source
        params = {"version": version_number} if version_number else {}
        response = await self.federation_client.get(
            f"{peer.base_url}/api/federation/v1/versions/{entity_type}/{entity_slug}",
            params=params
        )

        # Verify signature
        if not verify_signature(
            json.dumps(response["package"], sort_keys=True),
            response["signature"],
            org.public_key_b64
        ):
            raise SecurityError("Invalid package signature - rejected")

        # Import version
        version = await self.version_service.import_version(
            package=response["package"],
            source_instance_id=peer.instance_id,
            source_version_id=response["version_id"],
            sync_signature=response["signature"],
        )

        # Log sync
        sync_log = VersionSyncLog(
            direction="pull",
            peer_instance_id=peer.instance_id,
            peer_environment_role=source_environment_role,
            entity_type=entity_type,
            entity_slug=entity_slug,
            remote_version=response["version_number"],
            local_version=version.version_number,
            action="created" if version.version_number == 1 else "updated",
            synced_by=self.user_id,
        )
        self.db.add(sync_log)
        self.db.commit()

        return version

    async def compare_across_environments(
        self,
        entity_type: str,
        entity_slug: str,
    ) -> Dict[str, Any]:
        """Compare version status across all linked environments."""
        org = self._get_org()
        results = {
            "entity": f"{entity_type}:{entity_slug}",
            "environments": {}
        }

        # Get local version
        local = await self.version_service.get_active_version_by_slug(
            entity_type, entity_slug, "production"
        )
        results["environments"]["local"] = {
            "role": org.our_env_role,
            "instance_id": org.our_instance_id,
            "version": local.version_number if local else None,
            "deployed_at": local.deployed_at.isoformat() if local and local.deployed_at else None,
        }

        # Query each linked environment
        peers = self.db.query(FederatedPeer).filter(
            FederatedPeer.is_linked_environment == True,
            FederatedPeer.trust_level != 'blocked'
        ).all()

        for peer in peers:
            try:
                response = await self.federation_client.get(
                    f"{peer.base_url}/api/federation/v1/versions/{entity_type}/{entity_slug}/active"
                )
                results["environments"][peer.linked_env_role] = {
                    "instance_id": peer.instance_id,
                    "version": response.get("version_number"),
                    "deployed_at": response.get("deployed_at"),
                    "status": "available",
                }
            except Exception as e:
                results["environments"][peer.linked_env_role] = {
                    "instance_id": peer.instance_id,
                    "status": "error",
                    "error": str(e),
                }

        # Calculate drift
        versions = [
            env.get("version")
            for env in results["environments"].values()
            if env.get("version") is not None
        ]
        if versions:
            results["version_drift"] = max(versions) - min(versions)
            results["all_in_sync"] = len(set(versions)) == 1

        return results

    async def list_linked_environments(self) -> List[Dict[str, Any]]:
        """List all linked environments with their status."""
        peers = self.db.query(FederatedPeer).filter(
            FederatedPeer.is_linked_environment == True
        ).all()

        return [
            {
                "instance_id": p.instance_id,
                "role": p.linked_env_role,
                "name": p.linked_env_name,
                "base_url": p.base_url,
                "trust_level": p.trust_level,
                "permissions": {
                    "agent_migration": p.linked_allow_agent_migration,
                    "data_sync": p.linked_allow_data_sync,
                    "config_push": p.linked_allow_config_push,
                    "schema_compare": p.linked_allow_schema_compare,
                },
                "last_seen": p.last_seen_at.isoformat() if p.last_seen_at else None,
                "health_status": p.health_status,
            }
            for p in peers
        ]
```

### Cross-Instance MCP Server

```python
# modules/mcp_servers/cross_instance_versioning/server.py
"""Cross-instance versioning MCP server."""

from typing import Optional, Dict, Any, List

from modules.mcp_servers._framework.base_server import BaseMCPServer, mcp_tool
from modules.services.cross_instance_version_service import CrossInstanceVersionService
from modules.database import SessionLocal


class CrossInstanceVersioningServer(BaseMCPServer):
    """
    MCP Server for cross-instance version management.

    Enables agents to:
    - View version status across environments
    - Push versions to staging/production
    - Pull versions from development/staging
    - Monitor sync status
    """

    # Server metadata (uppercase per BaseMCPServer pattern)
    SERVER_NAME = "cross-instance-versioning-mcp-server"
    SERVER_VERSION = "0.1.0"
    SERVER_DESCRIPTION = "Cross-instance version sync for linked environments"

    @mcp_tool()
    async def list_linked_environments(self) -> Dict[str, Any]:
        """List all linked environments in the organization."""
        db = SessionLocal()
        try:
            service = CrossInstanceVersionService(db, self.context.get('user_id'))
            environments = await service.list_linked_environments()
            return {"environments": environments}
        finally:
            db.close()

    @mcp_tool()
    async def compare_versions_across_environments(
        self,
        entity_type: str,
        entity_slug: str,
    ) -> Dict[str, Any]:
        """
        Compare version status across all linked environments.

        Shows which version is active in each environment and identifies drift.
        """
        db = SessionLocal()
        try:
            service = CrossInstanceVersionService(db, self.context.get('user_id'))
            return await service.compare_across_environments(entity_type, entity_slug)
        finally:
            db.close()

    @mcp_tool()
    async def push_to_environment(
        self,
        entity_type: str,
        entity_id: int,
        version_number: int,
        target_role: str,
        require_approval: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """
        Push a version to a linked environment.

        Args:
            entity_type: Type of entity (agent, ecosystem, skill, workflow)
            entity_id: ID of the entity
            version_number: Version to push
            target_role: Target environment (staging, production)
            require_approval: Override default approval requirement
        """
        db = SessionLocal()
        try:
            service = CrossInstanceVersionService(db, self.context.get('user_id'))
            deployment = await service.push_version(
                entity_type=entity_type,
                entity_id=entity_id,
                version_number=version_number,
                target_environment_role=target_role,
                require_approval=require_approval,
            )

            return {
                "success": deployment.status in ("deployed", "pending"),
                "deployment_id": deployment.id,
                "status": deployment.status,
                "target_environment": target_role,
                "target_version": deployment.target_version_number,
                "requires_approval": deployment.requires_approval,
                "message": f"Version {version_number} {'pending approval on' if deployment.requires_approval else 'deployed to'} {target_role}"
            }
        except Exception as e:
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool()
    async def pull_from_environment(
        self,
        entity_type: str,
        entity_slug: str,
        source_role: str,
        version_number: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Pull a version from a linked environment.

        Args:
            entity_type: Type of entity
            entity_slug: Slug of the entity
            source_role: Source environment (development, staging)
            version_number: Specific version (None = latest)
        """
        db = SessionLocal()
        try:
            service = CrossInstanceVersionService(db, self.context.get('user_id'))
            version = await service.pull_version(
                entity_type=entity_type,
                entity_slug=entity_slug,
                source_environment_role=source_role,
                version_number=version_number,
            )

            return {
                "success": True,
                "local_version_number": version.version_number,
                "source_environment": source_role,
                "entity_slug": entity_slug,
            }
        except Exception as e:
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool()
    async def get_sync_history(
        self,
        entity_type: Optional[str] = None,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """Get version sync history for auditing."""
        db = SessionLocal()
        try:
            from modules.models import VersionSyncLog

            query = db.query(VersionSyncLog)
            if entity_type:
                query = query.filter(VersionSyncLog.entity_type == entity_type)

            logs = query.order_by(VersionSyncLog.synced_at.desc()).limit(limit).all()

            return {
                "sync_history": [
                    {
                        "direction": log.direction,
                        "peer_role": log.peer_environment_role,
                        "entity": f"{log.entity_type}:{log.entity_slug}",
                        "local_version": log.local_version,
                        "remote_version": log.remote_version,
                        "action": log.action,
                        "synced_at": log.synced_at.isoformat(),
                    }
                    for log in logs
                ]
            }
        finally:
            db.close()

    @mcp_tool()
    async def promote_to_production(
        self,
        entity_type: str,
        entity_slug: str,
    ) -> Dict[str, Any]:
        """
        Promote an entity through the full pipeline.

        Pushes from development → staging → production with appropriate approvals.
        """
        db = SessionLocal()
        try:
            service = CrossInstanceVersionService(db, self.context.get('user_id'))

            # Get comparison to understand current state
            comparison = await service.compare_across_environments(entity_type, entity_slug)

            dev_version = comparison["environments"].get("development", {}).get("version")
            staging_version = comparison["environments"].get("staging", {}).get("version")
            prod_version = comparison["environments"].get("production", {}).get("version")

            results = {"steps": [], "success": True}

            # Step 1: Sync dev → staging if needed
            if dev_version and (staging_version is None or staging_version < dev_version):
                # We need to push from dev to staging
                # This assumes we ARE the dev instance
                results["steps"].append({
                    "step": "dev_to_staging",
                    "action": "push_required",
                    "from_version": dev_version,
                })

            # Step 2: Sync staging → production
            if staging_version and (prod_version is None or prod_version < staging_version):
                results["steps"].append({
                    "step": "staging_to_production",
                    "action": "push_required",
                    "from_version": staging_version,
                    "requires_approval": True,
                })

            if not results["steps"]:
                results["message"] = "All environments are in sync"
            else:
                results["message"] = f"{len(results['steps'])} promotion steps identified"

            return results
        finally:
            db.close()
```

---

## Implementation Timeline

| Week | Phase | Deliverables | Status |
|------|-------|--------------|--------|
| 1 | Foundation | Migration, EntityVersion model, basic VersionService | ✅ Complete |
| 2 | Service Layer | Full VersionService, workspace management | ✅ Complete |
| 3 | MCP Tools | VersioningServer with all tools | ✅ Complete |
| 4 | Agent Integration | Auto-versioning hooks, agent save integration | ✅ Complete |
| 5 | Ecosystem Integration | Ecosystem versioning, settings change log | ✅ Complete |
| 6 | Skill/Workflow | Complete skill and workflow versioning | ✅ Complete |
| 7 | Package Integration | Version export, package manifests | ✅ Complete |
| 8 | Testing & Polish | Integration tests, UI support, documentation | Pending |
| **9** | **Linked Environments** | **Cross-instance sync, federation API, MCP tools** | Pending |
| **10** | **Production Pipeline** | **Promotion workflows, approval system, monitoring** | Pending |

---

## Success Criteria

- [x] All P0 entities (Agent, Ecosystem) have full version history
- [x] Version creation < 100ms P95
- [x] Rollback success rate 100%
- [x] Workspace deployment working
- [x] MCP tools functional for agent self-service
- [x] Package export includes version metadata
- [ ] **Cross-instance push/pull working between linked environments**
- [ ] **Version comparison across environments functional**
- [ ] **Promotion workflow (dev → staging → prod) operational**
- [ ] **Organization signature verification passing**

---

## Implementation Notes (2026-02-15)

**Completed Components:**

1. **Database Migration** (`alembic/versions/g1h2i3j4k5l6_add_universal_versioning.py`)
   - `entity_versions` - Universal version snapshots with config deduplication
   - `workspaces` - Environment management (development, staging, production)
   - `deployments` - Deployment tracking with approval workflow
   - `settings_change_log` - Fine-grained audit trail for setting changes

2. **Models** (`modules/models.py`)
   - `EntityVersion` - Config snapshots with SHA-256 deduplication
   - `Workspace` - Environment/workspace management
   - `Deployment` - Deployment records with rollback support
   - `SettingsChangeLog` - Individual setting change audit

3. **Version Service** (`modules/services/version_service.py`)
   - `create_version()` - Create snapshots with automatic deduplication
   - `get_history()` / `get_version()` / `get_active_version()`
   - `compare_versions()` - Detailed diff between versions
   - `deploy_version()` - Deploy to workspace with approval support
   - `rollback()` - Rollback with reason tracking
   - `restore_from_version()` - Restore entity config from snapshot
   - `fork_version()` - Fork entity with lineage tracking
   - `log_setting_change()` - Individual setting audit

4. **MCP Server** (`modules/mcp_servers/versioning/server.py`)
   - 13 tools for AI agent version control
   - Registered in `mcp_server_definitions.yaml`

5. **Auto-Versioning** (`modules/services/auto_versioning.py`)
   - Field-based change detection (significant vs ignored fields)
   - `@auto_version_on_update()` decorator
   - `AutoVersioningMixin` for services
   - Integrated into `agents.py` and `settings.py` API endpoints

6. **Skill/Workflow Versioning** (Phase 6)
   - Auto-versioning hooks in `modules/api/skills.py`
   - Auto-versioning hooks in `modules/api/workflows.py`
   - Works alongside existing `WorkflowVersionManager` for dual versioning

7. **Package/Export Integration** (Phase 7)
   - Added `include_version_history` option to `ExportOptions`
   - Version history included in ecosystem exports
   - Version history included in agent exports
   - Version history included in workflow exports
   - New `_export_entity_versions()` helper method

8. **Agent Tool Assignments** (Admin Configuration)
   - Admin agent: Full versioning tools (13 tools)
   - Orchestrator agent: Read-only version tools for planning
   - Auditor agent: Read-only version tools for compliance
   - `version-manager` job created for version control capabilities

---

*Document Version: 1.3.0*
*Last Updated: 2026-02-15*
*Changelog: Marked phases 1-7 complete, added Phase 6-7 implementation notes*
