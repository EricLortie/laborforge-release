"""
Unified Credentials API

Single API surface for all credential operations in LaborForge.
Handles LLM provider API keys, MCP credentials, tool credentials, and OAuth tokens.

All credentials are stored in the unified EcosystemSecret table via the
secrets provider system, enabling proper cascading from admin ecosystem.

Endpoints:
    GET  /api/credentials/providers                    - List all provider credentials
    GET  /api/credentials/providers/{provider}         - Get specific provider credentials
    POST /api/credentials/providers/{provider}         - Set provider credentials
    DELETE /api/credentials/providers/{provider}       - Delete provider credentials
    
    GET  /api/credentials/mcp/{server_id}              - Get MCP server credentials
    POST /api/credentials/mcp/{server_id}              - Set MCP server credentials
    DELETE /api/credentials/mcp/{server_id}            - Delete MCP server credentials
    
    GET  /api/credentials/tools/{tool_name}            - Get tool credentials
    POST /api/credentials/tools/{tool_name}            - Set tool credentials
    
    POST /api/credentials/test/{provider}              - Test provider credentials
    GET  /api/credentials/summary                      - Get credential summary
"""

import logging
from typing import Dict, Any, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Header
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.api.auth import current_active_user
from modules.api.access import require_ecosystem_membership_or_superuser
from modules.models import Ecosystem, User
from modules.services.credential_service import UnifiedCredentialService
from modules.error_handler import create_safe_500_error

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/credentials", tags=["credentials"])


# ============================================================================
# Pydantic Models
# ============================================================================

class ProviderCredentialInput(BaseModel):
    """Input for setting provider credentials."""
    api_key: str = Field(..., description="The API key")
    custom_endpoint: Optional[str] = Field(None, description="Custom endpoint URL")
    custom_config: Optional[Dict[str, Any]] = Field(None, description="Custom configuration")


class ProviderCredentialResponse(BaseModel):
    """Response for provider credentials."""
    provider: str
    has_api_key: bool
    api_key_masked: Optional[str] = None
    custom_endpoint: Optional[str] = None
    custom_config: Optional[Dict[str, Any]] = None
    is_configured: bool
    source_ecosystem_id: Optional[int] = None
    source: Optional[str] = None  # "ecosystem" or "cascade"


class MCPCredentialInput(BaseModel):
    """Input for setting MCP server credentials."""
    credentials: Dict[str, str] = Field(..., description="Credential key-value pairs")


class MCPCredentialResponse(BaseModel):
    """Response for MCP server credentials."""
    server_id: int
    credentials: Dict[str, str]  # Keys only, not values for security
    credential_count: int


class ToolCredentialInput(BaseModel):
    """Input for setting tool credentials."""
    api_key: str = Field(..., description="The API key")


class ToolCredentialResponse(BaseModel):
    """Response for tool credentials."""
    tool_name: str
    has_api_key: bool
    api_key_masked: Optional[str] = None


class CredentialTestResult(BaseModel):
    """Result of credential test."""
    provider: str
    status: str  # "configured", "not_configured", "invalid"
    is_configured: bool
    has_api_key: bool
    has_endpoint: bool
    has_config: bool
    source_ecosystem_id: Optional[int] = None
    error: Optional[str] = None


class CredentialSummary(BaseModel):
    """Summary of all credentials for an ecosystem."""
    ecosystem_id: int
    providers: Dict[str, Any]
    mcp_servers: Dict[str, Any]
    tools: Dict[str, Any]
    oauth: Dict[str, Any]
    system: Dict[str, Any]


# ============================================================================
# Helper Functions
# ============================================================================

def get_ecosystem_id(
    x_ecosystem_id: Optional[int] = Header(None, alias="X-Ecosystem-ID"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
) -> int:
    """
    Resolve ecosystem context for credential operations.

    - Superusers: default to admin ecosystem (1) if header not provided.
    - Non-superusers: require explicit X-Ecosystem-ID and membership.
    """
    if x_ecosystem_id is None:
        if user.is_superuser:
            return 1
        raise HTTPException(status_code=400, detail="X-Ecosystem-ID header is required")

    require_ecosystem_membership_or_superuser(db, user, x_ecosystem_id)

    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == x_ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail=f"Ecosystem {x_ecosystem_id} not found")

    return x_ecosystem_id


def mask_api_key(key: Optional[str]) -> Optional[str]:
    """Mask an API key for display."""
    if not key:
        return None
    if len(key) <= 8:
        return "****" + key[-4:] if len(key) >= 4 else "****"
    return "****" + key[-4:]


# ============================================================================
# Provider Credentials Endpoints
# ============================================================================

@router.get("/providers", response_model=List[ProviderCredentialResponse])
async def list_provider_credentials(
    include_cascaded: bool = True,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    List all configured provider credentials for this ecosystem.
    
    Args:
        include_cascaded: Include providers inherited from admin ecosystem
    
    Returns:
        List of provider credential info (API keys masked)
    """
    try:
        credential_service = UnifiedCredentialService(db, ecosystem_id)
        providers = credential_service.list_configured_providers(include_cascaded=include_cascaded)
        
        results = []
        for provider_info in providers:
            provider = provider_info["provider"]
            creds = credential_service.get_provider_credentials(provider)
            
            results.append(ProviderCredentialResponse(
                provider=provider,
                has_api_key=creds.api_key is not None,
                api_key_masked=mask_api_key(creds.api_key),
                custom_endpoint=creds.custom_endpoint,
                custom_config=creds.custom_config,
                is_configured=creds.is_configured,
                source_ecosystem_id=creds.source_ecosystem_id,
                source=provider_info["source"]
            ))
        
        return results
        
    except Exception as e:
        raise create_safe_500_error(e, "listing provider credentials", logger)


@router.get("/providers/{provider}", response_model=ProviderCredentialResponse)
async def get_provider_credentials(
    provider: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    Get credentials for a specific provider.
    
    The API key is masked in the response. Use this to check if credentials
    are configured and view custom endpoint/config.
    """
    try:
        credential_service = UnifiedCredentialService(db, ecosystem_id)
        creds = credential_service.get_provider_credentials(provider)
        
        source = "cascade" if creds.source_ecosystem_id and creds.source_ecosystem_id != ecosystem_id else "ecosystem"
        
        return ProviderCredentialResponse(
            provider=provider,
            has_api_key=creds.api_key is not None,
            api_key_masked=mask_api_key(creds.api_key),
            custom_endpoint=creds.custom_endpoint,
            custom_config=creds.custom_config,
            is_configured=creds.is_configured,
            source_ecosystem_id=creds.source_ecosystem_id,
            source=source if creds.is_configured else None
        )
        
    except Exception as e:
        raise create_safe_500_error(e, f"getting {provider} credentials", logger)


@router.post("/providers/{provider}")
async def set_provider_credentials(
    provider: str,
    credentials: ProviderCredentialInput,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    Set credentials for a provider.
    
    This stores credentials at the ecosystem level. If this is the admin
    ecosystem, credentials will cascade to child ecosystems unless they
    have their own credentials set.
    """
    try:
        credential_service = UnifiedCredentialService(db, ecosystem_id)
        
        success = credential_service.set_provider_api_key(
            provider=provider,
            api_key=credentials.api_key,
            custom_endpoint=credentials.custom_endpoint,
            custom_config=credentials.custom_config
        )
        
        if success:
            logger.info(f"Set credentials for {provider} in ecosystem {ecosystem_id}")
            return {"status": "success", "provider": provider, "ecosystem_id": ecosystem_id}
        else:
            raise HTTPException(status_code=500, detail="Failed to store credentials")
            
    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, f"setting {provider} credentials", logger)


@router.delete("/providers/{provider}")
async def delete_provider_credentials(
    provider: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    Delete credentials for a provider from this ecosystem.
    
    Note: This only deletes ecosystem-specific credentials. If credentials
    were inherited via cascade, they will become available again after deletion.
    """
    try:
        credential_service = UnifiedCredentialService(db, ecosystem_id)
        
        success = credential_service.delete_provider_credentials(provider)
        
        if success:
            logger.info(f"Deleted credentials for {provider} in ecosystem {ecosystem_id}")
            return {"status": "success", "provider": provider, "ecosystem_id": ecosystem_id}
        else:
            return {"status": "not_found", "provider": provider, "ecosystem_id": ecosystem_id}
            
    except Exception as e:
        raise create_safe_500_error(e, f"deleting {provider} credentials", logger)


# ============================================================================
# MCP Server Credentials Endpoints
# ============================================================================

@router.get("/mcp/{server_id}", response_model=MCPCredentialResponse)
async def get_mcp_credentials(
    server_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    Get credentials for an MCP server instance.
    
    Returns credential keys (not values) for security.
    """
    try:
        credential_service = UnifiedCredentialService(db, ecosystem_id)
        creds = credential_service.get_mcp_credentials(server_id)
        
        return MCPCredentialResponse(
            server_id=server_id,
            credentials={k: "****" for k in creds.keys()},  # Mask values
            credential_count=len(creds)
        )
        
    except Exception as e:
        raise create_safe_500_error(e, f"getting MCP credentials for server {server_id}", logger)


@router.post("/mcp/{server_id}")
async def set_mcp_credentials(
    server_id: int,
    credentials: MCPCredentialInput,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    Set credentials for an MCP server instance.
    """
    try:
        credential_service = UnifiedCredentialService(db, ecosystem_id)
        
        success = credential_service.set_mcp_credentials(
            server_id=server_id,
            credentials=credentials.credentials
        )
        
        if success:
            logger.info(f"Set MCP credentials for server {server_id} in ecosystem {ecosystem_id}")
            return {"status": "success", "server_id": server_id, "ecosystem_id": ecosystem_id}
        else:
            raise HTTPException(status_code=500, detail="Failed to store MCP credentials")
            
    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, f"setting MCP credentials for server {server_id}", logger)


@router.delete("/mcp/{server_id}")
async def delete_mcp_credentials(
    server_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    Delete all credentials for an MCP server instance.
    """
    try:
        credential_service = UnifiedCredentialService(db, ecosystem_id)
        
        success = credential_service.delete_mcp_credentials(server_id)
        
        if success:
            logger.info(f"Deleted MCP credentials for server {server_id} in ecosystem {ecosystem_id}")
            return {"status": "success", "server_id": server_id, "ecosystem_id": ecosystem_id}
        else:
            return {"status": "not_found", "server_id": server_id, "ecosystem_id": ecosystem_id}
            
    except Exception as e:
        raise create_safe_500_error(e, f"deleting MCP credentials for server {server_id}", logger)


# ============================================================================
# Tool Credentials Endpoints
# ============================================================================

@router.get("/tools/{tool_name}", response_model=ToolCredentialResponse)
async def get_tool_credentials(
    tool_name: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    Get credentials for a tool.
    """
    try:
        credential_service = UnifiedCredentialService(db, ecosystem_id)
        api_key = credential_service.get_tool_api_key(tool_name)
        
        return ToolCredentialResponse(
            tool_name=tool_name,
            has_api_key=api_key is not None,
            api_key_masked=mask_api_key(api_key)
        )
        
    except Exception as e:
        raise create_safe_500_error(e, f"getting tool credentials for {tool_name}", logger)


@router.post("/tools/{tool_name}")
async def set_tool_credentials(
    tool_name: str,
    credentials: ToolCredentialInput,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    Set API key for a tool.
    """
    try:
        credential_service = UnifiedCredentialService(db, ecosystem_id)
        
        success = credential_service.set_tool_api_key(
            tool_name=tool_name,
            api_key=credentials.api_key
        )
        
        if success:
            logger.info(f"Set tool credentials for {tool_name} in ecosystem {ecosystem_id}")
            return {"status": "success", "tool_name": tool_name, "ecosystem_id": ecosystem_id}
        else:
            raise HTTPException(status_code=500, detail="Failed to store tool credentials")
            
    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, f"setting tool credentials for {tool_name}", logger)


# ============================================================================
# Test and Summary Endpoints
# ============================================================================

@router.post("/test/{provider}", response_model=CredentialTestResult)
async def test_provider_credentials(
    provider: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    Test if credentials for a provider are configured and valid.
    
    This performs basic validation. For actual API connectivity testing,
    use the provider-specific health check endpoints.
    """
    try:
        credential_service = UnifiedCredentialService(db, ecosystem_id)
        result = credential_service.test_provider_credentials(provider)
        
        return CredentialTestResult(
            provider=provider,
            status=result["status"],
            is_configured=result["is_configured"],
            has_api_key=result["has_api_key"],
            has_endpoint=result["has_endpoint"],
            has_config=result["has_config"],
            source_ecosystem_id=result.get("source_ecosystem_id"),
            error=result.get("error")
        )
        
    except Exception as e:
        raise create_safe_500_error(e, f"testing {provider} credentials", logger)


@router.get("/summary", response_model=CredentialSummary)
async def get_credential_summary(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    Get a summary of all credentials for this ecosystem.
    
    Shows counts by category (providers, MCP servers, tools, OAuth, system).
    """
    try:
        credential_service = UnifiedCredentialService(db, ecosystem_id)
        summary = credential_service.get_credential_summary()
        
        return CredentialSummary(
            ecosystem_id=summary["ecosystem_id"],
            providers=summary["providers"],
            mcp_servers=summary["mcp_servers"],
            tools=summary["tools"],
            oauth=summary["oauth"],
            system=summary["system"]
        )
        
    except Exception as e:
        raise create_safe_500_error(e, "getting credential summary", logger)

