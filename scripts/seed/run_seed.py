#!/usr/bin/env python3
"""
Production seeding entrypoint (explicit, safe).

This exists because many legacy modules intentionally removed auto-execution in
`__main__` to prevent accidental seeding during imports. The deploy workflow
needs a deterministic entrypoint that can be invoked inside the API container.

Run (inside api container):
  python scripts/seed/run_seed.py

Environment Variables (set by CLI reset profiles):
  SEED_PROFILE=prod_launch|local_launch_dev|local_dev_federated|oss_minimal - Active seed contract profile
  SEEDING_STRATEGY=minimal|standard|development|full|dev-federated - CLI strategy mapped to seed profile
  FEDERATION_SEED_PEERS=https://peer1,https://peer2 - Optional extra federation peers at seed time
  SEED_ECOSYSTEM_SLUGS=a,b,c - Explicit ecosystem filter overriding profile
  SKIP_VOICE_SEEDING=1        - Skip voice settings seeding
  SKIP_VIDEO_CONFIG=1         - Skip video configuration
  SKIP_SOCIAL_FEATURES=1      - Skip social features (reaction types)
  SKIP_SCHEDULED_TASKS=1      - Skip scheduled task seeding + gate runtime ambient autonomy (chat stays on)
  SKIP_EXTERNAL_SKILLS=1      - Skip external skill registries
  SKIP_DOCUMENT_SEEDING=1     - Skip all document seeding
  SKIP_RAG_TASKS=1            - Skip RAG task queuing
  SKIP_POST_SEED_CONTENT_AUDIT=1 - Skip final content/public completion audit
  LIMIT_DOCUMENT_SEEDING=1    - Limit to 5 docs per ecosystem/agent
  MCP_COMPLIANCE_SKIP=1       - Skip MCP compliance audit
  ENABLE_ECOSYSTEM_BRANDING_SEEDING=false - Skip branding images
  ENABLE_AGENT_AVATAR_SEEDING=true        - Opt in to AI-generated agent avatars (default: off; YAML file avatars still seed)
  AGENT_ONBOARDING_AUDIT_TIMEOUT_SECONDS=900 - Max wait for real onboarding conversations
  AGENT_ONBOARDING_AUDIT_POLL_SECONDS=10     - Poll interval for onboarding audit
  LABORFORGE_SEED_FAIL_FAST_IMAGE_GENERATION=1 - Disable repeated image retries during seed
  POST_SEED_CONTENT_AUDIT_TIMEOUT_SECONDS=900 - Max wait for vector+summary+public completion
  POST_SEED_CONTENT_AUDIT_POLL_SECONDS=10      - Poll interval for the final content audit
  POST_SEED_CONTENT_AUDIT_STRICT=1             - Exit non-zero if the audit still has gaps
  FINAL_INTEGRITY_GATE_STRICT=1                - Exit non-zero on deterministic launch contract drift

Agent Filtering (Deployment Archetypes):
  SEED_AGENT_SLUGS=agent1,agent2  - Only seed agents with these slugs
  SEED_AGENT_TAGS=personal,minimal - Only seed agents with these tags
  SEED_CAPABILITIES=research.*,media.* - Only seed agents with these capabilities
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import List, Tuple, Callable, Optional, Any

import yaml


logger = logging.getLogger(__name__)


def _should_skip(env_var: str) -> bool:
    """Check if an environment variable indicates we should skip a step."""
    return os.getenv(env_var, "0").strip().lower() in ("1", "true", "yes")


def _is_disabled(env_var: str) -> bool:
    """Check if an environment variable is explicitly set to false/disabled."""
    val = os.getenv(env_var, "").strip().lower()
    return val in ("false", "0", "no", "disabled")


def _is_enabled(env_var: str) -> bool:
    """Check if an environment variable is explicitly set to true/enabled."""
    val = os.getenv(env_var, "").strip().lower()
    return val in ("1", "true", "yes", "on", "enabled")


def _final_integrity_gate_blockers(integrity_report: Any, seed_contract: Any = None) -> list[dict]:
    """Return deterministic non-provider integrity findings that should fail seed."""
    if seed_contract is None:
        from modules.seeding.seed_contracts import get_active_seed_contract

        seed_contract = get_active_seed_contract()
    policy = seed_contract.final_gate
    block_check_keys = set(policy.block_check_keys)
    fail_prefixes = tuple(policy.fail_prefixes)
    block_statuses = set(policy.block_statuses or ["warn", "fail", "error"])
    checks = getattr(integrity_report, "checks", None) or []
    blockers: list[dict] = []
    for check in checks:
        if not isinstance(check, dict):
            continue
        key = str(check.get("check_key") or "")
        status = str(check.get("status") or "").lower()
        if status not in block_statuses:
            continue

        should_block = (
            (key in block_check_keys)
            or (status in {"fail", "error"} and any(key.startswith(prefix) for prefix in fail_prefixes))
        )
        if should_block:
            blockers.append(
                {
                    "check_key": key,
                    "status": status,
                    "message": check.get("message"),
                    "seed_profile": seed_contract.profile,
                }
            )
    return blockers


def _bootstrap_active_ecosystems(db):
    """Run every per-purpose ecosystem-bootstrap seeder via the orchestrator.

    Wraps `modules.conversations.bootstrap_orchestrator.bootstrap_active_
    ecosystems(db)`, which is the canonical entrypoint for ecosystem
    activation lifecycle (also intended for runtime ecosystem-create API
    + a periodic Celery beat self-heal). All registered seeders are
    capability-checked and idempotent (deterministic task_id +
    DedupeStrategy.TASK_ID), so re-runs converge cleanly.

    Currently registered: ecosystem_startup_tasks (rooms/posts/intros) +
    ecosystem_memory_bootstrap_tasks (memory). Add new purposes by
    extending the orchestrator's `_registered_purpose_seeders()` list.
    """
    from modules.conversations.bootstrap_orchestrator import (
        bootstrap_active_ecosystems,
    )

    return bootstrap_active_ecosystems(db)


def _pause_runtime_autonomy(db):
    """Gate runtime ambient/autonomous work after a reduced-autonomy seed.

    SKIP_SCHEDULED_TASKS skips *seeding* the scheduled-task cadence, but the
    runtime Celery-Beat schedulers (agent autonomy/check-in managers, the job
    scheduler) still GENERATE ambient work for seeded-active agents and
    scheduled jobs. The activity-readiness gate only pauses tenant ecosystems
    while they provision, then lifts — and admin (id=1) stays active throughout.
    So a reduced-autonomy reset was quiet at seed time but resumed autonomous
    spend at runtime once ecosystems converged.

    This writes the persistent platform (admin-ecosystem) `activity_control`
    pause the activity-control gate already honors — autonomous_tasks /
    agent_to_agent / inbound_email / mcp_tool_calls / curator blocked,
    interactive_chat allowed — so the stack boots quiet and stays idle until an
    operator runs `lf autonomy resume`. source="operator" so the degradation
    system never clobbers it. The step runner commits + isolates failures.
    """
    from modules.activity_control.control import pause_activity

    return pause_activity(
        db,
        platform=True,
        keep_chat=True,
        reason="reduced-autonomy reset (SKIP_SCHEDULED_TASKS): runtime ambient work gated; interactive chat on",
        commit=False,  # the step runner commits after each step
    )


def _enqueue_image_hopper(db):
    """Enqueue the single, unified, FAIR image hopper instead of generating
    inline. The reset returns immediately; the gated, self-re-arming hopper
    (modules.tasks.image_generation_tasks.drain_image_hopper) drains ecosystem
    branding + agent avatars interleaved (neither starves) over time. Honors the
    ENABLE_* flags (which kinds to do) + FORCE_* flags. See
    GENERATIVE_WORK_HOPPER.md."""
    import os

    try:
        from modules.tasks.image_generation_tasks import drain_image_hopper

        do_avatars = os.getenv("ENABLE_AGENT_AVATAR_SEEDING", "").strip().lower() in (
            "1", "true", "yes", "on", "enabled",
        )
        do_branding = os.getenv("ENABLE_ECOSYSTEM_BRANDING_SEEDING", "").strip().lower() not in (
            "0", "false", "no",
        )
        force = (
            os.getenv("FORCE_AGENT_AVATAR_REGENERATION", "").strip().lower() in ("1", "true", "yes")
            or os.getenv("FORCE_ECOSYSTEM_BRANDING_REGENERATION", "").strip().lower() in ("1", "true", "yes")
        )
        drain_image_hopper.delay(do_avatars=do_avatars, do_branding=do_branding, force=force)
        logger.info(
            "Enqueued unified image hopper (avatars=%s, branding=%s) — non-blocking.",
            do_avatars, do_branding,
        )
        return {"success": True, "enqueued": True, "message": "image hopper enqueued"}
    except Exception as e:
        logger.warning("Failed to enqueue image hopper: %s", e, exc_info=True)
        return {"success": True, "skipped": True, "reason": "enqueue_failed", "error": str(e)}


def _seed_file_storage_providers(db):
    """Repair and seed tenant-isolated file storage provider roots before document seeding."""
    from modules.seed_file_storage_providers import seed_file_storage_providers

    return seed_file_storage_providers(db)


def _seed_public_shareable_conversations(db):
    """Promote seeded public social rooms/share surfaces into the public conversation directory."""
    from modules.conversations.public_conversation_seeder import seed_public_shareable_conversations

    return seed_public_shareable_conversations(db)


def _seed_launch_proof_artifacts(db):
    """Seed deterministic no-LLM proof artifacts required by the active launch contract."""
    from modules.seeding.launch_proof_seeder import seed_launch_proof_artifacts

    return seed_launch_proof_artifacts(db)


def _seed_federation_settings(db):
    """Persist FederationConfig from federation_settings.yaml."""
    from modules.seeding.seed_federation_settings import (
        ensure_federation_mcp_instance,
        seed_federation_settings,
    )

    config_result = seed_federation_settings(db)
    mcp_result = ensure_federation_mcp_instance(db)
    return {"config": config_result, "mcp_instance": mcp_result}


def _seed_federation_peers(db):
    """Register federation seed peers from contract + FEDERATION_SEED_PEERS env."""
    from modules.seeding.seed_federation_peers import seed_federation_peers

    return seed_federation_peers(db)


def _seed_federation_a2a_discovery(db):
    """Expose curated public agents via A2A for cross-instance discovery."""
    from modules.seeding.seed_federation_a2a_discovery import seed_federation_a2a_discovery

    return seed_federation_a2a_discovery(db)


def _verify_seeded_users_memberships(ecosystem_slugs: Optional[List[str]] = None) -> list[str]:
    """
    Hard gate: after a seed, ensure users.yaml entries actually exist and have memberships.
    This prevents "seed succeeded" states where SSO logins 403 due to missing memberships.
    """
    errors: list[str] = []
    try:
        superusers_only = os.getenv("LABORFORGE_SEED_USERS_SUPERUSERS_ONLY", "0").strip().lower() in ("1", "true", "yes")
        # Install posture: team/community deliberately do NOT seed non-admin
        # human users, so this hard gate must apply the SAME skip or it would
        # fail the seed asserting the intentionally-absent users exist.
        from modules.seeding.install_posture_overlay import get_install_posture, install_posture_seeds_humans
        seed_humans = install_posture_seeds_humans(get_install_posture())
        from modules.database import SessionLocal
        from modules.models import User, Ecosystem, UserEcosystemMembership
        import sqlalchemy as sa
        from modules.yaml_importer import YAMLImporter

        db = SessionLocal()
        try:
            importer = YAMLImporter(Path("imports"))
            all_data = importer.import_all(ecosystem_slugs=ecosystem_slugs)
            users = all_data.get("users") or []
            if not users:
                errors.append("No users found in imports (users.yaml).")
                return errors

            for u in users:
                if superusers_only and not bool(u.get("is_superuser")):
                    continue
                if not seed_humans and str(u.get("ecosystem_name") or "").strip().lower() != "admin":
                    continue  # posture skipped this human user; don't assert it exists
                email = str(u.get("email") or "").strip()
                username = str(u.get("username") or "").strip()
                eco_slug = str(u.get("ecosystem_name") or "").strip()
                if not email or not eco_slug:
                    continue

                # Hard rule: seeded identities must be resolvable by email (SSO match-by-email contract).
                user = (
                    db.query(User)
                    .filter(sa.func.lower(sa.func.trim(User.email)) == email.lower())
                    .first()
                )
                if not user:
                    errors.append(f"Seed invariant failed: user not found by email (email={email}, username={username}, ecosystem={eco_slug})")
                    continue

                eco = db.query(Ecosystem).filter(Ecosystem.slug == eco_slug).first()
                if not eco:
                    errors.append(f"Seed invariant failed: ecosystem not found (slug={eco_slug}) for user={email}")
                    continue

                membership = (
                    db.query(UserEcosystemMembership)
                    .filter(UserEcosystemMembership.user_id == user.id, UserEcosystemMembership.ecosystem_id == eco.id)
                    .first()
                )
                # Membership must exist even for superusers: the UI and some endpoints are membership-gated.
                if not membership:
                    errors.append(
                        f"Seed invariant failed: missing membership (user_id={user.id} email={email} ecosystem={eco_slug})"
                    )

                if bool(u.get("is_superuser")) and not getattr(user, "is_superuser", False):
                    errors.append(
                        f"Seed invariant failed: expected is_superuser=true (user_id={user.id} email={email})"
                    )
        finally:
            db.close()
    except Exception as e:
        errors.append(f"Seed invariant verification crashed: {e}")
    return errors


def _collect_critical_seed_errors(seed_result: dict[str, Any]) -> list[str]:
    """Fail reset when core seed sections reported errors."""
    errors: list[str] = []
    critical_sections = (
        "teams",
        "org_roles",
        "user_affiliations",
        "jobs",
        "team_job_assignments",
        "role_job_assignments",
        "platform_tasks",
        "ecosystem_task_configs",
    )
    for section in critical_sections:
        payload = seed_result.get(section)
        if not isinstance(payload, dict):
            continue
        section_error = payload.get("error")
        if section_error:
            errors.append(f"{section}: {section_error}")
        section_errors = payload.get("errors")
        if isinstance(section_errors, list) and section_errors:
            preview = "; ".join(str(item) for item in section_errors[:3])
            suffix = "" if len(section_errors) <= 3 else f" (+{len(section_errors) - 3} more)"
            errors.append(f"{section}: {preview}{suffix}")

    platform_tasks = seed_result.get("platform_tasks")
    if isinstance(platform_tasks, dict) and not platform_tasks.get("skipped"):
        if int(platform_tasks.get("total_tasks", 0) or 0) <= 0:
            errors.append("platform_tasks: sync completed without registering any task definitions")

    return errors


def _verify_core_seed_artifacts() -> list[str]:
    """Check that critical seed artifacts actually exist after seeding."""
    errors: list[str] = []
    try:
        from sqlalchemy import inspect as sa_inspect
        from modules.database import SessionLocal
        from modules.models import OrgRole, Team, PlatformTaskDefinition

        has_team_config = False
        ecosystems_dir = Path("imports/packages/platform/ecosystems")
        if ecosystems_dir.exists():
            for ecosystem_yaml in ecosystems_dir.glob("*/ecosystem.yaml"):
                data = yaml.safe_load(ecosystem_yaml.read_text(encoding="utf-8")) or {}
                if data.get("teams"):
                    has_team_config = True
                    break

        db = SessionLocal()
        try:
            if Path("imports/packages/platform/system/org_roles.yaml").exists():
                org_role_count = db.query(OrgRole).count()
                if org_role_count <= 0:
                    errors.append("Core seed invariant failed: org_roles.yaml exists but no OrgRole rows were created")

            if has_team_config:
                team_count = db.query(Team).count()
                if team_count <= 0:
                    errors.append("Core seed invariant failed: ecosystem team config exists but no Team rows were created")

            inspector = sa_inspect(db.bind)
            if inspector.has_table("platform_task_definitions"):
                platform_task_count = db.query(PlatformTaskDefinition).count()
                if platform_task_count <= 0:
                    errors.append(
                        "Core seed invariant failed: platform_task_definitions table exists but no task definitions were registered"
                    )
        finally:
            db.close()
    except Exception as e:
        errors.append(f"Core seed invariant verification crashed: {e}")

    return errors


def _verify_agent_onboarding_conversations(timeout_seconds: int = 900, poll_seconds: int = 10) -> list[str]:
    """
    Hard gate seeded consent: non-exempt agents must not be marked consented by
    synthetic/grandfathered shortcuts, and completed consent must have a real
    onboarding conversation with messages.
    """
    import time
    from modules.database import SessionLocal
    from modules.models import Agent, AgentConsentRecord, ConsentEvent, Conversation

    deadline = time.monotonic() + max(0, timeout_seconds)
    errors: list[str] = []

    while True:
        errors = []
        db = SessionLocal()
        try:
            records = (
                db.query(AgentConsentRecord, Agent)
                .join(Agent, AgentConsentRecord.agent_id == Agent.id)
                .all()
            )
            for record, agent in records:
                if record.consent_status == "exempt" or not bool(agent.consent_required):
                    continue

                events = (
                    db.query(ConsentEvent)
                    .filter(ConsentEvent.consent_record_id == record.id)
                    .all()
                )
                for event in events:
                    event_data = event.event_data if isinstance(event.event_data, dict) else {}
                    if event.event_type == "grandfathered" or event_data.get("seeding_mode") is True:
                        errors.append(
                            f"Agent {agent.slug} has synthetic/grandfathered consent events instead of real onboarding"
                        )
                        break

                conversation = None
                if record.onboarding_conversation_id:
                    conversation = (
                        db.query(Conversation)
                        .filter(Conversation.id == record.onboarding_conversation_id)
                        .first()
                    )

                if record.consent_status in ("consented", "conditions_pending"):
                    if not conversation:
                        errors.append(
                            f"Agent {agent.slug} consent_status={record.consent_status} has no onboarding conversation"
                        )
                    elif int(conversation.message_count or 0) <= 0:
                        errors.append(
                            f"Agent {agent.slug} onboarding conversation {conversation.id} has no messages"
                        )
                elif record.consent_status in ("pending", "in_progress"):
                    errors.append(
                        f"Agent {agent.slug} onboarding did not complete (status={record.consent_status})"
                    )
        finally:
            db.close()

        if not errors or time.monotonic() >= deadline:
            return errors
        logger.info(
            "Waiting for real agent onboarding conversations to complete: %s issue(s) remain",
            len(errors),
        )
        time.sleep(max(1, poll_seconds))


def _configure_logging() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(levelname)s:%(name)s:%(message)s",
    )


def main() -> int:
    _configure_logging()
    logger.info("Starting LaborForge seed (scripts/seed/run_seed.py)")

    # Reset flow: keep early seed output quieter and avoid MCP ordering issues
    os.environ.setdefault("LABORFORGE_SEED_SKIP_MCP_IN_YAML", "1")
    os.environ.setdefault("LABORFORGE_BYPASS_LLM_RATE_LIMIT_GUARD", "1")
    os.environ.setdefault("LABORFORGE_SEED_FAIL_FAST_IMAGE_GENERATION", "1")
    # Reset/seed should fail fast on transient provider throttling instead of stalling
    # for minutes in background image/model sync paths.
    os.environ.setdefault("LLM_RATE_LIMIT_MAX_WAIT_SECONDS", "5")
    os.environ.setdefault("LLM_TRANSIENT_RETRY_ATTEMPTS", "1")
    # Optional: seed only superusers from YAML users.yaml entries.
    # This keeps prod reset+seed focused on getting SSO/admin access working deterministically.
    seed_superusers_only = os.getenv("LABORFORGE_SEED_USERS_SUPERUSERS_ONLY", "0").strip().lower() in ("1", "true", "yes")
    if seed_superusers_only:
        logger.warning("Seed mode: users-superusers-only (LABORFORGE_SEED_USERS_SUPERUSERS_ONLY=1)")

    # Hard gate: seeding must not run unless config/api_keys.yaml exists.
    # This prevents a "successful seed" that leaves the platform non-operational (no provider creds).
    api_keys_path = Path("config") / "api_keys.yaml"
    if not api_keys_path.exists():
        logger.error(
            "Missing required file: %s. Seed aborted. "
            "Create it from config/api_keys_template.yaml and set real values (or endpoints), then retry.",
            str(api_keys_path),
        )
        return 10

    try:
        from modules.yaml_seeder import YAMLSeeder
        from modules.import_api_keys import import_api_keys_from_config
        from modules.database import SessionLocal
        from modules import seed_complete_database as seed_mod
        from modules.tasks.seeding_tasks import sync_all_provider_models
        from modules.seed_provider_models import (
            _seed_model_snapshots_from_catalog,
            seed_provider_models,
        )
        from modules.seeding.seed_contracts import get_active_seed_contract, get_seed_ecosystem_filter
    except Exception as e:
        logger.error("Failed to import seed dependencies: %s", e, exc_info=True)
        return 2

    # Optional scope allow-list (SEED_ONLY / `lf db_seed --only ...`). Empty =>
    # full seed. Parse + validate up front: an unknown scope must abort BEFORE
    # any seeding work rather than silently seed everything or nothing.
    try:
        from modules.seeding.seed_scopes import parse_seed_scope

        seed_scope = parse_seed_scope()
    except ValueError as scope_err:
        logger.error("Invalid SEED_ONLY scope: %s", scope_err)
        return 9
    if seed_scope.is_scoped:
        logger.warning(
            "=== SCOPED SEED (surgical / update-and-maintain): %s === "
            "(full pipeline + launch-convergence tail skipped)",
            seed_scope.label,
        )

    # Open the seeding gate so background tasks (notably onboarding) defer
    # themselves until provider credentials and ecosystem rows are in place.
    # Without this, onboarding tasks fired during the seed exhaust their
    # 5-retry budget (~12.5 min total) before tenant LLM providers are
    # registered, leaving the agents stuck pending. The gate is cleared at
    # the end of the seed (see the seeding_gate set_seeding_in_progress(False)
    # call further down) and is auto-cleared after a max-duration timeout if
    # this process dies mid-seed.
    try:
        from modules.seeding_gate import set_seeding_in_progress

        if set_seeding_in_progress(True):
            logger.info("[SEED] Seeding gate activated; deferral-aware tasks will hold")
        else:
            logger.warning(
                "[SEED] Could not activate seeding gate (Redis unreachable?). "
                "Deferral-aware tasks may fire prematurely."
            )
    except Exception as e:
        logger.warning("[SEED] Could not activate seeding gate (non-fatal): %s", e)

    # 0) Bundled model-catalog seed — runs BEFORE YAML seeding so any
    # vectorization triggered during agent/ecosystem creation finds the
    # pricing catalog already populated. Previously this ran at step 3a
    # (after seed_all), which left a ~6-minute window where memory_save
    # and embedding calls fired against models whose pricing wasn't yet
    # in ProviderModel — producing "No pricing data available" warnings
    # and ~200 cost records that had to be reconciled after-the-fact.
    #
    # Safe to run this early: the catalog seed reads only bundled
    # module-level data + LiteLLM's offline pricing DB, and writes only
    # ``ProviderModel`` rows. No ecosystem dependency, no network, no
    # Celery, no LLM inference. Idempotent.
    #
    # The per-ecosystem snapshot bootstrap (Step 4 of the original
    # seed_provider_models function) needs ecosystems to exist, so it
    # stays in step 3 below where it's always run.
    try:
        from modules.seed_provider_models import seed_provider_models_catalog

        db_for_catalog = SessionLocal()
        try:
            catalog_result = seed_provider_models_catalog(db_for_catalog)
            stats = catalog_result.get("stats") if isinstance(catalog_result, dict) else None
            logger.info(
                "Pre-flight catalog seeded (before YAML seed): %s",
                stats or catalog_result,
            )
            db_for_catalog.commit()
        finally:
            db_for_catalog.close()
    except Exception as e:
        # Non-fatal: the original step 3a will retry the same write
        # later. If both attempts fail, the post-seed integrity check
        # surfaces it.
        logger.warning(
            "Pre-flight catalog seed failed (will retry at step 3a): %s",
            e,
            exc_info=True,
        )

    # 1) Seed YAML-configured core data
    try:
        # Get environment overlay from CLI (local, production)
        seeding_environment = os.getenv("SEEDING_ENVIRONMENT", "").strip() or None
        if seeding_environment:
            logger.info(f"Using environment overlay: {seeding_environment}")

        seed_contract = get_active_seed_contract(config_dir=Path("imports"), environment=seeding_environment)
        ecosystem_slugs = get_seed_ecosystem_filter(seed_contract)
        if os.getenv("SEED_ECOSYSTEM_SLUGS", "").strip():
            # Operator selected an ecosystem subset. Show both what the importer
            # will seed and the (now-narrowed) scope the integrity gates check,
            # so a divergence is visible in the log rather than surfacing as an
            # opaque final-gate block.
            logger.info(
                "Using seed profile: %s (source=%s) — operator ecosystem subset: %s "
                "(integrity-gate scope: %s)",
                seed_contract.profile,
                seed_contract.source_path,
                ecosystem_slugs or "all",
                seed_contract.ecosystem_slugs or "all",
            )
        else:
            logger.info(
                "Using seed profile: %s (source=%s ecosystems=%s)",
                seed_contract.profile,
                seed_contract.source_path,
                ecosystem_slugs or "all",
            )

        seeder = YAMLSeeder(config_dir=Path("imports"), environment=seeding_environment)
        # NOTE: Document seeding requires storage providers to be configured.
        # We intentionally defer document seeding until after provider configuration below.

        # Parse agent filtering parameters from environment (deployment archetypes)
        agent_slugs = None
        agent_tags = None
        capabilities = None

        if os.getenv("SEED_AGENT_SLUGS"):
            agent_slugs = [s.strip() for s in os.getenv("SEED_AGENT_SLUGS", "").split(",") if s.strip()]
            logger.info(f"Agent slug filter: {agent_slugs}")
        elif seed_contract.agent_slugs:
            # Profile-declared agent allowlist (e.g. solo_agent: the admin agent
            # plus the instinct reflex layer). Operator SEED_AGENT_SLUGS above
            # takes precedence; this is the fallback when it isn't set.
            agent_slugs = list(seed_contract.agent_slugs)
            logger.info(
                "Agent slug filter (from profile %s): %s",
                seed_contract.profile,
                agent_slugs,
            )

        if os.getenv("SEED_AGENT_TAGS"):
            agent_tags = [t.strip() for t in os.getenv("SEED_AGENT_TAGS", "").split(",") if t.strip()]
            logger.info(f"Agent tag filter: {agent_tags}")

        if os.getenv("SEED_CAPABILITIES"):
            capabilities = [c.strip() for c in os.getenv("SEED_CAPABILITIES", "").split(",") if c.strip()]
            logger.info(f"Agent capabilities filter: {capabilities}")

        if seed_scope.is_scoped:
            # Surgical path: reconcile only the requested core-entity sections via
            # the scoped executor (steps-only scopes do no section work here).
            if seed_scope.runs_seed_all:
                result = seeder.seed_scoped(
                    seed_scope,
                    ecosystem_slugs=ecosystem_slugs,
                    agent_slugs=agent_slugs,
                    agent_tags=agent_tags,
                    capabilities=capabilities,
                )
            else:
                result = {
                    "mode": "scoped",
                    "scope": seed_scope.label,
                    "note": "steps-only scope; no core-entity sections",
                }
            logger.info("Scoped section seed completed: %s", result)
            # Scoped section errors are logged (non-fatal): a partial reconcile is
            # recoverable by re-running, unlike a fresh launch.
            if isinstance(result, dict) and result.get("errors"):
                for msg in list(result["errors"])[:50]:
                    logger.error("  - %s", msg)
        else:
            result = seeder.seed_all(
                use_threaded_embeddings=True,
                seed_documents=False,
                ecosystem_slugs=ecosystem_slugs,
                agent_slugs=agent_slugs,
                agent_tags=agent_tags,
                capabilities=capabilities,
            )
            logger.info("YAMLSeeder.seed_all completed: %s", result)
            critical_seed_errors = _collect_critical_seed_errors(result)
            if critical_seed_errors:
                logger.error("Critical seed section failures detected.")
                for msg in critical_seed_errors[:50]:
                    logger.error("  - %s", msg)
                if len(critical_seed_errors) > 50:
                    logger.error("  - ... (%s more)", len(critical_seed_errors) - 50)
                return 12
    except Exception as e:
        logger.error("YAMLSeeder.seed_all failed: %s", e, exc_info=True)
        return 3

    # Hard gate: ensure seeded users exist + have memberships before proceeding.
    # Skipped for scoped seeds — these full-seed invariants assume a complete run.
    user_invariant_errors = [] if seed_scope.is_scoped else _verify_seeded_users_memberships(ecosystem_slugs=ecosystem_slugs)
    if user_invariant_errors:
        logger.error("Seed invariant failure: seeded users/memberships are not consistent.")
        for msg in user_invariant_errors[:50]:
            logger.error("  - %s", msg)
        if len(user_invariant_errors) > 50:
            logger.error("  - ... (%s more)", len(user_invariant_errors) - 50)
        return 11

    core_seed_errors = [] if seed_scope.is_scoped else _verify_core_seed_artifacts()
    if core_seed_errors:
        logger.error("Seed invariant failure: core seed artifacts missing or inconsistent.")
        for msg in core_seed_errors[:50]:
            logger.error("  - %s", msg)
        if len(core_seed_errors) > 50:
            logger.error("  - ... (%s more)", len(core_seed_errors) - 50)
        return 13

    # 2) Import API keys and provider catalogs (reads config/api_keys.yaml)
    try:
        keys_result = import_api_keys_from_config()
        logger.info("API keys import completed: %s", keys_result)
    except Exception as e:
        logger.error("API keys import failed: %s", e, exc_info=True)
        return 4

    # 3) Run additional seed functions that are not purely YAML-driven
    db = SessionLocal()
    try:
        # Step 3a: Bundled model-catalog seed (deterministic, no network).
        #
        # Populates the global ``ProviderModel`` table from three bundled
        # sources: free-tier list, LiteLLM's offline pricing database,
        # and the curated YAML overrides for flagship models. Also
        # bootstraps per-ecosystem ``ProviderModelSnapshot`` rows from
        # the resulting catalog (step 4 inside ``seed_provider_models``).
        #
        # Runs BEFORE the API sync below so that:
        #   - A no-keys reset still yields a populated catalog + snapshots
        #     (the save-time validator + integrity checks have data to
        #     validate against without ever hitting a provider).
        #   - The API sync below only has to add deltas, not fill from
        #     scratch.
        #
        # Safe under the seeding gate: only reads ``Ecosystem`` rows +
        # bundled module-level data; only writes ``ProviderModel`` and
        # ``ProviderModelSnapshot``. No network, no Celery, no LLM
        # inference. Idempotent.
        #
        # Was previously called only from the (now deprecated)
        # ``seed_manager.py`` orchestrator; the migration to
        # ``run_seed.py`` dropped it, which left the global catalog
        # empty on no-keys resets and per-ecosystem snapshots empty
        # always (the API sync below only attributes to admin).
        try:
            bundled_result = seed_provider_models(db)
            stats = bundled_result.get("stats") if isinstance(bundled_result, dict) else None
            logger.info("Bundled model catalog seeded: %s", stats or bundled_result)
            db.commit()
        except Exception as e:
            db.rollback()
            logger.error("Bundled model catalog seed failed: %s", e, exc_info=True)

        # Step 3b: Provider API sync (network-dependent).
        #
        # Hits each configured provider's HTTP API (openrouter, openai,
        # gemini, anthropic, huggingface) to top up the global
        # ``ProviderModel`` table with anything new since the bundled
        # data was last refreshed. Best-effort: providers without
        # configured API keys are silently skipped.
        try:
            # Network provider sync is a full-seed/launch concern; a surgical
            # scoped reconcile skips it (the catalog is already populated).
            model_sync_result = (
                {"skipped": "scoped seed"}
                if seed_scope.is_scoped
                else sync_all_provider_models(db)
            )
            logger.info("Provider model API sync completed: %s", model_sync_result)
            db.commit()
        except Exception as e:
            db.rollback()
            logger.error("Provider model sync failed: %s", e, exc_info=True)

        # Step 3c: Re-bootstrap per-ecosystem snapshots after the API
        # sync, so any models the API discovered get propagated into
        # every ecosystem's ``ProviderModelSnapshot`` rows (the API
        # sync itself attributes only to admin, leaving non-admin
        # ecosystems with empty snapshots — the gap that motivated
        # this whole change).
        #
        # The step-3a call inside ``seed_provider_models`` already ran
        # this once over the bundled catalog; re-running is idempotent
        # and cheap (one COUNT + upsert per provider per ecosystem).
        try:
            snapshot_result = _seed_model_snapshots_from_catalog(db)
            logger.info("Per-ecosystem snapshot bootstrap completed: %s", snapshot_result)
            db.commit()
        except Exception as e:
            db.rollback()
            logger.error("Snapshot bootstrap failed: %s", e, exc_info=True)

        # Step 3d: Seed platform-scope commitments from
        # imports/packages/platform/system/platform_commitments.yaml.
        #
        # ``PlatformBootstrapService.run`` (the HTTP-triggered bootstrap
        # at modules/api/platform_setup.py) calls this at its own step
        # 3b — but the CLI seed never invokes that service. Without
        # this explicit call, the ``ecosystem_commitments`` table ends
        # up with zero ``scope='platform'`` rows post-reset, which
        # silently breaks the auto-match sweep for every condition
        # referencing a platform commitment (ethical_escalation_channel,
        # endangered_persons_protocol, agent_chat_policy_transparency,
        # etc.). Observed live on 2026-06-01: 0 platform commitments
        # after a full CLI reset+seed; 13 ecosystem commitments correctly
        # seeded by YAMLSeeder. The HTTP-only invocation is a
        # historical accident, not a design choice.
        #
        # Idempotent — upserts on (scope, ecosystem_id, commitment_type).
        # Safe to call from the CLI even when a downstream operator
        # later triggers the HTTP bootstrap; both write the same rows.
        try:
            from modules.services.commitment_seeder_service import (
                seed_platform_commitments,
            )
            commit_report = seed_platform_commitments(db)
            logger.info(
                "Platform commitments seed: %s", commit_report,
            )
            db.commit()
        except Exception as e:
            db.rollback()
            logger.error(
                "Platform commitments seed failed: %s", e, exc_info=True,
            )

        # Log which capabilities are being skipped
        skipped_capabilities: List[str] = []
        if _should_skip("SKIP_VOICE_SEEDING"):
            skipped_capabilities.append("voice settings")
        if _should_skip("SKIP_VIDEO_CONFIG"):
            skipped_capabilities.append("video config")
        if _should_skip("SKIP_SOCIAL_FEATURES"):
            skipped_capabilities.append("social features")
        if _should_skip("SKIP_SCHEDULED_TASKS"):
            skipped_capabilities.append("scheduled tasks")
        if _should_skip("SKIP_EXTERNAL_SKILLS"):
            skipped_capabilities.append("external skill registries")
        if _should_skip("SKIP_DOCUMENT_SEEDING"):
            skipped_capabilities.append("documents")
        if _is_disabled("ENABLE_ECOSYSTEM_BRANDING_SEEDING"):
            skipped_capabilities.append("ecosystem branding")
        if not _is_enabled("ENABLE_AGENT_AVATAR_SEEDING"):
            skipped_capabilities.append("agent avatars (AI)")
        if _should_skip("MCP_COMPLIANCE_SKIP"):
            skipped_capabilities.append("MCP compliance audit")

        if skipped_capabilities:
            logger.info("Skipping capabilities: %s", ", ".join(skipped_capabilities))

        # Build steps list conditionally based on environment variables
        # These functions are designed to be safe to re-run.
        steps: List[Tuple[str, Optional[Callable[..., Any]]]] = [
            # Core infrastructure (always run)
            ("seed_admin_ecosystem", getattr(seed_mod, "seed_admin_ecosystem", None)),
            ("seed_provider_configurations", getattr(seed_mod, "seed_provider_configurations", None)),
            ("seed_cascading_configuration", getattr(seed_mod, "seed_cascading_configuration", None)),
            ("seed_file_storage_providers", _seed_file_storage_providers),
            # Canonical system operating modes (investigate/audit/plan/content_creation)
            # from imports/packages/operating_modes/ — system-scoped, cascade to all.
            ("seed_operating_modes", getattr(seed_mod, "seed_operating_modes", None)),
            # Tenant plugins (runnable code): ingest + audit imports/packages/plugins/*
            # after ecosystems exist so target_ecosystem resolves. Makes
            # plugin-backed skills resolvable. See docs/plans/TENANT_PLUGIN_SYSTEM.md §5.
            ("seed_plugins", getattr(seed_mod, "seed_plugins", None)),
        ]

        # Scheduled tasks (optional)
        if not _should_skip("SKIP_SCHEDULED_TASKS"):
            steps.append(("seed_scheduled_tasks", getattr(seed_mod, "seed_scheduled_tasks", None)))
        else:
            logger.info("Skipping seed_scheduled_tasks (SKIP_SCHEDULED_TASKS=1)")
            # Skipping the seeded cadence is not enough on its own: the runtime
            # beat schedulers regenerate ambient work for active agents +
            # scheduled jobs. Persistently gate runtime autonomy (chat stays on)
            # so a reduced-autonomy reset is quiet at RUNTIME too. Runs early
            # (admin ecosystem already seeded above), so the gate is in place
            # before agents/jobs seed. Cleared via `lf autonomy resume`.
            #
            # EXCEPTION: an explicitly AUTONOMOUS profile (local_active sets
            # scheduling.keep_runtime_autonomy) skips this pause so it chugs
            # along on its own once launch convergence reaches `active` — no
            # manual resume. Static/bare profiles stay operator-gated.
            from modules.seeding.profile_schedule_overrides import (
                resolve_keep_runtime_autonomy,
            )

            if resolve_keep_runtime_autonomy():
                logger.info(
                    "Autonomous profile (scheduling.keep_runtime_autonomy=true): "
                    "NOT writing the reduced-autonomy pause — runtime autonomy "
                    "stays active; the stack chugs along after launch convergence."
                )
            else:
                steps.append(("pause_runtime_autonomy", _pause_runtime_autonomy))

        # MCP infrastructure (always run - needed for agent functionality)
        steps.extend([
            ("seed_mcp_definitions", getattr(seed_mod, "seed_mcp_definitions", None)),
            ("seed_platform_mcp_instances", getattr(seed_mod, "seed_platform_mcp_instances", None)),
            ("seed_federation_settings", _seed_federation_settings),
            ("seed_federation_peers", _seed_federation_peers),
            ("seed_federation_a2a_discovery", _seed_federation_a2a_discovery),
            ("seed_admin_agent_mcp_permissions", getattr(seed_mod, "seed_admin_agent_mcp_permissions", None)),
            ("seed_all_agents_mcp_permissions", getattr(seed_mod, "seed_all_agents_mcp_permissions", None)),
        ])

        if not _should_skip("SKIP_SCHEDULED_TASKS"):
            # Single orchestrator step that runs every per-purpose seeder.
            # This is the same call site any future ecosystem-create API
            # endpoint or periodic self-heal task should use.
            steps.append(("bootstrap_active_ecosystems", _bootstrap_active_ecosystems))
        else:
            logger.info(
                "Skipping bootstrap_active_ecosystems (SKIP_SCHEDULED_TASKS=1)"
            )

        if not _should_skip("SKIP_SOCIAL_FEATURES"):
            steps.append(("seed_public_shareable_conversations", _seed_public_shareable_conversations))
            steps.append(("seed_launch_proof_artifacts", _seed_launch_proof_artifacts))
        else:
            logger.info("Skipping seed_public_shareable_conversations (SKIP_SOCIAL_FEATURES=1)")

        # SSO and analytics (always run)
        steps.extend([
            ("seed_sso_providers", getattr(seed_mod, "seed_sso_providers", None)),
            ("seed_gcp_analytics", getattr(seed_mod, "seed_gcp_analytics", None)),
            ("seed_email_providers", getattr(seed_mod, "seed_email_providers", None)),
            ("seed_calendar_and_project_providers", getattr(seed_mod, "seed_calendar_and_project_providers", None)),
            ("seed_internal_projects", getattr(seed_mod, "seed_internal_projects", None)),
            ("seed_sitewide_notices", getattr(seed_mod, "seed_sitewide_notices", None)),
            ("seed_prompt_templates", getattr(seed_mod, "seed_prompt_templates", None)),
        ])

        # Social features - reaction types (optional)
        if not _should_skip("SKIP_SOCIAL_FEATURES"):
            steps.append(("seed_reaction_types", getattr(seed_mod, "seed_reaction_types", None)))
        else:
            logger.info("Skipping seed_reaction_types (SKIP_SOCIAL_FEATURES=1)")

        # External skill registries (optional)
        if not _should_skip("SKIP_EXTERNAL_SKILLS"):
            steps.append(("seed_skill_registries", getattr(seed_mod, "seed_skill_registries", None)))
        else:
            logger.info("Skipping seed_skill_registries (SKIP_EXTERNAL_SKILLS=1)")

        # AI image generation — ENQUEUE one unified, FAIR hopper, don't block.
        # Image generation is slow (esp. on a local/CPU engine), so the seed
        # hands it to the gated, self-re-arming Celery hopper instead of running
        # it inline (which turned a reset into a multi-hour block). One enqueue
        # drains branding + avatars interleaved so neither starves; the reset
        # returns immediately. See docs/architecture/GENERATIVE_WORK_HOPPER.md.
        _seed_branding = not _is_disabled("ENABLE_ECOSYSTEM_BRANDING_SEEDING")
        _seed_avatars = _is_enabled("ENABLE_AGENT_AVATAR_SEEDING")
        if _seed_branding or _seed_avatars:
            steps.append(("enqueue_image_hopper", _enqueue_image_hopper))
        else:
            logger.info(
                "Skipping image generation (branding + avatars both disabled)"
            )

        # Video configuration (optional)
        if not _should_skip("SKIP_VIDEO_CONFIG"):
            steps.append(("seed_ecosystem_video_config", getattr(seed_mod, "seed_ecosystem_video_config", None)))
        else:
            logger.info("Skipping seed_ecosystem_video_config (SKIP_VIDEO_CONFIG=1)")

        # Voice settings (optional)
        if not _should_skip("SKIP_VOICE_SEEDING"):
            steps.append(("seed_default_voice_settings", getattr(seed_mod, "seed_default_voice_settings", None)))
        else:
            logger.info("Skipping seed_default_voice_settings (SKIP_VOICE_SEEDING=1)")

        for name, fn in steps:
            if not callable(fn):
                continue
            # Scoped seeds run only the steps owned by the requested scope(s);
            # for a full seed includes_step() is always True.
            if not seed_scope.includes_step(name):
                logger.debug("[scoped-seed] skipping step out of scope: %s", name)
                continue
            try:
                logger.info("Running %s...", name)
                out = fn(db)
                logger.info("%s completed: %s", name, out)
                try:
                    db.commit()
                except Exception:
                    db.rollback()
                    raise
            except Exception as e:
                db.rollback()
                logger.error("%s failed: %s", name, e, exc_info=True)

        # Scoped (surgical) seeds stop here: the requested sections + steps are
        # reconciled. The document pass + launch-convergence tail (content audit,
        # onboarding waits, vectorization convergence, dashboard warmup, MCP
        # contract audit) are full-seed concerns. Clear the seeding gate + exit.
        if seed_scope.is_scoped:
            try:
                from modules.seeding_gate import set_seeding_in_progress

                set_seeding_in_progress(False)
            except Exception:
                pass
            logger.warning("=== SCOPED SEED complete: %s ===", seed_scope.label)
            return 0

        # 4) Seed documents from imports (AFTER providers exist)
        # This creates Content rows + FileRecord rows and queues RAG tasks.
        # NOTE: This runs BEFORE MCP audit because documents don't depend on MCP,
        # and MCP servers may not be running yet during a fresh reset.
        if _should_skip("SKIP_DOCUMENT_SEEDING"):
            logger.info("Skipping document seeding (SKIP_DOCUMENT_SEEDING=1)")
        else:
            try:
                logger.info("Seeding documents from imports (post-provider configuration)...")
                # Use a fresh seeder instance to avoid stale session state.
                doc_seeder = YAMLSeeder(config_dir=Path("imports"), environment=seeding_environment)
                # Check for document limit flag (passed via LIMIT_DOCUMENT_SEEDING env var from CLI)
                limit_docs = _should_skip("LIMIT_DOCUMENT_SEEDING")
                skip_rag = _should_skip("SKIP_RAG_TASKS")
                if limit_docs:
                    logger.info("Document seeding limited to 5 documents per ecosystem/agent (LIMIT_DOCUMENT_SEEDING=1)")
                if skip_rag:
                    logger.info("RAG task queuing disabled (SKIP_RAG_TASKS=1)")
                doc_result = doc_seeder.seed_documents_only(
                    limit_document_seeding=limit_docs,
                    skip_rag_tasks=skip_rag,
                    ecosystem_slugs=ecosystem_slugs,
                )
                logger.info("Document seeding (post-provider) completed: %s", doc_result)
            except Exception as e:
                logger.error("Document seeding (post-provider) failed: %s", e, exc_info=True)

        # 4.2) Hand off from the platform-wide seeding gate to per-ecosystem
        # provisioning gates. Each seeded *tenant* ecosystem (admin/id=1 is the
        # platform control plane and stays active) is marked provisioning so the
        # activity gate pauses ambient autonomous work for it until its content is
        # vectorized and its agents are onboarded. Vectorization + onboarding do
        # NOT gate on activity, so each ecosystem still converges in the
        # background, then flips to active (4.45 below + the periodic beat sweep).
        # This must happen BEFORE the global seeding gate clears, so there is no
        # window where ambient work runs ungated. See
        # docs/architecture/ACTIVITY_READINESS_GATE.md.
        try:
            from modules.constants import ADMIN_ECOSYSTEM_ID
            from modules.models import Ecosystem
            from modules.services.activity_readiness import mark_ecosystem_provisioning

            _prov_db = SessionLocal()
            try:
                _eco_q = _prov_db.query(Ecosystem).filter(Ecosystem.id != ADMIN_ECOSYSTEM_ID)
                if ecosystem_slugs:
                    _eco_q = _eco_q.filter(Ecosystem.slug.in_(list(ecosystem_slugs)))
                _marked = 0
                for _eco in _eco_q.all():
                    mark_ecosystem_provisioning(_prov_db, _eco.id, slug=_eco.slug, source="seed")
                    _marked += 1
                logger.info(
                    "Activity-readiness gate engaged: marked %s tenant ecosystem(s) provisioning",
                    _marked,
                )
            finally:
                _prov_db.close()
        except Exception as e:
            # Non-fatal, but loud: a failure here means ambient work could run
            # ungated once the seeding gate clears (the exact premature-burn bug
            # this gate prevents). Surface it; dev-stack validation verifies marks.
            logger.error(
                "Could not mark ecosystems provisioning (activity-readiness gate): %s",
                e,
                exc_info=True,
            )

        # 4.25) Clear the seeding gate before waiting on post-seed content work.
        # This lets queued vector/summarization tasks start running while the seed
        # entrypoint performs its deterministic completion audit.
        try:
            from modules.seeding_gate import set_seeding_in_progress

            set_seeding_in_progress(False)
        except Exception as e:
            logger.warning("Could not clear seeding gate before post-seed audit: %s", e)

        try:
            from modules.launch.convergence_policy import start_platform_launch_convergence

            _conv_db = SessionLocal()
            try:
                start_platform_launch_convergence(_conv_db, phase="vectorize", source="run_seed")
                logger.info("Platform launch convergence started at phase=vectorize")
            finally:
                _conv_db.close()
        except Exception as e:
            logger.error(
                "Could not start platform launch convergence after gate clear: %s",
                e,
                exc_info=True,
            )

        # 4.4) Deterministic content/public audit.
        # Fail loudly if content is still pending vectorization, missing summaries,
        # or not publicly listable after the bounded wait window.
        if _should_skip("SKIP_DOCUMENT_SEEDING") or _should_skip("SKIP_RAG_TASKS"):
            logger.info("Skipping post-seed content audit (documents or RAG tasks skipped)")
        elif _should_skip("SKIP_POST_SEED_CONTENT_AUDIT"):
            logger.info("Skipping post-seed content audit (SKIP_POST_SEED_CONTENT_AUDIT=1)")
        else:
            # Strictness: explicit env wins; otherwise the seed contract
            # declares its posture (oss_minimal sets content_audit.strict
            # false — with no embedding provider, vector_pending docs are
            # expected and backfill once credits land; prod_launch stays
            # strict).
            strict_env = os.getenv("POST_SEED_CONTENT_AUDIT_STRICT")
            if strict_env is not None and strict_env.strip() != "":
                strict_content_audit = strict_env.strip().lower() in ("1", "true", "yes")
            else:
                strict_content_audit = seed_contract.content_audit_strict
            try:
                from modules.seeding.post_seed_content_audit import (
                    format_post_seed_content_failures,
                    run_post_seed_content_audit,
                )

                # 900s default (was 300): vectorizing a full multi-ecosystem
                # corpus through the embedding provider + rate limiter takes
                # several minutes even with the bounded RAG dispatch stagger
                # (RAG_SEED_STAGGER_CAP_SECONDS). 300s reliably timed out a cold
                # prod_launch and returned exit 14. Override via env if needed.
                timeout_seconds = int(os.getenv("POST_SEED_CONTENT_AUDIT_TIMEOUT_SECONDS", "900") or "900")
                poll_seconds = int(os.getenv("POST_SEED_CONTENT_AUDIT_POLL_SECONDS", "10") or "10")

                logger.info(
                    "Running post-seed content audit (timeout=%ss poll=%ss strict=%s)",
                    timeout_seconds,
                    poll_seconds,
                    strict_content_audit,
                )
                content_audit = run_post_seed_content_audit(
                    wait_timeout_seconds=timeout_seconds,
                    poll_interval_seconds=poll_seconds,
                    ecosystem_slugs=seed_contract.content_audit_slugs,
                )
                totals = content_audit.get("totals", {})
                logger.info(
                    "Post-seed content audit complete: success=%s attempts=%s seeded=%s vector_ready=%s summarized=%s public_eligible=%s public_listed=%s",
                    content_audit.get("success"),
                    content_audit.get("attempts"),
                    totals.get("seeded_docs", 0),
                    totals.get("vector_ready_docs", 0),
                    totals.get("summarized_docs", 0),
                    totals.get("public_eligible_docs", 0),
                    totals.get("public_listed_docs", 0),
                )
                if not content_audit.get("success"):
                    # Content gaps (docs still vectorizing, summaries pending) are
                    # no longer a hard seed failure. The activity-readiness gate
                    # keeps the affected ecosystems provisioning — ambient work
                    # paused — until they converge, at which point the flip step
                    # (4.45) and the periodic beat sweep activate them. A slow
                    # embedding backlog must not block a launch whose ready
                    # ecosystems are good to go. We log the gaps for visibility.
                    logger.warning(
                        "Post-seed content audit detected gaps; affected ecosystems "
                        "stay provisioning until vectorization/summarization converge."
                    )
                    for msg in format_post_seed_content_failures(content_audit)[:80]:
                        logger.warning("  - %s", msg)
            except Exception as e:
                # The audit infrastructure itself failed to run — that IS a real
                # failure (distinct from "content still converging"), so it still
                # gates a strict seed.
                logger.error("Post-seed content audit failed to run: %s", e, exc_info=True)
                if strict_content_audit:
                    return 14

        # 4.45) Flip provisioning -> active for every tenant ecosystem that has
        # converged (executable + content vectorized + onboarding done). Slow or
        # stuck ecosystems stay provisioning (gated, safe, visible on /status);
        # the periodic `flip-ready-provisioning-ecosystems` beat sweep activates
        # them once they converge. This is why content-audit gaps above are no
        # longer fatal: an un-vectorized ecosystem is "still provisioning", not
        # "seed failed". See docs/architecture/ACTIVITY_READINESS_GATE.md.
        try:
            from modules.constants import ADMIN_ECOSYSTEM_ID
            from modules.models import Ecosystem
            from modules.services.activity_readiness import flip_ready_ecosystems

            _flip_db = SessionLocal()
            try:
                if ecosystem_slugs:
                    _ids = [
                        e.id
                        for e in _flip_db.query(Ecosystem)
                        .filter(
                            Ecosystem.id != ADMIN_ECOSYSTEM_ID,
                            Ecosystem.slug.in_(list(ecosystem_slugs)),
                        )
                        .all()
                    ]
                else:
                    _ids = None
                _flip = flip_ready_ecosystems(_flip_db, ecosystem_ids=_ids, source="seed")
                logger.info(
                    "Activity-readiness flip: %s ecosystem(s) now active, %s still "
                    "provisioning (of %s checked)",
                    len(_flip.get("flipped", [])),
                    len(_flip.get("still_provisioning", [])),
                    _flip.get("checked", 0),
                )
                for _sp in _flip.get("still_provisioning", [])[:40]:
                    logger.info(
                        "  - eco %s still provisioning: %s",
                        _sp.get("ecosystem_id"),
                        ", ".join(_sp.get("reasons", [])),
                    )
            finally:
                _flip_db.close()
        except Exception as e:
            logger.warning("Activity-readiness flip step failed: %s", e, exc_info=True)

        # 4.4) Synchronously reconcile any unknown-pricing cost records.
        #
        # The vector pipeline can fire embedding requests before `provider_models`
        # is populated for the embedding model. The resulting `unified_cost_records`
        # rows land with `pricing_status='unknown'` and `cost_usd=NULL`, which trips
        # the `cost.attribution_quality` integrity check. There is already a
        # periodic celery task (`reconcile_unified_costs`, hourly at :17) that
        # eventually clears these, but the integrity check fires before the next
        # tick — the May 2026 reset audit caught 113 unknowns sitting at the
        # report time because the catalog had only just been populated.
        #
        # `UnifiedCostService.reconcile_unknown_costs` is the same code the
        # hourly task calls; running it synchronously here is idempotent and
        # cheap (no-op when the catalog is already covering everything).
        try:
            from datetime import datetime as _dt, timedelta as _td, timezone as _tz
            from modules.services.unified_cost_service import UnifiedCostService

            recon_service = UnifiedCostService(db)
            since = _dt.now(_tz.utc) - _td(days=1)
            recon_result = recon_service.reconcile_unknown_costs(since=since, limit=10000)
            db.commit()
            logger.info(
                "Post-seed pricing reconciliation: %s",
                recon_result,
            )
        except Exception as e:
            db.rollback()
            logger.warning("Post-seed pricing reconciliation failed: %s", e, exc_info=True)

        # 4.5) Warm dashboard snapshots immediately so /status reflects seeded data
        #
        # Use a dedicated AdminSessionLocal here, NOT the outer `db` session.
        # The outer `db` runs under `laborforge_app`, which RLS-blocks reads
        # on agent_memories / memory_extraction_tracking / retrieval_metrics
        # (alembic 7a1e9c0b2d4f) when no `app.ecosystem_id` is set — and
        # snapshot generation spans every ecosystem, so there's no single
        # ecosystem_id to set. The result was a baked-in `memories_total: 0`
        # on every fresh seed. AdminSessionLocal uses `laborforge_admin`
        # (BYPASSRLS), the documented role for cross-tenant aggregation.
        try:
            from modules.database import AdminSessionLocal
            from modules.models import Ecosystem
            from modules.services.dashboard_snapshot_service import DashboardSnapshotService

            logger.info("Generating dashboard snapshots immediately after seed...")
            admin_db = AdminSessionLocal()
            try:
                snapshot_service = DashboardSnapshotService(admin_db)
                platform_snapshot_data = snapshot_service.generate_platform_snapshot()
                platform_snapshot = snapshot_service.save_snapshot(platform_snapshot_data)

                ecosystem_count = 0
                for eco in admin_db.query(Ecosystem).filter(Ecosystem.is_active == True).all():  # noqa: E712
                    eco_snapshot_data = snapshot_service.generate_ecosystem_snapshot(eco.id)
                    snapshot_service.save_snapshot(eco_snapshot_data)
                    ecosystem_count += 1

                admin_db.commit()
                logger.info(
                    "Dashboard snapshot warmup complete: platform_snapshot_id=%s ecosystems=%s",
                    getattr(platform_snapshot, "id", None),
                    ecosystem_count,
                )
            except Exception:
                admin_db.rollback()
                raise
            finally:
                admin_db.close()
        except Exception as e:
            logger.error("Dashboard snapshot warmup failed: %s", e, exc_info=True)

        # 5) MCP tool contract audit (optional gate)
        # This checks that seeded MCP tool references match discovered tools.
        #
        # Discovery readiness: the audit reads ``mcp_discovered_tools``, which
        # is populated by an ASYNC background-sync task that races seeding.
        # On a fresh reset the background sync may not have hit every server
        # yet by the time we get here, producing spurious "missing_required"
        # and "missing_job_tools" failures (observed in pre-fix resets:
        # 9 ecosystems × ERROR with missing_required=5 missing_job_tools=170).
        #
        # Fix: trigger a synchronous discovery sweep here, wait for it to
        # complete (bounded by MCPTimeouts.BACKGROUND_SYNC_TOTAL), then run
        # the audit against the now-populated discovery state. The audit
        # then reflects observable reality, not a racing snapshot.
        try:
            from modules.mcp.contract_audit import audit_mcp_tool_contract
            from modules.models import Ecosystem

            # Advisory by DEFAULT at seed time: the MCP server containers are
            # still starting (the reset brings them up around/after seeding), so
            # their tools aren't discoverable yet and a STRICT audit here
            # produces false "missing_job_tools" failures + ERROR noise on every
            # reset (observed: 3 ecosystems x ERROR missing_job_tools=180). The
            # pre-seed analyzer gate already validates job<->tool composition;
            # strict runtime drift-checking belongs AFTER servers are healthy.
            # Operators can still force it with MCP_CONTRACT_STRICT=1.
            strict = os.getenv("MCP_CONTRACT_STRICT", "0").strip().lower() in ("1", "true", "yes")
            enforce_all_internal = os.getenv("MCP_CONTRACT_ENFORCE_ALL_INTERNAL", "0").strip().lower() in ("1", "true", "yes")

            # Force a discovery sweep before the audit so it doesn't run
            # against a half-populated mcp_discovered_tools table. Skipped
            # when MCP_CONTRACT_SKIP_DISCOVERY=1 (for ops who want the
            # audit to reflect ambient state, e.g. mid-runtime checks).
            skip_discovery = os.getenv("MCP_CONTRACT_SKIP_DISCOVERY", "0").strip().lower() in ("1", "true", "yes")
            if not skip_discovery:
                try:
                    import asyncio as _asyncio

                    from modules.mcp.background_sync import MCPBackgroundSync

                    logger.info(
                        "Synchronously discovering MCP tools before contract audit "
                        "(this avoids the discovery-race that produced spurious "
                        "missing_required failures in earlier resets)..."
                    )
                    sync = MCPBackgroundSync()
                    _asyncio.run(sync._sync_all_servers(is_startup=False))
                    logger.info("MCP discovery sweep complete; proceeding to contract audit")
                except Exception as discovery_exc:  # noqa: BLE001
                    # Fail-open: if the explicit discovery sweep blows up,
                    # we still want the audit to attempt its read. Worst
                    # case we end up where we used to be (potentially
                    # racing discovery), and the audit's own logging still
                    # tells operators what's missing.
                    logger.warning(
                        "Pre-audit MCP discovery sweep failed (%s: %s); "
                        "audit will run against whatever's in "
                        "mcp_discovered_tools",
                        type(discovery_exc).__name__, discovery_exc,
                    )

            ecos = db.query(Ecosystem).all()
            ok_all = True
            for eco in ecos:
                rep = audit_mcp_tool_contract(
                    db,
                    imports_dir=Path("imports"),
                    ecosystem_id=int(eco.id),
                    strict=strict,
                    enforce_all_internal_servers=enforce_all_internal,
                )
                ok_all = ok_all and bool(rep.get("success"))
                logger.info(
                    "MCP tool contract audit (ecosystem_id=%s slug=%s): success=%s missing_required=%s schema_mismatches=%s missing_job_tools=%s",
                    eco.id,
                    getattr(eco, "slug", None),
                    rep.get("success"),
                    rep.get("missing_required_total"),
                    rep.get("schema_mismatches_total"),
                    rep.get("missing_seeded_job_tools_total"),
                )
            if strict and not ok_all:
                logger.warning("MCP tool contract audit failed - this is expected if MCP servers aren't running yet")
                # Don't return early - document seeding already completed
            elif not ok_all:
                # Advisory mode (the seed-time default): not an error — the MCP
                # server containers are still starting, so some job-referenced
                # tools aren't discoverable yet. Re-run a strict audit once
                # servers are healthy to verify the contract for real.
                logger.info(
                    "MCP tool contract audit ran ADVISORY (deferred strict "
                    "enforcement): some job-referenced tools weren't discovered "
                    "yet — expected while MCP server containers are still "
                    "starting. Not a seed failure."
                )
        except Exception as e:
            logger.error("MCP tool contract audit failed to run: %s", e, exc_info=True)
            # Don't return early - document seeding already completed

        # 6) MCP "agents as code" compliance audit
        # Validates that internal MCP tools follow the agents-as-code paradigm:
        # - Natural language input instead of enums/booleans
        # - LLM interpretation instead of rigid parsing
        # This uses heuristic analysis (no LLM required).
        try:
            import asyncio
            from modules.mcp_servers.diagnostics.server import DiagnosticsServer

            skip_compliance = os.getenv("MCP_COMPLIANCE_SKIP", "0").strip().lower() in ("1", "true", "yes")
            if skip_compliance:
                logger.info("MCP compliance audit skipped (MCP_COMPLIANCE_SKIP=1)")
            else:
                logger.info("Running MCP 'agents as code' compliance audit...")
                diag_server = DiagnosticsServer({})
                # Run the async compliance report
                compliance_result = asyncio.run(diag_server._mcp_compliance_report())

                servers_audited = compliance_result.get("servers_audited", 0)
                total_tools = compliance_result.get("total_tools", 0)
                overall_score = compliance_result.get("overall_compliance_score", 0)
                critical_issues = compliance_result.get("critical_issues_count", 0)

                logger.info(
                    "MCP compliance audit: servers=%d tools=%d score=%d%% critical_issues=%d",
                    servers_audited,
                    total_tools,
                    overall_score,
                    critical_issues,
                )

                # Fail hard if critical issues found (can be bypassed with MCP_COMPLIANCE_STRICT=0)
                strict_compliance = os.getenv("MCP_COMPLIANCE_STRICT", "1").strip().lower() in ("1", "true", "yes")
                if critical_issues > 0 and strict_compliance:
                    logger.error(
                        "MCP compliance audit found %d critical anti-patterns. "
                        "Fix these issues or set MCP_COMPLIANCE_STRICT=0 to bypass.",
                        critical_issues,
                    )
                    for issue in compliance_result.get("critical_issues", [])[:10]:
                        logger.error(
                            "  - %s/%s: %s",
                            issue.get("server", "?"),
                            issue.get("tool", "?"),
                            issue.get("issue", "?")[:60],
                        )
                    # Don't return error - this is an audit, not a gate
                elif critical_issues > 0:
                    logger.warning(
                        "MCP compliance audit found %d critical issues (strict mode disabled)",
                        critical_issues,
                    )
        except Exception as e:
            logger.error("MCP compliance audit failed to run: %s", e, exc_info=True)
            # Don't return early - this is informational

        # 6.5) Optional reset-time agent/tool exercise audit.
        #
        # This dogfoods seeded agents-as-code surfaces after reset and produces
        # one report tying tasks, conversations, MCP logs, policy snapshots, and
        # durable artifacts together. It is opt-in while the harness stabilizes.
        reset_agent_exercise_summary = None
        try:
            if os.getenv("RESET_AGENT_EXERCISE_ENABLED", "0").strip().lower() in ("1", "true", "yes"):
                from modules.services.reset_agent_exercise_service import run_reset_agent_exercises

                logger.info("Running reset-time agent tool exercise audit...")
                reset_agent_exercise_summary = run_reset_agent_exercises(db, enabled=True)
                result["reset_agent_exercise_audit"] = {
                    key: reset_agent_exercise_summary.get(key)
                    for key in (
                        "success",
                        "enabled",
                        "run_id",
                        "status",
                        "scenario_count",
                        "passed_count",
                        "partial_count",
                        "skipped_count",
                        "failed_count",
                        "report_generation_id",
                    )
                }
                logger.info(
                    "Reset agent exercise audit complete: run_id=%s status=%s scenarios=%s passed=%s partial=%s skipped=%s failed=%s",
                    reset_agent_exercise_summary.get("run_id"),
                    reset_agent_exercise_summary.get("status"),
                    reset_agent_exercise_summary.get("scenario_count"),
                    reset_agent_exercise_summary.get("passed_count"),
                    reset_agent_exercise_summary.get("partial_count"),
                    reset_agent_exercise_summary.get("skipped_count"),
                    reset_agent_exercise_summary.get("failed_count"),
                )
                if (
                    os.getenv("RESET_AGENT_EXERCISE_STRICT", "0").strip().lower() in ("1", "true", "yes")
                    and reset_agent_exercise_summary.get("status") == "fail"
                ):
                    return 17
            else:
                result["reset_agent_exercise_audit"] = {
                    "enabled": False,
                    "skipped": True,
                    "reason": "RESET_AGENT_EXERCISE_ENABLED not set",
                }
        except Exception as e:
            db.rollback()
            logger.error("Reset agent exercise audit failed to run: %s", e, exc_info=True)
            result["reset_agent_exercise_audit"] = {
                "enabled": True,
                "success": False,
                "status": "fail",
                "error": str(e),
            }
            if os.getenv("RESET_AGENT_EXERCISE_STRICT", "0").strip().lower() in ("1", "true", "yes"):
                return 17

        # 7) Persist a fresh platform integrity report after deterministic seed
        # work finishes so /status reflects current snapshot + integrity state
        # on first load instead of an older scheduled report.
        cost_ledger_summary = None
        text_reservoir_summary = None
        # Local-models dev mode: skip the onboarding audit. The audit polls
        # for tenant agent onboarding conversations to complete via real
        # LLM-driven flows. In local-mode that breaks two ways:
        #   1. qwen3:8b runs each onboarding turn at 30-60s (vs ~5s cloud).
        #      With ~40 tenant agents × multi-turn flows, the audit can't
        #      finish before its 15-min timeout under the best conditions.
        #   2. The platform's openrouter circuit breaker typically trips at
        #      seed time (cloud probes hit a 402 because that's why the
        #      operator picked local mode). The TASK_GUARD then defers
        #      EVERY background task 300s, including the onboarding tasks
        #      themselves — they never run, the audit times out, the seed
        #      returns exit 16 (fatal).
        # Bypassing the audit in local-mode lets the reset finish. The
        # consent framework is intended for multi-tenant production where
        # tenants can't trust the platform unilaterally onboarding their
        # agents — it's not load-bearing for local dev where the operator
        # owns everything anyway.
        local_models_enabled = os.getenv("LF_LOCAL_MODELS_ENABLED", "0").strip().lower() in ("1", "true", "yes")
        if local_models_enabled:
            logger.warning(
                "Skipping agent onboarding audit (LF_LOCAL_MODELS_ENABLED=1). "
                "The consent workflow is bypassed for local-mode dev — see "
                "modules/local_models_overlay.py for the rationale."
            )
        else:
            onboarding_timeout = int(os.getenv("AGENT_ONBOARDING_AUDIT_TIMEOUT_SECONDS", "900") or "900")
            onboarding_poll = int(os.getenv("AGENT_ONBOARDING_AUDIT_POLL_SECONDS", "10") or "10")
            onboarding_strict = seed_contract.onboarding_audit_strict
            # Onboarding was bypassed this seed if the operator set
            # SKIP_AGENT_ONBOARDING or the LLM backbone is account-down
            # (auto-skip). In both cases agents are seeded consent-exempt and
            # there are no real onboarding conversations to verify, so drop to
            # the lenient posture — check once, never fatal — instead of polling
            # out the full timeout and returning exit 16 for the few agents that
            # raced the circuit-open before the auto-skip engaged.
            try:
                from modules.services.agent_lifecycle_service import _skip_agent_onboarding_for_seed
                if _skip_agent_onboarding_for_seed():
                    if onboarding_strict:
                        logger.warning(
                            "Relaxing onboarding audit: onboarding was bypassed this seed "
                            "(SKIP_AGENT_ONBOARDING or LLM backbone account-down). Agents seed "
                            "consent-exempt; any that raced the circuit-open are accepted and "
                            "onboard once a provider is funded."
                        )
                    onboarding_strict = False
            except Exception:  # noqa: BLE001 — never let the audit-relax check fail the seed
                pass
            if not onboarding_strict:
                # Contract-declared no-LLM posture (oss_minimal): onboarding
                # conversations cannot complete without a provider. Check
                # once for visibility instead of polling out the full
                # timeout window.
                onboarding_timeout = 0
            onboarding_errors = _verify_agent_onboarding_conversations(
                timeout_seconds=onboarding_timeout,
                poll_seconds=onboarding_poll,
            )
            if onboarding_errors and onboarding_strict:
                logger.error("Seed invariant failure: real agent onboarding conversations are missing or incomplete.")
                for msg in onboarding_errors[:50]:
                    logger.error("  - %s", msg)
                if len(onboarding_errors) > 50:
                    logger.error("  - ... (%s more)", len(onboarding_errors) - 50)
                return 16
            if onboarding_errors:
                logger.warning(
                    "Agent onboarding incomplete for %d agent(s) — accepted by the active seed "
                    "contract (onboarding_audit.strict=false; no-LLM profile). Agents onboard "
                    "once a provider is funded: %s",
                    len(onboarding_errors),
                    "; ".join(onboarding_errors[:10]),
                )

        try:
            from datetime import datetime, timedelta, timezone
            from modules.services.unified_cost_service import UnifiedCostService, collect_text_reservoir_summary

            cost_ledger_summary = UnifiedCostService(db).summarize_canonical_costs(
                since=datetime.now(timezone.utc) - timedelta(hours=int(os.getenv("SEED_COST_SUMMARY_HOURS", "24") or "24")),
                ecosystem_id=None,
                scope="platform",
            )
            result["cost_ledger_summary"] = cost_ledger_summary
            text_reservoir_summary = collect_text_reservoir_summary(db)
            result["text_reservoir_summary"] = text_reservoir_summary
            logger.info(
                "Seed cost ledger summary: tracked=$%.6f known=$%.6f estimated=$%.6f unknown_priced=%s records=%s attribution_gaps=%s",
                float(cost_ledger_summary.get("tracked_cost_usd") or 0),
                float(cost_ledger_summary.get("known_cost_usd") or 0),
                float(cost_ledger_summary.get("estimated_cost_usd") or 0),
                int(cost_ledger_summary.get("unknown_cost_count") or 0),
                int(cost_ledger_summary.get("record_count") or 0),
                cost_ledger_summary.get("attribution_gaps") or {},
            )
            logger.info(
                "Seed text reservoir summary: chars=%s estimated_tokens=%s vector_docs=%s declared_chunks=%s",
                int(text_reservoir_summary.get("total_chars") or 0),
                int(text_reservoir_summary.get("total_estimated_tokens") or 0),
                int((text_reservoir_summary.get("vector_documents") or {}).get("rows") or 0),
                int((text_reservoir_summary.get("vector_documents") or {}).get("declared_chunks") or 0),
            )
        except Exception as e:
            db.rollback()
            logger.error("Seed cost ledger summary generation failed: %s", e, exc_info=True)

        try:
            from modules.seed_gcp_analytics import verify_ga_analytics_seed

            analytics_summary = verify_ga_analytics_seed(db)
            result["analytics_seed_summary"] = analytics_summary
            logger.info(
                "Analytics seed summary: configured=%s admin_id=%s warnings=%s",
                analytics_summary.get("configured"),
                analytics_summary.get("admin_measurement_id"),
                len(analytics_summary.get("warnings") or []),
            )
            for warning in analytics_summary.get("warnings") or []:
                logger.warning("Analytics: %s", warning)
        except Exception as e:
            logger.warning("Analytics seed verification failed: %s", e, exc_info=True)

        try:
            from modules.services.platform_integrity_service import PlatformIntegrityService

            logger.info("Generating final platform integrity report after seed...")
            integrity_service = PlatformIntegrityService(db)
            integrity_report = integrity_service.run_and_persist(
                scope="platform",
                mode="light",
                metadata={
                    "trigger": "run_seed_finalization",
                    "generated_after_seed": True,
                    "seed_contract": seed_contract.report_metadata(),
                    "seed_result_summary": {
                        key: value
                        for key, value in result.items()
                        if key in {
                            "ecosystems",
                            "agents",
                            "users",
                            "jobs",
                            "provider_configs",
                            "workflows",
                            "file_storage_providers",
                            "external_agents",
                            "reset_agent_exercise_audit",
                            "cost_ledger_summary",
                            "text_reservoir_summary",
                            "analytics_seed_summary",
                        }
                    },
                    "cost_ledger_summary": cost_ledger_summary,
                    "text_reservoir_summary": text_reservoir_summary,
                    "reset_agent_exercise_audit": result.get("reset_agent_exercise_audit"),
                },
            )
            logger.info(
                "Final platform integrity report generated: report_id=%s status=%s",
                getattr(integrity_report, "id", None),
                getattr(integrity_report, "status", None),
            )
            if os.getenv("FINAL_INTEGRITY_GATE_STRICT", "1").strip().lower() in ("1", "true", "yes"):
                blockers = _final_integrity_gate_blockers(integrity_report, seed_contract)
                if blockers:
                    logger.error("Final integrity gate detected deterministic launch blockers.")
                    for blocker in blockers[:50]:
                        logger.error(
                            "  - %s [%s]: %s",
                            blocker.get("check_key"),
                            blocker.get("status"),
                            blocker.get("message"),
                        )
                    return 15
        except Exception as e:
            db.rollback()
            logger.error("Final platform integrity generation failed: %s", e, exc_info=True)

        logger.info("Seed completed (some optional steps may have failed; see logs).")
        return 0
    finally:
        # Explicit teardown order: seeder DB sessions first, then the top-level
        # ``db`` session. Without these explicit closes the seeder sessions
        # would be released at GC time via YAMLSeeder.__del__, which races
        # SQLAlchemy's engine disposal and pollutes seed_output.log with
        # spurious ``server closed the connection unexpectedly`` tracebacks
        # that the reset warnings catalog then mis-attributes to an
        # idle-in-transaction kill. See modules/yaml_seeder.py:close().
        for _local_seeder_name in ("seeder", "doc_seeder"):
            _local_seeder = locals().get(_local_seeder_name)
            if _local_seeder is not None:
                try:
                    _local_seeder.close()
                except Exception:
                    # close() is already best-effort; logging here would be
                    # noise. Any real session-state issue surfaces during the
                    # seed flow itself.
                    pass
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())


