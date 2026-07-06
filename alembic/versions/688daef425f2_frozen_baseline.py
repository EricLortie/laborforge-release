"""frozen_baseline

Revision ID: 688daef425f2
Revises:
Create Date: 2025-11-01 02:36:18.648105

FROZEN BASELINE - Squashed from 67 migrations

This migration creates the complete schema from a pg_dump snapshot.
All previous incremental migrations have been squashed into this baseline.
Schema changes after this point are handled by subsequent migrations.

DO NOT MODIFY - regenerate using: python scripts/regenerate_frozen_baseline.py
"""
from pathlib import Path
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '688daef425f2'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create complete schema from frozen SQL snapshot."""
    connection = op.get_bind()

    # Check if this is a fresh database or an upgrade
    # If ecosystems table exists, we're upgrading and should skip
    result = connection.execute(sa.text(
        "SELECT EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'ecosystems')"
    ))
    if result.scalar():
        # Database already has tables - this is an upgrade from old migrations
        # Just stamp and continue
        return

    # Fresh database - execute frozen DDL
    frozen_sql_path = Path(__file__).parent.parent / 'frozen_schemas' / 'baseline_20251101.sql'

    if not frozen_sql_path.exists():
        raise RuntimeError(
            f"Frozen baseline SQL not found at {frozen_sql_path}. "
            "Run: python scripts/regenerate_frozen_baseline.py"
        )

    frozen_sql = frozen_sql_path.read_text(encoding='utf-8')

    # Split into individual statements and execute
    # pg_dump output uses semicolons as statement terminators
    statements = []
    current = []
    in_dollar_quote = False

    for line in frozen_sql.split('\n'):
        current.append(line)

        # Track dollar quoting for functions/triggers
        if '$$' in line:
            in_dollar_quote = not in_dollar_quote

        if not in_dollar_quote and line.rstrip().endswith(';'):
            stmt = '\n'.join(current).strip()
            if stmt and stmt != ';':
                statements.append(stmt)
            current = []

    # Execute each statement using savepoints to isolate failures
    for i, stmt in enumerate(statements):
        # Create a savepoint so that a failed statement doesn't abort the whole transaction
        savepoint = connection.begin_nested()
        try:
            connection.execute(sa.text(stmt))
            savepoint.commit()
        except Exception as e:
            # Rollback to the savepoint to recover the transaction
            savepoint.rollback()
            # Log but continue - some statements might fail on reruns (e.g., objects already exist)
            print(f"Warning (stmt {i+1}): {e}")


def downgrade() -> None:
    """Downgrade is not supported for baseline."""
    raise RuntimeError(
        "Cannot downgrade past baseline. "
        "To reset, drop and recreate the database."
    )
