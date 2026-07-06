"""
VM Provisioning MCP Server.

Enables agents to provision and manage VMs for compute tasks.
Supports Docker (local, free) and cloud providers (GCP, AWS).

Security:
- Platform ecosystems only (is_platform=True)
- Quota enforcement
- Approval required for cloud providers
- Input validation on all parameters
- Resource limits enforced
"""

import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)

# Input validation constants
MAX_VM_NAME_LENGTH = 64
MAX_PURPOSE_LENGTH = 500
MAX_CPUS = 16  # Maximum CPUs allowed
MAX_MEMORY_GB = 64  # Maximum memory allowed
MAX_LIFETIME_HOURS = 168  # 1 week maximum
MIN_LIFETIME_HOURS = 0.25  # 15 minutes minimum
VALID_PROVIDERS = {"docker", "gcp", "aws"}
VALID_CONTROL_MODES = {"supervised", "auto_approve", "per_action"}
VALID_CATEGORIES = {"dev", "browser", "ml", "testing"}

# Name validation: alphanumeric, hyphens, underscores only
VM_NAME_PATTERN = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9_-]*$')

# Valid VM statuses for filtering
VALID_VM_STATUSES = {"provisioning", "running", "stopped", "terminated", "ready", "error"}

# Instance ID validation
MAX_INSTANCE_ID_LENGTH = 128
INSTANCE_ID_PATTERN = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9_\-:.]*$')


class VMProvisioningServer(BaseMCPServer):
    """
    VM Provisioning MCP Server implementation.

    Provides tools for VM lifecycle management:
    - List available templates and providers
    - Request VM provisioning
    - Monitor VM status
    - Terminate VMs
    """

    SERVER_NAME = "vm-provisioning-mcp-server"
    SERVER_VERSION = "1.0.0"

    def _check_platform_ecosystem(self, ecosystem_id: int) -> Optional[Dict[str, Any]]:
        """Check if ecosystem is a platform ecosystem (allowed for VM provisioning)."""
        from modules.database import SessionLocal
        from modules.models import Ecosystem

        db = SessionLocal()
        try:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not ecosystem:
                return {"status": "error", "error": "Ecosystem not found"}

            if not ecosystem.is_platform:
                return {
                    "status": "error",
                    "error": "VM provisioning is only available for platform ecosystems. "
                             "Contact an administrator to enable this capability."
                }

            return None  # No error
        finally:
            db.close()

    def _validate_vm_name(self, name: str) -> Optional[str]:
        """Validate VM name. Returns error message or None if valid."""
        if not name:
            return "VM name is required"
        if len(name) > MAX_VM_NAME_LENGTH:
            return f"VM name exceeds maximum length ({MAX_VM_NAME_LENGTH} chars)"
        if not VM_NAME_PATTERN.match(name):
            return "VM name must start with alphanumeric and contain only letters, numbers, hyphens, underscores"
        return None

    def _validate_vm_request(
        self,
        name: str,
        provider: Optional[str],
        cpus: Optional[int],
        memory_gb: Optional[int],
        max_lifetime_hours: Optional[float],
        control_mode: Optional[str],
        purpose: Optional[str],
    ) -> Optional[Dict[str, Any]]:
        """
        Validate VM request parameters.

        Returns error dict if validation fails, None if valid.
        """
        errors = []

        # Validate name
        name_error = self._validate_vm_name(name)
        if name_error:
            errors.append(name_error)

        # Validate provider
        if provider and provider not in VALID_PROVIDERS:
            errors.append(f"Invalid provider '{provider}'. Valid: {VALID_PROVIDERS}")

        # Validate CPUs
        if cpus is not None:
            if not isinstance(cpus, int) or cpus < 1:
                errors.append("cpus must be a positive integer")
            elif cpus > MAX_CPUS:
                errors.append(f"cpus exceeds maximum ({MAX_CPUS})")

        # Validate memory
        if memory_gb is not None:
            if not isinstance(memory_gb, int) or memory_gb < 1:
                errors.append("memory_gb must be a positive integer")
            elif memory_gb > MAX_MEMORY_GB:
                errors.append(f"memory_gb exceeds maximum ({MAX_MEMORY_GB}GB)")

        # Validate lifetime
        if max_lifetime_hours is not None:
            if max_lifetime_hours < MIN_LIFETIME_HOURS:
                errors.append(f"max_lifetime_hours must be at least {MIN_LIFETIME_HOURS}h")
            elif max_lifetime_hours > MAX_LIFETIME_HOURS:
                errors.append(f"max_lifetime_hours exceeds maximum ({MAX_LIFETIME_HOURS}h / 1 week)")

        # Validate control mode
        if control_mode and control_mode not in VALID_CONTROL_MODES:
            errors.append(f"Invalid control_mode '{control_mode}'. Valid: {VALID_CONTROL_MODES}")

        # Validate purpose
        if purpose and len(purpose) > MAX_PURPOSE_LENGTH:
            errors.append(f"purpose exceeds maximum length ({MAX_PURPOSE_LENGTH} chars)")

        if errors:
            return {"status": "error", "error": "; ".join(errors)}

        return None

    def _validate_instance_id(self, instance_id: str) -> Optional[str]:
        """Validate instance ID. Returns error message or None if valid."""
        if not instance_id:
            return None  # Optional field
        if len(instance_id) > MAX_INSTANCE_ID_LENGTH:
            return f"instance_id exceeds maximum length ({MAX_INSTANCE_ID_LENGTH} chars)"
        if not INSTANCE_ID_PATTERN.match(instance_id):
            return "instance_id contains invalid characters"
        return None

    def _validate_status_filter(self, status: str) -> Optional[str]:
        """Validate status filter. Returns error message or None if valid."""
        if not status:
            return None  # Optional field
        if status not in VALID_VM_STATUSES:
            return f"Invalid status '{status}'. Valid: {VALID_VM_STATUSES}"
        return None

    @mcp_tool(
        name="list_vm_templates",
        title="List VM Templates",
        description="List available VM templates for provisioning. Templates are pre-configured VM specs optimized for different use cases.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _list_vm_templates(
        self,
        category: Optional[str] = None,
        provider: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List available VM templates.

        Args:
            category: Filter by category (dev, browser, ml, testing)
            provider: Filter by provider (docker, gcp, aws)
            ecosystem_id: Ecosystem context
            agent_id: Requesting agent

        Returns:
            List of available VM templates
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        # Validate filter parameters
        if category and category not in VALID_CATEGORIES:
            return {
                "status": "error",
                "error": f"Invalid category '{category}'. Valid: {VALID_CATEGORIES}"
            }
        if provider and provider not in VALID_PROVIDERS:
            return {
                "status": "error",
                "error": f"Invalid provider '{provider}'. Valid: {VALID_PROVIDERS}"
            }

        # Check platform ecosystem
        error = self._check_platform_ecosystem(ecosystem_id)
        if error:
            return error

        from modules.providers.vm_provisioning import VMProviderFactory, get_available_providers

        try:
            templates = []
            providers = get_available_providers()

            for provider_id, provider_info in providers.items():
                if provider and provider_id != provider:
                    continue

                try:
                    prov = VMProviderFactory.get_provider(provider_id, ecosystem_id)
                    for template in prov.get_templates():
                        if category and template.category != category:
                            continue
                        templates.append(template.to_dict())
                except Exception as e:
                    logger.debug(f"Could not get templates from {provider_id}: {e}")

            return {
                "status": "success",
                "templates": templates,
                "available_providers": list(providers.keys()),
                "categories": ["dev", "browser", "ml", "testing"],
            }

        except Exception as e:
            logger.error(f"Failed to list VM templates: {e}")
            return {"status": "error", "error": str(e)}

    @mcp_tool(
        name="list_vm_providers",
        title="List VM Providers",
        description="List available VM providers and their capabilities. Docker is local and free, cloud providers require credentials.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _list_vm_providers(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List available VM providers.

        Args:
            ecosystem_id: Ecosystem context
            agent_id: Requesting agent

        Returns:
            List of available providers with capabilities
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        # Check platform ecosystem
        error = self._check_platform_ecosystem(ecosystem_id)
        if error:
            return error

        from modules.providers.vm_provisioning import get_available_providers

        providers = get_available_providers()

        return {
            "status": "success",
            "providers": providers,
            "recommended": "docker",  # Docker is free and local
        }

    @mcp_tool(
        name="get_vm_quota_status",
        title="Get VM Quota Status",
        description="Check current VM quota usage and remaining limits. Shows concurrent VMs, monthly hours, and costs.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_vm_quota_status(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get current VM quota status.

        Args:
            ecosystem_id: Ecosystem context
            agent_id: Optional agent to get specific limits

        Returns:
            Current usage and remaining quota
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        # Check platform ecosystem
        error = self._check_platform_ecosystem(ecosystem_id)
        if error:
            return error

        from modules.database import SessionLocal
        from modules.services.vm_quota_service import VMQuotaService

        db = SessionLocal()
        try:
            service = VMQuotaService(db, ecosystem_id)
            status = service.get_quota_status(agent_id)

            return {
                "status": "success",
                "quota": {
                    "current_concurrent_vms": status.current_concurrent_vms,
                    "monthly_vm_hours_used": status.monthly_vm_hours_used,
                    "monthly_cost_incurred": status.monthly_cost_incurred,
                    "monthly_vms_provisioned": status.monthly_vms_provisioned,
                    "limits": {
                        "max_concurrent_vms": status.limits.max_concurrent_vms,
                        "max_monthly_vm_hours": status.limits.max_monthly_vm_hours,
                        "max_monthly_cost_usd": status.limits.max_monthly_cost_usd,
                    },
                    "remaining": {
                        "concurrent_vms": status.concurrent_vms_remaining,
                        "monthly_hours": status.monthly_hours_remaining,
                        "monthly_cost": status.monthly_cost_remaining,
                    },
                    "at_limit": status.at_limit,
                    "warnings": status.warnings,
                },
            }
        finally:
            db.close()

    @mcp_tool(
        name="request_vm",
        title="Request VM",
        description="Request a new VM for compute tasks. Uses templates or custom specs. Docker VMs are instant and free.",
        estimated_duration=DurationEstimate.MODERATE,
        destructive=False,
    )
    async def _request_vm(
        self,
        name: str,
        template_id: Optional[str] = None,
        provider: Optional[str] = None,
        purpose: Optional[str] = None,
        cpus: Optional[int] = None,
        memory_gb: Optional[int] = None,
        max_lifetime_hours: Optional[float] = None,
        control_mode: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Request a new VM.

        Args:
            name: Human-readable name for the VM
            template_id: Template to use (e.g., "dev-python", "browser-ubuntu")
            provider: Provider to use (docker, gcp, aws). Default: docker
            purpose: Description of what the VM will be used for
            cpus: Custom CPU count (if not using template)
            memory_gb: Custom memory GB (if not using template)
            max_lifetime_hours: Maximum hours before auto-termination
            control_mode: Computer control mode (supervised, auto_approve, per_action)
            ecosystem_id: Ecosystem context
            agent_id: Requesting agent

        Returns:
            VM provisioning result with instance details
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        # Comprehensive input validation
        validation_error = self._validate_vm_request(
            name=name,
            provider=provider,
            cpus=cpus,
            memory_gb=memory_gb,
            max_lifetime_hours=max_lifetime_hours,
            control_mode=control_mode,
            purpose=purpose,
        )
        if validation_error:
            logger.warning(f"VM request validation failed: {validation_error}")
            return validation_error

        # Check platform ecosystem
        error = self._check_platform_ecosystem(ecosystem_id)
        if error:
            return error

        from modules.database import SessionLocal
        from modules.models import Agent, VMInstance as VMInstanceModel
        from modules.providers.vm_provisioning import (
            VMProviderFactory,
            ProvisionConfig,
            VMSpec,
        )
        from modules.services.vm_quota_service import VMQuotaService
        from modules.services.vm_bootstrap_service import VMBootstrapService
        from modules.services.vm_analytics_service import VMAnalyticsService
        import time

        provider = provider or "docker"
        db = SessionLocal()
        provision_start_time = time.time()
        analytics_usage_id = None
        try:
            # Get requesting agent info
            requested_by = f"agent:{agent_id}" if agent_id else "system"
            if agent_id:
                agent = db.query(Agent).filter(Agent.id == agent_id).first()
                if agent:
                    requested_by = f"agent:{agent.slug}"

            # Check quota
            quota_service = VMQuotaService(db, ecosystem_id)
            quota_check = quota_service.check_quota(
                requested_by=requested_by,
                provider=provider,
                estimated_hourly_cost=0.0 if provider == "docker" else 0.10,
            )

            if not quota_check.allowed:
                return {
                    "status": "error",
                    "error": f"Quota limit reached: {quota_check.reason}",
                }

            if quota_check.requires_approval:
                # For cloud providers or high cost, create approval request
                return {
                    "status": "pending_approval",
                    "message": "This VM request requires approval from an administrator.",
                    "reason": "Cloud provider or high estimated cost",
                    "warnings": quota_check.warnings,
                }

            # Initialize analytics tracking
            analytics = VMAnalyticsService(db, ecosystem_id)
            template_category = None

            # Get template category if using a template
            if template_id:
                vm_provider_for_templates = VMProviderFactory.get_provider(provider, ecosystem_id)
                templates = vm_provider_for_templates.get_templates()
                for t in templates:
                    if t.id == template_id:
                        template_category = t.category
                        break

            # Record provision start for analytics
            analytics_usage = analytics.record_provision_start(
                template_id=template_id,
                category=template_category,
                provider=provider,
                agent_id=agent_id,
                purpose=purpose,
                custom_spec={"cpus": cpus, "memory_gb": memory_gb} if (cpus or memory_gb) else None,
            )
            analytics_usage_id = analytics_usage.id

            # Build config
            custom_spec = None
            if cpus or memory_gb:
                custom_spec = VMSpec(
                    cpus=cpus or 2,
                    memory_gb=memory_gb or 4,
                )

            max_lifetime_seconds = None
            if max_lifetime_hours:
                max_lifetime_seconds = int(max_lifetime_hours * 3600)

            # Pre-create bootstrap token to pass to provider
            from modules.providers.vm_provisioning import BootstrapConfig
            from modules.models import Ecosystem

            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            ecosystem_slug = ecosystem.slug if ecosystem else "unknown"

            bootstrap_service = VMBootstrapService(db, ecosystem_id)
            # Create token early (we'll update vm_instance_id later)
            pre_token = bootstrap_service.create_token(
                requested_by=requested_by,
                vm_instance_id=None,  # Will be updated after VM creation
                control_mode=control_mode or "supervised",
                allowed_agents=[agent.slug] if agent_id and agent else [],
            )

            # Build bootstrap config for provider
            bootstrap_config = None
            if pre_token.success:
                # Get API URL for container to call back
                from modules.utils.api_base_url import get_api_base_url
                api_url = get_api_base_url(default="http://host.docker.internal:8000")

                bootstrap_config = BootstrapConfig(
                    platform_url=api_url,
                    bootstrap_token=pre_token.raw_token,
                    ecosystem_slug=ecosystem_slug,
                    control_mode=control_mode or "supervised",
                    allowed_agents=[agent.slug] if agent_id and agent else [],
                )

            config = ProvisionConfig(
                name=name,
                ecosystem_id=ecosystem_id,
                requested_by=requested_by,
                template_id=template_id,
                custom_spec=custom_spec,
                bootstrap=bootstrap_config,
                max_lifetime_seconds=max_lifetime_seconds,
                labels={"purpose": purpose or "agent-requested"},
            )

            # Get provider and create instance
            vm_provider = VMProviderFactory.get_provider(provider, ecosystem_id)
            result = await vm_provider.create_instance(config)

            if not result.success:
                # Record analytics failure
                if analytics_usage_id:
                    provision_duration_ms = int((time.time() - provision_start_time) * 1000)
                    analytics.record_provision_failure(
                        usage_id=analytics_usage_id,
                        error_message=result.error or "Unknown error",
                        status="failed",
                    )
                return {
                    "status": "error",
                    "error": result.error,
                }

            # Save to database
            vm_record = VMInstanceModel(
                instance_id=result.instance.instance_id,
                name=name,
                ecosystem_id=ecosystem_id,
                requested_by_agent_id=agent_id,
                provider=provider,
                template_id=template_id,
                cpus=result.instance.cpus,
                memory_gb=result.instance.memory_gb,
                status=result.instance.status,
                private_ip=result.instance.private_ip,
                public_ip=result.instance.public_ip,
                hourly_cost_usd=result.instance.hourly_cost_usd,
                labels={"purpose": purpose or "agent-requested"},
                provider_metadata=result.instance.provider_metadata,
            )

            if result.instance.expires_at:
                vm_record.expires_at = result.instance.expires_at

            db.add(vm_record)
            db.flush()

            # Update the pre-created bootstrap token with the VM record ID
            # (token was pre-created to inject into container before VM creation)
            token_info = None
            if pre_token.success and pre_token.token_id:
                from modules.models import VMBootstrapToken
                token_record = db.query(VMBootstrapToken).filter(
                    VMBootstrapToken.token_id == pre_token.token_id
                ).first()
                if token_record:
                    token_record.vm_instance_id = vm_record.id
                    token_info = {
                        "token_id": pre_token.token_id,
                        "command": pre_token.bootstrap_url,
                        "expires_at": pre_token.expires_at.isoformat() if pre_token.expires_at else None,
                    }

            # Record quota usage
            quota_service.record_vm_provisioned(agent_id)

            # Record analytics success
            if analytics_usage_id:
                provision_duration_ms = int((time.time() - provision_start_time) * 1000)
                analytics.record_provision_success(
                    usage_id=analytics_usage_id,
                    vm_instance_id=vm_record.id,
                    provision_duration_ms=provision_duration_ms,
                )

            db.commit()

            return {
                "status": "success",
                "vm": {
                    "id": vm_record.id,
                    "instance_id": result.instance.instance_id,
                    "name": name,
                    "provider": provider,
                    "status": result.instance.status,
                    "cpus": result.instance.cpus,
                    "memory_gb": result.instance.memory_gb,
                    "private_ip": result.instance.private_ip,
                    "hourly_cost_usd": float(result.instance.hourly_cost_usd),
                    "expires_at": result.instance.expires_at.isoformat() if result.instance.expires_at else None,
                },
                "bootstrap": token_info,
                "warnings": quota_check.warnings,
            }

        except Exception as e:
            logger.error(f"Failed to request VM: {e}")
            # Record analytics failure on exception
            if analytics_usage_id:
                try:
                    analytics.record_provision_failure(
                        usage_id=analytics_usage_id,
                        error_message=str(e),
                        status="failed",
                    )
                except Exception:
                    pass  # Don't let analytics failure mask original error
            db.rollback()
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="list_vms",
        title="List VMs",
        description="List VMs in the ecosystem. Can filter by status (running, stopped, etc.).",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _list_vms(
        self,
        status_filter: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List VMs in the ecosystem.

        Args:
            status_filter: Filter by status (provisioning, running, stopped, terminated)
            ecosystem_id: Ecosystem context
            agent_id: Requesting agent

        Returns:
            List of VMs
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        # Validate status filter
        status_error = self._validate_status_filter(status_filter)
        if status_error:
            return {"status": "error", "error": status_error}

        # Check platform ecosystem
        error = self._check_platform_ecosystem(ecosystem_id)
        if error:
            return error

        from modules.database import SessionLocal
        from modules.models import VMInstance as VMInstanceModel

        db = SessionLocal()
        try:
            query = db.query(VMInstanceModel).filter(
                VMInstanceModel.ecosystem_id == ecosystem_id,
            )

            if status_filter:
                query = query.filter(VMInstanceModel.status == status_filter)

            vms = query.order_by(VMInstanceModel.created_at.desc()).limit(50).all()

            return {
                "status": "success",
                "vms": [
                    {
                        "id": vm.id,
                        "instance_id": vm.instance_id,
                        "name": vm.name,
                        "provider": vm.provider,
                        "status": vm.status,
                        "cpus": vm.cpus,
                        "memory_gb": vm.memory_gb,
                        "private_ip": vm.private_ip,
                        "public_ip": vm.public_ip,
                        "hourly_cost_usd": float(vm.hourly_cost_usd),
                        "total_cost_usd": float(vm.total_cost_usd),
                        "created_at": vm.created_at.isoformat() if vm.created_at else None,
                        "expires_at": vm.expires_at.isoformat() if vm.expires_at else None,
                        "control_session_id": vm.control_session_id,
                    }
                    for vm in vms
                ],
                "count": len(vms),
            }
        finally:
            db.close()

    @mcp_tool(
        name="get_vm",
        title="Get VM Details",
        description="Get detailed information about a specific VM.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_vm(
        self,
        vm_id: Optional[int] = None,
        instance_id: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get VM details.

        Args:
            vm_id: Database VM ID
            instance_id: Provider instance ID
            ecosystem_id: Ecosystem context
            agent_id: Requesting agent

        Returns:
            VM details
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not vm_id and not instance_id:
            return {"status": "error", "error": "vm_id or instance_id is required"}

        # Coerce vm_id to int (defense-in-depth: vm_instances.id is INTEGER)
        if vm_id is not None:
            try:
                vm_id = int(vm_id)
            except (TypeError, ValueError):
                return {"status": "error", "error": f"vm_id must be an integer, got {vm_id!r}"}

        # Validate instance_id if provided
        if instance_id:
            instance_error = self._validate_instance_id(instance_id)
            if instance_error:
                return {"status": "error", "error": instance_error}

        # Check platform ecosystem
        error = self._check_platform_ecosystem(ecosystem_id)
        if error:
            return error

        from modules.database import SessionLocal
        from modules.models import VMInstance as VMInstanceModel

        db = SessionLocal()
        try:
            query = db.query(VMInstanceModel).filter(
                VMInstanceModel.ecosystem_id == ecosystem_id,
            )

            if vm_id:
                query = query.filter(VMInstanceModel.id == vm_id)
            else:
                query = query.filter(VMInstanceModel.instance_id == instance_id)

            vm = query.first()

            if not vm:
                return {"status": "error", "error": "VM not found"}

            return {
                "status": "success",
                "vm": {
                    "id": vm.id,
                    "instance_id": vm.instance_id,
                    "name": vm.name,
                    "provider": vm.provider,
                    "template_id": vm.template_id,
                    "status": vm.status,
                    "cpus": vm.cpus,
                    "memory_gb": vm.memory_gb,
                    "disk_gb": vm.disk_gb,
                    "region": vm.region,
                    "base_image": vm.base_image,
                    "private_ip": vm.private_ip,
                    "public_ip": vm.public_ip,
                    "hourly_cost_usd": float(vm.hourly_cost_usd),
                    "total_cost_usd": float(vm.total_cost_usd),
                    "created_at": vm.created_at.isoformat() if vm.created_at else None,
                    "ready_at": vm.ready_at.isoformat() if vm.ready_at else None,
                    "terminated_at": vm.terminated_at.isoformat() if vm.terminated_at else None,
                    "expires_at": vm.expires_at.isoformat() if vm.expires_at else None,
                    "control_session_id": vm.control_session_id,
                    "labels": vm.labels,
                    "provider_metadata": vm.provider_metadata,
                },
            }
        finally:
            db.close()

    @mcp_tool(
        name="stop_vm",
        title="Stop VM",
        description="Stop a running VM. The VM can be started again later.",
        estimated_duration=DurationEstimate.MODERATE,
        destructive=False,
    )
    async def _stop_vm(
        self,
        vm_id: Optional[int] = None,
        instance_id: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Stop a VM.

        Args:
            vm_id: Database VM ID
            instance_id: Provider instance ID
            ecosystem_id: Ecosystem context
            agent_id: Requesting agent

        Returns:
            Stop result
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not vm_id and not instance_id:
            return {"status": "error", "error": "vm_id or instance_id is required"}

        # Coerce vm_id to int (defense-in-depth: vm_instances.id is INTEGER)
        if vm_id is not None:
            try:
                vm_id = int(vm_id)
            except (TypeError, ValueError):
                return {"status": "error", "error": f"vm_id must be an integer, got {vm_id!r}"}

        # Validate instance_id if provided
        if instance_id:
            instance_error = self._validate_instance_id(instance_id)
            if instance_error:
                return {"status": "error", "error": instance_error}

        # Check platform ecosystem
        error = self._check_platform_ecosystem(ecosystem_id)
        if error:
            return error

        from modules.database import SessionLocal
        from modules.models import VMInstance as VMInstanceModel
        from modules.providers.vm_provisioning import VMProviderFactory

        db = SessionLocal()
        try:
            query = db.query(VMInstanceModel).filter(
                VMInstanceModel.ecosystem_id == ecosystem_id,
            )

            if vm_id:
                query = query.filter(VMInstanceModel.id == vm_id)
            else:
                query = query.filter(VMInstanceModel.instance_id == instance_id)

            vm = query.first()

            if not vm:
                return {"status": "error", "error": "VM not found"}

            if vm.status not in ("running", "ready"):
                return {"status": "error", "error": f"Cannot stop VM in status: {vm.status}"}

            # Stop via provider
            provider = VMProviderFactory.get_provider(vm.provider, ecosystem_id)
            success = await provider.stop_instance(vm.instance_id)

            if success:
                vm.status = "stopped"
                db.commit()

            return {
                "status": "success" if success else "error",
                "vm_id": vm.id,
                "instance_id": vm.instance_id,
                "new_status": vm.status if success else None,
                "error": None if success else "Failed to stop VM",
            }
        finally:
            db.close()

    @mcp_tool(
        name="start_vm",
        title="Start VM",
        description="Start a stopped VM.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _start_vm(
        self,
        vm_id: Optional[int] = None,
        instance_id: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Start a stopped VM.

        Args:
            vm_id: Database VM ID
            instance_id: Provider instance ID
            ecosystem_id: Ecosystem context
            agent_id: Requesting agent

        Returns:
            Start result
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not vm_id and not instance_id:
            return {"status": "error", "error": "vm_id or instance_id is required"}

        # Coerce vm_id to int (defense-in-depth: vm_instances.id is INTEGER)
        if vm_id is not None:
            try:
                vm_id = int(vm_id)
            except (TypeError, ValueError):
                return {"status": "error", "error": f"vm_id must be an integer, got {vm_id!r}"}

        # Validate instance_id if provided
        if instance_id:
            instance_error = self._validate_instance_id(instance_id)
            if instance_error:
                return {"status": "error", "error": instance_error}

        # Check platform ecosystem
        error = self._check_platform_ecosystem(ecosystem_id)
        if error:
            return error

        from modules.database import SessionLocal
        from modules.models import VMInstance as VMInstanceModel
        from modules.providers.vm_provisioning import VMProviderFactory

        db = SessionLocal()
        try:
            query = db.query(VMInstanceModel).filter(
                VMInstanceModel.ecosystem_id == ecosystem_id,
            )

            if vm_id:
                query = query.filter(VMInstanceModel.id == vm_id)
            else:
                query = query.filter(VMInstanceModel.instance_id == instance_id)

            vm = query.first()

            if not vm:
                return {"status": "error", "error": "VM not found"}

            if vm.status != "stopped":
                return {"status": "error", "error": f"Cannot start VM in status: {vm.status}"}

            # Start via provider
            provider = VMProviderFactory.get_provider(vm.provider, ecosystem_id)
            success = await provider.start_instance(vm.instance_id)

            if success:
                vm.status = "running"
                db.commit()

            return {
                "status": "success" if success else "error",
                "vm_id": vm.id,
                "instance_id": vm.instance_id,
                "new_status": vm.status if success else None,
                "error": None if success else "Failed to start VM",
            }
        finally:
            db.close()

    @mcp_tool(
        name="terminate_vm",
        title="Terminate VM",
        description="Permanently terminate and delete a VM. This action cannot be undone.",
        estimated_duration=DurationEstimate.MODERATE,
        destructive=True,
    )
    async def _terminate_vm(
        self,
        vm_id: Optional[int] = None,
        instance_id: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Terminate a VM.

        Args:
            vm_id: Database VM ID
            instance_id: Provider instance ID
            ecosystem_id: Ecosystem context
            agent_id: Requesting agent

        Returns:
            Termination result
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not vm_id and not instance_id:
            return {"status": "error", "error": "vm_id or instance_id is required"}

        # Coerce vm_id to int (defense-in-depth: vm_instances.id is INTEGER)
        if vm_id is not None:
            try:
                vm_id = int(vm_id)
            except (TypeError, ValueError):
                return {"status": "error", "error": f"vm_id must be an integer, got {vm_id!r}"}

        # Validate instance_id if provided
        if instance_id:
            instance_error = self._validate_instance_id(instance_id)
            if instance_error:
                return {"status": "error", "error": instance_error}

        # Check platform ecosystem
        error = self._check_platform_ecosystem(ecosystem_id)
        if error:
            return error

        from modules.database import SessionLocal
        from modules.models import VMInstance as VMInstanceModel
        from modules.providers.vm_provisioning import VMProviderFactory
        from modules.services.vm_quota_service import VMQuotaService
        from modules.services.vm_analytics_service import VMAnalyticsService

        db = SessionLocal()
        try:
            analytics = VMAnalyticsService(db, ecosystem_id)

            query = db.query(VMInstanceModel).filter(
                VMInstanceModel.ecosystem_id == ecosystem_id,
            )

            if vm_id:
                query = query.filter(VMInstanceModel.id == vm_id)
            else:
                query = query.filter(VMInstanceModel.instance_id == instance_id)

            vm = query.first()

            if not vm:
                return {"status": "error", "error": "VM not found"}

            if vm.status == "terminated":
                return {"status": "success", "message": "VM already terminated"}

            # Terminate via provider
            provider = VMProviderFactory.get_provider(vm.provider, ecosystem_id)
            success = await provider.terminate_instance(vm.instance_id)

            if success:
                vm.status = "terminated"
                vm.terminated_at = datetime.now(timezone.utc)

                # Calculate final cost
                if vm.created_at and vm.hourly_cost_usd > 0:
                    hours = (vm.terminated_at - vm.created_at).total_seconds() / 3600
                    final_cost = float(vm.hourly_cost_usd) * hours
                    vm.total_cost_usd = final_cost

                    # Record usage
                    quota_service = VMQuotaService(db, ecosystem_id)
                    quota_service.record_usage(
                        hours=hours,
                        cost_usd=final_cost,
                        agent_id=vm.requested_by_agent_id,
                    )

                # Record termination analytics
                if vm.created_at:
                    runtime_seconds = int((vm.terminated_at - vm.created_at).total_seconds())
                    analytics.record_vm_termination(
                        vm_instance_id=vm.id,
                        total_runtime_seconds=runtime_seconds,
                        # CPU/memory tracked via container stats if available
                    )

                db.commit()

            return {
                "status": "success" if success else "error",
                "vm_id": vm.id,
                "instance_id": vm.instance_id,
                "new_status": vm.status if success else None,
                "total_cost_usd": float(vm.total_cost_usd) if success else None,
                "error": None if success else "Failed to terminate VM",
            }
        finally:
            db.close()

    @mcp_tool(
        name="extend_vm_ttl",
        title="Extend VM TTL",
        description="Extend a VM's time-to-live (expiration time). Use to keep VMs running longer.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _extend_vm_ttl(
        self,
        vm_id: Optional[int] = None,
        instance_id: Optional[str] = None,
        additional_hours: float = 1.0,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Extend a VM's time-to-live.

        Use this to extend the expiration time of a running VM.
        Subject to quota limits.

        Args:
            vm_id: Database VM ID
            instance_id: Provider instance ID
            additional_hours: Hours to add (default: 1.0, max: 24.0)
            ecosystem_id: Ecosystem context
            agent_id: Requesting agent

        Returns:
            Updated VM info with new expiration time
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not vm_id and not instance_id:
            return {"status": "error", "error": "vm_id or instance_id is required"}

        # Coerce vm_id to int (defense-in-depth: vm_instances.id is INTEGER)
        if vm_id is not None:
            try:
                vm_id = int(vm_id)
            except (TypeError, ValueError):
                return {"status": "error", "error": f"vm_id must be an integer, got {vm_id!r}"}

        # Validate additional_hours
        if additional_hours <= 0:
            return {"status": "error", "error": "additional_hours must be positive"}
        if additional_hours > 24:
            return {"status": "error", "error": "additional_hours cannot exceed 24 hours per extension"}

        # Check platform ecosystem
        error = self._check_platform_ecosystem(ecosystem_id)
        if error:
            return error

        from modules.database import SessionLocal
        from modules.models import VMInstance as VMInstanceModel
        from datetime import timedelta

        db = SessionLocal()
        try:
            query = db.query(VMInstanceModel).filter(
                VMInstanceModel.ecosystem_id == ecosystem_id,
            )

            if vm_id:
                query = query.filter(VMInstanceModel.id == vm_id)
            else:
                query = query.filter(VMInstanceModel.instance_id == instance_id)

            vm = query.first()

            if not vm:
                return {"status": "error", "error": "VM not found"}

            if vm.status in ["terminated", "failed"]:
                return {"status": "error", "error": f"Cannot extend TTL of {vm.status} VM"}

            # Calculate new expiration
            now = datetime.now(timezone.utc)
            extension = timedelta(hours=additional_hours)

            if vm.expires_at:
                # Extend from current expiration
                new_expires_at = vm.expires_at + extension
            else:
                # No expiration set, extend from now
                new_expires_at = now + extension

            # Check against max lifetime (1 week)
            max_expires_at = now + timedelta(hours=MAX_LIFETIME_HOURS)
            if new_expires_at > max_expires_at:
                new_expires_at = max_expires_at

            vm.expires_at = new_expires_at
            db.commit()

            return {
                "status": "success",
                "vm_id": vm.id,
                "instance_id": vm.instance_id,
                "name": vm.name,
                "previous_expires_at": (vm.expires_at - extension).isoformat() if vm.expires_at else None,
                "new_expires_at": new_expires_at.isoformat(),
                "hours_added": additional_hours,
                "message": f"VM TTL extended by {additional_hours} hours",
            }
        except Exception as e:
            logger.error(f"Error extending VM TTL: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="create_vm_snapshot",
        title="Create VM Snapshot",
        description="Create a snapshot of a VM that can be used to restore state later.",
        estimated_duration=DurationEstimate.SLOW,
    )
    async def _create_vm_snapshot(
        self,
        vm_id: Optional[int] = None,
        instance_id: Optional[str] = None,
        snapshot_name: str = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Create a VM snapshot.

        Args:
            vm_id: Database VM ID
            instance_id: Provider instance ID
            snapshot_name: Name for the snapshot
            ecosystem_id: Ecosystem context
            agent_id: Requesting agent

        Returns:
            Snapshot creation result
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not vm_id and not instance_id:
            return {"status": "error", "error": "vm_id or instance_id is required"}

        if not snapshot_name:
            return {"status": "error", "error": "snapshot_name is required"}

        # Coerce vm_id to int (defense-in-depth: vm_instances.id is INTEGER)
        if vm_id is not None:
            try:
                vm_id = int(vm_id)
            except (TypeError, ValueError):
                return {"status": "error", "error": f"vm_id must be an integer, got {vm_id!r}"}

        # Validate instance_id if provided
        if instance_id:
            instance_error = self._validate_instance_id(instance_id)
            if instance_error:
                return {"status": "error", "error": instance_error}

        # Validate snapshot_name using same rules as VM name
        snapshot_error = self._validate_vm_name(snapshot_name)
        if snapshot_error:
            return {"status": "error", "error": f"Invalid snapshot_name: {snapshot_error}"}

        # Check platform ecosystem
        error = self._check_platform_ecosystem(ecosystem_id)
        if error:
            return error

        from modules.database import SessionLocal
        from modules.models import VMInstance as VMInstanceModel
        from modules.providers.vm_provisioning import VMProviderFactory

        db = SessionLocal()
        try:
            query = db.query(VMInstanceModel).filter(
                VMInstanceModel.ecosystem_id == ecosystem_id,
            )

            if vm_id:
                query = query.filter(VMInstanceModel.id == vm_id)
            else:
                query = query.filter(VMInstanceModel.instance_id == instance_id)

            vm = query.first()

            if not vm:
                return {"status": "error", "error": "VM not found"}

            # Create snapshot via provider
            provider = VMProviderFactory.get_provider(vm.provider, ecosystem_id)

            if not provider.SUPPORTS_SNAPSHOTS:
                return {
                    "status": "error",
                    "error": f"Provider {vm.provider} does not support snapshots"
                }

            snapshot_id = await provider.create_snapshot(vm.instance_id, snapshot_name)

            if snapshot_id:
                return {
                    "status": "success",
                    "snapshot_id": snapshot_id,
                    "snapshot_name": snapshot_name,
                    "vm_id": vm.id,
                    "instance_id": vm.instance_id,
                }
            else:
                return {"status": "error", "error": "Failed to create snapshot"}
        finally:
            db.close()

    # =========================================================================
    # Analytics Tools
    # =========================================================================

    @mcp_tool(
        name="get_template_analytics",
        title="Get Template Analytics",
        description="Get usage analytics for VM templates. Shows success rates, usage patterns, and recommendations.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_template_analytics(
        self,
        template_id: Optional[str] = None,
        days: int = 30,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get VM template analytics.

        Args:
            template_id: Specific template to analyze (optional)
            days: Number of days to analyze (default 30)
            ecosystem_id: Ecosystem context
            agent_id: Requesting agent

        Returns:
            Analytics data including usage stats, success rates, and recommendations
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        from modules.services.vm_analytics_service import VMAnalyticsService

        db = SessionLocal()
        try:
            analytics = VMAnalyticsService(db, ecosystem_id)

            if template_id:
                # Get stats for specific template
                stats = analytics.get_template_stats(template_id, days=days)
                return {
                    "status": "success",
                    "template": stats,
                }
            else:
                # Get overview
                return {
                    "status": "success",
                    "category_breakdown": analytics.get_category_breakdown(days=days),
                    "top_templates": analytics.get_top_templates(limit=10, days=days),
                    "recommendations": analytics.get_template_recommendations(limit=5),
                }
        finally:
            db.close()

    @mcp_tool(
        name="get_vm_failure_analysis",
        title="Analyze VM Failures",
        description="Analyze recent VM provisioning failures to identify patterns and issues.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_vm_failure_analysis(
        self,
        days: int = 7,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Analyze VM provisioning failures.

        Args:
            days: Number of days to analyze (default 7)
            ecosystem_id: Ecosystem context
            agent_id: Requesting agent

        Returns:
            Failure analysis with patterns and common errors
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        from modules.services.vm_analytics_service import VMAnalyticsService

        db = SessionLocal()
        try:
            analytics = VMAnalyticsService(db, ecosystem_id)
            analysis = analytics.get_failure_analysis(days=days)
            return {
                "status": "success",
                "analysis": analysis,
            }
        finally:
            db.close()

    @mcp_tool(
        name="get_agent_vm_usage",
        title="Get Agent VM Usage",
        description="Get VM usage patterns for a specific agent, including favorite templates.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_agent_vm_usage(
        self,
        target_agent_id: int,
        days: int = 30,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get VM usage for a specific agent.

        Args:
            target_agent_id: Agent to analyze
            days: Number of days to analyze
            ecosystem_id: Ecosystem context
            agent_id: Requesting agent

        Returns:
            Agent's VM usage patterns and preferences
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        from modules.services.vm_analytics_service import VMAnalyticsService

        db = SessionLocal()
        try:
            analytics = VMAnalyticsService(db, ecosystem_id)
            usage = analytics.get_agent_usage(target_agent_id, days=days)
            return {
                "status": "success",
                "usage": usage,
            }
        finally:
            db.close()

    # =========================================================================
    # Command Execution Tools
    # =========================================================================

    @mcp_tool(
        name="execute_in_vm",
        title="Execute Command in VM",
        description="Execute a shell command in a running VM. Returns stdout, stderr, and exit code.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _execute_in_vm(
        self,
        vm_id: int,
        command: str,
        shell: str = "/bin/bash",
        timeout: int = 30,
        working_dir: Optional[str] = None,
        wait_for_result: bool = True,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Execute a shell command in a VM.

        Args:
            vm_id: Database VM ID
            command: Shell command to execute
            shell: Shell to use (default: /bin/bash)
            timeout: Maximum execution time in seconds (1-300, default: 30)
            working_dir: Working directory for command (optional)
            wait_for_result: If True, wait for command to complete (default: True)
            ecosystem_id: Ecosystem context
            agent_id: Requesting agent

        Returns:
            Command execution result with stdout, stderr, exit_code
        """
        import asyncio
        import uuid

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not command:
            return {"status": "error", "error": "command is required"}

        if len(command) > 65535:
            return {"status": "error", "error": "command exceeds maximum length (65535 chars)"}

        if timeout < 1 or timeout > 300:
            return {"status": "error", "error": "timeout must be between 1 and 300 seconds"}

        # Check platform ecosystem
        error = self._check_platform_ecosystem(ecosystem_id)
        if error:
            return error

        from modules.database import SessionLocal
        from modules.models import VMInstance as VMInstanceModel, ComputerControlSession, ComputerControlAction

        db = SessionLocal()
        try:
            # Get VM
            vm = db.query(VMInstanceModel).filter(
                VMInstanceModel.id == vm_id,
                VMInstanceModel.ecosystem_id == ecosystem_id,
            ).first()

            if not vm:
                return {"status": "error", "error": "VM not found"}

            # VM must be in running or ready state to execute commands
            if vm.status not in ("running", "ready"):
                return {"status": "error", "error": f"VM is not running (status: {vm.status})"}

            if not vm.control_session_id:
                return {"status": "error", "error": "VM has no active control session"}

            # Verify session is connected
            session = db.query(ComputerControlSession).filter(
                ComputerControlSession.session_id == vm.control_session_id,
                ComputerControlSession.connected == True,
            ).first()

            if not session:
                return {"status": "error", "error": "VM control session not connected"}

            # Create action record
            action_id = str(uuid.uuid4())
            action = ComputerControlAction(
                action_id=action_id,
                session_id=vm.control_session_id,
                action_type="execute_command",
                action_params={
                    "command": command,
                    "shell": shell,
                    "timeout": timeout,
                    "working_dir": working_dir,
                },
                agent_id=agent_id,
                status="pending",
                requested_at=datetime.now(timezone.utc),
            )
            db.add(action)
            db.commit()

            if not wait_for_result:
                return {
                    "status": "success",
                    "action_id": action_id,
                    "execution_status": "pending",
                    "message": "Command queued for execution",
                }

            # Poll for result
            max_wait = timeout + 5  # Extra buffer for network latency
            poll_interval = 0.5
            elapsed = 0.0

            while elapsed < max_wait:
                await asyncio.sleep(poll_interval)
                elapsed += poll_interval

                # Refresh action from DB
                db.refresh(action)

                if action.status in ("completed", "failed"):
                    result = action.result or {}
                    return {
                        "status": "success",
                        "action_id": action_id,
                        "execution_status": action.status,
                        "success": action.status == "completed" and result.get("exit_code", 1) == 0,
                        "exit_code": result.get("exit_code"),
                        "stdout": result.get("stdout"),
                        "stderr": result.get("stderr"),
                        "error": action.error_message,
                        "duration_ms": action.duration_ms,
                    }

            # Timed out waiting
            return {
                "status": "error",
                "action_id": action_id,
                "execution_status": "timeout",
                "error": f"Timed out waiting for command after {max_wait}s",
            }

        except Exception as e:
            logger.error(f"Failed to execute command in VM: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_vm_command_result",
        title="Get VM Command Result",
        description="Get the result of a previously queued command execution in a VM.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_vm_command_result(
        self,
        vm_id: int,
        action_id: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get the result of a previously queued command.

        Args:
            vm_id: Database VM ID
            action_id: Action ID from execute_in_vm
            ecosystem_id: Ecosystem context
            agent_id: Requesting agent

        Returns:
            Command execution result
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not action_id:
            return {"status": "error", "error": "action_id is required"}

        # Coerce vm_id to int (defense-in-depth: vm_instances.id is INTEGER)
        try:
            vm_id = int(vm_id)
        except (TypeError, ValueError):
            return {"status": "error", "error": f"vm_id must be an integer, got {vm_id!r}"}

        # Check platform ecosystem
        error = self._check_platform_ecosystem(ecosystem_id)
        if error:
            return error

        from modules.database import SessionLocal
        from modules.models import VMInstance as VMInstanceModel, ComputerControlAction

        db = SessionLocal()
        try:
            # Get VM
            vm = db.query(VMInstanceModel).filter(
                VMInstanceModel.id == vm_id,
                VMInstanceModel.ecosystem_id == ecosystem_id,
            ).first()

            if not vm:
                return {"status": "error", "error": "VM not found"}

            # Get action
            action = db.query(ComputerControlAction).filter(
                ComputerControlAction.action_id == action_id,
            ).first()

            if not action:
                return {"status": "error", "error": "Action not found"}

            # Verify action belongs to this VM's session
            if action.session_id != vm.control_session_id:
                return {"status": "error", "error": "Action not found for this VM"}

            result = action.result or {}
            return {
                "status": "success",
                "action_id": action_id,
                "execution_status": action.status,
                "success": action.status == "completed" and result.get("exit_code", 1) == 0,
                "exit_code": result.get("exit_code"),
                "stdout": result.get("stdout"),
                "stderr": result.get("stderr"),
                "error": action.error_message,
                "duration_ms": action.duration_ms,
            }

        finally:
            db.close()
