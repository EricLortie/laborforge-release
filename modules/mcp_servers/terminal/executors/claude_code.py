"""
Claude Code Executor (Tier 2)

Invokes Claude Code CLI for complex development tasks.
Translates natural language into multi-step code execution.

Best for:
- Complex development workflows
- "Fix the failing tests"
- "Refactor this module"
- Tasks requiring reasoning and iteration
"""

import asyncio
import json
import logging
import os
import shutil
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from modules.mcp_servers.terminal.executors.base import (
    BaseExecutor,
    ExecutionRequest,
    ExecutionResult,
    ExecutionStatus,
    ExecutionTier,
)

logger = logging.getLogger(__name__)


class ClaudeCodeExecutor(BaseExecutor):
    """
    Tier 2: Claude Code CLI execution.

    Invokes `claude -p` for complex tasks that benefit from
    Claude's reasoning, code generation, and multi-step execution.

    Requires Claude Code CLI to be installed and authenticated.
    """

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        super().__init__(config)

        # Configuration
        self.claude_binary = self.config.get("claude_binary", "claude")
        self.default_max_turns = self.config.get("default_max_turns", 5)
        self.max_max_turns = self.config.get("max_max_turns", 20)
        self.default_timeout = self.config.get("default_timeout", 300)  # 5 min default
        self.max_timeout = self.config.get("max_timeout", 1800)  # 30 min max

        # Default tool restrictions for safety
        self.default_allowed_tools = self.config.get("default_allowed_tools", [
            "Read", "Write", "Edit", "Glob", "Grep", "Bash",
            "WebSearch", "WebFetch", "Task",
        ])

        # Cache availability check
        self._is_available: Optional[bool] = None

    @property
    def tier(self) -> ExecutionTier:
        return ExecutionTier.CLAUDE_CODE

    @property
    def is_available(self) -> bool:
        """Check if Claude Code CLI is installed and accessible."""
        if self._is_available is not None:
            return self._is_available

        # Check if claude binary exists
        claude_path = shutil.which(self.claude_binary)
        if claude_path is None:
            logger.warning("Claude Code CLI not found in PATH")
            self._is_available = False
            return False

        # Could also check authentication here
        self._is_available = True
        return True

    async def execute(self, request: ExecutionRequest) -> ExecutionResult:
        """
        Execute task via Claude Code CLI.

        Args:
            request: Execution request with task description

        Returns:
            ExecutionResult with Claude's output and actions
        """
        if not self.is_available:
            return self._create_error_result(
                request,
                "Claude Code CLI is not available. Install with: npm install -g @anthropic-ai/claude-code",
                error_type="dependency_missing",
            )

        started_at = datetime.now(timezone.utc)

        # Build command
        cmd = [self.claude_binary, "-p", request.command]

        # Output format (JSON for structured parsing)
        cmd.extend(["--output-format", "json"])

        # Limit turns
        max_turns = min(
            request.max_turns or self.default_max_turns,
            self.max_max_turns
        )
        cmd.extend(["--max-turns", str(max_turns)])

        # Tool restrictions
        allowed_tools = request.allowed_tools or self.default_allowed_tools
        if allowed_tools:
            cmd.extend(["--allowedTools", ",".join(allowed_tools)])

        # Timeout
        timeout = min(
            max(1, request.timeout_seconds or self.default_timeout),
            self.max_timeout
        )

        # Working directory
        cwd = request.working_directory or os.getcwd()

        logger.info(f"Executing Claude Code: {' '.join(cmd[:5])}... (max_turns={max_turns}, timeout={timeout}s)")

        try:
            # Execute Claude Code CLI
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=cwd,
            )

            try:
                stdout_bytes, stderr_bytes = await asyncio.wait_for(
                    process.communicate(),
                    timeout=timeout
                )
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()

                completed_at = datetime.now(timezone.utc)
                duration_ms = int((completed_at - started_at).total_seconds() * 1000)

                return ExecutionResult(
                    success=False,
                    status=ExecutionStatus.TIMEOUT,
                    tier_used=self.tier,
                    exit_code=-1,
                    stderr=f"Claude Code timed out after {timeout} seconds",
                    started_at=started_at,
                    completed_at=completed_at,
                    duration_ms=duration_ms,
                    error=f"Timeout after {timeout}s",
                    error_type="timeout",
                    request_id=request.request_id,
                )

            completed_at = datetime.now(timezone.utc)
            duration_ms = int((completed_at - started_at).total_seconds() * 1000)

            stdout = stdout_bytes.decode("utf-8", errors="replace") if stdout_bytes else ""
            stderr = stderr_bytes.decode("utf-8", errors="replace") if stderr_bytes else ""

            # Parse JSON output
            result_data = self._parse_claude_output(stdout)

            success = process.returncode == 0

            return ExecutionResult(
                success=success,
                status=ExecutionStatus.COMPLETED if success else ExecutionStatus.FAILED,
                tier_used=self.tier,
                exit_code=process.returncode,
                stdout=result_data.get("response", stdout),
                stderr=stderr,
                conversation_id=result_data.get("conversation_id"),
                turns_used=result_data.get("turns_used", 0),
                files_modified=result_data.get("files_modified"),
                started_at=started_at,
                completed_at=completed_at,
                duration_ms=duration_ms,
                artifacts=result_data.get("artifacts"),
                request_id=request.request_id,
            )

        except FileNotFoundError:
            return self._create_error_result(
                request,
                f"Claude Code CLI not found at: {self.claude_binary}",
                error_type="dependency_missing",
            )
        except Exception as e:
            logger.error(f"Claude Code execution error: {e}", exc_info=True)
            return self._create_error_result(
                request,
                str(e),
                error_type="execution_error",
            )

    def _parse_claude_output(self, stdout: str) -> Dict[str, Any]:
        """
        Parse Claude Code JSON output.

        Args:
            stdout: Raw stdout from Claude Code

        Returns:
            Parsed result data
        """
        try:
            # Try to parse as JSON
            data = json.loads(stdout)

            # Extract relevant fields
            return {
                "response": data.get("result", data.get("response", stdout)),
                "conversation_id": data.get("session_id", data.get("conversation_id")),
                "turns_used": data.get("num_turns", data.get("turns_used", 0)),
                "files_modified": data.get("files_modified", []),
                "artifacts": data.get("artifacts"),
                "cost_usd": data.get("cost_usd"),
                "tokens_used": data.get("tokens_used"),
            }
        except json.JSONDecodeError:
            # Not JSON, return raw output
            return {
                "response": stdout,
                "turns_used": 0,
            }

    async def continue_conversation(
        self,
        conversation_id: str,
        message: str,
        max_turns: int = 5,
        timeout_seconds: int = 300,
    ) -> ExecutionResult:
        """
        Continue an existing Claude Code conversation.

        Args:
            conversation_id: ID of conversation to continue
            message: Follow-up message
            max_turns: Maximum additional turns
            timeout_seconds: Timeout for this interaction

        Returns:
            ExecutionResult
        """
        request = ExecutionRequest(
            command=message,
            max_turns=max_turns,
            timeout_seconds=timeout_seconds,
        )

        # Build command with --continue flag
        cmd = [
            self.claude_binary,
            "--continue", conversation_id,
            "-p", message,
            "--output-format", "json",
            "--max-turns", str(max_turns),
        ]

        started_at = datetime.now(timezone.utc)

        try:
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )

            stdout_bytes, stderr_bytes = await asyncio.wait_for(
                process.communicate(),
                timeout=timeout_seconds
            )

            completed_at = datetime.now(timezone.utc)
            duration_ms = int((completed_at - started_at).total_seconds() * 1000)

            stdout = stdout_bytes.decode("utf-8", errors="replace") if stdout_bytes else ""
            stderr = stderr_bytes.decode("utf-8", errors="replace") if stderr_bytes else ""

            result_data = self._parse_claude_output(stdout)

            return ExecutionResult(
                success=process.returncode == 0,
                status=ExecutionStatus.COMPLETED if process.returncode == 0 else ExecutionStatus.FAILED,
                tier_used=self.tier,
                exit_code=process.returncode,
                stdout=result_data.get("response", stdout),
                stderr=stderr,
                conversation_id=conversation_id,
                turns_used=result_data.get("turns_used", 0),
                files_modified=result_data.get("files_modified"),
                started_at=started_at,
                completed_at=completed_at,
                duration_ms=duration_ms,
            )

        except asyncio.TimeoutError:
            return self._create_error_result(
                request,
                f"Continuation timed out after {timeout_seconds}s",
                error_type="timeout",
                status=ExecutionStatus.TIMEOUT,
            )
        except Exception as e:
            return self._create_error_result(
                request,
                str(e),
                error_type="execution_error",
            )

    async def health_check(self) -> Dict[str, Any]:
        """Check Claude Code CLI health."""
        base_health = await super().health_check()

        # Try to get version
        try:
            process = await asyncio.create_subprocess_exec(
                self.claude_binary, "--version",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, _ = await asyncio.wait_for(process.communicate(), timeout=5)
            version = stdout.decode().strip() if stdout else "unknown"
        except Exception:
            version = "unknown"

        base_health.update({
            "claude_binary": self.claude_binary,
            "version": version,
            "default_max_turns": self.default_max_turns,
            "default_allowed_tools": self.default_allowed_tools,
        })

        return base_health
