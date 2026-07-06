"""
Test Execution Engine - Pytest Integration

This module integrates pytest with the database test suite system,
executing real pytest tests instead of hardcoded stubs.
"""

import asyncio
import json
import logging
import os
import subprocess
import uuid
from datetime import datetime, timezone
from enum import Enum
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Any, Optional

from sqlalchemy.orm import Session
from sqlalchemy import select

from modules.models import TestSuite, TestExecution, Agent, Ecosystem
from modules.database import get_db_session


logger = logging.getLogger(__name__)


class TestStatus(Enum):
    """Test execution statuses."""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class TestTrigger(Enum):
    """Test execution triggers."""
    MANUAL = "manual"
    SYSTEM_START = "system_start"
    SYSTEM_RESTART = "system_restart"
    SCHEDULED = "scheduled"
    AGENT_REQUESTED = "agent_requested"


@dataclass
class TestResult:
    """Individual test result."""
    test_name: str
    status: str
    duration: float
    result: Any
    error: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None


@dataclass
class TestExecutionContext:
    """Context for test execution."""
    test_suite: TestSuite
    execution_id: str
    variables: Dict[str, Any]
    agents: List[Agent]
    ecosystem: Optional[Ecosystem] = None
    user_id: Optional[int] = None


class TestExecutionEngine:
    """Main test execution engine - integrates pytest with database test suites."""
    
    def __init__(self):
        self.active_executions: Dict[str, asyncio.Task] = {}
        self.project_root = Path(__file__).parent.parent
    
    async def execute_test_suite(
        self,
        test_suite_id: int,
        execution_mode: str = "manual",
        triggered_by: str = "user",
        triggered_by_id: Optional[int] = None,
        variables: Optional[Dict[str, Any]] = None,
        ecosystem_slug: Optional[str] = None,
    ) -> str:
        """Execute a test suite using pytest."""
        
        db = next(get_db_session())
        try:
            # Get test suite
            test_suite = db.execute(
                select(TestSuite).where(TestSuite.id == test_suite_id)
            ).scalar_one_or_none()
            
            if not test_suite:
                raise ValueError(f"Test suite {test_suite_id} not found")
            
            if not test_suite.is_active:
                raise ValueError(f"Test suite {test_suite.name} is not active")
            
            # Create execution record
            execution_id = str(uuid.uuid4())
            execution = TestExecution(
                test_suite_id=test_suite_id,
                execution_id=execution_id,
                execution_mode=execution_mode,
                triggered_by=triggered_by,
                triggered_by_id=triggered_by_id,
                status=TestStatus.PENDING.value,
                start_time=datetime.now(timezone.utc)
            )
            
            db.add(execution)
            db.commit()
            
            # Start execution asynchronously
            task = asyncio.create_task(
                self._execute_test_suite_async(
                    execution_id,
                    test_suite,
                    variables or {},
                    ecosystem_slug=ecosystem_slug,
                )
            )
            self.active_executions[execution_id] = task
            
            logger.info(f"Started pytest execution {execution_id} for {test_suite.name}")
            return execution_id
            
        except Exception as e:
            logger.error(f"Failed to start test suite execution: {e}", exc_info=True)
            raise
        finally:
            db.close()

    async def execute_test_suite_blocking(
        self,
        test_suite_id: int,
        execution_mode: str = "manual",
        triggered_by: str = "user",
        triggered_by_id: Optional[int] = None,
        variables: Optional[Dict[str, Any]] = None,
        ecosystem_slug: Optional[str] = None,
    ) -> str:
        """
        Execute a test suite and wait for completion.

        This is intended for non-server contexts (install/reset orchestration)
        where there is no long-lived event loop to keep background tasks alive.
        """
        db = next(get_db_session())
        try:
            test_suite = db.execute(
                select(TestSuite).where(TestSuite.id == test_suite_id)
            ).scalar_one_or_none()
            if not test_suite:
                raise ValueError(f"Test suite {test_suite_id} not found")
            if not test_suite.is_active:
                raise ValueError(f"Test suite {test_suite.name} is not active")

            execution_id = str(uuid.uuid4())
            execution = TestExecution(
                test_suite_id=test_suite_id,
                execution_id=execution_id,
                execution_mode=execution_mode,
                triggered_by=triggered_by,
                triggered_by_id=triggered_by_id,
                status=TestStatus.PENDING.value,
                start_time=datetime.now(timezone.utc),
            )
            db.add(execution)
            db.commit()

            await self._execute_test_suite_async(
                execution_id,
                test_suite,
                variables or {},
                ecosystem_slug=ecosystem_slug,
            )

            return execution_id
        finally:
            db.close()
    
    async def _execute_test_suite_async(
        self,
        execution_id: str,
        test_suite: TestSuite,
        variables: Dict[str, Any],
        ecosystem_slug: Optional[str] = None,
    ):
        """Execute test suite asynchronously using pytest."""
        
        db = next(get_db_session())
        try:
            # Update status to running
            execution = db.execute(
                select(TestExecution).where(TestExecution.execution_id == execution_id)
            ).scalar_one_or_none()
            
            if not execution:
                logger.error(f"Execution {execution_id} not found")
                return
            
            execution.status = TestStatus.RUNNING.value
            db.commit()
            
            # Determine pytest path and markers from test suite config
            pytest_config = test_suite.test_config or {}
            pytest_path = pytest_config.get("pytest_path", f"tests/{test_suite.category}")
            pytest_markers = pytest_config.get("pytest_markers", test_suite.tags or [])
            
            # Execute pytest
            pytest_out = await self._run_pytest(
                pytest_path=pytest_path,
                markers=pytest_markers,
                execution_id=execution_id,
                variables=variables
            )
            results = (pytest_out.get("results") or []) if isinstance(pytest_out, dict) else []
            returncode = int(pytest_out.get("returncode", -1)) if isinstance(pytest_out, dict) else -1
            
            # Update execution record with results
            #
            # Important: pytest uses exit code 5 for "no tests collected".
            # For some suites (marker-based, opt-in suites), that should not be treated as a hard failure.
            success_count = len([r for r in results if r.status == "passed"])
            failure_count = len([r for r in results if r.status in ("failed", "error")])
            total_count = len(results)

            # Consider returncode 0 (normal) and 5 (no tests collected) as non-fatal.
            non_fatal_returncode = returncode in (0, 5)
            execution.status = (
                TestStatus.COMPLETED.value
                if non_fatal_returncode and failure_count == 0
                else TestStatus.FAILED.value
            )
            execution.end_time = datetime.now(timezone.utc)
            execution.duration_seconds = (execution.end_time - execution.start_time).total_seconds()
            execution.test_results = [result.__dict__ for result in results]
            execution.success_count = success_count
            # Count both explicit failures and pytest "error" outcomes as failures
            execution.failure_count = failure_count
            execution.total_count = total_count
            execution.result_summary = self._generate_result_summary(results)
            
            db.commit()
            logger.info(f"Completed pytest execution {execution_id}: {execution.success_count}/{execution.total_count} passed")
            
        except Exception as e:
            logger.error(f"Pytest execution {execution_id} failed: {e}", exc_info=True)
            await self._handle_execution_error(execution_id, str(e), db)
        finally:
            db.close()
            if execution_id in self.active_executions:
                del self.active_executions[execution_id]
    
    async def _run_pytest(
        self,
        pytest_path: str,
        markers: List[str],
        execution_id: str,
        variables: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Run pytest and parse results."""
        
        # Create results directory for this run.
        # Use the date-prefixed folder naming convention documented in docs/testing/TEST_LOGGING_STRATEGY.md
        folder_name = f"{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{execution_id[:8]}"
        results_dir = self.project_root / "logs" / "test_results" / folder_name
        results_dir.mkdir(parents=True, exist_ok=True)
        results_file = results_dir / "pytest_results.json"
        
        # Build pytest command
        cmd = [
            "python", "-m", "pytest",
            pytest_path,
            "--json-report",
            f"--json-report-file={results_file}",
            "--json-report-indent=2",
            "-v"
        ]
        
        # Add markers if specified
        if markers:
            marker_expr = " and ".join(markers)
            cmd.extend(["-m", marker_expr])
        
        # Set environment variables
        env = os.environ.copy()
        for key, value in variables.items():
            env[f"PYTEST_{key.upper()}"] = str(value)
        
        logger.info(f"Running pytest: {' '.join(cmd)}")
        
        try:
            # Run pytest
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
                cwd=str(self.project_root)
            )
            
            stdout, stderr = await process.communicate()
            returncode = int(getattr(process, "returncode", -1) or 0)
            
            # Log output
            if stdout:
                logger.info(f"Pytest stdout:\n{stdout.decode()}")
            if stderr:
                logger.warning(f"Pytest stderr:\n{stderr.decode()}")
            
            # Parse JSON report
            if results_file.exists():
                with open(results_file, 'r') as f:
                    pytest_report = json.load(f)

                return {
                    "results": self._parse_pytest_results(pytest_report),
                    "returncode": returncode,
                    "results_file": str(results_file),
                }
            else:
                logger.error(f"Pytest results file not found: {results_file}")
                return {"results": [], "returncode": returncode, "results_file": str(results_file)}
                
        except Exception as e:
            logger.error(f"Failed to run pytest: {e}", exc_info=True)
            return {"results": [], "returncode": -1, "results_file": str(results_file), "error": str(e)}
    
    def _parse_pytest_results(self, pytest_report: Dict[str, Any]) -> List[TestResult]:
        """Parse pytest JSON report into TestResult objects."""
        
        results = []
        
        # Get test results from report
        tests = pytest_report.get("tests", [])
        
        for test in tests:
            # Extract test information
            test_name = test.get("nodeid", "unknown")
            outcome = test.get("outcome", "failed")  # passed, failed, skipped, error
            duration = test.get("duration", 0.0)
            
            # Preserve pytest outcome while normalizing unexpected values
            if outcome not in ("passed", "failed", "skipped", "error"):
                outcome = "error"
            status = outcome
            
            # Extract error information if test failed
            error = None
            if outcome in ["failed", "error"]:
                call_info = test.get("call", {})
                error = call_info.get("longrepr", "Test failed")
            
            # Extract result data
            result_data = {
                "outcome": outcome,
                "test_id": test_name,
                "duration": duration
            }
            
            # Add any captured output
            if "stdout" in test:
                result_data["stdout"] = test["stdout"]
            if "stderr" in test:
                result_data["stderr"] = test["stderr"]
            
            results.append(TestResult(
                test_name=test_name,
                status=status,
                duration=duration,
                result=result_data,
                error=error,
                metadata={
                    "pytest_outcome": outcome,
                    "test_file": test.get("location", ["unknown"])[0],
                    "line_number": test.get("location", [None, None])[1]
                }
            ))
        
        return results
    
    def _generate_result_summary(self, results: List[TestResult]) -> str:
        """Generate human-readable summary of test results."""
        
        total = len(results)
        passed = len([r for r in results if r.status == "passed"])
        failed = len([r for r in results if r.status in ("failed", "error")])
        skipped = len([r for r in results if r.status == "skipped"])
        
        summary = f"Executed {total} tests: {passed} passed, {failed} failed, {skipped} skipped"
        
        if failed > 0:
            summary += "\n\nFailed tests:"
            for result in results:
                if result.status in ("failed", "error"):
                    summary += f"\n  - {result.test_name}"
                    if result.error:
                        # Truncate long error messages
                        error_preview = result.error[:200] + "..." if len(result.error) > 200 else result.error
                        summary += f"\n    Error: {error_preview}"
        
        return summary
    
    async def _handle_execution_error(self, execution_id: str, error: str, db: Session):
        """Handle execution error."""
        
        try:
            execution = db.execute(
                select(TestExecution).where(TestExecution.execution_id == execution_id)
            ).scalar_one_or_none()
            
            if execution:
                execution.status = TestStatus.FAILED.value
                execution.end_time = datetime.now(timezone.utc)
                execution.duration_seconds = (execution.end_time - execution.start_time).total_seconds()
                execution.errors = [error]
                execution.result_summary = f"Execution failed: {error}"
                db.commit()
        except Exception as e:
            logger.error(f"Failed to update execution error: {e}", exc_info=True)
    
    async def get_execution_status(self, execution_id: str) -> Optional[Dict[str, Any]]:
        """Get current status of a test execution."""
        
        db = next(get_db_session())
        try:
            execution = db.execute(
                select(TestExecution).where(TestExecution.execution_id == execution_id)
            ).scalar_one_or_none()
            
            if not execution:
                return None
            
            return {
                "execution_id": execution.execution_id,
                "status": execution.status,
                "start_time": execution.start_time.isoformat() if execution.start_time else None,
                "end_time": execution.end_time.isoformat() if execution.end_time else None,
                "duration_seconds": execution.duration_seconds,
                "total_count": execution.total_count,
                "success_count": execution.success_count,
                "failure_count": execution.failure_count,
                "result_summary": execution.result_summary
            }
        finally:
            db.close()
    
    async def cancel_execution(self, execution_id: str) -> bool:
        """Cancel a running test execution."""
        
        if execution_id in self.active_executions:
            task = self.active_executions[execution_id]
            task.cancel()
            
            # Update database
            db = next(get_db_session())
            try:
                execution = db.execute(
                    select(TestExecution).where(TestExecution.execution_id == execution_id)
                ).scalar_one_or_none()
                
                if execution:
                    execution.status = TestStatus.CANCELLED.value
                    execution.end_time = datetime.now(timezone.utc)
                    execution.duration_seconds = (execution.end_time - execution.start_time).total_seconds()
                    db.commit()
                    
                return True
            finally:
                db.close()
        
        return False


# Global engine instance
_engine = None

def get_test_engine() -> TestExecutionEngine:
    """Get or create the global test engine instance."""
    global _engine
    if _engine is None:
        _engine = TestExecutionEngine()
    return _engine
