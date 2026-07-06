"""Federation privacy phase 1 - redaction tracking

Adds support for tracking redaction applied to federated messages.

Revision ID: b2c3d4e5f6g7
Revises: 39e3d805cdf1
Create Date: 2026-02-19 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


# revision identifiers, used by Alembic.
revision: str = 'b2c3d4e5f6g7'
down_revision: Union[str, Sequence[str], None] = '39e3d805cdf1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add redaction_applied column to federated_invocation_traces."""
    # Add column to track which redaction types were applied to message previews
    op.add_column(
        'federated_invocation_traces',
        sa.Column('redaction_applied', JSONB, nullable=True, server_default='[]')
    )


def downgrade() -> None:
    """Remove redaction_applied column."""
    op.drop_column('federated_invocation_traces', 'redaction_applied')
