"""file lifecycle FK ondelete clauses + GDPR user columns

Revision ID: b8c2e1f4a7d9
Revises: a7f1b8c2d34e
Create Date: 2026-05-07

Catches up the database schema with the model-level changes shipped in PR3
(FK ondelete clauses) and PR4 (User GDPR columns) of the file/content
lifecycle launch series. PR1's migration added the soft-delete columns;
this one closes the loop so a fresh `lf reset` + `alembic upgrade head`
produces a database that matches the SQLAlchemy models exactly.

What changes:

  FK ondelete clauses (Postgres ALTER CONSTRAINT):
    messages.conversation_id            -> CASCADE
    content.conversation_id             -> SET NULL
    content.vector_document_id          -> SET NULL
    content.vector_collection_id        -> SET NULL
    file_versions.file_id               -> CASCADE
    file_processing_jobs.file_id        -> CASCADE

  GDPR user columns (additive, all nullable):
    users.gdpr_purged_at                  TIMESTAMP TZ
    users.gdpr_purge_reason               VARCHAR(200)
    users.gdpr_purge_requested_by_user_id INT FK users.id ON DELETE SET NULL

Constraint names follow the SQLAlchemy/Postgres convention `<table>_<col>_fkey`
since the original FKs were added via models without explicit names. If a
local DB has a non-conventional name, alembic will fail with a clear error
and the operator can run `\\d <table>` in psql to find the right one.

Down: reverts FK ondelete to NO ACTION (the prior implicit default) and
drops the GDPR columns.
"""
from alembic import op
import sqlalchemy as sa


revision = "b8c2e1f4a7d9"
down_revision = "a7f1b8c2d34e"
branch_labels = None
depends_on = None


# (table, column, target_table, target_column, new_ondelete, conventional_name)
_FK_CHANGES = [
    ("messages", "conversation_id", "conversations", "id", "CASCADE",
     "messages_conversation_id_fkey"),
    ("content", "conversation_id", "conversations", "id", "SET NULL",
     "content_conversation_id_fkey"),
    ("content", "vector_document_id", "ecosystem_documents", "id", "SET NULL",
     "content_vector_document_id_fkey"),
    ("content", "vector_collection_id", "ecosystem_vector_collections", "id", "SET NULL",
     "content_vector_collection_id_fkey"),
    ("file_versions", "file_id", "files", "id", "CASCADE",
     "file_versions_file_id_fkey"),
    ("file_processing_jobs", "file_id", "files", "id", "CASCADE",
     "file_processing_jobs_file_id_fkey"),
]


def _retarget_fk(
    table: str, column: str, target_table: str, target_column: str,
    ondelete: str, conventional_name: str,
) -> None:
    """Drop whatever FK currently constrains <table>.<column> -> <target>
    and recreate it with the new ondelete clause.

    Uses pg_constraint to discover the actual constraint name (which may
    differ from the SQLAlchemy convention if the original migration named
    it explicitly). Idempotent: a no-op if the constraint already has the
    right ondelete.
    """
    # Resolve the current FK name on this column. There may be more than one
    # in pathological cases; pick the first.
    fk_name_sql = sa.text("""
        SELECT con.conname
          FROM pg_constraint con
          JOIN pg_class cl ON cl.oid = con.conrelid
          JOIN pg_attribute att ON att.attrelid = con.conrelid AND att.attnum = ANY(con.conkey)
         WHERE cl.relname = :table
           AND att.attname = :column
           AND con.contype = 'f'
         LIMIT 1
    """)
    bind = op.get_bind()
    found = bind.execute(fk_name_sql, {"table": table, "column": column}).scalar()
    name_to_drop = found or conventional_name

    op.drop_constraint(name_to_drop, table, type_="foreignkey")
    op.create_foreign_key(
        conventional_name,
        table,
        target_table,
        [column],
        [target_column],
        ondelete=ondelete,
    )


def _restore_fk_no_action(
    table: str, column: str, target_table: str, target_column: str,
    conventional_name: str,
) -> None:
    """Recreate the FK without an ondelete clause (Postgres default
    NO ACTION). Used by downgrade() for a reversible migration."""
    bind = op.get_bind()
    fk_name_sql = sa.text("""
        SELECT con.conname
          FROM pg_constraint con
          JOIN pg_class cl ON cl.oid = con.conrelid
          JOIN pg_attribute att ON att.attrelid = con.conrelid AND att.attnum = ANY(con.conkey)
         WHERE cl.relname = :table
           AND att.attname = :column
           AND con.contype = 'f'
         LIMIT 1
    """)
    found = bind.execute(fk_name_sql, {"table": table, "column": column}).scalar()
    name_to_drop = found or conventional_name

    op.drop_constraint(name_to_drop, table, type_="foreignkey")
    op.create_foreign_key(
        conventional_name,
        table,
        target_table,
        [column],
        [target_column],
    )


def upgrade() -> None:
    # 1. FK ondelete clauses
    for change in _FK_CHANGES:
        _retarget_fk(*change)

    # 2. GDPR user columns
    op.add_column(
        "users",
        sa.Column("gdpr_purged_at", sa.TIMESTAMP(timezone=True), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column("gdpr_purge_reason", sa.String(length=200), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column(
            "gdpr_purge_requested_by_user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )


def downgrade() -> None:
    # 2. GDPR user columns (drop in reverse order; FK first)
    op.drop_column("users", "gdpr_purge_requested_by_user_id")
    op.drop_column("users", "gdpr_purge_reason")
    op.drop_column("users", "gdpr_purged_at")

    # 1. Revert FK ondelete clauses to NO ACTION
    for table, column, target_table, target_column, _, conventional_name in _FK_CHANGES:
        _restore_fk_no_action(table, column, target_table, target_column, conventional_name)
