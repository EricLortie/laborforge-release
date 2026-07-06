"""add enabled_integration_kinds to ecosystems

PR 7 of the integration-providers initiative: per-tenant kind
enablement. Adds a nullable ARRAY(String) column to the ecosystems
table. NULL means "all kinds enabled" (preserves pre-PR-7 behavior
for every existing ecosystem); a non-NULL value is an explicit
allowlist of kind slugs.

Revision ID: c4a1b8e7d3f0
Revises: b32933601afa
Create Date: 2026-06-02 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'c4a1b8e7d3f0'
down_revision: Union[str, Sequence[str], None] = 'b32933601afa'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'ecosystems',
        sa.Column(
            'enabled_integration_kinds',
            postgresql.ARRAY(sa.String()),
            nullable=True,
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('ecosystems', 'enabled_integration_kinds')
