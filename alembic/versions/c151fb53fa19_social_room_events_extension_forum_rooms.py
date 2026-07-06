"""social_room_events — extend to support forum-room events

Revision ID: c151fb53fa19
Revises: 998cba6bcd3a
Create Date: 2026-05-18 21:57:21.729626

Closes link 1a of the autonomous-social audit. The existing
``social_room_events`` table was conversation-scoped (V1 chat rooms);
this migration extends it so the same event queue + processor
infrastructure works for V2 forum rooms too.

Schema additions (all additive; existing chat-shape rows are unaffected):

  - ``social_room_events.conversation_id`` becomes nullable. V2 forum
    events have no chat conversation backing them; the ``room_id``
    column (below) carries the tenant scope instead.

  - 4 new nullable FK columns on social_room_events:
      * ``room_id`` → social_rooms.id (CASCADE on delete)
      * ``room_post_id`` → room_posts.id (SET NULL on delete)
      * ``room_thread_id`` → room_threads.id (SET NULL on delete)
      * ``room_artifact_id`` → room_artifacts.id (SET NULL on delete)

  - One new index: ``ix_social_room_events_room_id`` for the
    per-room pending-event lookup the V2 processor uses.

  - One new CHECK constraint: ``ck_social_room_events_scoped`` —
    enforces that at least one of conversation_id or room_id is set
    so every event has a tenant scope. Both NULL would orphan the
    row from any RLS check.

Event vocabulary unchanged for V1; V2 adds the ``room.*`` family:
``room.post.created``, ``room.thread.opened``, ``room.thread.resolved``,
``room.artifact.proposed``, ``room.artifact.finalized``.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c151fb53fa19'
down_revision: Union[str, Sequence[str], None] = '998cba6bcd3a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Make conversation_id nullable so V2 forum events (which have no
    # backing Conversation row) can coexist with V1 chat events in the
    # same queue table.
    op.alter_column(
        'social_room_events', 'conversation_id',
        existing_type=sa.INTEGER(),
        nullable=True,
    )

    # Forum-room scope columns. All nullable: a single row only sets
    # the foreign keys relevant to its event_type. The CHECK constraint
    # below ensures at least one of conversation_id / room_id is set.
    op.add_column(
        'social_room_events',
        sa.Column('room_id', sa.Integer(), nullable=True),
    )
    op.add_column(
        'social_room_events',
        sa.Column('room_post_id', sa.Integer(), nullable=True),
    )
    op.add_column(
        'social_room_events',
        sa.Column('room_thread_id', sa.Integer(), nullable=True),
    )
    op.add_column(
        'social_room_events',
        sa.Column('room_artifact_id', sa.Integer(), nullable=True),
    )

    op.create_index(
        op.f('ix_social_room_events_room_id'),
        'social_room_events', ['room_id'], unique=False,
    )

    # CASCADE for the room scope: when a room is deleted (hard delete,
    # not the soft-delete via terminated_at), the events go with it —
    # they're meaningless without context. The trigger references
    # (post/thread/artifact) use SET NULL so the historical event row
    # survives a redaction of the triggering artifact.
    op.create_foreign_key(
        'fk_social_room_events_room',
        'social_room_events', 'social_rooms',
        ['room_id'], ['id'],
        ondelete='CASCADE',
    )
    op.create_foreign_key(
        'fk_social_room_events_room_post',
        'social_room_events', 'room_posts',
        ['room_post_id'], ['id'],
        ondelete='SET NULL',
    )
    op.create_foreign_key(
        'fk_social_room_events_room_thread',
        'social_room_events', 'room_threads',
        ['room_thread_id'], ['id'],
        ondelete='SET NULL',
    )
    op.create_foreign_key(
        'fk_social_room_events_room_artifact',
        'social_room_events', 'room_artifacts',
        ['room_artifact_id'], ['id'],
        ondelete='SET NULL',
    )

    # Every event must have a tenant scope: either the V1 conversation
    # backing OR the V2 room scope. Both NULL would orphan the row
    # from RLS / multi-tenant filtering.
    op.create_check_constraint(
        'ck_social_room_events_scoped',
        'social_room_events',
        '(conversation_id IS NOT NULL) OR (room_id IS NOT NULL)',
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('ck_social_room_events_scoped', 'social_room_events', type_='check')
    op.drop_constraint('fk_social_room_events_room_artifact', 'social_room_events', type_='foreignkey')
    op.drop_constraint('fk_social_room_events_room_thread', 'social_room_events', type_='foreignkey')
    op.drop_constraint('fk_social_room_events_room_post', 'social_room_events', type_='foreignkey')
    op.drop_constraint('fk_social_room_events_room', 'social_room_events', type_='foreignkey')
    op.drop_index(op.f('ix_social_room_events_room_id'), table_name='social_room_events')
    op.drop_column('social_room_events', 'room_artifact_id')
    op.drop_column('social_room_events', 'room_thread_id')
    op.drop_column('social_room_events', 'room_post_id')
    op.drop_column('social_room_events', 'room_id')

    # Restore NOT NULL only if no V2 (room-scoped) rows exist.
    # Operators running this on a system that has used V2 should query
    # ``SELECT COUNT(*) FROM social_room_events WHERE conversation_id
    # IS NULL`` first and clear those rows before downgrading.
    op.alter_column(
        'social_room_events', 'conversation_id',
        existing_type=sa.INTEGER(),
        nullable=False,
    )
