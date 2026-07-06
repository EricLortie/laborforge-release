"""
VM Provisioning API Endpoints.

REST API for VM lifecycle management.
Requires platform ecosystem membership.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.api.auth import current_active_user
from modules.api.access import require_ecosystem_membership_or_superuser
from modules.api.dependencies import get_current_ecosystem_id
from modules.database import get_db
from modules.models import (
    VMInstance,
    VMBootstrapToken,
    VMQuotaUsage,
    Ecosystem,
    Agent,
    User,
)

logger = logging.getLogger(__name__)
router = APIRouter(tags=["vm-provisioning"])


# ---------------------------------------------------------------------------
# Request/Response Models
# ---------------------------------------------------------------------------


class VMSpecRequest(BaseModel):
    """Custom VM specification."""
    cpus: int = Field(default=2, ge=1, le=64)
    memory_gb: int = Field(default=4, ge=1, le=256)
    disk_gb: int = Field(default=20, ge=10, le=1000)
    base_image: Optional[str] = None


class VMProvisionRequest(BaseModel):
    """Request to provision a new VM."""
    name: str = Field(..., min_length=1, max_length=100)
    template_id: Optional[str] = Field(
        default=None,
        description="Template ID to use (e.g., 'dev-python', 'browser-ubuntu')"
    )
    provider: Optional[str] = Field(
        default="docker",
        description="Provider to use: docker (free), gcp, aws"
    )
    purpose: Optional[str] = Field(
        default=None,
        max_length=500,
        description="Description of what the VM will be used for"
    )
    custom_spec: Optional[VMSpecRequest] = None
    max_lifetime_hours: Optional[float] = Field(
        default=None,
        ge=0.1,
        le=720,
        description="Maximum hours before auto-termination"
    )
    control_mode: Optional[str] = Field(
        default="supervised",
        description="Computer control mode: supervised, auto_approve, per_action"
    )


class VMResponse(BaseModel):
    """VM instance response."""
    id: int
    instance_id: str
    name: str
    provider: str
    template_id: Optional[str]
    status: str
    cpus: int
    memory_gb: int
    disk_gb: Optional[int]
    region: Optional[str]
    private_ip: Optional[str]
    public_ip: Optional[str]
    hourly_cost_usd: float
    total_cost_usd: float
    created_at: Optional[datetime]
    ready_at: Optional[datetime]
    expires_at: Optional[datetime]
    terminated_at: Optional[datetime]
    control_session_id: Optional[str]

    class Config:
        from_attributes = True


class VMProvisionResponse(BaseModel):
    """Response from VM provisioning."""
    status: str
    vm: Optional[VMResponse]
    bootstrap_command: Optional[str]
    bootstrap_token_id: Optional[str]
    bootstrap_expires_at: Optional[datetime]
    warnings: List[str] = []
    error: Optional[str] = None


class QuotaStatusResponse(BaseModel):
    """Quota status response."""
    current_concurrent_vms: int
    monthly_vm_hours_used: float
    monthly_cost_incurred: float
    monthly_vms_provisioned: int
    limits: Dict[str, Any]
    remaining: Dict[str, Any]
    at_limit: bool
    warnings: List[str]


class TemplateResponse(BaseModel):
    """VM template response."""
    id: str
    name: str
    description: str
    category: str
    spec: Dict[str, Any]
    pre_installed: List[str]
    providers: List[str]
    hourly_cost_usd: Dict[str, float]


class ProviderResponse(BaseModel):
    """VM provider response."""
    provider_id: str
    display_name: str
    supports_gpu: bool
    supports_snapshots: bool


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _require_platform_ecosystem(db: Session, ecosystem_id: int) -> Ecosystem:
    """Require that the ecosystem may use VM provisioning (core platform or polygone infra)."""
    from modules.platform_ecosystem_constants import ecosystem_allows_vm_game_infra

    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ecosystem not found"
        )
    if not ecosystem_allows_vm_game_infra(ecosystem):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="VM provisioning is only available for platform ecosystems",
        )
    return ecosystem


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get("/vm/providers", response_model=List[ProviderResponse])
async def list_providers(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user),
):
    """List available VM providers."""
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)
    _require_platform_ecosystem(db, ecosystem_id)

    from modules.providers.vm_provisioning import get_available_providers

    providers = get_available_providers()
    return [
        ProviderResponse(
            provider_id=pid,
            display_name=info["display_name"],
            supports_gpu=info["supports_gpu"],
            supports_snapshots=info["supports_snapshots"],
        )
        for pid, info in providers.items()
    ]


@router.get("/vm/templates", response_model=List[TemplateResponse])
async def list_templates(
    category: Optional[str] = Query(default=None, description="Filter by category"),
    provider: Optional[str] = Query(default=None, description="Filter by provider"),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user),
):
    """List available VM templates."""
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)
    _require_platform_ecosystem(db, ecosystem_id)

    from modules.providers.vm_provisioning import VMProviderFactory, get_available_providers

    templates = []
    providers = get_available_providers()

    for provider_id in providers.keys():
        if provider and provider_id != provider:
            continue

        try:
            prov = VMProviderFactory.get_provider(provider_id, ecosystem_id)
            for template in prov.get_templates():
                if category and template.category != category:
                    continue
                templates.append(TemplateResponse(
                    id=template.id,
                    name=template.name,
                    description=template.description,
                    category=template.category,
                    spec=template.spec.to_dict(),
                    pre_installed=template.pre_installed,
                    providers=template.providers,
                    hourly_cost_usd=template.hourly_cost_usd,
                ))
        except Exception as e:
            logger.debug(f"Could not get templates from {provider_id}: {e}")

    return templates


@router.get("/vm/quota", response_model=QuotaStatusResponse)
async def get_quota_status(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user),
):
    """Get current VM quota status."""
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)
    _require_platform_ecosystem(db, ecosystem_id)

    from modules.services.vm_quota_service import VMQuotaService

    service = VMQuotaService(db, ecosystem_id)
    status = service.get_quota_status()

    return QuotaStatusResponse(
        current_concurrent_vms=status.current_concurrent_vms,
        monthly_vm_hours_used=status.monthly_vm_hours_used,
        monthly_cost_incurred=status.monthly_cost_incurred,
        monthly_vms_provisioned=status.monthly_vms_provisioned,
        limits={
            "max_concurrent_vms": status.limits.max_concurrent_vms,
            "max_monthly_vm_hours": status.limits.max_monthly_vm_hours,
            "max_monthly_cost_usd": status.limits.max_monthly_cost_usd,
        },
        remaining={
            "concurrent_vms": status.concurrent_vms_remaining,
            "monthly_hours": status.monthly_hours_remaining,
            "monthly_cost": status.monthly_cost_remaining,
        },
        at_limit=status.at_limit,
        warnings=status.warnings,
    )


@router.post("/vm", response_model=VMProvisionResponse)
async def provision_vm(
    request: VMProvisionRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user),
):
    """Provision a new VM."""
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)
    _require_platform_ecosystem(db, ecosystem_id)

    from modules.providers.vm_provisioning import (
        VMProviderFactory,
        ProvisionConfig,
        VMSpec,
    )
    from modules.services.vm_quota_service import VMQuotaService
    from modules.services.vm_bootstrap_service import VMBootstrapService

    provider = request.provider or "docker"
    requested_by = f"user:{current_user.id}"

    # Check quota
    quota_service = VMQuotaService(db, ecosystem_id)
    quota_check = quota_service.check_quota(
        requested_by=requested_by,
        provider=provider,
        estimated_hourly_cost=0.0 if provider == "docker" else 0.10,
    )

    if not quota_check.allowed:
        return VMProvisionResponse(
            status="error",
            vm=None,
            error=f"Quota limit reached: {quota_check.reason}",
            warnings=quota_check.warnings,
        )

    if quota_check.requires_approval:
        return VMProvisionResponse(
            status="pending_approval",
            vm=None,
            error="This VM request requires approval from an administrator.",
            warnings=quota_check.warnings,
        )

    # Build config
    custom_spec = None
    if request.custom_spec:
        custom_spec = VMSpec(
            cpus=request.custom_spec.cpus,
            memory_gb=request.custom_spec.memory_gb,
            disk_gb=request.custom_spec.disk_gb,
            base_image=request.custom_spec.base_image or "ubuntu-22.04",
        )

    max_lifetime_seconds = None
    if request.max_lifetime_hours:
        max_lifetime_seconds = int(request.max_lifetime_hours * 3600)

    config = ProvisionConfig(
        name=request.name,
        ecosystem_id=ecosystem_id,
        requested_by=requested_by,
        template_id=request.template_id,
        custom_spec=custom_spec,
        max_lifetime_seconds=max_lifetime_seconds,
        labels={"purpose": request.purpose or "user-requested"},
    )

    try:
        # Get provider and create instance
        vm_provider = VMProviderFactory.get_provider(provider, ecosystem_id)
        result = await vm_provider.create_instance(config)

        if not result.success:
            return VMProvisionResponse(
                status="error",
                vm=None,
                error=result.error,
                warnings=quota_check.warnings,
            )

        # Save to database
        vm_record = VMInstance(
            instance_id=result.instance.instance_id,
            name=request.name,
            ecosystem_id=ecosystem_id,
            provider=provider,
            template_id=request.template_id,
            cpus=result.instance.cpus,
            memory_gb=result.instance.memory_gb,
            disk_gb=result.instance.disk_gb,
            status=result.instance.status,
            private_ip=result.instance.private_ip,
            public_ip=result.instance.public_ip,
            hourly_cost_usd=result.instance.hourly_cost_usd,
            extra_data={
                "purpose": request.purpose,
                "provider_metadata": result.instance.provider_metadata,
            },
        )

        if result.instance.expires_at:
            vm_record.expires_at = result.instance.expires_at

        db.add(vm_record)
        db.flush()

        # Create bootstrap token
        bootstrap_service = VMBootstrapService(db, ecosystem_id)
        token_result = bootstrap_service.create_token(
            requested_by=requested_by,
            vm_instance_id=vm_record.id,
            control_mode=request.control_mode or "supervised",
        )

        # Record quota usage
        quota_service.record_vm_provisioned()

        db.commit()
        db.refresh(vm_record)

        return VMProvisionResponse(
            status="success",
            vm=VMResponse(
                id=vm_record.id,
                instance_id=vm_record.instance_id,
                name=vm_record.name,
                provider=vm_record.provider,
                template_id=vm_record.template_id,
                status=vm_record.status,
                cpus=vm_record.cpus,
                memory_gb=vm_record.memory_gb,
                disk_gb=vm_record.disk_gb,
                region=vm_record.region,
                private_ip=vm_record.private_ip,
                public_ip=vm_record.public_ip,
                hourly_cost_usd=float(vm_record.hourly_cost_usd),
                total_cost_usd=float(vm_record.total_cost_usd),
                created_at=vm_record.created_at,
                ready_at=vm_record.ready_at,
                expires_at=vm_record.expires_at,
                terminated_at=vm_record.terminated_at,
                control_session_id=vm_record.control_session_id,
            ),
            bootstrap_command=token_result.bootstrap_url if token_result.success else None,
            bootstrap_token_id=token_result.token_id if token_result.success else None,
            bootstrap_expires_at=token_result.expires_at if token_result.success else None,
            warnings=quota_check.warnings,
        )

    except Exception as e:
        logger.error(f"Failed to provision VM: {e}")
        db.rollback()
        return VMProvisionResponse(
            status="error",
            vm=None,
            error=str(e),
        )


@router.get("/vm", response_model=List[VMResponse])
async def list_vms(
    status_filter: Optional[str] = Query(default=None, description="Filter by status"),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user),
):
    """List VMs in the ecosystem."""
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)
    _require_platform_ecosystem(db, ecosystem_id)

    query = db.query(VMInstance).filter(
        VMInstance.ecosystem_id == ecosystem_id,
    )

    if status_filter:
        query = query.filter(VMInstance.status == status_filter)

    vms = query.order_by(VMInstance.created_at.desc()).limit(limit).all()

    return [
        VMResponse(
            id=vm.id,
            instance_id=vm.instance_id,
            name=vm.name,
            provider=vm.provider,
            template_id=vm.template_id,
            status=vm.status,
            cpus=vm.cpus,
            memory_gb=vm.memory_gb,
            disk_gb=vm.disk_gb,
            region=vm.region,
            private_ip=vm.private_ip,
            public_ip=vm.public_ip,
            hourly_cost_usd=float(vm.hourly_cost_usd),
            total_cost_usd=float(vm.total_cost_usd),
            created_at=vm.created_at,
            ready_at=vm.ready_at,
            expires_at=vm.expires_at,
            terminated_at=vm.terminated_at,
            control_session_id=vm.control_session_id,
        )
        for vm in vms
    ]


@router.get("/vm/{vm_id}", response_model=VMResponse)
async def get_vm(
    vm_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user),
):
    """Get VM details."""
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)
    _require_platform_ecosystem(db, ecosystem_id)

    vm = db.query(VMInstance).filter(
        VMInstance.id == vm_id,
        VMInstance.ecosystem_id == ecosystem_id,
    ).first()

    if not vm:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="VM not found"
        )

    return VMResponse(
        id=vm.id,
        instance_id=vm.instance_id,
        name=vm.name,
        provider=vm.provider,
        template_id=vm.template_id,
        status=vm.status,
        cpus=vm.cpus,
        memory_gb=vm.memory_gb,
        disk_gb=vm.disk_gb,
        region=vm.region,
        private_ip=vm.private_ip,
        public_ip=vm.public_ip,
        hourly_cost_usd=float(vm.hourly_cost_usd),
        total_cost_usd=float(vm.total_cost_usd),
        created_at=vm.created_at,
        ready_at=vm.ready_at,
        expires_at=vm.expires_at,
        terminated_at=vm.terminated_at,
        control_session_id=vm.control_session_id,
    )


@router.post("/vm/{vm_id}/stop")
async def stop_vm(
    vm_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user),
):
    """Stop a running VM."""
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)
    _require_platform_ecosystem(db, ecosystem_id)

    vm = db.query(VMInstance).filter(
        VMInstance.id == vm_id,
        VMInstance.ecosystem_id == ecosystem_id,
    ).first()

    if not vm:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="VM not found"
        )

    if vm.status not in ("running", "ready"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot stop VM in status: {vm.status}"
        )

    from modules.providers.vm_provisioning import VMProviderFactory

    provider = VMProviderFactory.get_provider(vm.provider, ecosystem_id)
    success = await provider.stop_instance(vm.instance_id)

    if success:
        vm.status = "stopped"
        db.commit()
        return {"status": "success", "new_status": "stopped"}
    else:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to stop VM"
        )


@router.post("/vm/{vm_id}/start")
async def start_vm(
    vm_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user),
):
    """Start a stopped VM."""
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)
    _require_platform_ecosystem(db, ecosystem_id)

    vm = db.query(VMInstance).filter(
        VMInstance.id == vm_id,
        VMInstance.ecosystem_id == ecosystem_id,
    ).first()

    if not vm:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="VM not found"
        )

    if vm.status != "stopped":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot start VM in status: {vm.status}"
        )

    from modules.providers.vm_provisioning import VMProviderFactory

    provider = VMProviderFactory.get_provider(vm.provider, ecosystem_id)
    success = await provider.start_instance(vm.instance_id)

    if success:
        vm.status = "running"
        db.commit()
        return {"status": "success", "new_status": "running"}
    else:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to start VM"
        )


@router.delete("/vm/{vm_id}")
async def terminate_vm(
    vm_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user),
):
    """Terminate and delete a VM."""
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)
    _require_platform_ecosystem(db, ecosystem_id)

    vm = db.query(VMInstance).filter(
        VMInstance.id == vm_id,
        VMInstance.ecosystem_id == ecosystem_id,
    ).first()

    if not vm:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="VM not found"
        )

    if vm.status == "terminated":
        return {"status": "success", "message": "VM already terminated"}

    from modules.providers.vm_provisioning import VMProviderFactory
    from modules.services.vm_quota_service import VMQuotaService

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

        db.commit()
        return {
            "status": "success",
            "total_cost_usd": float(vm.total_cost_usd),
        }
    else:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to terminate VM"
        )


@router.post("/vm/bootstrap/validate")
async def validate_bootstrap_token(
    token: str,
    db: Session = Depends(get_db),
):
    """
    Validate a bootstrap token (public endpoint for VMs).

    This endpoint is used by the LaborForge CLI on VMs to validate
    bootstrap tokens and establish computer control sessions.
    """
    from modules.services.vm_bootstrap_service import VMBootstrapService

    # Token contains ecosystem info, so we validate across all ecosystems
    # We need to extract ecosystem from token to validate
    service = VMBootstrapService(db, 1)  # Ecosystem ID is embedded in token

    result = service.validate_token(token, consume=False)

    if not result.valid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=result.error or "Invalid token"
        )

    return {
        "valid": True,
        "ecosystem_id": result.ecosystem_id,
        "control_mode": result.control_mode,
        "allowed_agents": result.allowed_agents,
        "allowed_actions": result.allowed_actions,
    }


class VMConnectRequest(BaseModel):
    """Request to connect a VM with bootstrap token."""
    token: str
    client_ip: Optional[str] = None
    hostname: Optional[str] = None
    os_type: Optional[str] = None
    display_width: Optional[int] = None
    display_height: Optional[int] = None


class VMConnectResponse(BaseModel):
    """Response from VM bootstrap connect."""
    status: str
    session_id: Optional[str] = None
    ecosystem_id: Optional[int] = None
    control_mode: Optional[str] = None
    allowed_agents: Optional[List[str]] = None  # Agent slugs
    allowed_actions: Optional[List[str]] = None
    websocket_url: Optional[str] = None
    error: Optional[str] = None


@router.post("/vm/bootstrap/connect", response_model=VMConnectResponse)
async def connect_with_bootstrap_token(
    request: VMConnectRequest,
    db: Session = Depends(get_db),
):
    """
    Connect using a bootstrap token (consumes the token).

    This endpoint is used by the bootstrap client on VMs to establish
    a computer control session using the bootstrap token. It creates
    a ComputerControlSession that agents can use to interact with the VM.
    """
    import secrets
    from modules.services.vm_bootstrap_service import VMBootstrapService
    from modules.models import ComputerControlSession

    service = VMBootstrapService(db, 1)

    result = service.consume_token(request.token, client_ip=request.client_ip)

    if not result.valid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=result.error or "Invalid token"
        )

    # Create computer control session
    session_id = secrets.token_urlsafe(24)

    control_session = ComputerControlSession(
        session_id=session_id,
        client_name=f"vm-{result.vm_instance_id}" if result.vm_instance_id else "vm-unknown",
        hostname=request.hostname,
        os_type=request.os_type or "linux",
        display_width=request.display_width or 1920,
        display_height=request.display_height or 1080,
        scale_factor=1.0,
        connected=True,
        connected_at=datetime.now(timezone.utc),
        last_heartbeat=datetime.now(timezone.utc),
        ecosystem_id=result.ecosystem_id,
        permission_config={
            "mode": result.control_mode or "auto_approve",
            "allowed_agents": result.allowed_agents or [],
            "allowed_actions": ["screenshot", "click", "type", "key", "scroll", "execute_command"],
        },
    )
    db.add(control_session)

    # Update VM instance with session info
    if result.vm_instance_id:
        vm = db.query(VMInstance).filter(VMInstance.id == result.vm_instance_id).first()
        if vm:
            vm.control_session_id = session_id
            vm.status = "ready"
            vm.ready_at = datetime.now(timezone.utc)

    db.commit()

    # Build WebSocket URL for the CLI to connect
    # The CLI will establish a WebSocket connection for real-time control
    websocket_url = f"/api/vm/control/{session_id}/ws"

    return VMConnectResponse(
        status="connected",
        session_id=session_id,
        ecosystem_id=result.ecosystem_id,
        control_mode=result.control_mode,
        allowed_agents=result.allowed_agents,
        allowed_actions=result.allowed_actions,
        websocket_url=websocket_url,
    )


@router.get("/vm/control/{session_id}/status")
async def get_control_session_status(
    session_id: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user),
):
    """Get the status of a computer control session."""
    from modules.models import ComputerControlSession

    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)
    _require_platform_ecosystem(db, ecosystem_id)

    session = db.query(ComputerControlSession).filter(
        ComputerControlSession.session_id == session_id,
        ComputerControlSession.ecosystem_id == ecosystem_id,
    ).first()

    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Control session not found"
        )

    return {
        "session_id": session.session_id,
        "connected": session.connected,
        "connected_at": session.connected_at,
        "last_heartbeat": session.last_heartbeat,
        "hostname": session.hostname,
        "os_type": session.os_type,
        "display_width": session.display_width,
        "display_height": session.display_height,
        "control_mode": session.control_mode,
    }


# ---------------------------------------------------------------------------
# VM Control Session Endpoints (for bootstrap client)
# ---------------------------------------------------------------------------


@router.post("/vm/control/{session_id}/heartbeat")
async def control_session_heartbeat(
    session_id: str,
    db: Session = Depends(get_db),
):
    """
    Heartbeat from bootstrap client to keep session alive.
    This is a public endpoint called by VMs.
    """
    from modules.models import ComputerControlSession

    session = db.query(ComputerControlSession).filter(
        ComputerControlSession.session_id == session_id,
    ).first()

    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Control session not found"
        )

    session.last_heartbeat = datetime.now(timezone.utc)
    session.connected = True
    db.commit()

    return {"status": "ok"}


@router.get("/vm/control/{session_id}/poll")
async def poll_control_commands(
    session_id: str,
    db: Session = Depends(get_db),
):
    """
    Long-poll for commands to execute.
    Called by bootstrap client on VMs.
    """
    from modules.models import ComputerControlSession, ComputerControlAction

    session = db.query(ComputerControlSession).filter(
        ComputerControlSession.session_id == session_id,
    ).first()

    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Control session not found"
        )

    # Update heartbeat
    session.last_heartbeat = datetime.now(timezone.utc)

    # Get pending actions for this session
    pending_actions = db.query(ComputerControlAction).filter(
        ComputerControlAction.session_id == session_id,
        ComputerControlAction.status == "pending",
    ).order_by(ComputerControlAction.requested_at).limit(10).all()

    if not pending_actions:
        # No commands, return 204 for efficient long-polling
        from fastapi.responses import Response
        db.commit()
        return Response(status_code=204)

    commands = []
    for action in pending_actions:
        action.status = "executing"
        # Build command from action_params JSONB
        params = action.action_params or {}
        cmd = {
            "id": action.action_id,
            "type": action.action_type,
            **params,  # Include all params (x, y, text, command, shell, timeout, etc.)
        }
        commands.append(cmd)

    db.commit()

    return {"commands": commands}


class ActionResultRequest(BaseModel):
    """Result from executing an action."""
    command_id: str
    success: bool
    error: Optional[str] = None
    screenshot: Optional[str] = None
    # Command execution results
    stdout: Optional[str] = None
    stderr: Optional[str] = None
    exit_code: Optional[int] = None
    duration_ms: Optional[int] = None


@router.post("/vm/control/{session_id}/result")
async def submit_action_result(
    session_id: str,
    result: ActionResultRequest,
    db: Session = Depends(get_db),
):
    """
    Submit the result of an executed action.
    Called by bootstrap client on VMs.
    """
    from modules.models import ComputerControlSession, ComputerControlAction

    session = db.query(ComputerControlSession).filter(
        ComputerControlSession.session_id == session_id,
    ).first()

    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Control session not found"
        )

    action = db.query(ComputerControlAction).filter(
        ComputerControlAction.action_id == result.command_id,
        ComputerControlAction.session_id == session_id,
    ).first()

    if not action:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Action not found"
        )

    action.status = "completed" if result.success else "failed"
    action.executed_at = datetime.now(timezone.utc)
    action.error_message = result.error
    if result.duration_ms:
        action.duration_ms = result.duration_ms

    # Build result data based on action type
    result_data = {}
    if result.screenshot:
        result_data["screenshot_base64"] = result.screenshot
    if result.stdout is not None:
        result_data["stdout"] = result.stdout
    if result.stderr is not None:
        result_data["stderr"] = result.stderr
    if result.exit_code is not None:
        result_data["exit_code"] = result.exit_code

    if result_data:
        action.result = result_data

    db.commit()

    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Command Execution Endpoints
# ---------------------------------------------------------------------------


class ExecuteCommandRequest(BaseModel):
    """Request to execute a command in a VM."""
    command: str = Field(..., min_length=1, max_length=65535)
    shell: str = Field(default="/bin/bash")
    timeout: int = Field(default=30, ge=1, le=300)
    working_dir: Optional[str] = None
    wait_for_result: bool = Field(
        default=True,
        description="If True, wait for command to complete and return result"
    )


class ExecuteCommandResponse(BaseModel):
    """Response from command execution."""
    action_id: str
    status: str
    success: Optional[bool] = None
    exit_code: Optional[int] = None
    stdout: Optional[str] = None
    stderr: Optional[str] = None
    error: Optional[str] = None
    duration_ms: Optional[int] = None


@router.post("/vm/{vm_id}/execute", response_model=ExecuteCommandResponse)
async def execute_command_in_vm(
    vm_id: int,
    request: ExecuteCommandRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user),
):
    """
    Execute a shell command in a VM.

    Queues the command for execution by the VM's bootstrap client.
    If wait_for_result=True, waits up to timeout seconds for completion.
    """
    import asyncio
    import uuid
    from modules.models import ComputerControlSession, ComputerControlAction

    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)
    _require_platform_ecosystem(db, ecosystem_id)

    # Get VM
    vm = db.query(VMInstance).filter(
        VMInstance.id == vm_id,
        VMInstance.ecosystem_id == ecosystem_id,
    ).first()

    if not vm:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="VM not found"
        )

    if vm.status != "running":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"VM is not running (status: {vm.status})"
        )

    if not vm.control_session_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="VM has no active control session"
        )

    # Verify session is connected
    session = db.query(ComputerControlSession).filter(
        ComputerControlSession.session_id == vm.control_session_id,
        ComputerControlSession.connected == True,
    ).first()

    if not session:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="VM control session not connected"
        )

    # Create action record
    action_id = str(uuid.uuid4())
    action = ComputerControlAction(
        action_id=action_id,
        session_id=vm.control_session_id,
        action_type="execute_command",
        action_params={
            "command": request.command,
            "shell": request.shell,
            "timeout": request.timeout,
            "working_dir": request.working_dir,
        },
        status="pending",
        requested_at=datetime.now(timezone.utc),
    )
    db.add(action)
    db.commit()

    if not request.wait_for_result:
        return ExecuteCommandResponse(
            action_id=action_id,
            status="pending",
        )

    # Poll for result
    max_wait = request.timeout + 5  # Extra buffer for network latency
    poll_interval = 0.5
    elapsed = 0.0

    while elapsed < max_wait:
        await asyncio.sleep(poll_interval)
        elapsed += poll_interval

        # Refresh action from DB
        db.refresh(action)

        if action.status in ("completed", "failed"):
            result = action.result or {}
            return ExecuteCommandResponse(
                action_id=action_id,
                status=action.status,
                success=action.status == "completed" and result.get("exit_code", 1) == 0,
                exit_code=result.get("exit_code"),
                stdout=result.get("stdout"),
                stderr=result.get("stderr"),
                error=action.error_message,
                duration_ms=action.duration_ms,
            )

    # Timed out waiting
    return ExecuteCommandResponse(
        action_id=action_id,
        status="timeout",
        error=f"Timed out waiting for command after {max_wait}s",
    )


@router.get("/vm/{vm_id}/execute/{action_id}", response_model=ExecuteCommandResponse)
async def get_command_result(
    vm_id: int,
    action_id: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user),
):
    """Get the result of a previously queued command execution."""
    from modules.models import ComputerControlAction

    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)
    _require_platform_ecosystem(db, ecosystem_id)

    # Verify VM belongs to ecosystem
    vm = db.query(VMInstance).filter(
        VMInstance.id == vm_id,
        VMInstance.ecosystem_id == ecosystem_id,
    ).first()

    if not vm:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="VM not found"
        )

    # Get action
    action = db.query(ComputerControlAction).filter(
        ComputerControlAction.action_id == action_id,
    ).first()

    if not action:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Action not found"
        )

    # Verify action belongs to this VM's session
    if action.session_id != vm.control_session_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Action not found for this VM"
        )

    result = action.result or {}
    return ExecuteCommandResponse(
        action_id=action_id,
        status=action.status,
        success=action.status == "completed" and result.get("exit_code", 1) == 0,
        exit_code=result.get("exit_code"),
        stdout=result.get("stdout"),
        stderr=result.get("stderr"),
        error=action.error_message,
        duration_ms=action.duration_ms,
    )
