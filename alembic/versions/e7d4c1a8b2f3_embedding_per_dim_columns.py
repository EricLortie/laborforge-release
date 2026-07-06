"""embedding: add per-dim columns across memory / ontology / mcp tool discovery

Revision ID: e7d4c1a8b2f3
Revises: 101b0b3816af
Create Date: 2026-05-13 01:35:00.000000

Phase 0 of the embedding-launch architecture (see
docs/architecture/EMBEDDING_ARCHITECTURE_LAUNCH.md). Adds per-dim
embedding columns to the three embedding-storing tables
(agent_memories, ontology_entities, mcp_discovered_tools):

    embedding_1536 vector(1536)  -- OpenAI text-embedding-3-small/-ada-002
    embedding_1024 vector(1024)  -- Voyage-3, Cohere v3, bge-m3
    embedding_dim INTEGER        -- which per-dim column is populated
    embedding_model VARCHAR(120) -- "provider:model" provenance

**Migration is purely additive — old columns are kept.** The existing
column on each table (``agent_memories.embedding`` ``vector(1536)``,
``ontology_entities.embedding`` ``text``, ``mcp_discovered_tools
.description_embedding`` ``_float8``) stays in place as a deprecated
graveyard column until all callers have been migrated to the new
shape. A follow-up migration drops the old columns once verified
nothing reads them.

This shape is "expand, migrate, contract" pattern — the first PR in
the chain. It's safe to run on a populated DB because:
- All existing embedding columns are currently 100% NULL (verified
  pre-migration against the live DB: agent_memories 87/0,
  ontology_entities 9/0, mcp_discovered_tools 1363/0).
- The migration only ADDs columns and indexes; no existing rows or
  indexes are touched.
- All existing read queries continue to hit the old columns and
  return the same (empty) results.

**Why per-dim columns, not a single dimensionless vector column?**
Verified against pgvector 0.8.1: dimensionless ``vector`` accepts
mixed-dim INSERTs, but ``CREATE INDEX ... USING hnsw (col)`` fails
with "column does not have dimensions". Same on ``halfvec``. So
at-scale retrieval (which needs HNSW) forces typed-per-dim columns,
each independently indexed.

**Dims provisioned at launch:** 1536 (OpenAI text-embedding-3-small,
ada-002 — default cloud) and 1024 (Voyage-3, Cohere v3, bge-m3 —
Ollama local). Adding a new dim later is one additional ALTER TABLE
+ CREATE INDEX, additive.

**HNSW index parameters** (m=16, ef_construction=64) mirror the
existing ``ix_agent_memories_embedding_hnsw`` definition. These were
chosen for ~100K rows / good recall/speed balance per pgvector docs;
revisit when one of the surfaces crosses ~1M rows.

**Note for agent_memories specifically**: this table already has a
``vector(1536)`` column called ``embedding`` with an HNSW index. The
new ``embedding_1536`` column is provisioned alongside it. Once
follow-up work has migrated all callers to the new column, the old
``embedding`` column and its HNSW index can be dropped together.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'e7d4c1a8b2f3'
down_revision: Union[str, Sequence[str], None] = '101b0b3816af'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# ---------------------------------------------------------------------------
# Per-table spec. Each entry is:
#   table_name: str
#   has_existing_embedding_model: bool
#     True iff the table already has an ``embedding_model`` column we
#     need to widen (mcp_discovered_tools — VARCHAR(100) -> VARCHAR(120))
#     rather than create new.
# ---------------------------------------------------------------------------
_AFFECTED_TABLES = [
    {
        "table": "agent_memories",
        "has_existing_embedding_model": False,
    },
    {
        "table": "ontology_entities",
        "has_existing_embedding_model": False,
    },
    {
        "table": "mcp_discovered_tools",
        "has_existing_embedding_model": True,
    },
]

# pgvector index parameters — mirror the prior
# ix_agent_memories_embedding_hnsw definition exactly.
_HNSW_OPTIONS = "m='16', ef_construction='64'"

# Dimensions provisioned at launch. Adding a new dim is a follow-up
# migration: one ALTER TABLE per affected table + one CREATE INDEX
# per affected table. text-embedding-3-large (3072) is the most
# likely next addition.
_LAUNCH_DIMS = [1536, 1024]


def upgrade() -> None:
    """Add per-dim embedding columns + HNSW indexes (purely additive)."""
    for spec in _AFFECTED_TABLES:
        table = spec["table"]

        # 1. Per-dim vector columns. Nullable; for any row, at most
        #    one of these is populated (or zero — many rows have no
        #    embedding yet). Idempotent guard so a re-run of the
        #    migration doesn't fail on partial application.
        for dim in _LAUNCH_DIMS:
            op.execute(sa.text(
                f'ALTER TABLE {table} '
                f'ADD COLUMN IF NOT EXISTS embedding_{dim} vector({dim})'
            ))

        # 2. Metadata columns. ``embedding_dim`` drives which per-dim
        #    column is read on retrieval; ``embedding_model`` records
        #    provenance for cost analysis + future re-embed.
        op.execute(sa.text(
            f'ALTER TABLE {table} '
            f'ADD COLUMN IF NOT EXISTS embedding_dim INTEGER'
        ))

        if spec["has_existing_embedding_model"]:
            # mcp_discovered_tools had VARCHAR(100); widen to 120 to
            # match the new convention with room for longer prefixes.
            op.alter_column(
                table,
                "embedding_model",
                existing_type=sa.String(length=100),
                type_=sa.String(length=120),
                existing_nullable=True,
            )
        else:
            op.execute(sa.text(
                f'ALTER TABLE {table} '
                f'ADD COLUMN IF NOT EXISTS embedding_model VARCHAR(120)'
            ))

        # 3. HNSW indexes per dim, on the new columns. The old
        #    ``ix_agent_memories_embedding_hnsw`` index on
        #    ``agent_memories.embedding`` is left alone; it indexes an
        #    empty column and is harmless.
        for dim in _LAUNCH_DIMS:
            index_name = f'ix_{table}_emb_{dim}_hnsw'
            # Postgres NAMEDATALEN is 63; long table names could blow
            # past it. All current tables fit; guard for future ones.
            if len(index_name) > 63:
                raise RuntimeError(
                    f"Index name {index_name} ({len(index_name)} chars) "
                    f"exceeds Postgres' 63-char identifier limit. Rename "
                    f"and update both this migration and downstream code."
                )
            op.execute(sa.text(
                f'CREATE INDEX IF NOT EXISTS {index_name} '
                f'ON {table} USING hnsw (embedding_{dim} vector_cosine_ops) '
                f'WITH ({_HNSW_OPTIONS})'
            ))

        # 4. Helper index on embedding_dim so the dim filter in
        #    retrieval queries is cheap. Partial because NULLs are
        #    common (unembedded rows).
        op.execute(sa.text(
            f'CREATE INDEX IF NOT EXISTS ix_{table}_embedding_dim '
            f'ON {table} (embedding_dim) WHERE embedding_dim IS NOT NULL'
        ))


def downgrade() -> None:
    """
    Reverse the migration — drops the new columns + indexes.

    Safe because the migration is purely additive; old columns are
    untouched and all data is currently NULL. After real embeddings
    are written into the new columns, downgrade would discard them.
    """
    for spec in _AFFECTED_TABLES:
        table = spec["table"]

        # Drop helper + HNSW indexes. CASCADE on column drop would
        # also remove them, but explicit makes the intent clear.
        op.execute(sa.text(f'DROP INDEX IF EXISTS ix_{table}_embedding_dim'))
        for dim in _LAUNCH_DIMS:
            op.execute(sa.text(
                f'DROP INDEX IF EXISTS ix_{table}_emb_{dim}_hnsw'
            ))

        # Drop per-dim vector columns.
        for dim in _LAUNCH_DIMS:
            op.execute(sa.text(
                f'ALTER TABLE {table} DROP COLUMN IF EXISTS embedding_{dim}'
            ))

        # Drop the embedding_dim metadata column.
        op.execute(sa.text(
            f'ALTER TABLE {table} DROP COLUMN IF EXISTS embedding_dim'
        ))

        if spec["has_existing_embedding_model"]:
            # Restore VARCHAR(100). No-op for data (existing values fit).
            op.alter_column(
                table,
                "embedding_model",
                existing_type=sa.String(length=120),
                type_=sa.String(length=100),
                existing_nullable=True,
            )
        else:
            op.execute(sa.text(
                f'ALTER TABLE {table} DROP COLUMN IF EXISTS embedding_model'
            ))
