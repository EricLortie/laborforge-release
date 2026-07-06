"""rename job assignability system_agents_only -> platform_agents_only

Completes the "system -> platform" terminology migration for the
JobAssignability enum. The values are stored as plain strings in the
`assignability` column of both `job_templates` and `operating_modes`, so this
is a data-only migration (no schema change).

  system_agents_only -> platform_agents_only
  non_system_only    -> non_platform_only

Code still accepts the old values (Literal kept permissive, normalization map
aliases them) so un-migrated rows degrade gracefully; this migration brings
stored data onto the canonical names.

Revision ID: a1d3f5b7c920
Revises: 9e4c7a1b2f80
Create Date: 2026-06-27 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'a1d3f5b7c920'
down_revision: Union[str, Sequence[str], None] = '9e4c7a1b2f80'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_RENAMES = (
    ("system_agents_only", "platform_agents_only"),
    ("non_system_only", "non_platform_only"),
)
_TABLES = ("job_templates", "operating_modes")


def _remap(pairs) -> None:
    for table in _TABLES:
        for old, new in pairs:
            op.execute(
                f"UPDATE {table} SET assignability = '{new}' "
                f"WHERE assignability = '{old}'"
            )


def upgrade() -> None:
    _remap(_RENAMES)


def downgrade() -> None:
    _remap([(new, old) for old, new in _RENAMES])
