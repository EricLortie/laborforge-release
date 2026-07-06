"""
MCP Roots Handler

Handles roots requests from MCP clients.
Exposes ecosystem storage paths as filesystem boundaries.
"""

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Dict, Any, List

logger = logging.getLogger(__name__)


@dataclass
class Root:
    """
    A filesystem root accessible to MCP servers.

    Attributes:
        uri: Root URI (file:// scheme)
        name: Human-readable name
        description: Optional description
    """
    uri: str
    name: str
    description: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert to MCP format."""
        result = {
            "uri": self.uri,
            "name": self.name,
        }
        if self.description:
            result["description"] = self.description
        return result


class RootsHandler:
    """
    Handles MCP roots requests.

    Roots define the filesystem locations that MCP servers can access.
    Each ecosystem has its own storage paths that are exposed as roots.

    Security:
    - Roots are restricted to ecosystem-specific directories
    - System directories are never exposed
    - Paths are validated before access

    Usage:
        handler = RootsHandler.get_default()

        # Get roots for an ecosystem
        roots = handler.list_roots(ecosystem_id=1)

        # Validate a path against roots
        is_valid = handler.validate_path("/storage/eco_1/documents/file.txt")
    """

    # Base storage path
    DEFAULT_STORAGE_PATH = "/app/storage"

    def __init__(self, storage_base: Optional[str] = None):
        """
        Initialize roots handler.

        Args:
            storage_base: Base path for storage (defaults to /app/storage)
        """
        self.storage_base = Path(storage_base or os.environ.get(
            "STORAGE_PATH",
            self.DEFAULT_STORAGE_PATH
        ))

        # System roots available to all ecosystems
        self._system_roots: List[Root] = []

        # Custom roots per ecosystem
        self._ecosystem_roots: Dict[int, List[Root]] = {}

    @classmethod
    def get_default(cls) -> "RootsHandler":
        """Get default roots handler."""
        return cls()

    def list_roots(
        self,
        ecosystem_id: Optional[int] = None,
    ) -> List[Root]:
        """
        List available roots.

        Args:
            ecosystem_id: Filter by ecosystem

        Returns:
            List of Root objects
        """
        roots = []

        # Add system roots
        roots.extend(self._system_roots)

        if ecosystem_id:
            # Add ecosystem-specific storage root
            eco_storage = self.storage_base / f"ecosystem_{ecosystem_id}"
            if eco_storage.exists():
                roots.append(Root(
                    uri=f"file://{eco_storage}",
                    name=f"Ecosystem {ecosystem_id} Storage",
                    description="Storage for ecosystem documents and files",
                ))

            # Add ecosystem uploads root
            eco_uploads = self.storage_base / f"uploads/ecosystem_{ecosystem_id}"
            if eco_uploads.exists():
                roots.append(Root(
                    uri=f"file://{eco_uploads}",
                    name=f"Ecosystem {ecosystem_id} Uploads",
                    description="Uploaded files for ecosystem",
                ))

            # Add custom ecosystem roots
            for root in self._ecosystem_roots.get(ecosystem_id, []):
                roots.append(root)

        return roots

    def add_root(
        self,
        ecosystem_id: int,
        path: str,
        name: str,
        description: Optional[str] = None,
    ) -> Root:
        """
        Add a custom root for an ecosystem.

        Args:
            ecosystem_id: Ecosystem ID
            path: Filesystem path
            name: Root name
            description: Optional description

        Returns:
            Created Root object

        Raises:
            ValueError: If path is not valid or secure
        """
        # Validate path is within storage
        path_obj = Path(path).resolve()
        if not str(path_obj).startswith(str(self.storage_base)):
            raise ValueError(f"Path must be within storage: {self.storage_base}")

        if not path_obj.exists():
            raise ValueError(f"Path does not exist: {path}")

        root = Root(
            uri=f"file://{path_obj}",
            name=name,
            description=description,
        )

        if ecosystem_id not in self._ecosystem_roots:
            self._ecosystem_roots[ecosystem_id] = []
        self._ecosystem_roots[ecosystem_id].append(root)

        logger.info(f"Added root '{name}' for ecosystem {ecosystem_id}: {path}")

        return root

    def remove_root(
        self,
        ecosystem_id: int,
        uri: str,
    ) -> bool:
        """
        Remove a custom root.

        Args:
            ecosystem_id: Ecosystem ID
            uri: Root URI to remove

        Returns:
            True if removed, False if not found
        """
        if ecosystem_id not in self._ecosystem_roots:
            return False

        before = len(self._ecosystem_roots[ecosystem_id])
        self._ecosystem_roots[ecosystem_id] = [
            r for r in self._ecosystem_roots[ecosystem_id]
            if r.uri != uri
        ]
        after = len(self._ecosystem_roots[ecosystem_id])

        return after < before

    def validate_path(
        self,
        path: str,
        ecosystem_id: Optional[int] = None,
    ) -> bool:
        """
        Validate that a path is within allowed roots.

        Args:
            path: Path to validate
            ecosystem_id: Ecosystem ID for validation

        Returns:
            True if path is valid and accessible
        """
        try:
            path_obj = Path(path).resolve()

            # Check against roots
            for root in self.list_roots(ecosystem_id):
                root_path = root.uri.replace("file://", "")
                if str(path_obj).startswith(root_path):
                    return True

            return False
        except Exception:
            return False

    def get_capabilities(self) -> Dict[str, Any]:
        """
        Get roots capabilities for capability negotiation.

        Returns:
            Roots capabilities dict
        """
        return {
            "roots": {
                "listChanged": True,  # Server will notify when roots change
            }
        }

    def notify_roots_changed(
        self,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Generate a roots/list_changed notification.

        Args:
            ecosystem_id: Affected ecosystem

        Returns:
            Notification dict for sending to clients
        """
        return {
            "method": "notifications/roots/list_changed",
            "params": {},
        }


# Singleton instance
_roots_handler: Optional[RootsHandler] = None


def get_roots_handler() -> RootsHandler:
    """Get the singleton roots handler instance."""
    global _roots_handler
    if _roots_handler is None:
        _roots_handler = RootsHandler.get_default()
    return _roots_handler
