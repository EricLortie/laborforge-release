# modules/seeders/seed_task_configs.py
"""
Seeder for ecosystem task configurations.

Reads task_schedule_overrides from ecosystem YAML files and creates
EcosystemTaskConfig records for per-ecosystem schedule customization.
"""

import logging
from pathlib import Path
from typing import Dict, Any, Optional
import yaml
from sqlalchemy.orm import Session

from modules.models import (
    Ecosystem,
    PlatformTaskDefinition,
    EcosystemTaskConfig,
    EcosystemTaskPolicy,
)

logger = logging.getLogger(__name__)


def _load_ecosystem_config(ecosystem_slug: str) -> Optional[Dict[str, Any]]:
    """
    Load ecosystem configuration from YAML file.

    Searches in the standard imports directory structure.
    """
    imports_base = Path(__file__).parent.parent.parent / "imports" / "packages" / "platform" / "ecosystems"
    ecosystem_dir = imports_base / ecosystem_slug
    ecosystem_file = ecosystem_dir / "ecosystem.yaml"

    if not ecosystem_file.exists():
        logger.debug(f"No ecosystem.yaml found for {ecosystem_slug}")
        return None

    try:
        with open(ecosystem_file, 'r', encoding='utf-8') as f:
            return yaml.safe_load(f) or {}
    except Exception as e:
        logger.warning(f"Error loading ecosystem config for {ecosystem_slug}: {e}")
        return None


def seed_ecosystem_task_configs(
    db: Session,
    ecosystem: Ecosystem,
    task_schedule_overrides: Optional[Dict[str, Any]] = None,
    task_policy: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Seed task scheduling configuration for an ecosystem.

    Args:
        db: Database session
        ecosystem: Ecosystem to configure
        task_schedule_overrides: Dict mapping task_name to override config
        task_policy: Ecosystem-wide task policy settings

    Returns:
        Summary of seeding operation

    Example task_schedule_overrides from ecosystem.yaml:
        settings:
          task_schedule_overrides:
            memory-extraction-every-15-minutes:
              enabled: true
              schedule_override: "*/30 * * * *"  # Every 30 mins instead of 15
            social-room-checkins-every-2-minutes:
              enabled: false  # Disable for this ecosystem

          task_policy:
            max_concurrent_tasks: 5
            max_tasks_per_hour: 50
            agent_can_create_tasks: true
            agent_max_tasks_per_day: 25
    """
    result = {
        "ecosystem_id": ecosystem.id,
        "ecosystem_slug": ecosystem.slug,
        "configs_created": 0,
        "configs_updated": 0,
        "policy_updated": False,
        "errors": [],
    }

    # Seed task overrides
    if task_schedule_overrides:
        for task_name, config in task_schedule_overrides.items():
            try:
                _seed_task_config(db, ecosystem.id, task_name, config, result)
            except Exception as e:
                logger.error(f"Error seeding task config {task_name} for {ecosystem.slug}: {e}")
                result["errors"].append({"task": task_name, "error": str(e)})

    # Seed task policy
    if task_policy:
        try:
            _seed_task_policy(db, ecosystem.id, task_policy, result)
        except Exception as e:
            logger.error(f"Error seeding task policy for {ecosystem.slug}: {e}")
            result["errors"].append({"policy": True, "error": str(e)})

    db.commit()

    logger.info(
        f"Task config seeding for {ecosystem.slug}: "
        f"{result['configs_created']} created, {result['configs_updated']} updated, "
        f"{len(result['errors'])} errors"
    )

    return result


def _seed_task_config(
    db: Session,
    ecosystem_id: int,
    task_name: str,
    config: Dict[str, Any],
    result: Dict[str, Any],
) -> None:
    """Seed a single task configuration."""
    # Find platform task
    platform_task = db.query(PlatformTaskDefinition).filter(
        PlatformTaskDefinition.task_name == task_name
    ).first()

    if not platform_task:
        logger.warning(f"Platform task not found: {task_name}")
        result["errors"].append({"task": task_name, "error": "Task not found"})
        return

    # Get or create config
    existing = db.query(EcosystemTaskConfig).filter(
        EcosystemTaskConfig.ecosystem_id == ecosystem_id,
        EcosystemTaskConfig.platform_task_id == platform_task.id,
    ).first()

    enabled = config.get("enabled", True)
    schedule_override = config.get("schedule_override")
    priority_override = config.get("priority_override")
    queue_override = config.get("queue_override")
    config_json = config.get("config", {})

    if existing:
        # Update existing
        existing.enabled = enabled
        if schedule_override is not None:
            existing.schedule_override = schedule_override
        if priority_override is not None:
            existing.priority_override = priority_override
        if queue_override is not None:
            existing.queue_override = queue_override
        if config_json:
            existing.config_json = {**(existing.config_json or {}), **config_json}
        result["configs_updated"] += 1
    else:
        # Create new
        new_config = EcosystemTaskConfig(
            ecosystem_id=ecosystem_id,
            platform_task_id=platform_task.id,
            enabled=enabled,
            schedule_override=schedule_override,
            priority_override=priority_override,
            queue_override=queue_override,
            config_json=config_json,
        )
        db.add(new_config)
        result["configs_created"] += 1


def _seed_task_policy(
    db: Session,
    ecosystem_id: int,
    policy_config: Dict[str, Any],
    result: Dict[str, Any],
) -> None:
    """Seed ecosystem task policy."""
    existing = db.query(EcosystemTaskPolicy).filter(
        EcosystemTaskPolicy.ecosystem_id == ecosystem_id
    ).first()

    if existing:
        # Update existing
        if "max_concurrent_tasks" in policy_config:
            existing.max_concurrent_tasks = policy_config["max_concurrent_tasks"]
        if "max_tasks_per_hour" in policy_config:
            existing.max_tasks_per_hour = policy_config["max_tasks_per_hour"]
        if "agent_can_create_tasks" in policy_config:
            existing.agent_can_create_tasks = policy_config["agent_can_create_tasks"]
        if "agent_max_tasks_per_day" in policy_config:
            existing.agent_max_tasks_per_day = policy_config["agent_max_tasks_per_day"]
        if "require_approval_for_cross_agent" in policy_config:
            existing.require_approval_for_cross_agent = policy_config["require_approval_for_cross_agent"]
        if "allowed_windows" in policy_config:
            existing.allowed_windows = policy_config["allowed_windows"]
        if "blackout_windows" in policy_config:
            existing.blackout_windows = policy_config["blackout_windows"]
    else:
        # Create new
        new_policy = EcosystemTaskPolicy(
            ecosystem_id=ecosystem_id,
            max_concurrent_tasks=policy_config.get("max_concurrent_tasks", 10),
            max_tasks_per_hour=policy_config.get("max_tasks_per_hour", 100),
            agent_can_create_tasks=policy_config.get("agent_can_create_tasks", True),
            agent_max_tasks_per_day=policy_config.get("agent_max_tasks_per_day", 50),
            require_approval_for_cross_agent=policy_config.get("require_approval_for_cross_agent", True),
            allowed_windows=policy_config.get("allowed_windows", []),
            blackout_windows=policy_config.get("blackout_windows", []),
        )
        db.add(new_policy)

    result["policy_updated"] = True


def seed_all_ecosystem_task_configs(db: Session) -> Dict[str, Any]:
    """
    Seed task configs for all active ecosystems from their YAML definitions.

    This is called during the seeding process after ecosystems are created.
    """
    results = []
    ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()  # noqa: E712

    for ecosystem in ecosystems:
        try:
            # Load ecosystem config from YAML
            config = _load_ecosystem_config(ecosystem.slug)
            if not config:
                continue

            settings = config.get("settings", {})
            task_schedule_overrides = settings.get("task_schedule_overrides")
            try:
                from modules.seeding.profile_schedule_overrides import (
                    merge_profile_platform_task_overrides,
                )

                task_schedule_overrides = merge_profile_platform_task_overrides(
                    ecosystem.slug,
                    task_schedule_overrides,
                )
            except Exception as merge_exc:
                logger.warning(
                    "Profile platform task override merge failed for %s: %s",
                    ecosystem.slug,
                    merge_exc,
                )
            task_policy = settings.get("task_policy")

            if task_schedule_overrides or task_policy:
                result = seed_ecosystem_task_configs(
                    db,
                    ecosystem,
                    task_schedule_overrides,
                    task_policy,
                )
                results.append(result)

        except Exception as e:
            logger.error(f"Error loading task config for {ecosystem.slug}: {e}")
            results.append({
                "ecosystem_slug": ecosystem.slug,
                "error": str(e),
            })

    return {
        "total_ecosystems": len(ecosystems),
        "configs_seeded": len([r for r in results if not r.get("error")]),
        "results": results,
    }
