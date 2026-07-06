"""
GitOps Sync Service.

Provides git repository synchronization for agent configurations.
Enables infrastructure-as-code patterns for agent management.

Usage:
    from modules.services.gitops_sync_service import GitOpsSyncService

    service = GitOpsSyncService(db, user_id=1)

    # Register a git source
    result = service.register_source(
        repo_url="https://github.com/org/agents.git",
        branch="main",
        path_pattern="agents/**/*.yaml",
        ecosystem_id=1,
    )

    # Sync from the source
    result = service.sync_source("my-agents-repo")
"""

import logging
import os
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from fnmatch import fnmatch
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml
from slugify import slugify
from sqlalchemy.orm import Session

from modules.models import GitSyncSource, GitSyncLog, Ecosystem

logger = logging.getLogger(__name__)


class GitOpsError(Exception):
    """Error during GitOps operation."""
    pass


class GitOpsSyncService:
    """
    Service for syncing agent configurations from git repositories.

    Supports:
    - Registering git sources with configurable sync policies
    - Manual and scheduled sync operations
    - Conflict detection and resolution
    - Detailed sync logging
    """

    def __init__(
        self,
        db: Session,
        user_id: Optional[int] = None,
    ):
        """
        Initialize the GitOps sync service.

        Args:
            db: SQLAlchemy database session
            user_id: User ID for audit trail
        """
        self.db = db
        self.user_id = user_id

    def register_source(
        self,
        repo_url: str,
        ecosystem_id: int,
        branch: str = "main",
        path_pattern: str = "agents/**/*.yaml",
        sync_policy: str = "manual",
        install_mode: str = "upsert",
        slug: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Register a git repository as an agent source.

        Args:
            repo_url: URL of the git repository
            ecosystem_id: Target ecosystem ID
            branch: Branch to sync from
            path_pattern: Glob pattern for agent YAML files
            sync_policy: "manual", "hourly", or "daily"
            install_mode: "create_only" or "upsert"
            slug: Optional custom slug

        Returns:
            Registration result
        """
        # Validate ecosystem exists
        ecosystem = self.db.query(Ecosystem).filter(
            Ecosystem.id == ecosystem_id
        ).first()
        if not ecosystem:
            return {
                "status": "error",
                "error": f"Ecosystem {ecosystem_id} not found",
            }

        # Generate slug if not provided
        if not slug:
            # Extract repo name from URL
            repo_name = repo_url.rstrip("/").split("/")[-1].replace(".git", "")
            slug = slugify(f"{ecosystem.slug}-{repo_name}")

        # Check for existing source with same slug
        existing = self.db.query(GitSyncSource).filter(
            GitSyncSource.slug == slug
        ).first()
        if existing:
            return {
                "status": "error",
                "error": f"Git source with slug '{slug}' already exists",
            }

        # Create source
        source = GitSyncSource(
            slug=slug,
            repo_url=repo_url,
            branch=branch,
            path_pattern=path_pattern,
            ecosystem_id=ecosystem_id,
            sync_policy=sync_policy,
            install_mode=install_mode,
            created_by_user_id=self.user_id,
        )

        self.db.add(source)
        self.db.commit()
        self.db.refresh(source)

        logger.info(f"Registered git source: {slug} -> {repo_url}")

        return {
            "status": "success",
            "source_id": source.id,
            "slug": source.slug,
        }

    def sync_source(
        self,
        source_slug: str,
        force: bool = False,
        trigger_type: str = "manual",
    ) -> Dict[str, Any]:
        """
        Sync agents from a registered git source.

        Args:
            source_slug: Slug of the registered source
            force: Force sync even if no changes detected
            trigger_type: How the sync was triggered

        Returns:
            Sync result
        """
        # Find source
        source = self.db.query(GitSyncSource).filter(
            GitSyncSource.slug == source_slug,
            GitSyncSource.is_active == True,
        ).first()

        if not source:
            return {
                "status": "error",
                "error": f"Git source '{source_slug}' not found or inactive",
            }

        # Create sync log
        sync_log = GitSyncLog(
            source_id=source.id,
            trigger_type=trigger_type,
            triggered_by_user_id=self.user_id,
            status="running",
            started_at=datetime.now(timezone.utc),
        )
        self.db.add(sync_log)
        self.db.commit()

        try:
            # Clone repository to temp directory
            with tempfile.TemporaryDirectory() as temp_dir:
                result = self._clone_and_sync(
                    source=source,
                    temp_dir=Path(temp_dir),
                    force=force,
                    sync_log=sync_log,
                )

            # Update source stats
            source.total_syncs += 1
            if result["status"] == "success":
                source.successful_syncs += 1
                source.last_sync_status = "success"
            else:
                source.last_sync_status = result["status"]
                source.last_sync_error = result.get("error")

            source.last_sync_at = datetime.now(timezone.utc)
            source.agents_created_total += result.get("agents_created", 0)
            source.agents_updated_total += result.get("agents_updated", 0)

            # Update sync log
            sync_log.status = result["status"]
            sync_log.completed_at = datetime.now(timezone.utc)
            sync_log.duration_seconds = (
                sync_log.completed_at - sync_log.started_at
            ).total_seconds()

            self.db.commit()

            return result

        except Exception as e:
            logger.error(f"Git sync failed for {source_slug}: {e}", exc_info=True)

            sync_log.status = "failed"
            sync_log.errors = [{"error": str(e)}]
            sync_log.completed_at = datetime.now(timezone.utc)

            source.last_sync_status = "failed"
            source.last_sync_error = str(e)
            source.total_syncs += 1

            self.db.commit()

            return {
                "status": "error",
                "error": str(e),
            }

    def _clone_and_sync(
        self,
        source: GitSyncSource,
        temp_dir: Path,
        force: bool,
        sync_log: GitSyncLog,
    ) -> Dict[str, Any]:
        """
        Clone repository and sync agents.

        Args:
            source: Git source to sync
            temp_dir: Temporary directory for clone
            force: Force sync even if no changes
            sync_log: Log record to update

        Returns:
            Sync result
        """
        # Clone repository (shallow clone for speed)
        clone_dir = temp_dir / "repo"

        try:
            subprocess.run(
                [
                    "git", "clone",
                    "--depth", "1",
                    "--branch", source.branch,
                    source.repo_url,
                    str(clone_dir),
                ],
                check=True,
                capture_output=True,
                timeout=120,
            )
        except subprocess.CalledProcessError as e:
            raise GitOpsError(f"Git clone failed: {e.stderr.decode()}")
        except subprocess.TimeoutExpired:
            raise GitOpsError("Git clone timed out")

        # Get current commit SHA
        try:
            sha_result = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=clone_dir,
                check=True,
                capture_output=True,
            )
            current_sha = sha_result.stdout.decode().strip()
        except subprocess.CalledProcessError:
            current_sha = None

        # Check if we need to sync
        if not force and current_sha and current_sha == source.last_sync_sha:
            return {
                "status": "success",
                "message": "No changes detected",
                "commit_sha": current_sha,
                "agents_created": 0,
                "agents_updated": 0,
            }

        # Update sync log with SHA
        sync_log.commit_sha = current_sha
        sync_log.previous_sha = source.last_sync_sha

        # Find matching YAML files
        yaml_files = self._find_yaml_files(clone_dir, source.path_pattern)

        if not yaml_files:
            return {
                "status": "success",
                "message": "No YAML files found matching pattern",
                "commit_sha": current_sha,
                "agents_created": 0,
                "agents_updated": 0,
            }

        # Process each YAML file
        agents_created = 0
        agents_updated = 0
        agents_skipped = 0
        agents_failed = 0
        errors = []
        files_processed = []

        from modules.services.package_manager_service import PackageManagerService, InstallMode
        from modules.services.entity_management.template_resolver import AgentTemplateResolver

        package_service = PackageManagerService(self.db, user_id=self.user_id)
        template_resolver = AgentTemplateResolver(templates_dir=clone_dir / "templates" / "agents")

        install_mode = (
            InstallMode.CREATE_ONLY if source.install_mode == "create_only"
            else InstallMode.UPSERT
        )

        for yaml_file in yaml_files:
            try:
                with open(yaml_file, "r", encoding="utf-8") as f:
                    agent_data = yaml.safe_load(f)

                if not isinstance(agent_data, dict):
                    continue

                # Skip abstract templates
                if agent_data.get("abstract"):
                    files_processed.append({
                        "file": str(yaml_file.relative_to(clone_dir)),
                        "status": "skipped",
                        "reason": "abstract template",
                    })
                    agents_skipped += 1
                    continue

                # Resolve template inheritance
                if "extends" in agent_data:
                    agent_data = template_resolver.resolve(agent_data)

                # Install via package service
                result = package_service.install_package(
                    path=str(yaml_file),
                    mode=install_mode,
                    dry_run=False,
                )

                if result.success:
                    if result.created > 0:
                        agents_created += result.created
                        files_processed.append({
                            "file": str(yaml_file.relative_to(clone_dir)),
                            "status": "created",
                        })
                    elif result.updated > 0:
                        agents_updated += result.updated
                        files_processed.append({
                            "file": str(yaml_file.relative_to(clone_dir)),
                            "status": "updated",
                        })
                    else:
                        agents_skipped += result.skipped
                        files_processed.append({
                            "file": str(yaml_file.relative_to(clone_dir)),
                            "status": "skipped",
                        })
                else:
                    agents_failed += 1
                    errors.extend(result.errors)
                    files_processed.append({
                        "file": str(yaml_file.relative_to(clone_dir)),
                        "status": "failed",
                        "errors": result.errors,
                    })

            except Exception as e:
                agents_failed += 1
                errors.append({
                    "file": str(yaml_file.relative_to(clone_dir)),
                    "error": str(e),
                })
                files_processed.append({
                    "file": str(yaml_file.relative_to(clone_dir)),
                    "status": "failed",
                    "error": str(e),
                })

        # Update sync log
        sync_log.agents_created = agents_created
        sync_log.agents_updated = agents_updated
        sync_log.agents_skipped = agents_skipped
        sync_log.agents_failed = agents_failed
        sync_log.files_processed = files_processed
        sync_log.errors = errors if errors else None

        # Update source SHA
        source.last_sync_sha = current_sha

        status = "success" if agents_failed == 0 else "partial"

        return {
            "status": status,
            "commit_sha": current_sha,
            "agents_created": agents_created,
            "agents_updated": agents_updated,
            "agents_skipped": agents_skipped,
            "agents_failed": agents_failed,
            "files_processed": len(files_processed),
            "errors": errors if errors else None,
        }

    def _find_yaml_files(self, clone_dir: Path, pattern: str) -> List[Path]:
        """
        Find YAML files matching pattern.

        Args:
            clone_dir: Repository directory
            pattern: Glob pattern

        Returns:
            List of matching file paths
        """
        yaml_files = []

        # Handle glob patterns
        for yaml_file in clone_dir.rglob("*.yaml"):
            # Convert to relative path for pattern matching
            rel_path = str(yaml_file.relative_to(clone_dir))

            # Check against pattern
            if fnmatch(rel_path, pattern):
                yaml_files.append(yaml_file)

        # Also check .yml extension
        for yaml_file in clone_dir.rglob("*.yml"):
            rel_path = str(yaml_file.relative_to(clone_dir))
            if fnmatch(rel_path, pattern.replace(".yaml", ".yml")):
                yaml_files.append(yaml_file)

        return yaml_files

    def list_sources(
        self,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List registered git sources.

        Args:
            ecosystem_id: Filter to specific ecosystem

        Returns:
            List of git sources
        """
        query = self.db.query(GitSyncSource)

        if ecosystem_id:
            query = query.filter(GitSyncSource.ecosystem_id == ecosystem_id)

        sources = query.all()

        sources_data = []
        for source in sources:
            sources_data.append({
                "id": source.id,
                "slug": source.slug,
                "repo_url": source.repo_url,
                "branch": source.branch,
                "path_pattern": source.path_pattern,
                "ecosystem_id": source.ecosystem_id,
                "sync_policy": source.sync_policy,
                "install_mode": source.install_mode,
                "is_active": source.is_active,
                "last_sync_at": source.last_sync_at.isoformat() if source.last_sync_at else None,
                "last_sync_status": source.last_sync_status,
                "total_syncs": source.total_syncs,
                "agents_created_total": source.agents_created_total,
                "agents_updated_total": source.agents_updated_total,
            })

        return {
            "status": "success",
            "sources": sources_data,
        }

    def delete_source(self, source_slug: str) -> Dict[str, Any]:
        """
        Delete a git source.

        Args:
            source_slug: Slug of source to delete

        Returns:
            Deletion result
        """
        source = self.db.query(GitSyncSource).filter(
            GitSyncSource.slug == source_slug
        ).first()

        if not source:
            return {
                "status": "error",
                "error": f"Git source '{source_slug}' not found",
            }

        self.db.delete(source)
        self.db.commit()

        return {
            "status": "success",
            "message": f"Deleted git source '{source_slug}'",
        }

    def get_sync_history(
        self,
        source_slug: str,
        limit: int = 20,
    ) -> Dict[str, Any]:
        """
        Get sync history for a source.

        Args:
            source_slug: Slug of the source
            limit: Maximum number of records

        Returns:
            Sync history
        """
        source = self.db.query(GitSyncSource).filter(
            GitSyncSource.slug == source_slug
        ).first()

        if not source:
            return {
                "status": "error",
                "error": f"Git source '{source_slug}' not found",
            }

        logs = self.db.query(GitSyncLog).filter(
            GitSyncLog.source_id == source.id
        ).order_by(GitSyncLog.created_at.desc()).limit(limit).all()

        history = []
        for log in logs:
            history.append({
                "id": log.id,
                "commit_sha": log.commit_sha,
                "status": log.status,
                "trigger_type": log.trigger_type,
                "agents_created": log.agents_created,
                "agents_updated": log.agents_updated,
                "agents_failed": log.agents_failed,
                "started_at": log.started_at.isoformat() if log.started_at else None,
                "duration_seconds": log.duration_seconds,
                "errors": log.errors,
            })

        return {
            "status": "success",
            "source_slug": source_slug,
            "history": history,
        }
