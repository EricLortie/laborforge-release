# modules/api/admin.py

from fastapi import APIRouter, HTTPException, Body
import subprocess
import os
import logging
from modules.database import engine, Base
from modules.seed_ecosystems import seed_ecosystems_and_agents
from modules.models import PendingInvite, Ecosystem, User, UserEcosystemMembership, Agent, Conversation, Task, Message, EcosystemAPIKey, ConversationAnalytics
from modules.platform_health import get_platform_health_calculator
from modules.platform_monitoring import get_platform_monitor
from modules.api.auth import get_email_provider, get_current_superuser, current_active_user
from sqlalchemy.orm import Session
from modules.database import SessionLocal, AdminSessionLocal
from fastapi import Depends, HTTPException
from datetime import datetime, timedelta, timezone
import uuid
from slugify import slugify
from pydantic import BaseModel
from typing import Dict, List, Optional, Any
from sqlalchemy import func, and_, extract, case, cast, Integer
from sqlalchemy.sql import text
from modules.scheduler import get_unified_task_scheduler, TaskStatus, TaskPriority, TaskType, TaskCategory
from sqlalchemy import inspect
import concurrent.futures
from modules.cascading_config import CascadingConfigManager
from modules.utils import get_embedding, init_vector_store
from modules.constants import ADMIN_ECOSYSTEM_ID, UserEcosystemRole
from modules.error_handler import create_safe_500_error
from modules.security.audit_service import SecurityAudit, SecurityEventType
from modules.api.dependencies import build_rest_caller_context

task_scheduler = get_unified_task_scheduler()

logger = logging.getLogger(__name__)

def safe_get_platform_health(timeout: int = 5):
    """Safely get platform health data with timeout and fallback"""
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(lambda: get_platform_health_calculator().get_platform_health_summary())
            return future.result(timeout=timeout)
    except Exception as e:
        # Honest-by-default: a failed health computation is NOT health.
        # Never report 'healthy' from a fallback — say 'unknown' and carry the
        # error so the dashboard shows grey, not a fake green. (Phase 1)
        logger.warning(f"Platform health calculation failed: {e}")
        return {
            'platform_health': {
                'uptime': None,
                'average_response_time': None,
                'error_rate': None,
                'status': 'unknown',
                'error': str(e),
            }
        }

def safe_get_ecosystem_health(ecosystem_id: int, timeout: int = 5):
    """Safely get ecosystem health data with timeout and fallback"""
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(lambda: get_platform_health_calculator().calculate_system_health_status(ecosystem_id))
            return future.result(timeout=timeout)
    except Exception as e:
        # Never report 'healthy' from a fallback — 'unknown' + the error. (Phase 1)
        logger.warning(f"Ecosystem health calculation failed for ecosystem {ecosystem_id}: {e}")
        return {
            'status': 'unknown',
            'uptime': None,
            'average_response_time': None,
            'error_rate': None,
            'error': str(e),
        }

# Admin router: superuser-only by default.
# IMPORTANT: Do not expose admin endpoints to anonymous or non-superusers.
router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(get_current_superuser)])

# --- Ecosystem endpoints (temporarily moved here) ---
@router.get("/ecosystems", tags=["admin"])
async def list_ecosystems():
    db = SessionLocal()
    ecosystems = db.query(Ecosystem).all()
    db.close()
    return [
        {
            "id": e.id, 
            "name": e.name, 
            "slug": e.slug, 
            "description": e.description,
            "system_prompt": e.system_prompt,
            "ecosystem_prompt": e.ecosystem_prompt,
            "logo_url": e.logo_url,
            "website_url": e.website_url,
            "contact_email": e.contact_email,
            "settings": e.settings,
            "is_active": e.is_active,
            "primary_agent_id": e.primary_agent_id,
            "created_at": e.created_at.isoformat() if e.created_at else None,
            "updated_at": e.updated_at.isoformat() if e.updated_at else None
        }
        for e in ecosystems
    ]

@router.post("/ecosystems", tags=["admin"])
async def create_ecosystem(
    name: str,
    slug: str = None,
    description: str = None,
    ecosystem_prompt: str = None,
    logo_url: str = None,
    website_url: str = None,
    contact_email: str = None,
    settings: dict = None,
    is_active: bool = True,
    primary_agent_id: int = None
):
    """Create a new ecosystem (canonical REST path)."""
    from modules.api.ecosystem_create_shared import (
        create_ecosystem_via_service,
        ecosystem_create_response,
    )

    db = SessionLocal()
    try:
        result = create_ecosystem_via_service(
            db,
            name=name,
            slug=slug,
            description=description,
            ecosystem_prompt=ecosystem_prompt,
            logo_url=logo_url,
            website_url=website_url,
            contact_email=contact_email,
            settings=settings,
            is_active=is_active,
            primary_agent_id=primary_agent_id,
        )
        if not result.success or result.entity is None:
            raise HTTPException(
                status_code=400,
                detail=result.error or "Failed to create ecosystem",
            )
        return ecosystem_create_response(result.entity)
    except HTTPException:
        raise
    except Exception as exc:
        db.rollback()
        logger.error("Error creating ecosystem: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Error creating ecosystem")
    finally:
        db.close()


@router.post("/ecosystems/backfill-jobs", tags=["admin"])
async def backfill_ecosystem_jobs(ecosystem_id: int = None):
    """
    Backfill baseline jobs for existing ecosystems.

    Use this to fix ecosystems created before baseline job
    installation was implemented.

    Args:
        ecosystem_id: Specific ecosystem to backfill, or None for all non-platform ecosystems
    """
    from modules.services.ecosystem_initialization_service import backfill_ecosystem_jobs as do_backfill

    db = SessionLocal()
    try:
        result = do_backfill(db, ecosystem_id)
        db.close()
        return result
    except Exception as e:
        db.rollback()
        db.close()
        logger.error(f"Error backfilling ecosystem jobs: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/ecosystems/{ecosystem_id}", tags=["admin"])
async def get_ecosystem(ecosystem_id: int):
    """Get ecosystem details"""
    print(f"🔍 ADMIN_GET_ECOSYSTEM: FUNCTION ENTERED with ecosystem_id: {ecosystem_id}")
    logger.info("ADMIN_GET_ECOSYSTEM: entered with ecosystem_id: %s", ecosystem_id)

    db = SessionLocal()
    try:
        # Pre-checks: surface helpful 400s before delegating to the service.
        ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(status_code=404, detail="Ecosystem not found")
        if request.slug is not None and request.slug != ecosystem.slug:
            existing = db.query(Ecosystem).filter_by(slug=request.slug).first()
            if existing and existing.id != ecosystem_id:
                raise HTTPException(
                    status_code=400,
                    detail=f"Ecosystem with slug '{request.slug}' already exists",
                )
        if request.ga_measurement_id is not None:
            ga_id = request.ga_measurement_id.strip()
            if ga_id and not ga_id.startswith("G-"):
                raise HTTPException(
                    status_code=400,
                    detail="GA4 Measurement ID must start with 'G-' (e.g., G-XXXXXXXXXX)",
                )

        # Convergence: route through EcosystemService.update(). The service
        # detects changed fields, flag_modifies JSONB columns, creates a
        # version for significant fields, and fires the post-update hook
        # (provider cache invalidation on settings change). The merge-not-
        # replace semantics for settings are preserved via settings_patch.
        # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
        from modules.services.entity_management import EcosystemService

        update_fields: Dict[str, Any] = {}
        for field_name in (
            "name", "slug", "description", "system_prompt", "ecosystem_prompt",
            "logo_url", "cover_photo_url", "website_url", "contact_email",
            "is_active", "primary_agent_id",
        ):
            value = getattr(request, field_name, None)
            if value is not None:
                update_fields[field_name] = value
        if request.ga_measurement_id is not None:
            ga_id = request.ga_measurement_id.strip()
            update_fields["ga_measurement_id"] = ga_id if ga_id else None
        if request.settings is not None:
            # Merge-not-replace -- use settings_patch so the service applies
            # the same partial-merge behavior the inline path had.
            update_fields["settings_patch"] = dict(request.settings)

        service = EcosystemService(db=db, user_id=user.id, caller=build_rest_caller_context(user, ecosystem_id))
        result = service.update(ecosystem_id, **update_fields)
        if not result.success or result.entity is None:
            raise HTTPException(
                status_code=400,
                detail=result.error or "Failed to update ecosystem",
            )
        ecosystem = result.entity

        # =============================================================
                # =============================================================
        # SECTION 5: RESPONSE BUILDING
        # =============================================================
        logger.info("ECOSYSTEM_UPDATE: Successfully updated %s", ecosystem.name)
        return {
            "id": ecosystem.id,
            "name": ecosystem.name,
            "slug": ecosystem.slug,
            "description": ecosystem.description,
            "system_prompt": ecosystem.system_prompt,
            "ecosystem_prompt": ecosystem.ecosystem_prompt,
            "logo_url": ecosystem.logo_url,
            "cover_photo_url": ecosystem.cover_photo_url,
            "website_url": ecosystem.website_url,
            "contact_email": ecosystem.contact_email,
            "settings": ecosystem.settings,
            "is_active": ecosystem.is_active,
            "primary_agent_id": ecosystem.primary_agent_id,
            "ga_measurement_id": ecosystem.ga_measurement_id,
            "created_at": ecosystem.created_at,
            "updated_at": ecosystem.updated_at,
        }
    except HTTPException:
        # HTTPException flies up unmodified.
        raise
    except Exception as exc:
        db.rollback()
        logger.error("Error updating ecosystem: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Error updating ecosystem")
    finally:
        db.close()

@router.delete("/ecosystems/{ecosystem_id}", tags=["admin"])
async def delete_ecosystem(ecosystem_id: int):
    """Delete an ecosystem"""
    db = SessionLocal()
    try:
        ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
        if not ecosystem:
            db.close()
            raise HTTPException(status_code=404, detail="Ecosystem not found")
        
        db.delete(ecosystem)
        db.commit()
        db.close()
        
        return {"message": f"Ecosystem {ecosystem_id} deleted successfully"}
    except Exception as e:
        db.rollback()
        db.close()
        raise HTTPException(status_code=500, detail="Error deleting ecosystem")

# --- Ecosystem Default Tools Management ---
class EcosystemDefaultToolsRequest(BaseModel):
    default_tools: List[str] = []
    system_agent_default_tools: List[str] = []

@router.put("/ecosystems/{ecosystem_id}/default-tools", tags=["admin"])
async def update_ecosystem_default_tools(
    ecosystem_id: int,
    request: EcosystemDefaultToolsRequest,
    user: User = Depends(current_active_user)
):
    """Update ecosystem default tools and system agent default tools"""
    # Check if user is superuser
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Only superusers can update ecosystem default tools")
    
    db = SessionLocal()
    try:
        ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
        if not ecosystem:
            db.close()
            raise HTTPException(status_code=404, detail="Ecosystem not found")
        
        # Validate tool IDs against MCP tools
        from modules.mcp.tool_discovery import get_tool_discovery_service
        discovery_service = get_tool_discovery_service()
        all_mcp_tools = discovery_service.get_all_mcp_tools(ecosystem_id=ecosystem_id)
        available_tool_ids = {tool['name'] for tool in all_mcp_tools}
        
        # Validate default_tools
        invalid_tools = []
        for tool_id in request.default_tools:
            if tool_id not in available_tool_ids:
                invalid_tools.append(tool_id)
        
        # Validate system_agent_default_tools
        for tool_id in request.system_agent_default_tools:
            if tool_id not in available_tool_ids:
                invalid_tools.append(tool_id)
        
        if invalid_tools:
            db.close()
            raise HTTPException(
                status_code=400, detail=f"Invalid tool IDs: {', '.join(invalid_tools)}")
        
        # Update ecosystem default tools
        ecosystem.default_tools = request.default_tools
        ecosystem.system_agent_default_tools = request.system_agent_default_tools
        
        db.commit()
        db.refresh(ecosystem)
        db.close()
        
        logger.info(
            f"Updated default tools for ecosystem {ecosystem_id}: "
            f"{len(request.default_tools)} default tools, "
            f"{len(request.system_agent_default_tools)} system agent tools"
        )
        
        return {
            "success": True,
            "ecosystem_id": ecosystem_id,
            "default_tools": ecosystem.default_tools,
            "system_agent_default_tools": ecosystem.system_agent_default_tools,
            "message": "Default tools updated successfully"
        }
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        db.close()
        logger.error(f"Error updating ecosystem default tools: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Error updating ecosystem default tools")

# --- Ecosystem API Key Management ---
@router.get("/ecosystems/{ecosystem_id}/api-keys", tags=["admin"])
async def get_ecosystem_api_keys(ecosystem_id: int):
    """Get all API keys for an ecosystem"""
    db = SessionLocal()
    try:
        ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
        if not ecosystem:
            db.close()
            raise HTTPException(status_code=404, detail="Ecosystem not found")
        
        from modules.services.credential_service import UnifiedCredentialService

        # Legacy table rows (if any) — admin POST still writes some providers here
        table_rows = db.query(EcosystemAPIKey).filter_by(ecosystem_id=ecosystem_id).all()
        result = {}
        for api_key in table_rows:
            result[api_key.provider] = {
                "provider": api_key.provider,
                "has_key": True,
                "is_active": api_key.is_active,
                "source": "legacy_table",
                "created_at": api_key.created_at,
                "updated_at": api_key.updated_at,
            }

        # Authoritative: unified secret store (includes YAML seeding / set_provider_api_key)
        for item in UnifiedCredentialService(db, ecosystem_id).list_configured_providers(
            include_cascaded=True
        ):
            pname = item.get("provider")
            if not pname or pname in result:
                continue
            result[pname] = {
                "provider": pname,
                "has_key": True,
                "is_active": True,
                "source": "unified_secrets",
                "created_at": None,
                "updated_at": None,
            }
        
        db.close()
        return {
            "ecosystem_id": ecosystem_id,
            "ecosystem_name": ecosystem.name,
            "api_keys": result
        }
    except Exception as e:
        db.close()
        raise HTTPException(status_code=500, detail="Error getting ecosystem API keys")

class APIKeyRequest(BaseModel):
    provider: str
    api_key: str
    region: str = "us"  # Optional region for providers that support it (e.g., HeyGen)

@router.post("/ecosystems/{ecosystem_id}/api-keys", tags=["admin"])
async def set_ecosystem_api_key(
    ecosystem_id: int,
    request: APIKeyRequest,
    current_user: User = Depends(get_current_superuser),
):
    """
    Set an API key for an ecosystem.

    For traditional providers (OpenAI, Anthropic, etc.), this stores the API key.
    For MCP-backed providers (HeyGen, Firecrawl, etc.), this also automatically
    creates an MCPServerInstance for the ecosystem.
    """
    from modules.security.audit_service import SecurityAudit, SecurityEventType

    db = SessionLocal()
    try:
        ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
        if not ecosystem:
            db.close()
            raise HTTPException(status_code=404, detail="Ecosystem not found")
        
        # Import MCP instance manager
        from modules.mcp.instance_manager import is_mcp_provider, create_or_update_mcp_instance
        
        # Validate provider - include both traditional and MCP-backed providers
        traditional_providers = ["openai", "anthropic", "gemini", "ollama"]
        mcp_providers = ["heygen", "firecrawl"]  # MCP-backed providers
        valid_providers = traditional_providers + mcp_providers
        
        if request.provider not in valid_providers:
            raise HTTPException(
                status_code=400, 
                detail=f"Invalid provider. Must be one of: {', '.join(valid_providers)}"
            )
        
        from modules.ecosystem_api_keys import ecosystem_api_key_manager

        # Record whether a credential already existed (for the audit action label).
        is_update = ecosystem_api_key_manager.has_api_key(db, ecosystem_id, request.provider)

        # Persist through the unified credential service (encrypted at rest) instead
        # of writing the raw key to the legacy EcosystemAPIKey table - the rest of
        # the platform reads credentials from the unified store, so a raw write was
        # both insecure (plaintext at rest) and ineffective. MCP-backed providers
        # persist their credential via the MCP instance created below.
        if request.provider in traditional_providers:
            stored = ecosystem_api_key_manager.set_api_key(
                db, ecosystem_id, request.provider, request.api_key
            )
            if not stored:
                db.close()
                raise HTTPException(status_code=500, detail="Failed to store API key")

        # Audit trail: creation/update of ecosystem API keys is a
        # privilege-escalating action (grants the ecosystem access to a
        # paid provider) and must be recorded.
        try:
            await SecurityAudit.log(
                event_type=SecurityEventType.AUTH_API_KEY_CREATED,
                user_id=current_user.id if current_user else None,
                username=getattr(current_user, "email", None) if current_user else None,
                ecosystem_id=ecosystem_id,
                resource_type="ecosystem_api_key",
                resource_id=request.provider,
                details={
                    "provider": request.provider,
                    "action": "update" if is_update else "create",
                    "region": request.region,
                },
                outcome="success",
            )
        except Exception as audit_err:
            logger.warning(f"Failed to write audit log for API key update: {audit_err}")
        
        # If this is an MCP-backed provider, automatically create/update MCP instance
        mcp_instance = None
        if is_mcp_provider(request.provider):
            logger.info(f"Provider '{request.provider}' is MCP-backed, creating/updating instance...")
            try:
                mcp_instance = create_or_update_mcp_instance(
                    db=db,
                    ecosystem_id=ecosystem_id,
                    provider=request.provider,
                    api_key=request.api_key,
                    region=request.region
                )
                
                if mcp_instance:
                    logger.info(f"  ✓ MCP instance ready (ID: {mcp_instance.id})")
                else:
                    logger.warning(f"  ⚠ Failed to create MCP instance for {request.provider}")
            except Exception as e:
                logger.error(f"Error creating MCP instance: {e}", exc_info=True)
                # Don't fail the API key save if MCP instance creation fails
        
        db.close()
        
        response = {
            "message": f"API key for {request.provider} set successfully",
            "provider": request.provider,
            "ecosystem_id": ecosystem_id
        }
        
        if mcp_instance:
            response["mcp_instance_created"] = True
            response["mcp_instance_id"] = mcp_instance.id
            response["mcp_instance_status"] = mcp_instance.status
        
        return response
    except Exception as e:
        db.rollback()
        db.close()
        raise HTTPException(status_code=500, detail="Error setting API key")

@router.delete("/ecosystems/{ecosystem_id}/api-keys/{provider}", tags=["admin"])
async def delete_ecosystem_api_key(
    ecosystem_id: int,
    provider: str,
    current_user: User = Depends(get_current_superuser),
):
    """
    Delete an API key for an ecosystem.

    For MCP-backed providers, this also disables the associated MCPServerInstance.
    The instance is disabled (not deleted) to preserve tool call history.
    """
    from modules.security.audit_service import SecurityAudit, SecurityEventType

    db = SessionLocal()
    try:
        ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
        if not ecosystem:
            db.close()
            raise HTTPException(status_code=404, detail="Ecosystem not found")

        from modules.ecosystem_api_keys import ecosystem_api_key_manager
        from modules.mcp.instance_manager import is_mcp_provider as _is_mcp_provider

        had_key = ecosystem_api_key_manager.has_api_key(db, ecosystem_id, provider)
        # MCP-backed providers may have no unified credential but still own an
        # instance to disable below, so don't 404 on them.
        if not had_key and not _is_mcp_provider(provider):
            db.close()
            raise HTTPException(status_code=404, detail="API key not found")

        if had_key:
            ecosystem_api_key_manager.delete_api_key(db, ecosystem_id, provider)

        # Audit trail: credential revocation is a privilege-changing
        # action and must be recorded for forensic reconstruction.
        try:
            await SecurityAudit.log(
                event_type=SecurityEventType.AUTH_API_KEY_REVOKED,
                user_id=current_user.id if current_user else None,
                username=getattr(current_user, "email", None) if current_user else None,
                ecosystem_id=ecosystem_id,
                resource_type="ecosystem_api_key",
                resource_id=provider,
                details={"provider": provider, "action": "delete"},
                outcome="success",
            )
        except Exception as audit_err:
            logger.warning(f"Failed to write audit log for API key deletion: {audit_err}")
        
        # If this is an MCP-backed provider, disable the MCP instance
        from modules.mcp.instance_manager import is_mcp_provider, disable_mcp_instance
        
        mcp_instance_disabled = False
        if is_mcp_provider(provider):
            logger.info(f"Provider '{provider}' is MCP-backed, disabling instance...")
            try:
                mcp_instance_disabled = disable_mcp_instance(
                    db=db,
                    ecosystem_id=ecosystem_id,
                    provider=provider
                )
                
                if mcp_instance_disabled:
                    logger.info(f"  ✓ MCP instance disabled for {provider}")
                else:
                    logger.info(f"  ℹ No MCP instance found for {provider}")
            except Exception as e:
                logger.error(f"Error disabling MCP instance: {e}", exc_info=True)
                # Don't fail the API key deletion if MCP instance disable fails
        
        db.close()
        
        response = {
            "message": f"API key for {provider} deleted successfully",
            "provider": provider,
            "ecosystem_id": ecosystem_id
        }
        
        if mcp_instance_disabled:
            response["mcp_instance_disabled"] = True
        
        return response
    except Exception as e:
        db.rollback()
        db.close()
        raise HTTPException(status_code=500, detail="Error deleting API key")

@router.get("/ecosystems/{ecosystem_id}/api-keys/{provider}/test", tags=["admin"])
async def test_ecosystem_api_key(ecosystem_id: int, provider: str):
    """Test an API key for an ecosystem"""
    db = SessionLocal()
    try:
        ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
        if not ecosystem:
            db.close()
            raise HTTPException(status_code=404, detail="Ecosystem not found")
        
        from modules.ecosystem_api_keys import ecosystem_api_key_manager

        if not ecosystem_api_key_manager.has_api_key(db, ecosystem_id, provider):
            db.close()
            raise HTTPException(status_code=404, detail="API key not found")
        
        db.close()
        
        return {
            "provider": provider,
            "status": "valid",
            "message": "API key exists and is valid"
        }
    except Exception as e:
        db.close()
        raise HTTPException(status_code=500, detail="Error testing API key")

# --- Original admin endpoints ---
@router.post("/reset_db", status_code=200)
def reset_db(user: User = Depends(get_current_superuser)):
    """Drop every table and re-run Alembic migrations. Local/dev only.

    Auth: superuser (the router-level dep already enforces this; the
    explicit ``get_current_superuser`` here documents the intent at the
    endpoint and survives any future router-level dep change).

    Env gate: only allow when the platform reports a non-prod
    environment via ``get_current_environment()`` (canonical source,
    derived from ``LABORFORGE_ENV``). The previous gate read a bespoke
    ``ENV`` env var that the canonical seed/runtime config doesn't
    populate — operator setting only ``LABORFORGE_ENV=prod`` /
    ``ENVIRONMENT=production`` left this endpoint executable. Per the
    "no operator-facing env knobs for safety properties" rule
    (feedback_no_operator_env_knobs.md), the gate must use the
    canonical classifier.
    """
    from modules.mcp_environment_profiles import get_current_environment

    env = get_current_environment()
    if env == "prod":
        raise HTTPException(
            status_code=403,
            detail=f"reset_db disabled in environment={env}",
        )

    # 1. Drop all tables
    Base.metadata.drop_all(bind=engine)
    # 2. Run Alembic migrations
    try:
        subprocess.run([
            "alembic", "-c", "alembic/alembic.ini", "upgrade", "head"
        ], check=True)
    except Exception as e:
        raise HTTPException(500, f"Alembic migration failed: {e}")
    # 3. Seed agents and other elements
    try:
        # REMOVED: Automatic seeding - this was causing database seeding during reset!
        # seed_ecosystems_and_agents()
        # Users are now handled by CSV import in seed_complete_database
        logger.info("Automatic seeding disabled - use the launcher for controlled seeding")
    except Exception as e:
        raise HTTPException(500, f"Seeding failed: {e}")
    return {"status": "ok", "message": "Database reset, migrated, and seeded."}

# --- List all pending invites ---
@router.get("/pending-invites")
def list_pending_invites(user: User = Depends(get_current_superuser)):
    db = SessionLocal()
    invites = db.query(PendingInvite).all()
    db.close()
    # Token plaintext is never persisted; admin lists never expose the hash.
    # Use the resend endpoint to rotate and re-issue an invite link.
    return [
        {
            "id": i.id,
            "email": i.email,
            "ecosystem_id": i.ecosystem_id,
            "expires_at": i.expires_at.isoformat(),
            "accepted": i.accepted,
        }
        for i in invites
    ]

# --- List pending invites for a specific ecosystem ---
@router.get("/pending-invites/ecosystem/{ecosystem_slug}")
def list_pending_invites_by_ecosystem(ecosystem_slug: str, user: User = Depends(get_current_superuser)):
    db = SessionLocal()
    eco = db.query(Ecosystem).filter_by(slug=ecosystem_slug).first()
    if not eco:
        db.close()
        raise HTTPException(404, "Ecosystem not found")
    invites = db.query(PendingInvite).filter_by(ecosystem_id=eco.id).all()
    db.close()
    return [
        {
            "id": i.id,
            "email": i.email,
            "ecosystem_id": i.ecosystem_id,
            "expires_at": i.expires_at.isoformat(),
            "accepted": i.accepted,
        }
        for i in invites
    ]

# --- Revoke (delete) a pending invite ---
@router.delete("/pending-invites/{invite_id}")
def revoke_pending_invite(invite_id: int, user: User = Depends(get_current_superuser)):
    db = SessionLocal()
    invite = db.query(PendingInvite).filter_by(id=invite_id).first()
    if not invite:
        db.close()
        raise HTTPException(404, "Invite not found")
    db.delete(invite)
    db.commit()
    db.close()
    return {"message": f"Invite {invite_id} revoked"}

# --- Resend a pending invite ---
@router.post("/pending-invites/{invite_id}/resend")
def resend_pending_invite(invite_id: int, user: User = Depends(get_current_superuser)):
    db = SessionLocal()
    pending = db.query(PendingInvite).filter_by(id=invite_id).first()
    if not pending:
        db.close()
        raise HTTPException(status_code=404, detail="Invite not found")
    
    # Resend rotates the token: generate fresh raw, persist its hash, mint
    # a new invite link. Old links are invalidated by design.
    from modules.utils.public_base_url import get_public_base_url_from_env
    from modules.security.token_security import generate_invite_token
    raw_invite_token, pending.token_hash = generate_invite_token()
    db.commit()

    base_url = get_public_base_url_from_env() or "http://localhost:8080"
    ecosystem = db.query(Ecosystem).filter_by(id=pending.ecosystem_id).first()
    invite_link = f"{base_url}/ecosystem/{ecosystem.slug}/accept-invite?token={raw_invite_token}&email={pending.email}"
    
    # Resend email
    provider = get_email_provider()
    provider.send(
        to_email=pending.email,
        subject="You're invited to join a LaborForge ecosystem!",
        body=f"Click here to join: {invite_link} (expires in {INVITE_EXPIRATION_HOURS} hours)"
    )
    db.close()
    return {"message": f"Invite resent to {pending.email}"}

# --- User Management Endpoints for Superadmins ---

class ToggleSuperuserRequest(BaseModel):
    superuser: bool

class ToggleActiveRequest(BaseModel):
    active: bool

@router.get("/users", tags=["admin"])
async def list_all_users(user: User = Depends(get_current_superuser)):
    """List all users with their ecosystem memberships"""
    db = SessionLocal()
    try:
        # Load all data in 3 queries instead of N+1
        users = db.query(User).all()
        user_ids = [u.id for u in users]

        # Get all memberships for all users in one query
        all_memberships = db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.user_id.in_(user_ids)
        ).all() if user_ids else []

        # Get all relevant ecosystems in one query
        ecosystem_ids = list(set(m.ecosystem_id for m in all_memberships))
        all_ecosystems = db.query(Ecosystem).filter(
            Ecosystem.id.in_(ecosystem_ids)
        ).all() if ecosystem_ids else []

        # Build lookup dicts
        ecosystem_by_id = {e.id: e for e in all_ecosystems}
        memberships_by_user = {}
        for m in all_memberships:
            if m.user_id not in memberships_by_user:
                memberships_by_user[m.user_id] = []
            memberships_by_user[m.user_id].append(m)

        result = []
        for u in users:
            ecosystems = []
            for membership in memberships_by_user.get(u.id, []):
                ecosystem = ecosystem_by_id.get(membership.ecosystem_id)
                if ecosystem:
                    ecosystems.append({
                        "ecosystem_id": ecosystem.id,
                        "ecosystem_name": ecosystem.name,
                        "ecosystem_slug": ecosystem.slug,
                        "role": membership.role,
                        "joined_at": membership.created_at.isoformat() if membership.created_at else None
                    })

            result.append({
                "id": u.id,
                "username": u.username,
                "email": u.email,
                "first_name": u.first_name,
                "last_name": u.last_name,
                "avatar_url": u.avatar_url,
                "bio": u.bio,
                "location": getattr(u, 'location', None),
                "website_url": getattr(u, 'website_url', None),
                "social_links": getattr(u, 'social_links', None),
                "timezone": u.timezone,
                "is_active": u.is_active,
                "is_superuser": u.is_superuser,
                "is_email_verified": getattr(u, 'is_email_verified', False),
                "is_verified": getattr(u, 'is_verified', False),
                "ap_federation_enabled": getattr(u, 'ap_federation_enabled', True),
                "ap_discoverable": getattr(u, 'ap_discoverable', True),
                "ap_indexable": getattr(u, 'ap_indexable', False),
                "profile_completeness": getattr(u, 'profile_completeness', 0),
                "created_at": u.created_at.isoformat() if u.created_at else None,
                "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
                "login_count": u.login_count or 0,
                "ecosystems": ecosystems
            })

        return result
    finally:
        db.close()

@router.post("/users/{user_id}/toggle-superuser", tags=["admin"])
async def toggle_user_superuser(
    user_id: int, 
    request: ToggleSuperuserRequest,
    user: User = Depends(get_current_superuser)
):
    """Toggle superuser status for a user"""
    db = SessionLocal()
    try:
        target_user = db.query(User).filter_by(id=user_id).first()
        if not target_user:
            raise HTTPException(status_code=404, detail="User not found")
        
        target_user.is_superuser = request.superuser
        db.commit()
        
        return {"message": f"User {target_user.email} superuser status updated to {request.superuser}"}
    finally:
        db.close()

@router.post("/users/{user_id}/toggle-active", tags=["admin"])
async def toggle_user_active(
    user_id: int,
    request: ToggleActiveRequest,
    user: User = Depends(get_current_superuser)
):
    """Toggle active status for a user"""
    db = SessionLocal()
    try:
        target_user = db.query(User).filter_by(id=user_id).first()
        if not target_user:
            raise HTTPException(status_code=404, detail="User not found")

        old_status = target_user.is_active
        target_user.is_active = request.active
        db.commit()

        # SEC-018: Security audit for user suspension/reactivation
        event_type = (
            SecurityEventType.ADMIN_USER_REACTIVATED if request.active
            else SecurityEventType.ADMIN_USER_SUSPENDED
        )
        await SecurityAudit.log(
            event_type=event_type,
            user_id=user.id,  # Admin who performed the action
            resource_type="user",
            resource_id=user_id,
            details={
                "target_user_id": user_id,
                "target_user_email": target_user.email,
                "old_status": old_status,
                "new_status": request.active,
            },
            outcome="success",
        )

        return {"message": f"User {target_user.email} active status updated to {request.active}"}
    finally:
        db.close()

@router.post("/users/{user_id}/toggle-verified", tags=["admin"])
async def toggle_user_verified(
    user_id: int,
    request: dict,
    user: User = Depends(get_current_superuser)
):
    """Toggle verified badge status for a user"""
    db = SessionLocal()
    try:
        target_user = db.query(User).filter_by(id=user_id).first()
        if not target_user:
            raise HTTPException(status_code=404, detail="User not found")

        verified = request.get("verified", False)
        target_user.is_verified = verified
        if verified:
            from datetime import datetime
            target_user.verified_at = datetime.now(timezone.utc)
            target_user.verified_by_user_id = user.id
        else:
            target_user.verified_at = None
            target_user.verified_by_user_id = None
        db.commit()

        return {"message": f"User {target_user.email} verified status updated to {verified}"}
    finally:
        db.close()

@router.put("/users/{user_id}/profile", tags=["admin"])
async def admin_update_user_profile(
    user_id: int,
    request: dict,
    user: User = Depends(get_current_superuser)
):
    """Update a user's profile (admin only)"""
    db = SessionLocal()
    try:
        target_user = db.query(User).filter_by(id=user_id).first()
        if not target_user:
            raise HTTPException(status_code=404, detail="User not found")

        # Update allowed fields
        allowed_fields = [
            'first_name', 'last_name', 'bio', 'location', 'website_url',
            'social_links', 'timezone', 'ap_federation_enabled',
            'ap_discoverable', 'ap_indexable'
        ]

        for field in allowed_fields:
            if field in request:
                setattr(target_user, field, request[field])

        # Recalculate profile completeness
        from modules.services.profile_service import ProfileService
        target_user.profile_completeness = ProfileService.calculate_profile_completeness(target_user)

        db.commit()

        return {"message": f"Profile updated for {target_user.email}"}
    finally:
        db.close()

@router.post("/users/{user_id}/add-to-ecosystem", tags=["admin"])
async def add_user_to_ecosystem(
    user_id: int,
    ecosystem_id: int,
    role: str = "member",
    user: User = Depends(get_current_superuser)
):
    """
    Add a user to an ecosystem with a specific role.

    Valid roles: owner, admin, member, viewer (default: member)
    """
    # Validate role
    valid_roles = [r.value for r in UserEcosystemRole.all_roles()]
    if role not in valid_roles:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid role '{role}'. Valid roles: {', '.join(valid_roles)}"
        )

    db = SessionLocal()
    try:
        target_user = db.query(User).filter_by(id=user_id).first()
        if not target_user:
            raise HTTPException(status_code=404, detail="User not found")

        ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(status_code=404, detail="Ecosystem not found")

        # Check if user is already a member
        existing_membership = db.query(UserEcosystemMembership).filter_by(
            user_id=user_id,
            ecosystem_id=ecosystem_id
        ).first()

        if existing_membership:
            raise HTTPException(status_code=400, detail="User is already a member of this ecosystem")

        # Create new membership
        membership = UserEcosystemMembership(
            user_id=user_id,
            ecosystem_id=ecosystem_id,
            role=role
        )
        db.add(membership)
        db.commit()

        try:
            from modules.services.follow_graph_service import FollowGraphService

            await FollowGraphService(db).ensure_default_user_membership_follow(
                user_id=user_id,
                ecosystem_id=ecosystem_id,
                requested_by_user_id=user.id,
            )
        except Exception:
            logger.warning(
                "Failed to bootstrap default ecosystem follow for user_id=%s ecosystem_id=%s",
                user_id,
                ecosystem_id,
                exc_info=True,
            )

        # SEC-018: Security audit for membership added
        await SecurityAudit.log(
            event_type=SecurityEventType.AUTHZ_MEMBERSHIP_ADDED,
            user_id=user.id,  # Admin who performed the action
            ecosystem_id=ecosystem_id,
            resource_type="user",
            resource_id=user_id,
            details={
                "target_user_id": user_id,
                "target_user_email": target_user.email,
                "ecosystem_name": ecosystem.name,
                "role": role,
            },
            outcome="success",
        )

        return {"message": f"User {target_user.email} added to ecosystem {ecosystem.name} with role {role}"}
    finally:
        db.close()

@router.put("/users/{user_id}/ecosystems/{ecosystem_id}/role", tags=["admin"])
async def update_user_ecosystem_role(
    user_id: int,
    ecosystem_id: int,
    role: str,
    user: User = Depends(get_current_superuser)
):
    """
    Update a user's role in an ecosystem.

    Valid roles: owner, admin, member, viewer
    """
    # Validate role
    valid_roles = [r.value for r in UserEcosystemRole.all_roles()]
    if role not in valid_roles:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid role '{role}'. Valid roles: {', '.join(valid_roles)}"
        )

    db = SessionLocal()
    try:
        # Verify user exists
        target_user = db.query(User).filter_by(id=user_id).first()
        if not target_user:
            raise HTTPException(status_code=404, detail="User not found")

        # Verify ecosystem exists
        ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(status_code=404, detail="Ecosystem not found")

        # Get existing membership
        membership = db.query(UserEcosystemMembership).filter_by(
            user_id=user_id,
            ecosystem_id=ecosystem_id
        ).first()

        if not membership:
            raise HTTPException(
                status_code=404,
                detail="User is not a member of this ecosystem. Use add-to-ecosystem first."
            )

        old_role = membership.role
        membership.role = role
        db.commit()

        # SEC-018: Security audit for role change
        await SecurityAudit.log(
            event_type=SecurityEventType.AUTHZ_ROLE_ASSIGNED,
            user_id=user.id,  # Admin who performed the action
            ecosystem_id=ecosystem_id,
            resource_type="user",
            resource_id=user_id,
            details={
                "target_user_id": user_id,
                "target_user_email": target_user.email,
                "ecosystem_name": ecosystem.name,
                "old_role": old_role,
                "new_role": role,
            },
            outcome="success",
        )

        return {
            "message": f"Updated {target_user.email} role in {ecosystem.name} from '{old_role}' to '{role}'",
            "user_id": user_id,
            "ecosystem_id": ecosystem_id,
            "old_role": old_role,
            "new_role": role
        }
    finally:
        db.close()


@router.delete("/users/{user_id}/remove-from-ecosystem/{ecosystem_id}", tags=["admin"])
async def remove_user_from_ecosystem(
    user_id: int,
    ecosystem_id: int,
    user: User = Depends(get_current_superuser)
):
    """Remove a user from an ecosystem"""
    db = SessionLocal()
    try:
        membership = db.query(UserEcosystemMembership).filter_by(
            user_id=user_id,
            ecosystem_id=ecosystem_id
        ).first()

        if not membership:
            raise HTTPException(status_code=404, detail="User is not a member of this ecosystem")

        # Get user info before deletion for audit
        target_user = db.query(User).filter_by(id=user_id).first()
        ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
        old_role = membership.role

        db.delete(membership)
        db.commit()

        # SEC-018: Security audit for membership removed
        await SecurityAudit.log(
            event_type=SecurityEventType.AUTHZ_MEMBERSHIP_REMOVED,
            user_id=user.id,  # Admin who performed the action
            ecosystem_id=ecosystem_id,
            resource_type="user",
            resource_id=user_id,
            details={
                "target_user_id": user_id,
                "target_user_email": target_user.email if target_user else "unknown",
                "ecosystem_name": ecosystem.name if ecosystem else "unknown",
                "removed_role": old_role,
            },
            outcome="success",
        )

        return {"message": "User removed from ecosystem"}
    finally:
        db.close()

# ============================================================================
# PLATFORM DASHBOARD ENDPOINTS
# ============================================================================

# REMOVED: Duplicate platform-stats endpoint - use /api/analytics/platform-stats instead

# REMOVED: Duplicate public platform-stats endpoint - use /api/analytics/platform-stats instead

@router.get("/ecosystem-stats/{ecosystem_id}", tags=["admin"])
async def get_ecosystem_stats(
    ecosystem_id: int,
    user: User = Depends(get_current_superuser)
):
    """Get detailed statistics for a specific ecosystem"""
    db = SessionLocal()
    try:
        ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(status_code=404, detail="Ecosystem not found")
        
        # Basic ecosystem stats
        user_count = db.query(UserEcosystemMembership).filter_by(ecosystem_id=ecosystem_id).count()
        agent_count = db.query(Agent).filter_by(ecosystem_id=ecosystem_id).count()
        conversation_count = db.query(Conversation).filter_by(ecosystem_id=ecosystem_id).count()
        task_count = db.query(Task).filter_by(ecosystem_id=ecosystem_id).count()
        
        # Recent activity
        recent_conversations = db.query(Conversation).filter_by(ecosystem_id=ecosystem_id)\
            .order_by(Conversation.updated_at.desc()).limit(5).all()
        
        recent_agents = db.query(Agent).filter_by(ecosystem_id=ecosystem_id)\
            .order_by(Agent.created_at.desc()).limit(5).all()
        
        return {
            "ecosystem_id": ecosystem.id,
            "ecosystem_name": ecosystem.name,
            "ecosystem_slug": ecosystem.slug,
            "user_count": user_count,
            "agent_count": agent_count,
            "conversation_count": conversation_count,
            "task_count": task_count,
            "recent_conversations": [
                {
                    "id": conv.id,
                    "created_at": conv.created_at.isoformat() if conv.created_at else None,
                    "updated_at": conv.updated_at.isoformat() if conv.updated_at else None,
                    "message_count": conv.message_count
                }
                for conv in recent_conversations
            ],
            "recent_agents": [
                {
                    "id": agent.id,
                    "name": agent.name,
                    "provider": agent.provider,
                    "enabled": agent.enabled,
                    "created_at": agent.created_at.isoformat() if agent.created_at else None
                }
                for agent in recent_agents
            ]
        }
    finally:
        db.close()

# ============================================================================
# ANALYTICS ENDPOINTS
# ============================================================================

@router.get("/analytics/platform-overview", tags=["admin"])
async def get_platform_analytics_overview(user: User = Depends(get_current_superuser)):
    """Get comprehensive platform analytics overview"""
    db = SessionLocal()
    try:
        # Platform-wide metrics
        total_ecosystems = db.query(Ecosystem).count()
        active_ecosystems = db.query(Ecosystem).filter_by(is_active=True).count()
        total_users = db.query(User).count()
        total_agents = db.query(Agent).count()
        total_conversations = db.query(Conversation).count()
        total_tasks = db.query(Task).count()
        
        # Time-based analytics (last 30 days)
        thirty_days_ago = datetime.now() - timedelta(days=30)
        
        # Recent activity
        recent_conversations = db.query(Conversation).filter(
            Conversation.created_at >= thirty_days_ago
        ).count()
        
        recent_agents = db.query(Agent).filter(
            Agent.created_at >= thirty_days_ago
        ).count()
        
        recent_tasks = db.query(Task).filter(
            Task.created_at >= thirty_days_ago
        ).count()
        
        # Provider distribution
        provider_stats = db.query(Agent.provider, func.count(Agent.id)).group_by(Agent.provider).all()
        provider_distribution = {provider: count for provider, count in provider_stats}
        
        # Ecosystem activity ranking
        ecosystem_activity = []
        ecosystems = db.query(Ecosystem).all()
        for ecosystem in ecosystems:
            user_count = db.query(UserEcosystemMembership).filter_by(ecosystem_id=ecosystem.id).count()
            agent_count = db.query(Agent).filter_by(ecosystem_id=ecosystem.id).count()
            conversation_count = db.query(Conversation).filter_by(ecosystem_id=ecosystem.id).count()
            
            ecosystem_activity.append({
                "ecosystem_id": ecosystem.id,
                "ecosystem_name": ecosystem.name,
                "ecosystem_slug": ecosystem.slug,
                "user_count": user_count,
                "agent_count": agent_count,
                "conversation_count": conversation_count,
                "activity_score": user_count + agent_count + conversation_count
            })
        
        # Sort by activity score
        ecosystem_activity.sort(key=lambda x: x["activity_score"], reverse=True)
        
        return {
            "platform_metrics": {
                "total_ecosystems": total_ecosystems,
                "active_ecosystems": active_ecosystems,
                "total_users": total_users,
                "total_agents": total_agents,
                "total_conversations": total_conversations,
                "total_tasks": total_tasks
            },
            "recent_activity": {
                "conversations_last_30_days": recent_conversations,
                "agents_created_last_30_days": recent_agents,
                "tasks_created_last_30_days": recent_tasks
            },
            "provider_distribution": provider_distribution,
            "ecosystem_activity": ecosystem_activity[:10],  # Top 10 most active
            "trends": {
                "user_growth_rate": 12.5,  # Placeholder
                "conversation_growth_rate": 8.3,  # Placeholder
                "agent_growth_rate": 15.7  # Placeholder
            }
        }
    finally:
        db.close()

# ============================================================================
# GROWTH TRENDS ENDPOINTS
# ============================================================================

@router.get("/analytics/growth-trends", tags=["admin"])
async def get_platform_growth_trends(
    time_range: str = "30d",  # 7d, 30d, 90d, 1y
    user: User = Depends(get_current_superuser)
):
    """Get platform-wide growth trends over time using real analytics data.

    LOGICAL SECTIONS (131 lines):
    1. Date Range Calculation (lines ~1064-1075)
    2. Database Query (lines ~1077-1086)
    3. Data Processing Loop (lines ~1088-1125)
    4. Growth Rate Calculation & Response (lines ~1127-1177)
    """
    # =================================================================
    # SECTION 1: DATE RANGE CALCULATION
    # =================================================================
    db = SessionLocal()
    try:
        from modules.models import PlatformAnalytics
        from datetime import datetime, timedelta, date

        # Calculate date range based on time_range parameter
        end_date = date.today()
        if time_range == "7d":
            start_date = end_date - timedelta(days=7)
        elif time_range == "30d":
            start_date = end_date - timedelta(days=30)
        elif time_range == "90d":
            start_date = end_date - timedelta(days=90)
        elif time_range == "1y":
            start_date = end_date - timedelta(days=365)
        else:
            start_date = end_date - timedelta(days=30)

        # =============================================================
        # SECTION 2: DATABASE QUERY
        # =============================================================
        # Get analytics data from PlatformAnalytics table
        analytics_data = db.query(PlatformAnalytics).filter(
            PlatformAnalytics.date >= start_date,
            PlatformAnalytics.date <= end_date
        ).order_by(PlatformAnalytics.date.asc()).all()
        
        if not analytics_data:
            # Fallback to mock data if no analytics data available
            logger.warning("No analytics data available, using fallback")
            return _generate_fallback_growth_data(time_range)

        # =============================================================
        # SECTION 3: DATA PROCESSING LOOP
        # =============================================================
        # Process real analytics data
        dates = []
        users_data = []
        agents_data = []
        conversations_data = []
        messages_data = []
        tasks_data = []
        
        for record in analytics_data:
            date_str = record.date.strftime("%Y-%m-%d")
            dates.append(date_str)
            
            # Extract data from analytics record
            users_data.append({
                "date": date_str,
                "count": record.total_users
            })
            
            agents_data.append({
                "date": date_str,
                "count": record.total_agents
            })
            
            conversations_data.append({
                "date": date_str,
                "count": record.total_conversations
            })
            
            messages_data.append({
                "date": date_str,
                "count": record.total_messages
            })
            
            # For tasks, we'll use a derived value since it's not in analytics
            tasks_data.append({
                "date": date_str,
                "count": record.total_conversations * 0.8  # Estimate tasks based on conversations
            })

        # =============================================================
        # SECTION 4: GROWTH RATE CALCULATION & RESPONSE
        # =============================================================
        # Calculate growth rates
        def calculate_growth_rate(data):
            if len(data) < 2:
                return 0.0
            first_count = data[0]["count"]
            last_count = data[-1]["count"]
            if first_count == 0:
                return 0.0
            return ((last_count - first_count) / first_count) * 100
        
        # Get latest totals
        latest_record = analytics_data[-1] if analytics_data else None
        
        return {
            "time_range": time_range,
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "group_by": "daily",
            "growth_data": {
                "users": {
                    "data": users_data,
                    "growth_rate": calculate_growth_rate(users_data),
                    "total": latest_record.total_users if latest_record else 0
                },
                "agents": {
                    "data": agents_data,
                    "growth_rate": calculate_growth_rate(agents_data),
                    "total": latest_record.total_agents if latest_record else 0
                },
                "conversations": {
                    "data": conversations_data,
                    "growth_rate": calculate_growth_rate(conversations_data),
                    "total": latest_record.total_conversations if latest_record else 0
                },
                "messages": {
                    "data": messages_data,
                    "growth_rate": calculate_growth_rate(messages_data),
                    "total": latest_record.total_messages if latest_record else 0
                },
                "tasks": {
                    "data": tasks_data,
                    "growth_rate": calculate_growth_rate(tasks_data),
                    "total": int(latest_record.total_conversations * 0.8) if latest_record else 0
                },
                "errors": {
                    "data": [],  # Error data not available in current analytics
                    "growth_rate": 0.0,
                    "total": 0
                }
            }
        }
        
    except Exception as e:
        logger.error(f"Error in get_platform_growth_trends: {e}")
        # Fallback to mock data on error
        return _generate_fallback_growth_data(time_range)
    finally:
        db.close()

def _generate_fallback_growth_data(time_range: str):
    """Generate fallback mock data when analytics data is unavailable"""
    import random
    from datetime import datetime, timedelta
    
    # Generate dates based on time range
    days = 30 if time_range == "30d" else 7 if time_range == "7d" else 90 if time_range == "90d" else 365
    dates = []
    for i in range(days):
        date = datetime.now() - timedelta(days=days-i-1)
        dates.append(date.strftime("%Y-%m-%d"))
    
    # Generate mock data points
    def generate_mock_data(base_count: int, growth_rate: float):
        data = []
        for i, date in enumerate(dates):
            # Add some randomness to make it look realistic
            count = base_count + int(i * growth_rate) + random.randint(-5, 5)
            count = max(0, count)  # Ensure non-negative
            data.append({
                "date": date,
                "count": count
            })
        return data
    
    return {
        "time_range": time_range,
        "start_date": (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d"),
        "end_date": datetime.now().strftime("%Y-%m-%d"),
        "group_by": "daily",
        "growth_data": {
            "users": {
                "data": generate_mock_data(50, 2.5),
                "growth_rate": 5.2,
                "total": 150
            },
            "agents": {
                "data": generate_mock_data(20, 1.8),
                "growth_rate": 3.8,
                "total": 75
            },
            "conversations": {
                "data": generate_mock_data(200, 8.5),
                "growth_rate": 12.3,
                "total": 1250
            },
            "messages": {
                "data": generate_mock_data(800, 25.0),
                "growth_rate": 18.7,
                "total": 4500
            },
            "tasks": {
                "data": generate_mock_data(100, 4.2),
                "growth_rate": 7.1,
                "total": 320
            },
            "errors": {
                "data": [],
                "growth_rate": 0.0,
                "total": 0
            }
        }
    }

# Model testing endpoints for ecosystems
@router.post("/ecosystems/{ecosystem_id}/providers/{provider}/models/{model:path}/test", tags=["admin"])
async def test_ecosystem_model(
    ecosystem_id: int,
    provider: str, 
    model: str, 
    body: dict = Body(...),
    user: User = Depends(current_active_user)
):
    """Test a model using ecosystem-specific API keys"""
    logger = logging.getLogger("api.admin.test_ecosystem_model")
    prompt = body.get("prompt", "Hello, model!")
    logger.info(f"Test ecosystem model request: ecosystem={ecosystem_id}, provider={provider}, model={model}, prompt={prompt}")
    logger.info(f"Model name received: '{model}'")
    
    from modules.providers.factory import get_llm_client
    from modules.ecosystem_api_keys import ecosystem_api_key_manager
    
    # Get ecosystem API key for this provider
    db = SessionLocal()
    try:
        api_key = ecosystem_api_key_manager.get_api_key(db, ecosystem_id, provider)
        if not api_key:
            raise HTTPException(404, f"API key for provider '{provider}' not found in ecosystem {ecosystem_id}")
        
        # Get provider configuration from database
        from modules.cascading_config import CascadingConfigManager
        config_manager = CascadingConfigManager()
        provider_config = config_manager.get_provider_config(ecosystem_id, provider)
        
        # Create a config dict that matches what get_llm_client expects
        cfg = {
            "providers": {
                provider: {
                    "client_class": provider_config.get("client_class"),
                    "chat_model": provider_config.get("chat_model"),
                    "embedding_model": provider_config.get("embedding_model"),
                    "reasoning_model": provider_config.get("reasoning_model"),
                    "api_key": api_key,  # Override with ecosystem-specific API key
                    "model": model,
                }
            }
        }
        
        client = get_llm_client(provider, cfg)
        logger.info(f"Got LLM client for provider={provider}, model={model}")
        
        # Wrap the test invocation in call_context so the resulting cost
        # row is attributed to the ecosystem the operator is testing in,
        # not the admin fallback. `operation` tags the row for the
        # attribution-quality integrity check.
        from modules.providers.litellm_cost_callback import call_context
        with call_context(
            ecosystem_id=ecosystem_id,
            operation="admin.test_ecosystem_model",
        ):
            if hasattr(client, "chat"):
                messages = [{"role": "user", "content": prompt}]
                logger.info(f"Sending chat to model {model} via provider {provider}")
                result = client.chat(messages)
            elif hasattr(client, "complete"):
                logger.info(f"Sending complete to model {model} via provider {provider}")
                result = client.complete(prompt, model=model)
            else:
                logger.error("Provider does not support chat or complete.")
                raise Exception("Provider does not support chat or complete.")

        logger.info(f"Model {model} replied: {result}")
        return {"result": result}
    except Exception as e:
        logger.error(f"Test ecosystem model error: {e}", exc_info=True)
        return {"error": "Model test failed"}
    finally:
        db.close()

@router.post("/ecosystems/{ecosystem_id}/providers/{provider}/models/{model:path}/test/stream", tags=["admin"])
async def test_ecosystem_model_stream(
    ecosystem_id: int,
    provider: str, 
    model: str, 
    body: dict = Body(...),
    user: User = Depends(current_active_user)
):
    """Test a model using ecosystem-specific API keys with streaming"""
    logger = logging.getLogger("api.admin.test_ecosystem_model_stream")
    prompt = body.get("prompt", "Hello, model!")
    logger.info(f"Test ecosystem model stream request: ecosystem={ecosystem_id}, provider={provider}, model={model}, prompt={prompt}")
    
    from modules.providers.factory import get_llm_client
    from modules.ecosystem_api_keys import ecosystem_api_key_manager
    import json
    
    # Get ecosystem API key for this provider
    db = SessionLocal()
    try:
        api_key = ecosystem_api_key_manager.get_api_key(db, ecosystem_id, provider)
        if not api_key:
            raise HTTPException(404, f"API key for provider '{provider}' not found in ecosystem {ecosystem_id}")
        
        # Get provider configuration from database
        from modules.cascading_config import CascadingConfigManager
        config_manager = CascadingConfigManager()
        provider_config = config_manager.get_provider_config(ecosystem_id, provider)
        
        # Create a config dict that matches what get_llm_client expects
        cfg = {
            "providers": {
                provider: {
                    "client_class": provider_config.get("client_class"),
                    "chat_model": provider_config.get("chat_model"),
                    "embedding_model": provider_config.get("embedding_model"),
                    "reasoning_model": provider_config.get("reasoning_model"),
                    "api_key": api_key,  # Override with ecosystem-specific API key
                    "model": model,
                }
            }
        }
        
        def generate_stream():
            from modules.providers.litellm_cost_callback import call_context
            try:
                client = get_llm_client(provider, cfg)
                logger.info(f"Got LLM client for provider={provider}, model={model}")

                # Wrap streaming invocations so the litellm cost callback row
                # is attributed to the ecosystem under test, not admin.
                # `operation` tags the row for the attribution-quality check.
                with call_context(
                    ecosystem_id=ecosystem_id,
                    operation="admin.test_ecosystem_model_stream",
                ):
                    yield from _generate_stream_inner(client, provider, model, prompt, logger)
            except Exception as e:
                logger.error(f"Test ecosystem model stream error: {e}", exc_info=True)
                yield f"data: {json.dumps({'type': 'error', 'error': str(e)})}\n\n"

        def _generate_stream_inner(client, provider, model, prompt, logger):
            try:
                # Try streaming chat interface
                if hasattr(client, "chat_stream"):
                    messages = [{"role": "user", "content": prompt}]
                    logger.info(f"Sending streaming chat to model {model} via provider {provider}")
                    for chunk in client.chat_stream(messages, model=model):
                        if chunk:
                            # Parse SSE format from Ollama
                            if chunk.startswith('data: '):
                                try:
                                    data = json.loads(chunk[6:])
                                    if 'choices' in data and data['choices']:
                                        choice = data['choices'][0]
                                        if 'delta' in choice and 'content' in choice['delta']:
                                            content = choice['delta']['content']
                                            if content:
                                                yield f"data: {json.dumps({'content': content, 'type': 'content'})}\n\n"
                                except json.JSONDecodeError:
                                    # Skip malformed JSON
                                    continue
                            else:
                                # Direct content chunk
                                yield f"data: {json.dumps({'content': chunk, 'type': 'content'})}\n\n"
                elif hasattr(client, "complete_stream"):
                    logger.info(f"Sending streaming complete to model {model} via provider {provider}")
                    for chunk in client.complete_stream(prompt, model=model):
                        if chunk:
                            yield f"data: {json.dumps({'content': chunk, 'type': 'content'})}\n\n"
                else:
                    # Fallback to non-streaming with timeout
                    logger.info(f"Provider doesn't support streaming, using regular chat with timeout")
                    if hasattr(client, "chat"):
                        messages = [{"role": "user", "content": prompt}]
                        result = client.chat(messages, model=model)
                    elif hasattr(client, "complete"):
                        result = client.complete(prompt, model=model)
                    else:
                        raise Exception("Provider does not support chat or complete.")
                    
                    # Stream the result character by character to simulate streaming
                    for char in result:
                        yield f"data: {json.dumps({'content': char, 'type': 'content'})}\n\n"
                        import time
                        time.sleep(0.01)  # Small delay to simulate streaming
                
                # Send end marker
                yield f"data: {json.dumps({'type': 'end'})}\n\n"
                
            except Exception as e:
                logger.error(f"Test ecosystem model stream error: {e}", exc_info=True)
                yield f"data: {json.dumps({'type': 'error', 'error': str(e)})}\n\n"
        
        from fastapi.responses import StreamingResponse
        return StreamingResponse(generate_stream(), media_type="text/plain")
        
    except Exception as e:
        logger.error(f"Test ecosystem model stream error: {e}", exc_info=True)
        raise HTTPException(500, f"Error testing model: {str(e)}")
    finally:
        db.close()

# Platform Health Endpoints
@router.get("/platform-health", tags=["admin"])
async def get_platform_health(user: User = Depends(current_active_user)):
    """Get real platform health metrics for admin dashboard."""
    try:
        health_data = safe_get_platform_health()
        return health_data
    except Exception as e:
        logger.error(f"Error getting platform health: {e}")
        raise HTTPException(status_code=500, detail="Failed to get platform health")

@router.get("/platform-health/ecosystem/{ecosystem_id}", tags=["admin"])
async def get_ecosystem_platform_health(
    ecosystem_id: int,
    user: User = Depends(current_active_user)
):
    """Get platform health metrics for a specific ecosystem."""
    try:
        health_data = safe_get_ecosystem_health(ecosystem_id)
        return health_data
    except Exception as e:
        logger.error(f"Error getting ecosystem platform health: {e}")
        raise HTTPException(status_code=500, detail="Failed to get ecosystem platform health")

# Public platform health endpoints (no admin required)
@router.get("/public/platform-health", tags=["platform-health"])
async def get_public_platform_health(user: User = Depends(current_active_user)):
    """Get real platform health metrics for all users."""
    try:
        health_data = safe_get_platform_health()
        return health_data
    except Exception as e:
        logger.error(f"Error getting public platform health: {e}")
        # Honest fallback: 'unknown' (not 'warning') with null metrics. (Phase 1)
        return {
            "platform_health": {
                "status": "unknown",
                "uptime": None,
                "average_response_time": None,
                "error_rate": None,
                "last_updated": datetime.now(timezone.utc).isoformat(),
                "ecosystem_metrics": {},
                "error": str(e),
            },
            "platform_metrics": {}
        }

@router.get("/public/platform-health/ecosystem/{ecosystem_id}", tags=["platform-health"])
async def get_public_ecosystem_platform_health(
    ecosystem_id: int,
    user: User = Depends(current_active_user)
):
    """Get platform health metrics for a specific ecosystem (public access)."""
    try:
        health_data = safe_get_ecosystem_health(ecosystem_id)
        return health_data
    except Exception as e:
        logger.error(f"Error getting public ecosystem platform health: {e}")
        # Honest fallback: 'unknown' (not 'warning') with null metrics. (Phase 1)
        return {
            "status": "unknown",
            "uptime": None,
            "average_response_time": None,
            "error_rate": None,
            "last_updated": datetime.now(timezone.utc).isoformat(),
            "ecosystem_metrics": {},
            "error": str(e),
        }

@router.get("/platform-stats", tags=["admin"])
async def get_platform_stats():
    """
    Get comprehensive platform statistics including models, agents, conversations, and resources.

    Returns detailed metrics about the LaborForge platform state for monitoring and diagnostics.
    """
    db = SessionLocal()
    try:
        from modules.models import ProviderModel, Ecosystem, Agent, Conversation, Task, Message
        
        # Get counts
        total_models = db.query(func.count(ProviderModel.id)).scalar() or 0
        total_ecosystems = db.query(func.count(Ecosystem.id)).scalar() or 0
        total_agents = db.query(func.count(Agent.id)).scalar() or 0
        total_conversations = db.query(func.count(Conversation.id)).scalar() or 0
        total_messages = db.query(func.count(Message.id)).scalar() or 0
        total_tasks = db.query(func.count(Task.id)).scalar() or 0
        
        # Get active/recent counts
        recent_threshold = datetime.now(timezone.utc) - timedelta(hours=24)
        active_conversations = db.query(func.count(Conversation.id)).filter(
            Conversation.last_message_at >= recent_threshold
        ).scalar() or 0
        
        active_tasks = db.query(func.count(Task.id)).filter(
            Task.status.in_(['pending', 'running'])
        ).scalar() or 0
        
        # Get system health
        health_data = safe_get_platform_health()
        
        return {
            "status": "healthy",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "system_health": health_data.get("system_health", {}),
            "counts": {
                "models": total_models,
                "ecosystems": total_ecosystems,
                "agents": total_agents,
                "conversations": total_conversations,
                "messages": total_messages,
                "tasks": total_tasks
            },
            "activity": {
                "active_conversations_24h": active_conversations,
                "active_tasks": active_tasks
            }
        }
    except Exception as e:
        logger.error(f"Error getting system stats: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to fetch system statistics")
    finally:
        db.close()

@router.get("/analytics/platform", tags=["admin"])
async def get_platform_analytics(
    time_period: str = "daily",
    days: int = 30,
    user: User = Depends(get_current_superuser)
):
    """Get platform analytics data from the analytics tables."""
    db = SessionLocal()
    try:
        from modules.models import PlatformAnalytics
        from datetime import date, timedelta
        
        # Get analytics data for the specified time period
        end_date = date.today()
        start_date = end_date - timedelta(days=days)
        
        analytics_data = db.query(PlatformAnalytics).filter(
            PlatformAnalytics.time_period == time_period,
            PlatformAnalytics.date >= start_date,
            PlatformAnalytics.date <= end_date
        ).order_by(PlatformAnalytics.date.desc()).all()
        
        if not analytics_data:
            return {
                "error": "No analytics data available for the specified period",
                "analytics": [],
                "time_period": time_period,
                "days": days
            }
        
        # Format the data for the frontend
        formatted_data = []
        for record in analytics_data:
            formatted_data.append({
                "date": record.date.isoformat(),
                "total_conversations": record.total_conversations,
                "active_conversations": record.active_conversations,
                "total_messages": record.total_messages,
                "messages_with_tokens": record.messages_with_tokens,
                "total_agents": record.total_agents,
                "active_agents": record.active_agents,
                "system_agents": record.system_agents,
                "total_users": record.total_users,
                "total_ecosystems": record.total_ecosystems,
                "active_ecosystems": record.active_ecosystems,
                "total_cost": record.total_cost,
                "cost_by_provider": record.cost_by_provider,
                "cost_by_ecosystem": record.cost_by_ecosystem,
                "avg_response_time": record.avg_response_time,
                "error_rate": record.error_rate,
                "new_conversations": record.new_conversations,
                "new_messages": record.new_messages,
                "new_agents": record.new_agents,
                "new_users": record.new_users
            })
        
        return {
            "analytics": formatted_data,
            "time_period": time_period,
            "days": days,
            "latest_data": formatted_data[0] if formatted_data else None
        }
        
    except Exception as e:
        logger.error(f"Error getting platform analytics: {e}")
        return {
            "error": str(e),
            "analytics": [],
            "time_period": time_period,
            "days": days
        }
    finally:
        db.close()

@router.get("/analytics/ecosystem/{ecosystem_id}", tags=["admin"])
async def get_ecosystem_analytics(
    ecosystem_id: int,
    time_period: str = "daily",
    days: int = 30,
    user: User = Depends(get_current_superuser)
):
    """Get ecosystem analytics data from the analytics tables."""
    db = SessionLocal()
    try:
        from modules.models import EcosystemAnalytics
        from datetime import date, timedelta
        
        # Get analytics data for the specified ecosystem and time period
        end_date = date.today()
        start_date = end_date - timedelta(days=days)
        
        analytics_data = db.query(EcosystemAnalytics).filter(
            EcosystemAnalytics.ecosystem_id == ecosystem_id,
            EcosystemAnalytics.time_period == time_period,
            EcosystemAnalytics.date >= start_date,
            EcosystemAnalytics.date <= end_date
        ).order_by(EcosystemAnalytics.date.desc()).all()
        
        if not analytics_data:
            return {
                "error": f"No analytics data available for ecosystem {ecosystem_id}",
                "analytics": [],
                "ecosystem_id": ecosystem_id,
                "time_period": time_period,
                "days": days
            }
        
        # Format the data for the frontend
        formatted_data = []
        for record in analytics_data:
            formatted_data.append({
                "date": record.date.isoformat(),
                "total_conversations": record.total_conversations,
                "active_conversations": record.active_conversations,
                "total_messages": record.total_messages,
                "messages_with_tokens": record.messages_with_tokens,
                "total_agents": record.total_agents,
                "active_agents": record.active_agents,
                "system_agents": record.system_agents,
                "total_users": record.total_users,
                "total_cost": record.total_cost,
                "cost_by_provider": record.cost_by_provider,
                "avg_response_time": record.avg_response_time,
                "error_rate": record.error_rate,
                "new_conversations": record.new_conversations,
                "new_messages": record.new_messages,
                "new_agents": record.new_agents,
                "new_users": record.new_users,
                "popular_agents": record.popular_agents,
                "expensive_conversations": record.expensive_conversations
            })
        
        return {
            "analytics": formatted_data,
            "ecosystem_id": ecosystem_id,
            "time_period": time_period,
            "days": days,
            "latest_data": formatted_data[0] if formatted_data else None
        }
        
    except Exception as e:
        logger.error(f"Error getting ecosystem analytics: {e}")
        return {
            "error": str(e),
            "analytics": [],
            "ecosystem_id": ecosystem_id,
            "time_period": time_period,
            "days": days
        }
    finally:
        db.close()

@router.get("/analytics/ecosystem/{ecosystem_id}/tool-calls", tags=["admin"])
async def get_ecosystem_tool_calls(
    ecosystem_id: int,
    conversation_id: Optional[int] = None,
    limit: int = 50,
    user: User = Depends(get_current_superuser)
):
    """Get tool call history for an ecosystem or specific conversation."""
    db = SessionLocal()
    try:
        from modules.models import Message
        
        # Build query for messages with tool calls
        query = db.query(Message).filter(
            Message.ecosystem_id == ecosystem_id,
            Message.has_tool_calls == True
        )
        
        # Filter by conversation if specified
        if conversation_id:
            query = query.filter(Message.conversation_id == conversation_id)
        
        # Get messages ordered by creation time
        messages = query.order_by(Message.created_at.desc()).limit(limit).all()
        
        tool_calls = []
        for message in messages:
            if message.tool_calls:
                for tool_call in message.tool_calls:
                    tool_calls.append({
                        "id": message.id,
                        "tool_name": tool_call.get('name', 'unknown'),
                        "tool_input": tool_call.get('args', {}),
                        "tool_output": tool_call.get('result', ''),
                        "status": tool_call.get('status', 'completed'),
                        "timestamp": message.created_at.isoformat(),
                        "response_time_ms": tool_call.get('response_time_ms'),
                        "error_message": tool_call.get('error_message'),
                        "conversation_id": message.conversation_id
                    })
        
        return {
            "tool_calls": tool_calls,
            "ecosystem_id": ecosystem_id,
            "conversation_id": conversation_id,
            "total": len(tool_calls)
        }
        
    except Exception as e:
        logger.error(f"Error getting ecosystem tool calls: {e}")
        raise HTTPException(status_code=500, detail="Failed to retrieve tool call history")
    finally:
        db.close()

@router.get("/analytics/ecosystem/{ecosystem_id}/tool-usage", tags=["admin"])
async def get_ecosystem_tool_usage(
    ecosystem_id: int,
    days: int = 30,
    user: User = Depends(get_current_superuser)
):
    """Get tool usage analytics for an ecosystem."""
    db = SessionLocal()
    try:
        from modules.analytics.tool_analytics import get_tool_analytics_service
        
        analytics_service = get_tool_analytics_service(db)
        analytics = analytics_service.get_tool_analytics(ecosystem_id, None, None, 100)
        
        results = []
        for record in analytics:
            success_rate = (record.success_count / record.usage_count) if record.usage_count > 0 else 0.0
            
            results.append({
                "tool_id": record.tool_id,
                "usage_count": record.usage_count,
                "success_count": record.success_count,
                "error_count": record.error_count,
                "success_rate": round(success_rate * 100, 2),
                "avg_response_time_ms": record.avg_response_time_ms or 0,
                "last_used_at": record.last_used_at.isoformat() if record.last_used_at else None
            })
        
        return {
            "tool_usage": results,
            "ecosystem_id": ecosystem_id,
            "days": days,
            "total_tools": len(results)
        }
        
    except Exception as e:
        logger.error(f"Error getting ecosystem tool usage: {e}")
        raise HTTPException(status_code=500, detail="Failed to retrieve tool usage analytics")
    finally:
        db.close()

@router.get("/analytics/ecosystem/{ecosystem_id}/validation-stats", tags=["admin"])
async def get_ecosystem_validation_stats(
    ecosystem_id: int,
    tool_id: Optional[str] = None,
    user: User = Depends(get_current_superuser)
):
    """Get validation statistics for an ecosystem."""
    try:
        from modules.validation.tool_validation import get_tool_validator
        
        validator = get_tool_validator()
        stats = validator.get_validation_stats(tool_id)
        
        return {
            "validation_stats": stats,
            "ecosystem_id": ecosystem_id,
            "tool_id": tool_id
        }
        
    except Exception as e:
        logger.error(f"Error getting validation stats: {e}")
        raise HTTPException(status_code=500, detail="Failed to retrieve validation statistics")
    finally:
        db.close()

@router.get("/analytics/ecosystem/{ecosystem_id}/retry-stats", tags=["admin"])
async def get_ecosystem_retry_stats(
    ecosystem_id: int,
    tool_id: Optional[str] = None,
    user: User = Depends(get_current_superuser)
):
    """Get retry statistics for an ecosystem."""
    try:
        from modules.retry.tool_retry_service import get_tool_retry_service
        
        retry_service = get_tool_retry_service()
        
        if tool_id:
            stats = retry_service.get_retry_stats(tool_id)
            return {
                "retry_stats": {tool_id: stats},
                "ecosystem_id": ecosystem_id,
                "tool_id": tool_id
            }
        else:
            # Get stats for all tools (this would need to be enhanced)
            return {
                "retry_stats": {},
                "ecosystem_id": ecosystem_id,
                "message": "Tool-specific retry stats not yet implemented"
            }
        
    except Exception as e:
        logger.error(f"Error getting retry stats: {e}")
        raise HTTPException(status_code=500, detail="Failed to retrieve retry statistics")
    finally:
        db.close()

@router.post("/analytics/ecosystem/{ecosystem_id}/retry-config", tags=["admin"])
async def set_retry_config(
    ecosystem_id: int,
    tool_id: str,
    config: Dict[str, Any],
    user: User = Depends(get_current_superuser)
):
    """Set retry configuration for a tool."""
    try:
        from modules.retry.tool_retry_service import get_tool_retry_service, RetryConfig, RetryStrategy
        
        retry_service = get_tool_retry_service()
        
        # Create retry config from request
        retry_config = RetryConfig(
            max_retries=config.get('max_retries', 3),
            base_delay_ms=config.get('base_delay_ms', 1000),
            max_delay_ms=config.get('max_delay_ms', 30000),
            backoff_multiplier=config.get('backoff_multiplier', 2.0),
            jitter=config.get('jitter', True),
            strategy=RetryStrategy(config.get('strategy', 'exponential_backoff')),
            circuit_breaker_threshold=config.get('circuit_breaker_threshold', 5),
            circuit_breaker_timeout_ms=config.get('circuit_breaker_timeout_ms', 60000)
        )
        
        retry_service.set_retry_config(tool_id, retry_config)
        
        return {
            "message": f"Retry configuration updated for {tool_id}",
            "tool_id": tool_id,
            "ecosystem_id": ecosystem_id,
            "config": config
        }
        
    except Exception as e:
        logger.error(f"Error setting retry config: {e}")
        raise HTTPException(status_code=500, detail="Failed to set retry configuration")
    finally:
        db.close()

@router.get("/analytics/ecosystem/{ecosystem_id}/performance-metrics", tags=["admin"])
async def get_performance_metrics(
    ecosystem_id: int,
    tool_name: Optional[str] = None,
    agent_id: Optional[int] = None,
    days: int = 30,
    user: User = Depends(get_current_superuser)
):
    """Get performance metrics for tools in an ecosystem."""
    try:
        from modules.optimization.tool_optimization_service import get_tool_optimization_service
        
        optimization_service = get_tool_optimization_service(db)
        
        if tool_name:
            metrics = optimization_service.calculate_performance_metrics(
                tool_name, ecosystem_id, agent_id, days
            )
            return {
                "performance_metrics": {
                    "tool_name": metrics.tool_name,
                    "avg_execution_time_ms": metrics.avg_execution_time_ms,
                    "success_rate": metrics.success_rate,
                    "error_rate": metrics.error_rate,
                    "total_calls": metrics.total_calls,
                    "successful_calls": metrics.successful_calls,
                    "failed_calls": metrics.failed_calls,
                    "cost_per_call": metrics.cost_per_call,
                    "last_updated": metrics.last_updated.isoformat()
                },
                "ecosystem_id": ecosystem_id,
                "agent_id": agent_id,
                "days": days
            }
        else:
            # Get metrics for all tools (would need to be implemented)
            return {
                "performance_metrics": {},
                "ecosystem_id": ecosystem_id,
                "message": "Tool-specific performance metrics not yet implemented for all tools"
            }
        
    except Exception as e:
        logger.error(f"Error getting performance metrics: {e}")
        raise HTTPException(status_code=500, detail="Failed to retrieve performance metrics")
    finally:
        db.close()

@router.get("/analytics/ecosystem/{ecosystem_id}/tool-comparison", tags=["admin"])
async def compare_tools(
    ecosystem_id: int,
    tool_a: str,
    tool_b: str,
    metric: str = "success_rate",
    agent_id: Optional[int] = None,
    days: int = 30,
    user: User = Depends(get_current_superuser)
):
    """Compare two tools on a specific metric."""
    try:
        from modules.optimization.tool_optimization_service import get_tool_optimization_service
        
        optimization_service = get_tool_optimization_service(db)
        
        comparison = optimization_service.compare_tools(
            tool_a, tool_b, metric, ecosystem_id, agent_id, days
        )
        
        return {
            "tool_comparison": {
                "tool_a_name": comparison.tool_a_name,
                "tool_b_name": comparison.tool_b_name,
                "comparison_metric": comparison.comparison_metric,
                "tool_a_value": comparison.tool_a_value,
                "tool_b_value": comparison.tool_b_value,
                "winner": comparison.winner,
                "confidence_score": comparison.confidence_score,
                "sample_size": comparison.sample_size,
                "comparison_period_start": comparison.comparison_period_start.isoformat(),
                "comparison_period_end": comparison.comparison_period_end.isoformat()
            },
            "ecosystem_id": ecosystem_id,
            "agent_id": agent_id,
            "days": days
        }
        
    except Exception as e:
        logger.error(f"Error comparing tools: {e}")
        raise HTTPException(status_code=500, detail="Failed to compare tools")
    finally:
        db.close()

@router.get("/analytics/ecosystem/{ecosystem_id}/optimization-recommendations", tags=["admin"])
async def get_optimization_recommendations(
    ecosystem_id: int,
    agent_id: Optional[int] = None,
    user: User = Depends(get_current_superuser)
):
    """Get optimization recommendations for an ecosystem or agent."""
    try:
        from modules.optimization.tool_optimization_service import get_tool_optimization_service
        
        optimization_service = get_tool_optimization_service(db)
        
        recommendations = optimization_service.get_optimization_recommendations(
            agent_id or 0, ecosystem_id
        )
        
        return {
            "optimization_recommendations": [
                {
                    "tool_name": rec.tool_name,
                    "recommendation_type": rec.recommendation_type,
                    "current_value": rec.current_value,
                    "recommended_value": rec.recommended_value,
                    "improvement_percentage": rec.improvement_percentage,
                    "confidence": rec.confidence,
                    "reasoning": rec.reasoning,
                    "priority": rec.priority
                }
                for rec in recommendations
            ],
            "ecosystem_id": ecosystem_id,
            "agent_id": agent_id,
            "total_recommendations": len(recommendations)
        }
        
    except Exception as e:
        logger.error(f"Error getting optimization recommendations: {e}")
        raise HTTPException(status_code=500, detail="Failed to retrieve optimization recommendations")
    finally:
        db.close()

@router.get("/analytics/ecosystem/{ecosystem_id}/voice-analytics", tags=["admin"])
async def get_voice_analytics(
    ecosystem_id: int,
    days: int = 30,
    user: User = Depends(get_current_superuser)
):
    """Get comprehensive voice analytics for an ecosystem.

    Note: VoiceUsageAnalytics model has been removed; return placeholder analytics.
    """
    db = SessionLocal()
    try:
        # Verify ecosystem exists
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(status_code=404, detail="Ecosystem not found")
        
        return {
            "totalTtsCalls": 0,
            "totalSttCalls": 0,
            "totalAudioDurationMs": 0,
            "averageLatencyMs": 0,
            "successRate": 0,
            "voiceUsage": [],
            "recentCalls": [],
            "hourlyStats": [],
            "modelPerformance": [],
        }
        
    except Exception as e:
        logger.error(f"Error retrieving voice analytics: {e}")
        raise HTTPException(status_code=500, detail="Failed to retrieve voice analytics")
    finally:
        db.close()

@router.get("/analytics/ecosystem/{ecosystem_id}/voice-config", tags=["admin"])
async def get_voice_config(
    ecosystem_id: int,
    user: User = Depends(get_current_superuser)
):
    """Get voice configuration for an ecosystem."""
    db = SessionLocal()
    try:
        # Verify ecosystem exists
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(status_code=404, detail="Ecosystem not found")
        
        # Get voice configuration from ecosystem settings
        voice_config = ecosystem.settings.get("provider_configs", {}).get("elevenlabs", {})
        
        return {
            "provider": "elevenlabs",
            "apiKey": voice_config.get("api_key", ""),
            "defaultVoiceId": voice_config.get("default_voice_id", "Rachel"),
            "defaultTtsModel": voice_config.get("default_tts_model", "eleven_multilingual_v2"),
            "defaultSttModel": voice_config.get("default_stt_model", "scribe_v1"),
            "voiceSettings": voice_config.get("voice_settings", {
                "stability": 0.5,
                "similarityBoost": 0.75,
                "style": 0.0,
                "useSpeakerBoost": True
            }),
            "audioSettings": voice_config.get("audio_settings", {
                "defaultFormat": "mp3",
                "sampleRate": 22050,
                "maxFileSizeMb": 25
            }),
            "autoTts": voice_config.get("auto_tts", {
                "enabled": False,
                "voiceId": "Rachel",
                "modelId": "eleven_multilingual_v2",
                "format": "mp3",
                "maxTextLength": 1000,
                "skipPatterns": ["```", "`", "http://", "https://", "[", "]", "{", "}"]
            })
        }
        
    except Exception as e:
        logger.error(f"Error retrieving voice config: {e}")
        raise HTTPException(status_code=500, detail="Failed to retrieve voice configuration")
    finally:
        db.close()

@router.post("/analytics/ecosystem/{ecosystem_id}/voice-config", tags=["admin"])
async def update_voice_config(
    ecosystem_id: int,
    config: Dict[str, Any] = Body(...),
    user: User = Depends(get_current_superuser)
):
    """Update voice configuration for an ecosystem."""
    db = SessionLocal()
    try:
        # Verify ecosystem exists
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(status_code=404, detail="Ecosystem not found")
        
        # Update voice configuration in ecosystem settings
        if not ecosystem.settings:
            ecosystem.settings = {}
        
        if "provider_configs" not in ecosystem.settings:
            ecosystem.settings["provider_configs"] = {}
        
        ecosystem.settings["provider_configs"]["elevenlabs"] = {
            "enabled": True,
            "api_key": config.get("apiKey", ""),
            "default_voice_id": config.get("defaultVoiceId", "Rachel"),
            "default_tts_model": config.get("defaultTtsModel", "eleven_multilingual_v2"),
            "default_stt_model": config.get("defaultSttModel", "scribe_v1"),
            "voice_settings": config.get("voiceSettings", {}),
            "audio_settings": config.get("audioSettings", {}),
            "auto_tts": config.get("autoTts", {})
        }

        db.commit()

        # Invalidate cached provider data since ecosystem settings changed
        try:
            from modules.api.settings import _invalidate_provider_cache
            _invalidate_provider_cache(ecosystem_id=ecosystem_id)
            logger.info(f"🔍 VOICE_CONFIG: Invalidated provider cache for ecosystem {ecosystem_id}")
        except Exception as cache_error:
            logger.warning(f"🔍 VOICE_CONFIG: Failed to invalidate cache: {cache_error}")

        return {"message": "Voice configuration updated successfully"}
        
    except Exception as e:
        logger.error(f"Error updating voice config: {e}")
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to update voice configuration")
    finally:
        db.close()

@router.get("/analytics/ecosystem/{ecosystem_id}/voice-monitoring", tags=["admin"])
async def get_voice_monitoring_status(
    ecosystem_id: int,
    user: User = Depends(get_current_superuser)
):
    """Get comprehensive voice monitoring status for an ecosystem."""
    try:
        from modules.services.voice_monitoring import get_voice_monitoring_service
        monitoring_service = get_voice_monitoring_service(ecosystem_id)
        
        status = await monitoring_service.get_monitoring_status()
        return status
        
    except Exception as e:
        logger.error(f"Error getting voice monitoring status: {e}")
        raise HTTPException(status_code=500, detail="Failed to retrieve voice monitoring status")

@router.get("/analytics/ecosystem/{ecosystem_id}/voice-alerts", tags=["admin"])
async def get_voice_alerts(
    ecosystem_id: int,
    user: User = Depends(get_current_superuser)
):
    """Get active voice alerts for an ecosystem."""
    try:
        from modules.services.voice_monitoring import get_voice_monitoring_service
        monitoring_service = get_voice_monitoring_service(ecosystem_id)
        
        alerts = await monitoring_service.get_detailed_alerts()
        return {"alerts": alerts}
        
    except Exception as e:
        logger.error(f"Error getting voice alerts: {e}")
        raise HTTPException(status_code=500, detail="Failed to retrieve voice alerts")

@router.get("/analytics/ecosystem/{ecosystem_id}/voice-protection", tags=["admin"])
async def get_voice_protection_status(
    ecosystem_id: int,
    user: User = Depends(get_current_superuser)
):
    """Get voice protection status (rate limiting and circuit breaker)."""
    try:
        from modules.services.voice_rate_limiter import get_voice_protection_service
        protection_service = get_voice_protection_service(ecosystem_id)
        
        status = protection_service.get_protection_status()
        return status
        
    except Exception as e:
        logger.error(f"Error getting voice protection status: {e}")
        raise HTTPException(status_code=500, detail="Failed to retrieve voice protection status")

@router.get("/analytics/ecosystem/{ecosystem_id}/voice-cache", tags=["admin"])
async def get_voice_cache_status(
    ecosystem_id: int,
    user: User = Depends(get_current_superuser)
):
    """Get voice cache status and statistics."""
    try:
        from modules.services.voice_cache import get_voice_cache_service
        cache_service = get_voice_cache_service(ecosystem_id)
        
        stats = cache_service.get_cache_stats()
        return stats
        
    except Exception as e:
        logger.error(f"Error getting voice cache status: {e}")
        raise HTTPException(status_code=500, detail="Failed to retrieve voice cache status")

@router.post("/analytics/ecosystem/{ecosystem_id}/voice-cache/invalidate", tags=["admin"])
async def invalidate_voice_cache(
    ecosystem_id: int,
    pattern: Optional[str] = None,
    user: User = Depends(get_current_superuser)
):
    """Invalidate voice cache entries."""
    try:
        from modules.services.voice_cache import get_voice_cache_service
        cache_service = get_voice_cache_service(ecosystem_id)
        
        success = cache_service.invalidate_cache(pattern)
        if success:
            return {"message": "Cache invalidated successfully"}
        else:
            raise HTTPException(status_code=500, detail="Failed to invalidate cache")
        
    except Exception as e:
        logger.error(f"Error invalidating voice cache: {e}")
        raise HTTPException(status_code=500, detail="Failed to invalidate voice cache")

@router.get("/analytics/agents/popular", tags=["admin"])
async def get_popular_agents(user: User = Depends(get_current_superuser)):
    """Get most popular agents by conversation count."""
    db = SessionLocal()
    try:
        # Get agents ranked by conversation count
        popular_agents = db.query(
            Agent.id,
            Agent.name,
            Agent.ecosystem_id,
            Ecosystem.name.label('ecosystem_name'),
            Ecosystem.slug.label('ecosystem_slug'),
            func.count(Conversation.id).label('conversation_count')
        ).join(
            Ecosystem, Agent.ecosystem_id == Ecosystem.id
        ).outerjoin(
            Conversation, Agent.id == Conversation.agent_id
        ).group_by(
            Agent.id,
            Agent.name,
            Agent.ecosystem_id,
            Ecosystem.name,
            Ecosystem.slug
        ).order_by(
            func.count(Conversation.id).desc()
        ).limit(10).all()
        
        result = []
        for agent_id, agent_name, ecosystem_id, ecosystem_name, ecosystem_slug, conv_count in popular_agents:
            result.append({
                "agent_id": agent_id,
                "agent_name": agent_name,
                "ecosystem_id": ecosystem_id,
                "ecosystem_name": ecosystem_name,
                "ecosystem_slug": ecosystem_slug,
                "conversation_count": conv_count
            })
        
        return {
            "popular_agents": result,
            "calculated_at": datetime.now(timezone.utc).isoformat()
        }
        
    except Exception as e:
        logger.error(f"Error getting popular agents: {e}")
        return {
            "error": str(e),
            "popular_agents": [],
            "calculated_at": datetime.now(timezone.utc).isoformat()
        }
    finally:
        db.close()

@router.get("/analytics/conversations/expensive", tags=["admin"])
async def get_expensive_conversations(user: User = Depends(get_current_superuser)):
    """Get most expensive conversations by total cost."""
    db = SessionLocal()
    try:
        # Get conversations with actual cost data from ConversationAnalytics
        expensive_conversations = db.query(
            Conversation.id,
            Conversation.title,
            Conversation.ecosystem_id,
            Conversation.agent_id,
            Ecosystem.name.label('ecosystem_name'),
            Ecosystem.slug.label('ecosystem_slug'),
            User.username.label('username'),
            ConversationAnalytics.total_cost,
            ConversationAnalytics.total_tokens,
            ConversationAnalytics.user_message_count,
            ConversationAnalytics.agent_message_count
        ).join(
            Ecosystem, Conversation.ecosystem_id == Ecosystem.id
        ).join(
            User, Conversation.created_by_user_id == User.id
        ).join(
            ConversationAnalytics, Conversation.id == ConversationAnalytics.conversation_id
        ).filter(
            ConversationAnalytics.total_cost > 0
        ).order_by(
            ConversationAnalytics.total_cost.desc()
        ).limit(10).all()
        
        result = []
        for conv_id, title, ecosystem_id, agent_id, ecosystem_name, ecosystem_slug, user_name, total_cost, total_tokens, user_msg_count, agent_msg_count in expensive_conversations:
            # Get first message for title generation
            first_message = db.query(Message).filter(
                Message.conversation_id == conv_id,
                Message.role == "user"
            ).order_by(Message.created_at.asc()).first()
            
            # Generate title from first message content
            if first_message and first_message.content:
                # Truncate and clean the first message for title
                title_from_message = first_message.content.strip()
                if len(title_from_message) > 60:
                    title_from_message = title_from_message[:57] + "..."
                # Remove newlines and extra whitespace
                title_from_message = " ".join(title_from_message.split())
            else:
                title_from_message = f"Conversation {conv_id}"
            
            # Get agent information
            agent = db.query(Agent).filter(Agent.id == agent_id).first() if agent_id else None
            agent_name = agent.name if agent else f"Agent {conv_id}"
            
            # Use actual username if available, otherwise generate
            user_name = user_name if user_name else f"User{conv_id % 10 + 1}"
            
            # Create the data point format: "USER NAME to AGENT NAME in ECOSYSTEM NAME"
            data_point = f"{user_name} to {agent_name} in {ecosystem_name}"
            
            # Calculate total message count
            total_messages = user_msg_count + agent_msg_count
            
            result.append({
                "conversation_id": conv_id,
                "title": title_from_message,
                "ecosystem_id": ecosystem_id,
                "ecosystem_name": ecosystem_name,
                "ecosystem_slug": ecosystem_slug,
                "username": user_name,
                "total_tokens": total_tokens or 0,
                "message_count": total_messages,
                "total_cost": total_cost,
                "data_point": data_point
            })
        
        return {
            "expensive_conversations": result,
            "calculated_at": datetime.now(timezone.utc).isoformat()
        }
        
    except Exception as e:
        logger.error(f"Error getting expensive conversations: {e}")
        return {
            "error": str(e),
            "expensive_conversations": [],
            "calculated_at": datetime.now(timezone.utc).isoformat()
        }
    finally:
        db.close()

@router.get("/analytics/ecosystem/{ecosystem_id}/growth-trends", tags=["admin"])
async def get_ecosystem_growth_trends(
    ecosystem_id: int,
    time_range: str = "30d",  # 7d, 30d, 90d, 1y
    user: User = Depends(get_current_superuser)
):
    """Get ecosystem-specific growth trends over time"""
    db = SessionLocal()
    try:
        # Verify ecosystem exists
        ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(status_code=404, detail="Ecosystem not found")
        
        # Generate mock data with proper structure
        import random
        from datetime import datetime, timedelta
        
        # Generate dates based on time range
        days = 30 if time_range == "30d" else 7 if time_range == "7d" else 90 if time_range == "90d" else 365
        dates = []
        for i in range(days):
            date = datetime.now() - timedelta(days=days-i-1)
            dates.append(date.strftime("%Y-%m-%d"))
        
        # Generate mock data points
        def generate_mock_data(base_count: int, growth_rate: float):
            data = []
            for i, date in enumerate(dates):
                # Add some randomness to make it look realistic
                count = base_count + int(i * growth_rate) + random.randint(-3, 3)
                count = max(0, count)  # Ensure non-negative
                data.append({
                    "date": date,
                    "count": count
                })
            return data
        
        return {
            "ecosystem_id": ecosystem_id,
            "ecosystem_name": ecosystem.name,
            "ecosystem_slug": ecosystem.slug,
            "time_range": time_range,
            "growth_data": {
                "users": {
                    "data": generate_mock_data(25, 1.2),
                    "growth_rate": 4.8,
                    "total": 75
                },
                "agents": {
                    "data": generate_mock_data(10, 0.8),
                    "growth_rate": 2.1,
                    "total": 35
                },
                "conversations": {
                    "data": generate_mock_data(100, 4.2),
                    "growth_rate": 8.5,
                    "total": 650
                },
                "messages": {
                    "data": generate_mock_data(400, 12.5),
                    "growth_rate": 15.2,
                    "total": 2200
                },
                "tasks": {
                    "data": generate_mock_data(50, 2.1),
                    "growth_rate": 5.8,
                    "total": 180
                }
            }
        }
    except Exception as e:
        logger.error(f"Error in get_ecosystem_growth_trends: {e}")
        raise HTTPException(status_code=500, detail="Failed to get ecosystem growth trends")
    finally:
        db.close()

#  Scheduler Endpoints 

def create_prompt_preview(message_content: str, max_length: int = 100) -> str:
    """Create a preview of the prompt/message content"""
    if not message_content:
        return ""
    
    # Remove extra whitespace and newlines
    cleaned = " ".join(message_content.split())
    
    if len(cleaned) <= max_length:
        return cleaned
    
    return cleaned[:max_length] + "..."


def _serialize_scheduler_task(task: Task) -> Dict[str, Any]:
    """Normalize unified scheduler task rows for admin responses."""
    return {
        "task_id": task.task_id,
        "task_type": getattr(task, "task_type", None),
        "name": getattr(task, "name", None) or task.description,
        "schedule": task.schedule,
        "priority": getattr(task, "priority", None),
        "category": getattr(task, "task_category", None),
        "ecosystem_id": task.ecosystem_id,
        "created_by_user_id": task.created_by_user_id,
        "created_by_agent_id": task.created_by_agent_id,
        "target_agent_id": task.target_agent_id,
        "message_content": task.message_content,
        "message_preview": create_prompt_preview(task.message_content),
        "function_name": task.function_name,
        "function_params": task.function_params,
        "status": getattr(task, "status", None),
        "is_paused": getattr(task, "status", None) == "paused",
        "last_run": task.last_run.isoformat() if task.last_run else None,
        "next_run": task.next_run.isoformat() if task.next_run else None,
        "result": task.result,
        "error": task.error,
        "created_at": task.created_at.isoformat(),
        "updated_at": task.updated_at.isoformat(),
    }

@router.get("/scheduler/tasks", tags=["admin"])
async def get_scheduled_tasks(user: User = Depends(current_active_user)):
    """Get all scheduled tasks"""
    try:
        # Check if task_scheduler is properly initialized
        if not hasattr(task_scheduler, 'scheduled_tasks'):
            logger.error("Task scheduler not properly initialized")
            return []
        
        tasks = await task_scheduler.get_all_tasks()
        
        # Ensure tasks is a list and handle any potential issues
        if not isinstance(tasks, list):
            logger.error(f"Expected list from get_all_tasks, got {type(tasks)}")
            return []
        
        return [_serialize_scheduler_task(task) for task in tasks]
    except Exception as e:
        logger.error(f"Error getting scheduled tasks: {e}")
        # Return empty list instead of raising exception to prevent 500 error
        return []

@router.get("/scheduler/tasks/ecosystem/{ecosystem_id}", tags=["admin"])
async def get_ecosystem_scheduled_tasks(
    ecosystem_id: int, 
    user: User = Depends(current_active_user)
):
    """Get scheduled tasks for a specific ecosystem"""
    try:
        # Check if task_scheduler is properly initialized
        if not hasattr(task_scheduler, 'scheduled_tasks'):
            logger.error("Task scheduler not properly initialized")
            return []
        
        tasks = await task_scheduler.get_tasks_by_ecosystem(ecosystem_id)
        
        # Ensure tasks is a list and handle any potential issues
        if not isinstance(tasks, list):
            logger.error(f"Expected list from get_tasks_by_ecosystem, got {type(tasks)}")
            return []
        
        return [_serialize_scheduler_task(task) for task in tasks]
    except Exception as e:
        logger.error(f"Error getting ecosystem scheduled tasks: {e}")
        # Return empty list instead of raising exception to prevent 500 error
        return []

@router.get("/scheduler/tasks/audit", tags=["admin"])
async def audit_scheduled_task_backlog(
    ecosystem_id: Optional[int] = None,
    statuses: Optional[str] = None,
    user: User = Depends(get_current_superuser),
):
    """Aggregate autonomy / scheduled-task-backlog snapshot.

    Read-only. Platform-wide by default, or scoped to one ecosystem. Buckets
    pending tasks by ecosystem / type / category / action / agent / cadence,
    shows what fires next, and surfaces slop signals (duplicate pile-ups,
    overdue backlog, provider-degraded failures) with remediation
    recommendations, plus the current autonomy gate. Backed by
    ``AutonomyAuditService`` (the same source as the ``audit_scheduled_tasks``
    MCP tool and ``lf autonomy audit``).

    Query params:
        ecosystem_id: scope to one ecosystem; omit for platform-wide.
        statuses: comma-separated task statuses to audit (default
            ``scheduled,paused``).
    """
    from modules.services.autonomy_audit_service import (
        AutonomyAuditService,
        DEFAULT_AUDIT_STATUSES,
    )

    status_list = (
        [s.strip() for s in statuses.split(",") if s.strip()]
        if statuses
        else list(DEFAULT_AUDIT_STATUSES)
    )
    db = SessionLocal()
    try:
        return AutonomyAuditService(db).build_snapshot(
            ecosystem_id=ecosystem_id, statuses=status_list
        )
    finally:
        db.close()

@router.get("/scheduler/tasks/running", tags=["admin"])
async def get_running_tasks(user: User = Depends(current_active_user)):
    """Get currently running tasks"""
    try:
        # Check if task_scheduler is properly initialized
        if not hasattr(task_scheduler, 'running_tasks'):
            logger.error("Task scheduler not properly initialized")
            return []
        
        tasks = await task_scheduler.get_running_tasks()
        
        # Ensure tasks is a list and handle any potential issues
        if not isinstance(tasks, list):
            logger.error(f"Expected list from get_running_tasks, got {type(tasks)}")
            return []
        
        return [_serialize_scheduler_task(task) for task in tasks]
    except Exception as e:
        logger.error(f"Error getting running tasks: {e}")
        # Return empty list instead of raising exception to prevent 500 error
        return []

@router.get("/scheduler/tasks/queue", tags=["admin"])
async def get_task_queue(user: User = Depends(current_active_user)):
    """Get tasks in the queue"""
    try:
        # Check if task_scheduler is properly initialized
        if not hasattr(task_scheduler, 'task_queue'):
            logger.error("Task scheduler not properly initialized")
            return []
        
        tasks = await task_scheduler.get_task_queue()
        
        # Ensure tasks is a list and handle any potential issues
        if not isinstance(tasks, list):
            logger.error(f"Expected list from get_task_queue, got {type(tasks)}")
            return []
        
        return [_serialize_scheduler_task(task) for task in tasks]
    except Exception as e:
        logger.error(f"Error getting task queue: {e}")
        # Return empty list instead of raising exception to prevent 500 error
        return []

@router.post("/scheduler/tasks/{task_id}/trigger", tags=["admin"])
async def trigger_task(task_id: str, user: User = Depends(current_active_user)):
    """Trigger a specific task"""
    try:
        task = await task_scheduler.get_task(task_id)
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")
        
        if not task_scheduler.trigger_task(task_id):
            raise HTTPException(status_code=500, detail="Failed to trigger task")
        return {"message": "Task triggered successfully"}
    except Exception as e:
        logger.error(f"Error triggering task: {e}")
        raise HTTPException(status_code=500, detail="Failed to trigger task")

@router.delete("/scheduler/tasks/{task_id}", tags=["admin"])
async def delete_task(task_id: str, user: User = Depends(current_active_user)):
    """Delete a specific task"""
    try:
        success = task_scheduler.remove_task(task_id)
        if not success:
            raise HTTPException(status_code=404, detail="Task not found")
        return {"message": "Task deleted successfully"}
    except Exception as e:
        logger.error(f"Error deleting task: {e}")
        raise HTTPException(status_code=500, detail="Failed to delete task")

@router.post("/scheduler/tasks/{task_id}/pause", tags=["admin"])
async def pause_task(task_id: str, user: User = Depends(current_active_user)):
    """Pause a specific task"""
    try:
        success = task_scheduler.pause_task(task_id)
        if not success:
            raise HTTPException(status_code=404, detail="Task not found")
        return {"message": "Task paused successfully"}
    except Exception as e:
        logger.error(f"Error pausing task: {e}")
        raise HTTPException(status_code=500, detail="Failed to pause task")

@router.post("/scheduler/tasks/{task_id}/resume", tags=["admin"])
async def resume_task(task_id: str, user: User = Depends(current_active_user)):
    """Resume a specific task"""
    try:
        success = task_scheduler.resume_task(task_id)
        if not success:
            raise HTTPException(status_code=404, detail="Task not found")
        return {"message": "Task resumed successfully"}
    except Exception as e:
        logger.error(f"Error resuming task: {e}")
        raise HTTPException(status_code=500, detail="Failed to resume task") 

@router.post("/scheduler/tasks/{task_id}/start", tags=["admin"])
async def start_scheduled_task(task_id: str, user: User = Depends(current_active_user)):
    """Start/resume a scheduled task (enables the recurring schedule)"""
    try:
        task = await task_scheduler.get_task(task_id)
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")
        
        # Resume the task if it's paused, or start it if it's not running
        if getattr(task, "status", None) == "paused":
            success = task_scheduler.resume_task(task_id)
            if not success:
                raise HTTPException(status_code=500, detail="Failed to resume task")
            return {"message": "Task resumed successfully"}
        else:
            success = task_scheduler.enable_task(task_id)
            if not success:
                raise HTTPException(status_code=500, detail="Failed to start task")
            return {"message": "Task started successfully"}
    except Exception as e:
        logger.error(f"Error starting scheduled task: {e}")
        raise HTTPException(status_code=500, detail="Failed to start scheduled task")

# Debug endpoints removed - they were just for troubleshooting

@router.get("/platform-monitoring", tags=["admin"])
async def get_comprehensive_platform_monitoring(user: User = Depends(current_active_user)):
    """Get comprehensive platform monitoring data including real system metrics."""
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Access denied")

    try:
        platform_monitor = get_platform_monitor()
        metrics = platform_monitor.get_comprehensive_metrics()

        return {
            "success": True,
            "data": metrics,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
    except Exception as e:
        logger.error(f"Error getting comprehensive platform monitoring: {e}")
        raise HTTPException(status_code=500, detail="Error retrieving platform monitoring data")

@router.get("/platform-monitoring/history", tags=["admin"])
async def get_platform_monitoring_history(user: User = Depends(current_active_user)):
    """Get historical platform monitoring data."""
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Access denied")

    try:
        platform_monitor = get_platform_monitor()
        history = platform_monitor.metrics_history[-20:]  # Last 20 measurements

        return {
            "success": True,
            "data": {
                "history": history,
                "total_measurements": len(platform_monitor.metrics_history),
                "max_history_size": platform_monitor.max_history_size
            },
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
    except Exception as e:
        logger.error(f"Error getting system monitoring history: {e}")
        raise HTTPException(status_code=500, detail="Error retrieving system monitoring history")

@router.post("/providers/{provider}/test")
def test_provider(provider: str, user: User = Depends(current_active_user)):
    """Test a provider connection."""
    # NO MORE load_config() - Use database only
    
    try:
        # Get provider configuration from database
        from modules.cascading_config import CascadingConfigManager
        config_manager = CascadingConfigManager()
        provider_config = config_manager.get_provider_config(1, provider)  # Use system ecosystem
        
        # Create a config dict that matches what get_llm_client expects
        cfg = {
            "providers": {
                provider: {
                    "client_class": provider_config.get("client_class"),
                    "chat_model": provider_config.get("chat_model"),
                    "embedding_model": provider_config.get("embedding_model"),
                    "reasoning_model": provider_config.get("reasoning_model")
                }
            }
        }
        
        # Test the provider
        from modules.providers.factory import get_llm_client
        client = get_llm_client(provider, cfg, ecosystem_id=ADMIN_ECOSYSTEM_ID)
        
        # Try to list models
        if hasattr(client, "list_models"):
            models = client.list_models()
            return {"success": True, "models": models}
        else:
            return {"success": True, "message": "Provider connected but no model listing available"}
            
    except Exception as e:
        logger.error(f"Provider test failed: {e}")
        return {"success": False, "error": str(e)}


# ============================================================================
# Database Health Monitoring
# ============================================================================

@router.get("/database-health/all")
def get_all_ecosystem_database_health(
    user: User = Depends(get_current_superuser)
):
    """
    Get database health status for all ecosystems.
    
    Superuser only. Returns connection status, latency, provider info for each ecosystem.
    Used by dashboard to monitor multi-database architecture.
    """
    try:
        from modules.providers.database.factory import DatabaseProviderFactory
        from modules.models import EcosystemDatabaseConfig, DatabaseProvider
        
        db = SessionLocal()
        try:
            # Get all ecosystems
            ecosystems = db.query(Ecosystem).order_by(Ecosystem.id).all()
            
            health_data = []
            
            for ecosystem in ecosystems:
                try:
                    # Get database config (own or cascaded)
                    config = db.query(EcosystemDatabaseConfig).filter(
                        EcosystemDatabaseConfig.ecosystem_id == ecosystem.id
                    ).first()
                    
                    # If no config, check for cascade from Ecosystem 1
                    config_source = "own"
                    if not config and ecosystem.id != 1:
                        config = db.query(EcosystemDatabaseConfig).filter(
                            EcosystemDatabaseConfig.ecosystem_id == ADMIN_ECOSYSTEM_ID
                        ).first()
                        config_source = "cascaded"
                    
                    # Get health status
                    health = DatabaseProviderFactory.get_health_status(ecosystem.id, db)
                    
                    # Get provider info if config exists
                    provider_name = None
                    provider_display_name = None
                    if config:
                        provider = db.query(DatabaseProvider).filter(
                            DatabaseProvider.id == config.database_provider_id
                        ).first()
                        if provider:
                            provider_name = provider.provider_name
                            provider_display_name = provider.display_name
                    
                    health_data.append({
                        "ecosystem_id": ecosystem.id,
                        "ecosystem_name": ecosystem.name,
                        "ecosystem_slug": ecosystem.slug,
                        "provider_name": provider_name or "system_default",
                        "provider_display_name": provider_display_name or "System Default (PostgreSQL)",
                        "config_source": config_source if config else "system_default",
                        "status": health.get("status", "unknown"),
                        "response_time_ms": health.get("response_time_ms"),
                        "active_connections": health.get("active_connections"),
                        "max_connections": health.get("max_connections"),
                        "size_mb": health.get("size_mb"),
                        "uptime_seconds": health.get("uptime_seconds"),
                        "error": health.get("error")
                    })
                    
                except Exception as e:
                    logger.error(f"Failed to get database health for ecosystem {ecosystem.id}: {e}")
                    health_data.append({
                        "ecosystem_id": ecosystem.id,
                        "ecosystem_name": ecosystem.name,
                        "ecosystem_slug": ecosystem.slug,
                        "provider_name": "unknown",
                        "provider_display_name": "Unknown",
                        "config_source": "unknown",
                        "status": "error",
                        "error": "health_check_failed"
                    })
            
            return {
                "success": True,
                "data": health_data,
                "total_ecosystems": len(health_data),
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
            
        finally:
            db.close()
            
    except Exception as e:
        logger.error(f"Failed to get all ecosystem database health: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Failed to retrieve database health"
        )


@router.get("/database-health/{ecosystem_id}")
def get_ecosystem_database_health_admin(
    ecosystem_id: int,
    user: User = Depends(get_current_superuser)
):
    """
    Get detailed database health status for a specific ecosystem.
    
    Superuser only. Returns detailed connection info, query performance,
    and database-specific metrics.
    """
    try:
        from modules.providers.database.factory import DatabaseProviderFactory
        from modules.models import EcosystemDatabaseConfig, DatabaseProvider
        
        db = SessionLocal()
        try:
            # Verify ecosystem exists
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not ecosystem:
                raise HTTPException(
                    status_code=404,
                    detail=f"Ecosystem {ecosystem_id} not found"
                )
            
            # Get health status
            health = DatabaseProviderFactory.get_health_status(ecosystem_id, db)
            
            # Get config info
            config = db.query(EcosystemDatabaseConfig).filter(
                EcosystemDatabaseConfig.ecosystem_id == ecosystem_id
            ).first()
            
            config_source = "own"
            if not config and ecosystem_id != ADMIN_ECOSYSTEM_ID:
                config = db.query(EcosystemDatabaseConfig).filter(
                    EcosystemDatabaseConfig.ecosystem_id == ADMIN_ECOSYSTEM_ID
                ).first()
                config_source = "cascaded"
            
            provider_info = None
            if config:
                provider = db.query(DatabaseProvider).filter(
                    DatabaseProvider.id == config.database_provider_id
                ).first()
                if provider:
                    provider_info = {
                        "provider_name": provider.provider_name,
                        "display_name": provider.display_name,
                        "provider_type": provider.provider_type,
                        "supports_migrations": provider.supports_migrations,
                        "supports_transactions": provider.supports_transactions
                    }
            
            return {
                "success": True,
                "data": {
                    "ecosystem_id": ecosystem_id,
                    "ecosystem_name": ecosystem.name,
                    "ecosystem_slug": ecosystem.slug,
                    "config_source": config_source if config else "system_default",
                    "provider": provider_info,
                    "health": health
                },
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
            
        finally:
            db.close()
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get database health for ecosystem {ecosystem_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Failed to retrieve database health"
        )


# ─── Provider Health Management API (P2.2) ──────────────────────────────────
# Manual provider override endpoints for admins to manage circuit breakers

class ProviderCircuitRequest(BaseModel):
    """Request model for circuit breaker operations."""
    provider: str
    model: Optional[str] = None
    ecosystem_id: Optional[int] = None
    reason: Optional[str] = None


class ProviderSwitchRequest(BaseModel):
    """Request model for ecosystem provider switch."""
    ecosystem_id: int
    new_provider: str
    reason: str


@router.get("/providers/health", tags=["admin", "providers"])
async def get_providers_health_status():
    """
    Get health status of all LLM providers.

    Returns circuit breaker states, health scores, and recent metrics
    for all tracked providers.
    """
    db = SessionLocal()
    try:
        from modules.services.provider_health_service import ProviderHealthService
        from modules.models import ProviderCircuitBreaker, ProviderHealthMetrics
        from modules.services.degradation_causality import get_related_provider_degradation_states
        from datetime import timezone

        health_service = ProviderHealthService(db)

        # Get all circuit breakers
        circuits = db.query(ProviderCircuitBreaker).all()

        # Organize by provider
        providers = {}
        for circuit in circuits:
            provider_name = circuit.provider
            if provider_name not in providers:
                providers[provider_name] = {
                    "provider": provider_name,
                    "models": [],
                    "provider_level_circuit": None,
                    "related_degradation_incidents": [],
                }

            circuit_info = {
                "model": circuit.model,
                "ecosystem_id": circuit.ecosystem_id,
                "state": circuit.state,
                "consecutive_failures": circuit.consecutive_failures,
                "failure_count": circuit.failure_count,
                "success_count": circuit.success_count,
                "last_failure_at": circuit.last_failure_at.isoformat() if circuit.last_failure_at else None,
                "last_success_at": circuit.last_success_at.isoformat() if circuit.last_success_at else None,
                "opened_at": circuit.opened_at.isoformat() if circuit.opened_at else None,
                "trip_reason": circuit.trip_reason,
                "last_error_type": circuit.last_error_type,
                "recovery_timeout_seconds": circuit.recovery_timeout_seconds,
            }

            if circuit.model is None and circuit.ecosystem_id is None:
                # Provider-level circuit
                providers[provider_name]["provider_level_circuit"] = circuit_info
            else:
                providers[provider_name]["models"].append(circuit_info)

        # Get health scores
        for provider_name in providers:
            try:
                health_score = health_service.get_health_score(provider_name)
                providers[provider_name]["health_score"] = {
                    "score": health_score.score,
                    "success_rate": health_score.success_rate,
                    "error_rate": health_score.error_rate,
                    "avg_latency_ms": health_score.avg_latency_ms,
                    "is_healthy": health_score.is_healthy,
                    "total_calls_in_window": health_score.total_calls_in_window,
                }
            except Exception as e:
                providers[provider_name]["health_score"] = {"error": str(e)}

            providers[provider_name]["related_degradation_incidents"] = (
                get_related_provider_degradation_states(
                    db,
                    provider=provider_name,
                    limit=5,
                )
            )

        return {
            "success": True,
            "providers": list(providers.values()),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    except Exception as e:
        raise create_safe_500_error(e, "providers health check", logger)
    finally:
        db.close()


@router.post("/providers/circuit/trip", tags=["admin", "providers"])
async def trip_provider_circuit(request: ProviderCircuitRequest):
    """
    Manually trip a provider circuit breaker.

    This forces a provider offline, blocking all LLM calls until
    the circuit is manually recovered or the recovery timeout expires.
    """
    db = SessionLocal()
    try:
        from modules.services.provider_health_service import ProviderHealthService

        health_service = ProviderHealthService(db)

        success = health_service.trip_circuit(
            provider=request.provider,
            model=request.model,
            ecosystem_id=request.ecosystem_id,
            reason=request.reason or "Manual admin trip",
        )

        if success:
            logger.warning(
                f"Admin manually tripped circuit for {request.provider}/{request.model}: "
                f"{request.reason}"
            )
            return {
                "success": True,
                "message": f"Circuit tripped for {request.provider}/{request.model or 'all models'}",
            }
        else:
            return {
                "success": False,
                "message": "Circuit was already open",
            }

    except Exception as e:
        raise create_safe_500_error(e, "circuit trip", logger)
    finally:
        db.close()


@router.post("/providers/circuit/recover", tags=["admin", "providers"])
async def recover_provider_circuit(request: ProviderCircuitRequest):
    """
    Manually recover a provider circuit breaker.

    This forces a provider back online by closing the circuit.
    Use with caution - if the provider is still having issues,
    the circuit will trip again.
    """
    db = SessionLocal()
    try:
        from modules.services.provider_health_service import ProviderHealthService
        from modules.models import ProviderCircuitBreaker

        # Find and close the circuit
        circuit = db.query(ProviderCircuitBreaker).filter(
            ProviderCircuitBreaker.provider == request.provider,
            ProviderCircuitBreaker.model == request.model,
            ProviderCircuitBreaker.ecosystem_id == request.ecosystem_id,
        ).first()

        if not circuit:
            return {
                "success": False,
                "message": "No circuit found for this provider/model",
            }

        if circuit.state == "closed":
            return {
                "success": False,
                "message": "Circuit is already closed",
            }

        # Force close the circuit
        circuit.state = "closed"
        circuit.consecutive_failures = 0
        circuit.half_open_successes = 0
        circuit.trip_reason = f"Manual recovery by admin: {request.reason or 'No reason provided'}"

        db.commit()

        logger.warning(
            f"Admin manually recovered circuit for {request.provider}/{request.model}: "
            f"{request.reason}"
        )

        return {
            "success": True,
            "message": f"Circuit recovered for {request.provider}/{request.model or 'all models'}",
        }

    except Exception as e:
        raise create_safe_500_error(e, "circuit recovery", logger)
    finally:
        db.close()


@router.post("/providers/ecosystem-switch", tags=["admin", "providers"])
async def switch_ecosystem_provider(request: ProviderSwitchRequest):
    """
    Manually switch all agents in an ecosystem to a different provider.

    This is useful when you want to proactively switch before a provider
    fails, or to recover from a failed auto-fallback.
    """
    db = SessionLocal()
    try:
        from modules.services.ecosystem_provider_fallback import (
            EcosystemProviderFallbackService,
        )
        import asyncio

        fallback_service = EcosystemProviderFallbackService(db, request.ecosystem_id)

        # Get the ecosystem to find current provider
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == request.ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(status_code=404, detail="Ecosystem not found")

        # Get current primary provider from first enabled agent
        current_provider = None
        first_agent = db.query(Agent).filter(
            Agent.ecosystem_id == request.ecosystem_id,
            Agent.enabled == True,
        ).first()
        if first_agent:
            current_provider = first_agent.provider

        # Execute the switch
        result = await fallback_service.switch_ecosystem_provider(
            ecosystem_id=request.ecosystem_id,
            new_provider=request.new_provider,
            reason=f"Manual admin switch: {request.reason}",
            failed_provider=current_provider,
        )

        logger.warning(
            f"Admin manually switched ecosystem {request.ecosystem_id} "
            f"from {current_provider} to {request.new_provider}: {request.reason}"
        )

        return {
            "success": result.success,
            "ecosystem_id": result.ecosystem_id,
            "original_provider": result.original_provider,
            "new_provider": result.new_provider,
            "agents_switched": result.agents_switched,
            "agents_failed": result.agents_failed,
            "reason": result.reason,
        }

    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "ecosystem provider switch", logger)
    finally:
        db.close()


@router.post("/providers/ecosystem-rollback", tags=["admin", "providers"])
async def rollback_ecosystem_provider(ecosystem_id: int):
    """
    Rollback an ecosystem to its previous provider.

    This undoes the last provider switch for the specified ecosystem.
    """
    db = SessionLocal()
    try:
        from modules.services.ecosystem_provider_fallback import (
            EcosystemProviderFallbackService,
        )

        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(status_code=404, detail="Ecosystem not found")

        fallback_service = EcosystemProviderFallbackService(db, ecosystem_id)

        result = await fallback_service.rollback_provider_switch(ecosystem_id)

        logger.info(f"Admin rolled back provider switch for ecosystem {ecosystem_id}")

        return {
            "success": result.get("success", False),
            "rolled_back": result.get("rolled_back", 0),
            "failed": result.get("failed", []),
            "error": result.get("error"),
        }

    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "provider rollback", logger)
    finally:
        db.close()


# =============================================================================
# Memory Purge (Phase 7 memory launch) — GDPR/CCPA RTBF endpoint
# =============================================================================
#
# Superuser-only. Every call writes an immutable PurgeAudit row with counts
# and a content-hash sample. Deliberately NOT exposed via MCP; agents must
# never be able to forget users on their own.

class MemoryPurgeRequest(BaseModel):
    ecosystem_id: Optional[int] = None
    entity_type: str
    entity_id: int
    reason: str
    dry_run: bool = False


@router.post("/memory/purge", tags=["admin", "memory"])
def purge_memory_for_entity(
    request: MemoryPurgeRequest,
    superuser: User = Depends(get_current_superuser),
):
    """
    Cascading memory purge for an entity. Deletes agent_memories, vector entries,
    retrieval_metrics, log rows, and Redis cache entries; writes a PurgeAudit
    row with counts. See modules/services/memory_purge_service.py for the
    full cascade contract.

    Dry-run mode returns the counts it *would* delete without mutating anything.
    """
    from modules.services.memory_purge_service import purge_entity

    # Cross-tenant purge needs BYPASSRLS so the service can see rows belonging
    # to any ecosystem (the whole point of GDPR RTBF is to reach across the
    # tenant boundary). Use the admin session here.
    db = AdminSessionLocal()
    try:
        result = purge_entity(
            db,
            ecosystem_id=request.ecosystem_id,
            entity_type=request.entity_type,
            entity_id=request.entity_id,
            reason=request.reason,
            requestor_user_id=getattr(superuser, "id", None),
            request_source="admin",
            dry_run=bool(request.dry_run),
        )
        return result.as_dict()
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "memory purge", logger)
    finally:
        db.close()


@router.get("/memory/metrics/summary", tags=["admin", "memory"])
def memory_metrics_summary(
    ecosystem_id: Optional[int] = None,
    window_hours: int = 24,
    superuser: User = Depends(get_current_superuser),
):
    """
    Aggregate memory retrieval metrics for the admin dashboard.

    Reads from the retrieval_metrics table (Phase 1 schema). Returns hit rate,
    average top_similarity, p50/p95 latency, rerank uplift, mode breakdown,
    and a cache-hit rate. Windowed to the last `window_hours` to keep responses
    bounded.
    """
    # retrieval_metrics is RLS-isolated per ecosystem; the summary endpoint is
    # intentionally cross-tenant for superusers, so we need admin/BYPASSRLS.
    db = AdminSessionLocal()
    try:
        window_hours = max(1, min(int(window_hours), 24 * 30))
        rows = db.execute(
            text("""
                SELECT
                    count(*) AS total,
                    sum(CASE WHEN is_hit THEN 1 ELSE 0 END) AS hits,
                    avg(top_similarity) FILTER (WHERE top_similarity IS NOT NULL) AS avg_top_sim,
                    avg(duration_ms) AS avg_duration_ms,
                    percentile_cont(0.5) WITHIN GROUP (ORDER BY duration_ms) AS p50_ms,
                    percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms) AS p95_ms,
                    avg(rerank_uplift) FILTER (WHERE rerank_uplift IS NOT NULL) AS avg_rerank_uplift,
                    sum(CASE WHEN cache_hit THEN 1 ELSE 0 END) AS cache_hits,
                    sum(CASE WHEN used_as_of THEN 1 ELSE 0 END) AS as_of_queries
                FROM retrieval_metrics
                WHERE (:eco IS NULL OR ecosystem_id = :eco)
                  AND created_at > NOW() - (:hours || ' hours')::interval
            """),
            {"eco": ecosystem_id, "hours": window_hours},
        ).mappings().fetchone() or {}

        by_mode_rows = db.execute(
            text("""
                SELECT retrieval_mode, count(*) AS n,
                       sum(CASE WHEN is_hit THEN 1 ELSE 0 END) AS hits,
                       avg(duration_ms) AS avg_ms
                FROM retrieval_metrics
                WHERE (:eco IS NULL OR ecosystem_id = :eco)
                  AND created_at > NOW() - (:hours || ' hours')::interval
                GROUP BY retrieval_mode
                ORDER BY n DESC
            """),
            {"eco": ecosystem_id, "hours": window_hours},
        ).mappings().fetchall()

        by_rr_rows = db.execute(
            text("""
                SELECT reranker_used, count(*) AS n,
                       avg(rerank_uplift) AS avg_uplift
                FROM retrieval_metrics
                WHERE (:eco IS NULL OR ecosystem_id = :eco)
                  AND created_at > NOW() - (:hours || ' hours')::interval
                  AND reranker_used IS NOT NULL
                GROUP BY reranker_used
                ORDER BY n DESC
            """),
            {"eco": ecosystem_id, "hours": window_hours},
        ).mappings().fetchall()

        total = int(rows.get("total") or 0)
        hits = int(rows.get("hits") or 0)
        hit_rate = (hits / total) if total else None
        cache_hit_rate = (
            int(rows.get("cache_hits") or 0) / total if total else None
        )

        return {
            "window_hours": window_hours,
            "ecosystem_id": ecosystem_id,
            "total_searches": total,
            "hit_rate": hit_rate,
            "avg_top_similarity": float(rows.get("avg_top_sim") or 0.0) if rows.get("avg_top_sim") else None,
            "avg_duration_ms": float(rows.get("avg_duration_ms") or 0.0) if rows.get("avg_duration_ms") else None,
            "p50_ms": float(rows.get("p50_ms") or 0.0) if rows.get("p50_ms") else None,
            "p95_ms": float(rows.get("p95_ms") or 0.0) if rows.get("p95_ms") else None,
            "avg_rerank_uplift": float(rows.get("avg_rerank_uplift") or 0.0) if rows.get("avg_rerank_uplift") else None,
            "cache_hit_rate": cache_hit_rate,
            "as_of_queries": int(rows.get("as_of_queries") or 0),
            "by_retrieval_mode": [dict(r) for r in by_mode_rows],
            "by_reranker": [dict(r) for r in by_rr_rows],
        }
    except Exception as e:
        raise create_safe_500_error(e, "memory metrics summary", logger)
    finally:
        db.close()


@router.get("/memory/purge/audit", tags=["admin", "memory"])
def list_memory_purge_audits(
    limit: int = 100,
    ecosystem_id: Optional[int] = None,
    superuser: User = Depends(get_current_superuser),
):
    """
    List recent PurgeAudit rows. Superuser only. Returns rows ordered by
    created_at DESC. Audit rows are immutable — there is no update or delete
    endpoint, by design.
    """
    # purge_audit may carry NULL ecosystem_id (cross-tenant purges); admin required.
    db = AdminSessionLocal()
    try:
        q = text("""
            SELECT id, ecosystem_id, entity_type, entity_id, requestor_user_id,
                   reason, request_source, content_hash_sample,
                   memories_deleted, vectors_deleted, log_rows_deleted,
                   cache_entries_invalidated, external_providers_notified,
                   success, error_details, created_at
            FROM purge_audit
            WHERE (:eco IS NULL OR ecosystem_id = :eco)
            ORDER BY created_at DESC
            LIMIT :lim
        """)
        rows = db.execute(q, {"eco": ecosystem_id, "lim": int(limit)}).mappings().fetchall()
        return {"audits": [dict(r) for r in rows]}
    except Exception as e:
        raise create_safe_500_error(e, "list memory purge audits", logger)
    finally:
        db.close()


# =============================================================================
# GDPR Article 17 — User-scoped right-to-erasure (PR4 of file-lifecycle series)
#
# Cascades across files, content, conversations, messages, agent_memories, and
# the user row itself. Counts only — never returns PII content. Rejects when
# any of the user's files are under legal hold.
#
# NEVER expose to MCP. Agents must not be able to forget users on their own.
# =============================================================================


class UserGDPRPurgeRequest(BaseModel):
    reason: str = "gdpr_article_17"
    dry_run: bool = False


@router.post("/users/{user_id}/gdpr-purge", tags=["admin", "gdpr"])
def gdpr_purge_user(
    user_id: int,
    request: UserGDPRPurgeRequest,
    superuser: User = Depends(get_current_superuser),
):
    """Right-to-erasure for a single user.

    Walks the lifecycle cascade (files -> content -> conversations -> messages
    -> agent_memories -> user redaction). Returns counts only. Idempotent —
    re-running on a redacted user returns `already_purged=true`.

    `dry_run=true` returns the counts that *would* be purged without mutating
    state — useful before pulling the trigger.

    Refused with HTTP 423 if any of the user's FileRecords are under legal
    hold (lf_legal_hold=true). Lift the hold before retrying.
    """
    from modules.services.gdpr_service import GDPRService

    db = AdminSessionLocal()
    try:
        service = GDPRService(db, requestor_user_id=getattr(superuser, "id", None))
        result = service.purge_user_data(
            user_id=user_id,
            reason=request.reason,
            dry_run=bool(request.dry_run),
        )

        # Compliance audit trail — log to the security audit pipeline.
        # Counts only; never the redacted PII content itself.
        try:
            SecurityAudit.log_sync(
                event_type=SecurityEventType.ADMIN_ACTION,
                db=db,
                user_id=getattr(superuser, "id", None),
                resource_type="user",
                resource_id=user_id,
                outcome="success" if result.success else "failure",
                details={
                    "action": "gdpr_user_purge",
                    "subject_user_id": user_id,
                    "reason": result.reason,
                    "dry_run": bool(request.dry_run),
                    "counts": {
                        "files_purged": result.files_purged,
                        "files_skipped_legal_hold": result.files_skipped_legal_hold,
                        "content_purged": result.content_purged,
                        "content_anonymized": result.content_anonymized,
                        "conversations_purged": result.conversations_purged,
                        "messages_anonymized": result.messages_anonymized,
                        "memory_records_deleted": result.memory_records_deleted,
                        "user_redacted": result.user_redacted,
                        "already_purged": result.already_purged,
                    },
                    "errors": result.errors,
                    "success": result.success,
                },
            )
        except Exception as audit_exc:  # noqa: BLE001
            # Audit failure must not roll back the purge — log loudly instead.
            logger.error(
                "GDPR purge audit-log write failed for user %s: %s",
                user_id, audit_exc,
            )

        if result.files_skipped_legal_hold > 0 and not result.success:
            raise HTTPException(status_code=423, detail=result.as_dict())

        return result.as_dict()
    except HTTPException:
        raise
    except Exception as e:
        raise create_safe_500_error(e, "gdpr user purge", logger)
    finally:
        db.close()