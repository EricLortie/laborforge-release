"""add magic link tokens

Revision ID: 97945b596309
Revises: b3f2a8d91c04
Create Date: 2026-07-03 00:07:32.973221

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '97945b596309'
down_revision: Union[str, Sequence[str], None] = 'b3f2a8d91c04'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('magic_link_tokens',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('email', sa.String(length=255), nullable=False),
    sa.Column('requested_ip', sa.String(length=64), nullable=True),
    sa.Column('expires_at', sa.TIMESTAMP(timezone=True), nullable=False),
    sa.Column('used_at', sa.TIMESTAMP(timezone=True), nullable=True),
    sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_magic_link_token', 'magic_link_tokens', ['token_hash'], unique=False)
    op.create_index('ix_magic_link_user', 'magic_link_tokens', ['user_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_magic_link_user', table_name='magic_link_tokens')
    op.drop_index('ix_magic_link_token', table_name='magic_link_tokens')
    op.drop_table('magic_link_tokens')
