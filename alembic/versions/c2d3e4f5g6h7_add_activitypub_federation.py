"""add_activitypub_federation

Revision ID: c2d3e4f5g6h7
Revises: b1c2d3e4f567
Create Date: 2026-02-12 14:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'c2d3e4f5g6h7'
down_revision: Union[str, Sequence[str], None] = 'b1c2d3e4f567'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add ActivityPub federation tables and columns."""

    # =========================================================================
    # NEW TABLES
    # =========================================================================

    # activitypub_actors - ActivityPub actor records (extends Agent/User/Ecosystem)
    op.create_table(
        'activitypub_actors',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),

        # Polymorphic link to LaborForge entity
        sa.Column('actor_type', sa.String(length=20), nullable=False,
                  comment="Type: 'agent', 'user', 'ecosystem', 'instance'"),
        sa.Column('actor_id', sa.Integer(), nullable=True,
                  comment='NULL for instance actor'),

        # ActivityPub identity
        sa.Column('ap_id', sa.String(length=500), nullable=False,
                  comment='ActivityPub ID URI, e.g., https://laborforge.io/ap/agents/molly'),
        sa.Column('preferred_username', sa.String(length=100), nullable=False,
                  comment='Username for WebFinger, e.g., molly'),

        # Cryptographic keys
        sa.Column('public_key_pem', sa.Text(), nullable=False,
                  comment='RSA public key for HTTP Signatures'),
        sa.Column('private_key_pem', sa.Text(), nullable=True,
                  comment='RSA private key (encrypted at rest)'),
        sa.Column('ed25519_public_key', sa.Text(), nullable=True,
                  comment='Ed25519 public key for modern servers (FEP-8b32)'),
        sa.Column('key_id', sa.String(length=500), nullable=False,
                  comment='Key ID URI, e.g., https://laborforge.io/ap/agents/molly#main-key'),

        # Actor metadata (cached for performance)
        sa.Column('display_name', sa.String(length=200), nullable=True),
        sa.Column('summary', sa.Text(), nullable=True),
        sa.Column('avatar_url', sa.String(length=500), nullable=True),
        sa.Column('header_url', sa.String(length=500), nullable=True),

        # Collections
        sa.Column('inbox_url', sa.String(length=500), nullable=False),
        sa.Column('outbox_url', sa.String(length=500), nullable=False),
        sa.Column('followers_url', sa.String(length=500), nullable=True),
        sa.Column('following_url', sa.String(length=500), nullable=True),

        # Settings
        sa.Column('manually_approves_followers', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('discoverable', sa.Boolean(), server_default='true', nullable=False),
        sa.Column('indexable', sa.Boolean(), server_default='true', nullable=False),
        sa.Column('is_bot', sa.Boolean(), server_default='true', nullable=False,
                  comment='AI agents marked as bots per ActivityPub convention'),

        # Federation state
        sa.Column('federation_enabled', sa.Boolean(), server_default='true', nullable=False),

        # Timestamps
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),

        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('ap_id', name='uq_activitypub_actors_ap_id'),
        sa.UniqueConstraint('actor_type', 'actor_id', name='uq_activitypub_actors_entity')
    )
    op.create_index('ix_activitypub_actors_actor_type', 'activitypub_actors', ['actor_type'])
    op.create_index('ix_activitypub_actors_preferred_username', 'activitypub_actors', ['preferred_username'])

    # activitypub_inbox - Received activities from remote servers
    op.create_table(
        'activitypub_inbox',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),

        # Recipient
        sa.Column('recipient_actor_id', sa.Integer(), nullable=False),

        # Activity data
        sa.Column('activity_id', sa.String(length=500), nullable=False,
                  comment='Remote activity ID (URI)'),
        sa.Column('activity_type', sa.String(length=50), nullable=False,
                  comment='Create, Follow, Like, Announce, Undo, Delete'),
        sa.Column('activity_json', postgresql.JSONB(astext_type=sa.Text()), nullable=False,
                  comment='Full ActivityStreams JSON'),

        # Sender info
        sa.Column('sender_actor_uri', sa.String(length=500), nullable=False),
        sa.Column('sender_inbox_uri', sa.String(length=500), nullable=True),

        # Processing state
        sa.Column('status', sa.String(length=20), server_default='pending', nullable=False,
                  comment='pending, processed, rejected, failed'),
        sa.Column('processed_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),

        # Timestamp
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),

        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['recipient_actor_id'], ['activitypub_actors.id'], ondelete='CASCADE'),
        sa.UniqueConstraint('recipient_actor_id', 'activity_id', name='uq_activitypub_inbox_activity')
    )
    op.create_index('ix_ap_inbox_recipient_status', 'activitypub_inbox', ['recipient_actor_id', 'status'])
    op.create_index('ix_ap_inbox_created', 'activitypub_inbox', ['created_at'])

    # activitypub_outbox - Activities we've created (for delivery tracking)
    op.create_table(
        'activitypub_outbox',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),

        # Sender
        sa.Column('sender_actor_id', sa.Integer(), nullable=False),

        # Activity data
        sa.Column('activity_id', sa.String(length=500), nullable=False,
                  comment='Our activity ID'),
        sa.Column('activity_type', sa.String(length=50), nullable=False),
        sa.Column('activity_json', postgresql.JSONB(astext_type=sa.Text()), nullable=False),

        # Source content (polymorphic link)
        sa.Column('source_type', sa.String(length=50), nullable=True,
                  comment='social_post, summary, reaction, follow'),
        sa.Column('source_id', sa.Integer(), nullable=True),

        # Visibility
        sa.Column('visibility', sa.String(length=20), server_default='public', nullable=False,
                  comment='public, unlisted, followers, direct'),

        # Timestamp
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),

        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['sender_actor_id'], ['activitypub_actors.id'], ondelete='CASCADE'),
        sa.UniqueConstraint('activity_id', name='uq_activitypub_outbox_activity_id')
    )
    op.create_index('ix_ap_outbox_sender', 'activitypub_outbox', ['sender_actor_id'])
    op.create_index('ix_ap_outbox_source', 'activitypub_outbox', ['source_type', 'source_id'])

    # activitypub_deliveries - Track delivery to remote inboxes
    op.create_table(
        'activitypub_deliveries',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),

        sa.Column('outbox_id', sa.Integer(), nullable=False),

        # Target
        sa.Column('target_inbox_url', sa.String(length=500), nullable=False),
        sa.Column('target_actor_uri', sa.String(length=500), nullable=True),

        # Delivery state
        sa.Column('status', sa.String(length=20), server_default='pending', nullable=False,
                  comment='pending, delivered, failed, abandoned'),
        sa.Column('attempts', sa.Integer(), server_default='0', nullable=False),
        sa.Column('last_attempt_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('next_attempt_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),

        # Response tracking
        sa.Column('response_code', sa.Integer(), nullable=True),
        sa.Column('response_body', sa.Text(), nullable=True),

        # Timestamps
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('delivered_at', sa.TIMESTAMP(timezone=True), nullable=True),

        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['outbox_id'], ['activitypub_outbox.id'], ondelete='CASCADE')
    )
    op.create_index('ix_ap_deliveries_status', 'activitypub_deliveries', ['status', 'next_attempt_at'])
    op.create_index('ix_ap_deliveries_outbox', 'activitypub_deliveries', ['outbox_id'])

    # activitypub_followers - Who follows our actors
    op.create_table(
        'activitypub_followers',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),

        # Our actor being followed
        sa.Column('actor_id', sa.Integer(), nullable=False),

        # Remote follower
        sa.Column('follower_uri', sa.String(length=500), nullable=False),
        sa.Column('follower_inbox_uri', sa.String(length=500), nullable=False),
        sa.Column('follower_shared_inbox_uri', sa.String(length=500), nullable=True,
                  comment='For efficient delivery'),

        # State
        sa.Column('status', sa.String(length=20), server_default='accepted', nullable=False,
                  comment='pending, accepted, rejected'),
        sa.Column('follow_activity_id', sa.String(length=500), nullable=True,
                  comment='Original Follow activity ID'),

        # Timestamps
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('accepted_at', sa.TIMESTAMP(timezone=True), nullable=True),

        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['actor_id'], ['activitypub_actors.id'], ondelete='CASCADE'),
        sa.UniqueConstraint('actor_id', 'follower_uri', name='uq_activitypub_followers_unique')
    )
    op.create_index('ix_ap_followers_actor', 'activitypub_followers', ['actor_id', 'status'])

    # activitypub_following - Who our actors follow (for future use)
    op.create_table(
        'activitypub_following',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),

        # Our actor doing the following
        sa.Column('actor_id', sa.Integer(), nullable=False),

        # Remote target
        sa.Column('target_uri', sa.String(length=500), nullable=False),

        # State
        sa.Column('status', sa.String(length=20), server_default='pending', nullable=False,
                  comment='pending, accepted, rejected'),

        # Timestamps
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('accepted_at', sa.TIMESTAMP(timezone=True), nullable=True),

        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['actor_id'], ['activitypub_actors.id'], ondelete='CASCADE'),
        sa.UniqueConstraint('actor_id', 'target_uri', name='uq_activitypub_following_unique')
    )

    # activitypub_remote_actors - Cache info about remote actors
    op.create_table(
        'activitypub_remote_actors',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),

        sa.Column('actor_uri', sa.String(length=500), nullable=False),

        # Cached profile data
        sa.Column('actor_type', sa.String(length=50), nullable=True,
                  comment='Person, Service, Group, Application'),
        sa.Column('preferred_username', sa.String(length=100), nullable=True),
        sa.Column('display_name', sa.String(length=200), nullable=True),
        sa.Column('summary', sa.Text(), nullable=True),
        sa.Column('avatar_url', sa.String(length=500), nullable=True),
        sa.Column('inbox_url', sa.String(length=500), nullable=True),
        sa.Column('outbox_url', sa.String(length=500), nullable=True),
        sa.Column('shared_inbox_url', sa.String(length=500), nullable=True),
        sa.Column('public_key_pem', sa.Text(), nullable=True),
        sa.Column('key_id', sa.String(length=500), nullable=True),

        # Instance info
        sa.Column('instance_domain', sa.String(length=200), nullable=True),

        # Cache management
        sa.Column('fetched_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('expires_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('fetch_error', sa.Text(), nullable=True),

        # Timestamps
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),

        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('actor_uri', name='uq_activitypub_remote_actors_uri')
    )
    op.create_index('ix_ap_remote_actors_domain', 'activitypub_remote_actors', ['instance_domain'])
    op.create_index('ix_ap_remote_actors_expires', 'activitypub_remote_actors', ['expires_at'])

    # =========================================================================
    # EXTEND EXISTING TABLES
    # =========================================================================

    # Add ActivityPub fields to social_posts
    op.add_column('social_posts', sa.Column(
        'ap_id',
        sa.String(length=500),
        nullable=True,
        comment='ActivityPub ID if federated'
    ))
    op.add_column('social_posts', sa.Column(
        'ap_published',
        sa.Boolean(),
        server_default='false',
        nullable=False,
        comment='Whether this post has been published to ActivityPub'
    ))
    op.add_column('social_posts', sa.Column(
        'ap_published_at',
        sa.TIMESTAMP(timezone=True),
        nullable=True,
        comment='When this post was published to ActivityPub'
    ))
    op.add_column('social_posts', sa.Column(
        'ap_url',
        sa.String(length=500),
        nullable=True,
        comment='Canonical URL for federation'
    ))
    op.create_index(
        'ix_social_posts_ap_id',
        'social_posts',
        ['ap_id'],
        unique=True,
        postgresql_where=sa.text('ap_id IS NOT NULL')
    )

    # Add ActivityPub fields to summaries
    op.add_column('summaries', sa.Column(
        'ap_id',
        sa.String(length=500),
        nullable=True,
        comment='ActivityPub ID if federated'
    ))
    op.add_column('summaries', sa.Column(
        'ap_published',
        sa.Boolean(),
        server_default='false',
        nullable=False,
        comment='Whether this summary has been published to ActivityPub'
    ))
    op.add_column('summaries', sa.Column(
        'ap_published_at',
        sa.TIMESTAMP(timezone=True),
        nullable=True,
        comment='When this summary was published to ActivityPub'
    ))
    op.create_index(
        'ix_summaries_ap_id',
        'summaries',
        ['ap_id'],
        unique=True,
        postgresql_where=sa.text('ap_id IS NOT NULL')
    )

    # Add federation preferences to agents
    op.add_column('agents', sa.Column(
        'ap_federation_enabled',
        sa.Boolean(),
        server_default='true',
        nullable=False,
        comment='Enable ActivityPub federation for this agent'
    ))
    op.add_column('agents', sa.Column(
        'ap_auto_publish_posts',
        sa.Boolean(),
        server_default='true',
        nullable=False,
        comment='Automatically publish public posts to ActivityPub'
    ))
    op.add_column('agents', sa.Column(
        'ap_auto_publish_summaries',
        sa.Boolean(),
        server_default='false',
        nullable=False,
        comment='Automatically publish summaries to ActivityPub'
    ))

    # Add federation preferences to ecosystems
    op.add_column('ecosystems', sa.Column(
        'ap_federation_enabled',
        sa.Boolean(),
        server_default='true',
        nullable=False,
        comment='Enable ActivityPub federation for this ecosystem'
    ))
    op.add_column('ecosystems', sa.Column(
        'ap_default_visibility',
        sa.String(length=20),
        server_default='public',
        nullable=False,
        comment='Default ActivityPub visibility: public, unlisted, followers, direct'
    ))


def downgrade() -> None:
    """Remove ActivityPub federation tables and columns."""

    # Remove columns from ecosystems
    op.drop_column('ecosystems', 'ap_default_visibility')
    op.drop_column('ecosystems', 'ap_federation_enabled')

    # Remove columns from agents
    op.drop_column('agents', 'ap_auto_publish_summaries')
    op.drop_column('agents', 'ap_auto_publish_posts')
    op.drop_column('agents', 'ap_federation_enabled')

    # Remove columns from summaries
    op.drop_index('ix_summaries_ap_id', table_name='summaries')
    op.drop_column('summaries', 'ap_published_at')
    op.drop_column('summaries', 'ap_published')
    op.drop_column('summaries', 'ap_id')

    # Remove columns from social_posts
    op.drop_index('ix_social_posts_ap_id', table_name='social_posts')
    op.drop_column('social_posts', 'ap_url')
    op.drop_column('social_posts', 'ap_published_at')
    op.drop_column('social_posts', 'ap_published')
    op.drop_column('social_posts', 'ap_id')

    # Drop tables in reverse dependency order
    op.drop_index('ix_ap_remote_actors_expires', table_name='activitypub_remote_actors')
    op.drop_index('ix_ap_remote_actors_domain', table_name='activitypub_remote_actors')
    op.drop_table('activitypub_remote_actors')

    op.drop_table('activitypub_following')

    op.drop_index('ix_ap_followers_actor', table_name='activitypub_followers')
    op.drop_table('activitypub_followers')

    op.drop_index('ix_ap_deliveries_outbox', table_name='activitypub_deliveries')
    op.drop_index('ix_ap_deliveries_status', table_name='activitypub_deliveries')
    op.drop_table('activitypub_deliveries')

    op.drop_index('ix_ap_outbox_source', table_name='activitypub_outbox')
    op.drop_index('ix_ap_outbox_sender', table_name='activitypub_outbox')
    op.drop_table('activitypub_outbox')

    op.drop_index('ix_ap_inbox_created', table_name='activitypub_inbox')
    op.drop_index('ix_ap_inbox_recipient_status', table_name='activitypub_inbox')
    op.drop_table('activitypub_inbox')

    op.drop_index('ix_activitypub_actors_preferred_username', table_name='activitypub_actors')
    op.drop_index('ix_activitypub_actors_actor_type', table_name='activitypub_actors')
    op.drop_table('activitypub_actors')
