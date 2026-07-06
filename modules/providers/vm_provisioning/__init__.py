"""
VM Provisioning Provider Package.

Provides abstract base class for VM providers and factory for creating providers.
Supports multiple backends: Docker (local), GCP, AWS.
"""

from modules.providers.vm_provisioning.base import (
    BaseVMProvider,
    VMSpec,
    VMInstance,
    VMTemplate,
    ProvisionConfig,
    ProvisionResult,
    BootstrapConfig,
)
from modules.providers.vm_provisioning.factory import (
    VMProviderFactory,
    register_provider,
    get_available_providers,
)

__all__ = [
    "BaseVMProvider",
    "VMSpec",
    "VMInstance",
    "VMTemplate",
    "ProvisionConfig",
    "ProvisionResult",
    "BootstrapConfig",
    "VMProviderFactory",
    "register_provider",
    "get_available_providers",
]
