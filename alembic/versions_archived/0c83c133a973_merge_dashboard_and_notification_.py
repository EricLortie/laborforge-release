"""merge dashboard and notification branches

Revision ID: 0c83c133a973
Revises: 44477ab5fb48, a1b2c3d4e5f6
Create Date: 2025-11-09 19:53:59.326541

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0c83c133a973'
down_revision: Union[str, Sequence[str], None] = ('44477ab5fb48', 'a1b2c3d4e5f6')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
