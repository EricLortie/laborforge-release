"""merge_comms_with_main

Revision ID: c0mms4mergeheads
Revises: c0mms3binding, p1u2b3l4s5t
Create Date: 2026-04-26 00:00:00.000000

Joins the comms-rollout migration chain (c0mms1plumbing → c0mms2optouts
→ c0mms3binding) with the main chain (... → p1u2b3l4s5t) — both branched
from s5r7q9m2p0x1, so alembic refuses to upgrade past either without a
merge revision.

This is a no-op DDL migration; both chains' tables are independent
(comms_dead_letter / comms_provider_instances / comms_opt_outs /
agent_messaging_bindings on one side; editorial fields on
content/content_collections on the other). Pure schema convergence.

Per CLAUDE.md, future migrations should ALWAYS use --autogenerate to
avoid this situation. The c0mms* chain was hand-written from a worktree
that couldn't run autogenerate; this merge revision retroactively fixes
the chain.
"""
from typing import Sequence, Union

from alembic import op


revision: str = 'c0mms4mergeheads'
down_revision: Union[str, Sequence[str], None] = ('c0mms3binding', 'p1u2b3l4s5t')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """No-op: both branches' tables already exist; this revision just
    declares the convergence point."""
    pass


def downgrade() -> None:
    """No-op: alembic auto-handles the split when downgrading past."""
    pass
