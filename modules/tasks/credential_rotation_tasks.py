"""
Celery tasks for credential rotation.

Tasks:
- check_credential_rotation: Periodic check for credentials needing rotation
- cleanup_expired_backups: Remove old backup keys after grace period
- rotate_credential: Execute credential rotation for a specific provider
- rollback_credential: Rollback a failed rotation by restoring the backup key
- get_rotation_report: Generate comprehensive rotation report for all ecosystems
"""
import logging
from datetime import datetime, timezone
from typing import Dict, Any, List

from celery import shared_task

from modules.database import SessionLocal
from modules.models import Ecosystem, EcosystemSecret

logger = logging.getLogger(__name__)


@shared_task(
    bind=True,
    name="modules.tasks.credential_rotation_tasks.check_credential_rotation",
    max_retries=2,
    default_retry_delay=60,
)
def check_credential_rotation(self) -> Dict[str, Any]:
    """
    Check all ecosystems for credentials needing rotation.

    Runs daily, sends alerts for credentials approaching expiration.
    """
    from modules.services.credential_rotation_service import (
        CredentialRotationService,
        AlertLevel,
    )
    from modules.services.diagnostic_alert_service import DiagnosticAlertService

    db = SessionLocal()
    try:
        results = {
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "ecosystems_checked": 0,
            "credentials_checked": 0,
            "alerts_sent": 0,
            "errors": [],
            "needs_rotation": [],
            "warnings": [],
        }

        # Get all active ecosystems
        ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()
        results["ecosystems_checked"] = len(ecosystems)

        for ecosystem in ecosystems:
            try:
                rotation_service = CredentialRotationService(db, ecosystem.id)
                summary = rotation_service.get_rotation_summary()

                results["credentials_checked"] += summary["total_credentials"]

                # Collect credentials needing attention
                for provider in summary["providers"]:
                    if provider["alert_level"] in ("expired", "urgent"):
                        results["needs_rotation"].append({
                            "ecosystem_id": ecosystem.id,
                            "ecosystem_name": ecosystem.name,
                            **provider,
                        })
                    elif provider["alert_level"] == "warning":
                        results["warnings"].append({
                            "ecosystem_id": ecosystem.id,
                            "ecosystem_name": ecosystem.name,
                            **provider,
                        })

            except Exception as e:
                logger.error(f"Error checking ecosystem {ecosystem.id}: {e}")
                results["errors"].append({
                    "ecosystem_id": ecosystem.id,
                    "error": str(e),
                })

        # Send consolidated alert if there are urgent rotations
        if results["needs_rotation"]:
            try:
                alert_service = DiagnosticAlertService(db)
                providers_list = ", ".join(
                    f"{r['provider']} ({r['ecosystem_name']})"
                    for r in results["needs_rotation"][:5]
                )
                more_count = len(results["needs_rotation"]) - 5
                if more_count > 0:
                    providers_list += f" and {more_count} more"

                alert_service.create_alert(
                    title="Credential Rotation Required",
                    message=f"The following credentials need immediate rotation: {providers_list}",
                    severity="warning",
                    category="security",
                    metadata={
                        "credentials": results["needs_rotation"],
                        "check_timestamp": results["checked_at"],
                    },
                )
                results["alerts_sent"] += 1
            except Exception as e:
                logger.error(f"Failed to send rotation alert: {e}")

        # Send warning alert for upcoming rotations
        if results["warnings"]:
            try:
                alert_service = DiagnosticAlertService(db)
                alert_service.create_alert(
                    title="Credential Rotation Warning",
                    message=f"{len(results['warnings'])} credential(s) will need rotation soon.",
                    severity="info",
                    category="security",
                    metadata={
                        "credentials": results["warnings"],
                        "check_timestamp": results["checked_at"],
                    },
                )
                results["alerts_sent"] += 1
            except Exception as e:
                logger.error(f"Failed to send warning alert: {e}")

        logger.info(
            f"Credential rotation check complete: "
            f"{results['credentials_checked']} credentials, "
            f"{len(results['needs_rotation'])} need rotation, "
            f"{len(results['warnings'])} warnings"
        )

        return results

    except Exception as e:
        logger.error(f"Credential rotation check failed: {e}", exc_info=True)
        raise self.retry(exc=e)
    finally:
        db.close()


@shared_task(
    bind=True,
    name="modules.tasks.credential_rotation_tasks.cleanup_expired_backups",
    max_retries=2,
    default_retry_delay=60,
)
def cleanup_expired_backups(self) -> Dict[str, Any]:
    """
    Clean up backup keys that have passed their grace period.

    Runs weekly.
    """
    from modules.services.credential_rotation_service import CredentialRotationService

    db = SessionLocal()
    try:
        results = {
            "cleaned_at": datetime.now(timezone.utc).isoformat(),
            "ecosystems_processed": 0,
            "total_cleaned": 0,
            "errors": [],
        }

        # Get all active ecosystems
        ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()

        for ecosystem in ecosystems:
            try:
                rotation_service = CredentialRotationService(db, ecosystem.id)
                cleanup_result = rotation_service.cleanup_expired_backups()

                results["ecosystems_processed"] += 1
                results["total_cleaned"] += cleanup_result.get("cleaned", 0)

                if cleanup_result.get("errors"):
                    results["errors"].extend([
                        {"ecosystem_id": ecosystem.id, "error": err}
                        for err in cleanup_result["errors"]
                    ])

            except Exception as e:
                logger.error(f"Error cleaning backups for ecosystem {ecosystem.id}: {e}")
                results["errors"].append({
                    "ecosystem_id": ecosystem.id,
                    "error": str(e),
                })

        logger.info(
            f"Backup cleanup complete: "
            f"{results['ecosystems_processed']} ecosystems, "
            f"{results['total_cleaned']} backups cleaned"
        )

        return results

    except Exception as e:
        logger.error(f"Backup cleanup failed: {e}", exc_info=True)
        raise self.retry(exc=e)
    finally:
        db.close()


@shared_task(
    bind=True,
    name="modules.tasks.credential_rotation_tasks.rotate_credential",
    max_retries=1,
)
def rotate_credential(
    self,
    ecosystem_id: int,
    provider: str,
    new_key: str,
    rotated_by: str = "system",
    skip_validation: bool = False,
) -> Dict[str, Any]:
    """
    Rotate a specific credential (async task wrapper).

    Used for scheduled auto-rotation when approved.
    """
    from modules.services.credential_rotation_service import CredentialRotationService

    db = SessionLocal()
    try:
        rotation_service = CredentialRotationService(db, ecosystem_id)
        result = rotation_service.rotate_credential(
            provider=provider,
            new_key=new_key,
            rotated_by=rotated_by,
            skip_validation=skip_validation,
        )

        return result.to_dict()

    except Exception as e:
        logger.error(f"Rotation task failed: {e}", exc_info=True)
        raise self.retry(exc=e)
    finally:
        db.close()


@shared_task(
    bind=True,
    name="modules.tasks.credential_rotation_tasks.rollback_credential",
    max_retries=1,
)
def rollback_credential(
    self,
    ecosystem_id: int,
    provider: str,
    rolled_back_by: str = "system",
    reason: str | None = None,
) -> Dict[str, Any]:
    """
    Rollback a credential rotation by restoring the backup key.

    Used when a rotation fails or causes issues with the provider.
    Requires a backup to exist (within grace period).
    """
    from modules.services.credential_rotation_service import CredentialRotationService

    db = SessionLocal()
    try:
        rotation_service = CredentialRotationService(db, ecosystem_id)

        # Check if backup exists first
        if not rotation_service.has_backup_available(provider):
            logger.warning(
                f"Rollback requested for {provider} in ecosystem {ecosystem_id} "
                "but no backup available"
            )
            return {
                "success": False,
                "error": "No backup available for rollback",
                "provider": provider,
                "ecosystem_id": ecosystem_id,
            }

        result = rotation_service.rollback_rotation(
            provider=provider,
            rolled_back_by=rolled_back_by,
            reason=reason,
        )

        logger.info(
            f"Credential rollback completed for {provider} in ecosystem {ecosystem_id}"
        )

        return result.to_dict()

    except Exception as e:
        logger.error(f"Rollback task failed: {e}", exc_info=True)
        raise self.retry(exc=e)
    finally:
        db.close()


@shared_task(
    bind=True,
    name="modules.tasks.credential_rotation_tasks.get_rotation_report",
)
def get_rotation_report(self) -> Dict[str, Any]:
    """
    Generate a comprehensive rotation report for all ecosystems.

    Used for admin dashboards and scheduled reports.
    """
    from modules.services.credential_rotation_service import CredentialRotationService

    db = SessionLocal()
    try:
        report = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "total_ecosystems": 0,
            "total_credentials": 0,
            "needs_rotation": 0,
            "warnings": 0,
            "healthy": 0,
            "by_ecosystem": [],
            "by_provider": {},
        }

        ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()
        report["total_ecosystems"] = len(ecosystems)

        for ecosystem in ecosystems:
            rotation_service = CredentialRotationService(db, ecosystem.id)
            summary = rotation_service.get_rotation_summary()

            ecosystem_data = {
                "ecosystem_id": ecosystem.id,
                "ecosystem_name": ecosystem.name,
                **summary,
            }
            report["by_ecosystem"].append(ecosystem_data)

            report["total_credentials"] += summary["total_credentials"]
            report["needs_rotation"] += summary["needs_rotation"]
            report["warnings"] += summary["warnings"]
            report["healthy"] += summary["healthy"]

            # Aggregate by provider
            for provider in summary["providers"]:
                provider_name = provider["provider"]
                if provider_name not in report["by_provider"]:
                    report["by_provider"][provider_name] = {
                        "ecosystems": [],
                        "needs_rotation": 0,
                        "warnings": 0,
                        "healthy": 0,
                    }

                report["by_provider"][provider_name]["ecosystems"].append({
                    "ecosystem_id": ecosystem.id,
                    "alert_level": provider["alert_level"],
                    "days_until": provider["days_until_rotation"],
                })

                if provider["alert_level"] in ("expired", "urgent"):
                    report["by_provider"][provider_name]["needs_rotation"] += 1
                elif provider["alert_level"] == "warning":
                    report["by_provider"][provider_name]["warnings"] += 1
                else:
                    report["by_provider"][provider_name]["healthy"] += 1

        return report

    except Exception as e:
        logger.error(f"Rotation report generation failed: {e}", exc_info=True)
        return {"error": str(e)}
    finally:
        db.close()
