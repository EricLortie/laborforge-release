"""Add user support to org role assignments

Revision ID: h1i2j3k4l5m6
Revises:
Create Date: 2024-03-16

Extends OrgRoleAssignment to support both agent and human user assignments.
This enables ecosystems representing real organizations to assign human team
members to organizational roles alongside AI agents.

Changes:
- Make agent_id nullable
- Add user_id column (nullable, FK to users)
- Add check constraint: exactly one of agent_id or user_id must be set
- Add unique constraint for user+role_install combinations
- Add index for user_id lookups
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'h1i2j3k4l5m6'
down_revision = '4c6d18f037d1'  # add_ecosystem_default_jobs_columns
branch_labels = None
depends_on = None


def upgrade():
    # 1. Make agent_id nullable (existing data all has agent_id, so safe)
    op.alter_column(
        'org_role_assignments',
        'agent_id',
        existing_type=sa.Integer(),
        nullable=True
    )

    # 2. Add user_id column
    op.add_column(
        'org_role_assignments',
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=True)
    )

    # 3. Add index for user_id lookups
    op.create_index(
        'ix_org_role_assignments_user_id',
        'org_role_assignments',
        ['user_id']
    )

    # 4. Add unique constraint for user assignments (user can only have one assignment per role install)
    op.create_unique_constraint(
        'uq_org_role_assignment_user',
        'org_role_assignments',
        ['user_id', 'role_install_id']
    )

    # 5. Add check constraint: exactly one of agent_id or user_id must be set
    op.create_check_constraint(
        'ck_org_role_assignment_entity',
        'org_role_assignments',
        "(agent_id IS NOT NULL AND user_id IS NULL) OR (agent_id IS NULL AND user_id IS NOT NULL)"
    )


def downgrade():
    # Remove check constraint
    op.drop_constraint('ck_org_role_assignment_entity', 'org_role_assignments', type_='check')

    # Remove unique constraint for users
    op.drop_constraint('uq_org_role_assignment_user', 'org_role_assignments', type_='unique')

    # Remove user_id index
    op.drop_index('ix_org_role_assignments_user_id', 'org_role_assignments')

    # Remove user_id column
    op.drop_column('org_role_assignments', 'user_id')

    # Make agent_id non-nullable again
    op.alter_column(
        'org_role_assignments',
        'agent_id',
        existing_type=sa.Integer(),
        nullable=False
    )
