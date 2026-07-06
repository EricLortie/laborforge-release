"""
Google Analytics Configuration Seeder

Automatically provisions Google Analytics 4 properties for each ecosystem
during the seed flow. Uses the GA Admin API to create properties and data
streams, storing measurement IDs directly in the database.

Features:
    - Auto-creates GA4 properties per ecosystem (if GCP is authenticated)
    - Falls back to environment variable for manual configuration
    - Platform-level tracking via admin ecosystem
    - Per-tenant tracking for multi-tenant deployments

Environment Variables (fallback when api_keys.yaml unset):
    GA_MEASUREMENT_ID - GA4 Measurement ID (G-XXXXXXXXXX)
    GA_API_SECRET     - Optional API secret for server-side events

Operator config (recommended):
    config/api_keys.yaml → google_analytics.measurement_id

Usage:
    from modules.seed_gcp_analytics import seed_gcp_analytics
    seed_gcp_analytics(db_session)

The seeder is called from seed_complete_database.py during initial setup.
"""

import logging
import os
from pathlib import Path
from typing import Optional

import yaml
from sqlalchemy.orm import Session

from modules.models import Ecosystem
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)

# Project root for launcher integration
PROJECT_ROOT = Path(__file__).parent.parent


def _resolve_env_variable(value: str) -> str:
    """
    Resolve ${VAR_NAME} placeholders to environment variable values.

    Args:
        value: String potentially containing ${VAR_NAME} placeholder

    Returns:
        Resolved value or empty string if not set
    """
    if not isinstance(value, str):
        return value

    if value.startswith("${") and value.endswith("}"):
        env_var = value[2:-1]
        resolved = os.getenv(env_var, "")
        return resolved

    return value


def _validate_measurement_id(measurement_id: str) -> bool:
    """
    Validate GA4 measurement ID format.

    GA4 measurement IDs follow the pattern: G-XXXXXXXXXX
    where X is alphanumeric (typically uppercase letters and numbers).

    Args:
        measurement_id: The ID to validate

    Returns:
        True if valid, False otherwise
    """
    if not measurement_id:
        return False

    if not measurement_id.startswith("G-"):
        return False

    # Should be G- followed by alphanumeric characters
    suffix = measurement_id[2:]
    if not suffix or len(suffix) < 8:
        return False

    return suffix.isalnum()


def _load_analytics_config() -> dict:
    """
    Load the GA configuration from YAML file.

    Returns:
        Configuration dictionary or empty dict if file not found
    """
    from modules.import_path_resolver import get_system_file
    config_path = get_system_file("gcp_analytics.yaml")

    if not config_path.exists():
        logger.warning(f"GA config file not found: {config_path}")
        return {}

    try:
        with open(config_path, "r", encoding="utf-8") as f:
            config = yaml.safe_load(f) or {}
        return config
    except Exception as e:
        logger.error(f"Error loading GA config: {e}")
        return {}


def seed_gcp_analytics(db: Session) -> dict:
    """
    Seed Google Analytics configuration for all ecosystems.

    This function attempts to automatically provision GA4 properties:
    1. If GCP is authenticated and GA Admin API is available:
       - Auto-creates a GA4 property per ecosystem
       - Creates web data streams to get measurement IDs
       - Stores measurement IDs in each ecosystem
    2. If auto-setup unavailable, falls back to environment variable:
       - Uses GA_MEASUREMENT_ID for admin ecosystem only

    Args:
        db: SQLAlchemy database session

    Returns:
        Summary dict with configured slug(s) and source.
    """
    logger.info("Seeding Google Analytics configuration...")
    summary: dict = {
        "configured": False,
        "source": None,
        "admin_measurement_id": None,
        "ecosystems_configured": 0,
    }

    # Load YAML config for tracking/privacy settings
    config = _load_analytics_config()
    ga4_config = config.get("analytics", {}).get("ga4", {})

    # Get all ecosystems
    ecosystems = db.query(Ecosystem).all()
    if not ecosystems:
        logger.warning("No ecosystems found - skipping GA setup")
        summary["skipped_reason"] = "no_ecosystems"
        return summary

    # Seed the GA4 numeric property ID (read path) onto the admin ecosystem.
    # Independent of measurement-id tracking config; the Data API reader needs it.
    summary["property_id_configured"] = bool(_seed_property_id(db, ga4_config))

    # Try automatic GA setup first (requires GCP auth)
    auto_setup_success = False
    try:
        auto_setup_success = _try_auto_setup_ga(db, ecosystems, ga4_config)
    except Exception as e:
        logger.warning(f"GA auto-setup failed: {e}")
        logger.info("Falling back to environment variable configuration")

    if auto_setup_success:
        logger.info("Google Analytics auto-setup complete")
        summary["configured"] = True
        summary["source"] = "gcp_auto_setup"
        summary.update(_ga_seed_summary(db))
        return summary

    # Fallback: Use environment variable for admin ecosystem only
    _fallback_env_setup(db, ga4_config)
    summary.update(_ga_seed_summary(db))
    if summary.get("admin_measurement_id"):
        summary["configured"] = True
        summary["source"] = _infer_configured_source()
    else:
        summary["skipped_reason"] = "no_measurement_id"
    return summary


def _ga_seed_summary(db: Session) -> dict:
    """Return a post-seed GA snapshot for logging and verification."""
    admin = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
    configured = (
        db.query(Ecosystem)
        .filter(Ecosystem.ga_measurement_id.isnot(None))
        .filter(Ecosystem.ga_measurement_id != "")
        .count()
    )
    return {
        "admin_measurement_id": admin.ga_measurement_id if admin else None,
        "ecosystems_configured": configured,
    }


def _load_api_keys_ga_config() -> dict:
    """
    Load platform GA settings from config/api_keys.yaml (same file as LLM keys).

    The measurement ID is public (embedded in the browser); this keeps all
    pre-reset operator config in one place.
    """
    config_path = PROJECT_ROOT / "config" / "api_keys.yaml"
    if not config_path.exists():
        return {}

    try:
        with open(config_path, "r", encoding="utf-8") as handle:
            config = yaml.safe_load(handle) or {}
    except Exception as exc:
        logger.warning("Could not read google_analytics from api_keys.yaml: %s", exc)
        return {}

    if not isinstance(config, dict):
        return {}

    ga_block = config.get("google_analytics") or {}
    if not isinstance(ga_block, dict):
        return {}

    measurement_id = str(ga_block.get("measurement_id") or "").strip()
    if not measurement_id or measurement_id == "placeholder":
        measurement_id = ""

    api_secret = str(ga_block.get("api_secret") or "").strip()
    if api_secret == "placeholder":
        api_secret = ""

    property_id = str(ga_block.get("property_id") or "").strip()
    if property_id == "placeholder":
        property_id = ""

    result: dict = {}
    if measurement_id:
        result["measurement_id"] = measurement_id
    if api_secret:
        result["api_secret"] = api_secret
    if property_id:
        result["property_id"] = property_id
    return result


def _validate_property_id(property_id: str) -> bool:
    """Validate a GA4 *numeric* property ID (Data API target).

    Distinct from the ``G-XXXX`` measurement ID used for browser tracking — the
    Data API reports by numeric property ID, optionally ``properties/<id>``.
    """
    if not property_id:
        return False
    pid = property_id.strip()
    if pid.startswith("properties/"):
        pid = pid[len("properties/"):]
    return pid.isdigit() and len(pid) >= 6


def _resolve_platform_measurement_id(ga4_config: dict) -> tuple[str, Optional[str]]:
    """
    Resolve the platform (admin) measurement ID.

    Priority: api_keys.yaml -> gcp_analytics env placeholder -> GA_MEASUREMENT_ID env.
    """
    api_keys_ga = _load_api_keys_ga_config()
    measurement_id = api_keys_ga.get("measurement_id", "")
    if measurement_id and _validate_measurement_id(measurement_id):
        return measurement_id, "api_keys"

    measurement_id_template = ga4_config.get("measurement_id", "${GA_MEASUREMENT_ID}")
    measurement_id = _resolve_env_variable(measurement_id_template)
    if not measurement_id:
        measurement_id = os.getenv("GA_MEASUREMENT_ID", "")

    if measurement_id and _validate_measurement_id(measurement_id):
        source = "env" if os.getenv("GA_MEASUREMENT_ID") else "yaml_env"
        return measurement_id, source

    return "", None


def _resolve_platform_property_id(ga4_config: dict) -> tuple[str, Optional[str]]:
    """Resolve the platform (admin) GA4 numeric property ID for the read path.

    Priority: api_keys.yaml ``google_analytics.property_id`` -> gcp_analytics env
    placeholder -> ``GA_PROPERTY_ID`` env (pushable via ``lf prod-secret``).
    """
    api_keys_ga = _load_api_keys_ga_config()
    property_id = api_keys_ga.get("property_id", "")
    if property_id and _validate_property_id(property_id):
        return property_id, "api_keys"

    property_template = ga4_config.get("property_id", "${GA_PROPERTY_ID}")
    property_id = _resolve_env_variable(property_template)
    if not property_id:
        property_id = os.getenv("GA_PROPERTY_ID", "")

    if property_id and _validate_property_id(property_id):
        return property_id, "env" if os.getenv("GA_PROPERTY_ID") else "yaml_env"

    return "", None


def _apply_property_id(ecosystem: Ecosystem, property_id: str) -> None:
    """Store the GA4 numeric property ID under settings.analytics.ga4.property_id.

    Kept in JSONB settings (alongside tracking/privacy) rather than a dedicated
    column — it is read only by the low-frequency snapshot task, so no migration.
    """
    if not property_id:
        return
    settings = ecosystem.settings or {}
    analytics = settings.get("analytics") or {}
    ga4 = analytics.get("ga4") or {}
    ga4["property_id"] = property_id
    analytics["ga4"] = ga4
    settings["analytics"] = analytics
    ecosystem.settings = settings


def _seed_property_id(db: Session, ga4_config: dict) -> Optional[str]:
    """Resolve + persist the platform GA4 property ID onto the admin ecosystem."""
    property_id, source = _resolve_platform_property_id(ga4_config)
    if not property_id:
        return None
    admin = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
    if not admin:
        return None
    _apply_property_id(admin, property_id)
    try:
        db.commit()
        logger.info("Configured GA4 property ID (read path) from %s", source)
        return property_id
    except Exception as e:
        db.rollback()
        logger.error("Failed to save GA4 property ID: %s", e)
        return None


def _infer_configured_source() -> Optional[str]:
    """Best-effort source tag for post-seed summaries."""
    if os.getenv("LABORFORGE_GA_MEASUREMENT_IDS"):
        return "env_map"
    if _load_api_keys_ga_config().get("measurement_id"):
        return "api_keys"
    if os.getenv("GA_MEASUREMENT_ID"):
        return "env"
    return "database"


def _try_auto_setup_ga(db: Session, ecosystems: list, ga4_config: dict) -> bool:
    """
    Attempt automatic GA property creation using GCP credentials.

    Returns True if successful, False if auto-setup not available.
    """
    try:
        # Import the GA setup module (migrated from deprecated installer)
        from scripts.cloud.gcp_analytics_setup import (
            check_gcp_ga_available,
            auto_setup_ga_for_ecosystems,
        )
    except ImportError as e:
        logger.debug(f"GA auto-setup module not available: {e}")
        return False

    # Check if GCP/GA is available
    available, message = check_gcp_ga_available(PROJECT_ROOT)
    if not available:
        logger.info(f"GA auto-setup not available: {message}")
        return False

    logger.info(f"GA auto-setup available: {message}")

    # Prepare ecosystem data for auto-setup
    eco_data = [
        {"id": eco.id, "name": eco.name, "slug": eco.slug}
        for eco in ecosystems
    ]

    # Get base domain from config or default
    base_domain = ga4_config.get("base_domain", "laborforge.io")

    # Run auto-setup
    measurement_ids = auto_setup_ga_for_ecosystems(
        PROJECT_ROOT,
        eco_data,
        base_domain=base_domain,
    )

    if not measurement_ids:
        logger.warning("GA auto-setup returned no measurement IDs")
        return False

    # Store measurement IDs in database
    for eco in ecosystems:
        if eco.slug in measurement_ids:
            measurement_id = measurement_ids[eco.slug]
            if eco.ga_measurement_id != measurement_id:
                old_id = eco.ga_measurement_id
                eco.ga_measurement_id = measurement_id
                if old_id:
                    logger.info(f"Updated GA for {eco.slug}: {old_id} -> {measurement_id}")
                else:
                    logger.info(f"Configured GA for {eco.slug}: {measurement_id}")

    # Apply tracking/privacy settings to admin ecosystem
    admin_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
    if admin_ecosystem:
        _apply_ga_settings(admin_ecosystem, ga4_config)

    try:
        db.commit()
        return True
    except Exception as e:
        db.rollback()
        logger.error(f"Failed to save GA configuration: {e}")
        return False


def _fallback_env_setup(db: Session, ga4_config: dict) -> None:
    """
    Manual GA setup from operator config.

    Priority:
      1. LABORFORGE_GA_MEASUREMENT_IDS (JSON slug map, launcher wizard)
      2. config/api_keys.yaml ``google_analytics.measurement_id``
      3. GA_MEASUREMENT_ID environment variable
    """
    import json as json_module

    # Check for pre-configured measurement IDs from launcher (JSON dict)
    ga_ids_json = os.getenv("LABORFORGE_GA_MEASUREMENT_IDS", "")
    if ga_ids_json:
        try:
            measurement_ids = json_module.loads(ga_ids_json)
            if measurement_ids and isinstance(measurement_ids, dict):
                logger.info(f"Found pre-configured GA measurement IDs for {len(measurement_ids)} ecosystem(s)")
                _apply_measurement_ids_to_ecosystems(db, measurement_ids, ga4_config)
                return
        except json_module.JSONDecodeError as e:
            logger.warning(f"Invalid LABORFORGE_GA_MEASUREMENT_IDS JSON: {e}")

    measurement_id, source = _resolve_platform_measurement_id(ga4_config)

    if not measurement_id:
        logger.info(
            "Google Analytics not configured — add google_analytics.measurement_id to "
            "config/api_keys.yaml (recommended) or set GA_MEASUREMENT_ID before reset. "
            "See docs/features/GOOGLE_ANALYTICS.md"
        )
        return

    if not _validate_measurement_id(measurement_id):
        logger.warning(f"Invalid GA measurement ID format: {measurement_id}")
        logger.warning("Expected format: G-XXXXXXXXXX")
        return

    logger.info("Using GA measurement ID from %s", source)

    # Get admin ecosystem
    admin_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()

    if not admin_ecosystem:
        logger.warning(f"Admin ecosystem (ID {ADMIN_ECOSYSTEM_ID}) not found - skipping GA setup")
        return

    # Check if already configured with same ID
    if admin_ecosystem.ga_measurement_id == measurement_id:
        logger.info(f"GA measurement ID already configured: {measurement_id}")
        return

    # Update admin ecosystem
    old_id = admin_ecosystem.ga_measurement_id
    admin_ecosystem.ga_measurement_id = measurement_id

    # Apply settings
    _apply_ga_settings(admin_ecosystem, ga4_config)

    try:
        db.commit()
        if old_id:
            logger.info(f"Updated GA measurement ID: {old_id} -> {measurement_id}")
        else:
            logger.info(f"Configured GA measurement ID: {measurement_id}")
    except Exception as e:
        db.rollback()
        logger.error(f"Failed to save GA configuration: {e}")
        raise

    logger.info("Google Analytics configuration complete (fallback mode)")


def _apply_measurement_ids_to_ecosystems(db: Session, measurement_ids: dict, ga4_config: dict) -> None:
    """
    Apply pre-configured measurement IDs to ecosystems.

    Args:
        db: Database session
        measurement_ids: Dict of ecosystem_slug -> measurement_id
        ga4_config: GA configuration from YAML
    """
    ecosystems = db.query(Ecosystem).all()
    updated_count = 0

    for eco in ecosystems:
        if eco.slug in measurement_ids:
            measurement_id = measurement_ids[eco.slug]

            if not _validate_measurement_id(measurement_id):
                logger.warning(f"Invalid measurement ID for {eco.slug}: {measurement_id}")
                continue

            if eco.ga_measurement_id != measurement_id:
                old_id = eco.ga_measurement_id
                eco.ga_measurement_id = measurement_id
                updated_count += 1
                if old_id:
                    logger.info(f"Updated GA for {eco.slug}: {old_id} -> {measurement_id}")
                else:
                    logger.info(f"Configured GA for {eco.slug}: {measurement_id}")

    # Apply tracking/privacy settings to admin ecosystem
    admin_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
    if admin_ecosystem:
        _apply_ga_settings(admin_ecosystem, ga4_config)

    try:
        db.commit()
        logger.info(f"GA configuration complete: {updated_count} ecosystem(s) updated")
    except Exception as e:
        db.rollback()
        logger.error(f"Failed to save GA configuration: {e}")
        raise


def _apply_ga_settings(ecosystem: Ecosystem, ga4_config: dict) -> None:
    """
    Apply tracking and privacy settings to an ecosystem.
    """
    tracking_config = ga4_config.get("tracking", {})
    privacy_config = ga4_config.get("privacy", {})

    if tracking_config or privacy_config:
        settings = ecosystem.settings or {}

        # Store GA-specific settings under analytics key
        settings["analytics"] = {
            "ga4": {
                "tracking": tracking_config,
                "privacy": privacy_config,
                "debug_mode": ga4_config.get("debug_mode", False),
            }
        }

        ecosystem.settings = settings
        logger.info(f"Applied GA tracking/privacy settings to {ecosystem.slug}")


def get_ga_measurement_id(db: Session, ecosystem_id: Optional[int] = None) -> Optional[str]:
    """
    Get the GA measurement ID for tracking.

    This implements the cascading logic:
    1. If ecosystem_id provided and has its own GA ID, return it
    2. Otherwise, fall back to admin ecosystem GA ID

    Args:
        db: Database session
        ecosystem_id: Optional ecosystem to check for override

    Returns:
        Measurement ID or None if not configured
    """
    # Check ecosystem-specific first
    if ecosystem_id and ecosystem_id != ADMIN_ECOSYSTEM_ID:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if ecosystem and ecosystem.ga_measurement_id:
            return ecosystem.ga_measurement_id

    # Fall back to admin ecosystem
    admin_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
    if admin_ecosystem:
        return admin_ecosystem.ga_measurement_id

    return None


def get_ga_property_id(db: Session, ecosystem_id: Optional[int] = None) -> Optional[str]:
    """Get the GA4 numeric property ID for the Data API read path (cascading).

    Ecosystem-specific ``settings.analytics.ga4.property_id`` if set, else the
    admin ecosystem's. Returns None when no provider/property is configured —
    callers treat that as "no analytics provider for this scope".
    """
    def _from(eco: Optional[Ecosystem]) -> Optional[str]:
        if not eco or not eco.settings:
            return None
        ga4 = (eco.settings.get("analytics", {}) or {}).get("ga4", {}) or {}
        pid = ga4.get("property_id")
        return str(pid) if pid else None

    if ecosystem_id and ecosystem_id != ADMIN_ECOSYSTEM_ID:
        eco = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        pid = _from(eco)
        if pid:
            return pid

    admin = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
    return _from(admin)


def get_ga_config(db: Session, ecosystem_id: Optional[int] = None) -> dict:
    """
    Get the full GA configuration including tracking and privacy settings.

    Args:
        db: Database session
        ecosystem_id: Optional ecosystem for config lookup

    Returns:
        Configuration dictionary with measurement_id, tracking, and privacy settings
    """
    result = {
        "measurement_id": None,
        "property_id": None,
        "tracking": {},
        "privacy": {},
        "debug_mode": False,
    }

    # Get measurement ID + numeric property ID (with cascading)
    result["measurement_id"] = get_ga_measurement_id(db, ecosystem_id)
    result["property_id"] = get_ga_property_id(db, ecosystem_id)

    # Get settings from admin ecosystem (these cascade to all)
    admin_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
    if admin_ecosystem and admin_ecosystem.settings:
        analytics_settings = admin_ecosystem.settings.get("analytics", {}).get("ga4", {})
        result["tracking"] = analytics_settings.get("tracking", {})
        result["privacy"] = analytics_settings.get("privacy", {})
        result["debug_mode"] = analytics_settings.get("debug_mode", False)

    # Check for ecosystem-specific overrides
    if ecosystem_id and ecosystem_id != ADMIN_ECOSYSTEM_ID:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if ecosystem and ecosystem.settings:
            eco_analytics = ecosystem.settings.get("analytics", {}).get("ga4", {})
            # Merge tracking overrides
            if "tracking" in eco_analytics:
                result["tracking"] = {**result["tracking"], **eco_analytics["tracking"]}
            if "privacy" in eco_analytics:
                result["privacy"] = {**result["privacy"], **eco_analytics["privacy"]}

    return result


def verify_ga_analytics_seed(db: Session) -> dict:
    """
    Post-seed verification for browser analytics configuration.

    Warns (does not fail seed) when production runs without a measurement ID.
    """
    env = (os.getenv("ENVIRONMENT") or os.getenv("LABORFORGE_ENV") or "unknown").strip().lower()
    is_production = env in {"production", "prod"}
    summary = _ga_seed_summary(db)
    configured = bool(summary.get("admin_measurement_id"))
    warnings: list[str] = []

    if is_production and not configured:
        warnings.append(
            "Production seed completed without Google Analytics. Add "
            "google_analytics.measurement_id to config/api_keys.yaml (or GA_MEASUREMENT_ID "
            "in docker/.env) and re-seed. See docs/features/GOOGLE_ANALYTICS.md."
        )
        logger.warning(warnings[0])

    source = _infer_configured_source() if configured else None

    return {
        "environment": env,
        "configured": configured,
        "source": source,
        "status": "ok" if configured or not is_production else "missing",
        "warnings": warnings,
        **summary,
    }


# CLI entry point for testing
if __name__ == "__main__":
    import sys
    from modules.database import SessionLocal

    logging.basicConfig(level=logging.INFO)

    db = SessionLocal()
    try:
        seed_gcp_analytics(db)

        # Test retrieval
        config = get_ga_config(db)
        print(f"\nCurrent GA Configuration:")
        print(f"  Measurement ID: {config['measurement_id']}")
        print(f"  Tracking: {config['tracking']}")
        print(f"  Privacy: {config['privacy']}")
    finally:
        db.close()
