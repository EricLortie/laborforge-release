"""rename ecosystem is_system to is_platform

Revision ID: cc90056f3f16
Revises: 919e42a66819
Create Date: 2026-03-02 14:33:41.482608

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'cc90056f3f16'
down_revision: Union[str, Sequence[str], None] = '919e42a66819'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Rename is_system to is_platform on ecosystems table."""
    # Drop old index
    op.drop_index('ix_ecosystems_is_system', table_name='ecosystems')

    # Rename column (preserves data)
    op.alter_column('ecosystems', 'is_system', new_column_name='is_platform')

    # Create new index
    op.create_index(op.f('ix_ecosystems_is_platform'), 'ecosystems', ['is_platform'], unique=False)


def downgrade() -> None:
    """Rename is_platform back to is_system on ecosystems table."""
    # Drop new index
    op.drop_index(op.f('ix_ecosystems_is_platform'), table_name='ecosystems')

    # Rename column back
    op.alter_column('ecosystems', 'is_platform', new_column_name='is_system')

    # Recreate old index
    op.create_index('ix_ecosystems_is_system', 'ecosystems', ['is_system'], unique=False)
