"""
Automated Backup Tasks

Scheduled tasks for creating automated backups of ecosystem data.
Uses the ecosystem export service to create structured backups.

Scheduled:
- Daily backup at 2:30 AM UTC (all ecosystems, DATA profile)
- Weekly full backup on Sundays at 1:00 AM UTC (FULL profile)
- Monthly backup cleanup (retain 30 days of daily, 90 days of weekly)
"""
from __future__ import annotations

import logging
import os
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from celery import shared_task

logger = logging.getLogger(__name__)

# Backup configuration from environment (with sensible defaults)
BACKUP_DIR = Path(os.getenv("BACKUP_DIR", "/app/logs/backups"))
DAILY_RETENTION_DAYS = int(os.getenv("BACKUP_DAILY_RETENTION_DAYS", "30"))
WEEKLY_RETENTION_DAYS = int(os.getenv("BACKUP_WEEKLY_RETENTION_DAYS", "90"))
BACKUP_ENABLED = os.getenv("BACKUP_ENABLED", "true").lower() == "true"


@shared_task(
    name="modules.tasks.backup_tasks.daily_ecosystem_backup",
    bind=True,
    max_retries=3,
    default_retry_delay=300,
    time_limit=3600,  # 1 hour max
    soft_time_limit=3300,  # 55 minutes soft limit
)
def daily_ecosystem_backup(self) -> Dict[str, Any]:
    """
    Create daily backup of all ecosystems.

    Uses the DATA profile which includes runtime data without seed data.
    Backups are stored in /app/logs/backups/daily/YYYY-MM-DD/

    Returns:
        Dict with backup statistics and results
    """
    if not BACKUP_ENABLED:
        logger.info("Daily backup skipped: BACKUP_ENABLED=false")
        return {"skipped": True, "reason": "BACKUP_ENABLED=false"}

    from modules.database import SessionLocal
    from modules.export.ecosystem_export import (
        EcosystemExporter,
        ExportOptions,
        ExportProfile,
    )
    from modules.models import Ecosystem

    start_time = datetime.now(timezone.utc)
    date_str = start_time.strftime("%Y-%m-%d")
    backup_path = BACKUP_DIR / "daily" / date_str
    backup_path.mkdir(parents=True, exist_ok=True)

    results = {
        "backup_type": "daily",
        "date": date_str,
        "backup_path": str(backup_path),
        "ecosystems": [],
        "errors": [],
        "start_time": start_time.isoformat(),
    }

    db = SessionLocal()
    try:
        # Get all active ecosystems
        ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()  # noqa: E712

        logger.info(f"Starting daily backup for {len(ecosystems)} ecosystems")

        exporter = EcosystemExporter(
            db=db,
            profile=ExportProfile.DATA,
            options=ExportOptions(
                include_files=False,  # Skip large files for daily
                include_secrets=False,
                include_logs=True,
                include_analytics=True,
                compress=True,
            ),
            output_dir=str(backup_path),
        )

        for eco in ecosystems:
            try:
                result = exporter.export_ecosystem(eco.id)
                results["ecosystems"].append({
                    "ecosystem_id": eco.id,
                    "ecosystem_slug": eco.slug,
                    "success": result.success,
                    "export_path": result.export_path,
                    "statistics": {
                        "agents": result.statistics.agents,
                        "conversations": result.statistics.conversations,
                        "messages": result.statistics.messages,
                        "memories": result.statistics.memories,
                    },
                    "errors": result.errors,
                })

                if result.success:
                    logger.info(
                        f"Backed up ecosystem {eco.slug}: "
                        f"{result.statistics.conversations} conversations, "
                        f"{result.statistics.messages} messages"
                    )
                else:
                    logger.error(
                        f"Failed to backup ecosystem {eco.slug}: {result.errors}"
                    )

            except Exception as e:
                error_msg = f"Error backing up ecosystem {eco.slug}: {e}"
                logger.error(error_msg, exc_info=True)
                results["errors"].append(error_msg)

        # Calculate summary
        end_time = datetime.now(timezone.utc)
        results["end_time"] = end_time.isoformat()
        results["duration_seconds"] = (end_time - start_time).total_seconds()
        results["total_ecosystems"] = len(ecosystems)
        results["successful_ecosystems"] = sum(
            1 for eco in results["ecosystems"] if eco["success"]
        )

        logger.info(
            f"Daily backup complete: {results['successful_ecosystems']}/{results['total_ecosystems']} "
            f"ecosystems backed up in {results['duration_seconds']:.1f}s"
        )

        return results

    except Exception as e:
        logger.error(f"Daily backup failed: {e}", exc_info=True)
        results["errors"].append(str(e))
        raise self.retry(exc=e)

    finally:
        db.close()


@shared_task(
    name="modules.tasks.backup_tasks.weekly_full_backup",
    bind=True,
    max_retries=2,
    default_retry_delay=600,
    time_limit=7200,  # 2 hours max
    soft_time_limit=6900,  # 1h 55m soft limit
)
def weekly_full_backup(self) -> Dict[str, Any]:
    """
    Create weekly full backup of all ecosystems.

    Uses the FULL profile which includes everything including files.
    Backups are stored in /app/logs/backups/weekly/YYYY-WNN/

    Returns:
        Dict with backup statistics and results
    """
    if not BACKUP_ENABLED:
        logger.info("Weekly backup skipped: BACKUP_ENABLED=false")
        return {"skipped": True, "reason": "BACKUP_ENABLED=false"}

    from modules.database import SessionLocal
    from modules.export.ecosystem_export import (
        EcosystemExporter,
        ExportOptions,
        ExportProfile,
    )
    from modules.models import Ecosystem

    start_time = datetime.now(timezone.utc)
    year_week = start_time.strftime("%Y-W%W")
    backup_path = BACKUP_DIR / "weekly" / year_week
    backup_path.mkdir(parents=True, exist_ok=True)

    results = {
        "backup_type": "weekly_full",
        "year_week": year_week,
        "backup_path": str(backup_path),
        "ecosystems": [],
        "errors": [],
        "start_time": start_time.isoformat(),
    }

    db = SessionLocal()
    try:
        ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()  # noqa: E712

        logger.info(f"Starting weekly full backup for {len(ecosystems)} ecosystems")

        exporter = EcosystemExporter(
            db=db,
            profile=ExportProfile.FULL,
            options=ExportOptions(
                include_files=True,  # Include files for weekly
                include_secrets=False,  # Never backup secrets
                include_logs=True,
                include_analytics=True,
                include_version_history=True,
                compress=True,
            ),
            output_dir=str(backup_path),
        )

        for eco in ecosystems:
            try:
                result = exporter.export_ecosystem(eco.id)
                results["ecosystems"].append({
                    "ecosystem_id": eco.id,
                    "ecosystem_slug": eco.slug,
                    "success": result.success,
                    "export_path": result.export_path,
                    "size_bytes": result.statistics.total_size_bytes,
                    "errors": result.errors,
                })

                if result.success:
                    logger.info(
                        f"Full backup of ecosystem {eco.slug}: "
                        f"{result.statistics.total_size_bytes / 1024 / 1024:.1f} MB"
                    )

            except Exception as e:
                error_msg = f"Error in weekly backup of {eco.slug}: {e}"
                logger.error(error_msg, exc_info=True)
                results["errors"].append(error_msg)

        end_time = datetime.now(timezone.utc)
        results["end_time"] = end_time.isoformat()
        results["duration_seconds"] = (end_time - start_time).total_seconds()
        results["total_ecosystems"] = len(ecosystems)
        results["successful_ecosystems"] = sum(
            1 for eco in results["ecosystems"] if eco["success"]
        )

        logger.info(
            f"Weekly full backup complete: {results['successful_ecosystems']}/{results['total_ecosystems']} "
            f"ecosystems in {results['duration_seconds']:.1f}s"
        )

        return results

    except Exception as e:
        logger.error(f"Weekly backup failed: {e}", exc_info=True)
        raise self.retry(exc=e)

    finally:
        db.close()


@shared_task(
    name="modules.tasks.backup_tasks.cleanup_old_backups",
    time_limit=600,  # 10 minutes max
)
def cleanup_old_backups() -> Dict[str, Any]:
    """
    Clean up old backups based on retention policy.

    - Daily backups: retain DAILY_RETENTION_DAYS (default 30)
    - Weekly backups: retain WEEKLY_RETENTION_DAYS (default 90)

    Returns:
        Dict with cleanup statistics
    """
    if not BACKUP_ENABLED:
        return {"skipped": True, "reason": "BACKUP_ENABLED=false"}

    results = {
        "daily_deleted": 0,
        "weekly_deleted": 0,
        "space_freed_mb": 0.0,
        "errors": [],
    }

    now = datetime.now(timezone.utc)

    # Cleanup daily backups
    daily_path = BACKUP_DIR / "daily"
    if daily_path.exists():
        cutoff = now - timedelta(days=DAILY_RETENTION_DAYS)
        for dir_path in daily_path.iterdir():
            if dir_path.is_dir():
                try:
                    dir_date = datetime.strptime(dir_path.name, "%Y-%m-%d").replace(
                        tzinfo=timezone.utc
                    )
                    if dir_date < cutoff:
                        size = _get_dir_size(dir_path)
                        shutil.rmtree(dir_path)
                        results["daily_deleted"] += 1
                        results["space_freed_mb"] += size / 1024 / 1024
                        logger.info(f"Deleted old daily backup: {dir_path.name}")
                except (ValueError, OSError) as e:
                    results["errors"].append(f"Error processing {dir_path}: {e}")

    # Cleanup weekly backups
    weekly_path = BACKUP_DIR / "weekly"
    if weekly_path.exists():
        cutoff = now - timedelta(days=WEEKLY_RETENTION_DAYS)
        for dir_path in weekly_path.iterdir():
            if dir_path.is_dir():
                try:
                    # Parse year-week format (YYYY-WNN)
                    parts = dir_path.name.split("-W")
                    if len(parts) == 2:
                        year, week = int(parts[0]), int(parts[1])
                        # Convert to approximate date (Monday of that week)
                        dir_date = datetime.strptime(
                            f"{year}-W{week:02d}-1", "%G-W%V-%u"
                        ).replace(tzinfo=timezone.utc)
                        if dir_date < cutoff:
                            size = _get_dir_size(dir_path)
                            shutil.rmtree(dir_path)
                            results["weekly_deleted"] += 1
                            results["space_freed_mb"] += size / 1024 / 1024
                            logger.info(f"Deleted old weekly backup: {dir_path.name}")
                except (ValueError, OSError) as e:
                    results["errors"].append(f"Error processing {dir_path}: {e}")

    logger.info(
        f"Backup cleanup complete: {results['daily_deleted']} daily, "
        f"{results['weekly_deleted']} weekly deleted, "
        f"{results['space_freed_mb']:.1f} MB freed"
    )

    return results


def _get_dir_size(path: Path) -> int:
    """Get total size of directory in bytes."""
    total = 0
    try:
        for item in path.rglob("*"):
            if item.is_file():
                total += item.stat().st_size
    except OSError:
        pass
    return total
