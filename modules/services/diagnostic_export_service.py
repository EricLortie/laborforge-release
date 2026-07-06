"""
Diagnostic Export Service

Manages server-side storage of diagnostic exports for AI assistant analysis.

This service enables saving diagnostic reports (logs, config audits, MCP catalogs,
agent diagnostics) to the server filesystem with database tracking, retention
policies, and automatic cleanup.

Export Types:
- logs: Tenant log exports
- config_audit: System configuration audit reports
- mcp_catalog: MCP tool catalog exports
- agent_diagnostics: Agent health and status reports
- integrity: System integrity reports
"""

import logging
import os
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional, List, Dict, Any

from sqlalchemy.orm import Session

from modules.models import DiagnosticExport, Ecosystem


logger = logging.getLogger(__name__)

# Base directory for all diagnostic exports
EXPORTS_BASE_DIR = Path("logs/diagnostic_exports")

# Default retention period in days
DEFAULT_RETENTION_DAYS = 30

# Export type subdirectories
EXPORT_TYPE_DIRS = {
    "logs": "logs",
    "config_audit": "config_audit",
    "mcp_catalog": "mcp_catalog",
    "agent_diagnostics": "agent_diagnostics",
    "integrity": "integrity",
    "triage": "triage",
}


class DiagnosticExportService:
    """
    Service for managing diagnostic exports saved to the server filesystem.

    Provides centralized storage, listing, retrieval, and cleanup of
    diagnostic exports with database tracking.
    """

    def __init__(self, db: Session):
        self.db = db
        self._ensure_directories()

    def _ensure_directories(self) -> None:
        """Ensure all export directories exist."""
        for subdir in EXPORT_TYPE_DIRS.values():
            dir_path = EXPORTS_BASE_DIR / subdir
            dir_path.mkdir(parents=True, exist_ok=True)

    def _get_retention_days(self) -> int:
        """Get retention period from environment or use default."""
        try:
            return int(os.getenv("DIAGNOSTIC_EXPORT_RETENTION_DAYS", DEFAULT_RETENTION_DAYS))
        except (ValueError, TypeError):
            return DEFAULT_RETENTION_DAYS

    def _generate_filename(
        self,
        export_type: str,
        format: str,
        ecosystem_slug: Optional[str] = None,
        scope: str = "platform",
    ) -> str:
        """Generate a unique filename for the export."""
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

        if export_type == "logs" and ecosystem_slug:
            base = f"{ecosystem_slug}_{timestamp}"
        elif export_type == "integrity":
            base = f"integrity_{scope}_{timestamp}"
        else:
            base = f"{export_type}_{timestamp}"

        extension = "md" if format == "markdown" else "json"
        return f"{base}.{extension}"

    def save_export(
        self,
        export_type: str,
        format: str,
        content: str,
        scope: str = "platform",
        ecosystem_id: Optional[int] = None,
        user_id: Optional[int] = None,
        filters_applied: Optional[Dict[str, Any]] = None,
        summary: Optional[Dict[str, Any]] = None,
    ) -> DiagnosticExport:
        """
        Save a diagnostic export to the server filesystem and track in database.

        Args:
            export_type: Type of export (logs, config_audit, mcp_catalog, agent_diagnostics, integrity)
            format: Export format (markdown, json)
            content: The export content to save
            scope: Export scope (platform, ecosystem)
            ecosystem_id: Ecosystem ID if scope is 'ecosystem'
            user_id: ID of user who triggered the export
            filters_applied: Filters/parameters used to generate export
            summary: Summary statistics about the export

        Returns:
            DiagnosticExport: The created database record
        """
        # Validate export type
        if export_type not in EXPORT_TYPE_DIRS:
            raise ValueError(f"Invalid export_type: {export_type}. Must be one of {list(EXPORT_TYPE_DIRS.keys())}")

        # Get ecosystem slug if needed
        ecosystem_slug = None
        if ecosystem_id:
            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if ecosystem:
                ecosystem_slug = ecosystem.slug

        # Generate filename
        filename = self._generate_filename(export_type, format, ecosystem_slug, scope)

        # Determine file path
        subdir = EXPORT_TYPE_DIRS[export_type]
        relative_path = f"{subdir}/{filename}"
        full_path = EXPORTS_BASE_DIR / subdir / filename

        # Write file
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_text(content, encoding="utf-8")
        file_size = full_path.stat().st_size

        # Calculate expiration
        retention_days = self._get_retention_days()
        expires_at = datetime.now(timezone.utc) + timedelta(days=retention_days)

        # Create database record
        export_record = DiagnosticExport(
            export_type=export_type,
            format=format,
            scope=scope,
            ecosystem_id=ecosystem_id,
            filename=filename,
            file_path=relative_path,
            file_size_bytes=file_size,
            created_by_user_id=user_id,
            expires_at=expires_at,
            filters_applied=filters_applied or {},
            summary=summary or {},
        )

        self.db.add(export_record)
        self.db.commit()
        self.db.refresh(export_record)

        logger.info(
            f"Saved diagnostic export: type={export_type}, format={format}, "
            f"file={relative_path}, size={file_size} bytes, expires={expires_at.isoformat()}"
        )

        return export_record

    def list_exports(
        self,
        export_type: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> List[DiagnosticExport]:
        """
        List saved diagnostic exports.

        Args:
            export_type: Filter by export type
            ecosystem_id: Filter by ecosystem
            limit: Maximum number of results
            offset: Result offset for pagination

        Returns:
            List of DiagnosticExport records
        """
        query = self.db.query(DiagnosticExport)

        if export_type:
            query = query.filter(DiagnosticExport.export_type == export_type)

        if ecosystem_id is not None:
            query = query.filter(DiagnosticExport.ecosystem_id == ecosystem_id)

        query = query.order_by(DiagnosticExport.created_at.desc())
        query = query.offset(offset).limit(limit)

        return query.all()

    def get_export(self, export_id: int) -> Optional[DiagnosticExport]:
        """
        Get a single export record by ID.

        Args:
            export_id: The export ID

        Returns:
            DiagnosticExport or None if not found
        """
        return self.db.query(DiagnosticExport).filter(DiagnosticExport.id == export_id).first()

    def get_file_content(self, export_id: int) -> Optional[str]:
        """
        Read the file content for an export.

        Args:
            export_id: The export ID

        Returns:
            File content as string, or None if not found
        """
        export = self.get_export(export_id)
        if not export:
            return None

        full_path = EXPORTS_BASE_DIR / export.file_path
        if not full_path.exists():
            logger.warning(f"Export file not found: {full_path}")
            return None

        return full_path.read_text(encoding="utf-8")

    def get_file_path(self, export_id: int) -> Optional[Path]:
        """
        Get the full filesystem path for an export.

        Args:
            export_id: The export ID

        Returns:
            Full path to the file, or None if not found
        """
        export = self.get_export(export_id)
        if not export:
            return None

        full_path = EXPORTS_BASE_DIR / export.file_path
        if not full_path.exists():
            return None

        return full_path

    def delete_export(self, export_id: int) -> bool:
        """
        Delete an export (both database record and file).

        Args:
            export_id: The export ID

        Returns:
            True if deleted, False if not found
        """
        export = self.get_export(export_id)
        if not export:
            return False

        # Delete file
        full_path = EXPORTS_BASE_DIR / export.file_path
        if full_path.exists():
            try:
                full_path.unlink()
                logger.debug(f"Deleted export file: {full_path}")
            except Exception as e:
                logger.warning(f"Failed to delete export file {full_path}: {e}")

        # Delete database record
        self.db.delete(export)
        self.db.commit()

        logger.info(f"Deleted diagnostic export: id={export_id}, file={export.file_path}")
        return True

    def cleanup_expired(self, retention_days: Optional[int] = None) -> int:
        """
        Delete expired exports based on retention policy.

        Args:
            retention_days: Override retention period (uses env/default if not provided)

        Returns:
            Number of exports deleted
        """
        if retention_days is None:
            retention_days = self._get_retention_days()

        cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)

        # Find expired exports
        expired_exports = self.db.query(DiagnosticExport).filter(
            DiagnosticExport.expires_at <= datetime.now(timezone.utc)
        ).all()

        deleted_count = 0
        for export in expired_exports:
            # Delete file
            full_path = EXPORTS_BASE_DIR / export.file_path
            if full_path.exists():
                try:
                    full_path.unlink()
                except Exception as e:
                    logger.warning(f"Failed to delete expired export file {full_path}: {e}")

            # Delete database record
            self.db.delete(export)
            deleted_count += 1

        if deleted_count > 0:
            self.db.commit()
            logger.info(f"Cleaned up {deleted_count} expired diagnostic exports")

        return deleted_count

    def cleanup_orphaned_files(self) -> int:
        """
        Delete files in the exports directory that don't have database records.

        Returns:
            Number of orphaned files deleted
        """
        deleted_count = 0

        # Get all tracked file paths
        tracked_paths = set(
            export.file_path
            for export in self.db.query(DiagnosticExport.file_path).all()
        )

        # Scan directories for orphaned files
        for subdir in EXPORT_TYPE_DIRS.values():
            dir_path = EXPORTS_BASE_DIR / subdir
            if not dir_path.exists():
                continue

            for file_path in dir_path.iterdir():
                if file_path.is_file():
                    relative_path = f"{subdir}/{file_path.name}"
                    if relative_path not in tracked_paths:
                        try:
                            file_path.unlink()
                            deleted_count += 1
                            logger.debug(f"Deleted orphaned export file: {file_path}")
                        except Exception as e:
                            logger.warning(f"Failed to delete orphaned file {file_path}: {e}")

        if deleted_count > 0:
            logger.info(f"Cleaned up {deleted_count} orphaned export files")

        return deleted_count

    def get_storage_stats(self) -> Dict[str, Any]:
        """
        Get statistics about diagnostic export storage.

        Returns:
            Dict with storage statistics
        """
        from sqlalchemy import func

        total_count = self.db.query(DiagnosticExport).count()
        total_size = self.db.query(func.sum(DiagnosticExport.file_size_bytes)).scalar() or 0

        # Count by type
        by_type = {}
        for export_type in EXPORT_TYPE_DIRS.keys():
            count = self.db.query(DiagnosticExport).filter(
                DiagnosticExport.export_type == export_type
            ).count()
            size = self.db.query(func.sum(DiagnosticExport.file_size_bytes)).filter(
                DiagnosticExport.export_type == export_type
            ).scalar() or 0
            by_type[export_type] = {"count": count, "size_bytes": size}

        # Expired count
        expired_count = self.db.query(DiagnosticExport).filter(
            DiagnosticExport.expires_at <= datetime.now(timezone.utc)
        ).count()

        return {
            "total_count": total_count,
            "total_size_bytes": total_size,
            "by_type": by_type,
            "expired_count": expired_count,
            "retention_days": self._get_retention_days(),
            "base_directory": str(EXPORTS_BASE_DIR),
        }
