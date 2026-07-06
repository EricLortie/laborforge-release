"""conversation activity fields

Revision ID: e20b0c145c3c
Revises: 28245d2128b0
Create Date: 2026-01-04 10:44:48.103395

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e20b0c145c3c'
down_revision: Union[str, Sequence[str], None] = '28245d2128b0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # NOTE:
    # LaborForge's baseline migration bootstraps tables from *current* SQLAlchemy metadata
    # (see 688daef425f2_baseline.py). That means newer columns may already exist during a
    # fresh "alembic upgrade head" run (baseline creates them), and later migrations must
    # be resilient to that.
    #
    # Therefore, this migration uses Postgres IF NOT EXISTS guards so it is safe to run
    # both on drifted DBs and on freshly bootstrapped schemas.

    # Add denormalized activity columns (idempotent).
    op.execute("ALTER TABLE conversations ADD COLUMN IF NOT EXISTS last_activity_at TIMESTAMPTZ")
    op.execute("ALTER TABLE conversations ADD COLUMN IF NOT EXISTS last_message_at TIMESTAMPTZ")
    op.execute("ALTER TABLE conversations ADD COLUMN IF NOT EXISTS last_user_message_at TIMESTAMPTZ")
    op.execute("ALTER TABLE conversations ADD COLUMN IF NOT EXISTS last_assistant_message_at TIMESTAMPTZ")
    op.execute("ALTER TABLE conversations ADD COLUMN IF NOT EXISTS last_message_id INTEGER")

    # Add indexes (idempotent).
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_conversations_eco_agent_status_last_activity "
        "ON conversations (ecosystem_id, agent_id, status, last_activity_at)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_conversations_eco_status_last_activity "
        "ON conversations (ecosystem_id, status, last_activity_at)"
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Best-effort downgrade (idempotent).
    op.execute("DROP INDEX IF EXISTS idx_conversations_eco_status_last_activity")
    op.execute("DROP INDEX IF EXISTS idx_conversations_eco_agent_status_last_activity")

    op.execute("ALTER TABLE conversations DROP COLUMN IF EXISTS last_message_id")
    op.execute("ALTER TABLE conversations DROP COLUMN IF EXISTS last_assistant_message_at")
    op.execute("ALTER TABLE conversations DROP COLUMN IF EXISTS last_user_message_at")
    op.execute("ALTER TABLE conversations DROP COLUMN IF EXISTS last_message_at")
    op.execute("ALTER TABLE conversations DROP COLUMN IF EXISTS last_activity_at")
