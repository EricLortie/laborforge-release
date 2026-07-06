"""add grounded_in to ecosystem_commitments

Revision ID: b4d9c2e7f1a8
Revises: 7f3a9b8c2e10
Create Date: 2026-05-31 22:30:00.000000

Adds a JSONB ``grounded_in`` column to ``ecosystem_commitments`` so
operator-authored commitments can declare their source material —
platform document, agent-authored essay, off-platform URL, or an
explicit "needs authorship" flag.

Background:

  An audit of Gap A's seeded commitments (Hipster Energy + Sonder
  Uncertainly) found that several commitments were AI-paraphrased
  from ``ecosystem.yaml`` descriptions that were themselves
  AI-summaries of work that mostly lives off-platform. The actual
  on-platform content (e.g. Eric Lortie's 2020 Church of Earth
  essays surfaced in Hipster Energy) didn't match the seeded
  commitment framing at all. Two layers of AI-derivation.

  The fix: every commitment authored from now on should declare
  ``grounded_in:`` — at least one of:

    - platform_doc:           an actual Content row on the platform
    - agent_authored:         an essay / message / post by a named agent
    - external_url:           a canonical off-platform source
    - human_authored:         author + date stamp
    - ecosystem_yaml_description: weak; the AI-derivative loop
    - needs_authorship:       explicit stub flag

  The audit MCP tool (``audit_commitment_groundedness``) reads this
  column to surface commitments with weak / stub / missing grounding.

  Backward compatibility: existing commitments get an implicit
  ``grounded_in=[{type: ecosystem_yaml_description, ref: ecosystem.yaml}]``
  populated via UPDATE so the audit tool can route them through the
  "weak" bucket without breaking anything.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'b4d9c2e7f1a8'
down_revision: Union[str, Sequence[str], None] = '7f3a9b8c2e10'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'ecosystem_commitments',
        sa.Column(
            'grounded_in',
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )

    # Backfill: every existing commitment gets a tentative
    # "ecosystem_yaml_description" entry referencing the source YAML
    # path. The audit tool flags these as weakly-grounded so the
    # operator can re-author with stronger anchors.
    op.execute(
        """
        UPDATE ecosystem_commitments
        SET grounded_in = jsonb_build_array(
            jsonb_build_object(
                'type', 'ecosystem_yaml_description',
                'ref',
                CASE
                    WHEN scope = 'platform'
                        THEN 'imports/packages/platform/system/platform_commitments.yaml'
                    ELSE 'imports/packages/platform/ecosystems/<slug>/ecosystem.yaml'
                END,
                'note', 'Backfilled by migration b4d9c2e7f1a8; '
                        'audit_commitment_groundedness will flag as weak. '
                        'Re-author with platform_doc / agent_authored / '
                        'human_authored / external_url for strong grounding.'
            )
        )
        WHERE grounded_in IS NULL;
        """
    )


def downgrade() -> None:
    op.drop_column('ecosystem_commitments', 'grounded_in')
