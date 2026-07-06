"""
Secrets Provider API

API endpoints for managing ecosystem secrets provider configuration.
Allows ecosystems to configure their secrets storage backend (database, vault, etc.).

Endpoints:
- GET  /api/secrets-providers         - Get current config
- GET  /api/secrets-providers/available - List available providers
- POST /api/secrets-providers         - Create/update config
- GET  /api/secrets-providers/health  - Get provider health status
- POST /api/secrets-providers/test    - Test provider configuration
"""

import logging
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.api.auth import current_active_user
from modules.api.access import require_ecosystem_membership_or_superuser
from fastapi import Header
from modules.models import User, Ecosystem, EcosystemSecretsConfig

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/secrets-providers", tags=["Secrets Providers"])


# Helper function to get ecosystem ID from header
def get_ecosystem_id(
    x_ecosystem_id: Optional[int] = Header(None, alias="X-Ecosystem-ID"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
) -> int:
    """Resolve ecosystem context with membership/superuser authorization."""
    if x_ecosystem_id is None:
        if user.is_superuser:
            return 1
        raise HTTPException(status_code=400, detail="X-Ecosystem-ID header is required")

    require_ecosystem_membership_or_superuser(db, user, x_ecosystem_id)

    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == x_ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail=f"Ecosystem {x_ecosystem_id} not found")

    return x_ecosystem_id


# ============================================================================
# Request/Response Models
# ============================================================================

class SecretsProviderConfig(BaseModel):
    """Configuration for a secrets provider."""
    provider_name: str  # database, hashicorp, aws, azure
    provider_config: dict = {}
    is_active: bool = True


class SecretsProviderResponse(BaseModel):
    """Response model for secrets provider config."""
    id: int
    ecosystem_id: int
    provider_name: str
    provider_config: dict
    is_active: bool
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    
    class Config:
        from_attributes = True


class AvailableProvider(BaseModel):
    """Info about an available provider type."""
    name: str
    display_name: str
    description: str
    available: bool
    config_schema: dict


class HealthStatus(BaseModel):
    """Health status of secrets provider."""
    status: str
    provider: str
    latency_ms: Optional[float] = None
    secrets_count: Optional[int] = None
    error: Optional[str] = None


# ============================================================================
# Endpoints
# ============================================================================

@router.get("", response_model=Optional[SecretsProviderResponse])
async def get_secrets_provider_config(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    Get the current secrets provider configuration for this ecosystem.
    
    Returns None if no custom configuration exists (using cascade from admin).
    """
    config = db.query(EcosystemSecretsConfig).filter(
        EcosystemSecretsConfig.ecosystem_id == ecosystem_id
    ).first()
    
    if not config:
        return None
    
    return SecretsProviderResponse(
        id=config.id,
        ecosystem_id=config.ecosystem_id,
        provider_name=config.provider_name,
        provider_config=config.provider_config or {},
        is_active=config.is_active,
        created_at=config.created_at.isoformat() if config.created_at else None,
        updated_at=config.updated_at.isoformat() if config.updated_at else None
    )


@router.get("/effective", response_model=SecretsProviderResponse)
async def get_effective_secrets_config(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    Get the effective secrets provider configuration (with cascade resolution).
    
    Returns the actual provider that will be used, whether ecosystem-specific
    or cascaded from admin ecosystem.
    """
    from modules.providers.secrets import SecretsProviderFactory
    
    # Get the resolved provider name and config
    provider_name, provider_config = SecretsProviderFactory._resolve_config(
        ecosystem_id, db
    )
    
    # Get actual config record if exists
    config = db.query(EcosystemSecretsConfig).filter(
        EcosystemSecretsConfig.ecosystem_id == ecosystem_id
    ).first()
    
    return SecretsProviderResponse(
        id=config.id if config else 0,
        ecosystem_id=ecosystem_id,
        provider_name=provider_name,
        provider_config=provider_config,
        is_active=config.is_active if config else True,
        created_at=config.created_at.isoformat() if config and config.created_at else None,
        updated_at=config.updated_at.isoformat() if config and config.updated_at else None
    )


@router.get("/available", response_model=List[AvailableProvider])
async def list_available_providers(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    List all available secrets provider types.
    """
    from modules.providers.secrets import SecretsProviderFactory
    
    available = SecretsProviderFactory.list_available_providers()
    
    providers = [
        AvailableProvider(
            name="database",
            display_name="PostgreSQL (Encrypted)",
            description="Store secrets in PostgreSQL with Fernet encryption. Built-in, no external dependencies.",
            available=available.get("database", False),
            config_schema={
                "type": "object",
                "properties": {
                    "audit_logging": {
                        "type": "boolean",
                        "default": True,
                        "description": "Log all secret access for auditing"
                    },
                    "cache_ttl_seconds": {
                        "type": "integer",
                        "default": 0,
                        "description": "Cache secrets in memory (0 = no caching)"
                    },
                    "auto_expire_check": {
                        "type": "boolean",
                        "default": True,
                        "description": "Automatically check for expired secrets"
                    }
                }
            }
        ),
        AvailableProvider(
            name="hashicorp",
            display_name="HashiCorp Vault",
            description="Enterprise secrets management with HashiCorp Vault. Requires Vault server.",
            available=available.get("hashicorp", False),
            config_schema={
                "type": "object",
                "properties": {
                    "vault_url": {
                        "type": "string",
                        "description": "Vault server URL"
                    },
                    "vault_token": {
                        "type": "string",
                        "description": "Vault authentication token"
                    },
                    "secrets_path": {
                        "type": "string",
                        "default": "secret/data",
                        "description": "Path prefix for secrets"
                    }
                },
                "required": ["vault_url", "vault_token"]
            }
        ),
        AvailableProvider(
            name="aws",
            display_name="AWS Secrets Manager",
            description="Use AWS Secrets Manager for cloud-native secrets storage. Requires AWS credentials.",
            available=available.get("aws", False),
            config_schema={
                "type": "object",
                "properties": {
                    "region": {
                        "type": "string",
                        "description": "AWS region"
                    },
                    "access_key_id": {
                        "type": "string",
                        "description": "AWS access key ID"
                    },
                    "secret_access_key": {
                        "type": "string",
                        "description": "AWS secret access key"
                    }
                },
                "required": ["region"]
            }
        ),
        AvailableProvider(
            name="azure",
            display_name="Azure Key Vault",
            description="Use Azure Key Vault for Microsoft cloud integration. Requires Azure credentials.",
            available=available.get("azure", False),
            config_schema={
                "type": "object",
                "properties": {
                    "vault_url": {
                        "type": "string",
                        "description": "Azure Key Vault URL"
                    },
                    "tenant_id": {
                        "type": "string",
                        "description": "Azure tenant ID"
                    },
                    "client_id": {
                        "type": "string",
                        "description": "Azure client ID"
                    },
                    "client_secret": {
                        "type": "string",
                        "description": "Azure client secret"
                    }
                },
                "required": ["vault_url", "tenant_id", "client_id", "client_secret"]
            }
        ),
    ]
    
    return providers


@router.post("", response_model=SecretsProviderResponse)
async def create_or_update_config(
    config: SecretsProviderConfig,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    Create or update secrets provider configuration for this ecosystem.
    
    If configuration already exists, it will be updated.
    """
    from modules.providers.secrets import SecretsProviderFactory
    
    # Validate provider name
    available = SecretsProviderFactory.list_available_providers()
    if config.provider_name not in available:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown provider: {config.provider_name}"
        )
    
    if not available.get(config.provider_name, False):
        raise HTTPException(
            status_code=400,
            detail=f"Provider '{config.provider_name}' is not available in this installation"
        )
    
    # Check for existing config
    existing = db.query(EcosystemSecretsConfig).filter(
        EcosystemSecretsConfig.ecosystem_id == ecosystem_id
    ).first()
    
    if existing:
        # Update existing
        existing.provider_name = config.provider_name
        existing.provider_config = config.provider_config
        existing.is_active = config.is_active
        db.commit()
        db.refresh(existing)
        
        # Clear provider cache
        SecretsProviderFactory.clear_cache(ecosystem_id)
        
        logger.info(f"Updated secrets provider config for ecosystem {ecosystem_id}")
        return SecretsProviderResponse(
            id=existing.id,
            ecosystem_id=existing.ecosystem_id,
            provider_name=existing.provider_name,
            provider_config=existing.provider_config or {},
            is_active=existing.is_active,
            created_at=existing.created_at.isoformat() if existing.created_at else None,
            updated_at=existing.updated_at.isoformat() if existing.updated_at else None
        )
    else:
        # Create new
        new_config = EcosystemSecretsConfig(
            ecosystem_id=ecosystem_id,
            provider_name=config.provider_name,
            provider_config=config.provider_config,
            is_active=config.is_active
        )
        db.add(new_config)
        db.commit()
        db.refresh(new_config)
        
        logger.info(f"Created secrets provider config for ecosystem {ecosystem_id}")
        return SecretsProviderResponse(
            id=new_config.id,
            ecosystem_id=new_config.ecosystem_id,
            provider_name=new_config.provider_name,
            provider_config=new_config.provider_config or {},
            is_active=new_config.is_active,
            created_at=new_config.created_at.isoformat() if new_config.created_at else None,
            updated_at=new_config.updated_at.isoformat() if new_config.updated_at else None
        )


@router.delete("")
async def delete_config(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    Delete ecosystem-specific secrets provider config.
    
    The ecosystem will fall back to using the cascaded admin configuration.
    """
    from modules.providers.secrets import SecretsProviderFactory
    
    existing = db.query(EcosystemSecretsConfig).filter(
        EcosystemSecretsConfig.ecosystem_id == ecosystem_id
    ).first()
    
    if not existing:
        raise HTTPException(status_code=404, detail="No configuration found")
    
    db.delete(existing)
    db.commit()
    
    # Clear provider cache
    SecretsProviderFactory.clear_cache(ecosystem_id)
    
    logger.info(f"Deleted secrets provider config for ecosystem {ecosystem_id}")
    return {"success": True, "message": "Configuration deleted, using cascaded defaults"}


@router.get("/health", response_model=HealthStatus)
async def get_provider_health(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    Get health status of the current secrets provider.
    """
    from modules.providers.secrets import SecretsProviderFactory
    
    health = SecretsProviderFactory.get_provider_health(ecosystem_id)
    
    return HealthStatus(
        status=health.get("status", "unknown"),
        provider=health.get("provider", "unknown"),
        latency_ms=health.get("latency_ms"),
        secrets_count=health.get("secrets_count"),
        error=health.get("error")
    )


@router.post("/test")
async def test_provider_config(
    config: SecretsProviderConfig,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    Test a provider configuration without saving it.
    
    Validates credentials and connectivity.
    """
    from modules.providers.secrets import SecretsProviderFactory
    
    result = SecretsProviderFactory.test_provider(
        provider_name=config.provider_name,
        provider_config=config.provider_config,
        ecosystem_id=ecosystem_id
    )
    
    return result

