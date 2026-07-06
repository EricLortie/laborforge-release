"""rename agent is_system_agent to is_platform_agent

Mirrors the ecosystem is_system -> is_platform rename (cc90056f3f16). Completes
the "system -> platform" terminology migration on the agents table. The column
carries no index (unlike ecosystems.is_system), so this is a plain rename that
preserves data.

Revision ID: 9e4c7a1b2f80
Revises: 5da17cd5cfdb
Create Date: 2026-06-27 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9e4c7a1b2f80'
down_revision: Union[str, Sequence[str], None] = '5da17cd5cfdb'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Rename is_system_agent to is_platform_agent on agents table."""
    op.alter_column('agents', 'is_system_agent', new_column_name='is_platform_agent')


def downgrade() -> None:
    """Rename is_platform_agent back to is_system_agent on agents table."""
    op.alter_column('agents', 'is_platform_agent', new_column_name='is_system_agent')
