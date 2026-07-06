"""revoke DELETE on log_entries from laborforge_app

Audit-completeness hardening — sibling to ``aud1tappnd`` (which revoked
UPDATE). Audit logs are append-only: the request-path role (``laborforge_app``)
may INSERT but must never rewrite OR delete history. ``aud1tappnd`` left DELETE
as a documented gap (``test_app_role_lacks_delete_on_log_entries`` asserted
``can_delete is True``); this migration closes it.

Legitimate deletes are unaffected: the ``prune_log_entries`` retention beat
task runs under ``laborforge_admin`` (``AdminDatabaseTask``), and the GDPR
cascade in ``memory_purge_service`` also runs under admin (BYPASSRLS). Only the
app/request-path role loses DELETE.

Revision ID: aud1tdelete1
Revises: obstraceid001
Create Date: 2026-06-18

"""
from __future__ import annotations

import os
from typing import Sequence, Union

from alembic import op


revision: str = 'aud1tdelete1'
down_revision: Union[str, Sequence[str], None] = 'obstraceid001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


APP_USER = os.getenv("LABORFORGE_APP_USER", "laborforge_app")


def upgrade() -> None:
    op.execute(f"REVOKE DELETE ON log_entries FROM {APP_USER};")


def downgrade() -> None:
    op.execute(f"GRANT DELETE ON log_entries TO {APP_USER};")
