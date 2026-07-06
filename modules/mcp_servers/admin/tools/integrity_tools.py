"""
Integrity and Test Status Tools Mixin

Provides MCP tools for system integrity monitoring and test status tracking.
Extracted from AdminServer for maintainability.
"""

import logging
from typing import Any, Dict, Optional
from datetime import datetime, timezone

from modules.mcp_servers._framework import mcp_tool

logger = logging.getLogger(__name__)


class IntegrityToolsMixin:
    """
    Mixin providing integrity report and test status tools.

    Tools:
        Test Status:
        - get_test_health: Get overall test health status
        - get_recent_test_failures: Get details of recent test failures
        - run_test_suite: Trigger execution of a test suite

        Integrity Reports:
        - get_latest_integrity_report: Get the most recent integrity report
        - get_integrity_report: Get a specific integrity report by ID
        - list_integrity_reports: List recent integrity reports
    """

    @staticmethod
    def _normalize_checks(raw_checks: Any) -> list[Dict[str, Any]]:
        """Normalize persisted check payloads and drop malformed entries safely."""
        normalized: list[Dict[str, Any]] = []
        for check in raw_checks or []:
            if check is None:
                continue
            if isinstance(check, dict):
                normalized.append(check)
                continue
            if hasattr(check, "__dict__"):
                normalized.append(dict(check.__dict__))
                continue
            normalized.append({"status": "error", "message": str(check)})
        return normalized

    # ========================================================================
    # TEST STATUS AND EXECUTION TOOLS
    # ========================================================================

    @mcp_tool()
    async def get_test_health(
        self,
        days: int = 7,
        include_details: bool = False
    ) -> Dict[str, Any]:
        """
        Get overall test health status for the platform.

        Provides a quick overview of test execution status, pass rates,
        and any current test failures that need attention.

        Args:
            days: Number of days to look back for test history
            include_details: Include detailed breakdown by test suite

        Returns:
            Test health summary including:
            - Overall health status (healthy/degraded/failing)
            - Pass rate percentage
            - Recent execution counts
            - Current failures (if any)
            - Last successful run timestamp
        """
        try:
            from modules.database import SessionLocal
            from modules.models import TestExecution, TestSuite
            from sqlalchemy import func, and_
            from datetime import timedelta
            import json
            from pathlib import Path

            db = SessionLocal()
            try:
                cutoff_date = datetime.now(timezone.utc) - timedelta(days=days)

                # Get recent executions
                recent_executions = db.query(TestExecution).filter(
                    TestExecution.created_at >= cutoff_date
                ).order_by(TestExecution.created_at.desc()).all()

                total_runs = len(recent_executions)
                passed_runs = sum(1 for e in recent_executions if e.status == "completed" and e.failure_count == 0)
                failed_runs = sum(1 for e in recent_executions if e.status == "completed" and e.failure_count > 0)
                error_runs = sum(1 for e in recent_executions if e.status == "failed")

                pass_rate = (passed_runs / total_runs * 100) if total_runs > 0 else 0

                # Determine health status
                if total_runs == 0:
                    health_status = "unknown"
                    health_message = "No test runs in the last {days} days"
                elif pass_rate >= 95:
                    health_status = "healthy"
                    health_message = "Tests are passing consistently"
                elif pass_rate >= 80:
                    health_status = "degraded"
                    health_message = f"Some tests failing ({100 - pass_rate:.1f}% failure rate)"
                else:
                    health_status = "failing"
                    health_message = f"High test failure rate ({100 - pass_rate:.1f}%)"

                # Get last successful run
                last_success = next(
                    (e for e in recent_executions if e.status == "completed" and e.failure_count == 0),
                    None
                )

                # Get current failures (most recent failed tests)
                current_failures = []
                for execution in recent_executions[:10]:
                    if execution.status == "completed" and execution.failure_count > 0:
                        suite = db.query(TestSuite).filter(TestSuite.id == execution.test_suite_id).first()
                        current_failures.append({
                            "suite_name": suite.name if suite else "Unknown",
                            "execution_id": execution.execution_id,
                            "failure_count": execution.failure_count,
                            "timestamp": execution.created_at.isoformat() if execution.created_at else None,
                        })
                        if len(current_failures) >= 5:
                            break

                # Check for file-based test results (from run_tests.py)
                file_result = None
                latest_result_file = Path("logs/test_results/latest_result.json")
                if latest_result_file.exists():
                    try:
                        with open(latest_result_file) as f:
                            file_result = json.load(f)
                    except Exception:
                        pass

                result = {
                    "health_status": health_status,
                    "health_message": health_message,
                    "summary": {
                        "total_runs": total_runs,
                        "passed": passed_runs,
                        "failed": failed_runs,
                        "errored": error_runs,
                        "pass_rate": round(pass_rate, 1),
                    },
                    "last_successful_run": last_success.created_at.isoformat() if last_success and last_success.created_at else None,
                    "current_failures": current_failures,
                    "lookback_days": days,
                }

                # Add file-based result if available
                if file_result:
                    result["latest_cli_run"] = {
                        "scope": file_result.get("scope"),
                        "success": file_result.get("success"),
                        "duration_seconds": file_result.get("duration_seconds"),
                        "timestamp": file_result.get("timestamp"),
                        "execution_mode": file_result.get("execution_mode"),
                    }

                # Add detailed breakdown if requested
                if include_details:
                    suite_stats = {}
                    for execution in recent_executions:
                        suite = db.query(TestSuite).filter(TestSuite.id == execution.test_suite_id).first()
                        suite_name = suite.name if suite else "Unknown"
                        if suite_name not in suite_stats:
                            suite_stats[suite_name] = {"passed": 0, "failed": 0, "errored": 0}
                        if execution.status == "completed" and execution.failure_count == 0:
                            suite_stats[suite_name]["passed"] += 1
                        elif execution.status == "completed":
                            suite_stats[suite_name]["failed"] += 1
                        else:
                            suite_stats[suite_name]["errored"] += 1
                    result["suite_breakdown"] = suite_stats

                logger.info(f"Test health check: {health_status} ({pass_rate:.1f}% pass rate)")
                return result

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error getting test health: {e}")
            return {
                "health_status": "error",
                "health_message": f"Failed to retrieve test health: {str(e)}",
                "error": str(e),
            }

    @mcp_tool()
    async def get_recent_test_failures(
        self,
        limit: int = 10,
        include_logs: bool = True
    ) -> Dict[str, Any]:
        """
        Get details of recent test failures for investigation.

        Retrieves detailed information about failed tests to help
        diagnose issues and track which tests need attention.

        Args:
            limit: Maximum number of failures to return
            include_logs: Include execution logs in response

        Returns:
            List of recent failures with:
            - Test suite and execution info
            - Failure counts and error details
            - Execution logs (if requested)
            - Timestamps and duration
        """
        try:
            from modules.database import SessionLocal
            from modules.models import TestExecution, TestSuite
            from sqlalchemy import or_, and_

            db = SessionLocal()
            try:
                # Get recent failed executions
                failed_executions = db.query(TestExecution).filter(
                    or_(
                        and_(TestExecution.status == "completed", TestExecution.failure_count > 0),
                        TestExecution.status == "failed"
                    )
                ).order_by(TestExecution.created_at.desc()).limit(limit).all()

                failures = []
                for execution in failed_executions:
                    suite = db.query(TestSuite).filter(TestSuite.id == execution.test_suite_id).first()

                    failure_info = {
                        "execution_id": execution.execution_id,
                        "suite_name": suite.name if suite else "Unknown",
                        "suite_slug": suite.slug if suite else None,
                        "status": execution.status,
                        "failure_count": execution.failure_count,
                        "success_count": execution.success_count,
                        "total_count": execution.total_count,
                        "duration_seconds": execution.duration_seconds,
                        "timestamp": execution.created_at.isoformat() if execution.created_at else None,
                        "triggered_by": execution.triggered_by,
                        "result_summary": execution.result_summary,
                    }

                    # Include errors if available
                    if execution.errors:
                        failure_info["errors"] = execution.errors[:5]  # Limit to 5 errors

                    # Include logs if requested
                    if include_logs and execution.logs:
                        # Truncate logs to last 50 entries
                        failure_info["logs"] = execution.logs[-50:] if len(execution.logs) > 50 else execution.logs

                    # Include test results if available
                    if execution.test_results:
                        # Only include failed test results
                        failed_tests = [
                            r for r in execution.test_results
                            if r.get("status") in ("failed", "error")
                        ]
                        failure_info["failed_tests"] = failed_tests[:10]  # Limit to 10

                    failures.append(failure_info)

                return {
                    "failure_count": len(failures),
                    "failures": failures,
                    "message": f"Found {len(failures)} recent test failure(s)" if failures else "No recent test failures",
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error getting test failures: {e}")
            return {
                "failure_count": 0,
                "failures": [],
                "error": str(e),
            }

    @mcp_tool()
    async def run_test_suite(
        self,
        scope: str = "unit",
        file_path: Optional[str] = None,
        pattern: Optional[str] = None,
        background: bool = True
    ) -> Dict[str, Any]:
        """
        Trigger execution of a test suite.

        Runs tests using the unified test runner script. Can run specific
        scopes, individual files, or pattern-matched tests.

        Args:
            scope: Test scope (unit, integration, prompt, conversations, api, performance, e2e, all)
            file_path: Specific test file to run (optional)
            pattern: Pattern to match test names (optional)
            background: Run tests in background (default True)

        Returns:
            Execution status and result file location
        """
        try:
            import subprocess
            from pathlib import Path
            import uuid

            # Build command
            script_path = Path(__file__).parent.parent.parent.parent / "scripts" / "run_tests.py"

            if not script_path.exists():
                return {
                    "success": False,
                    "error": f"Test runner script not found at {script_path}",
                }

            cmd = ["python", str(script_path), "--scope", scope]

            if file_path:
                cmd.extend(["--file", file_path])
            if pattern:
                cmd.extend(["--pattern", pattern])

            execution_id = str(uuid.uuid4())[:8]

            logger.info(f"Starting test execution {execution_id}: {' '.join(cmd)}")

            if background:
                # Run in background
                process = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    cwd=str(script_path.parent.parent),
                )

                return {
                    "success": True,
                    "execution_id": execution_id,
                    "scope": scope,
                    "status": "started",
                    "message": f"Test execution started in background (PID: {process.pid})",
                    "result_file": "logs/test_results/latest_result.json",
                    "command": " ".join(cmd),
                }
            else:
                # Run synchronously (may timeout for long tests)
                result = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=300,  # 5 minute timeout
                    cwd=str(script_path.parent.parent),
                )

                return {
                    "success": result.returncode == 0,
                    "execution_id": execution_id,
                    "scope": scope,
                    "status": "completed" if result.returncode == 0 else "failed",
                    "return_code": result.returncode,
                    "stdout": result.stdout[-5000:] if len(result.stdout) > 5000 else result.stdout,
                    "stderr": result.stderr[-2000:] if len(result.stderr) > 2000 else result.stderr,
                    "result_file": "logs/test_results/latest_result.json",
                }

        except subprocess.TimeoutExpired:
            return {
                "success": False,
                "error": "Test execution timed out (5 minute limit)",
                "suggestion": "Use background=True for longer test suites",
            }
        except Exception as e:
            logger.error(f"Error running test suite: {e}")
            return {
                "success": False,
                "error": str(e),
            }

    # ========================================================================
    # INTEGRITY REPORT TOOLS
    # ========================================================================

    @mcp_tool()
    async def get_latest_integrity_report(
        self,
        scope: str = "platform",
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get the most recent system integrity report.

        Use this to review the latest health check results and identify issues
        that need attention.

        Args:
            scope: "platform" for system-wide or "ecosystem" for ecosystem-specific
            ecosystem_id: Required when scope is "ecosystem"

        Returns:
            Dictionary with:
            - report_id: Unique report identifier
            - status: Overall status ("pass", "warn", "fail")
            - scope: Report scope
            - mode: Check mode used ("light" or "deep")
            - created_at: When the report was generated
            - checks: List of individual check results
            - summary: Counts by status (pass, warn, fail)
            - failed_checks: List of checks that failed (for quick access)
            - warnings: List of checks with warnings
        """
        try:
            from modules.database import SessionLocal
            from modules.models import SystemIntegrityReport

            db = SessionLocal()
            try:
                query = db.query(SystemIntegrityReport).filter(
                    SystemIntegrityReport.scope == scope
                )

                if scope == "ecosystem" and ecosystem_id:
                    query = query.filter(SystemIntegrityReport.ecosystem_id == ecosystem_id)

                report = query.order_by(SystemIntegrityReport.created_at.desc()).first()

                if not report:
                    return {
                        "success": False,
                        "error": f"No integrity reports found for scope={scope}",
                        "scope": scope,
                        "ecosystem_id": ecosystem_id,
                    }

                checks = self._normalize_checks(report.checks)
                failed_checks = [c for c in checks if c.get("status") == "fail"]
                warnings = [c for c in checks if c.get("status") == "warn"]

                logger.info(
                    f"Retrieved latest integrity report: id={report.id}, status={report.status}, "
                    f"failed={len(failed_checks)}, warnings={len(warnings)}"
                )

                return {
                    "success": True,
                    "report_id": report.id,
                    "status": report.status,
                    "scope": report.scope,
                    "mode": report.mode,
                    "ecosystem_id": report.ecosystem_id,
                    "created_at": report.created_at.isoformat() if report.created_at else None,
                    "checks": checks,
                    "summary": report.summary or {},
                    "failed_checks": failed_checks,
                    "warnings": warnings,
                    "metadata": report.report_metadata or {},
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to get latest integrity report: {e}")
            return {
                "success": False,
                "error": str(e),
                "scope": scope,
            }

    @mcp_tool()
    async def get_integrity_report(
        self,
        report_id: int,
    ) -> Dict[str, Any]:
        """
        Get a specific integrity report by ID.

        Use this to retrieve details of a particular report, especially
        when reviewing follow-up tasks that reference a specific report.

        Args:
            report_id: The integrity report ID

        Returns:
            Dictionary with full report details including checks and summary
        """
        try:
            from modules.database import SessionLocal
            from modules.models import SystemIntegrityReport

            db = SessionLocal()
            try:
                report = db.query(SystemIntegrityReport).filter(
                    SystemIntegrityReport.id == report_id
                ).first()

                if not report:
                    return {
                        "success": False,
                        "error": f"Integrity report {report_id} not found",
                        "report_id": report_id,
                    }

                checks = self._normalize_checks(report.checks)
                failed_checks = [c for c in checks if c.get("status") == "fail"]
                warnings = [c for c in checks if c.get("status") == "warn"]

                logger.info(
                    f"Retrieved integrity report {report_id}: status={report.status}, "
                    f"failed={len(failed_checks)}, warnings={len(warnings)}"
                )

                return {
                    "success": True,
                    "report_id": report.id,
                    "status": report.status,
                    "scope": report.scope,
                    "mode": report.mode,
                    "ecosystem_id": report.ecosystem_id,
                    "created_at": report.created_at.isoformat() if report.created_at else None,
                    "checks": checks,
                    "summary": report.summary or {},
                    "failed_checks": failed_checks,
                    "warnings": warnings,
                    "metadata": report.report_metadata or {},
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to get integrity report {report_id}: {e}")
            return {
                "success": False,
                "error": str(e),
                "report_id": report_id,
            }

    @mcp_tool()
    async def list_integrity_reports(
        self,
        scope: str = "platform",
        ecosystem_id: Optional[int] = None,
        limit: int = 10,
        status_filter: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        List recent integrity reports.

        Use this to review historical reports, identify patterns,
        or find specific reports by status.

        Args:
            scope: "platform" or "ecosystem"
            ecosystem_id: Filter by ecosystem (for ecosystem-scoped reports)
            limit: Maximum number of reports to return (default 10, max 50)
            status_filter: Optional filter by status ("pass", "warn", "fail")

        Returns:
            Dictionary with list of reports and summary statistics
        """
        try:
            from modules.database import SessionLocal
            from modules.models import SystemIntegrityReport

            limit = min(max(1, limit), 50)

            db = SessionLocal()
            try:
                query = db.query(SystemIntegrityReport).filter(
                    SystemIntegrityReport.scope == scope
                )

                if scope == "ecosystem" and ecosystem_id:
                    query = query.filter(SystemIntegrityReport.ecosystem_id == ecosystem_id)

                if status_filter:
                    query = query.filter(SystemIntegrityReport.status == status_filter)

                reports = query.order_by(
                    SystemIntegrityReport.created_at.desc()
                ).limit(limit).all()

                # Summarize reports
                report_list = []
                status_counts = {"pass": 0, "warn": 0, "fail": 0}

                for report in reports:
                    checks = self._normalize_checks(report.checks)
                    failed_count = len([c for c in checks if c.get("status") == "fail"])
                    warn_count = len([c for c in checks if c.get("status") == "warn"])

                    status_counts[report.status] = status_counts.get(report.status, 0) + 1

                    report_list.append({
                        "report_id": report.id,
                        "status": report.status,
                        "scope": report.scope,
                        "mode": report.mode,
                        "ecosystem_id": report.ecosystem_id,
                        "created_at": report.created_at.isoformat() if report.created_at else None,
                        "failed_checks": failed_count,
                        "warnings": warn_count,
                        "total_checks": len(checks),
                    })

                logger.info(
                    f"Listed {len(reports)} integrity reports: "
                    f"pass={status_counts['pass']}, warn={status_counts['warn']}, fail={status_counts['fail']}"
                )

                return {
                    "success": True,
                    "reports": report_list,
                    "count": len(reports),
                    "scope": scope,
                    "ecosystem_id": ecosystem_id,
                    "status_filter": status_filter,
                    "status_summary": status_counts,
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to list integrity reports: {e}")
            return {
                "success": False,
                "error": str(e),
                "reports": [],
                "count": 0,
            }
