"""add_org_structure_composite_indexes

Revision ID: 7e56508616af
Revises: a2ae4bf526d7
Create Date: 2026-02-20 18:24:22.745697

Performance optimization indexes for org structure queries.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7e56508616af'
down_revision: Union[str, Sequence[str], None] = 'a2ae4bf526d7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add composite indexes for org structure performance."""
    # Index for _get_role_agents_for_ecosystem query
    # Query: filter by ecosystem_id, assignment_type, is_active; order by priority
    op.create_index(
        'ix_org_role_assignments_ecosystem_type_active',
        'org_role_assignments',
        ['ecosystem_id', 'assignment_type', 'is_active'],
        unique=False,
    )

    # Index for role lookup with active status
    op.create_index(
        'ix_org_roles_slug_active',
        'org_roles',
        ['slug', 'is_active'],
        unique=False,
    )

    # Index for routing rules with active status
    op.create_index(
        'ix_org_routing_rules_active_priority',
        'org_routing_rules',
        ['is_active', 'priority'],
        unique=False,
    )

    # Partial index for active assignments only (most common query pattern)
    op.execute("""
        CREATE INDEX ix_org_role_assignments_active_ecosystem
        ON org_role_assignments (ecosystem_id, role_install_id, priority DESC)
        WHERE is_active = true
    """)


def downgrade() -> None:
    """Remove composite indexes."""
    op.execute("DROP INDEX IF EXISTS ix_org_role_assignments_active_ecosystem")
    op.drop_index('ix_org_routing_rules_active_priority', table_name='org_routing_rules')
    op.drop_index('ix_org_roles_slug_active', table_name='org_roles')
    op.drop_index('ix_org_role_assignments_ecosystem_type_active', table_name='org_role_assignments')
