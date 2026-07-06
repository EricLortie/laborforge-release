"""
Job Tool Reference Audit

Validates that all tools referenced in job definitions actually exist
in the MCP discovery system.

Usage:
    # Via Docker
    docker exec laborforge-dev-api-1 python -m modules.jobs.tool_audit

    # With verbose output
    docker exec laborforge-dev-api-1 python -m modules.jobs.tool_audit --verbose

    # Check specific ecosystem
    docker exec laborforge-dev-api-1 python -m modules.jobs.tool_audit --ecosystem laborforge
"""
from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Set, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from modules.database import SessionLocal
from modules.models import (
    Ecosystem,
    JobRelease,
    JobTemplate,
    MCPDiscoveredTool,
    MCPServerDefinition,
    MCPServerInstance,
)


# An instance whose tool sync hasn't run in this long is treated as stale.
# Background sync is on a 15-minute beat (see celery_app.py:beat_schedule),
# so anything past one hour without a sync is almost certainly broken.
DISCOVERY_STALENESS_THRESHOLD = timedelta(hours=1)


def check_discovery_health(
    db: Session,
    ecosystem_id: Optional[int] = None,
) -> Dict[str, object]:
    """
    Inspect MCP discovery state and surface instances that look like the
    real root cause when downstream audits report missing tools.

    Returns a dict with three lists:
      - never_synced: enabled instances with last_tool_sync IS NULL
      - stale: enabled instances whose last_tool_sync is older than the
        background-sync staleness threshold (default: 1 hour)
      - healthy_but_empty: enabled instances where status='healthy' but
        the discovered-tools table is empty for them

    Each entry carries (instance_id, instance_name, definition_name, scope,
    status, last_tool_sync, tool_count) so callers can render diagnostics
    or remediate.
    """
    q = (
        db.query(MCPServerInstance, MCPServerDefinition.name)
        .join(MCPServerDefinition, MCPServerDefinition.id == MCPServerInstance.definition_id)
        .filter(MCPServerInstance.enabled == True)  # noqa: E712
    )
    if ecosystem_id:
        q = q.filter(
            (MCPServerInstance.ecosystem_id == ecosystem_id)
            | (MCPServerInstance.ecosystem_id.is_(None))
        )

    now = datetime.now(timezone.utc)
    never_synced: List[Dict[str, object]] = []
    stale: List[Dict[str, object]] = []
    healthy_but_empty: List[Dict[str, object]] = []

    for inst, def_name in q.all():
        tool_count = (
            db.query(func.count(MCPDiscoveredTool.id))
            .filter(MCPDiscoveredTool.server_instance_id == inst.id)
            .scalar()
            or 0
        )
        scope = "platform" if inst.ecosystem_id is None else f"ecosystem:{inst.ecosystem_id}"
        entry = {
            "instance_id": inst.id,
            "instance_name": inst.instance_name,
            "definition_name": def_name,
            "scope": scope,
            "status": inst.status,
            "last_tool_sync": inst.last_tool_sync.isoformat() if inst.last_tool_sync else None,
            "tool_count": tool_count,
        }

        last_sync = inst.last_tool_sync
        if last_sync is None:
            never_synced.append(entry)
        else:
            if last_sync.tzinfo is None:
                last_sync = last_sync.replace(tzinfo=timezone.utc)
            if now - last_sync > DISCOVERY_STALENESS_THRESHOLD:
                stale.append(entry)

        if inst.status == "healthy" and tool_count == 0:
            healthy_but_empty.append(entry)

    return {
        "never_synced": never_synced,
        "stale": stale,
        "healthy_but_empty": healthy_but_empty,
        "staleness_threshold_hours": DISCOVERY_STALENESS_THRESHOLD.total_seconds() / 3600,
    }


def render_discovery_health(report: Dict[str, object]) -> None:
    """Pretty-print the discovery-health report to stdout."""
    never = report["never_synced"]  # type: ignore[index]
    stale = report["stale"]  # type: ignore[index]
    healthy_empty = report["healthy_but_empty"]  # type: ignore[index]

    if not (never or stale or healthy_empty):
        print("\n[OK] MCP discovery health: all enabled instances have fresh tool syncs.")
        return

    print("\n" + "=" * 60)
    print("MCP DISCOVERY HEALTH")
    print("=" * 60)
    print(
        "These instances likely explain any 'missing tool' findings below.\n"
        "Run discovery (background sync runs every 15 minutes, or trigger\n"
        "manually) before treating job-tool gaps as YAML drift."
    )

    if never:
        print(f"\n[NEVER SYNCED] {len(never)} enabled instance(s) with last_tool_sync IS NULL:")
        for e in never:
            print(
                f"   - {e['definition_name']:<22} (inst={e['instance_id']:<3} "
                f"{e['scope']}, status={e['status']}, tools={e['tool_count']})"
            )

    if stale:
        hours = report["staleness_threshold_hours"]
        print(f"\n[STALE] {len(stale)} instance(s) not synced in >{hours}h:")
        for e in stale:
            print(
                f"   - {e['definition_name']:<22} (inst={e['instance_id']:<3} "
                f"{e['scope']}, last_tool_sync={e['last_tool_sync']}, tools={e['tool_count']})"
            )

    if healthy_empty:
        print(f"\n[HEALTHY-BUT-EMPTY] {len(healthy_empty)} instance(s) status=healthy with 0 tools:")
        for e in healthy_empty:
            print(
                f"   - {e['definition_name']:<22} (inst={e['instance_id']:<3} "
                f"{e['scope']}, last_tool_sync={e['last_tool_sync']})"
            )

    print("\n[FIX]")
    print("   Re-run seed-time backfill, or trigger discovery directly:")
    print('     docker exec laborforge-dev-api-1 python -c "')
    print("       import asyncio")
    print("       from modules.mcp.tool_discovery import MCPToolDiscoveryService")
    print("       svc = MCPToolDiscoveryService()")
    print("       for inst_id in [...]:")
    print("           print(asyncio.run(svc.discover_and_sync_tools(inst_id, force_refresh=True)))")
    print('     "')


def get_available_tools(db: Session, ecosystem_id: int | None = None) -> Dict[str, List[str]]:
    """
    Get all available MCP tools, grouped by server.

    Returns:
        Dict mapping tool_name -> list of server names that provide it
    """
    query = (
        db.query(MCPDiscoveredTool.tool_name, MCPServerInstance.instance_name)
        .join(MCPServerInstance)
        .filter(MCPServerInstance.enabled == True)  # noqa: E712
    )

    if ecosystem_id:
        # Include ecosystem-specific and platform-wide servers
        query = query.filter(
            (MCPServerInstance.ecosystem_id == ecosystem_id) |
            (MCPServerInstance.ecosystem_id == None)  # noqa: E711
        )

    results = query.all()

    tool_servers: Dict[str, List[str]] = defaultdict(list)
    for tool_name, server_name in results:
        tool_servers[tool_name].append(server_name)

    return dict(tool_servers)


def get_job_tool_references(db: Session, ecosystem_id: int | None = None) -> List[Dict]:
    """
    Get all jobs and their tool references.

    Returns:
        List of dicts with job info and tools
    """
    query = db.query(JobRelease, JobTemplate).join(
        JobTemplate, JobRelease.template_id == JobTemplate.id
    )

    if ecosystem_id:
        query = query.filter(JobTemplate.owner_ecosystem_id == ecosystem_id)

    results = []
    for release, template in query.all():
        manifest = release.manifest_json or {}
        tool_policy = manifest.get("tool_policy", {})
        always_include = tool_policy.get("always_include", [])

        if always_include:
            owner_eco = db.query(Ecosystem).filter(Ecosystem.id == template.owner_ecosystem_id).first()
            results.append({
                "slug": template.slug,
                "name": template.display_name,
                "version": release.version,
                "owner_ecosystem": owner_eco.slug if owner_eco else "unknown",
                "tools": always_include,
            })

    return results


def audit_job_tools(
    db: Session,
    ecosystem_id: int | None = None,
    verbose: bool = False
) -> Tuple[int, int, List[Dict]]:
    """
    Audit job tool references against available tools.

    Returns:
        Tuple of (total_jobs, jobs_with_issues, list of issues)
    """
    available_tools = get_available_tools(db, ecosystem_id)
    available_tool_names = set(available_tools.keys())

    if verbose:
        print(f"\n📦 Available MCP Tools: {len(available_tool_names)}")
        for tool_name in sorted(available_tool_names)[:20]:
            servers = available_tools[tool_name]
            print(f"   • {tool_name} (from: {', '.join(servers[:3])}{'...' if len(servers) > 3 else ''})")
        if len(available_tool_names) > 20:
            print(f"   ... and {len(available_tool_names) - 20} more")

    jobs = get_job_tool_references(db, ecosystem_id)

    if verbose:
        print(f"\n📋 Jobs with tool policies: {len(jobs)}")

    issues = []
    all_referenced = set()
    all_missing = set()

    for job in jobs:
        referenced = set(job["tools"])
        all_referenced.update(referenced)
        missing = referenced - available_tool_names

        if missing:
            all_missing.update(missing)
            issues.append({
                "job": f"{job['owner_ecosystem']}/{job['slug']}",
                "name": job["name"],
                "missing": sorted(missing),
                "valid": sorted(referenced - missing),
                "total": len(referenced),
            })

    return len(jobs), len(issues), issues


def main():
    parser = argparse.ArgumentParser(
        description="Audit job tool references against available MCP tools"
    )
    parser.add_argument(
        "--ecosystem", "-e",
        help="Filter to specific ecosystem slug",
        default=None
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Show detailed output"
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output as JSON"
    )

    args = parser.parse_args()

    db = SessionLocal()
    try:
        ecosystem_id = None
        if args.ecosystem:
            eco = db.query(Ecosystem).filter(Ecosystem.slug == args.ecosystem).first()
            if not eco:
                print(f"❌ Ecosystem '{args.ecosystem}' not found")
                sys.exit(1)
            ecosystem_id = eco.id
            print(f"🔍 Auditing jobs for ecosystem: {args.ecosystem}")
        else:
            print("🔍 Auditing all job tool references...")

        discovery_health = check_discovery_health(db, ecosystem_id=ecosystem_id)

        total_jobs, jobs_with_issues, issues = audit_job_tools(
            db,
            ecosystem_id=ecosystem_id,
            verbose=args.verbose
        )

        if args.json:
            import json
            print(json.dumps({
                "discovery_health": discovery_health,
                "total_jobs": total_jobs,
                "jobs_with_issues": jobs_with_issues,
                "issues": issues,
            }, indent=2, default=str))
            return

        # Show discovery health BEFORE the per-job report so operators see the
        # likely root cause first and don't chase phantom YAML drift.
        render_discovery_health(discovery_health)

        print(f"\n{'='*60}")
        print(f"JOB TOOL REFERENCE AUDIT RESULTS")
        print(f"{'='*60}")
        print(f"Total jobs checked: {total_jobs}")
        print(f"Jobs with missing tools: {jobs_with_issues}")

        if issues:
            print(f"\n❌ ISSUES FOUND:")
            print(f"{'-'*60}")

            # Collect all missing tools
            all_missing = set()
            for issue in issues:
                all_missing.update(issue["missing"])

            print(f"\n📛 Missing tools ({len(all_missing)} unique):")
            for tool in sorted(all_missing):
                # Find which jobs reference this tool
                referencing_jobs = [i["job"] for i in issues if tool in i["missing"]]
                print(f"   • {tool}")
                if args.verbose:
                    for job in referencing_jobs[:5]:
                        print(f"      ↳ {job}")
                    if len(referencing_jobs) > 5:
                        print(f"      ↳ ...and {len(referencing_jobs) - 5} more jobs")

            print(f"\n📋 Affected jobs ({len(issues)}):")
            for issue in issues[:20]:
                print(f"   • {issue['job']} ({issue['name']})")
                print(f"     Missing: {', '.join(issue['missing'][:5])}")
                if len(issue["missing"]) > 5:
                    print(f"     ...and {len(issue['missing']) - 5} more")

            if len(issues) > 20:
                print(f"\n   ... and {len(issues) - 20} more jobs with issues")

            print(f"\n💡 RECOMMENDATIONS:")
            print("   1. Verify MCP servers are running: check docker logs")
            print("   2. Run MCP discovery: trigger_job('mcp-discovery')")
            print("   3. Update job definitions if tools were renamed")
            print("   4. Check if tools are from servers not yet configured")

            sys.exit(1)
        else:
            print(f"\n✅ All job tool references are valid!")
            sys.exit(0)

    finally:
        db.close()


if __name__ == "__main__":
    main()
