"""
Dependency Vulnerability Scanning Tasks (SEC-024)

Celery tasks and workflow functions for scanning Python and JavaScript
dependencies for known vulnerabilities using pip-audit and npm audit.

Usage:
    # As Celery task
    from modules.tasks.dependency_scan_tasks import scan_python_dependencies
    scan_python_dependencies.delay()

    # As workflow function
    from modules.tasks.dependency_scan_tasks import workflow_run_dependency_scan
    result = workflow_run_dependency_scan(include_npm=True)
"""

import json
import logging
import subprocess
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from modules.celery_app import celery_app
from modules.database import SessionLocal

logger = logging.getLogger(__name__)


# =============================================================================
# Celery Tasks
# =============================================================================

@celery_app.task(bind=True, max_retries=2)
def scan_python_dependencies(
    self,
    requirements_path: str = "/app/docker/requirements.txt",
) -> Dict[str, Any]:
    """
    Scan Python dependencies for vulnerabilities using pip-audit.

    Args:
        requirements_path: Path to requirements.txt file

    Returns:
        Dict with scan results including vulnerabilities found
    """
    logger.info(f"[DEPENDENCY_SCAN] Starting Python dependency scan: {requirements_path}")
    start_time = datetime.now(timezone.utc)

    try:
        # Run pip-audit
        result = subprocess.run(
            [
                "pip-audit",
                "-r", requirements_path,
                "--format", "json",
                "--progress-spinner", "off",
            ],
            capture_output=True,
            text=True,
            timeout=300,  # 5 minute timeout
        )

        vulnerabilities = []
        if result.stdout:
            try:
                vulnerabilities = json.loads(result.stdout)
            except json.JSONDecodeError:
                logger.warning("[DEPENDENCY_SCAN] Could not parse pip-audit JSON output")

        # Categorize by severity
        critical_count = 0
        high_count = 0
        medium_count = 0
        low_count = 0

        for vuln in vulnerabilities:
            # pip-audit doesn't always provide severity, estimate from fix availability
            if vuln.get("fix_versions"):
                # If there's a fix, prioritize it
                high_count += 1
            else:
                medium_count += 1

        scan_duration = (datetime.now(timezone.utc) - start_time).total_seconds()

        return {
            "success": True,
            "ecosystem": "python",
            "requirements_path": requirements_path,
            "vulnerability_count": len(vulnerabilities),
            "critical_count": critical_count,
            "high_count": high_count,
            "medium_count": medium_count,
            "low_count": low_count,
            "vulnerabilities": vulnerabilities[:50],  # Limit to top 50
            "scan_duration_seconds": scan_duration,
            "scanned_at": start_time.isoformat(),
        }

    except subprocess.TimeoutExpired:
        logger.error("[DEPENDENCY_SCAN] pip-audit timed out")
        return {
            "success": False,
            "ecosystem": "python",
            "error": "Scan timed out after 5 minutes",
        }
    except FileNotFoundError:
        logger.error("[DEPENDENCY_SCAN] pip-audit not installed")
        return {
            "success": False,
            "ecosystem": "python",
            "error": "pip-audit not installed. Install with: pip install pip-audit",
        }
    except Exception as e:
        logger.error(f"[DEPENDENCY_SCAN] Python scan failed: {e}")
        return {
            "success": False,
            "ecosystem": "python",
            "error": str(e),
        }


@celery_app.task(bind=True, max_retries=2)
def scan_npm_dependencies(
    self,
    package_dir: str = "/app/frontend",
) -> Dict[str, Any]:
    """
    Scan npm dependencies for vulnerabilities using npm audit.

    Args:
        package_dir: Path to directory containing package.json

    Returns:
        Dict with scan results including vulnerabilities found
    """
    logger.info(f"[DEPENDENCY_SCAN] Starting npm dependency scan: {package_dir}")
    start_time = datetime.now(timezone.utc)

    try:
        # Run npm audit
        result = subprocess.run(
            ["npm", "audit", "--json"],
            capture_output=True,
            text=True,
            timeout=300,
            cwd=package_dir,
        )

        audit_data = {}
        if result.stdout:
            try:
                audit_data = json.loads(result.stdout)
            except json.JSONDecodeError:
                logger.warning("[DEPENDENCY_SCAN] Could not parse npm audit JSON output")

        # Extract vulnerability counts
        metadata = audit_data.get("metadata", {}).get("vulnerabilities", {})
        critical_count = metadata.get("critical", 0)
        high_count = metadata.get("high", 0)
        medium_count = metadata.get("moderate", 0)
        low_count = metadata.get("low", 0)
        info_count = metadata.get("info", 0)

        total_count = critical_count + high_count + medium_count + low_count + info_count

        # Extract vulnerability details
        vulnerabilities = []
        for vuln_id, vuln_data in audit_data.get("vulnerabilities", {}).items():
            vulnerabilities.append({
                "name": vuln_id,
                "severity": vuln_data.get("severity", "unknown"),
                "via": vuln_data.get("via", []),
                "effects": vuln_data.get("effects", []),
                "range": vuln_data.get("range", ""),
                "fix_available": vuln_data.get("fixAvailable", False),
            })

        scan_duration = (datetime.now(timezone.utc) - start_time).total_seconds()

        return {
            "success": True,
            "ecosystem": "npm",
            "package_dir": package_dir,
            "vulnerability_count": total_count,
            "critical_count": critical_count,
            "high_count": high_count,
            "medium_count": medium_count,
            "low_count": low_count,
            "info_count": info_count,
            "vulnerabilities": vulnerabilities[:50],  # Limit to top 50
            "scan_duration_seconds": scan_duration,
            "scanned_at": start_time.isoformat(),
        }

    except subprocess.TimeoutExpired:
        logger.error("[DEPENDENCY_SCAN] npm audit timed out")
        return {
            "success": False,
            "ecosystem": "npm",
            "error": "Scan timed out after 5 minutes",
        }
    except FileNotFoundError:
        logger.error("[DEPENDENCY_SCAN] npm not installed or package.json not found")
        return {
            "success": False,
            "ecosystem": "npm",
            "error": "npm not installed or package.json not found",
        }
    except Exception as e:
        logger.error(f"[DEPENDENCY_SCAN] npm scan failed: {e}")
        return {
            "success": False,
            "ecosystem": "npm",
            "error": str(e),
        }


@celery_app.task(bind=True)
def scan_all_dependencies(self) -> Dict[str, Any]:
    """
    Scan all dependencies (Python and npm) for vulnerabilities.

    Returns:
        Combined scan results from both ecosystems
    """
    logger.info("[DEPENDENCY_SCAN] Starting full dependency scan")

    python_result = scan_python_dependencies()
    npm_result = scan_npm_dependencies()

    total_vulns = (
        python_result.get("vulnerability_count", 0) +
        npm_result.get("vulnerability_count", 0)
    )
    total_critical = (
        python_result.get("critical_count", 0) +
        npm_result.get("critical_count", 0)
    )
    total_high = (
        python_result.get("high_count", 0) +
        npm_result.get("high_count", 0)
    )

    return {
        "success": python_result.get("success", False) and npm_result.get("success", False),
        "python": python_result,
        "npm": npm_result,
        "summary": {
            "total_vulnerabilities": total_vulns,
            "critical_count": total_critical,
            "high_count": total_high,
            "ecosystems_scanned": 2,
            "scanned_at": datetime.now(timezone.utc).isoformat(),
        },
    }


# =============================================================================
# Workflow Functions (called by workflow nodes)
# =============================================================================

def workflow_run_dependency_scan(
    include_python: bool = True,
    include_npm: bool = True,
) -> Dict[str, Any]:
    """
    Workflow function to run dependency scans.

    Called by the dependency-audit workflow.

    Args:
        include_python: Whether to scan Python dependencies
        include_npm: Whether to scan npm dependencies

    Returns:
        Combined scan results
    """
    results = {
        "success": True,
        "ecosystems": [],
        "total_vulnerabilities": 0,
        "critical_count": 0,
        "high_count": 0,
    }

    if include_python:
        # Run synchronously for workflow context
        python_result = scan_python_dependencies()
        results["python"] = python_result
        results["ecosystems"].append("python")
        if python_result.get("success"):
            results["total_vulnerabilities"] += python_result.get("vulnerability_count", 0)
            results["critical_count"] += python_result.get("critical_count", 0)
            results["high_count"] += python_result.get("high_count", 0)
        else:
            results["success"] = False

    if include_npm:
        npm_result = scan_npm_dependencies()
        results["npm"] = npm_result
        results["ecosystems"].append("npm")
        if npm_result.get("success"):
            results["total_vulnerabilities"] += npm_result.get("vulnerability_count", 0)
            results["critical_count"] += npm_result.get("critical_count", 0)
            results["high_count"] += npm_result.get("high_count", 0)
        else:
            results["success"] = False

    results["scanned_at"] = datetime.now(timezone.utc).isoformat()
    return results


def workflow_get_dependency_summary(
    include_trends: bool = True,
) -> Dict[str, Any]:
    """
    Workflow function to get dependency scan summary.

    Called by the dependency-audit workflow.

    Args:
        include_trends: Whether to include trend data from previous scans

    Returns:
        Summary statistics for dependency vulnerabilities
    """
    # Run a fresh scan to get current state
    current_scan = workflow_run_dependency_scan()

    summary = {
        "current": {
            "total_vulnerabilities": current_scan.get("total_vulnerabilities", 0),
            "critical_count": current_scan.get("critical_count", 0),
            "high_count": current_scan.get("high_count", 0),
            "ecosystems_scanned": len(current_scan.get("ecosystems", [])),
            "python_vulnerabilities": current_scan.get("python", {}).get("vulnerability_count", 0),
            "npm_vulnerabilities": current_scan.get("npm", {}).get("vulnerability_count", 0),
        },
        "scanned_at": current_scan.get("scanned_at"),
        "success": current_scan.get("success", False),
    }

    if include_trends:
        # Trends would be populated from agent memory in the actual workflow
        summary["trends"] = {
            "note": "Trend data available via agent memory recall",
            "memory_category": "dependency_security",
        }

    return summary


def workflow_get_top_vulnerabilities(
    limit: int = 10,
) -> Dict[str, Any]:
    """
    Workflow function to get top vulnerabilities for remediation.

    Args:
        limit: Maximum number of vulnerabilities to return

    Returns:
        List of top vulnerabilities prioritized by severity
    """
    scan_result = workflow_run_dependency_scan()

    all_vulns = []

    # Collect Python vulnerabilities
    python_vulns = scan_result.get("python", {}).get("vulnerabilities", [])
    for vuln in python_vulns:
        all_vulns.append({
            "ecosystem": "python",
            "package": vuln.get("name", "unknown"),
            "severity": "high" if vuln.get("fix_versions") else "medium",
            "fix_available": bool(vuln.get("fix_versions")),
            "fix_versions": vuln.get("fix_versions", []),
            "description": vuln.get("description", ""),
        })

    # Collect npm vulnerabilities
    npm_vulns = scan_result.get("npm", {}).get("vulnerabilities", [])
    for vuln in npm_vulns:
        all_vulns.append({
            "ecosystem": "npm",
            "package": vuln.get("name", "unknown"),
            "severity": vuln.get("severity", "unknown"),
            "fix_available": vuln.get("fix_available", False),
            "range": vuln.get("range", ""),
        })

    # Sort by severity (critical > high > medium > low)
    severity_order = {"critical": 0, "high": 1, "medium": 2, "moderate": 2, "low": 3, "info": 4, "unknown": 5}
    all_vulns.sort(key=lambda v: severity_order.get(v.get("severity", "unknown"), 5))

    return {
        "top_vulnerabilities": all_vulns[:limit],
        "total_found": len(all_vulns),
        "showing": min(limit, len(all_vulns)),
    }
