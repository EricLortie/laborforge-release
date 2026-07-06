"""
Organizational Structure API endpoints.

Provides REST access to organizational roles, routing, and delegation:
- Role management (CRUD)
- Role installation and assignment
- Intelligent routing
- Contract Net Protocol delegation
- Org/work charts and coverage reports
"""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from modules.api.access import require_ecosystem_membership_or_superuser, require_ecosystem_admin_or_superuser
from modules.api.auth import current_active_user
from modules.api.dependencies import get_current_ecosystem_id
from modules.database import get_db
from modules.log_handlers_utils import get_logger
from modules.models import User, OrgRole, OrgRoleInstall, OrgRoleAssignment, OrgRoutingRule, EcosystemFrontendSlot, Team
from modules.schemas.org_structure import (
    OrgRoleCreate,
    OrgRoleUpdate,
    OrgRoleResponse,
    OrgRoleInstallCreate,
    OrgRoleInstallUpdate,
    OrgRoleInstallResponse,
    OrgRoleAssignmentCreate,
    OrgRoleAssignmentUpdate,
    OrgRoleAssignmentResponse,
    OrgRoutingRuleCreate,
    OrgRoutingRuleUpdate,
    OrgRoutingRuleResponse,
    RoutingRequest,
    RoutingResult,
    DelegationCreate,
    DelegationUpdate,
    DelegationResponse,
    EscalationRequest,
    EscalationResult,
    OrgChart,
    WorkChart,
    CoverageReport,
    EcosystemFrontendSlotCreate,
    EcosystemFrontendSlotUpdate,
    EcosystemFrontendSlotResponse,
    FrontendSlotAgent,
    EcosystemFrontendSlotsResponse,
    # Team schemas
    TeamCreate,
    TeamUpdate,
    TeamResponse,
    TeamWithMembersResponse,
    TeamMemberResponse,
    TeamMembershipCreate,
    TeamMembershipUpdate,
    TeamHierarchy,
    TeamRoutingRequest,
    TeamRoutingResult,
)
from modules.services.org_structure_service import OrgStructureService
from modules.services.org_routing_engine import OrgRoutingEngine

router = APIRouter(prefix="/org", tags=["org-structure"])
logger = get_logger(__name__)


# =============================================================================
# ROLE ENDPOINTS
# =============================================================================


@router.get("/roles", response_model=List[OrgRoleResponse])
def list_roles(
    scope: Optional[str] = Query(None, description="Filter by scope: platform, ecosystem, team"),
    category: Optional[str] = Query(None, description="Filter by category: executive, support, technical, etc."),
    temporal_layer: Optional[str] = Query(None, description="Filter by layer: strategic, tactical, reactive"),
    include_system: bool = Query(True, description="Include system roles"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    List organizational roles.

    Returns roles visible to the current ecosystem including:
    - System roles (visible to all)
    - Ecosystem-owned roles
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    roles = service.list_roles(
        scope=scope,
        category=category,
        temporal_layer=temporal_layer,
        include_system=include_system,
    )

    return [OrgRoleResponse.model_validate(role.to_dict()) for role in roles]


@router.get("/roles/{role_slug}", response_model=OrgRoleResponse)
def get_role(
    role_slug: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get a specific role by slug."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    role = service.get_role(role_slug)

    if not role:
        raise HTTPException(status_code=404, detail=f"Role not found: {role_slug}")

    return OrgRoleResponse.model_validate(role.to_dict())


@router.post("/roles", response_model=OrgRoleResponse, status_code=status.HTTP_201_CREATED)
def create_role(
    role_data: OrgRoleCreate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Create a new organizational role.

    Only ecosystem admins or superusers can create roles.
    """
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)

    # Check for existing role with same slug
    existing = service.get_role(role_data.slug)
    if existing:
        raise HTTPException(
            status_code=400,
            detail=f"Role with slug '{role_data.slug}' already exists",
        )

    role = service.create_role(
        slug=role_data.slug,
        display_name=role_data.display_name,
        description=role_data.description,
        scope=role_data.scope.value if hasattr(role_data.scope, 'value') else str(role_data.scope),
        temporal_layer=role_data.temporal_layer.value if hasattr(role_data.temporal_layer, 'value') else str(role_data.temporal_layer),
        category=role_data.category.value if role_data.category and hasattr(role_data.category, 'value') else role_data.category,
        authority_config=role_data.authority_config.model_dump() if role_data.authority_config else {},
        routing_config=role_data.routing_config.model_dump() if role_data.routing_config else {},
        required_jobs=role_data.required_jobs,
        visibility=role_data.visibility,
        is_system=role_data.is_system,
        federated=role_data.federated,
        federation_config=role_data.federation_config,
    )

    return OrgRoleResponse.model_validate(role.to_dict())


@router.put("/roles/{role_slug}", response_model=OrgRoleResponse)
def update_role(
    role_slug: str,
    role_data: OrgRoleUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Update an existing role."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    role = service.get_role(role_slug)

    if not role:
        raise HTTPException(status_code=404, detail=f"Role not found: {role_slug}")

    # Build updates dict
    updates = {}
    if role_data.display_name is not None:
        updates["display_name"] = role_data.display_name
    if role_data.description is not None:
        updates["description"] = role_data.description
    if role_data.scope is not None:
        updates["scope"] = role_data.scope.value if hasattr(role_data.scope, 'value') else str(role_data.scope)
    if role_data.temporal_layer is not None:
        updates["temporal_layer"] = role_data.temporal_layer.value if hasattr(role_data.temporal_layer, 'value') else str(role_data.temporal_layer)
    if role_data.category is not None:
        updates["category"] = role_data.category.value if hasattr(role_data.category, 'value') else str(role_data.category)
    if role_data.authority_config is not None:
        updates["authority_config"] = role_data.authority_config.model_dump()
    if role_data.routing_config is not None:
        updates["routing_config"] = role_data.routing_config.model_dump()
    if role_data.required_jobs is not None:
        updates["required_jobs"] = role_data.required_jobs
    if role_data.visibility is not None:
        updates["visibility"] = role_data.visibility
    if role_data.is_active is not None:
        updates["is_active"] = role_data.is_active
    if role_data.federated is not None:
        updates["federated"] = role_data.federated
    if role_data.federation_config is not None:
        updates["federation_config"] = role_data.federation_config

    updated_role = service.update_role(role.id, **updates)
    return OrgRoleResponse.model_validate(updated_role.to_dict())


@router.delete("/roles/{role_slug}", status_code=status.HTTP_204_NO_CONTENT)
def delete_role(
    role_slug: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Delete (deactivate) a role."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    role = service.get_role(role_slug)

    if not role:
        raise HTTPException(status_code=404, detail=f"Role not found: {role_slug}")

    if role.is_system:
        raise HTTPException(status_code=400, detail="Cannot delete system roles")

    service.delete_role(role.id)


@router.get("/roles/{role_slug}/agents", response_model=List[OrgRoleAssignmentResponse])
def get_role_agents(
    role_slug: str,
    include_backups: bool = Query(True, description="Include backup assignments"),
    include_delegates: bool = Query(True, description="Include delegated assignments"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get agents assigned to a role."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    agents = service.get_role_agents(
        role_slug,
        include_backups=include_backups,
        include_delegates=include_delegates,
    )

    return [
        OrgRoleAssignmentResponse.model_validate(a.assignment.to_dict())
        for a in agents
    ]


# =============================================================================
# ROLE INSTALLATION ENDPOINTS
# =============================================================================


@router.get("/installs", response_model=List[OrgRoleInstallResponse])
def list_role_installs(
    status: Optional[str] = Query("active", description="Filter by status"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """List role installations for the current ecosystem."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    installs = service.list_role_installs(status=status)

    return [OrgRoleInstallResponse.model_validate(i.to_dict()) for i in installs]


@router.post("/installs", response_model=OrgRoleInstallResponse, status_code=status.HTTP_201_CREATED)
def install_role(
    install_data: OrgRoleInstallCreate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Install a role in the current ecosystem."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)

    # Verify role exists
    role = service.get_role_by_id(install_data.role_id)
    if not role:
        raise HTTPException(status_code=404, detail=f"Role not found: {install_data.role_id}")

    install = service.install_role(
        role_id=install_data.role_id,
        config_overrides=install_data.config_overrides,
        priority=install_data.priority,
    )

    return OrgRoleInstallResponse.model_validate(install.to_dict())


@router.put("/installs/{install_id}", response_model=OrgRoleInstallResponse)
def update_role_install(
    install_id: int,
    install_data: OrgRoleInstallUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Update a role installation."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    install = db.query(OrgRoleInstall).filter(
        OrgRoleInstall.id == install_id,
        OrgRoleInstall.ecosystem_id == ecosystem_id,
    ).first()

    if not install:
        raise HTTPException(status_code=404, detail=f"Install not found: {install_id}")

    if install_data.status is not None:
        install.status = install_data.status
    if install_data.config_overrides is not None:
        install.config_overrides = install_data.config_overrides
    if install_data.priority is not None:
        install.priority = install_data.priority

    db.commit()
    db.refresh(install)

    return OrgRoleInstallResponse.model_validate(install.to_dict())


@router.get("/installs/{install_id}", response_model=OrgRoleInstallResponse)
def get_role_install(
    install_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get a specific role installation by ID."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    install = service.get_role_install_by_id(install_id)

    if not install:
        raise HTTPException(status_code=404, detail=f"Install not found: {install_id}")

    return OrgRoleInstallResponse.model_validate(install.to_dict())


@router.delete("/installs/{install_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_role_install(
    install_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Delete (disable) a role installation."""
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    install = service.get_role_install_by_id(install_id)

    if not install:
        raise HTTPException(status_code=404, detail=f"Install not found: {install_id}")

    success = service.delete_role_install(install_id)
    if not success:
        raise HTTPException(status_code=500, detail="Failed to delete role install")


# =============================================================================
# ROLE ASSIGNMENT ENDPOINTS
# =============================================================================


@router.post("/roles/{role_slug}/assign", response_model=OrgRoleAssignmentResponse, status_code=status.HTTP_201_CREATED)
def assign_to_role(
    role_slug: str,
    assignment_data: OrgRoleAssignmentCreate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Assign an agent OR user to a role.

    Either agent_id or user_id must be provided, but not both.
    For AI agent assignments, provide agent_id.
    For human user assignments, provide user_id.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    # Validate polymorphic assignment
    if (assignment_data.agent_id is None) == (assignment_data.user_id is None):
        raise HTTPException(
            status_code=400,
            detail="Exactly one of agent_id or user_id must be provided"
        )

    service = OrgStructureService(db, ecosystem_id, user.id)

    # Get role install
    install = service.get_role_install(role_slug)
    if not install:
        # Try to auto-install the role
        role = service.get_role(role_slug)
        if not role:
            raise HTTPException(status_code=404, detail=f"Role not found: {role_slug}")
        install = service.install_role(role.id)

    assignment = service.assign_agent_to_role(
        agent_id=assignment_data.agent_id,
        user_id=assignment_data.user_id,
        role_install_id=install.id,
        priority=assignment_data.priority,
        assignment_type=assignment_data.assignment_type.value if hasattr(assignment_data.assignment_type, 'value') else str(assignment_data.assignment_type),
        available_hours=assignment_data.available_hours.model_dump() if assignment_data.available_hours else None,
    )

    return OrgRoleAssignmentResponse.model_validate(assignment.to_dict())


@router.delete("/roles/{role_slug}/assign/{agent_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_agent_from_role(
    role_slug: str,
    agent_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Remove an agent from a role."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)

    install = service.get_role_install(role_slug)
    if not install:
        raise HTTPException(status_code=404, detail=f"Role not installed: {role_slug}")

    success = service.remove_agent_from_role(agent_id=agent_id, role_install_id=install.id)
    if not success:
        raise HTTPException(status_code=404, detail="Assignment not found")


@router.delete("/roles/{role_slug}/assign/user/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_user_from_role(
    role_slug: str,
    user_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Remove a user from a role."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)

    install = service.get_role_install(role_slug)
    if not install:
        raise HTTPException(status_code=404, detail=f"Role not installed: {role_slug}")

    success = service.remove_agent_from_role(user_id=user_id, role_install_id=install.id)
    if not success:
        raise HTTPException(status_code=404, detail="Assignment not found")


@router.get("/roles/{role_slug}/assignments", response_model=List[OrgRoleAssignmentResponse])
def list_role_assignments(
    role_slug: str,
    include_inactive: bool = Query(False, description="Include inactive assignments"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    List all assignments for a role.

    Returns all agents and users assigned to the specified role.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    assignments = service.list_role_assignments(role_slug, include_inactive=include_inactive)

    return [OrgRoleAssignmentResponse.model_validate(a.to_dict()) for a in assignments]


@router.put("/roles/{role_slug}/assignments/{assignment_id}", response_model=OrgRoleAssignmentResponse)
def update_role_assignment(
    role_slug: str,
    assignment_id: int,
    assignment_data: OrgRoleAssignmentUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Update a role assignment.

    Allows updating priority, assignment_type, available_hours, and is_active.
    """
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)

    # Verify assignment belongs to this role
    assignment = service.get_role_assignment_by_id(assignment_id)
    if not assignment:
        raise HTTPException(status_code=404, detail=f"Assignment not found: {assignment_id}")

    # Build updates dict
    updates = {}
    if assignment_data.priority is not None:
        updates["priority"] = assignment_data.priority
    if assignment_data.assignment_type is not None:
        updates["assignment_type"] = assignment_data.assignment_type.value if hasattr(assignment_data.assignment_type, 'value') else str(assignment_data.assignment_type)
    if assignment_data.available_hours is not None:
        updates["available_hours"] = assignment_data.available_hours.model_dump()
    if assignment_data.is_active is not None:
        updates["is_active"] = assignment_data.is_active

    updated_assignment = service.update_role_assignment(assignment_id, **updates)
    return OrgRoleAssignmentResponse.model_validate(updated_assignment.to_dict())


# =============================================================================
# ROUTING ENDPOINTS
# =============================================================================


@router.post("/route", response_model=RoutingResult)
def route_inquiry(
    request: RoutingRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Route an inquiry to the appropriate agent.

    Uses OrgRoutingEngine for scored rule matching and agent selection.
    Returns the target agent and role with routing reasoning.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    # Use OrgRoutingEngine for better scored matching and selection modes
    engine = OrgRoutingEngine(db, ecosystem_id)
    decision = engine.route(request)

    # Convert RoutingDecision to RoutingResult for API response
    return RoutingResult(
        success=decision.success,
        target_agent_id=decision.target_agent_id,
        target_agent_slug=decision.target_agent_slug,
        target_agent_name=None,  # Engine doesn't include name, frontend can resolve
        target_role_slug=decision.target_role_slug,
        matched_rule_slug=decision.matched_rules[0].rule.slug if decision.matched_rules else None,
        routing_path=decision.decision_path,
        fallback_agents=decision.fallback_options,
        message=decision.message,
    )


@router.get("/routing-rules", response_model=List[OrgRoutingRuleResponse])
def list_routing_rules(
    include_platform: bool = Query(True, description="Include platform-wide rules"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """List routing rules for the current ecosystem."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    rules = service.list_routing_rules(
        ecosystem_id=ecosystem_id,
        include_platform=include_platform,
    )

    return [OrgRoutingRuleResponse.model_validate(r.to_dict()) for r in rules]


@router.post("/routing-rules", response_model=OrgRoutingRuleResponse, status_code=status.HTTP_201_CREATED)
def create_routing_rule(
    rule_data: OrgRoutingRuleCreate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Create a new routing rule. Admin/owner only — routing rules control task delegation and escalation paths."""
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)

    rule = service.create_routing_rule(
        slug=rule_data.slug,
        display_name=rule_data.display_name,
        description=rule_data.description,
        match_config=rule_data.match_config.model_dump(),
        target_role_slug=rule_data.target_role_slug,
        fallback_role_slug=rule_data.fallback_role_slug,
        routing_behavior=rule_data.routing_behavior.model_dump() if rule_data.routing_behavior else {},
        priority=rule_data.priority,
        ecosystem_id=ecosystem_id,
    )

    return OrgRoutingRuleResponse.model_validate(rule.to_dict())


@router.get("/routing-rules/{rule_slug}", response_model=OrgRoutingRuleResponse)
def get_routing_rule(
    rule_slug: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get a specific routing rule by slug."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    rule = service.get_routing_rule(rule_slug)

    if not rule:
        raise HTTPException(status_code=404, detail=f"Routing rule not found: {rule_slug}")

    return OrgRoutingRuleResponse.model_validate(rule.to_dict())


@router.put("/routing-rules/{rule_slug}", response_model=OrgRoutingRuleResponse)
def update_routing_rule(
    rule_slug: str,
    rule_data: OrgRoutingRuleUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Update a routing rule."""
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    rule = service.get_routing_rule(rule_slug)

    if not rule:
        raise HTTPException(status_code=404, detail=f"Routing rule not found: {rule_slug}")

    # Build updates dict
    updates = {}
    if rule_data.display_name is not None:
        updates["display_name"] = rule_data.display_name
    if rule_data.description is not None:
        updates["description"] = rule_data.description
    if rule_data.match_config is not None:
        updates["match_config"] = rule_data.match_config.model_dump()
    if rule_data.target_role_slug is not None:
        updates["target_role_slug"] = rule_data.target_role_slug
    if rule_data.fallback_role_slug is not None:
        updates["fallback_role_slug"] = rule_data.fallback_role_slug
    if rule_data.routing_behavior is not None:
        updates["routing_behavior"] = rule_data.routing_behavior.model_dump()
    if rule_data.priority is not None:
        updates["priority"] = rule_data.priority
    if rule_data.is_active is not None:
        updates["is_active"] = rule_data.is_active

    updated_rule = service.update_routing_rule(rule.id, **updates)
    return OrgRoutingRuleResponse.model_validate(updated_rule.to_dict())


@router.delete("/routing-rules/{rule_slug}", status_code=status.HTTP_204_NO_CONTENT)
def delete_routing_rule(
    rule_slug: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Delete (deactivate) a routing rule."""
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    rule = service.get_routing_rule(rule_slug)

    if not rule:
        raise HTTPException(status_code=404, detail=f"Routing rule not found: {rule_slug}")

    success = service.delete_routing_rule(rule.id)
    if not success:
        raise HTTPException(status_code=500, detail="Failed to delete routing rule")


# =============================================================================
# DELEGATION ENDPOINTS
# =============================================================================


@router.post("/delegate", response_model=DelegationResponse, status_code=status.HTTP_201_CREATED)
async def delegate_to_role(
    delegation_data: DelegationCreate,
    from_agent_id: int = Query(..., description="ID of the delegating agent"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Delegate work to an agent with a specific role.

    Uses Contract Net Protocol:
    1. Finds available agents with target role
    2. Selects best available agent
    3. Creates tracked delegation
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    if not delegation_data.target_role_slug and not delegation_data.to_agent_id:
        raise HTTPException(
            status_code=400,
            detail="Either target_role_slug or to_agent_id is required",
        )

    service = OrgStructureService(db, ecosystem_id, user.id)

    delegation = await service.delegate_to_role(
        from_agent_id=from_agent_id,
        target_role_slug=delegation_data.target_role_slug or "support",
        task_description=delegation_data.task_description,
        delegation_type=delegation_data.delegation_type.value if hasattr(delegation_data.delegation_type, 'value') else str(delegation_data.delegation_type),
        task_context=delegation_data.task_context,
        conversation_id=delegation_data.conversation_id,
        urgency=delegation_data.urgency.value if hasattr(delegation_data.urgency, 'value') else str(delegation_data.urgency),
        expires_in_hours=delegation_data.expires_in_hours,
    )

    return DelegationResponse.model_validate(delegation.to_dict())


@router.post("/escalate", response_model=EscalationResult)
async def escalate_issue(
    escalation_data: EscalationRequest,
    from_agent_id: int = Query(..., description="ID of the escalating agent"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Escalate an issue to the appropriate higher authority.

    Follows the escalation chain defined in role configuration.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)

    result = await service.escalate(
        from_agent_id=from_agent_id,
        reason=escalation_data.reason,
        context=escalation_data.context,
        severity=escalation_data.severity.value if hasattr(escalation_data.severity, 'value') else str(escalation_data.severity),
        target_level=escalation_data.target_level,
        conversation_id=escalation_data.conversation_id,
    )

    return result


@router.get("/delegations", response_model=List[DelegationResponse])
def list_delegations(
    agent_id: Optional[int] = Query(None, description="Filter by agent ID"),
    direction: str = Query("both", description="Filter direction: from, to, both"),
    status: Optional[str] = Query(None, description="Filter by status"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """List delegations for the ecosystem."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    delegations = service.list_delegations(
        agent_id=agent_id,
        direction=direction,
        status=status,
    )

    return [DelegationResponse.model_validate(d.to_dict()) for d in delegations]


@router.get("/delegations/{delegation_id}", response_model=DelegationResponse)
def get_delegation(
    delegation_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get a specific delegation."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    delegation = service.get_delegation(delegation_id)

    if not delegation:
        raise HTTPException(status_code=404, detail=f"Delegation not found: {delegation_id}")

    return DelegationResponse.model_validate(delegation.to_dict())


@router.put("/delegations/{delegation_id}", response_model=DelegationResponse)
def update_delegation(
    delegation_id: int,
    delegation_data: DelegationUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Update a delegation status."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)

    delegation = service.update_delegation_status(
        delegation_id=delegation_id,
        status=delegation_data.status.value if delegation_data.status and hasattr(delegation_data.status, 'value') else str(delegation_data.status) if delegation_data.status else None,
        result_summary=delegation_data.result_summary,
        result_data=delegation_data.result_data,
        satisfaction_rating=delegation_data.satisfaction_rating,
    )

    if not delegation:
        raise HTTPException(status_code=404, detail=f"Delegation not found: {delegation_id}")

    return DelegationResponse.model_validate(delegation.to_dict())


# =============================================================================
# ORG CHART ENDPOINTS
# =============================================================================


@router.get("/chart", response_model=OrgChart)
def get_org_chart(
    include_platform_roles: bool = Query(True, description="Include platform-wide roles"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get the organizational structure chart.

    Returns a tree of roles with assigned agents.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    chart = service.get_org_chart(include_platform_roles=include_platform_roles)

    return chart


@router.get("/work-chart", response_model=WorkChart)
def get_work_chart(
    time_window: str = Query("week", description="Time window: day, week, month"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get task-focused work chart.

    Shows who's doing what, active delegations, and routing patterns.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    chart = service.get_work_chart(time_window=time_window)

    return chart


@router.get("/coverage", response_model=CoverageReport)
def get_role_coverage(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get role coverage report.

    Shows which roles are filled, understaffed, or vacant.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    report = service.get_role_coverage()

    return report


# =============================================================================
# ROUTING ANALYTICS
# =============================================================================


@router.get("/routing-stats")
def get_routing_stats(
    days: int = Query(7, description="Number of days to analyze"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get routing statistics for the ecosystem."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    engine = OrgRoutingEngine(db, ecosystem_id)
    stats = engine.get_routing_stats(days=days)

    return stats


# =============================================================================
# FRONTEND SLOT ENDPOINTS
# =============================================================================


@router.get("/frontend-slots", response_model=EcosystemFrontendSlotsResponse)
def get_all_frontend_slots(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get all configured frontend slots with resolved agents.

    Returns a map of slot_name to resolved agent for each configured slot.
    This is the primary endpoint for frontend to fetch all display agents.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    slots_data = service.get_all_frontend_slots()

    return slots_data


@router.get("/frontend-slots/{slot_name}", response_model=Optional[FrontendSlotAgent])
def get_frontend_slot_agent(
    slot_name: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get the agent for a specific frontend slot.

    Resolution order:
    1. Direct agent_id override
    2. Role-based lookup (role_slug -> assigned agent)
    3. Fallback agent
    4. Ecosystem primary_agent (if fallback_to_primary=True)

    Returns null if no agent can be resolved.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    agent = service.get_frontend_slot_agent(slot_name)

    return agent


@router.get("/frontend-slots-config", response_model=List[EcosystemFrontendSlotResponse])
def list_frontend_slot_configs(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    List all frontend slot configurations for the ecosystem.

    Returns the raw configuration records, not resolved agents.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    slots = db.query(EcosystemFrontendSlot).filter(
        EcosystemFrontendSlot.ecosystem_id == ecosystem_id,
    ).all()

    return [EcosystemFrontendSlotResponse.model_validate(s.to_dict()) for s in slots]


@router.post("/frontend-slots", response_model=EcosystemFrontendSlotResponse, status_code=status.HTTP_201_CREATED)
def create_frontend_slot(
    slot_data: EcosystemFrontendSlotCreate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Create a frontend slot configuration.

    Define which role or agent should appear in a specific frontend position.
    """
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)

    # Check for existing slot
    existing = db.query(EcosystemFrontendSlot).filter(
        EcosystemFrontendSlot.ecosystem_id == ecosystem_id,
        EcosystemFrontendSlot.slot_name == slot_data.slot_name,
    ).first()

    if existing:
        raise HTTPException(
            status_code=400,
            detail=f"Frontend slot '{slot_data.slot_name}' already exists for this ecosystem",
        )

    slot = EcosystemFrontendSlot(
        ecosystem_id=ecosystem_id,
        slot_name=slot_data.slot_name,
        role_slug=slot_data.role_slug,
        agent_id=slot_data.agent_id,
        fallback_to_primary=slot_data.fallback_to_primary,
        fallback_agent_id=slot_data.fallback_agent_id,
        config=slot_data.config.model_dump() if slot_data.config else {},
        is_active=True,
    )
    db.add(slot)
    db.commit()
    db.refresh(slot)

    return EcosystemFrontendSlotResponse.model_validate(slot.to_dict())


@router.put("/frontend-slots/{slot_name}", response_model=EcosystemFrontendSlotResponse)
def update_frontend_slot(
    slot_name: str,
    slot_data: EcosystemFrontendSlotUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Update a frontend slot configuration."""
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)

    slot = db.query(EcosystemFrontendSlot).filter(
        EcosystemFrontendSlot.ecosystem_id == ecosystem_id,
        EcosystemFrontendSlot.slot_name == slot_name,
    ).first()

    if not slot:
        raise HTTPException(status_code=404, detail=f"Frontend slot not found: {slot_name}")

    if slot_data.role_slug is not None:
        slot.role_slug = slot_data.role_slug
    if slot_data.agent_id is not None:
        slot.agent_id = slot_data.agent_id
    if slot_data.fallback_to_primary is not None:
        slot.fallback_to_primary = slot_data.fallback_to_primary
    if slot_data.fallback_agent_id is not None:
        slot.fallback_agent_id = slot_data.fallback_agent_id
    if slot_data.config is not None:
        slot.config = slot_data.config.model_dump()
    if slot_data.is_active is not None:
        slot.is_active = slot_data.is_active

    db.commit()
    db.refresh(slot)

    return EcosystemFrontendSlotResponse.model_validate(slot.to_dict())


@router.delete("/frontend-slots/{slot_name}", status_code=status.HTTP_204_NO_CONTENT)
def delete_frontend_slot(
    slot_name: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Delete a frontend slot configuration."""
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)

    slot = db.query(EcosystemFrontendSlot).filter(
        EcosystemFrontendSlot.ecosystem_id == ecosystem_id,
        EcosystemFrontendSlot.slot_name == slot_name,
    ).first()

    if not slot:
        raise HTTPException(status_code=404, detail=f"Frontend slot not found: {slot_name}")

    db.delete(slot)
    db.commit()


# =============================================================================
# TEAM ENDPOINTS
# =============================================================================


@router.get("/teams", response_model=List[TeamResponse])
def list_teams(
    team_type: Optional[str] = Query(None, description="Filter by type: team, department, all"),
    parent_team_slug: Optional[str] = Query(None, description="Filter to children of this team"),
    include_inactive: bool = Query(False, description="Include inactive teams"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    List teams in the ecosystem.

    Returns teams filtered by type and/or parent.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    teams = service.list_teams(
        team_type=team_type,
        parent_team_slug=parent_team_slug,
        include_inactive=include_inactive,
    )

    return [TeamResponse.model_validate(t.to_dict()) for t in teams]


@router.get("/teams/tree", response_model=TeamHierarchy)
def get_team_hierarchy(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get full team hierarchy tree for the ecosystem.

    Returns nested structure showing departments and their child teams.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    return service.get_team_hierarchy()


@router.get("/teams/{team_slug}", response_model=TeamWithMembersResponse)
def get_team(
    team_slug: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get team details including members."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    team = service.get_team(team_slug)

    if not team:
        raise HTTPException(status_code=404, detail=f"Team not found: {team_slug}")

    # Build response with members
    members = service.get_team_members(team_slug)
    member_responses = [TeamMemberResponse.model_validate(m.to_dict()) for m in members]

    # Find lead
    lead = None
    lead_membership = team.get_lead()
    if lead_membership:
        lead = TeamMemberResponse.model_validate(lead_membership.to_dict())

    # Get parent team slug if exists
    parent_team_slug = None
    if team.parent_team_id:
        parent = service.get_team_by_id(team.parent_team_id)
        if parent:
            parent_team_slug = parent.slug

    response_dict = team.to_dict()
    response_dict["parent_team_slug"] = parent_team_slug
    response_dict["members"] = [m.to_dict() for m in members]
    response_dict["lead"] = lead_membership.to_dict() if lead_membership else None

    return TeamWithMembersResponse.model_validate(response_dict)


@router.post("/teams", response_model=TeamResponse, status_code=status.HTTP_201_CREATED)
def create_team(
    team_data: TeamCreate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Create a new team.

    Only ecosystem admins or superusers can create teams.
    """
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)

    # Check for existing team with same slug
    existing = service.get_team(team_data.slug)
    if existing:
        raise HTTPException(
            status_code=400,
            detail=f"Team with slug '{team_data.slug}' already exists",
        )

    team = service.create_team(
        slug=team_data.slug,
        display_name=team_data.display_name,
        team_type=team_data.team_type.value if hasattr(team_data.team_type, 'value') else str(team_data.team_type),
        description=team_data.description,
        parent_team_slug=team_data.parent_team_slug,
        authority_config=team_data.authority_config,
        settings=team_data.settings,
    )

    return TeamResponse.model_validate(team.to_dict())


@router.put("/teams/{team_slug}", response_model=TeamResponse)
def update_team(
    team_slug: str,
    team_data: TeamUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Update an existing team."""
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    team = service.get_team(team_slug)

    if not team:
        raise HTTPException(status_code=404, detail=f"Team not found: {team_slug}")

    # Build updates dict
    updates = {}
    if team_data.display_name is not None:
        updates["display_name"] = team_data.display_name
    if team_data.description is not None:
        updates["description"] = team_data.description
    if team_data.team_type is not None:
        updates["team_type"] = team_data.team_type.value if hasattr(team_data.team_type, 'value') else str(team_data.team_type)
    if team_data.parent_team_slug is not None:
        updates["parent_team_slug"] = team_data.parent_team_slug
    if team_data.authority_config is not None:
        updates["authority_config"] = team_data.authority_config
    if team_data.settings is not None:
        updates["settings"] = team_data.settings
    if team_data.is_active is not None:
        updates["is_active"] = team_data.is_active

    updated_team = service.update_team(team.id, **updates)
    return TeamResponse.model_validate(updated_team.to_dict())


@router.delete("/teams/{team_slug}", status_code=status.HTTP_204_NO_CONTENT)
def delete_team(
    team_slug: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Delete (deactivate) a team."""
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    team = service.get_team(team_slug)

    if not team:
        raise HTTPException(status_code=404, detail=f"Team not found: {team_slug}")

    service.delete_team(team.id)


@router.get("/teams/{team_slug}/members", response_model=List[TeamMemberResponse])
def get_team_members(
    team_slug: str,
    include_inactive: bool = Query(False, description="Include inactive memberships"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get all members of a team."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    team = service.get_team(team_slug)

    if not team:
        raise HTTPException(status_code=404, detail=f"Team not found: {team_slug}")

    members = service.get_team_members(team_slug, include_inactive=include_inactive)
    return [TeamMemberResponse.model_validate(m.to_dict()) for m in members]


@router.post("/teams/{team_slug}/members", response_model=TeamMemberResponse, status_code=status.HTTP_201_CREATED)
def add_team_member(
    team_slug: str,
    member_data: TeamMembershipCreate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Add a member to a team.

    Specify either agent_slug OR user_email (not both).
    """
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)

    if not member_data.agent_slug and not member_data.user_email:
        raise HTTPException(
            status_code=400,
            detail="Either agent_slug or user_email is required",
        )

    service = OrgStructureService(db, ecosystem_id, user.id)
    team = service.get_team(team_slug)

    if not team:
        raise HTTPException(status_code=404, detail=f"Team not found: {team_slug}")

    membership = service.add_team_member(
        team_slug=team_slug,
        agent_slug=member_data.agent_slug,
        user_email=member_data.user_email,
        membership_role=member_data.membership_role.value if hasattr(member_data.membership_role, 'value') else str(member_data.membership_role),
    )

    if not membership:
        raise HTTPException(
            status_code=400,
            detail="Could not add member (agent/user not found or invalid)",
        )

    return TeamMemberResponse.model_validate(membership.to_dict())


@router.put("/teams/{team_slug}/members/{member_id}", response_model=TeamMemberResponse)
def update_team_member(
    team_slug: str,
    member_id: int,
    member_data: TeamMembershipUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Update a team membership (role or active status)."""
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)

    membership = service.update_team_membership(
        membership_id=member_id,
        membership_role=member_data.membership_role.value if member_data.membership_role and hasattr(member_data.membership_role, 'value') else (str(member_data.membership_role) if member_data.membership_role else None),
        is_active=member_data.is_active,
    )

    if not membership:
        raise HTTPException(status_code=404, detail=f"Membership not found: {member_id}")

    return TeamMemberResponse.model_validate(membership.to_dict())


@router.delete("/teams/{team_slug}/members/{member_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_team_member(
    team_slug: str,
    member_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Remove a member from a team (soft delete)."""
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)

    success = service.remove_team_member(member_id)
    if not success:
        raise HTTPException(status_code=404, detail=f"Membership not found: {member_id}")


@router.get("/teams/{team_slug}/children", response_model=List[TeamResponse])
def get_team_children(
    team_slug: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get direct child teams of a team."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    team = service.get_team(team_slug)

    if not team:
        raise HTTPException(status_code=404, detail=f"Team not found: {team_slug}")

    children = service.get_team_children(team_slug)
    return [TeamResponse.model_validate(t.to_dict()) for t in children]


@router.get("/teams/{team_slug}/ancestors", response_model=List[TeamResponse])
def get_team_ancestors(
    team_slug: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get parent chain (ancestors) for breadcrumbs."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    team = service.get_team(team_slug)

    if not team:
        raise HTTPException(status_code=404, detail=f"Team not found: {team_slug}")

    ancestors = service.get_team_ancestors(team_slug)
    return [TeamResponse.model_validate(t.to_dict()) for t in ancestors]


@router.get("/my-teams", response_model=List[TeamResponse])
def get_my_teams(
    agent_id: Optional[int] = Query(None, description="Agent ID (for agent callers)"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get teams the current user or agent belongs to."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    teams = service.get_my_teams(agent_id=agent_id, user_id=user.id)

    return [TeamResponse.model_validate(t.to_dict()) for t in teams]


@router.get("/agents/{agent_id}/teams", response_model=List[TeamResponse])
def get_agent_teams(
    agent_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get teams an agent belongs to."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)
    teams = service.get_agent_teams(agent_id)

    return [TeamResponse.model_validate(t.to_dict()) for t in teams]


@router.post("/teams/{team_slug}/route", response_model=TeamRoutingResult)
def route_to_team(
    team_slug: str,
    request: TeamRoutingRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Route a task to a team and get the target agent.

    Uses the specified routing mode to select the best agent:
    - lead: Route to team lead
    - round_robin: Distribute evenly
    - least_busy: Route to agent with lowest workload
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OrgStructureService(db, ecosystem_id, user.id)

    routing_mode = request.routing_mode.value if hasattr(request.routing_mode, 'value') else str(request.routing_mode)

    result = service.route_to_team(
        team_slug=team_slug,
        task_description=request.task_description,
        routing_mode=routing_mode,
    )

    return result
