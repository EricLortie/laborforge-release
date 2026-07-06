"""
Organizational Structure Celery Tasks

Background tasks for organizational structure management:
- Role coverage monitoring
- Delegation expiration
- Routing metrics computation
- Federated role synchronization
"""

import logging
from typing import Any, Dict, Optional
from datetime import datetime, timezone, timedelta

from modules.celery_app import celery_app
from modules.database import SessionLocal

logger = logging.getLogger(__name__)


@celery_app.task(name="org.check_role_coverage", bind=True)
def check_role_coverage(self) -> Dict[str, Any]:
    """
    Check role coverage and alert on gaps.

    Runs every 4 hours (configured in celery_app.py beat_schedule).
    Identifies roles that are vacant or understaffed and logs warnings.
    """
    logger.info("Starting role coverage check...")

    from modules.services.org_structure_service import OrgStructureService
    from modules.models import Ecosystem

    db = SessionLocal()
    results = {
        "ecosystems_checked": 0,
        "coverage_issues": [],
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

    try:
        # Get all active ecosystems
        ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()

        for ecosystem in ecosystems:
            service = OrgStructureService(db, ecosystem.id)
            report = service.get_role_coverage()

            results["ecosystems_checked"] += 1

            # Build the applicability map once per ecosystem: which roles
            # have explicitly opted-in to this tenant via their
            # `applicable_to_ecosystems` list (stored in routing_config
            # by seed_org_roles). A role with no `applicable_to_ecosystems`
            # entry applies broadly (legacy behavior). A role with the
            # field present is gated — we skip warnings for any ecosystem
            # not in its list, since the role isn't conceptually
            # applicable there.
            from modules.models import OrgRole
            role_slugs_in_report = [entry.role_slug for entry in report.roles]
            applicable_to_by_role: Dict[str, Optional[set]] = {}
            if role_slugs_in_report:
                for role in (
                    db.query(OrgRole)
                    .filter(OrgRole.slug.in_(role_slugs_in_report))
                    .all()
                ):
                    cfg = role.routing_config or {}
                    applicable_to = cfg.get("applicable_to_ecosystems")
                    if applicable_to is not None and isinstance(applicable_to, list):
                        applicable_to_by_role[role.slug] = set(applicable_to)
                    else:
                        applicable_to_by_role[role.slug] = None  # broadly applicable

            def _is_applicable(role_slug: str) -> bool:
                allowed = applicable_to_by_role.get(role_slug)
                # None means broadly applicable (no gate). Set means gated.
                return allowed is None or ecosystem.slug in allowed

            # Log issues — skip ecosystem/role pairs where the role
            # isn't applicable to this tenant (POLYGONE doesn't need a
            # `social_host`; the warning is noise there, not actionable).
            if report.vacant_count > 0:
                for entry in report.roles:
                    if entry.status == "vacant" and _is_applicable(entry.role_slug):
                        issue = {
                            "ecosystem_id": ecosystem.id,
                            "ecosystem_slug": ecosystem.slug,
                            "role_slug": entry.role_slug,
                            "status": "vacant",
                        }
                        results["coverage_issues"].append(issue)
                        logger.warning(
                            f"Role coverage issue: {ecosystem.slug}/{entry.role_slug} is vacant"
                        )

            if report.understaffed_count > 0:
                for entry in report.roles:
                    if entry.status == "understaffed" and _is_applicable(entry.role_slug):
                        issue = {
                            "ecosystem_id": ecosystem.id,
                            "ecosystem_slug": ecosystem.slug,
                            "role_slug": entry.role_slug,
                            "status": "understaffed",
                        }
                        results["coverage_issues"].append(issue)
                        logger.warning(
                            f"Role coverage issue: {ecosystem.slug}/{entry.role_slug} is understaffed"
                        )

        logger.info(
            f"Role coverage check complete: {results['ecosystems_checked']} ecosystems, "
            f"{len(results['coverage_issues'])} issues found"
        )

    except Exception as e:
        logger.error(f"Role coverage check failed: {e}")
        results["error"] = str(e)
    finally:
        db.close()

    return results


@celery_app.task(name="org.expire_delegations", bind=True)
def expire_delegations(self) -> Dict[str, Any]:
    """
    Expire delegations past their expiry time.

    Runs hourly (configured in celery_app.py beat_schedule).
    Updates expired delegations to "expired" status.
    """
    logger.info("Starting delegation expiration check...")

    from modules.models import OrgDelegation

    db = SessionLocal()
    results = {
        "checked": 0,
        "expired": 0,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

    try:
        now = datetime.now(timezone.utc)

        # Find active delegations that have expired
        expired_delegations = db.query(OrgDelegation).filter(
            OrgDelegation.status.in_(["pending", "accepted", "in_progress"]),
            OrgDelegation.expires_at != None,
            OrgDelegation.expires_at < now,
        ).all()

        results["checked"] = len(expired_delegations)

        for delegation in expired_delegations:
            delegation.status = "expired"
            results["expired"] += 1
            logger.info(f"Expired delegation {delegation.id}")

        db.commit()
        logger.info(f"Delegation expiration check complete: {results['expired']} expired")

    except Exception as e:
        logger.error(f"Delegation expiration check failed: {e}")
        db.rollback()
        results["error"] = str(e)
    finally:
        db.close()

    return results


@celery_app.task(name="org.compute_routing_metrics", bind=True)
def compute_routing_metrics(self) -> Dict[str, Any]:
    """
    Compute routing effectiveness metrics.

    Runs daily (configured in celery_app.py beat_schedule).
    Aggregates routing statistics for analytics.
    """
    logger.info("Starting routing metrics computation...")

    from modules.services.org_routing_engine import OrgRoutingEngine
    from modules.models import Ecosystem

    db = SessionLocal()
    results = {
        "ecosystems_computed": 0,
        "total_delegations": 0,
        "avg_completion_seconds": None,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

    try:
        ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()

        all_completion_times = []

        for ecosystem in ecosystems:
            engine = OrgRoutingEngine(db, ecosystem.id)
            stats = engine.get_routing_stats(days=1)

            results["ecosystems_computed"] += 1
            results["total_delegations"] += sum(stats.get("delegation_by_status", {}).values())

            if stats.get("avg_completion_seconds"):
                all_completion_times.append(stats["avg_completion_seconds"])

        if all_completion_times:
            results["avg_completion_seconds"] = sum(all_completion_times) / len(all_completion_times)

        logger.info(
            f"Routing metrics computed: {results['ecosystems_computed']} ecosystems, "
            f"{results['total_delegations']} delegations"
        )

    except Exception as e:
        logger.error(f"Routing metrics computation failed: {e}")
        results["error"] = str(e)
    finally:
        db.close()

    return results


@celery_app.task(name="org.update_assignment_metrics", bind=True)
def update_assignment_metrics(self) -> Dict[str, Any]:
    """
    Update assignment performance metrics.

    Runs every 6 hours (configured in celery_app.py beat_schedule).
    Computes average response times and satisfaction scores for role assignments.
    """
    logger.info("Starting assignment metrics update...")

    from modules.models import OrgRoleAssignment, OrgDelegation
    from sqlalchemy import func

    db = SessionLocal()
    results = {
        "assignments_updated": 0,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

    try:
        # Get all active assignments
        assignments = db.query(OrgRoleAssignment).filter(
            OrgRoleAssignment.is_active == True
        ).all()

        for assignment in assignments:
            agent_id = assignment.agent_id

            # Compute average response time from completed delegations
            avg_time = db.query(
                func.avg(
                    func.extract('epoch', OrgDelegation.completed_at) -
                    func.extract('epoch', OrgDelegation.accepted_at)
                ) * 1000  # Convert to ms
            ).filter(
                OrgDelegation.to_agent_id == agent_id,
                OrgDelegation.status == "completed",
                OrgDelegation.accepted_at != None,
                OrgDelegation.completed_at != None,
            ).scalar()

            if avg_time:
                assignment.avg_response_time_ms = int(avg_time)

            # Compute average satisfaction score
            avg_satisfaction = db.query(
                func.avg(OrgDelegation.satisfaction_rating)
            ).filter(
                OrgDelegation.to_agent_id == agent_id,
                OrgDelegation.satisfaction_rating != None,
            ).scalar()

            if avg_satisfaction:
                assignment.satisfaction_score = float(avg_satisfaction)

            results["assignments_updated"] += 1

        db.commit()
        logger.info(f"Assignment metrics updated: {results['assignments_updated']} assignments")

    except Exception as e:
        logger.error(f"Assignment metrics update failed: {e}")
        db.rollback()
        results["error"] = str(e)
    finally:
        db.close()

    return results


@celery_app.task(name="org.cleanup_old_delegations", bind=True)
def cleanup_old_delegations(self) -> Dict[str, Any]:
    """
    Archive old completed/expired delegations.

    Runs weekly (configured in celery_app.py beat_schedule).
    Removes delegation records older than 90 days.
    """
    logger.info("Starting delegation cleanup...")

    from modules.models import OrgDelegation

    db = SessionLocal()
    results = {
        "deleted": 0,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

    try:
        cutoff = datetime.now(timezone.utc) - timedelta(days=90)

        # Delete old completed/expired/failed delegations
        deleted = db.query(OrgDelegation).filter(
            OrgDelegation.status.in_(["completed", "expired", "failed", "rejected", "cancelled"]),
            OrgDelegation.created_at < cutoff,
        ).delete(synchronize_session=False)

        results["deleted"] = deleted
        db.commit()

        logger.info(f"Delegation cleanup complete: {results['deleted']} old delegations removed")

    except Exception as e:
        logger.error(f"Delegation cleanup failed: {e}")
        db.rollback()
        results["error"] = str(e)
    finally:
        db.close()

    return results
