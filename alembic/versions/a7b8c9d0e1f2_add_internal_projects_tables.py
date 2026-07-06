"""add_internal_projects_tables

Revision ID: a7b8c9d0e1f2
Revises: 9e35dcda8a55
Create Date: 2026-02-10 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'a7b8c9d0e1f2'
down_revision: Union[str, Sequence[str], None] = '9e35dcda8a55'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create internal project management tables."""

    # 1. Internal Projects
    op.create_table('internal_projects',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('key', sa.String(length=10), nullable=False),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('icon', sa.String(length=50), nullable=True),
        sa.Column('color', sa.String(length=7), nullable=True),
        sa.Column('visibility', sa.String(length=20), nullable=False, server_default='ecosystem'),
        sa.Column('is_archived', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('issue_counter', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.Column('default_status', sa.String(length=20), nullable=False, server_default='backlog'),
        sa.Column('default_priority', sa.String(length=20), nullable=False, server_default='medium'),
        sa.Column('sync_status', sa.String(length=20), nullable=False, server_default='local_only'),
        sa.Column('external_id', sa.String(length=255), nullable=True),
        sa.Column('external_provider', sa.String(length=50), nullable=True),
        sa.Column('last_synced_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('conflict_resolution', sa.String(length=20), nullable=False, server_default='local_wins'),
        sa.Column('settings', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('created_by_user_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['created_by_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('ecosystem_id', 'key', name='uq_internal_project_key_per_ecosystem')
    )
    op.create_index('ix_internal_project_visibility', 'internal_projects', ['visibility'], unique=False)
    op.create_index('ix_internal_project_ecosystem_active', 'internal_projects', ['ecosystem_id', 'is_archived'], unique=False)
    op.create_index(op.f('ix_internal_projects_ecosystem_id'), 'internal_projects', ['ecosystem_id'], unique=False)

    # 2. Internal Issue Labels (must be created before issues due to FK)
    op.create_table('internal_issue_labels',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=50), nullable=False),
        sa.Column('description', sa.String(length=255), nullable=True),
        sa.Column('color', sa.String(length=7), nullable=True),
        sa.Column('sync_status', sa.String(length=20), nullable=False, server_default='local_only'),
        sa.Column('external_id', sa.String(length=255), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['internal_projects.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('project_id', 'name', name='uq_internal_label_name_per_project')
    )
    op.create_index(op.f('ix_internal_issue_labels_project_id'), 'internal_issue_labels', ['project_id'], unique=False)

    # 3. Internal Issues
    op.create_table('internal_issues',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('identifier', sa.String(length=50), nullable=False),
        sa.Column('title', sa.String(length=500), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('status', sa.String(length=20), nullable=False, server_default='backlog'),
        sa.Column('priority', sa.String(length=20), nullable=False, server_default='medium'),
        sa.Column('issue_type', sa.String(length=20), nullable=False, server_default='task'),
        sa.Column('parent_id', sa.Integer(), nullable=True),
        sa.Column('estimate', sa.Float(), nullable=True),
        sa.Column('due_date', sa.Date(), nullable=True),
        sa.Column('started_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('closed_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('attachments_metadata', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'),
        sa.Column('custom_fields', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('sort_order', sa.Float(), nullable=False, server_default=sa.text('0.0')),
        sa.Column('reporter_user_id', sa.Integer(), nullable=True),
        sa.Column('reporter_agent_id', sa.Integer(), nullable=True),
        sa.Column('sync_status', sa.String(length=20), nullable=False, server_default='local_only'),
        sa.Column('external_id', sa.String(length=255), nullable=True),
        sa.Column('external_provider', sa.String(length=50), nullable=True),
        sa.Column('last_synced_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('conflict_resolution', sa.String(length=20), nullable=False, server_default='local_wins'),
        sa.Column('external_url', sa.String(length=500), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['internal_projects.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['parent_id'], ['internal_issues.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['reporter_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['reporter_agent_id'], ['agents.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_internal_issue_project_status', 'internal_issues', ['project_id', 'status'], unique=False)
    op.create_index('ix_internal_issue_identifier', 'internal_issues', ['identifier'], unique=False)
    op.create_index('ix_internal_issue_due_date', 'internal_issues', ['due_date'], unique=False)
    op.create_index('ix_internal_issue_assignee', 'internal_issues', ['reporter_user_id'], unique=False)
    op.create_index(op.f('ix_internal_issues_project_id'), 'internal_issues', ['project_id'], unique=False)
    op.create_index(op.f('ix_internal_issues_parent_id'), 'internal_issues', ['parent_id'], unique=False)

    # 4. Internal Issue Comments
    op.create_table('internal_issue_comments',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('issue_id', sa.Integer(), nullable=False),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('body_html', sa.Text(), nullable=True),
        sa.Column('author_user_id', sa.Integer(), nullable=True),
        sa.Column('author_agent_id', sa.Integer(), nullable=True),
        sa.Column('edited_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('sync_status', sa.String(length=20), nullable=False, server_default='local_only'),
        sa.Column('external_id', sa.String(length=255), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['issue_id'], ['internal_issues.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['author_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['author_agent_id'], ['agents.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_internal_comment_issue', 'internal_issue_comments', ['issue_id'], unique=False)
    op.create_index('ix_internal_comment_created', 'internal_issue_comments', ['created_at'], unique=False)

    # 5. Internal Issue Label Assignments (many-to-many)
    op.create_table('internal_issue_label_assignments',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('issue_id', sa.Integer(), nullable=False),
        sa.Column('label_id', sa.Integer(), nullable=False),
        sa.Column('assigned_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('assigned_by_user_id', sa.Integer(), nullable=True),
        sa.Column('assigned_by_agent_id', sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(['issue_id'], ['internal_issues.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['label_id'], ['internal_issue_labels.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['assigned_by_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['assigned_by_agent_id'], ['agents.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('issue_id', 'label_id', name='uq_internal_issue_label')
    )
    op.create_index(op.f('ix_internal_issue_label_assignments_issue_id'), 'internal_issue_label_assignments', ['issue_id'], unique=False)
    op.create_index(op.f('ix_internal_issue_label_assignments_label_id'), 'internal_issue_label_assignments', ['label_id'], unique=False)

    # 6. Internal Issue Assignees
    op.create_table('internal_issue_assignees',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('issue_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=True),
        sa.Column('agent_id', sa.Integer(), nullable=True),
        sa.Column('assigned_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('assigned_by_user_id', sa.Integer(), nullable=True),
        sa.Column('assigned_by_agent_id', sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(['issue_id'], ['internal_issues.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['agent_id'], ['agents.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['assigned_by_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['assigned_by_agent_id'], ['agents.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_internal_assignee_issue', 'internal_issue_assignees', ['issue_id'], unique=False)
    op.create_index(op.f('ix_internal_issue_assignees_user_id'), 'internal_issue_assignees', ['user_id'], unique=False)
    op.create_index(op.f('ix_internal_issue_assignees_agent_id'), 'internal_issue_assignees', ['agent_id'], unique=False)

    # 7. Internal Issue Watchers
    op.create_table('internal_issue_watchers',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('issue_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=True),
        sa.Column('agent_id', sa.Integer(), nullable=True),
        sa.Column('watched_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['issue_id'], ['internal_issues.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['agent_id'], ['agents.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_internal_watcher_issue', 'internal_issue_watchers', ['issue_id'], unique=False)
    op.create_index(op.f('ix_internal_issue_watchers_user_id'), 'internal_issue_watchers', ['user_id'], unique=False)
    op.create_index(op.f('ix_internal_issue_watchers_agent_id'), 'internal_issue_watchers', ['agent_id'], unique=False)

    # 8. Internal Issue Links
    op.create_table('internal_issue_links',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('source_issue_id', sa.Integer(), nullable=False),
        sa.Column('target_issue_id', sa.Integer(), nullable=False),
        sa.Column('link_type', sa.String(length=30), nullable=False),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('created_by_user_id', sa.Integer(), nullable=True),
        sa.Column('created_by_agent_id', sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(['source_issue_id'], ['internal_issues.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['target_issue_id'], ['internal_issues.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['created_by_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['created_by_agent_id'], ['agents.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('source_issue_id', 'target_issue_id', 'link_type', name='uq_internal_issue_link')
    )
    op.create_index('ix_internal_link_source', 'internal_issue_links', ['source_issue_id'], unique=False)
    op.create_index('ix_internal_link_target', 'internal_issue_links', ['target_issue_id'], unique=False)

    # 9. Internal Issue Activities (audit trail)
    op.create_table('internal_issue_activities',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('issue_id', sa.Integer(), nullable=False),
        sa.Column('activity_type', sa.String(length=50), nullable=False),
        sa.Column('field_name', sa.String(length=100), nullable=True),
        sa.Column('old_value', sa.Text(), nullable=True),
        sa.Column('new_value', sa.Text(), nullable=True),
        sa.Column('actor_user_id', sa.Integer(), nullable=True),
        sa.Column('actor_agent_id', sa.Integer(), nullable=True),
        sa.Column('metadata', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['issue_id'], ['internal_issues.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['actor_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['actor_agent_id'], ['agents.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_internal_activity_issue', 'internal_issue_activities', ['issue_id'], unique=False)
    op.create_index('ix_internal_activity_created', 'internal_issue_activities', ['created_at'], unique=False)


def downgrade() -> None:
    """Drop internal project management tables."""
    # Drop in reverse order of creation to handle FKs

    op.drop_index('ix_internal_activity_created', table_name='internal_issue_activities')
    op.drop_index('ix_internal_activity_issue', table_name='internal_issue_activities')
    op.drop_table('internal_issue_activities')

    op.drop_index('ix_internal_link_target', table_name='internal_issue_links')
    op.drop_index('ix_internal_link_source', table_name='internal_issue_links')
    op.drop_table('internal_issue_links')

    op.drop_index(op.f('ix_internal_issue_watchers_agent_id'), table_name='internal_issue_watchers')
    op.drop_index(op.f('ix_internal_issue_watchers_user_id'), table_name='internal_issue_watchers')
    op.drop_index('ix_internal_watcher_issue', table_name='internal_issue_watchers')
    op.drop_table('internal_issue_watchers')

    op.drop_index(op.f('ix_internal_issue_assignees_agent_id'), table_name='internal_issue_assignees')
    op.drop_index(op.f('ix_internal_issue_assignees_user_id'), table_name='internal_issue_assignees')
    op.drop_index('ix_internal_assignee_issue', table_name='internal_issue_assignees')
    op.drop_table('internal_issue_assignees')

    op.drop_index(op.f('ix_internal_issue_label_assignments_label_id'), table_name='internal_issue_label_assignments')
    op.drop_index(op.f('ix_internal_issue_label_assignments_issue_id'), table_name='internal_issue_label_assignments')
    op.drop_table('internal_issue_label_assignments')

    op.drop_index('ix_internal_comment_created', table_name='internal_issue_comments')
    op.drop_index('ix_internal_comment_issue', table_name='internal_issue_comments')
    op.drop_table('internal_issue_comments')

    op.drop_index(op.f('ix_internal_issues_parent_id'), table_name='internal_issues')
    op.drop_index(op.f('ix_internal_issues_project_id'), table_name='internal_issues')
    op.drop_index('ix_internal_issue_assignee', table_name='internal_issues')
    op.drop_index('ix_internal_issue_due_date', table_name='internal_issues')
    op.drop_index('ix_internal_issue_identifier', table_name='internal_issues')
    op.drop_index('ix_internal_issue_project_status', table_name='internal_issues')
    op.drop_table('internal_issues')

    op.drop_index(op.f('ix_internal_issue_labels_project_id'), table_name='internal_issue_labels')
    op.drop_table('internal_issue_labels')

    op.drop_index(op.f('ix_internal_projects_ecosystem_id'), table_name='internal_projects')
    op.drop_index('ix_internal_project_ecosystem_active', table_name='internal_projects')
    op.drop_index('ix_internal_project_visibility', table_name='internal_projects')
    op.drop_table('internal_projects')
