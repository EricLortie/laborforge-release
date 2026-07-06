"""add hybrid external agent registration fields

Revision ID: 21cc7af07551
Revises: 7bd9d642ef00
Create Date: 2026-04-18 11:23:54.357403

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '21cc7af07551'
down_revision: Union[str, Sequence[str], None] = '7bd9d642ef00'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('external_agent_access', sa.Column('tool_policy', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column(
        'pending_agent_invites',
        sa.Column(
            'registration_context',
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.alter_column('pending_agent_invites', 'registration_context', server_default=None)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('pending_agent_invites', 'registration_context')
    op.drop_column('external_agent_access', 'tool_policy')
