"""Add cache-tier pricing columns to provider_models

Revision ID: c4ch3p1nf01x
Revises: s5r7q9m2p0x1
Create Date: 2026-05-22

!!! REGENERATE-BEFORE-MERGE !!!

This migration was authored in a worktree off the same `main` SHA as the
PR base. Per docs/architecture/MEMORY workflow notes, `down_revision`
goes stale when other migrations land on `main` between PR open and
merge. Before merging this PR:

    docker exec laborforge-dev-api-1 alembic revision \
        --autogenerate -m "add provider_model cache-tier pricing"

…then replace this file with the regenerated one (the column-add SQL
body will be identical; only the revision/down_revision link changes).
The columns are nullable additive so the autogen body is trivial.

Why
====

Many LLM providers bill cached input tokens at a separate (usually
heavily discounted) rate from cache-miss input:

  - DeepSeek V4-Pro:  cache-hit ~0.8% of input ($0.0145 vs $1.74/1M)
  - Anthropic:        cache-read ~10% of base, cache-write ~125%
  - OpenAI o-series:  cache-hit ~50% of base
  - Gemini:           varies by context length tier

The ``unified_cost_records`` table already tracks ``cache_read_tokens``
and ``cache_creation_tokens``, but ``provider_models`` had no slot for
the rates, so ``_compute_cost_from_pricing`` over-billed cache tokens at
the regular input rate (and marked the result as ``estimated`` instead
of ``known``). That's a 10-120x cost overstatement on prompt-caching-
heavy workloads, which is most agents (the unified prompt builder is
cache-first by design).

This migration is additive and safe to run concurrently — no data
backfill, no NOT NULL constraints, no index churn. Existing rows
continue to bill at the regular input rate (matches current behavior);
the cost calculator routes cache tokens to the new rates only when a
provider sync has populated them.
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers
revision = 'c4ch3p1nf01x'
down_revision = 's5r7q9m2p0x1'  # social_room_composite_indexes — REGENERATE if main moved
branch_labels = None
depends_on = None


def upgrade():
    """Add nullable cache-tier pricing columns."""
    op.add_column(
        'provider_models',
        sa.Column(
            'cache_read_input_price_per_1m_tokens',
            sa.DECIMAL(12, 6),
            nullable=True,
        ),
    )
    op.add_column(
        'provider_models',
        sa.Column(
            'cache_write_input_price_per_1m_tokens',
            sa.DECIMAL(12, 6),
            nullable=True,
        ),
    )


def downgrade():
    op.drop_column('provider_models', 'cache_write_input_price_per_1m_tokens')
    op.drop_column('provider_models', 'cache_read_input_price_per_1m_tokens')
