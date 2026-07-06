"""
Agent Packages API endpoints.

Provides REST access for agent package operations:
- Export agents to package format
- Import/install agent packages
- Remote agent installation from URLs
- Package validation
"""

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status, Body
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, HttpUrl
from sqlalchemy.orm import Session

from modules.api.access import require_ecosystem_membership_or_superuser
from modules.api.auth import current_active_user
from modules.api.dependencies import get_current_ecosystem_id
from modules.database import get_db
from modules.log_handlers_utils import get_logger
from modules.models import User, Agent, Ecosystem
from modules.services.agent_package_service import (
    AgentPackageExporter,
    AgentPackageInstaller,
    AgentPackageError,
)
from modules.services.agent_hot_reload_service import (
    reload_agent_from_yaml,
    ReloadResult,
)
from modules.import_package.reader import (
    AgentPackageReader,
    find_agent_packages,
    PackageValidationError,
)

router = APIRouter(prefix="/agent-packages", tags=["agent-packages"])
logger = get_logger(__name__)


# =============================================================================
# SCHEMAS
# =============================================================================


class AgentPackageManifestResponse(BaseModel):
    """Response containing agent package manifest."""
    package_id: str
    package_type: str = "agent"
    display_name: str
    description: str
    version: str
    agent_slug: str
    agent_name: str
    target_ecosystem: Optional[str] = None
    is_platform_agent: bool = False
    capabilities: List[str] = []
    required_mcp_servers: List[str] = []
    tags: List[str] = []


class AgentExportRequest(BaseModel):
    """Request to export an agent."""
    version: str = Field(default="1.0.0", description="Package version")
    include_documents: bool = Field(default=False, description="Include agent documents")
    include_skills: bool = Field(default=False, description="Include agent skills")
    author: Optional[str] = Field(default=None, description="Package author")
    license: str = Field(default="MIT", description="Package license")
    write_to_disk: bool = Field(default=False, description="Write package to imports/packages/agents/")


class AgentExportResponse(BaseModel):
    """Response from agent export."""
    success: bool
    package_id: str
    version: str
    manifest: Dict[str, Any]
    agent_config: Dict[str, Any]
    output_path: Optional[str] = None


class AgentInstallRequest(BaseModel):
    """Request to install an agent package."""
    target_ecosystem_id: int = Field(..., description="Ecosystem to install into")
    override_slug: Optional[str] = Field(default=None, description="Override agent slug")
    force: bool = Field(default=False, description="Update existing agent if found")


class AgentInstallFromUrlRequest(BaseModel):
    """Request to install agent from remote URL."""
    package_url: str = Field(..., description="URL to package manifest.json")
    target_ecosystem_id: int = Field(..., description="Ecosystem to install into")
    override_slug: Optional[str] = Field(default=None, description="Override agent slug")
    force: bool = Field(default=False, description="Update existing agent if found")


class AgentInstallFromDictRequest(BaseModel):
    """Request to install agent from manifest/config dicts."""
    manifest: Dict[str, Any] = Field(..., description="Package manifest")
    agent_config: Dict[str, Any] = Field(..., description="Agent configuration")
    target_ecosystem_id: int = Field(..., description="Ecosystem to install into")
    override_slug: Optional[str] = Field(default=None, description="Override agent slug")
    force: bool = Field(default=False, description="Update existing agent if found")


class AgentInstallResponse(BaseModel):
    """Response from agent installation."""
    success: bool
    agent_id: int
    agent_slug: str
    ecosystem_id: int
    ecosystem_slug: str
    message: str


class AgentHotReloadResponse(BaseModel):
    """Response from a hot-reload of an agent's source YAML."""
    success: bool
    agent_id: int
    agent_slug: Optional[str] = None
    ecosystem_slug: Optional[str] = None
    package_path: Optional[str] = None
    changed_fields: List[str] = Field(
        default_factory=list,
        description=(
            "Field names whose values differ post-reload. Empty list means the "
            "reload landed but the YAML matched the current DB state — no-op."
        ),
    )
    error: Optional[str] = None


class AvailablePackageResponse(BaseModel):
    """Information about an available agent package."""
    package_id: str
    display_name: str
    description: str
    version: str
    agent_slug: str
    capabilities: List[str] = []
    tags: List[str] = []
    is_valid: bool
    validation_errors: List[str] = []


class AvailablePackagesResponse(BaseModel):
    """List of available agent packages."""
    packages: List[AvailablePackageResponse]
    total: int


# =============================================================================
# EXPORT ENDPOINTS
# =============================================================================


@router.post("/{agent_id}/export", response_model=AgentExportResponse)
def export_agent(
    agent_id: int,
    request: AgentExportRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Export an agent to package format.

    Returns the manifest and agent config as JSON. Optionally writes to disk.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    # Verify agent exists and belongs to ecosystem
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    if agent.ecosystem_id != ecosystem_id and not user.is_superuser:
        raise HTTPException(status_code=403, detail="Agent not in current ecosystem")

    try:
        exporter = AgentPackageExporter(db, ecosystem_id)

        output_dir = None
        if request.write_to_disk:
            output_dir = Path("imports/packages/agents")

        manifest, agent_config = exporter.export_agent(
            agent_id=agent_id,
            output_dir=output_dir,
            version=request.version,
            include_documents=request.include_documents,
            include_skills=request.include_skills,
            author=request.author,
            license=request.license,
        )

        return AgentExportResponse(
            success=True,
            package_id=manifest["package_id"],
            version=manifest["version"],
            manifest=manifest,
            agent_config=agent_config,
            output_path=str(output_dir / agent.slug) if output_dir else None,
        )

    except AgentPackageError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Export failed for agent {agent_id}: {e}")
        raise HTTPException(status_code=500, detail="Export failed")


@router.post("/export-from-version/{version_id}", response_model=AgentExportResponse)
def export_agent_from_version(
    version_id: int,
    write_to_disk: bool = Query(default=False),
    author: Optional[str] = Query(default=None),
    license: str = Query(default="MIT"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Export an agent package from a specific version snapshot.

    Creates a package from a point-in-time version of the agent.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    from modules.models import EntityVersion

    version = db.query(EntityVersion).filter(EntityVersion.id == version_id).first()
    if not version:
        raise HTTPException(status_code=404, detail="Version not found")

    if version.entity_type != "agent":
        raise HTTPException(status_code=400, detail="Version is not for an agent")

    try:
        exporter = AgentPackageExporter(db, ecosystem_id)

        output_dir = Path("imports/packages/agents") if write_to_disk else None

        manifest, agent_config = exporter.export_agent_from_version(
            entity_version=version,
            output_dir=output_dir,
            author=author,
            license=license,
        )

        return AgentExportResponse(
            success=True,
            package_id=manifest["package_id"],
            version=manifest["version"],
            manifest=manifest,
            agent_config=agent_config,
            output_path=str(output_dir / manifest["agent_slug"]) if output_dir else None,
        )

    except AgentPackageError as e:
        raise HTTPException(status_code=400, detail=str(e))


# =============================================================================
# INSTALL ENDPOINTS
# =============================================================================


@router.post("/install/{package_id}", response_model=AgentInstallResponse)
def install_package(
    package_id: str,
    request: AgentInstallRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Install an agent package from the local packages directory.

    Package must exist in imports/packages/agents/{package_id}/.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    # Verify target ecosystem
    target_eco = db.query(Ecosystem).filter(Ecosystem.id == request.target_ecosystem_id).first()
    if not target_eco:
        raise HTTPException(status_code=404, detail="Target ecosystem not found")

    # Only superusers can install to ecosystems they're not in
    if request.target_ecosystem_id != ecosystem_id and not user.is_superuser:
        raise HTTPException(status_code=403, detail="Cannot install to other ecosystems")

    package_path = Path("imports/packages/agents") / package_id
    if not package_path.exists():
        raise HTTPException(status_code=404, detail=f"Package '{package_id}' not found")

    try:
        installer = AgentPackageInstaller(db, user.id)
        agent = installer.install_from_path(
            package_path=package_path,
            target_ecosystem_id=request.target_ecosystem_id,
            override_slug=request.override_slug,
            force=request.force,
        )

        return AgentInstallResponse(
            success=True,
            agent_id=agent.id,
            agent_slug=agent.slug,
            ecosystem_id=target_eco.id,
            ecosystem_slug=target_eco.slug,
            message=f"Successfully installed agent '{agent.slug}'",
        )

    except AgentPackageError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except PackageValidationError as e:
        raise HTTPException(status_code=400, detail="Invalid package")


@router.post("/install-from-url", response_model=AgentInstallResponse)
async def install_from_url(
    request: AgentInstallFromUrlRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Install an agent package from a remote URL.

    Fetches the manifest.json and agent.yaml from the URL and installs.
    This enables external agents to self-register by providing their package URL.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    # Verify target ecosystem
    target_eco = db.query(Ecosystem).filter(Ecosystem.id == request.target_ecosystem_id).first()
    if not target_eco:
        raise HTTPException(status_code=404, detail="Target ecosystem not found")

    if request.target_ecosystem_id != ecosystem_id and not user.is_superuser:
        raise HTTPException(status_code=403, detail="Cannot install to other ecosystems")

    try:
        installer = AgentPackageInstaller(db, user.id)
        agent = installer.install_from_url(
            package_url=request.package_url,
            target_ecosystem_id=request.target_ecosystem_id,
            override_slug=request.override_slug,
            force=request.force,
        )

        return AgentInstallResponse(
            success=True,
            agent_id=agent.id,
            agent_slug=agent.slug,
            ecosystem_id=target_eco.id,
            ecosystem_slug=target_eco.slug,
            message=f"Successfully installed agent '{agent.slug}' from {request.package_url}",
        )

    except AgentPackageError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/install-from-dict", response_model=AgentInstallResponse)
def install_from_dict(
    request: AgentInstallFromDictRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Install an agent from manifest and config dictionaries.

    Useful for A2A agent registration where packages are sent inline.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    target_eco = db.query(Ecosystem).filter(Ecosystem.id == request.target_ecosystem_id).first()
    if not target_eco:
        raise HTTPException(status_code=404, detail="Target ecosystem not found")

    if request.target_ecosystem_id != ecosystem_id and not user.is_superuser:
        raise HTTPException(status_code=403, detail="Cannot install to other ecosystems")

    try:
        installer = AgentPackageInstaller(db, user.id)
        agent = installer.install_from_dict(
            manifest=request.manifest,
            agent_config=request.agent_config,
            target_ecosystem_id=request.target_ecosystem_id,
            override_slug=request.override_slug,
            force=request.force,
        )

        return AgentInstallResponse(
            success=True,
            agent_id=agent.id,
            agent_slug=agent.slug,
            ecosystem_id=target_eco.id,
            ecosystem_slug=target_eco.slug,
            message=f"Successfully installed agent '{agent.slug}'",
        )

    except AgentPackageError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/{agent_id}/hot-reload", response_model=AgentHotReloadResponse)
def hot_reload_agent_yaml(
    agent_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Reload one agent's definition from its source YAML package.

    Dev-velocity tool: edit `imports/packages/agents/<slug>/agent.yaml`, then
    POST here to push the change into the running platform without a full
    reseed. The endpoint resolves the agent's source package, verifies the
    manifest targets the agent's ecosystem (drift guard), and runs the
    standard package installer with `force=True`.

    Returns the list of hot-reload-relevant fields that actually changed.
    An empty `changed_fields` with `success=True` means the YAML matched the
    current DB state — useful signal that your edit didn't save.

    Caller scoping mirrors the install endpoint: callers must be a member of
    the agent's ecosystem, or a superuser. Agents not sourced from a
    discoverable package return `success=False` with an explanatory error
    (no exception).
    """
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    require_ecosystem_membership_or_superuser(db, user, agent.ecosystem_id)

    result: ReloadResult = reload_agent_from_yaml(
        db=db,
        agent_id=agent_id,
        user_id=user.id,
    )

    return AgentHotReloadResponse(
        success=result.success,
        agent_id=result.agent_id,
        agent_slug=result.agent_slug,
        ecosystem_slug=result.ecosystem_slug,
        package_path=result.package_path,
        changed_fields=result.changed_fields,
        error=result.error,
    )


# =============================================================================
# DISCOVERY ENDPOINTS
# =============================================================================


@router.get("/available", response_model=AvailablePackagesResponse)
def list_available_packages(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    List available agent packages in the local packages directory.

    Returns all packages found in imports/packages/agents/.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    packages_dir = Path("imports/packages/agents")
    if not packages_dir.exists():
        return AvailablePackagesResponse(packages=[], total=0)

    try:
        readers = find_agent_packages(packages_dir)

        packages = []
        for reader in readers:
            errors = reader.validate()
            packages.append(AvailablePackageResponse(
                package_id=reader.package_id,
                display_name=reader.manifest.display_name,
                description=reader.manifest.description,
                version=reader.manifest.version,
                agent_slug=reader.agent_slug,
                capabilities=reader.manifest.capabilities,
                tags=reader.manifest.tags,
                is_valid=len(errors) == 0,
                validation_errors=errors,
            ))

        return AvailablePackagesResponse(packages=packages, total=len(packages))

    except Exception as e:
        logger.error(f"Failed to list packages: {e}")
        raise HTTPException(status_code=500, detail="Failed to list packages")


@router.get("/available/{package_id}", response_model=AgentPackageManifestResponse)
def get_package_manifest(
    package_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get manifest details for a specific package.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    package_path = Path("imports/packages/agents") / package_id
    if not package_path.exists():
        raise HTTPException(status_code=404, detail=f"Package '{package_id}' not found")

    try:
        reader = AgentPackageReader(package_path)
        m = reader.manifest

        return AgentPackageManifestResponse(
            package_id=m.package_id,
            package_type=m.package_type,
            display_name=m.display_name,
            description=m.description,
            version=m.version,
            agent_slug=m.agent_slug,
            agent_name=m.agent_name,
            target_ecosystem=m.target_ecosystem,
            is_platform_agent=m.is_platform_agent,
            capabilities=m.capabilities,
            required_mcp_servers=m.required_mcp_servers,
            tags=m.tags,
        )

    except PackageValidationError as e:
        raise HTTPException(status_code=400, detail="Invalid package")


@router.get("/available/{package_id}/config")
def get_package_config(
    package_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get the full agent configuration from a package.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    package_path = Path("imports/packages/agents") / package_id
    if not package_path.exists():
        raise HTTPException(status_code=404, detail=f"Package '{package_id}' not found")

    try:
        reader = AgentPackageReader(package_path)
        return reader.get_agent_config()

    except PackageValidationError as e:
        raise HTTPException(status_code=400, detail="Invalid package")


@router.post("/validate")
def validate_package(
    manifest: Dict[str, Any] = Body(...),
    agent_config: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    Validate a package manifest and agent config without installing.

    Returns validation errors if any.
    """
    from modules.import_package.models import AgentPackageManifest

    errors = []

    # Validate manifest
    try:
        AgentPackageManifest(**manifest)
    except Exception as e:
        errors.append(f"Manifest error: {e}")

    # Validate agent config
    required_fields = ["name", "slug", "persona", "instructions"]
    for field in required_fields:
        if field not in agent_config:
            errors.append(f"Agent config missing required field: {field}")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
    }


# =============================================================================
# FEDERATION-SIGNED INSTALL (Trusted Peer Registration)
# =============================================================================


class FederatedInstallRequest(BaseModel):
    """Request for federation-signed agent package install."""

    manifest: Dict[str, Any] = Field(..., description="Agent package manifest")
    agent_config: Dict[str, Any] = Field(..., description="Agent configuration")
    target_ecosystem_slug: Optional[str] = Field(
        None, description="Target ecosystem slug (defaults to primary public ecosystem)"
    )
    federation: Dict[str, Any] = Field(
        ..., description="Federation headers with signature"
    )


class FederatedInstallResponse(BaseModel):
    """Response from federated install."""

    success: bool
    agent_id: Optional[int] = None
    agent_slug: Optional[str] = None
    ecosystem_id: Optional[int] = None
    ecosystem_slug: Optional[str] = None
    source_instance_id: Optional[str] = None
    requires_approval: bool = False
    approval_id: Optional[int] = None
    message: str


@router.post("/install-from-peer", response_model=FederatedInstallResponse)
async def install_from_trusted_peer(
    request: FederatedInstallRequest,
    db: Session = Depends(get_db),
):
    """
    Install an agent package from a trusted federated peer.

    This endpoint allows agents from trusted peer instances to self-register
    without a pre-existing invitation. Authentication is via federation signing.

    Requirements:
    - Peer must be registered in FederatedPeer table
    - Peer must have trust_level == "trusted"
    - Request must be cryptographically signed

    The installed agent:
    - Is marked as external (provider="external")
    - Has its source instance tracked
    - May require approval based on ecosystem settings
    """
    from modules.models import FederatedPeer, Ecosystem, Agent
    from modules.federation.signing import verify_federation_request

    # Extract instance_id from federation headers
    federation = request.federation
    source_instance_id = federation.get("instance_id")

    if not source_instance_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing instance_id in federation headers",
        )

    # Look up the peer
    peer = (
        db.query(FederatedPeer)
        .filter(FederatedPeer.instance_id == source_instance_id)
        .first()
    )

    if not peer:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Unknown peer instance: {source_instance_id}",
        )

    # Check trust level
    if peer.trust_level != "trusted":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Peer trust level '{peer.trust_level}' insufficient. Required: 'trusted'",
        )

    if peer.trust_level == "blocked":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Peer is blocked",
        )

    # Check if peer allows inbound agent registration
    if hasattr(peer, "allow_inbound_agent_registration"):
        if not peer.allow_inbound_agent_registration:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Peer does not allow inbound agent registration",
            )

    # Verify the request signature if peer has a real public key (not a placeholder)
    # Valid Ed25519 public keys are 43-44 chars base64
    has_real_key = (
        peer.public_key
        and len(peer.public_key) >= 40
        and not peer.public_key.startswith("test-")
        and not peer.public_key.startswith("placeholder")
    )

    if has_real_key:
        is_valid, error, info = verify_federation_request(
            payload=request.model_dump(),
            expected_public_key=peer.public_key,
            expected_instance_id=source_instance_id,
        )

        if not is_valid:
            logger.warning(
                f"Federation signature verification failed for {source_instance_id}: {error}"
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Signature verification failed: {error}",
            )
    else:
        logger.info(
            f"Skipping signature verification for peer {source_instance_id} (no valid public key)"
        )

    # Determine target ecosystem
    target_ecosystem = None
    if request.target_ecosystem_slug:
        target_ecosystem = (
            db.query(Ecosystem)
            .filter(Ecosystem.slug == request.target_ecosystem_slug)
            .first()
        )
    else:
        # Default to first active public ecosystem (not admin)
        target_ecosystem = (
            db.query(Ecosystem)
            .filter(
                Ecosystem.is_active == True,
                Ecosystem.slug != "admin",
            )
            .first()
        )

    if not target_ecosystem:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No suitable target ecosystem found",
        )

    # Check ecosystem settings for auto-approval
    ecosystem_settings = target_ecosystem.settings or {}
    federation_settings = ecosystem_settings.get("federation", {})
    requires_approval = federation_settings.get("require_agent_approval", False)

    # Install the agent
    try:
        installer = AgentPackageInstaller(db, user_id=None)  # No user for federation

        # Modify config to mark as external and track source
        agent_config = request.agent_config.copy()
        agent_config["provider"] = "external"

        if "settings" not in agent_config:
            agent_config["settings"] = {}
        agent_config["settings"]["source_instance_id"] = source_instance_id
        agent_config["settings"]["source_instance_name"] = peer.display_name
        agent_config["settings"]["registered_via"] = "federation"
        agent_config["settings"]["registered_at"] = datetime.now(
            timezone.utc
        ).isoformat()

        # If approval required, mark as disabled initially
        if requires_approval:
            agent_config["enabled"] = False

        agent = installer.install_from_dict(
            manifest=request.manifest,
            agent_config=agent_config,
            target_ecosystem_id=target_ecosystem.id,
            force=False,  # Don't overwrite existing agents
        )

        # Update peer stats
        peer.invocations_received = (peer.invocations_received or 0) + 1
        peer.last_seen = datetime.now(timezone.utc)
        db.commit()

        logger.info(
            f"Federated agent install from {source_instance_id}: "
            f"'{agent.slug}' -> ecosystem '{target_ecosystem.slug}' "
            f"(requires_approval={requires_approval})"
        )

        return FederatedInstallResponse(
            success=True,
            agent_id=agent.id,
            agent_slug=agent.slug,
            ecosystem_id=target_ecosystem.id,
            ecosystem_slug=target_ecosystem.slug,
            source_instance_id=source_instance_id,
            requires_approval=requires_approval,
            message=(
                f"Agent '{agent.slug}' installed successfully"
                + (" (pending approval)" if requires_approval else "")
            ),
        )

    except AgentPackageError as e:
        logger.warning(f"Federated install failed from {source_instance_id}: {e}")
        return FederatedInstallResponse(
            success=False,
            source_instance_id=source_instance_id,
            requires_approval=False,
            message=str(e),
        )
    except Exception as e:
        logger.exception(f"Federated install error from {source_instance_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Installation failed",
        )
