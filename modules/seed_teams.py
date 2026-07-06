"""
Teams Seeder

Seeds teams and team memberships from ecosystem YAML configuration.
Part of the platform bootstrap process.

Teams are defined inline in ecosystem.yaml files under the 'teams' key.
Follows the same pattern as seed_org_roles.py for consistency.
"""

import logging
from typing import Dict, Any, List, Optional
from pathlib import Path

import yaml
from sqlalchemy.orm import Session

from modules.models import (
    Team,
    TeamMembership,
    Ecosystem,
    Agent,
    User,
    AgentJobAssignment,
    JobTemplate,
    JobRelease,
    JobInstall,
)

logger = logging.getLogger(__name__)


def load_ecosystem_yaml(ecosystem_path: Path) -> Optional[Dict[str, Any]]:
    """Load ecosystem.yaml configuration file."""
    yaml_path = ecosystem_path / "ecosystem.yaml"
    if not yaml_path.exists():
        return None
    with open(yaml_path, 'r', encoding='utf-8') as f:
        return yaml.safe_load(f)


def find_ecosystem_directories() -> List[Path]:
    """Find all ecosystem directories with ecosystem.yaml files."""
    ecosystem_paths = [
        Path("imports/packages/platform/ecosystems"),
    ]

    directories = []
    for base_path in ecosystem_paths:
        if not base_path.exists():
            continue
        for eco_dir in base_path.iterdir():
            if eco_dir.is_dir() and (eco_dir / "ecosystem.yaml").exists():
                directories.append(eco_dir)

    return directories


def seed_teams(
    db: Session,
    force_update: bool = False,
    include_job_assignments: bool = True,
) -> Dict[str, Any]:
    """
    Seed teams and memberships from ecosystem YAML configuration.

    Args:
        db: Database session
        force_update: If True, update existing teams even if they exist
        include_job_assignments: If True, also resolve team job assignments.
            For fresh resets this should run after jobs are installed.

    Returns:
        Dict with seeding results
    """
    logger.info("=== SEEDING TEAMS ===")

    results = {
        "teams_created": 0,
        "teams_updated": 0,
        "teams_skipped": 0,
        "memberships_created": 0,
        "memberships_skipped": 0,
        "job_assignments_created": 0,
        "job_assignments_skipped": 0,
        "errors": [],
    }

    # Find all ecosystem directories
    eco_dirs = find_ecosystem_directories()

    for eco_dir in eco_dirs:
        config = load_ecosystem_yaml(eco_dir)
        if not config:
            continue

        teams_config = config.get("teams", [])
        if not teams_config:
            continue

        ecosystem_slug = config.get("slug")
        if not ecosystem_slug:
            continue

        # Get ecosystem
        ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
        if not ecosystem:
            logger.warning(f"Ecosystem '{ecosystem_slug}' not found, skipping teams")
            continue

        logger.info(f"Processing teams for ecosystem: {ecosystem_slug}")

        # First pass: create all teams (without parent references)
        team_slug_to_id = {}
        for team_config in teams_config:
            try:
                slug = team_config.get("slug")
                if not slug:
                    results["errors"].append(f"Team missing 'slug' in {ecosystem_slug}")
                    continue

                # Check if team exists
                existing = db.query(Team).filter(
                    Team.ecosystem_id == ecosystem.id,
                    Team.slug == slug,
                ).first()

                if existing and not force_update:
                    results["teams_skipped"] += 1
                    team_slug_to_id[slug] = existing.id
                    logger.debug(f"Team '{slug}' already exists, skipping")
                    continue

                # Prepare team data
                team_data = {
                    "slug": slug,
                    "display_name": team_config.get("display_name", slug.replace("-", " ").title()),
                    "description": team_config.get("description"),
                    "ecosystem_id": ecosystem.id,
                    "team_type": team_config.get("team_type", "team"),
                    "authority_config": team_config.get("authority_config", {}),
                    "settings": team_config.get("settings", {}),
                    "is_active": True,
                }

                if existing:
                    # Update existing team
                    for key, value in team_data.items():
                        if value is not None:
                            setattr(existing, key, value)
                    db.commit()
                    results["teams_updated"] += 1
                    team_slug_to_id[slug] = existing.id
                    logger.info(f"Updated team: {slug}")
                else:
                    # Create new team
                    team = Team(**team_data)
                    db.add(team)
                    db.commit()
                    results["teams_created"] += 1
                    team_slug_to_id[slug] = team.id
                    logger.info(f"Created team: {slug}")

            except Exception as e:
                logger.error(f"Error seeding team '{team_config.get('slug', 'unknown')}': {e}")
                results["errors"].append(f"Team '{team_config.get('slug', 'unknown')}': {str(e)}")
                db.rollback()

        # Second pass: set parent references
        for team_config in teams_config:
            parent_slug = team_config.get("parent_team_slug")
            if not parent_slug:
                continue

            slug = team_config.get("slug")
            if slug not in team_slug_to_id:
                continue

            parent_id = team_slug_to_id.get(parent_slug)
            if not parent_id:
                logger.warning(f"Parent team '{parent_slug}' not found for team '{slug}'")
                continue

            try:
                team = db.query(Team).filter(Team.id == team_slug_to_id[slug]).first()
                if team:
                    team.parent_team_id = parent_id
                    db.commit()
                    logger.debug(f"Set parent '{parent_slug}' for team '{slug}'")
            except Exception as e:
                logger.warning(f"Error setting parent for team '{slug}': {e}")
                db.rollback()

        # Third pass: create memberships
        for team_config in teams_config:
            slug = team_config.get("slug")
            if slug not in team_slug_to_id:
                continue

            team_id = team_slug_to_id[slug]
            members_config = team_config.get("members", [])

            for member_config in members_config:
                try:
                    _seed_team_membership(
                        db=db,
                        team_id=team_id,
                        ecosystem_id=ecosystem.id,
                        member_config=member_config,
                        results=results,
                    )
                except Exception as e:
                    logger.warning(f"Failed to create membership for team '{slug}': {e}")
                    results["errors"].append(f"Membership for '{slug}': {str(e)}")
                    db.rollback()

        if include_job_assignments:
            _seed_team_jobs_for_ecosystem(
                db=db,
                ecosystem=ecosystem,
                teams_config=teams_config,
                team_slug_to_id=team_slug_to_id,
                results=results,
            )

    # ═══════════════════════════════════════════════════════════════
    # SUMMARY
    # ═══════════════════════════════════════════════════════════════

    logger.info("=== TEAMS SEEDING COMPLETE ===")
    logger.info("  Teams created: %s", results["teams_created"])
    logger.info("  Teams updated: %s", results["teams_updated"])
    logger.info("  Teams skipped: %s", results["teams_skipped"])
    logger.info("  Memberships created: %s", results["memberships_created"])
    logger.info("  Memberships skipped: %s", results["memberships_skipped"])
    logger.info("  Job assignments created: %s", results["job_assignments_created"])
    logger.info("  Job assignments skipped: %s", results["job_assignments_skipped"])
    if results["errors"]:
        logger.warning("  Errors: %s", len(results["errors"]))

    return results


def seed_team_job_assignments(db: Session) -> Dict[str, Any]:
    """Seed team-scoped job assignments after jobs have been installed."""
    logger.info("=== SEEDING TEAM JOB ASSIGNMENTS ===")

    results = {
        "job_assignments_created": 0,
        "job_assignments_skipped": 0,
        "errors": [],
    }

    eco_dirs = find_ecosystem_directories()
    for eco_dir in eco_dirs:
        config = load_ecosystem_yaml(eco_dir)
        if not config:
            continue

        teams_config = config.get("teams", [])
        if not teams_config:
            continue

        ecosystem_slug = config.get("slug")
        if not ecosystem_slug:
            continue

        ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
        if not ecosystem:
            logger.warning("Ecosystem '%s' not found, skipping team job assignments", ecosystem_slug)
            continue

        team_slug_to_id = {
            slug: team_id
            for slug, team_id in (
                db.query(Team.slug, Team.id)
                .filter(Team.ecosystem_id == ecosystem.id)
                .all()
            )
        }

        _seed_team_jobs_for_ecosystem(
            db=db,
            ecosystem=ecosystem,
            teams_config=teams_config,
            team_slug_to_id=team_slug_to_id,
            results=results,
        )

    logger.info("=== TEAM JOB ASSIGNMENTS COMPLETE ===")
    logger.info("  Job assignments created: %s", results["job_assignments_created"])
    logger.info("  Job assignments skipped: %s", results["job_assignments_skipped"])
    if results["errors"]:
        logger.warning("  Errors: %s", len(results["errors"]))

    return results


def _seed_team_jobs_for_ecosystem(
    *,
    db: Session,
    ecosystem: Ecosystem,
    teams_config: List[Dict[str, Any]],
    team_slug_to_id: Dict[str, int],
    results: Dict[str, Any],
) -> None:
    """Create team job assignments for one ecosystem."""
    for team_config in teams_config:
        slug = team_config.get("slug")
        if slug not in team_slug_to_id:
            continue

        team_id = team_slug_to_id[slug]
        jobs_config = team_config.get("jobs", [])

        for job_slug in jobs_config:
            try:
                _seed_team_job_assignment(
                    db=db,
                    team_id=team_id,
                    ecosystem_id=ecosystem.id,
                    job_slug=job_slug,
                    results=results,
                )
            except Exception as e:
                logger.warning(
                    "Failed to create job assignment for team '%s' in ecosystem '%s': %s",
                    slug,
                    ecosystem.slug,
                    e,
                )
                results["errors"].append(f"Job assignment for '{slug}' -> '{job_slug}': {str(e)}")
                db.rollback()


def _seed_team_membership(
    db: Session,
    team_id: int,
    ecosystem_id: int,
    member_config: Dict[str, Any],
    results: Dict[str, Any],
) -> None:
    """
    Seed a single team membership from config.

    Config format:
        agent_slug: agent-name           # For agent members
        user_email: user@example.com     # For user members (mutually exclusive)
        role: lead|member|observer       # Membership role (default: member)
    """
    agent_slug = member_config.get("agent_slug")
    user_email = member_config.get("user_email")
    membership_role = member_config.get("role", "member")

    if not agent_slug and not user_email:
        logger.warning("Member config missing both agent_slug and user_email")
        return

    if agent_slug and user_email:
        logger.warning("Member config has both agent_slug and user_email, using agent_slug")
        user_email = None

    agent_id = None
    user_id = None

    if agent_slug:
        # Find agent in this ecosystem
        agent = db.query(Agent).filter(
            Agent.slug == agent_slug,
            Agent.ecosystem_id == ecosystem_id,
        ).first()
        if not agent:
            logger.warning(f"Agent '{agent_slug}' not found in ecosystem")
            return
        agent_id = agent.id
    else:
        # Find user by email
        user = db.query(User).filter(User.email == user_email).first()
        if not user:
            logger.warning(f"User '{user_email}' not found")
            return
        user_id = user.id

    # Check for existing membership
    existing_query = db.query(TeamMembership).filter(TeamMembership.team_id == team_id)
    if agent_id:
        existing_query = existing_query.filter(TeamMembership.agent_id == agent_id)
    else:
        existing_query = existing_query.filter(TeamMembership.user_id == user_id)

    existing = existing_query.first()
    if existing:
        results["memberships_skipped"] += 1
        member_name = agent_slug or user_email
        logger.debug(f"Membership already exists: {member_name}")
        return

    # Create membership
    membership = TeamMembership(
        team_id=team_id,
        agent_id=agent_id,
        user_id=user_id,
        membership_role=membership_role,
        is_active=True,
    )
    db.add(membership)
    db.commit()
    results["memberships_created"] += 1

    member_name = agent_slug or user_email
    logger.info(f"Created membership: {member_name} -> team (role: {membership_role})")


def _seed_team_job_assignment(
    db: Session,
    team_id: int,
    ecosystem_id: int,
    job_slug: str,
    results: Dict[str, Any],
) -> None:
    """
    Seed a team job assignment.

    Creates an AgentJobAssignment with team_id set. All team members
    will inherit this job via job resolution.

    Args:
        db: Database session
        team_id: Team ID to assign job to
        ecosystem_id: Ecosystem ID for finding job install
        job_slug: Job slug to assign
        results: Results dict for tracking
    """
    # Find the job template
    template = db.query(JobTemplate).filter(JobTemplate.slug == job_slug).first()
    if not template:
        logger.warning(f"Job template '{job_slug}' not found")
        return

    # Find the latest release
    release = (
        db.query(JobRelease)
        .filter(JobRelease.template_id == template.id)
        .order_by(JobRelease.created_at.desc())
        .first()
    )
    if not release:
        logger.warning(f"No release found for job '{job_slug}'")
        return

    # Find job install for this ecosystem
    install = (
        db.query(JobInstall)
        .filter(JobInstall.release_id == release.id)
        .filter(JobInstall.ecosystem_id == ecosystem_id)
        .filter(JobInstall.status == "installed")
        .first()
    )
    if not install:
        # Try to find any install for this release (job might be system-wide)
        install = (
            db.query(JobInstall)
            .filter(JobInstall.release_id == release.id)
            .filter(JobInstall.status == "installed")
            .first()
        )
        if not install:
            logger.warning(f"No job install found for '{job_slug}'")
            return

    # Check if assignment already exists
    existing = (
        db.query(AgentJobAssignment)
        .filter(AgentJobAssignment.team_id == team_id)
        .filter(AgentJobAssignment.job_install_id == install.id)
        .first()
    )
    if existing:
        results["job_assignments_skipped"] += 1
        logger.debug(f"Team job assignment already exists: job='{job_slug}'")
        return

    # Create team-based assignment
    assignment = AgentJobAssignment(
        team_id=team_id,
        job_install_id=install.id,
        stack_order=0,  # Team assignments are mid-layer
        is_active=True,
    )
    db.add(assignment)
    db.commit()
    results["job_assignments_created"] += 1
    logger.info(f"Created team job assignment: job='{job_slug}'")


def unseed_teams(db: Session, ecosystem_slug: Optional[str] = None) -> Dict[str, Any]:
    """
    Remove seeded teams.

    Args:
        db: Database session
        ecosystem_slug: If provided, only remove teams for this ecosystem

    Returns:
        Dict with removal results
    """
    logger.info("=== REMOVING TEAMS ===")

    results = {
        "memberships_removed": 0,
        "teams_removed": 0,
    }

    # Build query
    teams_query = db.query(Team)
    if ecosystem_slug:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
        if ecosystem:
            teams_query = teams_query.filter(Team.ecosystem_id == ecosystem.id)
        else:
            logger.warning(f"Ecosystem '{ecosystem_slug}' not found")
            return results

    # Get team IDs for membership removal
    team_ids = [t.id for t in teams_query.all()]

    # Remove memberships first (foreign key constraint)
    if team_ids:
        deleted = db.query(TeamMembership).filter(
            TeamMembership.team_id.in_(team_ids)
        ).delete(synchronize_session=False)
        results["memberships_removed"] = deleted

    # Remove teams
    deleted = teams_query.delete(synchronize_session=False)
    results["teams_removed"] = deleted

    db.commit()

    logger.info(f"Removed {results['memberships_removed']} memberships")
    logger.info(f"Removed {results['teams_removed']} teams")

    return results


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        result = seed_teams(db, force_update=True)
        print(f"Seeding result: {result}")
    finally:
        db.close()
