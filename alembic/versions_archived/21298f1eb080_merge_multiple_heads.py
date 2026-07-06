"""merge_multiple_heads

Revision ID: 21298f1eb080
Revises: ba7ab1c5f224, cda6dce4f9ed
Create Date: 2025-11-14 18:34:56.018047

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '21298f1eb080'
down_revision: Union[str, Sequence[str], None] = ('ba7ab1c5f224', 'cda6dce4f9ed')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
