"""
Platform Setup API

Provides endpoints for platform installation status and setup wizard support.
These endpoints are accessible without authentication during initial setup.
"""

import inspect
import logging
import threading
import uuid
from enum import Enum
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from modules.database import get_db, SessionLocal
from modules.models import Ecosystem, Agent, Task

logger = logging.getLogger(__name__)
router = APIRouter()


class PlatformState(str, Enum):
    """Platform installation states."""

    FRESH = "fresh"
    """No ecosystems or agents - needs full installation."""

    BOOTSTRAPPED = "bootstrapped"
    """Schema exists but missing admin ecosystem."""

    CONFIGURED = "configured"
    """Admin ecosystem exists but missing LLM provider."""

    OPERATIONAL = "operational"
    """Fully configured and ready for use."""


class SetupCheckResult(BaseModel):
    """Result of a single setup check."""

    name: str
    passed: bool
    details: Optional[str] = None


class PlatformSetupStatus(BaseModel):
    """Platform setup status response."""

    state: PlatformState
    needs_setup: bool
    checks: List[SetupCheckResult]
    recommendations: List[str]
    details: Dict[str, Any]


class BootstrapModelListRequest(BaseModel):
    """Request to list models from a provider during setup."""

    api_key: Optional[str] = None
    custom_endpoint: Optional[str] = None
    capability: Optional[str] = None


class BootstrapModelInfo(BaseModel):
    """Model info returned during bootstrap."""

    id: str
    name: str
    provider: Optional[str] = None
    capabilities: List[str] = []


class BootstrapModelListResponse(BaseModel):
    """Response for setup provider model listing."""

    provider: str
    models: List[BootstrapModelInfo]
    error: Optional[str] = None


def _check_schema_exists(db: Session) -> tuple[bool, int]:
    """Check if database schema exists by counting tables."""
    try:
        from sqlalchemy import inspect as sa_inspect
        inspector = sa_inspect(db.get_bind())
        tables = inspector.get_table_names()
        return len(tables) > 0, len(tables)
    except Exception:
        return False, 0


def _check_admin_ecosystem(db: Session) -> tuple[bool, Dict[str, Any]]:
    """Check if admin ecosystem exists."""
    try:
        admin = db.query(Ecosystem).filter_by(slug="admin").first()
        if admin:
            admin_agent = db.query(Agent).filter_by(
                ecosystem_id=admin.id, slug="admin"
            ).first()
            return True, {
                "ecosystem_id": admin.id,
                "ecosystem_name": admin.name,
                "admin_agent_exists": admin_agent is not None,
                "admin_agent_id": admin_agent.id if admin_agent else None,
            }
        return False, {}
    except Exception:
        return False, {}


def _check_llm_provider(db: Session) -> tuple[bool, List[str]]:
    """Check if at least one LLM provider is configured with a real API key."""
    try:
        from modules.services.credential_service import UnifiedCredentialService

        configured = UnifiedCredentialService(db, 1).list_configured_providers(include_cascaded=False)
        configured_providers = sorted({item["provider"] for item in configured})
        return len(configured_providers) > 0, configured_providers
    except Exception:
        return False, []


def _count_ecosystems(db: Session) -> int:
    """Count total ecosystems."""
    try:
        return db.query(Ecosystem).count()
    except Exception:
        return 0


def _count_agents(db: Session) -> int:
    """Count total agents."""
    try:
        return db.query(Agent).count()
    except Exception:
        return 0


def _normalize_llm_provider(provider: str) -> str:
    """Normalize provider aliases used during setup."""
    normalized = (provider or "").strip().lower()
    if normalized == "google":
        return "gemini"
    return normalized


def _normalize_models_payload(models: Any) -> List[Dict[str, Any]]:
    """Ensure model entries have consistent name/display fields."""
    if not isinstance(models, list):
        return []

    normalized: List[Dict[str, Any]] = []
    for entry in models:
        if not isinstance(entry, dict):
            continue
        name = entry.get("name") or entry.get("id") or entry.get("model")
        if not name:
            continue
        payload = dict(entry)
        payload["name"] = name
        if "display_name" not in payload:
            payload["display_name"] = name
        normalized.append(payload)
    return normalized


def _filter_models_by_capability(models: List[Dict[str, Any]], capability: str) -> List[Dict[str, Any]]:
    """Filter models by capability when capability metadata is present."""
    if not capability:
        return models
    target = capability.strip().lower()
    if not target:
        return models

    filtered: List[Dict[str, Any]] = []
    for model in models:
        caps = model.get("capabilities")
        if isinstance(caps, list):
            caps_lower = [str(cap).lower() for cap in caps]
            if target in caps_lower:
                filtered.append(model)
        else:
            filtered.append(model)
    return filtered


def _create_setup_provider_client(provider: str, api_key: Optional[str], custom_endpoint: Optional[str]):
    """Create a provider client for setup-time model discovery."""
    if provider == "openai":
        from modules.providers.openai import Client as OpenAIClient
        kwargs: Dict[str, Any] = {}
        if custom_endpoint:
            kwargs["endpoint"] = custom_endpoint
        return OpenAIClient(api_key=api_key, **kwargs)
    if provider == "anthropic":
        from modules.providers.anthropic import Client as AnthropicClient
        kwargs: Dict[str, Any] = {}
        if custom_endpoint:
            kwargs["endpoint"] = custom_endpoint
        return AnthropicClient(api_key=api_key, **kwargs)
    if provider == "openrouter":
        from modules.providers.openrouter import Client as OpenRouterClient
        kwargs: Dict[str, Any] = {}
        if custom_endpoint:
            kwargs["endpoint"] = custom_endpoint
        return OpenRouterClient(api_key=api_key, **kwargs)
    if provider == "gemini":
        from modules.providers.gemini import Client as GeminiClient
        return GeminiClient(api_key=api_key)
    if provider == "ollama":
        from modules.providers.ollama import Client as OllamaClient
        return OllamaClient(endpoint=custom_endpoint)
    raise ValueError(f"Provider '{provider}' is not supported for setup model discovery")


@router.get("/status", response_model=PlatformSetupStatus)
async def get_platform_setup_status(db: Session = Depends(get_db)):
    """
    Get the current platform setup status.

    This endpoint is accessible without authentication to support
    initial setup wizard flows (WordPress-style).

    Returns:
        PlatformSetupStatus with current state and recommendations.
    """
    checks = []
    recommendations = []
    details = {}

    # Check 1: Schema exists
    schema_exists, table_count = _check_schema_exists(db)
    checks.append(SetupCheckResult(
        name="database_schema",
        passed=schema_exists,
        details=f"{table_count} tables found" if schema_exists else "No tables found",
    ))
    details["table_count"] = table_count

    if not schema_exists:
        recommendations.append("Run database migrations with 'alembic upgrade head'")
        return PlatformSetupStatus(
            state=PlatformState.FRESH,
            needs_setup=True,
            checks=checks,
            recommendations=recommendations,
            details=details,
        )

    # Check 2: Admin ecosystem exists
    admin_exists, admin_details = _check_admin_ecosystem(db)
    checks.append(SetupCheckResult(
        name="admin_ecosystem",
        passed=admin_exists,
        details="Admin ecosystem and agent configured" if admin_exists else "Missing admin ecosystem",
    ))
    details["admin"] = admin_details

    if not admin_exists:
        recommendations.append("Run database seeding to create admin ecosystem")
        return PlatformSetupStatus(
            state=PlatformState.BOOTSTRAPPED,
            needs_setup=True,
            checks=checks,
            recommendations=recommendations,
            details=details,
        )

    # Check 3: LLM provider configured
    llm_configured, providers = _check_llm_provider(db)
    checks.append(SetupCheckResult(
        name="llm_provider",
        passed=llm_configured,
        details=f"Providers: {', '.join(providers)}" if llm_configured else "No LLM provider configured",
    ))
    details["llm_providers"] = providers

    if not llm_configured:
        recommendations.append("Configure at least one LLM provider API key")
        return PlatformSetupStatus(
            state=PlatformState.CONFIGURED,
            needs_setup=True,
            checks=checks,
            recommendations=recommendations,
            details=details,
        )

    # All checks passed
    ecosystem_count = _count_ecosystems(db)
    agent_count = _count_agents(db)
    details["ecosystem_count"] = ecosystem_count
    details["agent_count"] = agent_count

    recommendations.append("Platform is ready! Start chatting with the Admin Agent.")

    return PlatformSetupStatus(
        state=PlatformState.OPERATIONAL,
        needs_setup=False,
        checks=checks,
        recommendations=recommendations,
        details=details,
    )


@router.get("/needs-setup")
async def check_needs_setup(db: Session = Depends(get_db)) -> Dict[str, Any]:
    """
    Quick check if platform needs setup.

    Lightweight endpoint for frontend to quickly determine if
    setup wizard should be shown.

    Returns:
        {"needs_setup": bool, "state": str}
    """
    status = await get_platform_setup_status(db)
    return {
        "needs_setup": status.needs_setup,
        "state": status.state.value,
    }


@router.post("/providers/{provider}/models", response_model=BootstrapModelListResponse)
async def list_setup_provider_models(
    provider: str,
    request: BootstrapModelListRequest,
    preview: bool = Query(False, description="Allow setup preview while platform is already operational"),
    db: Session = Depends(get_db),
):
    """
    List provider models during initial setup without authentication.
    Intended for the setup wizard only.
    """
    status = await get_platform_setup_status(db)
    if status.state == PlatformState.OPERATIONAL and not preview:
        raise HTTPException(status_code=403, detail="Setup already complete")

    normalized_provider = _normalize_llm_provider(provider)
    if normalized_provider not in {"openai", "anthropic", "openrouter", "gemini", "ollama"}:
        raise HTTPException(status_code=400, detail="Provider not supported for setup model listing")

    api_key = (request.api_key or "").strip()
    if normalized_provider != "ollama" and not api_key:
        raise HTTPException(status_code=400, detail="API key is required for this provider")

    try:
        client = _create_setup_provider_client(normalized_provider, api_key, request.custom_endpoint)
        models = client.list_models()
        if inspect.isawaitable(models):
            models = await models
    except Exception as exc:
        logger.exception("Setup model listing failed for provider=%s", normalized_provider)
        return BootstrapModelListResponse(provider=normalized_provider, models=[], error=str(exc))

    normalized_models = _normalize_models_payload(models)
    filtered_models = _filter_models_by_capability(normalized_models, request.capability or "")

    # Convert dicts to BootstrapModelInfo objects
    model_infos = [
        BootstrapModelInfo(
            id=m.get("id") or m.get("name", ""),
            name=m.get("display_name") or m.get("name", ""),
            provider=m.get("provider"),
            capabilities=m.get("capabilities", []) if isinstance(m.get("capabilities"), list) else [],
        )
        for m in filtered_models
    ]

    return BootstrapModelListResponse(provider=normalized_provider, models=model_infos)


# ============================================================
# BOOTSTRAP ENDPOINT
# ============================================================

class BootstrapRequest(BaseModel):
    """Request to bootstrap the platform."""

    platform_name: str = "LaborForge"
    admin_email: str
    admin_name: Optional[str] = None
    llm_provider: str  # openai, anthropic, openrouter, google, ollama
    api_key: str
    text_generation_model: str
    purpose: Optional[str] = None  # Context for Admin Agent conversation


class BootstrapResponse(BaseModel):
    """Response from bootstrap operation."""

    success: bool
    state: str
    message: str
    steps_completed: Optional[List[Dict[str, Any]]] = None
    admin_user_id: Optional[int] = None
    admin_agent_id: Optional[int] = None
    redirect_url: Optional[str] = None
    error: Optional[str] = None


class BootstrapStartResponse(BaseModel):
    """Async bootstrap start response."""

    success: bool
    operation_id: Optional[str] = None
    state: str
    message: str
    status_url: Optional[str] = None
    error: Optional[str] = None


class BootstrapOperationStatusResponse(BaseModel):
    """Async bootstrap operation status."""

    operation_id: str
    status: str
    state: str
    progress: int
    current_step: Optional[str] = None
    steps: List[Dict[str, Any]] = []
    redirect_url: Optional[str] = None
    error: Optional[str] = None


def _validate_bootstrap_request(request: BootstrapRequest, state: PlatformState) -> Optional[BootstrapResponse]:
    if state == PlatformState.OPERATIONAL:
        return BootstrapResponse(
            success=False,
            state=state.value,
            message="Platform is already configured",
            error="Platform is already operational. Use settings to modify configuration.",
        )

    if request.llm_provider != "ollama":
        if not request.api_key or len(request.api_key) < 10:
            return BootstrapResponse(
                success=False,
                state=state.value,
                message="Invalid API key",
                error="API key is too short or empty",
            )

        placeholders = ["placeholder", "your-api-key-here", "sk-xxx", "your_api_key"]
        if any(p in request.api_key.lower() for p in placeholders):
            return BootstrapResponse(
                success=False,
                state=state.value,
                message="Invalid API key",
                error="Please provide a real API key, not a placeholder",
            )

    if not request.text_generation_model or not request.text_generation_model.strip():
        return BootstrapResponse(
            success=False,
            state=state.value,
            message="Missing default model",
            error="A default text generation model is required for setup",
        )

    return None


def _build_bootstrap_config(request: BootstrapRequest, state: PlatformState):
    from modules.services.platform_bootstrap_service import BootstrapConfig

    return BootstrapConfig(
        admin_email=request.admin_email,
        admin_name=request.admin_name,
        llm_provider=request.llm_provider,
        api_key=request.api_key if request.llm_provider != "ollama" else "ollama-local",
        platform_name=request.platform_name,
        text_generation_model=request.text_generation_model,
        purpose=request.purpose,
        skip_migrations=state != PlatformState.FRESH,
        skip_seeding=state == PlatformState.CONFIGURED,
    )


def _append_step(task: Task, payload: Dict[str, Any]) -> None:
    metadata = dict(task.task_metadata or {})
    steps = list(metadata.get("steps", []))
    steps.append(payload)
    metadata["steps"] = steps
    task.task_metadata = metadata


def _set_task_progress(task: Task, progress: int, *, current_step: Optional[str] = None) -> None:
    task.rag_progress = max(0, min(100, int(progress)))
    metadata = dict(task.task_metadata or {})
    metadata["progress"] = task.rag_progress
    if current_step:
        metadata["current_step"] = current_step
    task.task_metadata = metadata


def _run_bootstrap_operation(task_id: str, request_payload: Dict[str, Any], state_value: str) -> None:
    from modules.services.platform_bootstrap_service import PlatformBootstrapService

    session = SessionLocal()
    try:
        task = session.query(Task).filter(Task.task_id == task_id).first()
        if not task:
            logger.error("Bootstrap task not found: %s", task_id)
            return

        task.status = "running"
        _set_task_progress(task, 5, current_step="initializing")
        session.commit()

        state = PlatformState(state_value)
        request_model = BootstrapRequest(**request_payload)
        bootstrap_config = _build_bootstrap_config(request_model, state)
        service = PlatformBootstrapService(session)

        def progress_callback(event: Dict[str, Any]) -> None:
            callback_session = SessionLocal()
            try:
                callback_task = callback_session.query(Task).filter(Task.task_id == task_id).first()
                if not callback_task:
                    return

                event_type = event.get("event")
                total_steps = max(int(event.get("total_steps") or 1), 1)
                step_index = int(event.get("step_index") or 0)
                step_name = event.get("step")

                if event_type == "step_started":
                    progress = int((step_index / total_steps) * 85) + 10
                    _set_task_progress(callback_task, progress, current_step=step_name)
                elif event_type == "step_completed":
                    progress = int(((step_index + 1) / total_steps) * 85) + 10
                    _set_task_progress(callback_task, progress, current_step=step_name)
                    _append_step(
                        callback_task,
                        {
                            "step": step_name,
                            "success": bool(event.get("success")),
                            "message": event.get("message"),
                            "error": event.get("error"),
                        },
                    )
                elif event_type == "failed":
                    callback_task.status = "failed"
                    callback_task.error = event.get("error") or "Bootstrap failed"
                    _set_task_progress(callback_task, max(callback_task.rag_progress or 0, 10), current_step=step_name)
                elif event_type == "completed":
                    callback_task.status = "completed"
                    _set_task_progress(callback_task, 100, current_step="completed")
                    metadata = dict(callback_task.task_metadata or {})
                    metadata["redirect_url"] = event.get("redirect_url")
                    metadata["admin_agent_id"] = event.get("admin_agent_id")
                    metadata["admin_user_id"] = event.get("admin_user_id")
                    callback_task.task_metadata = metadata

                callback_session.commit()
            except Exception:
                callback_session.rollback()
                logger.exception("Bootstrap progress callback failed for task %s", task_id)
            finally:
                callback_session.close()

        result = service.bootstrap(bootstrap_config, progress_callback=progress_callback)

        final_task = session.query(Task).filter(Task.task_id == task_id).first()
        if not final_task:
            return

        if result.success:
            final_task.status = "completed"
            _set_task_progress(final_task, 100, current_step="completed")
            final_task.result = "Platform configured successfully"
            metadata = dict(final_task.task_metadata or {})
            metadata["redirect_url"] = result.redirect_url
            metadata["admin_agent_id"] = result.admin_agent_id
            metadata["admin_user_id"] = result.admin_user_id
            metadata["steps"] = [
                {"step": s.step.value, "success": s.success, "message": s.message, "error": s.error}
                for s in result.steps_completed
            ]
            final_task.task_metadata = metadata
        else:
            final_task.status = "failed"
            final_task.error = result.error or "Bootstrap failed"
            final_task.last_error = result.error
            metadata = dict(final_task.task_metadata or {})
            metadata["steps"] = [
                {"step": s.step.value, "success": s.success, "message": s.message, "error": s.error}
                for s in result.steps_completed
            ]
            final_task.task_metadata = metadata

        session.commit()
    except Exception as exc:
        session.rollback()
        logger.exception("Async bootstrap operation failed for task %s", task_id)
        fail_task = session.query(Task).filter(Task.task_id == task_id).first()
        if fail_task:
            fail_task.status = "failed"
            fail_task.error = str(exc)
            fail_task.last_error = str(exc)
            session.commit()
    finally:
        session.close()


@router.post("/bootstrap/start", response_model=BootstrapStartResponse)
async def start_bootstrap_platform(
    request: BootstrapRequest,
    db: Session = Depends(get_db),
) -> BootstrapStartResponse:
    status = await get_platform_setup_status(db)
    validation_error = _validate_bootstrap_request(request, status.state)
    if validation_error:
        return BootstrapStartResponse(
            success=False,
            state=status.state.value,
            message=validation_error.message,
            error=validation_error.error,
        )

    operation_id = f"setup_bootstrap_{uuid.uuid4().hex[:12]}"
    now = datetime.now(timezone.utc)
    task = Task(
        task_id=operation_id,
        ecosystem_id=None,
        created_by="setup_wizard",
        provider="platform_setup",
        action_type="bootstrap",
        description="Initial platform bootstrap",
        input_data={
            "platform_name": request.platform_name,
            "admin_email": request.admin_email,
            "llm_provider": request.llm_provider,
            "text_generation_model": request.text_generation_model,
        },
        status="queued",
        task_type="system",
        task_category="maintenance",
        priority="high",
        scheduled_for=now,
        rag_progress=0,
        task_metadata={
            "progress": 0,
            "current_step": "queued",
            "steps": [],
            "created_at": now.isoformat(),
        },
    )
    db.add(task)
    db.commit()

    worker = threading.Thread(
        target=_run_bootstrap_operation,
        args=(operation_id, request.model_dump(), status.state.value),
        daemon=True,
        name=f"bootstrap-{operation_id}",
    )
    worker.start()

    return BootstrapStartResponse(
        success=True,
        operation_id=operation_id,
        state=status.state.value,
        message="Bootstrap started",
        status_url=f"/api/setup/bootstrap/{operation_id}",
    )


@router.get("/bootstrap/{operation_id}", response_model=BootstrapOperationStatusResponse)
async def get_bootstrap_operation_status(
    operation_id: str,
    db: Session = Depends(get_db),
) -> BootstrapOperationStatusResponse:
    task = db.query(Task).filter(Task.task_id == operation_id, Task.provider == "platform_setup").first()
    if not task:
        raise HTTPException(status_code=404, detail="Bootstrap operation not found")

    metadata = dict(task.task_metadata or {})
    return BootstrapOperationStatusResponse(
        operation_id=operation_id,
        status=task.status,
        state=PlatformState.OPERATIONAL.value if task.status == "completed" else "bootstrapped",
        progress=int(metadata.get("progress", task.rag_progress or 0)),
        current_step=metadata.get("current_step"),
        steps=metadata.get("steps", []),
        redirect_url=metadata.get("redirect_url"),
        error=task.error or task.last_error,
    )


@router.post("/bootstrap", response_model=BootstrapResponse)
async def bootstrap_platform(
    request: BootstrapRequest,
    db: Session = Depends(get_db),
) -> BootstrapResponse:
    """
    Bootstrap the platform with initial configuration.

    This endpoint uses the PlatformBootstrapService to:
    1. Run database migrations (if needed)
    2. Seed the database with ecosystems, agents, tools
    3. Create the admin user with provided credentials
    4. Configure the LLM provider with API key
    5. Apply platform settings
    6. Store initial context for Admin Agent conversation

    Accessible without authentication during initial setup.
    All steps are idempotent and can be resumed if interrupted.
    """
    from modules.services.platform_bootstrap_service import (
        PlatformBootstrapService,
        BootstrapConfig,
    )

    # Check current state
    status = await get_platform_setup_status(db)

    if status.state == PlatformState.OPERATIONAL:
        return BootstrapResponse(
            success=False,
            state=status.state.value,
            message="Platform is already configured",
            error="Platform is already operational. Use settings to modify configuration.",
        )

    # Validate the API key (basic validation)
    if request.llm_provider != "ollama":
        if not request.api_key or len(request.api_key) < 10:
            return BootstrapResponse(
                success=False,
                state=status.state.value,
                message="Invalid API key",
                error="API key is too short or empty",
            )

        # Check for placeholder values
        placeholders = ["placeholder", "your-api-key-here", "sk-xxx", "your_api_key"]
        if any(p in request.api_key.lower() for p in placeholders):
            return BootstrapResponse(
                success=False,
                state=status.state.value,
                message="Invalid API key",
                error="Please provide a real API key, not a placeholder",
            )

    # Validate model selection
    if not request.text_generation_model or not request.text_generation_model.strip():
        return BootstrapResponse(
            success=False,
            state=status.state.value,
            message="Missing default model",
            error="A default text generation model is required for setup",
        )

    try:
        # Create bootstrap configuration
        bootstrap_config = BootstrapConfig(
            admin_email=request.admin_email,
            admin_name=request.admin_name,
            llm_provider=request.llm_provider,
            api_key=request.api_key if request.llm_provider != "ollama" else "ollama-local",
            platform_name=request.platform_name,
            text_generation_model=request.text_generation_model,
            purpose=request.purpose,
            # Skip migrations if schema already exists (state != FRESH)
            skip_migrations=status.state != PlatformState.FRESH,
            # Skip seeding if already bootstrapped (just need LLM config)
            skip_seeding=status.state == PlatformState.CONFIGURED,
        )

        # Run bootstrap
        service = PlatformBootstrapService(db)
        result = service.bootstrap(bootstrap_config)

        # Convert result to response
        return BootstrapResponse(
            success=result.success,
            state=PlatformState.OPERATIONAL.value if result.success else status.state.value,
            message="Platform configured successfully!" if result.success else "Bootstrap failed",
            steps_completed=[
                {
                    "step": s.step.value,
                    "success": s.success,
                    "message": s.message,
                }
                for s in result.steps_completed
            ],
            admin_user_id=result.admin_user_id,
            admin_agent_id=result.admin_agent_id,
            redirect_url=result.redirect_url,
            error=result.error,
        )

    except Exception as e:
        logger.exception("Bootstrap failed with exception")
        return BootstrapResponse(
            success=False,
            state=status.state.value,
            message="Setup failed",
            error=str(e),
        )
