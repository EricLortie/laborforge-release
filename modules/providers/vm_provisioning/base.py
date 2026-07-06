"""
Base VM Provider Interface.

Abstract base class for all VM provisioning providers (Docker, GCP, AWS, etc.).
Follows the same patterns as other LaborForge providers.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional
import logging

logger = logging.getLogger(__name__)


@dataclass
class VMSpec:
    """Specification for a VM to be provisioned."""

    # Compute
    cpus: int = 2
    memory_gb: int = 4
    disk_gb: int = 20
    gpu_type: Optional[str] = None
    gpu_count: int = 0

    # Image
    base_image: str = "ubuntu-22.04"

    # Network
    public_ip: bool = False
    allowed_ports: List[int] = field(default_factory=lambda: [22, 80, 443])

    def to_dict(self) -> Dict[str, Any]:
        return {
            "cpus": self.cpus,
            "memory_gb": self.memory_gb,
            "disk_gb": self.disk_gb,
            "gpu_type": self.gpu_type,
            "gpu_count": self.gpu_count,
            "base_image": self.base_image,
            "public_ip": self.public_ip,
            "allowed_ports": self.allowed_ports,
        }


@dataclass
class BootstrapConfig:
    """Configuration for VM bootstrap and platform connection."""

    platform_url: str
    bootstrap_token: str
    ecosystem_slug: str

    # Computer control settings
    control_mode: str = "supervised"  # supervised, auto_approve, per_action
    allowed_agents: List[str] = field(default_factory=list)
    allowed_actions: List[str] = field(
        default_factory=lambda: ["screenshot", "click", "type", "scroll"]
    )

    # Additional setup
    install_packages: List[str] = field(default_factory=list)
    run_scripts: List[str] = field(default_factory=list)
    inject_secrets: Dict[str, str] = field(default_factory=dict)  # Secret refs, not values


@dataclass
class ProvisionConfig:
    """Full configuration for provisioning a VM."""

    # Identity
    name: str
    ecosystem_id: int
    requested_by: str  # "agent:slug" or "user:id"

    # Template or custom spec
    template_id: Optional[str] = None
    custom_spec: Optional[VMSpec] = None

    # Bootstrap
    bootstrap: Optional[BootstrapConfig] = None

    # Lifecycle
    max_lifetime_seconds: Optional[int] = None
    idle_timeout_seconds: Optional[int] = None

    # Budget
    max_cost_usd: Optional[float] = None

    # Labels
    labels: Dict[str, str] = field(default_factory=dict)


@dataclass
class VMInstance:
    """Represents a provisioned VM instance."""

    instance_id: str
    name: str
    provider: str
    status: str  # provisioning, ready, running, stopped, error, terminated

    # Spec
    cpus: int = 2
    memory_gb: int = 4
    disk_gb: int = 20
    gpu_type: Optional[str] = None
    region: Optional[str] = None
    base_image: Optional[str] = None

    # Network
    public_ip: Optional[str] = None
    private_ip: Optional[str] = None

    # Computer control
    control_session_id: Optional[str] = None

    # Cost
    hourly_cost_usd: float = 0.0

    # Timestamps
    created_at: Optional[datetime] = None
    ready_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None

    # Provider-specific data
    provider_metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "instance_id": self.instance_id,
            "name": self.name,
            "provider": self.provider,
            "status": self.status,
            "cpus": self.cpus,
            "memory_gb": self.memory_gb,
            "disk_gb": self.disk_gb,
            "gpu_type": self.gpu_type,
            "region": self.region,
            "public_ip": self.public_ip,
            "private_ip": self.private_ip,
            "control_session_id": self.control_session_id,
            "hourly_cost_usd": self.hourly_cost_usd,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "ready_at": self.ready_at.isoformat() if self.ready_at else None,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
        }


@dataclass
class ProvisionResult:
    """Result of a provision operation."""

    success: bool
    instance: Optional[VMInstance] = None
    error: Optional[str] = None
    task_id: Optional[str] = None  # For async provisioning


@dataclass
class VMTemplate:
    """Pre-configured VM template."""

    id: str
    name: str
    description: str
    category: str  # dev, browser, ml, testing

    # Spec
    spec: VMSpec

    # Pre-installed software
    pre_installed: List[str] = field(default_factory=list)

    # Provider availability
    providers: List[str] = field(default_factory=list)

    # Cost estimates
    hourly_cost_usd: Dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "spec": self.spec.to_dict(),
            "pre_installed": self.pre_installed,
            "providers": self.providers,
            "hourly_cost_usd": self.hourly_cost_usd,
        }


class BaseVMProvider(ABC):
    """
    Abstract base class for VM provisioning providers.

    Subclasses implement provider-specific logic for Docker, GCP, AWS, etc.
    """

    PROVIDER_ID: str = "base"
    DISPLAY_NAME: str = "Base Provider"
    SUPPORTS_GPU: bool = False
    SUPPORTS_SNAPSHOTS: bool = False

    def __init__(self, ecosystem_id: int, config: Optional[Dict[str, Any]] = None):
        """
        Initialize the VM provider.

        Args:
            ecosystem_id: Ecosystem for multi-tenant isolation
            config: Provider-specific configuration
        """
        self.ecosystem_id = ecosystem_id
        self.config = config or {}
        self._initialized = False
        self._initialize()
        self._initialized = True

    @abstractmethod
    def _initialize(self) -> None:
        """Initialize provider connection and credentials."""
        pass

    @abstractmethod
    async def create_instance(
        self, config: ProvisionConfig
    ) -> ProvisionResult:
        """
        Create a new VM instance.

        Args:
            config: Full provisioning configuration

        Returns:
            ProvisionResult with instance details or error
        """
        pass

    @abstractmethod
    async def get_instance(self, instance_id: str) -> Optional[VMInstance]:
        """
        Get details about a specific VM.

        Args:
            instance_id: Provider-assigned instance ID

        Returns:
            VMInstance or None if not found
        """
        pass

    @abstractmethod
    async def list_instances(
        self, status_filter: Optional[str] = None
    ) -> List[VMInstance]:
        """
        List all VMs in this ecosystem.

        Args:
            status_filter: Optional status to filter by

        Returns:
            List of VMInstance objects
        """
        pass

    @abstractmethod
    async def stop_instance(self, instance_id: str) -> bool:
        """
        Stop a running VM (preserves state).

        Args:
            instance_id: Instance to stop

        Returns:
            True if successful
        """
        pass

    @abstractmethod
    async def start_instance(self, instance_id: str) -> bool:
        """
        Start a stopped VM.

        Args:
            instance_id: Instance to start

        Returns:
            True if successful
        """
        pass

    @abstractmethod
    async def terminate_instance(self, instance_id: str) -> bool:
        """
        Terminate and delete a VM permanently.

        Args:
            instance_id: Instance to terminate

        Returns:
            True if successful
        """
        pass

    async def create_snapshot(
        self, instance_id: str, name: str
    ) -> Optional[str]:
        """
        Create a snapshot of a VM (if supported).

        Args:
            instance_id: Instance to snapshot
            name: Snapshot name

        Returns:
            Snapshot ID or None if not supported
        """
        if not self.SUPPORTS_SNAPSHOTS:
            logger.warning(f"Provider {self.PROVIDER_ID} does not support snapshots")
            return None
        raise NotImplementedError("Snapshot support not implemented")

    async def restore_snapshot(
        self, snapshot_id: str, new_name: str
    ) -> Optional[ProvisionResult]:
        """
        Restore a VM from a snapshot.

        Args:
            snapshot_id: Snapshot to restore
            new_name: Name for the new VM

        Returns:
            ProvisionResult or None if not supported
        """
        if not self.SUPPORTS_SNAPSHOTS:
            logger.warning(f"Provider {self.PROVIDER_ID} does not support snapshots")
            return None
        raise NotImplementedError("Snapshot support not implemented")

    async def estimate_cost(
        self, config: ProvisionConfig, hours: float = 1.0
    ) -> float:
        """
        Estimate cost for running a VM.

        Args:
            config: VM configuration
            hours: Number of hours to estimate

        Returns:
            Estimated cost in USD
        """
        # Default implementation returns 0 (free local providers)
        return 0.0

    def get_templates(self) -> List[VMTemplate]:
        """
        Get available templates for this provider.

        Returns:
            List of VMTemplate objects
        """
        return []

    def _get_credentials(self, credential_key: str) -> Optional[str]:
        """
        Get credentials via UnifiedCredentialService.

        Uses cascading config: ecosystem -> admin -> system.
        """
        try:
            from modules.services.credential_service import UnifiedCredentialService
            from modules.database import SessionLocal

            db = SessionLocal()
            try:
                cred_service = UnifiedCredentialService(db, self.ecosystem_id)
                creds = cred_service.get_provider_credentials(credential_key)

                if creds.is_configured and creds.api_key:
                    return creds.api_key
                return None
            finally:
                db.close()
        except Exception as e:
            logger.warning(f"Failed to get credentials for {credential_key}: {e}")
            return None

    def _get_setting(self, key: str, default: Any = None) -> Any:
        """
        Get setting via cascading config.

        Checks: config dict -> ecosystem settings -> admin settings -> default
        """
        if key in self.config:
            return self.config[key]

        try:
            from modules.cascading_config import CascadingConfigManager
            from modules.database import SessionLocal

            db = SessionLocal()
            try:
                config_manager = CascadingConfigManager(db)
                settings = config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
                vm_settings = settings.get("vm_provisioning", {})
                return vm_settings.get(key, default)
            finally:
                db.close()
        except Exception as e:
            logger.warning(f"Failed to get setting {key}: {e}")
            return default
