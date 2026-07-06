"""messages.sender_type CHECK constraint for canonical values

Closes the Phase 5 schema gap: ``Message.sender_type`` had no DB-level
constraint, only the informal convention "user"/"agent"/"system"/etc.
The audit found 7 distinct values used in the codebase and a scheduler
path that briefly stuffed an agent's display name into the column. A
DB-level CHECK enforces the canonical set so the column can no longer
drift quietly.

Canonical values (in sync with
``modules.conversations.message_builder.CANONICAL_SENDER_TYPES``):

    user, agent, system,
    external_messaging, external_chat, external_email,
    integration_watch

NULL is also allowed (defensive — pre-existing rows may not have it
populated, and adding NOT NULL is out of scope here). Future migrations
can tighten this once a backfill normalizes the historical rows.

Adding a new sender_type requires:
  1. Add the constant to message_builder.SENDER_* + CANONICAL_SENDER_TYPES
  2. New migration extending this CHECK list

Revision ID: 7c4b9a3e1d56
Revises: 468d9d886f82
Create Date: 2026-05-08 14:30:00.000000
"""
from typing import Sequence, Union

from alembic import op


revision: str = "7c4b9a3e1d56"
down_revision: Union[str, Sequence[str], None] = "468d9d886f82"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_CHECK_NAME = "ck_messages_sender_type_canonical"
_ALLOWED = (
    "user",
    "agent",
    "system",
    "external_messaging",
    "external_chat",
    "external_email",
    "integration_watch",
)


def upgrade() -> None:
    # First, normalize any unexpected legacy rows. Anything not in the
    # canonical set gets coerced to NULL — better to lose the type
    # attribution than fail the migration. The audit found one path
    # writing agent.name (a display string) into sender_type; that
    # row is rare in practice but cleaning it up here is cheap
    # insurance.
    allowed_sql = ", ".join(f"'{v}'" for v in _ALLOWED)
    op.execute(
        f"""
        UPDATE messages
        SET sender_type = NULL
        WHERE sender_type IS NOT NULL
          AND sender_type NOT IN ({allowed_sql})
        """
    )

    # Add the CHECK constraint. NULL is allowed.
    op.create_check_constraint(
        _CHECK_NAME,
        "messages",
        f"sender_type IS NULL OR sender_type IN ({allowed_sql})",
    )


def downgrade() -> None:
    op.drop_constraint(_CHECK_NAME, "messages", type_="check")
