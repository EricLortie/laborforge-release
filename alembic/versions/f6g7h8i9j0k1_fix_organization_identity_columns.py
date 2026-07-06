"""fix_organization_identity_columns

Revision ID: f6g7h8i9j0k1
Revises: e5f6g7h8i9j0
Create Date: 2026-02-15 03:10:00.000000

Adds missing columns to organization_identity table that were in the model
but not in the initial migration.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'f6g7h8i9j0k1'
down_revision: Union[str, Sequence[str], None] = 'e5f6g7h8i9j0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add missing columns to organization_identity."""

    # Add missing domain verification columns
    op.add_column('organization_identity', sa.Column(
        'domain_verified_at',
        sa.TIMESTAMP(timezone=True),
        nullable=True,
        comment='When domain ownership was verified'
    ))
    op.add_column('organization_identity', sa.Column(
        'domain_verification_method',
        sa.String(length=50),
        nullable=True,
        comment='Method: dns_txt, well_known, manual'
    ))

    # Add missing key metadata columns
    op.add_column('organization_identity', sa.Column(
        'key_version',
        sa.Integer(),
        server_default='1',
        nullable=False,
        comment='Key rotation version'
    ))
    op.add_column('organization_identity', sa.Column(
        'signature_algorithm',
        sa.String(length=32),
        server_default='ed25519',
        nullable=False,
        comment='Signature algorithm used'
    ))

    # Add missing enrollment columns (rename our_enrolled_at to enrolled_at pattern)
    op.add_column('organization_identity', sa.Column(
        'enrolled_at',
        sa.TIMESTAMP(timezone=True),
        nullable=True,
        comment='When this instance was enrolled'
    ))
    op.add_column('organization_identity', sa.Column(
        'enrolled_by_instance_id',
        sa.String(length=64),
        nullable=True,
        comment='Instance that enrolled this instance'
    ))

    # Add audit column
    op.add_column('organization_identity', sa.Column(
        'created_by_user_id',
        sa.Integer(),
        nullable=True,
        comment='User who created the org identity'
    ))

    # Copy data from old columns if they exist
    # Note: Using raw SQL to handle column existence check
    op.execute("""
        UPDATE organization_identity
        SET enrolled_at = our_enrolled_at,
            enrolled_by_instance_id = our_enrolled_by_instance_id
        WHERE our_enrolled_at IS NOT NULL
    """)

    # Drop the old prefixed columns
    op.drop_column('organization_identity', 'our_enrolled_at')
    op.drop_column('organization_identity', 'our_enrolled_by_instance_id')


def downgrade() -> None:
    """Remove the added columns."""

    # Re-add the old columns
    op.add_column('organization_identity', sa.Column(
        'our_enrolled_at',
        sa.TIMESTAMP(timezone=True),
        nullable=True
    ))
    op.add_column('organization_identity', sa.Column(
        'our_enrolled_by_instance_id',
        sa.String(length=64),
        nullable=True
    ))

    # Copy data back
    op.execute("""
        UPDATE organization_identity
        SET our_enrolled_at = enrolled_at,
            our_enrolled_by_instance_id = enrolled_by_instance_id
        WHERE enrolled_at IS NOT NULL
    """)

    # Drop the new columns
    op.drop_column('organization_identity', 'created_by_user_id')
    op.drop_column('organization_identity', 'enrolled_by_instance_id')
    op.drop_column('organization_identity', 'enrolled_at')
    op.drop_column('organization_identity', 'signature_algorithm')
    op.drop_column('organization_identity', 'key_version')
    op.drop_column('organization_identity', 'domain_verification_method')
    op.drop_column('organization_identity', 'domain_verified_at')
