"""
Workflow Query Helpers
Provides cascading workflow access following the provider pattern.
"""

from typing import List, Optional
from sqlalchemy.orm import Session
from modules.models import LangGraphWorkflow
from modules.constants import ADMIN_ECOSYSTEM_ID


def get_available_workflows(db: Session, ecosystem_id: int) -> List[LangGraphWorkflow]:
    """
    Get all workflows available to an ecosystem.
    
    Returns:
        - Workflows owned by the ecosystem (ecosystem_id matches)
        - Public workflows from ecosystem 1 (is_public=True)
    
    This follows the cascading configuration pattern used by providers.
    
    Args:
        db: Database session
        ecosystem_id: ID of the ecosystem to query for
        
    Returns:
        List of available workflows
    """
    workflows = db.query(LangGraphWorkflow).filter(
        (
            # Workflows owned by this ecosystem
            (LangGraphWorkflow.ecosystem_id == ecosystem_id) |
            # Public workflows from ecosystem 1
            (
                (LangGraphWorkflow.ecosystem_id == ADMIN_ECOSYSTEM_ID) &
                (LangGraphWorkflow.is_public == True)
            )
        ),
        LangGraphWorkflow.is_active == True
    ).order_by(LangGraphWorkflow.name).all()
    
    return workflows


def get_workflow_by_slug(
    db: Session, 
    ecosystem_id: int, 
    slug: str
) -> Optional[LangGraphWorkflow]:
    """
    Get a specific workflow by slug, respecting cascading access.
    
    Priority:
        1. Ecosystem-specific workflow (if exists)
        2. Public workflow from ecosystem 1
        
    Args:
        db: Database session
        ecosystem_id: ID of the ecosystem to query for
        slug: Workflow slug
        
    Returns:
        Workflow if found and accessible, None otherwise
    """
    # First, check for ecosystem-specific workflow
    workflow = db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.ecosystem_id == ecosystem_id,
        LangGraphWorkflow.slug == slug,
        LangGraphWorkflow.is_active == True
    ).first()
    
    if workflow:
        return workflow
    
    # Fall back to public workflow from ecosystem 1
    workflow = db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.ecosystem_id == ADMIN_ECOSYSTEM_ID,
        LangGraphWorkflow.slug == slug,
        LangGraphWorkflow.is_public == True,
        LangGraphWorkflow.is_active == True
    ).first()
    
    return workflow


def get_workflow_by_id(
    db: Session,
    ecosystem_id: int,
    workflow_id: int
) -> Optional[LangGraphWorkflow]:
    """
    Get a specific workflow by ID, respecting cascading access.
    
    Args:
        db: Database session
        ecosystem_id: ID of the ecosystem requesting access
        workflow_id: Workflow ID
        
    Returns:
        Workflow if found and accessible, None otherwise
    """
    workflow = db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.id == workflow_id
    ).first()
    
    if not workflow:
        return None
    
    # Check access: must be owned by ecosystem or be public from admin ecosystem
    if workflow.ecosystem_id == ecosystem_id:
        return workflow

    if workflow.ecosystem_id == ADMIN_ECOSYSTEM_ID and workflow.is_public and workflow.is_active:
        return workflow
    
    return None


def has_workflow_access(
    db: Session,
    ecosystem_id: int,
    workflow_id: int
) -> bool:
    """
    Check if an ecosystem has access to a specific workflow.
    
    Args:
        db: Database session
        ecosystem_id: ID of the ecosystem requesting access
        workflow_id: Workflow ID
        
    Returns:
        True if ecosystem has access, False otherwise
    """
    return get_workflow_by_id(db, ecosystem_id, workflow_id) is not None


def get_public_workflows(db: Session) -> List[LangGraphWorkflow]:
    """
    Get all public workflows from ecosystem 1.
    
    These are the system default workflows available to all ecosystems.
    
    Args:
        db: Database session
        
    Returns:
        List of public workflows
    """
    workflows = db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.ecosystem_id == ADMIN_ECOSYSTEM_ID,
        LangGraphWorkflow.is_public == True,
        LangGraphWorkflow.is_active == True
    ).order_by(LangGraphWorkflow.name).all()
    
    return workflows


def get_ecosystem_workflows(db: Session, ecosystem_id: int) -> List[LangGraphWorkflow]:
    """
    Get workflows owned by a specific ecosystem (not including public workflows).
    
    Args:
        db: Database session
        ecosystem_id: ID of the ecosystem
        
    Returns:
        List of ecosystem-owned workflows
    """
    workflows = db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.ecosystem_id == ecosystem_id,
        LangGraphWorkflow.is_active == True
    ).order_by(LangGraphWorkflow.name).all()
    
    return workflows
