"""
Import Path Resolver.

Provides centralized package-only path resolution for `imports/packages/...`.
"""

import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# Default imports directory (relative to project root)
DEFAULT_IMPORTS_DIR = Path("imports")


class ImportPathResolver:
    """
    Resolves import file paths for package-only imports.
    """

    def __init__(self, imports_dir: Optional[Path] = None):
        """
        Initialize the path resolver.

        Args:
            imports_dir: Path to imports directory. Defaults to 'imports/' in project root.
        """
        self._imports_dir = Path(imports_dir) if imports_dir else DEFAULT_IMPORTS_DIR
        self._format_type: Optional[str] = None
        self._base_path: Optional[Path] = None
        self._detect_format()

    def _detect_format(self):
        """Resolve the active package root."""
        from modules.yaml_importer import detect_import_format

        self._format_type, self._base_path = detect_import_format(self._imports_dir)
        logger.debug(f"ImportPathResolver using {self._format_type} format from {self._base_path}")

    @property
    def format_type(self) -> str:
        """Get the detected format type."""
        return self._format_type or "package"

    @property
    def base_path(self) -> Path:
        """Get the resolved package root."""
        return self._base_path or self._imports_dir

    @property
    def system_path(self) -> Path:
        """Get the path to the system/ directory."""
        return self.base_path / "system"

    @property
    def ecosystems_path(self) -> Path:
        """Get the path to the ecosystems/ directory."""
        return self.base_path / "ecosystems"

    def system_file(self, filename: str) -> Path:
        """
        Get the path to a system file.

        Args:
            filename: The filename (e.g., 'agent_template.yaml')

        Returns:
            Full path to the file
        """
        return self.system_path / filename

    def ecosystem_file(self, ecosystem_slug: str, filename: str) -> Path:
        """
        Get the path to an ecosystem-specific file.

        Args:
            ecosystem_slug: The ecosystem slug (e.g., 'admin')
            filename: The filename (e.g., 'content_categories.yaml')

        Returns:
            Full path to the file
        """
        return self.ecosystems_path / ecosystem_slug / filename

    def ecosystem_dir(self, ecosystem_slug: str) -> Path:
        """
        Get the path to an ecosystem directory.

        Args:
            ecosystem_slug: The ecosystem slug (e.g., 'admin')

        Returns:
            Full path to the ecosystem directory
        """
        return self.ecosystems_path / ecosystem_slug

    def documents_path(self, ecosystem_slug: str) -> Path:
        """
        Get the path to an ecosystem's documents directory.

        Args:
            ecosystem_slug: The ecosystem slug

        Returns:
            Full path to the documents directory
        """
        return self.ecosystems_path / ecosystem_slug / "documents"

    def exists(self, path: Path) -> bool:
        """Check if a path exists."""
        return path.exists()


# Singleton instance for global access
_resolver_instance: Optional[ImportPathResolver] = None


def get_import_paths(imports_dir: Optional[Path] = None) -> ImportPathResolver:
    """
    Get the global ImportPathResolver instance.

    This function provides a singleton-like access to the path resolver.
    On first call, it initializes the resolver. Subsequent calls return
    the same instance (unless imports_dir is explicitly provided).

    Args:
        imports_dir: Optional custom imports directory. If provided, creates
                    a new resolver instance.

    Returns:
        ImportPathResolver instance
    """
    global _resolver_instance

    if imports_dir is not None:
        # Custom path requested, create new instance
        return ImportPathResolver(imports_dir)

    if _resolver_instance is None:
        _resolver_instance = ImportPathResolver()

    return _resolver_instance


def reset_resolver():
    """Reset the global resolver instance. Useful for testing."""
    global _resolver_instance
    _resolver_instance = None


# Convenience functions for common operations
def get_system_file(filename: str) -> Path:
    """Get path to a system file."""
    return get_import_paths().system_file(filename)


def get_ecosystem_file(ecosystem_slug: str, filename: str) -> Path:
    """Get path to an ecosystem file."""
    return get_import_paths().ecosystem_file(ecosystem_slug, filename)


def get_system_path() -> Path:
    """Get path to system/ directory."""
    return get_import_paths().system_path


def get_ecosystems_path() -> Path:
    """Get path to ecosystems/ directory."""
    return get_import_paths().ecosystems_path


def get_packages_dir() -> Path:
    """Get path to the packages/ directory (imports/packages/)."""
    resolver = get_import_paths()
    return resolver.base_path.parent
