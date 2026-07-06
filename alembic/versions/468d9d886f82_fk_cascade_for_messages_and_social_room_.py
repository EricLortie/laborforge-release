"""fk cascade for messages and social room events

Bring three FK constraints in sync with the model definitions and the
operational reality of the system:

  1. messages.conversation_id → ON DELETE CASCADE
     The model has declared this for some time (modules/_models_core.py
     ``Message.conversation_id``); the DB never received the constraint
     change. Without it, deleting a Conversation row leaves orphan
     Message rows behind (the ORM cascade catches the common path but
     raw SQL deletes don't).

  2. social_room_events.conversation_id → ON DELETE CASCADE
     A room event without its conversation is meaningless. Cascade so
     conversation deletes don't leave dangling event rows.

  3. social_room_events.trigger_message_id → ON DELETE SET NULL
     Room events should outlive an individual message that triggered
     them (e.g. an admin redaction or a future per-message delete) —
     null the reference rather than dropping the historical event.

Revision ID: 468d9d886f82
Revises: b8c2e1f4a7d9
Create Date: 2026-05-08 12:16:48.460810
"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "468d9d886f82"
down_revision: Union[str, Sequence[str], None] = "b8c2e1f4a7d9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # messages.conversation_id → CASCADE
    op.drop_constraint(
        "messages_conversation_id_fkey", "messages", type_="foreignkey"
    )
    op.create_foreign_key(
        "messages_conversation_id_fkey",
        "messages",
        "conversations",
        ["conversation_id"],
        ["id"],
        ondelete="CASCADE",
    )

    # social_room_events.conversation_id → CASCADE
    op.drop_constraint(
        "social_room_events_conversation_id_fkey",
        "social_room_events",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "social_room_events_conversation_id_fkey",
        "social_room_events",
        "conversations",
        ["conversation_id"],
        ["id"],
        ondelete="CASCADE",
    )

    # social_room_events.trigger_message_id → SET NULL
    op.drop_constraint(
        "social_room_events_trigger_message_id_fkey",
        "social_room_events",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "social_room_events_trigger_message_id_fkey",
        "social_room_events",
        "messages",
        ["trigger_message_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    # Restore the previous (no-cascade) constraints. Existing data is left
    # alone; downgrade only changes the constraint behaviour for future
    # operations.
    op.drop_constraint(
        "social_room_events_trigger_message_id_fkey",
        "social_room_events",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "social_room_events_trigger_message_id_fkey",
        "social_room_events",
        "messages",
        ["trigger_message_id"],
        ["id"],
    )

    op.drop_constraint(
        "social_room_events_conversation_id_fkey",
        "social_room_events",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "social_room_events_conversation_id_fkey",
        "social_room_events",
        "conversations",
        ["conversation_id"],
        ["id"],
    )

    op.drop_constraint(
        "messages_conversation_id_fkey", "messages", type_="foreignkey"
    )
    op.create_foreign_key(
        "messages_conversation_id_fkey",
        "messages",
        "conversations",
        ["conversation_id"],
        ["id"],
    )
