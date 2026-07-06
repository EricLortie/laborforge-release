"""
Reset System Package

DEPRECATION NOTICE (2026-03):
The Python reset orchestrator has been replaced by the Go CLI.
Use `cli/laborforge` (or `cli/LaborForge.bat` on Windows) for all reset operations.

The only active component is reset_artifacts.py, which is called by the Go CLI
to write reset summary files after a successful reset.

Legacy modules have been moved to _deprecated/ for reference.
"""

# Only reset_artifacts is actively used by the Go CLI
from .reset_artifacts import write_reset_artifacts

__version__ = "2.0.0"
__all__ = ["write_reset_artifacts"]

# For backwards compatibility, attempt to import deprecated modules
# This allows any remaining code that imports these to still work
# while we transition fully to the Go CLI
try:
    from ._deprecated.reset_config import ResetConfig
    from ._deprecated.exceptions import (
        ResetError,
        DockerError,
        DatabaseError,
        HealthCheckError,
        SeedingError,
        ConfigurationError
    )
    from ._deprecated.docker_manager import DockerManager
    from ._deprecated.database_manager import DatabaseManager
    from ._deprecated.health_monitor import HealthMonitor
    from ._deprecated.seed_manager import SeedManager
    from ._deprecated.reset_orchestrator import ResetOrchestrator

    __all__.extend([
        "ResetConfig",
        "ResetError",
        "DockerError",
        "DatabaseError",
        "HealthCheckError",
        "SeedingError",
        "ConfigurationError",
        "DockerManager",
        "DatabaseManager",
        "HealthMonitor",
        "SeedManager",
        "ResetOrchestrator"
    ])
except ImportError:
    # Deprecated modules not available (expected in production)
    pass
