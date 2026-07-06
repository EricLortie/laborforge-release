"""
Permission and access policy checking for community of communities.
"""

from modules.permissions.access_policy import (
    AccessPolicyChecker,
    PermissionSet,
    InteractionResult,
    VisibilityChecker,  # Backwards compatibility alias
)

__all__ = [
    "AccessPolicyChecker",
    "PermissionSet",
    "InteractionResult",
    "VisibilityChecker",  # Backwards compatibility
]
