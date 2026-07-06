"""add users.hotkey_overrides (per-user hotkey cascade layer)

Adds the per-user keyboard-shortcut override column — layer 4 of the hotkey
bindings cascade (platform default -> admin -> tenant -> user). Platform-wide
JSONB so a user's personal shortcuts follow them across ecosystems; applied
client-side on top of the cascaded ecosystem bindings.

See docs/architecture/HOTKEY_BINDINGS.md.

NOTE: hand-authored in a worktree where `alembic revision --autogenerate`
cannot run (no DB/deps; the dev container runs the main checkout). It chains
off the single current head (a1d3f5b7c920) and is a single additive column.
Per repo convention, re-run `alembic revision --autogenerate` in-container
after merge to confirm no drift (the diff should be empty / this exact column).

Revision ID: h0tk3yb1nds1
Revises: a1d3f5b7c920
Create Date: 2026-06-29 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'h0tk3yb1nds1'
down_revision: Union[str, Sequence[str], None] = 'a1d3f5b7c920'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'users',
        sa.Column('hotkey_overrides', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column('users', 'hotkey_overrides')
