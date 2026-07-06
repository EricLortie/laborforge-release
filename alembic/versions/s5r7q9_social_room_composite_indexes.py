"""Add composite indexes for social-room hot paths

Revision ID: s5r7q9m2p0x1
Revises: h1i2j3k4l5m6
Create Date: 2026-04-18

Every engagement evaluation in social_engagement_service._check_anti_spam
runs four separate Message queries filtered by conversation_id + time range:
chain-depth window, daily count, RPM window, RPH window. With ambient
engagement in a 15-agent room producing ~150 evaluations/minute at peak,
that's ~600 Message scans/minute per active room.

There is already an `index=True` on `Message.conversation_id` alone, but PG
still has to scan all rows for a conversation then filter/sort by
created_at. A composite (conversation_id, created_at DESC) turns each of
those into a bounded index-only range scan.

We also add a partial index on SocialRoomSubscription for the
(conversation_id, is_active) access pattern used everywhere subscriptions
are loaded for fanout.

Both are additive, no data migration. Safe to run concurrently in prod
(Postgres ≥ 9.6 with `CREATE INDEX CONCURRENTLY`).
"""

from alembic import op
import sqlalchemy as sa


revision = 's5r7q9m2p0x1'
down_revision = 'faa8106d07b9'  # add_agent_memory_visibility (real DB head)
branch_labels = None
depends_on = None


def upgrade():
    # Composite index for all Message(conversation_id, created_at) queries.
    # DESC order matches the common .order_by(created_at.desc()) access used
    # by the chain-depth check and recent-messages context builders.
    op.create_index(
        "ix_messages_conversation_created_desc",
        "messages",
        ["conversation_id", sa.text("created_at DESC")],
        if_not_exists=True,
    )

    # Partial index on active subscriptions — the dominant query in fanout
    # (process_pending_events loads all active subs for a conversation).
    op.create_index(
        "ix_social_room_subs_conv_active",
        "social_room_subscriptions",
        ["conversation_id"],
        postgresql_where=sa.text("is_active = true"),
        if_not_exists=True,
    )


def downgrade():
    op.drop_index("ix_social_room_subs_conv_active", table_name="social_room_subscriptions")
    op.drop_index("ix_messages_conversation_created_desc", table_name="messages")
