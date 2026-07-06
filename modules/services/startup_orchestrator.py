"""
Startup Orchestrator for LaborForge

Coordinates the full startup sequence after seeding:
1. Infrastructure readiness (DB, Redis, Vector DB)
2. MCP server readiness (with retries)
3. Per-ecosystem validation and activation
4. Post-activation functional testing
5. Warmup period management

This is the master coordinator for system startup.
"""

import logging
import asyncio
from typing import Dict, Any, List, Optional, Set
from dataclasses import dataclass, field
from datetime import datetime, timezone
from sqlalchemy.orm import Session

from modules.models import Ecosystem, Agent, DegradationState
from modules.config.startup_config import StartupConfig
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


@dataclass
class InfrastructureCheck:
    """Result of an infrastructure check."""
    name: str
    ready: bool
    detail: str
    latency_ms: Optional[float] = None


@dataclass
class InfrastructureReadiness:
    """Overall infrastructure readiness."""
    ready: bool
    checks: Dict[str, InfrastructureCheck] = field(default_factory=dict)
    duration_seconds: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ready": self.ready,
            "duration_seconds": self.duration_seconds,
            "checks": {
                name: {
                    "ready": check.ready,
                    "detail": check.detail,
                    "latency_ms": check.latency_ms,
                }
                for name, check in self.checks.items()
            },
        }


@dataclass
class EcosystemActivationResult:
    """Result of ecosystem activation attempt."""
    slug: str
    activated: bool
    checks_passed: List[str] = field(default_factory=list)
    checks_failed: List[str] = field(default_factory=list)
    reason: Optional[str] = None


@dataclass
class StartupResults:
    """Complete startup orchestration results."""
    success: bool = False
    infrastructure: Optional[InfrastructureReadiness] = None
    mcp: Optional[Dict[str, Any]] = None
    ecosystems: Dict[str, EcosystemActivationResult] = field(default_factory=dict)
    functional_test_scheduled: bool = False
    warmup_started: bool = False
    total_duration_seconds: float = 0.0
    errors: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "total_duration_seconds": self.total_duration_seconds,
            "infrastructure": self.infrastructure.to_dict() if self.infrastructure else None,
            "mcp": self.mcp,
            "ecosystems": {
                slug: {
                    "activated": result.activated,
                    "checks_passed": result.checks_passed,
                    "checks_failed": result.checks_failed,
                    "reason": result.reason,
                }
                for slug, result in self.ecosystems.items()
            },
            "functional_test_scheduled": self.functional_test_scheduled,
            "warmup_started": self.warmup_started,
            "errors": self.errors,
        }


class StartupOrchestrator:
    """
    Coordinates startup readiness across all subsystems.

    Called after seeding completes, before system goes live.
    """

    def __init__(self, db: Session):
        self.db = db
        self.results = StartupResults()
        self._start_time: Optional[datetime] = None

    async def run_startup_sequence(self) -> StartupResults:
        """
        Execute full startup sequence.

        Returns:
            StartupResults with detailed status of each phase
        """
        self._start_time = datetime.now(timezone.utc)
        logger.info("[STARTUP] Beginning startup orchestration sequence...")

        try:
            # Phase 1: Infrastructure readiness
            logger.info("[STARTUP] Phase 1: Checking infrastructure readiness...")
            self.results.infrastructure = await self._check_infrastructure()

            if not self.results.infrastructure.ready:
                self.results.errors.append("Infrastructure not ready")
                logger.error("[STARTUP] Infrastructure check failed - aborting startup")
                return self._finalize_results(success=False)

            # Phase 2: MCP readiness (with retries)
            logger.info("[STARTUP] Phase 2: Ensuring MCP servers ready...")
            self.results.mcp = await self._ensure_mcp_ready()

            # Phase 3: Per-ecosystem readiness & activation
            logger.info("[STARTUP] Phase 3: Validating and activating ecosystems...")
            self.results.ecosystems = await self._validate_and_activate_ecosystems()

            # Phase 4: Schedule post-activation functional test
            if StartupConfig.RUN_POST_STARTUP_FUNCTIONAL_TEST:
                logger.info("[STARTUP] Phase 4: Scheduling functional test...")
                self.results.functional_test_scheduled = self._schedule_functional_test()

            # Phase 5: Start warmup period
            logger.info("[STARTUP] Phase 5: Starting warmup period...")
            self.results.warmup_started = True

            return self._finalize_results(success=True)

        except Exception as e:
            logger.error(f"[STARTUP] Startup orchestration failed: {e}", exc_info=True)
            self.results.errors.append(str(e))
            return self._finalize_results(success=False)

    def _finalize_results(self, success: bool) -> StartupResults:
        """Finalize and return results."""
        self.results.success = success
        if self._start_time:
            self.results.total_duration_seconds = (
                datetime.now(timezone.utc) - self._start_time
            ).total_seconds()

        if success:
            logger.info(
                f"[STARTUP] Startup orchestration completed successfully "
                f"in {self.results.total_duration_seconds:.2f}s"
            )
        else:
            logger.error(
                f"[STARTUP] Startup orchestration failed after "
                f"{self.results.total_duration_seconds:.2f}s. Errors: {self.results.errors}"
            )

        return self.results

    async def _check_infrastructure(self) -> InfrastructureReadiness:
        """Check core infrastructure is ready."""
        start = datetime.now(timezone.utc)
        checks = {}

        # Database check
        checks["database"] = await self._check_database()

        # Redis check
        checks["redis"] = await self._check_redis()

        # Vector DB check
        checks["vector_db"] = await self._check_vector_db()

        # LLM providers check
        checks["llm_providers"] = await self._check_llm_providers()

        # Provider isolation and production posture
        checks["provider_isolation"] = await self._check_provider_isolation()

        duration = (datetime.now(timezone.utc) - start).total_seconds()

        ready = all(c.ready for c in checks.values())

        return InfrastructureReadiness(
            ready=ready,
            checks=checks,
            duration_seconds=duration,
        )

    async def _check_database(self) -> InfrastructureCheck:
        """Check database connectivity."""
        try:
            from sqlalchemy import text

            start = datetime.now(timezone.utc)
            # Simple query to verify connection
            result = self.db.execute(text("SELECT 1")).fetchone()
            latency = (datetime.now(timezone.utc) - start).total_seconds() * 1000

            return InfrastructureCheck(
                name="database",
                ready=result is not None,
                detail="PostgreSQL connected",
                latency_ms=latency,
            )
        except Exception as e:
            return InfrastructureCheck(
                name="database",
                ready=False,
                detail=f"Database error: {str(e)[:100]}",
            )

    async def _check_provider_isolation(self) -> InfrastructureCheck:
        """Validate provider isolation posture and seeded routing metadata."""
        try:
            from modules.services.provider_isolation_audit_service import (
                ProviderIsolationAuditService,
            )

            report = ProviderIsolationAuditService(self.db).run()
            warnings = report.get("warnings", [])
            errors = report.get("errors", [])

            if errors:
                return InfrastructureCheck(
                    name="provider_isolation",
                    ready=False,
                    detail="; ".join(errors[:3]),
                )

            detail = "Provider isolation audit passed"
            if warnings:
                detail = f"{detail} with warnings: {'; '.join(warnings[:2])}"

            return InfrastructureCheck(
                name="provider_isolation",
                ready=True,
                detail=detail,
            )
        except Exception as e:
            return InfrastructureCheck(
                name="provider_isolation",
                ready=False,
                detail=f"Provider isolation audit error: {str(e)[:100]}",
            )

    async def _check_redis(self) -> InfrastructureCheck:
        """Check Redis connectivity."""
        try:
            from modules.seeding_gate import _get_redis_client_direct

            start = datetime.now(timezone.utc)
            client = _get_redis_client_direct()

            if not client:
                return InfrastructureCheck(
                    name="redis",
                    ready=False,
                    detail="Could not create Redis client",
                )

            # Ping Redis
            result = client.ping()
            latency = (datetime.now(timezone.utc) - start).total_seconds() * 1000

            return InfrastructureCheck(
                name="redis",
                ready=result,
                detail="Redis connected",
                latency_ms=latency,
            )
        except Exception as e:
            return InfrastructureCheck(
                name="redis",
                ready=False,
                detail=f"Redis error: {str(e)[:100]}",
            )

    async def _check_vector_db(self) -> InfrastructureCheck:
        """Check vector database connectivity."""
        import os

        try:
            start = datetime.now(timezone.utc)

            # Check ChromaDB connectivity (default vector DB)
            chroma_host = os.getenv("CHROMA_HOST", "chroma")
            chroma_port = os.getenv("CHROMA_PORT", "8000")

            import httpx

            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(f"http://{chroma_host}:{chroma_port}/api/v1/heartbeat")
                latency = (datetime.now(timezone.utc) - start).total_seconds() * 1000

                if response.status_code == 200:
                    return InfrastructureCheck(
                        name="vector_db",
                        ready=True,
                        detail=f"ChromaDB connected at {chroma_host}:{chroma_port}",
                        latency_ms=latency,
                    )
                else:
                    return InfrastructureCheck(
                        name="vector_db",
                        ready=False,
                        detail=f"ChromaDB returned status {response.status_code}",
                        latency_ms=latency,
                    )
        except Exception as e:
            # Vector DB is optional - many deployments may not use it
            return InfrastructureCheck(
                name="vector_db",
                ready=True,  # Don't block on vector DB
                detail=f"Vector DB check skipped: {str(e)[:80]}",
            )

    async def _check_llm_providers(self) -> InfrastructureCheck:
        """Check that at least one LLM provider is configured."""
        try:
            from modules.cascading_config import CascadingConfigManager

            config_manager = CascadingConfigManager(self.db)

            # Check admin ecosystem has LLM config
            model_config = config_manager.get_default_model_config(
                ADMIN_ECOSYSTEM_ID,
                "text_generation"
            )

            if model_config and model_config.get("model"):
                return InfrastructureCheck(
                    name="llm_providers",
                    ready=True,
                    detail=f"Provider: {model_config.get('provider', 'unknown')}, Model: {model_config.get('model')}",
                )

            return InfrastructureCheck(
                name="llm_providers",
                ready=False,
                detail="No LLM provider configured for admin ecosystem",
            )
        except Exception as e:
            return InfrastructureCheck(
                name="llm_providers",
                ready=False,
                detail=f"LLM provider check error: {str(e)[:100]}",
            )

    async def _ensure_mcp_ready(self) -> Dict[str, Any]:
        """Ensure MCP servers are ready, with retries."""
        try:
            from modules.services.mcp_readiness_service import (
                MCPReadinessValidator,
                get_all_platform_mcp_servers,
            )

            # Get all enabled platform MCP servers
            required_servers = get_all_platform_mcp_servers(self.db)

            if not required_servers:
                logger.warning("[STARTUP] No enabled MCP servers found")
                return {"ready": True, "servers": {}, "note": "No MCP servers configured"}

            validator = MCPReadinessValidator(self.db)
            report = await validator.ensure_mcp_ready_async(required_servers)

            return report.to_dict()

        except Exception as e:
            logger.error(f"[STARTUP] MCP readiness check failed: {e}")
            return {"ready": False, "error": str(e)}

    async def _validate_and_activate_ecosystems(self) -> Dict[str, EcosystemActivationResult]:
        """Validate and selectively activate ecosystems."""
        from modules.services.ecosystem_readiness_service import EcosystemReadinessValidator

        results = {}

        # Get all inactive ecosystems
        ecosystems = self.db.query(Ecosystem).filter(
            Ecosystem.is_active == False
        ).all()

        if not ecosystems:
            logger.info("[STARTUP] No inactive ecosystems to activate")
            return results

        for ecosystem in ecosystems:
            validator = EcosystemReadinessValidator(self.db, ecosystem.id)
            report = validator.validate(strict=StartupConfig.ECOSYSTEM_READINESS_STRICT)

            passed = [c.name for c in report.checks if c.passed]
            failed = [c.name for c in report.checks if not c.passed]

            if report.ready:
                ecosystem.is_active = True
                results[ecosystem.slug] = EcosystemActivationResult(
                    slug=ecosystem.slug,
                    activated=True,
                    checks_passed=passed,
                    checks_failed=failed,
                )
                logger.info(f"[STARTUP] Activated ecosystem '{ecosystem.slug}'")
            else:
                results[ecosystem.slug] = EcosystemActivationResult(
                    slug=ecosystem.slug,
                    activated=False,
                    checks_passed=passed,
                    checks_failed=failed,
                    reason=f"Failed readiness checks: {failed}",
                )
                logger.warning(
                    f"[STARTUP] Ecosystem '{ecosystem.slug}' NOT activated - "
                    f"failed: {failed}"
                )

                # Create degradation state if configured
                if StartupConfig.CREATE_DEGRADATION_ON_FAILURE:
                    self._create_degradation_state(ecosystem, report.to_dict())

        self.db.commit()
        return results

    def _create_degradation_state(self, ecosystem: Ecosystem, report: Dict[str, Any]):
        """Create degradation state for failed ecosystem activation."""
        existing = self.db.query(DegradationState).filter(
            DegradationState.scope == f"ecosystem:{ecosystem.id}",
            DegradationState.status != "healthy"
        ).first()

        if not existing:
            state = DegradationState(
                scope=f"ecosystem:{ecosystem.id}",
                entity_id=ecosystem.id,
                status="disabled",
                reason=f"Failed startup readiness checks: {report.get('failed_checks', [])}",
                triggered_by="startup_orchestrator"
            )
            self.db.add(state)
            logger.info(f"[STARTUP] Created degradation state for '{ecosystem.slug}'")

    def _schedule_functional_test(self) -> bool:
        """Schedule post-startup functional test."""
        try:
            from modules.seed_system_readiness_check import seed_system_readiness_check_task

            # Schedule the test with a delay
            delay_seconds = StartupConfig.FUNCTIONAL_TEST_DELAY_SECONDS

            # Use Celery to schedule the task
            from modules.celery_app import celery_app

            celery_app.send_task(
                "modules.tasks.seeding_tasks.run_functional_test",
                countdown=delay_seconds,
            )

            logger.info(
                f"[STARTUP] Functional test scheduled to run in {delay_seconds}s"
            )
            return True

        except Exception as e:
            logger.warning(f"[STARTUP] Could not schedule functional test: {e}")
            return False


async def run_startup_orchestration(db: Session) -> StartupResults:
    """
    Convenience function to run startup orchestration.

    Args:
        db: Database session

    Returns:
        StartupResults
    """
    orchestrator = StartupOrchestrator(db)
    return await orchestrator.run_startup_sequence()


def run_startup_orchestration_sync(db: Session) -> StartupResults:
    """
    Synchronous wrapper for startup orchestration.

    Args:
        db: Database session

    Returns:
        StartupResults
    """
    import asyncio

    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            # Already in async context
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as executor:
                future = executor.submit(
                    asyncio.run,
                    run_startup_orchestration(db)
                )
                return future.result(timeout=300)
        else:
            return loop.run_until_complete(run_startup_orchestration(db))
    except RuntimeError:
        return asyncio.run(run_startup_orchestration(db))
