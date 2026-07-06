"""
LaborForge Installer Package

DEPRECATION NOTICE (2026-03):
The Python installer/launcher has been replaced by the Go CLI.
Use `cli/laborforge` (or `cli/LaborForge.bat` on Windows) for all operations.

Legacy modules have been moved to _deprecated/ for reference.
See the Go CLI at cli/ for the current implementation.
"""

__version__ = "2.0.0"
__author__ = "LaborForge Team"
__description__ = "DEPRECATED - Use Go CLI instead (cli/laborforge)"

import warnings

warnings.warn(
    "The installer package is deprecated. Use the Go CLI (cli/laborforge) instead.",
    DeprecationWarning,
    stacklevel=2
)

__all__ = []
