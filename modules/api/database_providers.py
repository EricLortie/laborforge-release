"""
Database Providers API

Endpoints for managing database providers, ecosystem database configurations,
and data residency policies. Supports multi-database architecture with
external database connectivity.
"""

from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field, validator
from datetime import datetime, timezone
import logging

from modules.database import get_db
from modules.models import (
    DatabaseProvider,
    EcosystemDatabaseConfig,
    DataResidencyPolicy,
    EcosystemDataResidencyConfig,
    Ecosystem,
    User,
)
from modules.api.auth import current_active_user
from modules.api.access import require_ecosystem_admin_or_superuser
from modules.providers.database.factory import DatabaseProviderFactory as Factory
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/database-providers", tags=["Database Providers"])


def _require_ecosystem_admin_access(db: Session, user: User, ecosystem_id: int) -> None:
    """Enforce ecosystem-admin (or superuser) access for tenant configuration endpoints."""
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)


# ============================================================================
# Pydantic Schemas
# ============================================================================

class DatabaseProviderResponse(BaseModel):
    """Response model for database provider."""
    id: int
    provider_name: str
    display_name: str
    provider_type: str
    description: Optional[str]
    connection_template: Dict[str, Any]
    is_system_provider: bool
    is_default: bool
    is_active: bool
    supports_migrations: bool
    supports_transactions: bool
    supports_json: bool
    supports_full_text_search: bool
    created_at: datetime
    updated_at: datetime
    
    class Config:
        from_attributes = True


class DatabaseProviderListResponse(BaseModel):
    """List response for database providers."""
    providers: List[DatabaseProviderResponse]
    total: int
    page: int
    page_size: int


class EcosystemDatabaseConfigCreate(BaseModel):
    """Request model for creating ecosystem database configuration."""
    ecosystem_id: int
    database_provider_id: int
    connection_config: Dict[str, Any] = Field(
        ...,
        description="Connection configuration matching the provider's connection_template"
    )
    is_active: bool = True
    
    @validator('connection_config')
    def validate_connection_config(cls, v):
        """Validate that connection_config is not empty."""
        if not v:
            raise ValueError("connection_config cannot be empty")
        return v


class EcosystemDatabaseConfigUpdate(BaseModel):
    """Request model for updating ecosystem database configuration."""
    connection_config: Optional[Dict[str, Any]] = None
    is_active: Optional[bool] = None


class EcosystemDatabaseConfigResponse(BaseModel):
    """Response model for ecosystem database configuration."""
    id: int
    ecosystem_id: int
    database_provider_id: int
    connection_config: Dict[str, Any]
    is_active: bool
    created_at: datetime
    updated_at: datetime
    
    # Include provider details
    provider: DatabaseProviderResponse
    
    class Config:
        from_attributes = True


class ConnectionTestRequest(BaseModel):
    """Request model for testing database connection."""
    database_provider_id: int
    connection_config: Dict[str, Any]


class ConnectionTestResponse(BaseModel):
    """Response model for connection test."""
    status: str
    latency_ms: Optional[float] = None
    connected_as: Optional[str] = None
    database: Optional[str] = None
    ssl_enabled: Optional[bool] = None
    error: Optional[str] = None
    error_type: Optional[str] = None


class DataResidencyPolicyResponse(BaseModel):
    """Response model for data residency policy."""
    id: int
    policy_name: str
    display_name: str
    description: Optional[str]
    policy_type: str
    default_strategy: str
    strategy_config: Dict[str, Any]
    is_system_default: bool
    is_active: bool
    created_at: datetime
    updated_at: datetime
    
    class Config:
        from_attributes = True


class EcosystemDataResidencyConfigCreate(BaseModel):
    """Request model for creating ecosystem data residency configuration."""
    ecosystem_id: int
    data_residency_policy_id: int
    custom_strategy_config: Optional[Dict[str, Any]] = None


class EcosystemDataResidencyConfigResponse(BaseModel):
    """Response model for ecosystem data residency configuration."""
    id: int
    ecosystem_id: int
    data_residency_policy_id: int
    custom_strategy_config: Optional[Dict[str, Any]]
    created_at: datetime
    updated_at: datetime
    
    # Include policy details
    policy: DataResidencyPolicyResponse
    
    class Config:
        from_attributes = True


class DatabaseHealthResponse(BaseModel):
    """Response model for database health check."""
    status: str
    response_time_ms: Optional[float] = None
    active_connections: Optional[int] = None
    max_connections: Optional[int] = None
    size_mb: Optional[float] = None
    uptime_seconds: Optional[int] = None
    error: Optional[str] = None


# ============================================================================
# Database Provider Endpoints
# ============================================================================

@router.get("", response_model=DatabaseProviderListResponse)
def list_database_providers(
    provider_type: Optional[str] = Query(None, description="Filter by provider type (relational, document, key_value, graph)"),
    is_active: Optional[bool] = Query(None, description="Filter by active status"),
    supports_migrations: Optional[bool] = Query(None, description="Filter by migration support"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(50, ge=1, le=100, description="Items per page"),
    db: Session = Depends(get_db),
    current_user = Depends(current_active_user)
):
    """
    List all available database providers.
    
    Supports filtering by provider type, active status, and migration support.
    """
    try:
        # Build query
        query = db.query(DatabaseProvider)
        
        # Apply filters
        if provider_type:
            query = query.filter(DatabaseProvider.provider_type == provider_type)
        if is_active is not None:
            query = query.filter(DatabaseProvider.is_active == is_active)
        if supports_migrations is not None:
            query = query.filter(DatabaseProvider.supports_migrations == supports_migrations)
        
        # Get total count
        total = query.count()
        
        # Apply pagination
        offset = (page - 1) * page_size
        providers = query.offset(offset).limit(page_size).all()
        
        return DatabaseProviderListResponse(
            providers=providers,
            total=total,
            page=page,
            page_size=page_size
        )
    except Exception as e:
        logger.error(f"Failed to list database providers: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to list database providers"
        )


@router.get("/{provider_id}", response_model=DatabaseProviderResponse)
def get_database_provider(
    provider_id: int,
    db: Session = Depends(get_db),
    current_user = Depends(current_active_user)
):
    """Get a specific database provider by ID."""
    provider = db.query(DatabaseProvider).filter(DatabaseProvider.id == provider_id).first()
    
    if not provider:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Database provider {provider_id} not found"
        )
    
    return provider


@router.post("/test-connection", response_model=ConnectionTestResponse)
def test_database_connection(
    request: ConnectionTestRequest,
    db: Session = Depends(get_db),
    current_user = Depends(current_active_user)
):
    """
    Test database connection without saving configuration.
    
    Useful for validating connection parameters before creating
    an ecosystem database configuration.
    """
    try:
        # Get provider
        provider = db.query(DatabaseProvider).filter(
            DatabaseProvider.id == request.database_provider_id
        ).first()
        
        if not provider:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Database provider {request.database_provider_id} not found"
            )
        
        # Test connection using factory
        result = Factory.test_connection(
            provider_name=provider.provider_name,
            connection_config=request.connection_config
        )
        
        return ConnectionTestResponse(**result)
        
    except Exception as e:
        logger.error(f"Connection test failed: {e}", exc_info=True)
        return ConnectionTestResponse(
            status="failed",
            error=str(e),
            error_type=type(e).__name__
        )


# ============================================================================
# Ecosystem Database Configuration Endpoints
# ============================================================================

@router.get("/ecosystems/{ecosystem_id}/config", response_model=EcosystemDatabaseConfigResponse)
def get_ecosystem_database_config(
    ecosystem_id: int,
    db: Session = Depends(get_db),
    current_user = Depends(current_active_user)
):
    """
    Get database configuration for a specific ecosystem.
    
    Uses cascading configuration: returns ecosystem's own config if it exists,
    otherwise returns Ecosystem 1 (admin) config with a note that it's inherited.
    """
    _require_ecosystem_admin_access(db, current_user, ecosystem_id)

    # Verify ecosystem exists
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Ecosystem {ecosystem_id} not found"
        )
    
    # Get configuration (own or cascaded) with provider relationship eagerly loaded
    from sqlalchemy.orm import joinedload
    
    logger.info(f"[DATABASE CONFIG API] Fetching config for ecosystem {ecosystem_id}")
    
    config = db.query(EcosystemDatabaseConfig).options(
        joinedload(EcosystemDatabaseConfig.provider)
    ).filter(
        EcosystemDatabaseConfig.ecosystem_id == ecosystem_id
    ).first()
    
    if config:
        logger.info(f"[DATABASE CONFIG API] Found config for ecosystem {ecosystem_id}: provider={config.provider.provider_name}, active={config.is_active}")
        logger.info(f"[DATABASE CONFIG API] Provider details: id={config.provider.id}, display_name={config.provider.display_name}")
        # Ecosystem has its own config
        return config
    
    logger.info(f"[DATABASE CONFIG API] No config found for ecosystem {ecosystem_id}, checking for cascaded config")
    
    # Check for cascaded config from admin ecosystem
    if ecosystem_id != ADMIN_ECOSYSTEM_ID:
        admin_config = db.query(EcosystemDatabaseConfig).options(
            joinedload(EcosystemDatabaseConfig.provider)
        ).filter(
            EcosystemDatabaseConfig.ecosystem_id == ADMIN_ECOSYSTEM_ID
        ).first()
        
        if admin_config:
            logger.info(f"[DATABASE CONFIG API] Found cascaded config from Ecosystem 1: provider={admin_config.provider.provider_name}")
            # Return admin config (frontend can detect ecosystem_id mismatch to show "inherited" badge)
            return admin_config
        else:
            logger.warning(f"[DATABASE CONFIG API] No cascaded config found from Ecosystem 1")
    
    # No config found
    logger.error(f"[DATABASE CONFIG API] No database configuration found for ecosystem {ecosystem_id} (own or cascaded)")
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"No database configuration found for ecosystem {ecosystem_id} (own or cascaded)"
    )


@router.post("/ecosystems/{ecosystem_id}/config", response_model=EcosystemDatabaseConfigResponse)
def create_ecosystem_database_config(
    ecosystem_id: int,
    request: EcosystemDatabaseConfigCreate,
    db: Session = Depends(get_db),
    current_user = Depends(current_active_user)
):
    """
    Create database configuration for an ecosystem.
    
    This associates a database provider with an ecosystem and stores
    the connection configuration.
    """
    try:
        _require_ecosystem_admin_access(db, current_user, ecosystem_id)

        # Verify ecosystem exists
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Ecosystem {ecosystem_id} not found"
            )
        
        # Verify request ecosystem_id matches path
        if request.ecosystem_id != ecosystem_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Ecosystem ID in request body must match path parameter"
            )
        
        # Check if configuration already exists
        existing = db.query(EcosystemDatabaseConfig).filter(
            EcosystemDatabaseConfig.ecosystem_id == ecosystem_id
        ).first()
        
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Database configuration already exists for ecosystem {ecosystem_id}. Use PUT to update."
            )
        
        # Verify provider exists
        provider = db.query(DatabaseProvider).filter(
            DatabaseProvider.id == request.database_provider_id
        ).first()
        
        if not provider:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Database provider {request.database_provider_id} not found"
            )
        
        # Create configuration
        config = EcosystemDatabaseConfig(
            ecosystem_id=request.ecosystem_id,
            database_provider_id=request.database_provider_id,
            connection_config=request.connection_config,
            is_active=request.is_active
        )
        
        db.add(config)
        db.commit()
        db.refresh(config)
        
        logger.info(
            f"Created database configuration for ecosystem {ecosystem_id} "
            f"with provider {provider.provider_name}"
        )
        
        return config
        
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error(f"Failed to create ecosystem database config: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create database configuration"
        )


@router.put("/ecosystems/{ecosystem_id}/config", response_model=EcosystemDatabaseConfigResponse)
def update_ecosystem_database_config(
    ecosystem_id: int,
    request: EcosystemDatabaseConfigUpdate,
    db: Session = Depends(get_db),
    current_user = Depends(current_active_user)
):
    """Update database configuration for an ecosystem."""
    try:
        _require_ecosystem_admin_access(db, current_user, ecosystem_id)

        # Get existing configuration
        config = db.query(EcosystemDatabaseConfig).filter(
            EcosystemDatabaseConfig.ecosystem_id == ecosystem_id
        ).first()
        
        if not config:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No database configuration found for ecosystem {ecosystem_id}"
            )
        
        # Update fields
        if request.connection_config is not None:
            config.connection_config = request.connection_config
        if request.is_active is not None:
            config.is_active = request.is_active
        
        config.updated_at = datetime.now(timezone.utc)
        
        db.commit()
        db.refresh(config)
        
        logger.info(f"Updated database configuration for ecosystem {ecosystem_id}")
        
        return config
        
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error(f"Failed to update ecosystem database config: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update database configuration"
        )


@router.delete("/ecosystems/{ecosystem_id}/config")
def delete_ecosystem_database_config(
    ecosystem_id: int,
    db: Session = Depends(get_db),
    current_user = Depends(current_active_user)
):
    """
    Delete database configuration for an ecosystem.
    
    Warning: This will prevent the ecosystem from using its dedicated database.
    """
    try:
        _require_ecosystem_admin_access(db, current_user, ecosystem_id)

        config = db.query(EcosystemDatabaseConfig).filter(
            EcosystemDatabaseConfig.ecosystem_id == ecosystem_id
        ).first()
        
        if not config:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No database configuration found for ecosystem {ecosystem_id}"
            )
        
        db.delete(config)
        db.commit()
        
        logger.info(f"Deleted database configuration for ecosystem {ecosystem_id}")
        
        return {"message": f"Database configuration deleted for ecosystem {ecosystem_id}"}
        
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error(f"Failed to delete ecosystem database config: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete database configuration"
        )


@router.get("/ecosystems/{ecosystem_id}/health", response_model=DatabaseHealthResponse)
def get_ecosystem_database_health(
    ecosystem_id: int,
    db: Session = Depends(get_db),
    current_user = Depends(current_active_user)
):
    """
    Get health status of ecosystem's database.
    
    Returns connection status, response time, connection pool stats,
    database size, and uptime.
    
    Uses cascading configuration: checks ecosystem's own config first,
    then falls back to Ecosystem 1 (admin) config if not found.
    """
    try:
        _require_ecosystem_admin_access(db, current_user, ecosystem_id)

        # Get health status using factory (handles cascading)
        health = Factory.get_health_status(ecosystem_id, db)
        
        return DatabaseHealthResponse(**health)
        
    except Exception as e:
        logger.error(f"Failed to get database health for ecosystem {ecosystem_id}: {e}", exc_info=True)
        return DatabaseHealthResponse(
            status="unhealthy",
            error=str(e)
        )


# ============================================================================
# Data Residency Policy Endpoints
# ============================================================================

@router.get("/policies", response_model=List[DataResidencyPolicyResponse])
def list_data_residency_policies(
    policy_type: Optional[str] = Query(None, description="Filter by policy type"),
    is_active: Optional[bool] = Query(None, description="Filter by active status"),
    db: Session = Depends(get_db),
    current_user = Depends(current_active_user)
):
    """List all available data residency policies."""
    try:
        query = db.query(DataResidencyPolicy)
        
        if policy_type:
            query = query.filter(DataResidencyPolicy.policy_type == policy_type)
        if is_active is not None:
            query = query.filter(DataResidencyPolicy.is_active == is_active)
        
        policies = query.all()
        return policies
        
    except Exception as e:
        logger.error(f"Failed to list data residency policies: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to list data residency policies"
        )


@router.get("/policies/{policy_id}", response_model=DataResidencyPolicyResponse)
def get_data_residency_policy(
    policy_id: int,
    db: Session = Depends(get_db),
    current_user = Depends(current_active_user)
):
    """Get a specific data residency policy by ID."""
    policy = db.query(DataResidencyPolicy).filter(DataResidencyPolicy.id == policy_id).first()
    
    if not policy:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Data residency policy {policy_id} not found"
        )
    
    return policy


@router.get("/ecosystems/{ecosystem_id}/residency-config", response_model=EcosystemDataResidencyConfigResponse)
def get_ecosystem_data_residency_config(
    ecosystem_id: int,
    db: Session = Depends(get_db),
    current_user = Depends(current_active_user)
):
    """Get data residency configuration for a specific ecosystem."""
    _require_ecosystem_admin_access(db, current_user, ecosystem_id)

    config = db.query(EcosystemDataResidencyConfig).filter(
        EcosystemDataResidencyConfig.ecosystem_id == ecosystem_id
    ).first()
    
    if not config:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No data residency configuration found for ecosystem {ecosystem_id}"
        )
    
    return config


@router.post("/ecosystems/{ecosystem_id}/residency-config", response_model=EcosystemDataResidencyConfigResponse)
def create_ecosystem_data_residency_config(
    ecosystem_id: int,
    request: EcosystemDataResidencyConfigCreate,
    db: Session = Depends(get_db),
    current_user = Depends(current_active_user)
):
    """Create data residency configuration for an ecosystem."""
    try:
        _require_ecosystem_admin_access(db, current_user, ecosystem_id)

        # Verify ecosystem exists
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Ecosystem {ecosystem_id} not found"
            )
        
        # Verify request ecosystem_id matches path
        if request.ecosystem_id != ecosystem_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Ecosystem ID in request body must match path parameter"
            )
        
        # Check if configuration already exists
        existing = db.query(EcosystemDataResidencyConfig).filter(
            EcosystemDataResidencyConfig.ecosystem_id == ecosystem_id
        ).first()
        
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Data residency configuration already exists for ecosystem {ecosystem_id}"
            )
        
        # Verify policy exists
        policy = db.query(DataResidencyPolicy).filter(
            DataResidencyPolicy.id == request.data_residency_policy_id
        ).first()
        
        if not policy:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Data residency policy {request.data_residency_policy_id} not found"
            )
        
        # Create configuration
        config = EcosystemDataResidencyConfig(
            ecosystem_id=request.ecosystem_id,
            data_residency_policy_id=request.data_residency_policy_id,
            custom_strategy_config=request.custom_strategy_config
        )
        
        db.add(config)
        db.commit()
        db.refresh(config)
        
        logger.info(
            f"Created data residency configuration for ecosystem {ecosystem_id} "
            f"with policy {policy.policy_name}"
        )
        
        return config
        
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error(f"Failed to create ecosystem data residency config: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create data residency configuration"
        )

