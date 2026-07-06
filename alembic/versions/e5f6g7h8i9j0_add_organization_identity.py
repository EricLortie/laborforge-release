"""add_organization_identity

Revision ID: e5f6g7h8i9j0
Revises: 800b17148a4f
Create Date: 2026-02-14 16:00:00.000000

Adds organization identity tables and linked environment fields for
multi-environment federation (dev/staging/prod environments linked
under the same organization with cryptographic proof).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'e5f6g7h8i9j0'
down_revision: Union[str, Sequence[str], None] = '800b17148a4f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add organization identity tables and linked environment fields."""

    # =========================================================================
    # NEW TABLES
    # =========================================================================

    # organization_identity - Organization identity for multi-env federation
    op.create_table(
        'organization_identity',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),

        # Organization identification
        sa.Column('org_id', sa.String(length=64), nullable=False,
                  comment='Unique org identifier, e.g., "laborforge"'),
        sa.Column('display_name', sa.String(length=255), nullable=True,
                  comment='Human-readable organization name'),
        sa.Column('domain', sa.String(length=255), nullable=True,
                  comment='Primary domain for DNS verification'),
        sa.Column('domain_verified', sa.Boolean(), server_default='false', nullable=False,
                  comment='Whether domain ownership is verified'),

        # Cryptographic identity
        sa.Column('public_key_b64', sa.String(length=128), nullable=False,
                  comment='Ed25519 organization public key (base64)'),
        sa.Column('private_key_b64', sa.Text(), nullable=True,
                  comment='Ed25519 org private key - only on root instance (encrypted)'),

        # Instance role
        sa.Column('is_root_instance', sa.Boolean(), server_default='false', nullable=False,
                  comment='Whether this instance is the organization root'),
        sa.Column('root_instance_id', sa.String(length=64), nullable=True,
                  comment='Instance ID of the root (for non-root instances)'),

        # Our enrollment
        sa.Column('our_instance_id', sa.String(length=64), nullable=True,
                  comment='This instance ID'),
        sa.Column('our_env_role', sa.String(length=50), nullable=True,
                  comment='Environment role: development, staging, production'),
        sa.Column('our_env_name', sa.String(length=255), nullable=True,
                  comment='Environment display name'),
        sa.Column('our_membership_signature', sa.Text(), nullable=True,
                  comment='Org signature proving our membership'),
        sa.Column('our_enrolled_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('our_enrolled_by_instance_id', sa.String(length=64), nullable=True,
                  comment='Instance that enrolled us'),

        # Timestamps
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),

        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('org_id', name='uq_organization_identity_org_id')
    )
    op.create_index('ix_organization_identity_org_id', 'organization_identity', ['org_id'])

    # environment_enrollment - Tracks enrolled environments (on root instance)
    op.create_table(
        'environment_enrollment',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),

        # Organization link
        sa.Column('org_id', sa.String(length=64), nullable=False,
                  comment='Organization ID'),

        # Enrolled instance
        sa.Column('instance_id', sa.String(length=64), nullable=False,
                  comment='Instance ID of enrolled environment'),
        sa.Column('instance_public_key_b64', sa.String(length=128), nullable=False,
                  comment='Instance public key at time of enrollment'),

        # Environment details
        sa.Column('environment_role', sa.String(length=50), nullable=False,
                  comment='development, staging, production'),
        sa.Column('environment_name', sa.String(length=255), nullable=True,
                  comment='Human-readable environment name'),

        # Enrollment metadata
        sa.Column('enrolled_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('enrolled_by_instance_id', sa.String(length=64), nullable=True,
                  comment='Instance that performed the enrollment'),
        sa.Column('enrolled_by_user_id', sa.Integer(), nullable=True,
                  comment='User who approved the enrollment'),
        sa.Column('enrollment_method', sa.String(length=20), nullable=False,
                  comment='token, approval, self'),
        sa.Column('token_id', sa.String(length=64), nullable=True,
                  comment='Token used for enrollment (if any)'),

        # Status
        sa.Column('is_active', sa.Boolean(), server_default='true', nullable=False),
        sa.Column('revoked_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('revoked_by_user_id', sa.Integer(), nullable=True),

        # Signature
        sa.Column('membership_signature_b64', sa.Text(), nullable=True,
                  comment='Org signature of membership'),

        # Timestamps
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),

        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('org_id', 'instance_id', name='uq_environment_enrollment_instance')
    )
    op.create_index('ix_environment_enrollment_org_id', 'environment_enrollment', ['org_id'])
    op.create_index('ix_environment_enrollment_instance_id', 'environment_enrollment', ['instance_id'])
    op.create_index('ix_environment_enrollment_is_active', 'environment_enrollment', ['is_active'])

    # enrollment_tokens - One-time tokens for environment enrollment
    op.create_table(
        'enrollment_tokens',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),

        # Token identification
        sa.Column('token_id', sa.String(length=64), nullable=False,
                  comment='Unique token identifier'),
        sa.Column('org_id', sa.String(length=64), nullable=False,
                  comment='Organization ID'),
        sa.Column('token_hash', sa.String(length=64), nullable=False,
                  comment='SHA256 hash of token (token not stored)'),

        # Token configuration
        sa.Column('intended_role', sa.String(length=50), nullable=False,
                  comment='Role for the enrolling instance'),
        sa.Column('intended_name', sa.String(length=255), nullable=True,
                  comment='Name hint for the environment'),

        # Validity
        sa.Column('expires_at', sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column('max_uses', sa.Integer(), server_default='1', nullable=False),
        sa.Column('use_count', sa.Integer(), server_default='0', nullable=False),

        # Revocation
        sa.Column('is_revoked', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('revoked_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('revoked_by_user_id', sa.Integer(), nullable=True),

        # Audit
        sa.Column('created_by_user_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),

        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('token_id', name='uq_enrollment_tokens_token_id'),
        sa.UniqueConstraint('token_hash', name='uq_enrollment_tokens_token_hash')
    )
    op.create_index('ix_enrollment_tokens_org_id', 'enrollment_tokens', ['org_id'])
    op.create_index('ix_enrollment_tokens_expires_at', 'enrollment_tokens', ['expires_at'])

    # =========================================================================
    # EXTEND federated_peers TABLE
    # =========================================================================

    # Linked environment fields
    op.add_column('federated_peers', sa.Column(
        'is_linked_environment',
        sa.Boolean(),
        server_default='false',
        nullable=False,
        comment='Whether this peer is a linked environment (same org)'
    ))
    op.add_column('federated_peers', sa.Column(
        'linked_org_id',
        sa.String(length=64),
        nullable=True,
        comment='Organization ID if linked environment'
    ))
    op.add_column('federated_peers', sa.Column(
        'linked_env_role',
        sa.String(length=50),
        nullable=True,
        comment='Environment role if linked (development, staging, production)'
    ))
    op.add_column('federated_peers', sa.Column(
        'linked_env_name',
        sa.String(length=255),
        nullable=True,
        comment='Environment name if linked'
    ))
    op.add_column('federated_peers', sa.Column(
        'linked_env_verified_at',
        sa.TIMESTAMP(timezone=True),
        nullable=True,
        comment='When linked environment status was last verified'
    ))
    op.add_column('federated_peers', sa.Column(
        'linked_org_signature',
        sa.Text(),
        nullable=True,
        comment='Org membership signature for verification'
    ))

    # Linked environment permissions
    op.add_column('federated_peers', sa.Column(
        'linked_allow_agent_migration',
        sa.Boolean(),
        server_default='false',
        nullable=False,
        comment='Allow agent migration from/to this environment'
    ))
    op.add_column('federated_peers', sa.Column(
        'linked_allow_data_sync',
        sa.Boolean(),
        server_default='false',
        nullable=False,
        comment='Allow data synchronization with this environment'
    ))
    op.add_column('federated_peers', sa.Column(
        'linked_allow_config_push',
        sa.Boolean(),
        server_default='false',
        nullable=False,
        comment='Allow config push from this environment'
    ))
    op.add_column('federated_peers', sa.Column(
        'linked_allow_schema_compare',
        sa.Boolean(),
        server_default='true',
        nullable=False,
        comment='Allow schema comparison with this environment'
    ))

    # Create index for linked environments
    op.create_index(
        'ix_federated_peers_linked_env',
        'federated_peers',
        ['is_linked_environment', 'linked_org_id'],
        postgresql_where=sa.text('is_linked_environment = true')
    )


def downgrade() -> None:
    """Remove organization identity tables and linked environment fields."""

    # Drop index
    op.drop_index('ix_federated_peers_linked_env', table_name='federated_peers')

    # Remove columns from federated_peers
    op.drop_column('federated_peers', 'linked_allow_schema_compare')
    op.drop_column('federated_peers', 'linked_allow_config_push')
    op.drop_column('federated_peers', 'linked_allow_data_sync')
    op.drop_column('federated_peers', 'linked_allow_agent_migration')
    op.drop_column('federated_peers', 'linked_org_signature')
    op.drop_column('federated_peers', 'linked_env_verified_at')
    op.drop_column('federated_peers', 'linked_env_name')
    op.drop_column('federated_peers', 'linked_env_role')
    op.drop_column('federated_peers', 'linked_org_id')
    op.drop_column('federated_peers', 'is_linked_environment')

    # Drop tables in reverse dependency order
    op.drop_index('ix_enrollment_tokens_expires_at', table_name='enrollment_tokens')
    op.drop_index('ix_enrollment_tokens_org_id', table_name='enrollment_tokens')
    op.drop_table('enrollment_tokens')

    op.drop_index('ix_environment_enrollment_is_active', table_name='environment_enrollment')
    op.drop_index('ix_environment_enrollment_instance_id', table_name='environment_enrollment')
    op.drop_index('ix_environment_enrollment_org_id', table_name='environment_enrollment')
    op.drop_table('environment_enrollment')

    op.drop_index('ix_organization_identity_org_id', table_name='organization_identity')
    op.drop_table('organization_identity')
