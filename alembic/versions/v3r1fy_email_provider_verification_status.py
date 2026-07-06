"""Add verification_status / verification_error / verification_last_checked_at to email_providers

Revision ID: v3r1fy3m41l
Revises: appr0v4lg4te
Create Date: 2026-05-24

!!! REGENERATE-BEFORE-MERGE !!!

Authored in a worktree off the current head. Per
``feedback_alembic_in_worktrees.md``, ``down_revision`` will go stale
if other migrations land on main between PR open and merge. Before
merging:

    docker exec laborforge-dev-api-1 alembic revision \
        --autogenerate -m "add email_provider verification_status columns"

…and replace this file. ADD COLUMN body is identical; only the
revision link changes.

Why
====

The seeder (modules/seed_agent_bindings.py) creates EmailProvider
rows for IMAP / SMTP / app-password setups (Gmail, Outlook, custom
mail servers). Those providers don't go through an OAuth flow, so
the existing ``oauth_status`` field doesn't carry the right signal
— it sits at ``"not_required"`` and there's no other state to drive
the "operator needs to verify this connection works" notification.

This migration adds the parallel verification-status field:

  - ``verification_status``: 'unverified' / 'verified' / 'failed'
  - ``verification_error``: free-text error from the last test
  - ``verification_last_checked_at``: when we last tried

The seeder sets ``verification_status="unverified"`` on fresh rows;
``ProviderVerificationService`` (next commit) runs the IMAP LOGIN /
SMTP test, transitions to ``"verified"`` on success or ``"failed"``
on error, and triggers notification cleanup or upgrade accordingly.

Schema change is purely additive — three nullable-or-defaulted
columns. No data backfill, no NOT NULL on existing rows that aren't
backfillable. Safe to run concurrently in prod.
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers
revision = 'v3r1fy3m41l'
down_revision = 'appr0v4lg4te'  # REGENERATE if main moved
branch_labels = None
depends_on = None


def upgrade():
    """Add the three verification-tracking columns to email_providers."""
    op.add_column(
        'email_providers',
        sa.Column(
            'verification_status',
            sa.String(length=30),
            nullable=False,
            server_default='unverified',
        ),
    )
    op.add_column(
        'email_providers',
        sa.Column(
            'verification_error',
            sa.Text(),
            nullable=True,
        ),
    )
    op.add_column(
        'email_providers',
        sa.Column(
            'verification_last_checked_at',
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )
    # Index for the hot query: "find all providers in this ecosystem
    # that still need verification" (powers the admin dashboard /
    # notification refresh sweep).
    op.create_index(
        'ix_email_providers_verification_status',
        'email_providers',
        ['ecosystem_id', 'verification_status'],
    )


def downgrade():
    op.drop_index('ix_email_providers_verification_status', table_name='email_providers')
    op.drop_column('email_providers', 'verification_last_checked_at')
    op.drop_column('email_providers', 'verification_error')
    op.drop_column('email_providers', 'verification_status')
