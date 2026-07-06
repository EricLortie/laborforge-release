from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from modules.celery_app import celery_app
from modules.database import AdminSessionLocal
from modules.database_rls import rls_ecosystem_context
from modules.models import Ecosystem, LogEntry
from modules.services.vault_sync_service import VaultSyncService
from modules.tasks.base import AdminDatabaseTask

# =============================================================================
# Vault sync writes memories into agent_memories, which is RLS-protected.
# These tasks MUST run under laborforge_admin (BYPASSRLS) via AdminSessionLocal
# / AdminDatabaseTask. Previously they used plain SessionLocal (laborforge_app,
# no BYPASSRLS) and every scheduled sweep threw:
#     psycopg2.errors.InsufficientPrivilege: new row violates row-level
#     security policy for table "agent_memories"
# rls_ecosystem_context() sets the tenant scope but doesn't grant the role
# permission to write into RLS-protected tables from a non-bypass role.
# =============================================================================


def is_scheduled_sync_due(
    last_run_at: datetime | None,
    interval_minutes: int,
    *,
    now: datetime | None = None,
) -> bool:
    if interval_minutes <= 0:
        return False

    current_time = now or datetime.now(timezone.utc)
    if last_run_at is None:
        return True
    if last_run_at.tzinfo is None:
        last_run_at = last_run_at.replace(tzinfo=timezone.utc)

    return current_time >= last_run_at + timedelta(minutes=interval_minutes)


def get_last_successful_vault_sync(db, ecosystem_id: int) -> datetime | None:
    entry = (
        db.query(LogEntry)
        .filter(
            LogEntry.ecosystem_id == ecosystem_id,
            LogEntry.category == "knowledge_vault",
            LogEntry.operation_name == "knowledge_vault_sync",
            LogEntry.success.is_(True),
        )
        .order_by(LogEntry.timestamp.desc())
        .first()
    )
    return entry.timestamp if entry and entry.timestamp else None


@celery_app.task(
    base=AdminDatabaseTask,
    bind=True,
    name="modules.tasks.vault_sync_tasks.run_ecosystem_vault_sync",
)
def run_ecosystem_vault_sync(
    self,
    ecosystem_id: int,
    initiated_by_user_id: int | None = None,
    limit: int | None = None,
) -> Dict[str, Any]:
    # self.db comes from AdminDatabaseTask → AdminSessionLocal (BYPASSRLS),
    # so writes into agent_memories for any ecosystem succeed.
    with rls_ecosystem_context(ecosystem_id):
        service = VaultSyncService(self.db, ecosystem_id, initiated_by_user_id=initiated_by_user_id)
        return asyncio.run(service.sync_now(limit=limit))


@celery_app.task(
    base=AdminDatabaseTask,
    bind=True,
    name="modules.tasks.vault_sync_tasks.run_scheduled_vault_syncs",
)
def run_scheduled_vault_syncs(self) -> Dict[str, Any]:
    results: Dict[str, Any] = {"processed": 0, "ecosystems": []}
    ecosystems = self.db.query(Ecosystem).all()
    now = datetime.now(timezone.utc)
    for ecosystem in ecosystems:
        with rls_ecosystem_context(ecosystem.id):
            service = VaultSyncService(self.db, ecosystem.id)
            scheduled = ((service.config.get("sync", {}) or {}).get("scheduled", {}) or {})
            if not service.is_enabled() or not scheduled.get("enabled"):
                continue

            interval_minutes = int(scheduled.get("interval_minutes") or 60)
            last_run_at = get_last_successful_vault_sync(self.db, ecosystem.id)
            if not is_scheduled_sync_due(last_run_at, interval_minutes, now=now):
                continue

            summary = asyncio.run(service.sync_now())
        results["processed"] += 1
        results["ecosystems"].append(
            {
                "ecosystem_id": ecosystem.id,
                "status": summary.get("status"),
                "interval_minutes": interval_minutes,
                "last_run_at": last_run_at.isoformat() if last_run_at else None,
            }
        )
    return results
