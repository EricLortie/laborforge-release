"""revoke UPDATE on log_entries from laborforge_app

Phase 6.5 audit-completeness hardening. Audit logs are append-only:
the request-path role (``laborforge_app``) may INSERT but must never
rewrite history.

The role currently has UPDATE on ``log_entries`` because the
``a1c7r8e5f9d2_ensure_rls_roles_exist`` migration grants
``SELECT, INSERT, UPDATE, DELETE`` on ALL TABLES in ``public``, and
log_entries inherits the broad grant. A compromised request path can
silently tamper with audit rows.

This migration revokes UPDATE on log_entries from the app role only.
The only legitimate write that mutates log_entries today is the GDPR
cascade in ``modules/services/memory_purge_service.py`` — that runs
under ``laborforge_admin`` (BYPASSRLS) per the memory-purge flow and
is unaffected by REVOKEs against the app role.

DELETE on log_entries against the app role is a separate documented
gap and is intentionally **out of scope** for this migration. See the
``test_app_role_lacks_delete_on_log_entries`` test which still
asserts ``can_delete is True`` as the documented-gap form.

Revision ID: aud1tappnd
Revises: 75fbe60778a6
Create Date: 2026-05-28 12:00:00.000000
"""
from __future__ import annotations

import os
from typing import Sequence, Union

from alembic import op


revision: str = 'aud1tappnd'
down_revision: Union[str, Sequence[str], None] = '75fbe60778a6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


APP_USER = os.getenv("LABORFORGE_APP_USER", "laborforge_app")


def upgrade() -> None:
    op.execute(f"REVOKE UPDATE ON log_entries FROM {APP_USER};")


def downgrade() -> None:
    op.execute(f"GRANT UPDATE ON log_entries TO {APP_USER};")
