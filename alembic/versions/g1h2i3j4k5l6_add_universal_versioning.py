"""add_universal_versioning

Revision ID: g1h2i3j4k5l6
Revises: f6g7h8i9j0k1
Create Date: 2026-02-15 12:00:00.000000

Adds universal entity versioning system tables:
- entity_versions: Universal version history for all entity types
- workspaces: Environment/workspace management (dev, staging, prod)
- deployments: Track version deployments across workspaces
- settings_change_log: Audit trail for settings changes
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'g1h2i3j4k5l6'
down_revision: Union[str, Sequence[str], None] = '48c4227ad302'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add universal versioning tables."""

    # =========================================================================
    # ENTITY VERSIONS TABLE
    # Universal version history for all entity types
    # =========================================================================
    op.create_table(
        'entity_versions',
        sa.Column('id', sa.Integer(), autoincrement=True, primary_key=True),

        # Entity identification
        sa.Column('entity_type', sa.String(50), nullable=False, index=True,
                  comment='Type: agent, ecosystem, skill, workflow, etc.'),
        sa.Column('entity_id', sa.Integer(), nullable=False,
                  comment='ID of the versioned entity'),
        sa.Column('entity_slug', sa.String(255), nullable=False,
                  comment='Slug at time of version creation'),
        sa.Column('ecosystem_id', sa.Integer(),
                  sa.ForeignKey('ecosystems.id', ondelete='CASCADE'), nullable=True,
                  comment='Ecosystem this version belongs to (null for system entities)'),

        # Version identification
        sa.Column('version_number', sa.Integer(), nullable=False,
                  comment='Sequential version number within entity'),
        sa.Column('version_label', sa.String(50), nullable=True,
                  comment='Semantic version label (e.g., v1.0.0)'),
        sa.Column('git_sha', sa.String(40), nullable=True,
                  comment='Git commit SHA if synced from git'),

        # Configuration snapshot
        sa.Column('config_snapshot', postgresql.JSONB, nullable=False,
                  comment='Full configuration at this version'),
        sa.Column('config_hash', sa.String(64), nullable=False,
                  comment='SHA-256 hash for deduplication'),

        # Change tracking
        sa.Column('change_summary', sa.Text(), nullable=True,
                  comment='Human-readable description of changes'),
        sa.Column('changed_fields', postgresql.JSONB, nullable=True,
                  comment='List of fields that changed'),
        sa.Column('diff_from_previous', postgresql.JSONB, nullable=True,
                  comment='Detailed diff from previous version'),

        # Deployment state
        sa.Column('workspace', sa.String(50), server_default='development', nullable=False,
                  comment='Target workspace: development, staging, production'),
        sa.Column('is_active', sa.Boolean(), server_default='false', nullable=False,
                  comment='Whether this is the active version in workspace'),
        sa.Column('deployed_at', sa.TIMESTAMP(timezone=True), nullable=True,
                  comment='When this version was deployed'),
        sa.Column('deployed_by', sa.Integer(),
                  sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True,
                  comment='User who deployed this version'),

        # Lineage tracking
        sa.Column('parent_version_id', sa.Integer(),
                  sa.ForeignKey('entity_versions.id', ondelete='SET NULL'), nullable=True,
                  comment='Previous version in history'),
        sa.Column('forked_from_version_id', sa.Integer(),
                  sa.ForeignKey('entity_versions.id', ondelete='SET NULL'), nullable=True,
                  comment='Version this was forked from (cross-entity)'),

        # Cross-instance tracking (for linked environments)
        sa.Column('source_instance_id', sa.String(64), nullable=True,
                  comment='Instance ID this version came from'),
        sa.Column('source_version_id', sa.Integer(), nullable=True,
                  comment='Original version ID on source instance'),
        sa.Column('sync_signature', sa.Text(), nullable=True,
                  comment='Cryptographic signature for cross-instance sync'),

        # Metadata
        sa.Column('created_at', sa.TIMESTAMP(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column('created_by', sa.Integer(),
                  sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
    )

    # Unique constraint: one version number per entity
    op.create_unique_constraint(
        'uq_entity_version_number',
        'entity_versions',
        ['entity_type', 'entity_id', 'version_number']
    )

    # Indexes for common queries
    op.create_index('ix_entity_versions_type_id', 'entity_versions',
                    ['entity_type', 'entity_id'])
    op.create_index('ix_entity_versions_hash', 'entity_versions',
                    ['config_hash'])
    op.create_index('ix_entity_versions_ecosystem', 'entity_versions',
                    ['ecosystem_id', 'entity_type'])
    op.create_index('ix_entity_versions_workspace', 'entity_versions',
                    ['workspace', 'is_active'])

    # Partial unique index: only one active version per entity per workspace
    op.execute("""
        CREATE UNIQUE INDEX ix_entity_versions_active_unique
        ON entity_versions (entity_type, entity_id, workspace)
        WHERE is_active = true
    """)

    # =========================================================================
    # WORKSPACES TABLE
    # Environment/workspace management for deployment targets
    # =========================================================================
    op.create_table(
        'workspaces',
        sa.Column('id', sa.Integer(), autoincrement=True, primary_key=True),
        sa.Column('ecosystem_id', sa.Integer(),
                  sa.ForeignKey('ecosystems.id', ondelete='CASCADE'), nullable=True,
                  comment='Ecosystem this workspace belongs to (null for system)'),
        sa.Column('name', sa.String(100), nullable=False,
                  comment='Workspace name: development, staging, production'),
        sa.Column('workspace_type', sa.String(50), nullable=False,
                  comment='Type: development, staging, production, custom'),
        sa.Column('description', sa.Text(), nullable=True,
                  comment='Workspace description'),

        # Git integration
        sa.Column('git_branch', sa.String(255), nullable=True,
                  comment='Associated git branch'),
        sa.Column('git_remote_url', sa.String(500), nullable=True,
                  comment='Git remote repository URL'),

        # Access control
        sa.Column('protected', sa.Boolean(), server_default='false', nullable=False,
                  comment='Whether this workspace requires approval for changes'),
        sa.Column('requires_approval', sa.Boolean(), server_default='false', nullable=False,
                  comment='Whether deployments require approval'),
        sa.Column('approvers', postgresql.JSONB, nullable=True,
                  comment='List of user IDs or roles that can approve'),

        # Active versions tracking (denormalized for fast lookup)
        sa.Column('active_versions', postgresql.JSONB, server_default='{}', nullable=False,
                  comment='Map of entity_type:slug -> version_id'),

        # Linked environment support
        sa.Column('linked_instance_id', sa.String(64), nullable=True,
                  comment='Instance ID if this workspace syncs to linked env'),
        sa.Column('auto_sync_enabled', sa.Boolean(), server_default='false', nullable=False,
                  comment='Whether to auto-sync to linked environment'),

        # Timestamps
        sa.Column('created_at', sa.TIMESTAMP(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True),
                  server_default=sa.func.now(), onupdate=sa.func.now(), nullable=False),
    )

    op.create_unique_constraint('uq_workspace_ecosystem_name', 'workspaces',
                                ['ecosystem_id', 'name'])
    op.create_index('ix_workspaces_ecosystem', 'workspaces', ['ecosystem_id'])
    op.create_index('ix_workspaces_type', 'workspaces', ['workspace_type'])

    # =========================================================================
    # DEPLOYMENTS TABLE
    # Track version deployments with approval workflow
    # =========================================================================
    op.create_table(
        'deployments',
        sa.Column('id', sa.Integer(), autoincrement=True, primary_key=True),

        # Source and target workspaces
        sa.Column('source_workspace_id', sa.Integer(),
                  sa.ForeignKey('workspaces.id', ondelete='SET NULL'), nullable=True,
                  comment='Workspace deployed from (null for initial)'),
        sa.Column('target_workspace_id', sa.Integer(),
                  sa.ForeignKey('workspaces.id', ondelete='CASCADE'), nullable=False,
                  comment='Workspace deployed to'),

        # What was deployed
        sa.Column('entity_type', sa.String(50), nullable=False),
        sa.Column('entity_id', sa.Integer(), nullable=False),
        sa.Column('entity_version_id', sa.Integer(),
                  sa.ForeignKey('entity_versions.id', ondelete='CASCADE'), nullable=False),
        sa.Column('from_version', sa.Integer(), nullable=True,
                  comment='Previous version number'),
        sa.Column('to_version', sa.Integer(), nullable=False,
                  comment='New version number'),

        # Status tracking
        sa.Column('status', sa.String(20), server_default='pending', nullable=False,
                  comment='pending, approved, deployed, rejected, rolled_back'),

        # Approval workflow
        sa.Column('requested_at', sa.TIMESTAMP(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column('requested_by', sa.Integer(),
                  sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('approved_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('approved_by', sa.Integer(),
                  sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('rejected_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('rejected_by', sa.Integer(),
                  sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('rejection_reason', sa.Text(), nullable=True),
        sa.Column('deployed_at', sa.TIMESTAMP(timezone=True), nullable=True),

        # Rollback support
        sa.Column('rollback_available', sa.Boolean(), server_default='true', nullable=False),
        sa.Column('rolled_back_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('rolled_back_by', sa.Integer(),
                  sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('rollback_reason', sa.Text(), nullable=True),
        sa.Column('rollback_to_deployment_id', sa.Integer(),
                  sa.ForeignKey('deployments.id', ondelete='SET NULL'), nullable=True,
                  comment='Deployment that was rolled back to'),

        # Notes
        sa.Column('deployment_notes', sa.Text(), nullable=True),
    )

    op.create_index('ix_deployments_entity', 'deployments',
                    ['entity_type', 'entity_id'])
    op.create_index('ix_deployments_status', 'deployments', ['status'])
    op.create_index('ix_deployments_target', 'deployments',
                    ['target_workspace_id', 'status'])
    op.create_index('ix_deployments_requested', 'deployments', ['requested_at'])

    # =========================================================================
    # SETTINGS CHANGE LOG TABLE
    # Audit trail for individual setting changes
    # =========================================================================
    op.create_table(
        'settings_change_log',
        sa.Column('id', sa.Integer(), autoincrement=True, primary_key=True),

        # What entity was changed
        sa.Column('entity_type', sa.String(50), nullable=False,
                  comment='Type: agent, ecosystem, workflow, etc.'),
        sa.Column('entity_id', sa.Integer(), nullable=False),
        sa.Column('ecosystem_id', sa.Integer(),
                  sa.ForeignKey('ecosystems.id', ondelete='CASCADE'), nullable=True),

        # What setting changed
        sa.Column('setting_path', sa.String(255), nullable=False,
                  comment='Dot-notation path: model_config.temperature'),
        sa.Column('setting_category', sa.String(100), nullable=True,
                  comment='Category: model_config, voice_config, etc.'),

        # Change details
        sa.Column('old_value', postgresql.JSONB, nullable=True),
        sa.Column('new_value', postgresql.JSONB, nullable=True),
        sa.Column('change_source', sa.String(50), nullable=True,
                  comment='api, ui, migration, seed, workflow'),

        # Attribution
        sa.Column('changed_at', sa.TIMESTAMP(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column('changed_by', sa.Integer(),
                  sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('change_reason', sa.Text(), nullable=True),

        # Request context
        sa.Column('request_id', sa.String(64), nullable=True,
                  comment='Request correlation ID'),
        sa.Column('ip_address', sa.String(45), nullable=True),
    )

    op.create_index('ix_settings_change_log_entity', 'settings_change_log',
                    ['entity_type', 'entity_id'])
    op.create_index('ix_settings_change_log_path', 'settings_change_log',
                    ['setting_path'])
    op.create_index('ix_settings_change_log_time', 'settings_change_log',
                    ['changed_at'])
    op.create_index('ix_settings_change_log_ecosystem', 'settings_change_log',
                    ['ecosystem_id', 'entity_type'])


def downgrade() -> None:
    """Remove universal versioning tables."""
    op.drop_table('settings_change_log')
    op.drop_table('deployments')
    op.drop_table('workspaces')
    op.drop_table('entity_versions')
