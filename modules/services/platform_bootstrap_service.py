"""
Platform Bootstrap Service

Handles platform initialization in a scalable, step-based manner.
Designed to run inside Docker containers with direct database access.

Steps are idempotent and can be resumed if interrupted.
"""

import logging
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from modules.constants import ADMIN_AGENT_SLUG, ADMIN_ECOSYSTEM_SLUG

logger = logging.getLogger(__name__)


class BootstrapStep(str, Enum):
    """Bootstrap steps in execution order."""

    MIGRATIONS = "migrations"
    CORE_SEEDING = "core_seeding"
    ADMIN_USER = "admin_user"
    LLM_PROVIDER = "llm_provider"
    PLATFORM_SETTINGS = "platform_settings"
    INITIAL_CONTEXT = "initial_context"


@dataclass
class BootstrapConfig:
    """Configuration for platform bootstrap."""

    # Required
    admin_email: str
    llm_provider: str  # openai, anthropic, openrouter, google, ollama
    api_key: str

    # Optional
    admin_name: Optional[str] = None
    platform_name: str = "LaborForge"
    purpose: Optional[str] = None
    text_generation_model: Optional[str] = None

    # Execution options
    skip_migrations: bool = False
    skip_seeding: bool = False
    force_reseed: bool = False


@dataclass
class StepResult:
    """Result of a single bootstrap step."""

    step: BootstrapStep
    success: bool
    message: str
    details: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None


@dataclass
class BootstrapResult:
    """Result of the full bootstrap process."""

    success: bool
    steps_completed: List[StepResult]
    admin_user_id: Optional[int] = None
    admin_agent_id: Optional[int] = None
    redirect_url: Optional[str] = None
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for API response."""
        return {
            "success": self.success,
            "steps_completed": [
                {
                    "step": s.step.value,
                    "success": s.success,
                    "message": s.message,
                    "details": s.details,
                    "error": s.error,
                }
                for s in self.steps_completed
            ],
            "admin_user_id": self.admin_user_id,
            "admin_agent_id": self.admin_agent_id,
            "redirect_url": self.redirect_url,
            "error": self.error,
        }


class PlatformBootstrapService:
    """
    Service for bootstrapping the platform.

    Executes a series of idempotent steps to initialize the platform
    from a fresh state to fully operational.
    """

    def __init__(self, db: Session):
        self.db = db
        self._step_handlers: Dict[BootstrapStep, Callable] = {
            BootstrapStep.MIGRATIONS: self._run_migrations,
            BootstrapStep.CORE_SEEDING: self._run_core_seeding,
            BootstrapStep.ADMIN_USER: self._setup_admin_user,
            BootstrapStep.LLM_PROVIDER: self._configure_llm_provider,
            BootstrapStep.PLATFORM_SETTINGS: self._apply_platform_settings,
            BootstrapStep.INITIAL_CONTEXT: self._setup_initial_context,
        }

    def bootstrap(
        self,
        config: BootstrapConfig,
        progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> BootstrapResult:
        """
        Execute the full bootstrap process.

        Args:
            config: Bootstrap configuration with credentials and settings.

        Returns:
            BootstrapResult with success status and details.
        """
        results: List[StepResult] = []
        admin_user_id = None
        admin_agent_id = None

        # Determine which steps to run based on config and current state
        steps_to_run = self._determine_steps(config)

        if progress_callback:
            progress_callback(
                {
                    "event": "started",
                    "total_steps": len(steps_to_run),
                    "steps": [step.value for step in steps_to_run],
                }
            )

        for idx, step in enumerate(steps_to_run):
            logger.info(f"Bootstrap: Running step {step.value}")
            if progress_callback:
                progress_callback(
                    {
                        "event": "step_started",
                        "step": step.value,
                        "step_index": idx,
                        "total_steps": len(steps_to_run),
                    }
                )

            try:
                handler = self._step_handlers[step]
                result = handler(config)
                results.append(result)
                if progress_callback:
                    progress_callback(
                        {
                            "event": "step_completed",
                            "step": step.value,
                            "step_index": idx,
                            "total_steps": len(steps_to_run),
                            "success": result.success,
                            "message": result.message,
                            "error": result.error,
                            "details": result.details,
                        }
                    )

                # Extract IDs from results
                if step == BootstrapStep.ADMIN_USER and result.success:
                    admin_user_id = result.details.get("user_id")
                if step == BootstrapStep.CORE_SEEDING and result.success:
                    admin_agent_id = result.details.get("admin_agent_id")

                if not result.success:
                    logger.error(f"Bootstrap step {step.value} failed: {result.error}")
                    if progress_callback:
                        progress_callback(
                            {
                                "event": "failed",
                                "step": step.value,
                                "step_index": idx,
                                "total_steps": len(steps_to_run),
                                "error": result.error,
                            }
                        )
                    return BootstrapResult(
                        success=False,
                        steps_completed=results,
                        error=f"Step {step.value} failed: {result.error}",
                    )

            except Exception as e:
                logger.exception(f"Bootstrap step {step.value} raised exception")
                results.append(
                    StepResult(
                        step=step,
                        success=False,
                        message=f"Step failed with exception",
                        error=str(e),
                    )
                )
                if progress_callback:
                    progress_callback(
                        {
                            "event": "failed",
                            "step": step.value,
                            "step_index": idx,
                            "total_steps": len(steps_to_run),
                            "error": str(e),
                        }
                    )
                return BootstrapResult(
                    success=False,
                    steps_completed=results,
                    error=f"Step {step.value} failed: {str(e)}",
                )

        # Get admin agent ID if not already found
        if not admin_agent_id:
            admin_agent_id = self._get_admin_agent_id()

        # Build redirect URL
        redirect_url = None
        if admin_agent_id:
            import os

            env = (os.getenv("ENVIRONMENT") or "").strip().lower()
            if env in ("development", "dev", "local"):
                redirect_url = "/discover/agents/admin?guest_visibility=private"
            else:
                redirect_url = f"/ecosystem/admin/chat?agent={admin_agent_id}"

        final_result = BootstrapResult(
            success=True,
            steps_completed=results,
            admin_user_id=admin_user_id,
            admin_agent_id=admin_agent_id,
            redirect_url=redirect_url,
        )
        if progress_callback:
            progress_callback(
                {
                    "event": "completed",
                    "total_steps": len(steps_to_run),
                    "redirect_url": redirect_url,
                    "admin_user_id": admin_user_id,
                    "admin_agent_id": admin_agent_id,
                }
            )
        return final_result

    def _determine_steps(self, config: BootstrapConfig) -> List[BootstrapStep]:
        """Determine which steps need to run based on config and current state."""
        steps = []

        if not config.skip_migrations:
            steps.append(BootstrapStep.MIGRATIONS)

        if not config.skip_seeding:
            steps.append(BootstrapStep.CORE_SEEDING)

        # Always run these
        steps.append(BootstrapStep.ADMIN_USER)
        steps.append(BootstrapStep.LLM_PROVIDER)
        steps.append(BootstrapStep.PLATFORM_SETTINGS)

        steps.append(BootstrapStep.INITIAL_CONTEXT)

        return steps

    def _normalize_llm_inputs(self, config: BootstrapConfig) -> Tuple[str, Optional[str]]:
        """Normalize provider and model inputs for consistent storage."""
        from modules.services.model_name_parser import ModelNameParser

        provider = (config.llm_provider or "").strip().lower()
        if not provider:
            raise ValueError("LLM provider is required")
        if provider == "google":
            provider = "gemini"

        model_value = config.text_generation_model
        if model_value is not None:
            model_value = model_value.strip()

        if model_value:
            parsed_provider, parsed_model = ModelNameParser.parse_provider_model(model_value)
            if parsed_provider:
                parsed_provider = parsed_provider.strip().lower()
                if parsed_provider == "google":
                    parsed_provider = "gemini"
                if parsed_provider != provider:
                    raise ValueError("Default text model provider does not match selected provider")
                model_value = parsed_model
            model_value = (model_value or "").strip()
            if not model_value:
                raise ValueError("Default text model is required")

        return provider, model_value

    def _run_migrations(self, config: BootstrapConfig) -> StepResult:
        """Run database migrations using Alembic."""
        try:
            from alembic import command
            from alembic.config import Config as AlembicConfig
            from pathlib import Path

            # Find alembic.ini
            project_root = Path(__file__).parent.parent.parent
            alembic_ini = project_root / "alembic.ini"

            if not alembic_ini.exists():
                return StepResult(
                    step=BootstrapStep.MIGRATIONS,
                    success=False,
                    message="Alembic configuration not found",
                    error=f"alembic.ini not found at {alembic_ini}",
                )

            alembic_cfg = AlembicConfig(str(alembic_ini))

            # Run upgrade to head
            command.upgrade(alembic_cfg, "head")

            return StepResult(
                step=BootstrapStep.MIGRATIONS,
                success=True,
                message="Database migrations completed",
                details={"action": "upgrade_to_head"},
            )

        except Exception as e:
            return StepResult(
                step=BootstrapStep.MIGRATIONS,
                success=False,
                message="Migration failed",
                error=str(e),
            )

    def _run_core_seeding(self, config: BootstrapConfig) -> StepResult:
        """Run core database seeding using direct module calls."""
        try:
            from modules.models import Ecosystem, Agent

            # Check if already seeded
            existing_admin = self.db.query(Ecosystem).filter_by(slug=ADMIN_ECOSYSTEM_SLUG).first()

            if existing_admin and not config.force_reseed:
                # Already seeded, get admin agent
                admin_agent = self.db.query(Agent).filter_by(
                    ecosystem_id=existing_admin.id, slug=ADMIN_AGENT_SLUG
                ).first()

                return StepResult(
                    step=BootstrapStep.CORE_SEEDING,
                    success=True,
                    message="Database already seeded",
                    details={
                        "action": "skipped_existing",
                        "admin_ecosystem_id": existing_admin.id,
                        "admin_agent_id": admin_agent.id if admin_agent else None,
                    },
                )

            # CRITICAL: Create api_keys.yaml before seeding (seeder requires it)
            # This writes the user's API key to the config file
            logger.info("Creating api_keys.yaml for seeding...")
            if not self._write_api_keys_yaml(config):
                return StepResult(
                    step=BootstrapStep.CORE_SEEDING,
                    success=False,
                    message="Failed to create api_keys.yaml",
                    error="Could not write API key configuration file",
                )

            # Run seeding using direct module calls (we're inside the container)
            # This mirrors what the installer's seed command does via docker exec

            # Step 1: Seed package/YAML data via the same contract-aware entry
            # as ``lf reset`` / run_seed.py (FIRST_RUN_ONBOARDING P1 #4).
            logger.info("Running contract-aware package/YAML seeding...")
            from modules.seeding.contract_aware_yaml_seed import run_contract_aware_yaml_seed

            import_result, seed_contract = run_contract_aware_yaml_seed(self.db)
            logger.info(
                "YAML seed complete (profile=%s ecosystems=%s)",
                seed_contract.profile,
                seed_contract.ecosystem_slugs or "all",
            )

            # Check for critical errors in import
            errors = import_result.get("errors", [])
            if errors and any("critical" in str(e).lower() for e in errors):
                return StepResult(
                    step=BootstrapStep.CORE_SEEDING,
                    success=False,
                    message="Data import failed with critical errors",
                    error="; ".join(str(e) for e in errors[:3]),
                    details=import_result,
                )

            # Verify ecosystems were created
            ecosystems_created = import_result.get("ecosystems", [])
            if not ecosystems_created:
                # Check if they already exist (idempotent)
                existing = self.db.query(Ecosystem).count()
                if existing == 0:
                    return StepResult(
                        step=BootstrapStep.CORE_SEEDING,
                        success=False,
                        message="No ecosystems created during import",
                        error="Data import completed but no ecosystems were created",
                        details=import_result,
                    )

            # Step 2: Import API keys from config file
            logger.info("Importing API keys...")
            try:
                from modules.import_api_keys import import_api_keys_from_config
                import_api_keys_from_config()
            except Exception as e:
                logger.warning(f"API keys import warning (non-fatal): {e}")

            # Step 3: Seed scheduled tasks
            logger.info("Seeding scheduled tasks...")
            try:
                from modules.seed_complete_database import seed_scheduled_tasks
                seed_scheduled_tasks(self.db)
            except Exception as e:
                logger.warning(f"Scheduled tasks seeding warning (non-fatal): {e}")

            # Step 3b: Seed platform-scope commitments from
            # imports/packages/platform/system/platform_commitments.yaml.
            # Declarative platform-wide commitments (ethics escalation
            # channel, endangered-persons protocol, etc.) — the
            # auto-match sweep resolves agent conditions referencing
            # these on its next 15-min pass. Idempotent; file absence
            # is non-fatal.
            logger.info("Seeding platform commitments...")
            try:
                from modules.services.commitment_seeder_service import (
                    seed_platform_commitments,
                )
                commit_report = seed_platform_commitments(self.db)
                logger.info("Platform commitments seed: %s", commit_report)
            except Exception as e:
                logger.warning(f"Platform commitments seeding warning (non-fatal): {e}")

            # Step 4: Seed MCP definitions and instances
            #
            # Granting order matters:
            #   1. Definitions exist (canonical metadata)
            #   2. Platform instances exist (so we have something to grant against)
            #   3. Admin gets full direct-instance access (no capability matching)
            #   4. Tenant agents get instance access via capability-tag match
            #
            # We deliberately use `seed_all_agents_mcp_permissions_via_capabilities`
            # rather than the older `seed_all_agents_mcp_permissions` here:
            # the older function joined through `mcp_discovered_tools`, but the
            # MCP server containers haven't completed their `tools/list` handshake
            # by this point in bootstrap, so that table is empty and the function
            # silently created zero perms for every tenant agent. Result on every
            # prior reset: only Admin had MCP perms, every other agent was
            # silently un-permissioned. See the capability-based function's
            # docstring for the full design.
            logger.info("Seeding MCP integration...")
            try:
                from modules.seed_complete_database import (
                    seed_mcp_definitions,
                    seed_platform_mcp_instances,
                    seed_admin_agent_mcp_permissions,
                    seed_all_agents_mcp_permissions_via_capabilities,
                )
                seed_mcp_definitions(self.db)
                seed_platform_mcp_instances(self.db)
                seed_admin_agent_mcp_permissions(self.db)
                seed_all_agents_mcp_permissions_via_capabilities(self.db)
            except Exception as e:
                logger.warning(f"MCP seeding warning (non-fatal): {e}")

            # Step 4-verify: Post-seed verification.
            #
            # The MCP seed step above is wrapped in try/except that logs as
            # "non-fatal." When `seed_all_agents_mcp_permissions_via_capabilities`
            # raised mid-way (observed live in May 2026), the warning landed
            # silently and the platform came up with only the admin agent
            # having any MCP permission rows — 62 of 63 agents could not call
            # any MCP tool, and brave/tavily/etc got zero use across a full
            # reset cycle.
            #
            # This verifier reads the actual table state (not the seed
            # function's return value, which is unreliable when the function
            # partially-completed) and writes DegradationState rows at the
            # right cascade scope:
            #   * per-agent for agents with zero perms (agent.missing_tool_access)
            #   * per-ecosystem when broken-agent rate >= 25% (existing
            #     ecosystem.agent_degradation_rate)
            #   * platform when admin ecosystem is flagged (existing
            #     _promote_admin_stopper_to_platform helper handles this) or
            #     >= 25% of ecosystems are flagged
            # `/status` integrity surfaces these via `degradation.active_states`
            # automatically — no new integrity check needed.
            try:
                from modules.services.bootstrap_verification import verify_all
                verify_result = verify_all(self.db)
                self.db.commit()
                logger.info("Bootstrap post-seed verification: %s", verify_result)
            except Exception as e:
                logger.warning(f"Bootstrap verification warning (non-fatal): {e}")

            # Step 4b: Seed organizational roles
            logger.info("Seeding organizational roles...")
            try:
                from modules.services.degradation_action_service import (
                    reconcile_orphaned_deactivated_ecosystems,
                    reconcile_orphaned_degradation_activity_pauses,
                    reconcile_pause_only_ecosystem_degradations,
                )
                from modules.seed_teams import seed_teams
                from modules.seed_org_roles import seed_org_roles
                from modules.yaml_seeder import YAMLSeeder

                seed_teams(self.db, include_job_assignments=False)
                seed_org_roles(self.db)
                affiliation_seeder = YAMLSeeder(Path("imports"))
                affiliation_seeder.db.close()
                affiliation_seeder.db = self.db
                affiliation_result = affiliation_seeder.apply_seeded_user_affiliations_from_config()
                logger.info(
                    "Reapplied seeded user affiliations after org-role bootstrap: %s membership roles, %s org assignments, %s team memberships",
                    affiliation_result.get("membership_roles_applied", 0),
                    affiliation_result.get("org_role_assignments_applied", 0),
                    affiliation_result.get("team_memberships_applied", 0),
                )
                degradation_repair = reconcile_pause_only_ecosystem_degradations(self.db)
                logger.info(
                    "Reconciled pause-only degradation states: %s tracked, %s normalized, %s ecosystems reactivated, %s pauses written, %s agents re-enabled",
                    degradation_repair.get("tracked_states", 0),
                    degradation_repair.get("states_normalized", 0),
                    degradation_repair.get("ecosystems_reactivated", 0),
                    degradation_repair.get("pauses_written", 0),
                    degradation_repair.get("agents_reenabled", 0),
                )
                orphan_sweep = reconcile_orphaned_degradation_activity_pauses(self.db)
                logger.info(
                    "Swept orphaned degradation activity pauses: %s candidates, %s cleared, %s preserved",
                    orphan_sweep.get("candidate_ecosystems", 0),
                    orphan_sweep.get("pauses_cleared", 0),
                    orphan_sweep.get("pauses_preserved", 0),
                )
                deactivation_sweep = reconcile_orphaned_deactivated_ecosystems(self.db)
                logger.info(
                    "Swept orphaned-deactivated ecosystems: %s candidates, %s reactivated, %s skipped (active=%s, intentional=%s, no-history=%s)",
                    deactivation_sweep.get("candidate_ecosystems", 0),
                    deactivation_sweep.get("ecosystems_reactivated", 0),
                    deactivation_sweep.get("skipped_active_degradation", 0)
                    + deactivation_sweep.get("skipped_intentional", 0)
                    + deactivation_sweep.get("skipped_no_degradation_history", 0),
                    deactivation_sweep.get("skipped_active_degradation", 0),
                    deactivation_sweep.get("skipped_intentional", 0),
                    deactivation_sweep.get("skipped_no_degradation_history", 0),
                )
            except Exception as e:
                logger.warning(f"Org roles seeding warning (non-fatal): {e}")

            # Step 5: Seed OAuth2 clients
            logger.info("Seeding OAuth2 clients...")
            try:
                from modules.seed_complete_database import seed_oauth2_clients
                seed_oauth2_clients(self.db)
            except Exception as e:
                logger.warning(f"OAuth2 seeding warning (non-fatal): {e}")

            # Step 6: Seed SSO providers
            logger.info("Seeding SSO providers...")
            try:
                from modules.seed_complete_database import seed_sso_providers
                seed_sso_providers(self.db)
            except Exception as e:
                logger.warning(f"SSO providers seeding warning (non-fatal): {e}")

            # Step 6b: Seed Google Analytics configuration
            logger.info("Seeding Google Analytics configuration...")
            try:
                from modules.seed_gcp_analytics import seed_gcp_analytics
                seed_gcp_analytics(self.db)
            except Exception as e:
                logger.warning(f"Google Analytics seeding warning (non-fatal): {e}")

            # Step 7: Seed visualizer presets
            logger.info("Seeding visualizer presets...")
            try:
                from modules.visualizer_seeder import seed_visualizer_presets
                seed_visualizer_presets(self.db)
            except Exception as e:
                logger.warning(f"Visualizer presets seeding warning (non-fatal): {e}")

            # Commit and refresh
            self.db.commit()
            self.db.expire_all()

            # Get created entities
            admin_eco = self.db.query(Ecosystem).filter_by(slug=ADMIN_ECOSYSTEM_SLUG).first()
            admin_agent_id = None
            if admin_eco:
                admin_agent = self.db.query(Agent).filter_by(
                    ecosystem_id=admin_eco.id, slug=ADMIN_AGENT_SLUG
                ).first()
                admin_agent_id = admin_agent.id if admin_agent else None

            ecosystem_count = self.db.query(Ecosystem).count()
            agent_count = self.db.query(Agent).count()

            return StepResult(
                step=BootstrapStep.CORE_SEEDING,
                success=True,
                message="Database seeding completed",
                details={
                    "action": "seeded",
                    "admin_ecosystem_id": admin_eco.id if admin_eco else None,
                    "admin_agent_id": admin_agent_id,
                    "ecosystem_count": ecosystem_count,
                    "agent_count": agent_count,
                    "import_result": import_result,
                },
            )

        except Exception as e:
            logger.exception("Core seeding failed")
            self.db.rollback()
            return StepResult(
                step=BootstrapStep.CORE_SEEDING,
                success=False,
                message="Seeding failed",
                error=str(e),
            )

    def _setup_admin_user(self, config: BootstrapConfig) -> StepResult:
        """Create or update the admin user."""
        try:
            from modules.models import User, Ecosystem, UserEcosystemMembership

            # Get admin ecosystem
            admin_eco = self.db.query(Ecosystem).filter_by(slug=ADMIN_ECOSYSTEM_SLUG).first()
            if not admin_eco:
                return StepResult(
                    step=BootstrapStep.ADMIN_USER,
                    success=False,
                    message="Admin ecosystem not found",
                    error="Run core seeding first",
                )

            # Check if user exists
            user = self.db.query(User).filter_by(email=config.admin_email).first()

            if user:
                # Update existing user
                if config.admin_name:
                    user.display_name = config.admin_name
                user.is_superuser = True
                user.is_active = True
                action = "updated"
            else:
                # Create new user
                user = User(
                    email=config.admin_email,
                    display_name=config.admin_name or config.admin_email.split("@")[0],
                    is_superuser=True,
                    is_active=True,
                )
                self.db.add(user)
                self.db.flush()  # Get user ID
                action = "created"

            # Ensure membership in admin ecosystem
            membership = self.db.query(UserEcosystemMembership).filter_by(
                user_id=user.id, ecosystem_id=admin_eco.id
            ).first()

            if not membership:
                membership = UserEcosystemMembership(
                    user_id=user.id,
                    ecosystem_id=admin_eco.id,
                    role="owner",
                )
                self.db.add(membership)

            self.db.commit()

            return StepResult(
                step=BootstrapStep.ADMIN_USER,
                success=True,
                message=f"Admin user {action}",
                details={
                    "action": action,
                    "user_id": user.id,
                    "email": user.email,
                },
            )

        except Exception as e:
            self.db.rollback()
            return StepResult(
                step=BootstrapStep.ADMIN_USER,
                success=False,
                message="Failed to setup admin user",
                error=str(e),
            )

    def _configure_llm_provider(self, config: BootstrapConfig) -> StepResult:
        """Configure the LLM provider with API key."""
        try:
            from modules.models import Ecosystem
            from modules.services.credential_service import UnifiedCredentialService
            from sqlalchemy.orm.attributes import flag_modified

            try:
                normalized_provider, normalized_model = self._normalize_llm_inputs(config)
            except Exception as exc:
                return StepResult(
                    step=BootstrapStep.LLM_PROVIDER,
                    success=False,
                    message="Invalid provider or model selection",
                    error=str(exc),
                )

            config.llm_provider = normalized_provider
            config.text_generation_model = normalized_model

            # Get admin ecosystem
            admin_eco = self.db.query(Ecosystem).filter_by(slug=ADMIN_ECOSYSTEM_SLUG).first()
            if not admin_eco:
                return StepResult(
                    step=BootstrapStep.LLM_PROVIDER,
                    success=False,
                    message="Admin ecosystem not found",
                    error="Run core seeding first",
                )

            credential_service = UnifiedCredentialService(self.db, admin_eco.id)
            existing_creds = credential_service.get_provider_credentials(config.llm_provider)
            action = "updated" if existing_creds.is_configured else "created"
            if not credential_service.set_provider_api_key(
                config.llm_provider,
                config.api_key,
            ):
                return StepResult(
                    step=BootstrapStep.LLM_PROVIDER,
                    success=False,
                    message="Failed to configure LLM provider credentials",
                    error=f"Could not store credentials for {config.llm_provider}",
                )

            # Also update ecosystem's default provider settings
            if not admin_eco.settings:
                admin_eco.settings = {}

            admin_eco.settings["default_llm_provider"] = config.llm_provider
            if config.text_generation_model:
                admin_eco.settings["default_llm_model"] = config.text_generation_model

                model_config = admin_eco.settings.get("model_config", {})
                if not isinstance(model_config, dict):
                    model_config = {}
                model_config["text_generation"] = {
                    "provider": config.llm_provider,
                    "model": config.text_generation_model,
                }
                admin_eco.settings["model_config"] = model_config

                capability_models = admin_eco.settings.get("capability_models", {})
                if not isinstance(capability_models, dict):
                    capability_models = {}
                capability_models["text_generation"] = f"{config.llm_provider}:{config.text_generation_model}"
                admin_eco.settings["capability_models"] = capability_models

            # Update admin agent to match selected default model (if present)
            if config.text_generation_model:
                from modules.models import Agent

                admin_agent = self.db.query(Agent).filter_by(
                    ecosystem_id=admin_eco.id, slug=ADMIN_AGENT_SLUG
                ).first()
                if admin_agent:
                    admin_agent.provider = config.llm_provider
                    admin_agent.model = config.text_generation_model

            flag_modified(admin_eco, "settings")
            self.db.commit()

            # Also write to api_keys.yaml for seeding consistency
            self._write_api_keys_yaml(config)

            return StepResult(
                step=BootstrapStep.LLM_PROVIDER,
                success=True,
                message=f"LLM provider {action}",
                details={
                    "action": action,
                    "provider": config.llm_provider,
                    "default_model": config.text_generation_model,
                },
            )

        except Exception as e:
            self.db.rollback()
            return StepResult(
                step=BootstrapStep.LLM_PROVIDER,
                success=False,
                message="Failed to configure LLM provider",
                error=str(e),
            )

    def _apply_platform_settings(self, config: BootstrapConfig) -> StepResult:
        """Apply platform-wide settings."""
        try:
            from modules.models import Ecosystem
            from sqlalchemy.orm.attributes import flag_modified

            # Update admin ecosystem with platform name
            admin_eco = self.db.query(Ecosystem).filter_by(slug=ADMIN_ECOSYSTEM_SLUG).first()
            if not admin_eco:
                return StepResult(
                    step=BootstrapStep.PLATFORM_SETTINGS,
                    success=False,
                    message="Admin ecosystem not found",
                    error="Run core seeding first",
                )

            if not admin_eco.settings:
                admin_eco.settings = {}

            admin_eco.settings["platform_name"] = config.platform_name
            flag_modified(admin_eco, "settings")

            # Also update the main brand ecosystem if it exists
            main_eco = self.db.query(Ecosystem).filter_by(slug="brand").first()
            if main_eco:
                if not main_eco.settings:
                    main_eco.settings = {}
                main_eco.settings["platform_name"] = config.platform_name
                flag_modified(main_eco, "settings")

            self.db.commit()

            return StepResult(
                step=BootstrapStep.PLATFORM_SETTINGS,
                success=True,
                message="Platform settings applied",
                details={"platform_name": config.platform_name},
            )

        except Exception as e:
            self.db.rollback()
            return StepResult(
                step=BootstrapStep.PLATFORM_SETTINGS,
                success=False,
                message="Failed to apply platform settings",
                error=str(e),
            )

    def _setup_initial_context(self, config: BootstrapConfig) -> StepResult:
        """Set up initial context for Admin Agent conversation."""
        try:
            from modules.models import Ecosystem, Agent

            # Get admin ecosystem and agent
            admin_eco = self.db.query(Ecosystem).filter_by(slug=ADMIN_ECOSYSTEM_SLUG).first()
            if not admin_eco:
                return StepResult(
                    step=BootstrapStep.INITIAL_CONTEXT,
                    success=False,
                    message="Admin ecosystem not found",
                    error="Run core seeding first",
                )

            admin_agent = self.db.query(Agent).filter_by(
                ecosystem_id=admin_eco.id, slug=ADMIN_AGENT_SLUG
            ).first()

            if not admin_agent:
                return StepResult(
                    step=BootstrapStep.INITIAL_CONTEXT,
                    success=False,
                    message="Admin agent not found",
                    error="Run core seeding first",
                )

            # Store purpose in agent's context for first conversation
            if not admin_agent.settings:
                admin_agent.settings = {}

            admin_agent.settings["bootstrap_context"] = {
                "purpose": config.purpose,
                "admin_email": config.admin_email,
                "admin_name": config.admin_name,
                "platform_name": config.platform_name,
                "llm_provider": config.llm_provider,
                "text_generation_model": config.text_generation_model,
            }

            from sqlalchemy.orm.attributes import flag_modified
            flag_modified(admin_agent, "settings")
            self.db.commit()

            return StepResult(
                step=BootstrapStep.INITIAL_CONTEXT,
                success=True,
                message="Initial context saved for Admin Agent",
                details={
                    "purpose": config.purpose[:100] + "..." if config.purpose and len(config.purpose) > 100 else config.purpose,
                },
            )

        except Exception as e:
            self.db.rollback()
            return StepResult(
                step=BootstrapStep.INITIAL_CONTEXT,
                success=False,
                message="Failed to setup initial context",
                error=str(e),
            )

    def _get_admin_agent_id(self) -> Optional[int]:
        """Get the admin agent ID."""
        try:
            from modules.models import Ecosystem, Agent

            admin_eco = self.db.query(Ecosystem).filter_by(slug=ADMIN_ECOSYSTEM_SLUG).first()
            if admin_eco:
                admin_agent = self.db.query(Agent).filter_by(
                    ecosystem_id=admin_eco.id, slug=ADMIN_AGENT_SLUG
                ).first()
                if admin_agent:
                    return admin_agent.id
        except Exception:
            pass
        return None

    def _write_api_keys_yaml(self, config: BootstrapConfig) -> bool:
        """Write API key to config/api_keys.yaml for consistency."""
        try:
            import yaml
            from pathlib import Path

            project_root = Path(__file__).parent.parent.parent
            config_dir = project_root / "config"
            api_keys_file = config_dir / "api_keys.yaml"
            template_file = config_dir / "api_keys_template.yaml"

            # Load existing or template
            if api_keys_file.exists():
                with open(api_keys_file, "r") as f:
                    yaml_config = yaml.safe_load(f) or {}
            elif template_file.exists():
                with open(template_file, "r") as f:
                    yaml_config = yaml.safe_load(f) or {}
            else:
                yaml_config = {}

            provider_payload = {"api_key": config.api_key}
            if config.llm_provider == "ollama":
                provider_payload = {"base_url": "http://host.docker.internal:11434"}
            if config.text_generation_model:
                provider_payload["default_model"] = config.text_generation_model

            yaml_config[config.llm_provider] = provider_payload

            # Write
            config_dir.mkdir(parents=True, exist_ok=True)
            with open(api_keys_file, "w") as f:
                yaml.dump(yaml_config, f, default_flow_style=False)

            return True

        except Exception as e:
            logger.warning(f"Failed to write api_keys.yaml: {e}")
            return False
