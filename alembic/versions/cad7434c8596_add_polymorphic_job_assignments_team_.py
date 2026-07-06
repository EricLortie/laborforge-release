"""add polymorphic job assignments team and role

Revision ID: cad7434c8596
Revises: 73ef37092676
Create Date: 2026-03-15 22:39:23.361219

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'cad7434c8596'
down_revision: Union[str, Sequence[str], None] = '73ef37092676'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Add new polymorphic columns
    op.add_column('agent_job_assignments', sa.Column('team_id', sa.Integer(), nullable=True))
    op.add_column('agent_job_assignments', sa.Column('org_role_id', sa.Integer(), nullable=True))
    op.add_column('agent_job_assignments', sa.Column('is_active', sa.Boolean(), server_default='true', nullable=False))

    # Make agent_id nullable (existing rows already have values, new rows can have team_id or org_role_id instead)
    op.alter_column('agent_job_assignments', 'agent_id',
               existing_type=sa.INTEGER(),
               nullable=True)

    # Drop the old unique constraint before creating the new one
    op.drop_constraint('uq_agent_job_install', 'agent_job_assignments', type_='unique')

    # Create indexes for new columns
    op.create_index(op.f('ix_agent_job_assignments_org_role_id'), 'agent_job_assignments', ['org_role_id'], unique=False)
    op.create_index('ix_agent_job_assignments_team_id', 'agent_job_assignments', ['team_id'], unique=False)

    # Create unique constraints for each assignee type (partial uniqueness)
    op.create_unique_constraint('uq_job_assignment_agent', 'agent_job_assignments', ['agent_id', 'job_install_id'])
    op.create_unique_constraint('uq_job_assignment_role', 'agent_job_assignments', ['org_role_id', 'job_install_id'])
    op.create_unique_constraint('uq_job_assignment_team', 'agent_job_assignments', ['team_id', 'job_install_id'])

    # Add check constraint: exactly one assignee must be set
    op.create_check_constraint(
        'ck_job_assignment_single_assignee',
        'agent_job_assignments',
        "(CASE WHEN agent_id IS NOT NULL THEN 1 ELSE 0 END + "
        "CASE WHEN team_id IS NOT NULL THEN 1 ELSE 0 END + "
        "CASE WHEN org_role_id IS NOT NULL THEN 1 ELSE 0 END) = 1"
    )

    # Update foreign keys with CASCADE delete
    op.drop_constraint('agent_job_assignments_agent_id_fkey', 'agent_job_assignments', type_='foreignkey')
    op.drop_constraint('agent_job_assignments_job_install_id_fkey', 'agent_job_assignments', type_='foreignkey')
    op.create_foreign_key('agent_job_assignments_agent_id_fkey', 'agent_job_assignments', 'agents', ['agent_id'], ['id'], ondelete='CASCADE')
    op.create_foreign_key('agent_job_assignments_team_id_fkey', 'agent_job_assignments', 'teams', ['team_id'], ['id'], ondelete='CASCADE')
    op.create_foreign_key('agent_job_assignments_job_install_id_fkey', 'agent_job_assignments', 'job_installs', ['job_install_id'], ['id'], ondelete='CASCADE')
    op.create_foreign_key('agent_job_assignments_org_role_id_fkey', 'agent_job_assignments', 'org_roles', ['org_role_id'], ['id'], ondelete='CASCADE')

    # Create indexes for related tables if not exists
    op.create_index(op.f('ix_org_role_installs_team_id'), 'org_role_installs', ['team_id'], unique=False)
    op.create_index(op.f('ix_team_memberships_team_id'), 'team_memberships', ['team_id'], unique=False)
    op.create_index(op.f('ix_teams_ecosystem_id'), 'teams', ['ecosystem_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    # Drop indexes for related tables
    op.drop_index(op.f('ix_teams_ecosystem_id'), table_name='teams')
    op.drop_index(op.f('ix_team_memberships_team_id'), table_name='team_memberships')
    op.drop_index(op.f('ix_org_role_installs_team_id'), table_name='org_role_installs')

    # Remove foreign keys
    op.drop_constraint('agent_job_assignments_org_role_id_fkey', 'agent_job_assignments', type_='foreignkey')
    op.drop_constraint('agent_job_assignments_team_id_fkey', 'agent_job_assignments', type_='foreignkey')
    op.drop_constraint('agent_job_assignments_job_install_id_fkey', 'agent_job_assignments', type_='foreignkey')
    op.drop_constraint('agent_job_assignments_agent_id_fkey', 'agent_job_assignments', type_='foreignkey')

    # Restore original foreign keys
    op.create_foreign_key('agent_job_assignments_agent_id_fkey', 'agent_job_assignments', 'agents', ['agent_id'], ['id'])
    op.create_foreign_key('agent_job_assignments_job_install_id_fkey', 'agent_job_assignments', 'job_installs', ['job_install_id'], ['id'])

    # Drop check constraint
    op.drop_constraint('ck_job_assignment_single_assignee', 'agent_job_assignments', type_='check')

    # Drop unique constraints
    op.drop_constraint('uq_job_assignment_team', 'agent_job_assignments', type_='unique')
    op.drop_constraint('uq_job_assignment_role', 'agent_job_assignments', type_='unique')
    op.drop_constraint('uq_job_assignment_agent', 'agent_job_assignments', type_='unique')

    # Restore original unique constraint
    op.create_unique_constraint('uq_agent_job_install', 'agent_job_assignments', ['agent_id', 'job_install_id'])

    # Drop indexes
    op.drop_index('ix_agent_job_assignments_team_id', table_name='agent_job_assignments')
    op.drop_index(op.f('ix_agent_job_assignments_org_role_id'), table_name='agent_job_assignments')

    # Delete any team or role assignments before making agent_id required
    op.execute("DELETE FROM agent_job_assignments WHERE agent_id IS NULL")

    # Make agent_id required again
    op.alter_column('agent_job_assignments', 'agent_id',
               existing_type=sa.INTEGER(),
               nullable=False)

    # Drop new columns
    op.drop_column('agent_job_assignments', 'is_active')
    op.drop_column('agent_job_assignments', 'org_role_id')
    op.drop_column('agent_job_assignments', 'team_id')
