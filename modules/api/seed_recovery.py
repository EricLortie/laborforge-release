"""
Seed Recovery API

Provides endpoints for retrying failed LLM-dependent seeding operations.
"""

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.api.auth import get_current_superuser
from modules.models import User, Ecosystem, Agent
from modules.services.seed_llm_availability_service import (
    SeedLLMAvailabilityService,
    check_llm_for_seeding,
    LLMUnavailabilityReason,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/seed/recovery",
    tags=["seed-recovery"],
)


class RecoveryStateResponse(BaseModel):
    """Recovery state from the last seed run."""
    run_id: str
    created_at: str
    llm_available: bool
    llm_reason: Optional[str] = None
    llm_provider: Optional[str] = None
    skipped_steps: List[Dict[str, Any]]
    recovery_commands: List[str]
    recovery_needed: bool


class LLMStatusResponse(BaseModel):
    """Current LLM availability status."""
    available: bool
    reason: str
    provider: Optional[str] = None
    model: Optional[str] = None
    error_message: Optional[str] = None
    retry_after_seconds: Optional[int] = None


class RecoveryResult(BaseModel):
    """Result of a recovery operation."""
    success: bool
    operation: str
    entities_processed: int
    errors: List[str]


class RecoveryRequest(BaseModel):
    """Request to run recovery operations."""
    force_check: bool = True
    branding: bool = True
    avatars: bool = True
    bootstrap: bool = True


@router.get("/status", response_model=RecoveryStateResponse)
async def get_recovery_status(
    current_user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
) -> RecoveryStateResponse:
    """
    Get the recovery state from the most recent seed run.

    Returns information about skipped LLM-dependent steps and recovery commands.
    Requires superuser access.
    """
    recovery_state = _find_latest_recovery_state()

    if recovery_state is None:
        raise HTTPException(
            status_code=404,
            detail="No recovery state found. Run a seed operation first."
        )

    return RecoveryStateResponse(
        run_id=recovery_state.get("run_id", ""),
        created_at=recovery_state.get("created_at", ""),
        llm_available=recovery_state.get("llm_available", True),
        llm_reason=recovery_state.get("llm_reason"),
        llm_provider=recovery_state.get("llm_provider"),
        skipped_steps=recovery_state.get("skipped_steps", []),
        recovery_commands=recovery_state.get("recovery_commands", []),
        recovery_needed=len(recovery_state.get("skipped_steps", [])) > 0,
    )


@router.get("/llm-status", response_model=LLMStatusResponse)
async def check_llm_status(
    force_check: bool = False,
    current_user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
) -> LLMStatusResponse:
    """
    Check current LLM provider availability.

    Use force_check=true to perform an actual API health check.
    Requires superuser access.
    """
    status = check_llm_for_seeding(db, ecosystem_id=1, force_check=force_check)

    return LLMStatusResponse(
        available=status.llm_available,
        reason=status.reason.value,
        provider=status.provider,
        model=status.model,
        error_message=status.error_message,
        retry_after_seconds=status.retry_after_seconds,
    )


@router.post("/branding", response_model=RecoveryResult)
async def recover_branding(
    current_user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
) -> RecoveryResult:
    """
    Retry ecosystem branding generation for ecosystems missing logos or covers.

    Requires superuser access.
    """
    errors = []
    processed = 0

    try:
        # Check LLM availability first
        status = check_llm_for_seeding(db, ecosystem_id=1, force_check=False)
        if not status.llm_available:
            raise HTTPException(
                status_code=503,
                detail=f"LLM unavailable: {status.error_message or status.reason.value}"
            )

        from modules.services.entity_image_service import EntityImageService

        ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()

        for eco in ecosystems:
            try:
                service = EntityImageService(db, eco.id)

                # Generate logo if missing
                if not eco.logo_url:
                    logger.info(f"Generating logo for ecosystem {eco.name}")
                    await service.generate_image("ecosystem", eco.id, "logo")
                    processed += 1

                # Generate cover if missing
                if not eco.cover_photo_url:
                    logger.info(f"Generating cover for ecosystem {eco.name}")
                    await service.generate_image("ecosystem", eco.id, "cover_photo")
                    processed += 1

            except Exception as e:
                errors.append(f"Ecosystem {eco.name}: {str(e)}")
                logger.error(f"Failed to generate branding for {eco.name}: {e}")

        db.commit()

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Branding recovery failed: {e}")
        errors.append(str(e))

    return RecoveryResult(
        success=len(errors) == 0,
        operation="branding",
        entities_processed=processed,
        errors=errors,
    )


@router.post("/avatars", response_model=RecoveryResult)
async def recover_avatars(
    current_user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
) -> RecoveryResult:
    """
    Retry agent avatar generation for agents missing avatars.

    Requires superuser access.
    """
    errors = []
    processed = 0

    try:
        # Check LLM availability first
        status = check_llm_for_seeding(db, ecosystem_id=1, force_check=False)
        if not status.llm_available:
            raise HTTPException(
                status_code=503,
                detail=f"LLM unavailable: {status.error_message or status.reason.value}"
            )

        from modules.services.entity_image_service import EntityImageService

        # Find agents without avatars
        agents = db.query(Agent).filter(
            Agent.enabled == True,
            Agent.avatar_url == None
        ).all()

        logger.info(f"Found {len(agents)} agents without avatars")

        for agent in agents:
            try:
                service = EntityImageService(db, agent.ecosystem_id)
                logger.info(f"Generating avatar for agent {agent.slug}")
                await service.generate_image("agent", agent.id, "avatar")
                processed += 1

            except Exception as e:
                errors.append(f"Agent {agent.slug}: {str(e)}")
                logger.error(f"Failed to generate avatar for {agent.slug}: {e}")

        db.commit()

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Avatar recovery failed: {e}")
        errors.append(str(e))

    return RecoveryResult(
        success=len(errors) == 0,
        operation="avatars",
        entities_processed=processed,
        errors=errors,
    )


@router.post("/bootstrap", response_model=RecoveryResult)
async def recover_bootstrap(
    current_user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
) -> RecoveryResult:
    """
    Retry bootstrap conversation creation.

    Requires superuser access.
    """
    errors = []
    processed = 0

    try:
        # Check LLM availability first
        status = check_llm_for_seeding(db, ecosystem_id=1, force_check=False)
        if not status.llm_available:
            raise HTTPException(
                status_code=503,
                detail=f"LLM unavailable: {status.error_message or status.reason.value}"
            )

        # Import bootstrap task creator
        try:
            from modules.seed_bootstrap_tasks import create_bootstrap_tasks
            result = create_bootstrap_tasks(db)
            processed = result.get("tasks_created", 0) if isinstance(result, dict) else 0
        except ImportError:
            # Module may not exist
            logger.warning("Bootstrap tasks module not available")
            errors.append("Bootstrap tasks module not available")
        except Exception as e:
            errors.append(str(e))
            logger.error(f"Bootstrap task creation failed: {e}")

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Bootstrap recovery failed: {e}")
        errors.append(str(e))

    return RecoveryResult(
        success=len(errors) == 0,
        operation="bootstrap",
        entities_processed=processed,
        errors=errors,
    )


@router.post("/all", response_model=Dict[str, RecoveryResult])
async def recover_all(
    request: RecoveryRequest,
    current_user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
) -> Dict[str, RecoveryResult]:
    """
    Run all recovery operations.

    Use the request body to selectively enable/disable operations.
    Requires superuser access.
    """
    results = {}

    # Check LLM availability first if requested
    if request.force_check:
        status = check_llm_for_seeding(db, ecosystem_id=1, force_check=True)
        if not status.llm_available:
            raise HTTPException(
                status_code=503,
                detail=f"LLM unavailable: {status.error_message or status.reason.value}"
            )

    if request.branding:
        results["branding"] = await recover_branding(current_user, db)

    if request.avatars:
        results["avatars"] = await recover_avatars(current_user, db)

    if request.bootstrap:
        results["bootstrap"] = await recover_bootstrap(current_user, db)

    # Clear recovery state if all operations succeeded
    all_success = all(r.success for r in results.values())
    if all_success:
        _clear_recovery_state()

    return results


def _find_latest_recovery_state() -> Optional[Dict[str, Any]]:
    """Find the most recent LLM recovery state file."""
    reset_results_dir = Path("/app/logs/reset_results")

    if not reset_results_dir.exists():
        return None

    # Find all run directories sorted by name (timestamp-based)
    run_dirs = sorted(
        [d for d in reset_results_dir.iterdir() if d.is_dir()],
        reverse=True
    )

    for run_dir in run_dirs:
        recovery_file = run_dir / "llm_recovery_state.json"
        if recovery_file.exists():
            try:
                with open(recovery_file) as f:
                    return json.load(f)
            except Exception as e:
                logger.warning(f"Failed to read recovery state from {recovery_file}: {e}")
                continue

    return None


def _clear_recovery_state() -> None:
    """Mark recovery state as completed."""
    reset_results_dir = Path("/app/logs/reset_results")

    if not reset_results_dir.exists():
        return

    # Find and rename the most recent recovery state file
    run_dirs = sorted(
        [d for d in reset_results_dir.iterdir() if d.is_dir()],
        reverse=True
    )

    for run_dir in run_dirs:
        recovery_file = run_dir / "llm_recovery_state.json"
        if recovery_file.exists():
            try:
                recovered_file = run_dir / "llm_recovery_state.recovered.json"
                recovery_file.rename(recovered_file)
                logger.info(f"Marked recovery state as completed: {recovered_file}")
            except Exception as e:
                logger.warning(f"Failed to mark recovery state as completed: {e}")
            break
