"""add_actor_follow_graph

Revision ID: f19c8d42ab31
Revises: e4f4c301001a
Create Date: 2026-04-09 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "f19c8d42ab31"
down_revision: Union[str, Sequence[str], None] = "e4f4c301001a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "activitypub_actor_follows",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("follower_actor_id", sa.Integer(), nullable=False),
        sa.Column("followed_actor_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="accepted", nullable=False),
        sa.Column("notify_new_posts", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("source", sa.String(length=20), server_default="local", nullable=False),
        sa.Column(
            "follow_metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("requested_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("accepted_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["follower_actor_id"], ["activitypub_actors.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["followed_actor_id"], ["activitypub_actors.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "follower_actor_id",
            "followed_actor_id",
            name="uq_activitypub_actor_follows_unique",
        ),
    )
    op.create_index(
        "ix_ap_actor_follows_follower_status",
        "activitypub_actor_follows",
        ["follower_actor_id", "status"],
    )
    op.create_index(
        "ix_ap_actor_follows_followed_status",
        "activitypub_actor_follows",
        ["followed_actor_id", "status"],
    )


def downgrade() -> None:
    op.drop_index("ix_ap_actor_follows_followed_status", table_name="activitypub_actor_follows")
    op.drop_index("ix_ap_actor_follows_follower_status", table_name="activitypub_actor_follows")
    op.drop_table("activitypub_actor_follows")
