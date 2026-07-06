"""add lifecycle columns to content, files, ecosystem_documents

Revision ID: a7f1b8c2d34e
Revises: 829ea36264b4
Create Date: 2026-05-07

Adds soft-delete + purge audit columns so file lifecycle can be managed
without dropping rows on first request:

  deleted_at         — when soft-deleted (NULL for live rows)
  deleted_by_user_id — who initiated the soft-delete (NULL for live rows
                        or for system-driven sweep deletes)
  deleted_reason     — short string explaining why (e.g. 'expired',
                        'orphan_sweep', 'archived_conversation', 'user_request')
  purged_at          — when the row was actually hard-purged from storage
                        (set briefly between hard-purge and final db.delete
                        if any process needs the audit window; mostly NULL)

Indexes on `deleted_at` make the per-eco sweep queries cheap.

Down: drops everything. The columns are nullable and additive, so on
upgrade no data migration is needed; on downgrade rows that were
soft-deleted will become live again (intended behavior — operators
opting out of soft-delete shouldn't lose data).
"""
from alembic import op
import sqlalchemy as sa


revision = "a7f1b8c2d34e"
down_revision = "829ea36264b4"
branch_labels = None
depends_on = None


_LIFECYCLE_COLUMNS = [
    sa.Column("deleted_at", sa.TIMESTAMP(timezone=True), nullable=True),
    sa.Column(
        "deleted_by_user_id",
        sa.Integer(),
        sa.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    ),
    sa.Column("deleted_reason", sa.String(length=200), nullable=True),
    sa.Column("purged_at", sa.TIMESTAMP(timezone=True), nullable=True),
]


def _add_lifecycle_columns(table_name: str) -> None:
    for col in _LIFECYCLE_COLUMNS:
        # Re-instantiate per-table — sa.Column instances cannot be reused
        op.add_column(
            table_name,
            sa.Column(
                col.name,
                col.type,
                nullable=col.nullable,
                # FK columns need explicit foreign_keys arg
                *([sa.ForeignKey("users.id", ondelete="SET NULL")]
                  if col.name == "deleted_by_user_id" else []),
            ),
        )
    op.create_index(
        f"ix_{table_name}_deleted_at",
        table_name,
        ["deleted_at"],
    )


def _drop_lifecycle_columns(table_name: str) -> None:
    op.drop_index(f"ix_{table_name}_deleted_at", table_name=table_name)
    for col in reversed(_LIFECYCLE_COLUMNS):
        op.drop_column(table_name, col.name)


def upgrade() -> None:
    _add_lifecycle_columns("content")
    _add_lifecycle_columns("files")
    # ecosystem_documents only needs deleted_at + index; the audit metadata
    # lives on the source Content row, not the derived vector doc.
    op.add_column(
        "ecosystem_documents",
        sa.Column("deleted_at", sa.TIMESTAMP(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_ecosystem_documents_deleted_at",
        "ecosystem_documents",
        ["deleted_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_ecosystem_documents_deleted_at",
        table_name="ecosystem_documents",
    )
    op.drop_column("ecosystem_documents", "deleted_at")
    _drop_lifecycle_columns("files")
    _drop_lifecycle_columns("content")
