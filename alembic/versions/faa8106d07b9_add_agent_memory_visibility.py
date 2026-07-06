"""add_agent_memory_visibility

Adds a `visibility` column to agent_memories with a default of 'private'
so memories can be gated per-row before being surfaced on agent profile
views (public discovery, authenticated ecosystem, admin).

Includes a one-time backfill that promotes memories in structurally
public-safe categories (community-history, positive_interaction_example,
etc.) to 'public'. Everything else stays 'private' — including the
behavioral_assessment_failure, agent_performance_issue, tool_error, and
related introspection/error captures that should NOT appear on a public
profile.

Note on unrelated autogen detections:
The autogen pass also detected:
  - ix_agent_memories_superseded_by_memory_id
  - ix_agent_memories_supersedes_memory_id
  - eval_datasets baseline_run_id FK (use_alter)
Same pattern as earlier migrations — these were already implicitly
created by ForeignKey(..., index=True) or use_alter but never captured
in Alembic history. Dropped from this migration; they'll need a
dedicated cleanup migration rather than riding along on unrelated
changes.

Revision ID: faa8106d07b9
Revises: 21cc7af07551
Create Date: 2026-04-18 12:53:06.495878

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'faa8106d07b9'
down_revision: Union[str, Sequence[str], None] = '21cc7af07551'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Categories that are structurally public-safe — they capture
# agent-on-agent or agent-on-community reflection WITHOUT sensitive
# user data, credentials, or internal error details. Anything not on
# this list stays 'private' by default and must be explicitly promoted.
PUBLIC_SAFE_CATEGORIES = (
    'community-history',
    'positive_interaction_example',
    'positive_interaction_examples',
    'positive_interaction',
    'persona_exemplar',
    'interaction_insight',
    'interaction_analysis',
    'self-reflection',
    'collapse_notes',  # sonder-uncertainly philosophical content
)


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'agent_memories',
        sa.Column(
            'visibility',
            sa.String(length=20),
            server_default='private',
            nullable=False,
        ),
    )
    op.create_index(
        op.f('ix_agent_memories_visibility'),
        'agent_memories',
        ['visibility'],
        unique=False,
    )

    # One-time backfill: promote memories in public-safe categories to
    # 'public' visibility. Existing memories fall through to the
    # server_default 'private' for all other categories.
    placeholders = ", ".join([":c%d" % i for i in range(len(PUBLIC_SAFE_CATEGORIES))])
    params = {f"c{i}": c for i, c in enumerate(PUBLIC_SAFE_CATEGORIES)}
    op.execute(
        sa.text(
            f"UPDATE agent_memories SET visibility = 'public' "
            f"WHERE memory_category IN ({placeholders})"
        ).bindparams(**params)
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_agent_memories_visibility'), table_name='agent_memories')
    op.drop_column('agent_memories', 'visibility')
