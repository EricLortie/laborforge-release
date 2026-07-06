"""add_eval_result_setup_errors_column

Adds the setup_errors JSON column to eval_results so the runner can
record diagnostic info from setup/teardown action execution without
conflating it with LLM invocation errors (stored in `error`).

Notes on autogen:
The autogen included several unrelated operations that this migration
intentionally drops:
  - ix_agent_memories_superseded_by_memory_id / supersedes_memory_id:
    These were added via ForeignKey(..., index=True) on the column
    without an accompanying alembic migration. They are created by
    create_all() paths but not here. The laborforge_app role that
    runs migrations in dev doesn't have CREATE privilege to add them
    retroactively on a populated table.
  - eval_datasets.baseline_run_id FK: already exists; autogen
    re-detected it as missing due to use_alter=True. Keeping it out
    of this migration to avoid duplicate-constraint errors.
  - ix_retrieval_metrics_is_hit: we removed the duplicate Index()
    declaration in 88f98668; the column still has index=True which
    produced one index already. Autogen re-detected it; keeping it
    out of this migration.

These can all be addressed in a dedicated cleanup migration later;
they are tangential to the eval_results column addition.

Revision ID: 7bd9d642ef00
Revises: 2ad3fb9e150b
Create Date: 2026-04-17 18:47:30.394058

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7bd9d642ef00'
down_revision: Union[str, Sequence[str], None] = '2ad3fb9e150b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'eval_results',
        sa.Column('setup_errors', sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('eval_results', 'setup_errors')
