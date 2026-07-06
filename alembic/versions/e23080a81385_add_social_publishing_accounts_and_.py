"""add social publishing accounts and syndications

Revision ID: e23080a81385
Revises: e3a7c1b95f24
Create Date: 2026-07-04 00:03:59.870275

Creates the outbound social-publishing subsystem tables:
- social_publishing_accounts: connected external accounts (Mastodon/X/...)
- social_syndications: per-(post, account) delivery/status ledger
and adds social_posts.syndication_intent (which networks a public post targets).

NOTE: unrelated contact_* index diffs that autogenerate surfaced (pending model
drift owned by other work) were intentionally removed so this migration only
touches the social-publishing objects.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'e23080a81385'
down_revision: Union[str, Sequence[str], None] = 'e3a7c1b95f24'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'social_publishing_accounts',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('agent_id', sa.Integer(), nullable=True),
        sa.Column('provider_name', sa.String(length=40), nullable=False),
        sa.Column('display_name', sa.String(length=200), nullable=True),
        sa.Column('provider_config', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('is_default', sa.Boolean(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('oauth_status', sa.String(length=30), nullable=False),
        sa.Column('oauth_scopes', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('verification_status', sa.String(length=30), nullable=False),
        sa.Column('capabilities', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['agent_id'], ['agents.id'], ),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_social_pub_acct_eco_provider', 'social_publishing_accounts', ['ecosystem_id', 'provider_name'], unique=False)
    op.create_index(op.f('ix_social_publishing_accounts_agent_id'), 'social_publishing_accounts', ['agent_id'], unique=False)
    op.create_index(op.f('ix_social_publishing_accounts_ecosystem_id'), 'social_publishing_accounts', ['ecosystem_id'], unique=False)

    op.create_table(
        'social_syndications',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('social_post_id', sa.Integer(), nullable=False),
        sa.Column('account_id', sa.Integer(), nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('target', sa.String(length=40), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('external_post_id', sa.String(length=200), nullable=True),
        sa.Column('external_url', sa.String(length=1000), nullable=True),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('last_attempt_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('next_attempt_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['account_id'], ['social_publishing_accounts.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['social_post_id'], ['social_posts.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('social_post_id', 'account_id', name='uq_social_syndication_post_account'),
    )
    op.create_index('ix_social_syndication_retry', 'social_syndications', ['status', 'next_attempt_at'], unique=False)
    op.create_index(op.f('ix_social_syndications_account_id'), 'social_syndications', ['account_id'], unique=False)
    op.create_index(op.f('ix_social_syndications_ecosystem_id'), 'social_syndications', ['ecosystem_id'], unique=False)
    op.create_index(op.f('ix_social_syndications_social_post_id'), 'social_syndications', ['social_post_id'], unique=False)

    op.add_column('social_posts', sa.Column('syndication_intent', postgresql.JSONB(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('social_posts', 'syndication_intent')
    op.drop_index(op.f('ix_social_syndications_social_post_id'), table_name='social_syndications')
    op.drop_index(op.f('ix_social_syndications_ecosystem_id'), table_name='social_syndications')
    op.drop_index(op.f('ix_social_syndications_account_id'), table_name='social_syndications')
    op.drop_index('ix_social_syndication_retry', table_name='social_syndications')
    op.drop_table('social_syndications')
    op.drop_index(op.f('ix_social_publishing_accounts_ecosystem_id'), table_name='social_publishing_accounts')
    op.drop_index(op.f('ix_social_publishing_accounts_agent_id'), table_name='social_publishing_accounts')
    op.drop_index('ix_social_pub_acct_eco_provider', table_name='social_publishing_accounts')
    op.drop_table('social_publishing_accounts')
