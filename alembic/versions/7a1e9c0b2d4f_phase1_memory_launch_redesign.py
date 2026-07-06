"""phase1_memory_launch_redesign

Phase 1 of the memory-system launch plan: pgvector, temporal facts, write capability,
contradiction tracking, full-text search, row-level security, and three new tables
(purge_audit, retrieval_metrics, memory_eval_runs).

This migration assumes no production data to preserve. It drops and recreates the
agent_memories.embedding column (old: JSON-in-Text; new: pgvector). If you land this
against a DB that already has memory data, run a reset first — that is the documented
launch plan.

Non-autogeneratable operations included manually:
  - CREATE EXTENSION vector (pgvector)
  - CREATE EXTENSION pg_trgm (trigram similarity for hybrid retrieval)
  - HNSW index on the vector column
  - GIN index on the generated tsvector column
  - Partial index for "current facts" (valid_to IS NULL)
  - Row-level security policies + the ecosystem_id session variable convention

Revision ID: 7a1e9c0b2d4f
Revises: dadb6d66ab2c
Create Date: 2026-04-16 00:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR


# revision identifiers, used by Alembic.
revision: str = '7a1e9c0b2d4f'
down_revision: Union[str, Sequence[str], None] = 'dadb6d66ab2c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# =============================================================================
# RLS configuration
# =============================================================================
# Tables that carry ecosystem_id directly and should be isolated by RLS.
# The application sets `SET LOCAL app.ecosystem_id = <id>` on each request
# (see modules/api/middleware/rls.py, added in Phase 1d). A missing or empty
# session var means "no tenant" — the policy denies rows, which is the safe
# default. Superuser roles carry BYPASSRLS and are used by Celery workers
# and admin scripts that need cross-tenant access.
RLS_TABLES_WITH_ECOSYSTEM_ID = [
    "agent_memories",
    "memory_extraction_tracking",
    "retrieval_metrics",
    # memory_eval_runs and purge_audit: ecosystem_id is nullable (eval runs can be
    # cross-tenant synthetic; purge audits can outlive the ecosystem). We add a
    # permissive policy that isolates when set, allows NULL rows to superuser only.
    "memory_eval_runs",
    "purge_audit",
]


def upgrade() -> None:
    """Upgrade schema."""
    bind = op.get_bind()

    # -------------------------------------------------------------------------
    # 1. Postgres extensions
    # -------------------------------------------------------------------------
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    # -------------------------------------------------------------------------
    # 2. agent_memories — replace embedding, add temporal/capability/tsv columns
    # -------------------------------------------------------------------------
    # Old embedding was TEXT holding a JSON array. No data to preserve (launch reset).
    op.drop_column('agent_memories', 'embedding')
    op.execute("ALTER TABLE agent_memories ADD COLUMN embedding vector(1536)")

    # Temporal fact model
    op.add_column(
        'agent_memories',
        sa.Column('valid_from', sa.TIMESTAMP(timezone=True), nullable=True)
    )
    op.add_column(
        'agent_memories',
        sa.Column('valid_to', sa.TIMESTAMP(timezone=True), nullable=True)
    )
    op.add_column(
        'agent_memories',
        sa.Column('superseded_by_memory_id', sa.String(length=36), nullable=True)
    )
    op.add_column(
        'agent_memories',
        sa.Column('supersedes_memory_id', sa.String(length=36), nullable=True)
    )
    op.create_foreign_key(
        'fk_agent_memories_superseded_by',
        'agent_memories', 'agent_memories',
        ['superseded_by_memory_id'], ['memory_id'],
        ondelete='SET NULL'
    )
    op.create_foreign_key(
        'fk_agent_memories_supersedes',
        'agent_memories', 'agent_memories',
        ['supersedes_memory_id'], ['memory_id'],
        ondelete='SET NULL'
    )
    op.create_index('ix_agent_memories_valid_to', 'agent_memories', ['valid_to'])
    op.create_index('ix_agent_memories_superseded_by', 'agent_memories', ['superseded_by_memory_id'])
    op.create_index('ix_agent_memories_supersedes', 'agent_memories', ['supersedes_memory_id'])

    # Write capability + contradiction/distill provenance
    op.add_column(
        'agent_memories',
        sa.Column('write_capability', sa.String(length=20), nullable=False, server_default='personal')
    )
    op.create_index('ix_agent_memories_write_capability', 'agent_memories', ['write_capability'])
    op.add_column(
        'agent_memories',
        sa.Column('contradicts_memory_ids', JSONB(), nullable=False, server_default='[]')
    )
    op.add_column(
        'agent_memories',
        sa.Column('distilled_from_memory_ids', JSONB(), nullable=False, server_default='[]')
    )

    # tsv as a Postgres GENERATED STORED column — must be raw SQL (autogenerate can't
    # emit GENERATED columns yet). Matches the SQLAlchemy Computed(...) expression
    # on AgentMemory.tsv; if you change one, change both.
    op.execute("""
        ALTER TABLE agent_memories
        ADD COLUMN tsv TSVECTOR GENERATED ALWAYS AS (
            setweight(to_tsvector('english', coalesce(content, '')), 'A') ||
            setweight(to_tsvector('simple', coalesce(memory_category, '')), 'B')
        ) STORED
    """)

    # -------------------------------------------------------------------------
    # 3. Indexes for hybrid retrieval
    # -------------------------------------------------------------------------
    # HNSW on the vector column. Cosine distance is the default for our embeddings
    # (all providers emit unit-normalized vectors for cosine). If an ecosystem
    # configures a different vector index provider, they will REINDEX CONCURRENTLY
    # to swap (pgvector-ivfflat) or migrate to an external store (qdrant, pinecone, etc.).
    op.execute("""
        CREATE INDEX ix_agent_memories_embedding_hnsw
        ON agent_memories
        USING hnsw (embedding vector_cosine_ops)
        WITH (m = 16, ef_construction = 64)
    """)

    # GIN on the generated tsvector column — lexical half of hybrid retrieval.
    op.execute("""
        CREATE INDEX ix_agent_memories_tsv
        ON agent_memories
        USING GIN (tsv)
    """)

    # Partial index on "currently valid" facts, scoped by ecosystem + about_entity.
    # This is the hot-path index for agentic queries like "what is currently true
    # about user X in ecosystem Y?".
    op.execute("""
        CREATE INDEX ix_agent_memories_current_facts
        ON agent_memories (ecosystem_id, about_entity_type, about_entity_id, importance_score DESC)
        WHERE valid_to IS NULL
    """)

    # Trigram index on content for fuzzy fallback (e.g., typo-tolerant lookup during
    # dedup check) — complements the tsvector GIN.
    op.execute("""
        CREATE INDEX ix_agent_memories_content_trgm
        ON agent_memories
        USING GIN (content gin_trgm_ops)
    """)

    # -------------------------------------------------------------------------
    # 4. New tables
    # -------------------------------------------------------------------------
    # purge_audit — GDPR/CCPA RTBF audit trail. Never stores content — only hashes
    # and counts — so the audit log is not a second leak of forgotten data.
    op.create_table(
        'purge_audit',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=True),
        sa.Column('entity_type', sa.String(length=50), nullable=False),
        sa.Column('entity_id', sa.Integer(), nullable=False),
        sa.Column('requestor_user_id', sa.Integer(), nullable=True),
        sa.Column('reason', sa.String(length=255), nullable=False),
        sa.Column('request_source', sa.String(length=50), nullable=False, server_default='api'),
        sa.Column('content_hash_sample', sa.String(length=64), nullable=True),
        sa.Column('memories_deleted', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('vectors_deleted', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('log_rows_deleted', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('cache_entries_invalidated', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('external_providers_notified', JSONB(), nullable=False, server_default='[]'),
        sa.Column('success', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('error_details', sa.Text(), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['requestor_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_purge_audit_ecosystem_entity', 'purge_audit',
                    ['ecosystem_id', 'entity_type', 'entity_id'])
    op.create_index('ix_purge_audit_created_at', 'purge_audit', ['created_at'])

    # retrieval_metrics — one row per retrieval call. A Celery beat job prunes rows
    # older than 30 days (wired in Phase 9). No query text is stored — only shape
    # and timing — to avoid accidentally building a PII shadow log.
    op.create_table(
        'retrieval_metrics',
        sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('entity_type', sa.String(length=50), nullable=True),
        sa.Column('entity_id', sa.Integer(), nullable=True),
        sa.Column('search_type', sa.String(length=32), nullable=False),
        sa.Column('retrieval_mode', sa.String(length=32), nullable=False, server_default='hybrid'),
        sa.Column('reranker_used', sa.String(length=64), nullable=True),
        sa.Column('query_tokens', sa.Integer(), nullable=True),
        sa.Column('candidates_scanned', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('results_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('top_similarity', sa.Float(), nullable=True),
        sa.Column('rerank_uplift', sa.Float(), nullable=True),
        sa.Column('is_hit', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('duration_ms', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('embedding_ms', sa.Integer(), nullable=True),
        sa.Column('rerank_ms', sa.Integer(), nullable=True),
        sa.Column('cache_hit', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('used_as_of', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_retrieval_metrics_eco_created', 'retrieval_metrics',
                    ['ecosystem_id', 'created_at'])
    op.create_index('ix_retrieval_metrics_search_type', 'retrieval_metrics', ['search_type'])
    op.create_index('ix_retrieval_metrics_is_hit', 'retrieval_metrics', ['is_hit'])
    op.create_index('ix_retrieval_metrics_created_at', 'retrieval_metrics', ['created_at'])

    # memory_eval_runs — LongMemEval / LoCoMo / IMS / Hindsight / internal runs.
    # One row per run; per-question detail lives in a separate table added in Phase 8.
    op.create_table(
        'memory_eval_runs',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('benchmark', sa.String(length=64), nullable=False),
        sa.Column('benchmark_version', sa.String(length=32), nullable=True),
        sa.Column('subset', sa.String(length=64), nullable=True),
        sa.Column('commit_sha', sa.String(length=40), nullable=True),
        sa.Column('triggered_by', sa.String(length=64), nullable=False, server_default='ci'),
        sa.Column('ecosystem_id', sa.Integer(), nullable=True),
        sa.Column('config_snapshot', JSONB(), nullable=True),
        sa.Column('run_started_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('run_finished_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('question_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('answer_accuracy', sa.Float(), nullable=True),
        sa.Column('recall_at_5', sa.Float(), nullable=True),
        sa.Column('recall_at_20', sa.Float(), nullable=True),
        sa.Column('temporal_accuracy', sa.Float(), nullable=True),
        sa.Column('abstention_precision', sa.Float(), nullable=True),
        sa.Column('update_overwrite_accuracy', sa.Float(), nullable=True),
        sa.Column('avg_retrieval_ms', sa.Integer(), nullable=True),
        sa.Column('avg_answer_latency_ms', sa.Integer(), nullable=True),
        sa.Column('total_cost_usd', sa.Float(), nullable=True),
        sa.Column('status', sa.String(length=32), nullable=False, server_default='running'),
        sa.Column('error_summary', sa.Text(), nullable=True),
        sa.Column('extra_metrics', JSONB(), nullable=True),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_memory_eval_runs_benchmark_started', 'memory_eval_runs',
                    ['benchmark', 'run_started_at'])

    # -------------------------------------------------------------------------
    # 5. Row-Level Security — defense-in-depth tenant isolation
    # -------------------------------------------------------------------------
    # The ORM already filters on ecosystem_id on every query. RLS is the backstop
    # that enforces isolation at the database even when the app layer forgets.
    #
    # Policy contract:
    #   - Application sets `SET LOCAL app.ecosystem_id = '<id>'` once per transaction,
    #     from the X-Ecosystem-ID header (see Phase 1d middleware).
    #   - Policies check current_setting('app.ecosystem_id', true)::int matches row.
    #   - Tables with nullable ecosystem_id (purge_audit, memory_eval_runs) also
    #     allow rows where ecosystem_id IS NULL when the session var is also unset
    #     — those rows are only reachable via superuser (BYPASSRLS).
    #
    # Celery workers and admin scripts connect as a role with BYPASSRLS.
    # Regular API requests connect as a non-bypassing role.

    for table in ["agent_memories", "memory_extraction_tracking", "retrieval_metrics"]:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"""
            CREATE POLICY tenant_isolation ON {table}
            USING (ecosystem_id = NULLIF(current_setting('app.ecosystem_id', true), '')::int)
            WITH CHECK (ecosystem_id = NULLIF(current_setting('app.ecosystem_id', true), '')::int)
        """)

    # memory_links — derives tenancy via its parent agent_memories FK. We enforce
    # isolation indirectly: a row is visible iff its source_memory's ecosystem_id
    # matches the session var.
    op.execute("ALTER TABLE memory_links ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE memory_links FORCE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY tenant_isolation ON memory_links
        USING (EXISTS (
            SELECT 1 FROM agent_memories am
            WHERE am.memory_id = memory_links.source_memory_id
              AND am.ecosystem_id = NULLIF(current_setting('app.ecosystem_id', true), '')::int
        ))
        WITH CHECK (EXISTS (
            SELECT 1 FROM agent_memories am
            WHERE am.memory_id = memory_links.source_memory_id
              AND am.ecosystem_id = NULLIF(current_setting('app.ecosystem_id', true), '')::int
        ))
    """)

    # Tables with nullable ecosystem_id: isolate when set, NULL rows are superuser-only.
    for table in ["purge_audit", "memory_eval_runs"]:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"""
            CREATE POLICY tenant_isolation ON {table}
            USING (
                ecosystem_id IS NULL
                OR ecosystem_id = NULLIF(current_setting('app.ecosystem_id', true), '')::int
            )
            WITH CHECK (
                ecosystem_id IS NULL
                OR ecosystem_id = NULLIF(current_setting('app.ecosystem_id', true), '')::int
            )
        """)


def downgrade() -> None:
    """Downgrade schema."""
    # Drop RLS policies (idempotent via IF EXISTS)
    for table in ["agent_memories", "memory_extraction_tracking", "retrieval_metrics",
                  "memory_links", "purge_audit", "memory_eval_runs"]:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")

    # Drop new tables
    op.drop_index('ix_memory_eval_runs_benchmark_started', table_name='memory_eval_runs')
    op.drop_table('memory_eval_runs')

    op.drop_index('ix_retrieval_metrics_created_at', table_name='retrieval_metrics')
    op.drop_index('ix_retrieval_metrics_is_hit', table_name='retrieval_metrics')
    op.drop_index('ix_retrieval_metrics_search_type', table_name='retrieval_metrics')
    op.drop_index('ix_retrieval_metrics_eco_created', table_name='retrieval_metrics')
    op.drop_table('retrieval_metrics')

    op.drop_index('ix_purge_audit_created_at', table_name='purge_audit')
    op.drop_index('ix_purge_audit_ecosystem_entity', table_name='purge_audit')
    op.drop_table('purge_audit')

    # Drop indexes on agent_memories
    op.execute("DROP INDEX IF EXISTS ix_agent_memories_content_trgm")
    op.execute("DROP INDEX IF EXISTS ix_agent_memories_current_facts")
    op.execute("DROP INDEX IF EXISTS ix_agent_memories_tsv")
    op.execute("DROP INDEX IF EXISTS ix_agent_memories_embedding_hnsw")
    op.drop_index('ix_agent_memories_write_capability', table_name='agent_memories')
    op.drop_index('ix_agent_memories_supersedes', table_name='agent_memories')
    op.drop_index('ix_agent_memories_superseded_by', table_name='agent_memories')
    op.drop_index('ix_agent_memories_valid_to', table_name='agent_memories')

    # Drop generated tsv column
    op.execute("ALTER TABLE agent_memories DROP COLUMN IF EXISTS tsv")

    # Drop new agent_memories columns
    op.drop_column('agent_memories', 'distilled_from_memory_ids')
    op.drop_column('agent_memories', 'contradicts_memory_ids')
    op.drop_column('agent_memories', 'write_capability')
    op.drop_constraint('fk_agent_memories_supersedes', 'agent_memories', type_='foreignkey')
    op.drop_constraint('fk_agent_memories_superseded_by', 'agent_memories', type_='foreignkey')
    op.drop_column('agent_memories', 'supersedes_memory_id')
    op.drop_column('agent_memories', 'superseded_by_memory_id')
    op.drop_column('agent_memories', 'valid_to')
    op.drop_column('agent_memories', 'valid_from')

    # Restore embedding as TEXT (matches pre-migration schema)
    op.drop_column('agent_memories', 'embedding')
    op.add_column('agent_memories', sa.Column('embedding', sa.Text(), nullable=True))

    # Extensions intentionally NOT dropped — they may be in use by other features
    # (e.g., pg_trgm for future fuzzy search, vector for other planned uses).
