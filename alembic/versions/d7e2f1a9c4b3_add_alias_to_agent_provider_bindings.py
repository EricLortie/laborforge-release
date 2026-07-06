"""add alias to agent provider bindings

PR 9 of the integration-providers initiative: human-readable alias
column on every agent_*_binding table so the capability dispatch
service can route by name (agent asks "send via my work email" ->
binding with alias='work').

NULL means "unnamed binding" — preserves pre-PR-9 behavior for every
existing row. The dispatch service only requires an exact alias match
when the caller explicitly passes one.

Indexes are added on the alias column for each binding type — the
dispatch service filters bindings by (agent_id, alias) so an index on
alias helps the planner pick a good plan when an agent has many
bindings.

Revision ID: d7e2f1a9c4b3
Revises: c4a1b8e7d3f0
Create Date: 2026-06-03 11:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd7e2f1a9c4b3'
down_revision: Union[str, Sequence[str], None] = 'c4a1b8e7d3f0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_BINDING_TABLES = (
    'agent_calendar_bindings',
    'agent_communication_bindings',
    'agent_email_bindings',
    'agent_project_bindings',
)


def upgrade() -> None:
    """Upgrade schema."""
    for table in _BINDING_TABLES:
        op.add_column(
            table,
            sa.Column('alias', sa.String(length=64), nullable=True),
        )
        op.create_index(
            f'ix_{table}_alias',
            table,
            ['alias'],
        )


def downgrade() -> None:
    """Downgrade schema."""
    for table in reversed(_BINDING_TABLES):
        op.drop_index(f'ix_{table}_alias', table_name=table)
        op.drop_column(table, 'alias')
