"""rename_system_to_platform_integrity_reports

Revision ID: a3424f586563
Revises: 20a810b78331
Create Date: 2026-02-07 23:37:34.273330

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a3424f586563'
down_revision: Union[str, Sequence[str], None] = '20a810b78331'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Rename system_integrity_reports to platform_integrity_reports."""
    # Rename the table
    op.rename_table('system_integrity_reports', 'platform_integrity_reports')

    # Rename indexes to match new table name
    op.execute('ALTER INDEX IF EXISTS idx_integrity_scope_ecosystem_created RENAME TO idx_platform_integrity_scope_ecosystem_created')
    op.execute('ALTER INDEX IF EXISTS idx_integrity_status_created RENAME TO idx_platform_integrity_status_created')


def downgrade() -> None:
    """Revert platform_integrity_reports back to system_integrity_reports."""
    # Rename indexes back
    op.execute('ALTER INDEX IF EXISTS idx_platform_integrity_scope_ecosystem_created RENAME TO idx_integrity_scope_ecosystem_created')
    op.execute('ALTER INDEX IF EXISTS idx_platform_integrity_status_created RENAME TO idx_integrity_status_created')

    # Rename the table back
    op.rename_table('platform_integrity_reports', 'system_integrity_reports')
