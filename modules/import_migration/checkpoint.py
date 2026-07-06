"""
Import Checkpoint Manager

Tracks import progress for resumable operations. Enables large imports
to be resumed if they fail mid-way, avoiding re-processing of already
imported records.

Checkpoint file structure:
{
    "import_id": "uuid",
    "started_at": "2024-01-15T12:00:00Z",
    "last_updated_at": "2024-01-15T12:05:00Z",
    "target_ecosystem_id": 1,
    "source_archive": "/path/to/archive.tar.gz",
    "status": "in_progress",
    "entities": {
        "conversations": {
            "total": 10000,
            "processed": 5000,
            "last_source_id": 5000,
            "last_line_number": 5000
        },
        "messages": {...},
        "memories": {...},
        ...
    },
    "id_mappings": {
        "conversation": {"1": 101, "2": 102, ...}
    }
}

Usage:
    checkpoint = CheckpointManager(checkpoint_path)

    # Check if resuming
    if checkpoint.can_resume("messages"):
        start_line = checkpoint.get_last_line("messages")

    # Update progress
    checkpoint.update_progress("messages", line_number=1000, source_id=500)

    # Save periodically
    checkpoint.save()
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


@dataclass
class EntityProgress:
    """Progress tracking for a single entity type."""
    total: int = 0
    processed: int = 0
    skipped: int = 0
    errors: int = 0
    last_source_id: Optional[int] = None
    last_line_number: int = 0
    completed: bool = False


class CheckpointManager:
    """
    Manages import checkpoints for resumable operations.

    Saves progress to a JSON file that can be used to resume
    an interrupted import without re-processing records.
    """

    CHECKPOINT_VERSION = "1.0"
    SAVE_INTERVAL = 1000  # Save checkpoint every N records

    def __init__(
        self,
        checkpoint_path: Path,
        import_id: Optional[str] = None,
        auto_save_interval: int = 1000,
    ):
        """
        Initialize checkpoint manager.

        Args:
            checkpoint_path: Path to checkpoint file
            import_id: Optional import ID (generated if not provided)
            auto_save_interval: Save checkpoint every N records
        """
        self.checkpoint_path = Path(checkpoint_path)
        self.auto_save_interval = auto_save_interval
        self._records_since_save = 0

        # Initialize or load checkpoint
        if self.checkpoint_path.exists():
            self._load()
        else:
            self._initialize(import_id)

    def _initialize(self, import_id: Optional[str] = None) -> None:
        """Initialize a new checkpoint."""
        self.data = {
            "version": self.CHECKPOINT_VERSION,
            "import_id": import_id or str(uuid.uuid4()),
            "started_at": datetime.now(timezone.utc).isoformat(),
            "last_updated_at": datetime.now(timezone.utc).isoformat(),
            "target_ecosystem_id": None,
            "source_archive": None,
            "status": "initialized",
            "entities": {},
            "id_mappings": {},
            "errors": [],
        }
        logger.info(f"Initialized new checkpoint: {self.data['import_id']}")

    def _load(self) -> None:
        """Load existing checkpoint from file."""
        try:
            with open(self.checkpoint_path, "r", encoding="utf-8") as f:
                self.data = json.load(f)
            logger.info(
                f"Loaded checkpoint: {self.data['import_id']} "
                f"(status: {self.data['status']})"
            )
        except Exception as e:
            logger.error(f"Failed to load checkpoint: {e}")
            raise

    def save(self) -> None:
        """Save checkpoint to file."""
        self.data["last_updated_at"] = datetime.now(timezone.utc).isoformat()

        # Write to temp file first, then rename (atomic)
        temp_path = self.checkpoint_path.with_suffix(".tmp")
        with open(temp_path, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=2, default=str)

        # Atomic rename
        os.replace(temp_path, self.checkpoint_path)
        self._records_since_save = 0
        logger.debug(f"Saved checkpoint to {self.checkpoint_path}")

    def maybe_save(self) -> None:
        """Save checkpoint if auto-save interval reached."""
        self._records_since_save += 1
        if self._records_since_save >= self.auto_save_interval:
            self.save()

    @property
    def import_id(self) -> str:
        """Get the import ID."""
        return self.data["import_id"]

    @property
    def status(self) -> str:
        """Get current status."""
        return self.data["status"]

    def set_metadata(
        self,
        target_ecosystem_id: int = None,
        source_archive: str = None,
    ) -> None:
        """Set import metadata."""
        if target_ecosystem_id is not None:
            self.data["target_ecosystem_id"] = target_ecosystem_id
        if source_archive is not None:
            self.data["source_archive"] = source_archive

    def set_status(self, status: str) -> None:
        """Set import status."""
        self.data["status"] = status
        self.save()

    def init_entity(self, entity_type: str, total: int = 0) -> None:
        """Initialize tracking for an entity type."""
        if entity_type not in self.data["entities"]:
            self.data["entities"][entity_type] = {
                "total": total,
                "processed": 0,
                "skipped": 0,
                "errors": 0,
                "last_source_id": None,
                "last_line_number": 0,
                "completed": False,
            }

    def get_entity_progress(self, entity_type: str) -> Optional[Dict[str, Any]]:
        """Get progress for an entity type."""
        return self.data["entities"].get(entity_type)

    def can_resume(self, entity_type: str) -> bool:
        """Check if we can resume import for this entity type."""
        progress = self.get_entity_progress(entity_type)
        if not progress:
            return False
        return progress["processed"] > 0 and not progress["completed"]

    def is_completed(self, entity_type: str) -> bool:
        """Check if entity type import is completed."""
        progress = self.get_entity_progress(entity_type)
        return progress and progress.get("completed", False)

    def get_resume_line(self, entity_type: str) -> int:
        """Get line number to resume from (0-indexed)."""
        progress = self.get_entity_progress(entity_type)
        if progress:
            return progress.get("last_line_number", 0)
        return 0

    def get_last_source_id(self, entity_type: str) -> Optional[int]:
        """Get the last successfully processed source ID."""
        progress = self.get_entity_progress(entity_type)
        if progress:
            return progress.get("last_source_id")
        return None

    def update_progress(
        self,
        entity_type: str,
        line_number: int,
        source_id: Optional[int] = None,
        processed: int = 1,
        skipped: int = 0,
        errors: int = 0,
    ) -> None:
        """Update progress for an entity type."""
        if entity_type not in self.data["entities"]:
            self.init_entity(entity_type)

        progress = self.data["entities"][entity_type]
        progress["processed"] += processed
        progress["skipped"] += skipped
        progress["errors"] += errors
        progress["last_line_number"] = line_number
        if source_id is not None:
            progress["last_source_id"] = source_id

        self.maybe_save()

    def mark_completed(self, entity_type: str) -> None:
        """Mark an entity type as completed."""
        if entity_type in self.data["entities"]:
            self.data["entities"][entity_type]["completed"] = True
            self.save()

    def register_id_mapping(
        self,
        entity_type: str,
        source_id: int,
        target_id: int,
    ) -> None:
        """Register an ID mapping for checkpoint restoration."""
        if entity_type not in self.data["id_mappings"]:
            self.data["id_mappings"][entity_type] = {}
        self.data["id_mappings"][entity_type][str(source_id)] = target_id

    def get_id_mappings(self, entity_type: str) -> Dict[int, int]:
        """Get all ID mappings for an entity type."""
        mappings = self.data["id_mappings"].get(entity_type, {})
        return {int(k): v for k, v in mappings.items()}

    def restore_id_mappings(self, id_mapper) -> None:
        """Restore ID mappings to an IDMapper instance."""
        for entity_type, mappings in self.data["id_mappings"].items():
            for source_id_str, target_id in mappings.items():
                id_mapper.register(entity_type, int(source_id_str), target_id)

        total = sum(len(m) for m in self.data["id_mappings"].values())
        logger.info(f"Restored {total} ID mappings from checkpoint")

    def add_error(self, entity_type: str, error: str, record_id: Any = None) -> None:
        """Record an error."""
        self.data["errors"].append({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "entity_type": entity_type,
            "record_id": record_id,
            "error": error,
        })
        # Keep only last 1000 errors
        if len(self.data["errors"]) > 1000:
            self.data["errors"] = self.data["errors"][-1000:]

    def get_summary(self) -> Dict[str, Any]:
        """Get checkpoint summary."""
        return {
            "import_id": self.import_id,
            "status": self.status,
            "started_at": self.data["started_at"],
            "last_updated_at": self.data["last_updated_at"],
            "target_ecosystem_id": self.data["target_ecosystem_id"],
            "entities": {
                k: {
                    "processed": v["processed"],
                    "skipped": v["skipped"],
                    "errors": v["errors"],
                    "completed": v["completed"],
                }
                for k, v in self.data["entities"].items()
            },
            "total_errors": len(self.data["errors"]),
        }

    def delete(self) -> None:
        """Delete the checkpoint file."""
        if self.checkpoint_path.exists():
            self.checkpoint_path.unlink()
            logger.info(f"Deleted checkpoint: {self.checkpoint_path}")


def get_checkpoint_path(import_dir: Path, import_id: str = None) -> Path:
    """Get the checkpoint file path for an import directory."""
    if import_id:
        return import_dir / f".checkpoint_{import_id}.json"
    return import_dir / ".checkpoint.json"


def find_existing_checkpoint(import_dir: Path) -> Optional[Path]:
    """Find an existing checkpoint file in the import directory."""
    import_dir = Path(import_dir)

    # Check for default checkpoint
    default_path = import_dir / ".checkpoint.json"
    if default_path.exists():
        return default_path

    # Check for any checkpoint file
    for path in import_dir.glob(".checkpoint_*.json"):
        return path

    return None
