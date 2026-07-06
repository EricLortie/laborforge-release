"""
Direct Executor (Tier 1)

Simple subprocess execution for quick, trusted commands.
Fastest execution with no isolation overhead.

Best for:
- Read-only commands (ls, git status, cat)
- Trusted development commands
- Quick system queries
"""

import asyncio
import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from modules.mcp_servers.terminal.executors.base import (
    BaseExecutor,
    ExecutionRequest,
    ExecutionResult,
    ExecutionStatus,
    ExecutionTier,
)

logger = logging.getLogger(__name__)


class DirectExecutor(BaseExecutor):
    """
    Tier 1: Direct subprocess execution.

    Executes commands directly via asyncio subprocess.
    Fast but provides no isolation - runs with same
    permissions as the parent process.
    """

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        super().__init__(config)

        # Configuration
        self.default_timeout = self.config.get("default_timeout", 60)
        self.max_timeout = self.config.get("max_timeout", 600)
        self.max_output_size = self.config.get("max_output_size", 100_000)
        self.default_shell = self.config.get("shell", "/bin/bash")

    @property
    def tier(self) -> ExecutionTier:
        return ExecutionTier.DIRECT

    @property
    def is_available(self) -> bool:
        """Direct execution is always available."""
        return True

    async def execute(self, request: ExecutionRequest) -> ExecutionResult:
        """
        Execute command via subprocess.

        Args:
            request: Execution request with command and options

        Returns:
            ExecutionResult with stdout, stderr, exit code
        """
        started_at = datetime.now(timezone.utc)

        # Clamp timeout
        timeout = min(
            max(1, request.timeout_seconds),
            self.max_timeout
        )

        # Build environment
        env = None
        if request.environment:
            env = os.environ.copy()
            env.update(request.environment)

        try:
            # Create subprocess
            process = await asyncio.create_subprocess_shell(
                request.command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=request.working_directory,
                env=env,
            )

            try:
                # Wait for completion with timeout
                stdout_bytes, stderr_bytes = await asyncio.wait_for(
                    process.communicate(),
                    timeout=timeout
                )
            except asyncio.TimeoutError:
                # Kill the process on timeout
                process.kill()
                await process.wait()

                completed_at = datetime.now(timezone.utc)
                duration_ms = int((completed_at - started_at).total_seconds() * 1000)

                return ExecutionResult(
                    success=False,
                    status=ExecutionStatus.TIMEOUT,
                    tier_used=self.tier,
                    exit_code=-1,
                    stdout="",
                    stderr=f"Command timed out after {timeout} seconds",
                    started_at=started_at,
                    completed_at=completed_at,
                    duration_ms=duration_ms,
                    error=f"Timeout after {timeout}s",
                    error_type="timeout",
                    request_id=request.request_id,
                )

            completed_at = datetime.now(timezone.utc)
            duration_ms = int((completed_at - started_at).total_seconds() * 1000)

            # Decode output
            stdout = stdout_bytes.decode("utf-8", errors="replace") if stdout_bytes else ""
            stderr = stderr_bytes.decode("utf-8", errors="replace") if stderr_bytes else ""

            # Track original size
            output_bytes = len(stdout_bytes) + len(stderr_bytes)

            # Truncate if needed
            truncated = False
            if len(stdout) > self.max_output_size:
                stdout = stdout[:self.max_output_size] + "\n... [output truncated]"
                truncated = True

            if len(stderr) > self.max_output_size:
                stderr = stderr[:self.max_output_size] + "\n... [stderr truncated]"
                truncated = True

            success = process.returncode == 0

            return ExecutionResult(
                success=success,
                status=ExecutionStatus.COMPLETED if success else ExecutionStatus.FAILED,
                tier_used=self.tier,
                exit_code=process.returncode,
                stdout=stdout,
                stderr=stderr,
                started_at=started_at,
                completed_at=completed_at,
                duration_ms=duration_ms,
                truncated=truncated,
                output_bytes=output_bytes,
                request_id=request.request_id,
            )

        except FileNotFoundError as e:
            return self._create_error_result(
                request,
                f"Command not found: {e}",
                error_type="command_not_found",
            )
        except PermissionError as e:
            return self._create_error_result(
                request,
                f"Permission denied: {e}",
                error_type="permission_denied",
            )
        except Exception as e:
            logger.error(f"Direct execution error: {e}", exc_info=True)
            return self._create_error_result(
                request,
                str(e),
                error_type="execution_error",
            )

    async def execute_in_docker(
        self,
        request: ExecutionRequest,
        container: str,
    ) -> ExecutionResult:
        """
        Execute command inside a Docker container.

        Args:
            request: Execution request
            container: Container name or ID

        Returns:
            ExecutionResult
        """
        # Build docker exec command
        docker_cmd = ["docker", "exec"]

        if request.working_directory:
            docker_cmd.extend(["-w", request.working_directory])

        # Add environment variables
        if request.environment:
            for key, value in request.environment.items():
                docker_cmd.extend(["-e", f"{key}={value}"])

        docker_cmd.extend([container, "sh", "-c", request.command])

        # Create modified request with docker command
        docker_request = ExecutionRequest(
            command=" ".join(docker_cmd),
            timeout_seconds=request.timeout_seconds,
            agent_id=request.agent_id,
            ecosystem_id=request.ecosystem_id,
            request_id=request.request_id,
        )

        return await self.execute(docker_request)
