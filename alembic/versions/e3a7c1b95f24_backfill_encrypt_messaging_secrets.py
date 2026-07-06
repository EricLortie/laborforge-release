"""backfill: encrypt existing messaging-provider bot tokens

Revision ID: e3a7c1b95f24
Revises: 97945b596309
Create Date: 2026-07-03 00:00:00.000000

Commit 53ce3b4 moved messaging-provider bot/auth tokens out of
``CommsProviderInstance.config`` (plaintext JSONB) into the encrypted
``UnifiedCredentialService`` store, but only migrated rows *lazily* on their
next create/update edit. Legacy rows that are never edited would keep their
token in plaintext indefinitely (the hydrate fallback keeps them WORKING but
unencrypted).

This one-shot data migration force-migrates every existing instance by calling
``migrate_instance_secrets`` (idempotent: a no-op on already-migrated rows and
on a freshly-seeded DB that used the new persist path). It is best-effort and
never fails the upgrade — a credential-store hiccup leaves the plaintext token
in place (still functional) for the next edit to migrate.
"""
from typing import Sequence, Union
import logging

from alembic import op
from sqlalchemy.orm import Session


# revision identifiers, used by Alembic.
revision: str = 'e3a7c1b95f24'
down_revision: Union[str, Sequence[str], None] = '97945b596309'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("alembic.backfill_messaging_secrets")


def upgrade() -> None:
    """Move any lingering plaintext messaging tokens into the encrypted store."""
    # App code is imported lazily so the migration degrades to a safe no-op if
    # run in a context where the modules or credential backend are unavailable.
    try:
        from modules.models import CommsProviderInstance
        from modules.services.messaging_provider_runtime import (
            migrate_instance_secrets,
        )
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning(
            "skip messaging-secret backfill (imports unavailable): %s", exc
        )
        return

    session = Session(bind=op.get_bind())
    migrated = 0
    try:
        instances = session.query(CommsProviderInstance).all()
        for inst in instances:
            try:
                if migrate_instance_secrets(session, inst):
                    session.commit()
                    migrated += 1
                else:
                    # Nothing to strip (already migrated / no secret fields).
                    session.rollback()
            except Exception as exc:  # never let one row fail the upgrade
                session.rollback()
                logger.warning(
                    "backfill: instance %s not migrated: %s",
                    getattr(inst, "id", "?"),
                    exc,
                )
        logger.info(
            "messaging-secret backfill complete: %s row(s) encrypted", migrated
        )
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("messaging-secret backfill skipped (query failed): %s", exc)
    finally:
        session.close()


def downgrade() -> None:
    """No-op: secrets stay in the encrypted store.

    The runtime resolves secrets from the encrypted store with a plaintext-config
    fallback, so there is nothing to reverse. We deliberately do NOT copy secrets
    back into plaintext config on downgrade.
    """
    pass
