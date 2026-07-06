"""conversation public directory listing

Revision ID: dc07c8ce360c
Revises: f3a25e62cbaa
Create Date: 2026-01-05 12:00:40.897271

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'dc07c8ce360c'
down_revision: Union[str, Sequence[str], None] = 'f3a25e62cbaa'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # NOTE:
    # The baseline migration bootstraps core tables via Base.metadata.create_all(checkfirst=True),
    # which can already include this column/index on fresh installs. Keep this migration idempotent
    # so `alembic upgrade head` works both for fresh DBs and existing DBs.

    # Add column safely (Postgres supports IF NOT EXISTS on ADD COLUMN).
    # Also set a DEFAULT to support existing rows on non-empty DBs.
    op.execute(
        "ALTER TABLE conversations "
        "ADD COLUMN IF NOT EXISTS public_directory_listed BOOLEAN NOT NULL DEFAULT FALSE"
    )
    # Best-effort: remove the DEFAULT (not required, but keeps schema closer to model defaults).
    op.execute(
        "ALTER TABLE conversations "
        "ALTER COLUMN public_directory_listed DROP DEFAULT"
    )

    # Index (idempotent)
    op.create_index(
        op.f('ix_conversations_public_directory_listed'),
        'conversations',
        ['public_directory_listed'],
        unique=False,
        if_not_exists=True,
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Idempotent downgrade (dev convenience)
    op.drop_index(
        op.f('ix_conversations_public_directory_listed'),
        table_name='conversations',
        if_exists=True,
    )
    op.execute("ALTER TABLE conversations DROP COLUMN IF EXISTS public_directory_listed")
