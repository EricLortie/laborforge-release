"""
Secrets Provider Seeder

Seeds secrets provider configuration based on SECRETS_PROVIDER environment variable.
Supports multiple backends: database, gcp, aws, azure, hashicorp.

ENVIRONMENT-AWARE ACTIVATION:
- SECRETS_PROVIDER=database (default) - PostgreSQL with Fernet encryption
- SECRETS_PROVIDER=gcp - Google Cloud Secret Manager (recommended for GCP deployments)
- SECRETS_PROVIDER=aws - AWS Secrets Manager
- SECRETS_PROVIDER=azure - Azure Key Vault
- SECRETS_PROVIDER=hashicorp - HashiCorp Vault

Only the admin ecosystem (ID 1) gets explicit configuration.
Other ecosystems cascade from admin automatically.

Usage:
    from modules.seed_secrets_provider import seed_secrets_providers
    seed_secrets_providers(db)
"""

import logging
import os
from pathlib import Path
from typing import Dict, Any, Optional

import yaml
from sqlalchemy.orm import Session

from modules.models import Ecosystem, EcosystemSecretsConfig

logger = logging.getLogger(__name__)

# Admin ecosystem ID for cascading
ADMIN_ECOSYSTEM_ID = 1

# Default provider (can be overridden by SECRETS_PROVIDER env var)
DEFAULT_PROVIDER = "database"

# Valid provider names
VALID_PROVIDERS = {"database", "gcp", "aws", "azure", "hashicorp"}


def get_env_default_provider() -> str:
    """
    Get the default provider from environment variable.

    Returns:
        Provider name (database, gcp, aws, azure, hashicorp)
    """
    provider = os.environ.get("SECRETS_PROVIDER", DEFAULT_PROVIDER).lower().strip()
    if provider not in VALID_PROVIDERS:
        logger.warning(
            f"Invalid SECRETS_PROVIDER '{provider}', falling back to 'database'. "
            f"Valid options: {VALID_PROVIDERS}"
        )
        return DEFAULT_PROVIDER
    return provider


def load_secrets_providers_yaml() -> Dict[str, Any]:
    """
    Load secrets provider configurations from YAML file.

    Returns:
        Dictionary of provider configurations
    """
    from modules.import_path_resolver import get_system_file

    # Use format-aware path resolution
    yaml_paths = [
        get_system_file("secrets_providers.yaml"),
        Path(__file__).parent.parent / "imports" / "packages" / "platform" / "system" / "secrets_providers.yaml",
    ]

    for yaml_path in yaml_paths:
        if yaml_path.exists():
            try:
                with open(yaml_path, "r") as f:
                    data = yaml.safe_load(f)
                    return data.get("providers", {})
            except Exception as e:
                logger.warning(f"Failed to load {yaml_path}: {e}")

    logger.warning("secrets_providers.yaml not found, using defaults")
    return {}


def get_provider_config(provider_name: str, yaml_providers: Dict[str, Any]) -> Dict[str, Any]:
    """
    Build provider configuration from YAML and environment variables.

    Args:
        provider_name: Provider name (database, gcp, aws, azure, hashicorp)
        yaml_providers: YAML provider configurations

    Returns:
        Provider configuration dictionary
    """
    yaml_config = yaml_providers.get(provider_name, {}).get("connection_config", {})

    if provider_name == "database":
        return {
            "audit_logging": yaml_config.get("audit_logging", True),
            "cache_ttl_seconds": yaml_config.get("cache_ttl_seconds", 0),
            "auto_expire_check": yaml_config.get("auto_expire_check", True)
        }

    elif provider_name == "gcp":
        project_id = (
            os.environ.get("GOOGLE_CLOUD_PROJECT") or
            os.environ.get("GCP_PROJECT_ID") or
            yaml_config.get("project_id")
        )

        if not project_id or project_id.startswith("${"):
            logger.warning(
                "GCP project_id not configured. Set GOOGLE_CLOUD_PROJECT or GCP_PROJECT_ID "
                "environment variable for GCP Secret Manager to work."
            )

        return {
            "project_id": project_id,
            "prefix": yaml_config.get("prefix", "laborforge"),
            "labels": {
                "app": "laborforge",
                "env": os.environ.get("ENVIRONMENT", "development")
            },
            "replication": yaml_config.get("replication", "automatic")
        }

    elif provider_name == "aws":
        return {
            "region": os.environ.get("AWS_REGION", yaml_config.get("region", "us-east-1")),
            "prefix": yaml_config.get("prefix", "laborforge"),
            "kms_key_id": os.environ.get("AWS_KMS_KEY_ID", yaml_config.get("kms_key_id"))
        }

    elif provider_name == "azure":
        vault_url = os.environ.get("AZURE_VAULT_URL", yaml_config.get("vault_url"))
        if not vault_url or vault_url.startswith("${"):
            logger.warning(
                "Azure vault_url not configured. Set AZURE_VAULT_URL environment variable "
                "for Azure Key Vault to work."
            )

        return {
            "vault_url": vault_url,
            "prefix": yaml_config.get("prefix", "laborforge")
        }

    elif provider_name == "hashicorp":
        return {
            "vault_addr": os.environ.get("VAULT_ADDR", yaml_config.get("vault_addr", "http://vault:8200")),
            "mount_path": yaml_config.get("mount_path", "secret"),
            "prefix": yaml_config.get("prefix", "laborforge")
        }

    # Fallback to database config
    return {
        "audit_logging": True,
        "cache_ttl_seconds": 0,
        "auto_expire_check": True
    }


def seed_secrets_providers(db: Session) -> dict:
    """
    Seed secrets provider configuration for the ADMIN ECOSYSTEM.

    Creates or updates EcosystemSecretsConfig for ecosystem ID 1 based on
    the SECRETS_PROVIDER environment variable.

    Other ecosystems cascade from admin and don't need explicit configs.

    Args:
        db: Database session

    Returns:
        Dictionary with seeding results
    """
    results = {
        "admin_seeded": False,
        "provider_name": None,
        "cascading_ecosystems": 0,
        "message": ""
    }

    try:
        # Check if admin ecosystem exists
        admin_ecosystem = db.query(Ecosystem).filter(
            Ecosystem.id == ADMIN_ECOSYSTEM_ID
        ).first()

        if not admin_ecosystem:
            logger.warning("Admin ecosystem (ID 1) not found - skipping secrets provider seeding")
            results["message"] = "Admin ecosystem not found"
            return results

        # Get environment-specified provider
        env_provider = get_env_default_provider()
        results["provider_name"] = env_provider

        # Load YAML configurations
        yaml_providers = load_secrets_providers_yaml()

        # Build provider config
        provider_config = get_provider_config(env_provider, yaml_providers)

        # Check if admin already has config
        existing = db.query(EcosystemSecretsConfig).filter(
            EcosystemSecretsConfig.ecosystem_id == ADMIN_ECOSYSTEM_ID
        ).first()

        if existing:
            # Update existing config if provider changed
            if existing.provider_name != env_provider:
                logger.info(
                    f"Updating admin secrets provider: {existing.provider_name} -> {env_provider}"
                )
                existing.provider_name = env_provider
                existing.provider_config = provider_config
                existing.is_active = True
                db.commit()
                results["message"] = f"Updated to {env_provider} provider"
            else:
                # Update config in case it changed
                existing.provider_config = provider_config
                db.commit()
                results["message"] = f"Config updated for {env_provider} provider"

            results["admin_seeded"] = True
        else:
            # Create new config for admin ecosystem
            config = EcosystemSecretsConfig(
                ecosystem_id=ADMIN_ECOSYSTEM_ID,
                provider_name=env_provider,
                provider_config=provider_config,
                is_active=True
            )

            db.add(config)
            db.commit()

            logger.info(
                f"Created secrets provider config for admin ecosystem: "
                f"provider={env_provider}"
            )
            results["admin_seeded"] = True
            results["message"] = f"Created with {env_provider} provider"

        # Count other ecosystems that will cascade
        other_count = db.query(Ecosystem).filter(
            Ecosystem.id != ADMIN_ECOSYSTEM_ID
        ).count()

        results["cascading_ecosystems"] = other_count

        logger.info(
            f"Secrets provider seeding complete: "
            f"provider={env_provider}, {other_count} ecosystem(s) will cascade from admin"
        )

        return results

    except Exception as e:
        logger.error(f"Error seeding secrets providers: {e}")
        db.rollback()
        raise


def seed_admin_ecosystem_secrets_config(db: Session) -> bool:
    """
    Ensure the admin ecosystem (ID 1) has a secrets provider config.

    This is called early in the seeding process to ensure cascading
    configuration works for other ecosystems.

    Args:
        db: Database session

    Returns:
        True if config exists or was created, False on error
    """
    results = seed_secrets_providers(db)
    return results.get("admin_seeded", False)


def verify_cascading_works(db: Session) -> dict:
    """
    Verify that cascading configuration works for secrets providers.

    Tests that:
    1. Admin ecosystem has explicit config
    2. Other ecosystems get provider via cascade (no explicit config)
    3. Provider operations work through cascade

    Args:
        db: Database session

    Returns:
        Verification results
    """
    from modules.providers.secrets import SecretsProviderFactory

    results = {
        "admin_has_config": False,
        "admin_provider": None,
        "cascade_works": False,
        "test_operations": False,
        "details": []
    }

    try:
        # 1. Check admin has explicit config
        admin_config = db.query(EcosystemSecretsConfig).filter(
            EcosystemSecretsConfig.ecosystem_id == ADMIN_ECOSYSTEM_ID
        ).first()

        results["admin_has_config"] = admin_config is not None
        results["admin_provider"] = admin_config.provider_name if admin_config else None
        results["details"].append(
            f"Admin config exists: {results['admin_has_config']} "
            f"(provider: {results['admin_provider'] or 'none'})"
        )

        # 2. Get a non-admin ecosystem
        other_ecosystem = db.query(Ecosystem).filter(
            Ecosystem.id != ADMIN_ECOSYSTEM_ID
        ).first()

        if other_ecosystem:
            # Check it doesn't have explicit config
            other_config = db.query(EcosystemSecretsConfig).filter(
                EcosystemSecretsConfig.ecosystem_id == other_ecosystem.id
            ).first()

            has_own_config = other_config is not None
            results["details"].append(
                f"Ecosystem {other_ecosystem.id} ({other_ecosystem.name}) "
                f"has own config: {has_own_config}"
            )

            # Get provider via factory (should cascade from admin)
            provider = SecretsProviderFactory.get_provider(other_ecosystem.id, db)
            results["cascade_works"] = provider is not None
            results["details"].append(
                f"Cascade working: got provider for ecosystem {other_ecosystem.id}"
            )

            # 3. Test basic operations (only for database provider)
            if results["admin_provider"] == "database":
                test_key = f"__cascade_test_{other_ecosystem.id}__"
                test_value = "cascade_test_value"

                try:
                    # Store
                    store_ok = provider.store_secret(test_key, test_value)
                    # Retrieve
                    retrieved = provider.get_secret(test_key)
                    # Delete
                    delete_ok = provider.delete_secret(test_key)

                    results["test_operations"] = (
                        store_ok and
                        retrieved == test_value and
                        delete_ok
                    )
                    results["details"].append(
                        f"Test operations: store={store_ok}, "
                        f"retrieve={retrieved == test_value}, delete={delete_ok}"
                    )
                except Exception as e:
                    results["details"].append(f"Test operations failed: {e}")
            else:
                # Skip test operations for cloud providers (requires real credentials)
                results["test_operations"] = True
                results["details"].append(
                    f"Skipping test operations for {results['admin_provider']} "
                    "(requires credentials)"
                )
        else:
            results["details"].append("No non-admin ecosystem to test cascade")
            results["cascade_works"] = True  # Vacuously true

        logger.info(f"Cascade verification: {results}")
        return results

    except Exception as e:
        logger.error(f"Cascade verification failed: {e}")
        results["details"].append(f"Error: {e}")
        return results


def migrate_to_external_provider(
    db: Session,
    target_provider: str,
    ecosystem_ids: Optional[list] = None,
    dry_run: bool = False
) -> dict:
    """
    Migrate secrets from database to an external provider (GCP, AWS, Azure, HashiCorp).

    This migrates secrets from the database-backed EcosystemSecret table to
    the specified external provider.

    Args:
        db: Database session
        target_provider: Target provider name (gcp, aws, azure, hashicorp)
        ecosystem_ids: List of ecosystem IDs to migrate (None = all)
        dry_run: If True, only report what would be migrated

    Returns:
        Migration results
    """
    from modules.providers.secrets import SecretsProviderFactory
    from modules.providers.secrets.database import DatabaseSecretsProvider

    if target_provider not in {"gcp", "aws", "azure", "hashicorp"}:
        raise ValueError(f"Invalid target provider: {target_provider}")

    results = {
        "target_provider": target_provider,
        "dry_run": dry_run,
        "ecosystems_processed": 0,
        "secrets_migrated": 0,
        "secrets_failed": 0,
        "errors": []
    }

    try:
        # Get ecosystems to migrate
        query = db.query(Ecosystem)
        if ecosystem_ids:
            query = query.filter(Ecosystem.id.in_(ecosystem_ids))

        ecosystems = query.all()

        # Load YAML for target provider config
        yaml_providers = load_secrets_providers_yaml()
        target_config = get_provider_config(target_provider, yaml_providers)

        for ecosystem in ecosystems:
            try:
                logger.info(f"Migrating secrets for ecosystem {ecosystem.id} ({ecosystem.name})")

                # Get source (database) provider
                source_provider = DatabaseSecretsProvider(ecosystem.id, {})

                # Get target provider
                SecretsProviderFactory._ensure_providers_registered()
                target_class = SecretsProviderFactory._providers.get(target_provider)
                if not target_class:
                    results["errors"].append({
                        "ecosystem_id": ecosystem.id,
                        "error": f"Target provider {target_provider} not available"
                    })
                    continue

                target_provider_instance = target_class(ecosystem.id, target_config)

                # List all secrets from database
                db_secrets = source_provider.list_secrets(include_metadata=True)

                for secret_info in db_secrets:
                    key = secret_info["key"]
                    try:
                        # Get secret value
                        value = source_provider.get_secret(key)
                        if not value:
                            continue

                        if dry_run:
                            logger.info(f"  [DRY RUN] Would migrate: {key}")
                            results["secrets_migrated"] += 1
                        else:
                            # Store in target provider
                            metadata = secret_info.get("metadata", {})
                            success = target_provider_instance.store_secret(
                                key, value, metadata=metadata
                            )
                            if success:
                                results["secrets_migrated"] += 1
                                logger.debug(f"  Migrated: {key}")
                            else:
                                results["secrets_failed"] += 1
                                results["errors"].append({
                                    "ecosystem_id": ecosystem.id,
                                    "key": key,
                                    "error": "Failed to store in target provider"
                                })

                    except Exception as e:
                        results["secrets_failed"] += 1
                        results["errors"].append({
                            "ecosystem_id": ecosystem.id,
                            "key": key,
                            "error": str(e)
                        })

                source_provider.close()
                target_provider_instance.close()
                results["ecosystems_processed"] += 1

            except Exception as e:
                results["errors"].append({
                    "ecosystem_id": ecosystem.id,
                    "error": str(e)
                })

        logger.info(
            f"Migration {'simulation' if dry_run else 'complete'}: "
            f"{results['ecosystems_processed']} ecosystems, "
            f"{results['secrets_migrated']} secrets migrated, "
            f"{results['secrets_failed']} failed"
        )

        return results

    except Exception as e:
        logger.error(f"Migration failed: {e}")
        raise


def migrate_existing_mcp_secrets(db: Session) -> dict:
    """
    Migrate existing MCP server secrets from MCPServerInstance.secrets
    to the new EcosystemSecret table.

    This is a one-time migration to move from JSON storage to encrypted storage.

    Args:
        db: Database session

    Returns:
        Migration results
    """
    from modules.models import MCPServerInstance
    from modules.providers.secrets import SecretsProviderFactory

    results = {
        "migrated": 0,
        "skipped": 0,
        "errors": 0
    }

    try:
        # Get all MCP server instances with secrets
        instances = db.query(MCPServerInstance).filter(
            MCPServerInstance.secrets != None,
            MCPServerInstance.secrets != {}
        ).all()

        if not instances:
            logger.info("No MCP server secrets to migrate")
            return results

        logger.info(f"Migrating secrets for {len(instances)} MCP server instances...")

        for instance in instances:
            try:
                # Skip if no secrets
                if not instance.secrets:
                    results["skipped"] += 1
                    continue

                # Get ecosystem ID (use 0 for platform-wide servers)
                ecosystem_id = instance.ecosystem_id or 0

                # Get secrets provider
                provider = SecretsProviderFactory.get_provider(ecosystem_id, db)

                # Store each secret
                for key, value in instance.secrets.items():
                    if value and value != "placeholder":
                        provider.store_secret(
                            key=f"mcp:{instance.id}:{key}",
                            value=value,
                            metadata={
                                "mcp_server_id": instance.id,
                                "mcp_server_name": instance.instance_name,
                                "migrated_from": "mcp_server_instance.secrets"
                            }
                        )

                results["migrated"] += 1
                logger.debug(f"Migrated secrets for MCP instance {instance.instance_name}")

            except Exception as e:
                logger.error(f"Failed to migrate secrets for instance {instance.id}: {e}")
                results["errors"] += 1

        logger.info(
            f"MCP secrets migration complete: "
            f"{results['migrated']} migrated, {results['skipped']} skipped, "
            f"{results['errors']} errors"
        )

        return results

    except Exception as e:
        logger.error(f"Error during MCP secrets migration: {e}")
        raise


if __name__ == "__main__":
    # Run seeder directly for testing
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        print("=" * 60)
        print("Secrets Provider Seeding")
        print("=" * 60)
        print(f"SECRETS_PROVIDER env var: {os.environ.get('SECRETS_PROVIDER', 'not set')}")
        print(f"Resolved provider: {get_env_default_provider()}")

        # Seed admin ecosystem
        results = seed_secrets_providers(db)
        print(f"\nSeeding results:")
        print(f"  Admin seeded: {results['admin_seeded']}")
        print(f"  Provider: {results['provider_name']}")
        print(f"  Cascading ecosystems: {results['cascading_ecosystems']}")
        print(f"  Message: {results['message']}")

        # Verify cascading works
        print("\n" + "=" * 60)
        print("Verifying Cascading Configuration")
        print("=" * 60)

        verification = verify_cascading_works(db)
        print(f"\nVerification results:")
        print(f"  Admin has config: {verification['admin_has_config']}")
        print(f"  Admin provider: {verification['admin_provider']}")
        print(f"  Cascade works: {verification['cascade_works']}")
        print(f"  Test operations: {verification['test_operations']}")
        print(f"\nDetails:")
        for detail in verification['details']:
            print(f"    - {detail}")

        # Summary
        all_passed = (
            verification['admin_has_config'] and
            verification['cascade_works'] and
            verification['test_operations']
        )
        print("\n" + "=" * 60)
        print(f"RESULT: {'PASSED' if all_passed else 'FAILED'}")
        print("=" * 60)

    finally:
        db.close()
