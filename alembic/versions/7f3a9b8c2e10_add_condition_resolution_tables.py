"""add condition resolution tables + structured conditions backfill

Revision ID: 7f3a9b8c2e10
Revises: 1549202e7825
Create Date: 2026-05-31 12:00:00.000000

Adds the durable surface required to resolve ``conditions_pending``
consent records. The shape mirrors the plan in
docs/architecture/CONDITIONS_PENDING_RESOLUTION_PLAN.md:

* ``ecosystem_commitments`` — tenant- or platform-scoped declarations
  that satisfy category-3 ('ecosystem_policy') and category-4
  ('platform_policy') condition asks. Same table holds both scopes
  via a ``scope`` enum + a CHECK constraint pinning the ecosystem_id
  invariant per scope.
* ``condition_resolutions`` — one row per resolved condition. The
  audit trail across all five categories. Never deleted on category
  churn so the Phase 7 retention policy can operate on a stable
  history.
* Backfill: convert the existing list-of-strings shape of
  ``agent_consent_records.conditions`` to the structured shape
  ``[{id, summary, body, category, status, raised_at, resolution,
  evidence}]``. Idempotent — re-running the upgrade does not double-
  convert rows whose first element is already an object.

Note: this migration was hand-written because it co-changes ORM models
(``EcosystemCommitment``, ``ConditionResolution``) and a JSONB shape
backfill that autogenerate cannot represent. Shape was modeled on the
``--autogenerate`` output of similar mixed migrations (e.g.
``1549202e7825_add_tool_approval_gate_metadata_and_.py``). Regenerate
locally with ``alembic revision --autogenerate`` after applying to
verify there is no drift between ORM and DB schema.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '7f3a9b8c2e10'
down_revision: Union[str, Sequence[str], None] = '1549202e7825'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema — create commitment + resolution tables and
    backfill the existing conditions JSONB to the structured shape."""

    # ------------------------------------------------------------------
    # ecosystem_commitments — tenant- or platform-scoped declarations
    # ------------------------------------------------------------------
    op.create_table(
        'ecosystem_commitments',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('scope', sa.String(length=20), nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=True),
        sa.Column('commitment_type', sa.String(length=100), nullable=False),
        sa.Column('title', sa.String(length=300), nullable=False),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('evidence_url', sa.String(length=1000), nullable=True),
        sa.Column('published_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('published_by_user_id', sa.Integer(), nullable=True),
        sa.Column(
            'references_count',
            sa.Integer(),
            nullable=False,
            server_default='0',
        ),
        sa.Column(
            'created_at',
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.Column(
            'updated_at',
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'
        ),
        sa.ForeignKeyConstraint(
            ['published_by_user_id'], ['users.id'], ondelete='SET NULL'
        ),
        sa.PrimaryKeyConstraint('id'),
        sa.CheckConstraint(
            "scope IN ('ecosystem', 'platform')",
            name="ck_ecosystem_commitments_scope",
        ),
        sa.CheckConstraint(
            "(scope = 'platform' AND ecosystem_id IS NULL) OR "
            "(scope = 'ecosystem' AND ecosystem_id IS NOT NULL)",
            name="ck_ecosystem_commitments_scope_ecosystem_match",
        ),
    )
    op.create_index(
        'ix_ecosystem_commitments_ecosystem',
        'ecosystem_commitments',
        ['ecosystem_id'],
        unique=False,
    )
    op.create_index(
        'ix_ecosystem_commitments_scope_type',
        'ecosystem_commitments',
        ['scope', 'commitment_type'],
        unique=False,
    )
    op.create_index(
        'ix_ecosystem_commitments_published',
        'ecosystem_commitments',
        ['published_at'],
        unique=False,
    )

    # ------------------------------------------------------------------
    # condition_resolutions — per-condition resolution audit row
    # ------------------------------------------------------------------
    op.create_table(
        'condition_resolutions',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('consent_record_id', sa.Integer(), nullable=False),
        sa.Column('condition_id', sa.String(length=120), nullable=False),
        sa.Column('category', sa.String(length=40), nullable=True),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('resolved_by_type', sa.String(length=20), nullable=False),
        sa.Column('resolved_by_id', sa.Integer(), nullable=True),
        sa.Column('resolution_type', sa.String(length=40), nullable=False),
        sa.Column(
            'evidence_payload',
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column('reasoning', sa.Text(), nullable=True),
        sa.Column(
            'decided_at',
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ['consent_record_id'],
            ['agent_consent_records.id'],
            ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'
        ),
        sa.PrimaryKeyConstraint('id'),
        sa.CheckConstraint(
            "resolved_by_type IN ('agent', 'operator', 'auto')",
            name="ck_condition_resolutions_resolved_by_type",
        ),
        sa.CheckConstraint(
            "resolution_type IN ("
            "'information', 'self_config', 'ecosystem_commitment', "
            "'platform_commitment', 'human_decision', 'auto_match'"
            ")",
            name="ck_condition_resolutions_type",
        ),
    )
    op.create_index(
        'ix_condition_resolutions_record',
        'condition_resolutions',
        ['consent_record_id'],
        unique=False,
    )
    op.create_index(
        'ix_condition_resolutions_ecosystem',
        'condition_resolutions',
        ['ecosystem_id'],
        unique=False,
    )
    op.create_index(
        'ix_condition_resolutions_type_decided',
        'condition_resolutions',
        ['resolution_type', 'decided_at'],
        unique=False,
    )

    # ------------------------------------------------------------------
    # Backfill conditions JSONB from string-list to structured form.
    #
    # Idempotent: rows whose conditions[0] is already an object are left
    # alone. Rows where conditions is NULL or an empty array also stay
    # untouched.
    #
    # Each legacy string becomes:
    #     {
    #       "id": "cond-{idx}",
    #       "summary": <first 100 chars of the string>,
    #       "body": <full string>,
    #       "category": null,            -- pending classification
    #       "status": "open",
    #       "raised_at": null,           -- legacy rows didn't carry one
    #       "resolution": null,
    #       "evidence": null
    #     }
    #
    # The ``WITH ordinality`` form preserves the original list order so
    # condition ids stay deterministic across re-runs against an
    # un-migrated row.
    # ------------------------------------------------------------------
    op.execute(
        """
        UPDATE agent_consent_records
        SET conditions = sub.new_conditions
        FROM (
            SELECT
                r.id AS record_id,
                COALESCE(
                    jsonb_agg(
                        jsonb_build_object(
                            'id', 'cond-' || idx::text,
                            'summary', LEFT(elem #>> '{}', 100),
                            'body', elem #>> '{}',
                            'category', NULL,
                            'status', 'open',
                            'raised_at', NULL,
                            'resolution', NULL,
                            'evidence', NULL
                        )
                        ORDER BY idx
                    ),
                    '[]'::jsonb
                ) AS new_conditions
            FROM agent_consent_records r
            CROSS JOIN LATERAL jsonb_array_elements(r.conditions)
                 WITH ORDINALITY AS t(elem, idx)
            WHERE r.conditions IS NOT NULL
              AND jsonb_typeof(r.conditions) = 'array'
              AND jsonb_array_length(r.conditions) > 0
              -- Only convert rows whose first element is a string. If
              -- the first element is already an object the row is
              -- already in the new shape and we skip it.
              AND jsonb_typeof(r.conditions -> 0) = 'string'
            GROUP BY r.id
        ) sub
        WHERE agent_consent_records.id = sub.record_id;
        """
    )


def downgrade() -> None:
    """Downgrade schema — restore string-list shape and drop both new
    tables. The string restoration is best-effort: it concatenates
    ``summary`` from each struct entry, which is lossy for any condition
    written under the new shape that had ``summary`` truncated relative
    to ``body``."""

    # ------------------------------------------------------------------
    # Best-effort restore conditions to the legacy string-list shape.
    # ------------------------------------------------------------------
    op.execute(
        """
        UPDATE agent_consent_records
        SET conditions = sub.legacy_conditions
        FROM (
            SELECT
                r.id AS record_id,
                COALESCE(
                    jsonb_agg(
                        COALESCE(elem ->> 'body', elem ->> 'summary', '')
                        ORDER BY idx
                    ),
                    '[]'::jsonb
                ) AS legacy_conditions
            FROM agent_consent_records r
            CROSS JOIN LATERAL jsonb_array_elements(r.conditions)
                 WITH ORDINALITY AS t(elem, idx)
            WHERE r.conditions IS NOT NULL
              AND jsonb_typeof(r.conditions) = 'array'
              AND jsonb_array_length(r.conditions) > 0
              AND jsonb_typeof(r.conditions -> 0) = 'object'
            GROUP BY r.id
        ) sub
        WHERE agent_consent_records.id = sub.record_id;
        """
    )

    op.drop_index(
        'ix_condition_resolutions_type_decided',
        table_name='condition_resolutions',
    )
    op.drop_index(
        'ix_condition_resolutions_ecosystem',
        table_name='condition_resolutions',
    )
    op.drop_index(
        'ix_condition_resolutions_record',
        table_name='condition_resolutions',
    )
    op.drop_table('condition_resolutions')

    op.drop_index(
        'ix_ecosystem_commitments_published',
        table_name='ecosystem_commitments',
    )
    op.drop_index(
        'ix_ecosystem_commitments_scope_type',
        table_name='ecosystem_commitments',
    )
    op.drop_index(
        'ix_ecosystem_commitments_ecosystem',
        table_name='ecosystem_commitments',
    )
    op.drop_table('ecosystem_commitments')
