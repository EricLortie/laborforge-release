"""add_email_provider_oauth_fields

Revision ID: 6d7648267fef
Revises: f569af8b3986
Create Date: 2026-04-10 16:57:51.362040

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '6d7648267fef'
down_revision: Union[str, Sequence[str], None] = 'f569af8b3986'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('email_providers', sa.Column('display_name', sa.String(length=100), nullable=True))
    op.add_column('email_providers', sa.Column('connected_account_id', sa.Integer(), nullable=True))
    op.add_column(
        'email_providers',
        sa.Column('oauth_status', sa.String(length=30), nullable=False, server_default='not_required'),
    )
    op.add_column('email_providers', sa.Column('oauth_user_id', sa.Integer(), nullable=True))
    op.add_column('email_providers', sa.Column('oauth_connected_at', sa.TIMESTAMP(timezone=True), nullable=True))
    op.add_column('email_providers', sa.Column('oauth_expires_at', sa.TIMESTAMP(timezone=True), nullable=True))
    op.add_column(
        'email_providers',
        sa.Column('oauth_scopes', sa.JSON(), nullable=False, server_default=sa.text("'[]'::json")),
    )
    op.add_column(
        'email_providers',
        sa.Column('capabilities', sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")),
    )
    op.create_foreign_key(
        'fk_email_providers_connected_account_id',
        'email_providers',
        'connected_accounts',
        ['connected_account_id'],
        ['id'],
        ondelete='SET NULL',
    )
    op.create_foreign_key(
        'fk_email_providers_oauth_user_id',
        'email_providers',
        'users',
        ['oauth_user_id'],
        ['id'],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('fk_email_providers_oauth_user_id', 'email_providers', type_='foreignkey')
    op.drop_constraint('fk_email_providers_connected_account_id', 'email_providers', type_='foreignkey')
    op.drop_column('email_providers', 'capabilities')
    op.drop_column('email_providers', 'oauth_scopes')
    op.drop_column('email_providers', 'oauth_expires_at')
    op.drop_column('email_providers', 'oauth_connected_at')
    op.drop_column('email_providers', 'oauth_user_id')
    op.drop_column('email_providers', 'oauth_status')
    op.drop_column('email_providers', 'connected_account_id')
    op.drop_column('email_providers', 'display_name')
