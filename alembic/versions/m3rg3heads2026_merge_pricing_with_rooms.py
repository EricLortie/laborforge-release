"""merge_pricing_with_rooms

Revision ID: m3rg3heads2026
Revises: c151fb53fa19, c4ch3p1nf01x
Create Date: 2026-05-22

Joins the two open chain heads on ``main``:

  - ``c151fb53fa19`` — social_room_events extension (forum-room scope).
    Authored in a worktree off the same parent as the pricing chain;
    never reconverged.
  - ``c4ch3p1nf01x`` — provider_models cache-tier pricing (added in PR
    #395, the dynamic pricing/discovery flow fix). Authored with
    ``down_revision = 's5r7q9m2p0x1'`` from a worktree, which became
    stale when c151fb53fa19 landed under the same parent. The PR's
    "REGENERATE-BEFORE-MERGE" header existed precisely to catch this,
    but the migration was merged as-is and ``alembic upgrade head``
    now errors with:

      ERROR [alembic.util.messaging] Multiple head revisions are
      present for given argument 'head'; please specify a specific
      target revision, '<branchname>@head' to narrow to a specific
      head, or 'heads' for all heads

This is a no-op DDL migration; the two chains' DDL is independent
(social_room_events column adds on one side; provider_models cache-tier
pricing columns on the other). Pure schema convergence.

Mirrors the c0mms4mergeheads pattern (which similarly merged the comms
chain into main when both forked off s5r7q9m2p0x1). Per CLAUDE.md,
future migrations should ALWAYS use ``--autogenerate`` from a non-
worktree checkout to prevent the same trap.
"""
from typing import Sequence, Union

from alembic import op


revision: str = 'm3rg3heads2026'
down_revision: Union[str, Sequence[str], None] = ('c151fb53fa19', 'c4ch3p1nf01x')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """No-op: both branches' DDL already applied; this revision only
    declares the convergence point so alembic's head check passes."""
    pass


def downgrade() -> None:
    """No-op: alembic auto-handles the split when downgrading past."""
    pass
