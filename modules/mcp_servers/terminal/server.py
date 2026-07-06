"""
Terminal MCP Server Implementation

Provides autonomous terminal command execution for AI agents.

Design Philosophy:
- Agents are autonomous by default - no human approval gates
- Guardrails prevent only catastrophic mistakes
- All commands are audited for post-hoc review
- Rollback is prioritized over prevention
"""

import asyncio
import hashlib
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate
from modules.mcp_servers.terminal.policy_engine import PolicyEngine

logger = logging.getLogger(__name__)


class TerminalServer(BaseMCPServer):
    """
    MCP Terminal Server for autonomous command execution.

    Provides tools for:
    - Executing shell commands with audit logging
    - Running Docker container commands
    - Managing terminal sessions
    - Querying execution history
    """

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        """Initialize the terminal server."""
        super().__init__(config)
        self.name = self.config.get("name", "terminal-server")
        self.version = "0.1.0"

        # Default settings
        self.default_timeout = self.config.get("default_timeout", 60)
        self.max_timeout = self.config.get("max_timeout", 600)
        self.output_limit = self.config.get("output_limit", 50000)

        logger.info(f"TerminalServer initialized: {self.name} v{self.version}")

    @mcp_tool(
        name="execute_command",
        title="Execute Command",
        description="Execute a shell command with autonomous policy evaluation and audit logging",
        destructive=True,
        confirmation_required=True,
        estimated_duration=DurationEstimate.MODERATE
    )
    async def execute_command(
        self,
        command: str,
        working_directory: Optional[str] = None,
        timeout_seconds: int = 60,
        environment: Optional[Dict[str, str]] = None,
        db: Optional[Any] = None,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Execute a shell command with autonomous policy evaluation.

        Commands are evaluated against policies:
        - Catastrophic commands (rm -rf /, dd, mkfs) are blocked
        - High-risk commands may require backup first
        - All executions are logged for audit

        Args:
            command: The shell command to execute
            working_directory: Working directory (defaults to current)
            timeout_seconds: Execution timeout (1-600 seconds)
            environment: Additional environment variables

        Returns:
            Dict with success, exit_code, stdout, stderr, duration_ms, audit_id
        """

        # Clamp timeout
        timeout_seconds = max(1, min(timeout_seconds, self.max_timeout))

        # Generate execution ID
        execution_id = str(uuid.uuid4())
        command_hash = hashlib.sha256(command.encode()).hexdigest()

        # Create policy engine
        policy_engine = PolicyEngine(db, ecosystem_id)

        # Evaluate command against policies
        policy_result = policy_engine.evaluate(command, agent_id)

        # Create audit entry
        audit_id = await self._create_audit_entry(
            db=db,
            execution_id=execution_id,
            command=command,
            command_hash=command_hash,
            working_directory=working_directory,
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            classification=policy_result.classification,
            risk_score=policy_result.risk_score,
            policy_name=policy_result.policy_name,
        )

        # Check if blocked
        if policy_result.action == "block":
            await self._update_audit_entry(
                db=db,
                audit_id=audit_id,
                status="blocked",
                blocked_reason=policy_result.message,
            )
            return {
                "success": False,
                "exit_code": -1,
                "stdout": "",
                "stderr": f"Command blocked: {policy_result.message}",
                "duration_ms": 0,
                "audit_id": audit_id,
                "classification": policy_result.classification,
                "blocked": True,
                "blocked_reason": policy_result.message,
            }

        # Execute the command
        try:
            await self._update_audit_entry(
                db=db,
                audit_id=audit_id,
                status="running",
                started_at=datetime.now(timezone.utc),
            )

            start_time = asyncio.get_event_loop().time()

            # Build environment
            env = None
            if environment:
                import os
                env = os.environ.copy()
                env.update(environment)

            # Execute subprocess
            process = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=working_directory,
                env=env,
            )

            try:
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(),
                    timeout=timeout_seconds
                )
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()
                duration_ms = int((asyncio.get_event_loop().time() - start_time) * 1000)

                await self._update_audit_entry(
                    db=db,
                    audit_id=audit_id,
                    status="failed",
                    completed_at=datetime.now(timezone.utc),
                    duration_ms=duration_ms,
                    exit_code=-1,
                    stderr=f"Command timed out after {timeout_seconds} seconds",
                )

                return {
                    "success": False,
                    "exit_code": -1,
                    "stdout": "",
                    "stderr": f"Command timed out after {timeout_seconds} seconds",
                    "duration_ms": duration_ms,
                    "audit_id": audit_id,
                    "classification": policy_result.classification,
                    "timed_out": True,
                }

            duration_ms = int((asyncio.get_event_loop().time() - start_time) * 1000)

            # Decode output
            stdout_str = stdout.decode("utf-8", errors="replace") if stdout else ""
            stderr_str = stderr.decode("utf-8", errors="replace") if stderr else ""

            # Truncate if needed
            truncated = False
            if len(stdout_str) > self.output_limit:
                stdout_str = stdout_str[:self.output_limit] + "\n... [output truncated]"
                truncated = True

            success = process.returncode == 0

            await self._update_audit_entry(
                db=db,
                audit_id=audit_id,
                status="completed" if success else "failed",
                completed_at=datetime.now(timezone.utc),
                duration_ms=duration_ms,
                exit_code=process.returncode,
                stdout=stdout_str[:2000],  # Preview for audit
                stderr=stderr_str[:2000],
                output_truncated=truncated,
                success=success,
            )

            return {
                "success": success,
                "exit_code": process.returncode,
                "stdout": stdout_str,
                "stderr": stderr_str,
                "duration_ms": duration_ms,
                "audit_id": audit_id,
                "classification": policy_result.classification,
                "truncated": truncated,
            }

        except Exception as e:
            logger.error(f"Command execution error: {e}")

            await self._update_audit_entry(
                db=db,
                audit_id=audit_id,
                status="failed",
                completed_at=datetime.now(timezone.utc),
                stderr=str(e),
            )

            return {
                "success": False,
                "exit_code": -1,
                "stdout": "",
                "stderr": f"Execution error: {str(e)}",
                "duration_ms": 0,
                "audit_id": audit_id,
                "classification": policy_result.classification,
                "error": str(e),
            }

    @mcp_tool(
        name="execute_docker_command",
        title="Execute Docker Command",
        description="Execute a command inside a Docker container with policy evaluation",
        destructive=True,
        confirmation_required=True,
        estimated_duration=DurationEstimate.MODERATE
    )
    async def execute_docker_command(
        self,
        container: str,
        command: str,
        working_directory: Optional[str] = None,
        timeout_seconds: int = 60,
        db: Optional[Any] = None,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Execute a command inside a Docker container.

        This wraps `docker exec` for running commands in containers.

        Args:
            container: Container name or ID
            command: Command to run inside the container
            working_directory: Working directory inside container
            timeout_seconds: Execution timeout (1-600 seconds)

        Returns:
            Dict with success, exit_code, stdout, stderr, duration_ms
        """
        # Build docker exec command
        docker_cmd = ["docker", "exec"]

        if working_directory:
            docker_cmd.extend(["-w", working_directory])

        docker_cmd.extend([container, "sh", "-c", command])

        full_command = " ".join(docker_cmd)

        # Execute via main command handler
        return await self.execute_command(
            command=full_command,
            timeout_seconds=timeout_seconds,
            db=db,
            agent_id=agent_id,
            ecosystem_id=ecosystem_id
        )

    @mcp_tool(
        name="get_execution_history",
        title="Get Execution History",
        description="Get recent command execution history with filtering",
        estimated_duration=DurationEstimate.FAST
    )
    async def get_execution_history(
        self,
        limit: int = 20,
        status: Optional[str] = None,
        classification: Optional[str] = None,
        db: Optional[Any] = None,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Get recent command execution history.

        Args:
            limit: Maximum number of entries (1-100)
            status: Filter by status (pending, running, completed, failed, blocked)
            classification: Filter by classification (reversible, needs_backup, catastrophic)

        Returns:
            Dict with list of audit entries
        """

        if not db:
            return {
                "success": False,
                "error": "Database session not available",
                "entries": [],
            }

        try:
            from modules.models import TerminalAuditLog

            limit = max(1, min(limit, 100))

            query = db.query(TerminalAuditLog)

            if ecosystem_id:
                query = query.filter(TerminalAuditLog.ecosystem_id == ecosystem_id)

            if agent_id:
                query = query.filter(TerminalAuditLog.agent_id == agent_id)

            if status:
                query = query.filter(TerminalAuditLog.status == status)

            if classification:
                query = query.filter(TerminalAuditLog.classification == classification)

            query = query.order_by(TerminalAuditLog.created_at.desc()).limit(limit)

            entries = query.all()

            return {
                "success": True,
                "entries": [
                    {
                        "id": e.id,
                        "execution_id": e.execution_id,
                        "command": e.command[:100] + "..." if len(e.command) > 100 else e.command,
                        "status": e.status,
                        "classification": e.classification,
                        "risk_score": e.risk_score,
                        "exit_code": e.exit_code,
                        "duration_ms": e.duration_ms,
                        "success": e.success,
                        "created_at": e.created_at.isoformat() if e.created_at else None,
                        "blocked_reason": e.blocked_reason,
                    }
                    for e in entries
                ],
                "count": len(entries),
            }

        except Exception as e:
            logger.error(f"Error fetching execution history: {e}")
            return {
                "success": False,
                "error": str(e),
                "entries": [],
            }

    @mcp_tool(
        name="get_command_classification",
        title="Get Command Classification",
        description="Get the classification for a command without executing it",
        estimated_duration=DurationEstimate.FAST
    )
    async def get_command_classification(
        self,
        command: str,
        db: Optional[Any] = None,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Get the classification for a command without executing it.

        Use this to understand how a command would be treated before running it.

        Args:
            command: The command to classify

        Returns:
            Dict with classification, risk_score, action, and policy details
        """

        policy_engine = PolicyEngine(db, ecosystem_id)
        result = policy_engine.evaluate(command, agent_id)

        return {
            "success": True,
            "command": command[:100] + "..." if len(command) > 100 else command,
            "classification": result.classification,
            "risk_score": result.risk_score,
            "action": result.action,
            "policy_name": result.policy_name,
            "message": result.message,
            "would_block": result.action == "block",
            "rollback_template": result.rollback_template,
        }

    @mcp_tool(
        name="check_command_safety",
        title="Check Command Safety",
        description="Check multiple commands for safety in batch before execution",
        estimated_duration=DurationEstimate.FAST
    )
    async def check_command_safety(
        self,
        commands: List[str],
        db: Optional[Any] = None,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Check multiple commands for safety in batch.

        Useful for validating a script or series of commands before execution.

        Args:
            commands: List of commands to check

        Returns:
            Dict with safety analysis for each command and overall assessment
        """

        policy_engine = PolicyEngine(db, ecosystem_id)

        results = []
        has_blocked = False
        has_high_risk = False
        total_risk = 0.0

        for cmd in commands[:50]:  # Limit batch size
            result = policy_engine.evaluate(cmd, agent_id)
            results.append({
                "command": cmd[:100] + "..." if len(cmd) > 100 else cmd,
                "classification": result.classification,
                "risk_score": result.risk_score,
                "action": result.action,
                "would_block": result.action == "block",
            })

            if result.action == "block":
                has_blocked = True
            if result.risk_score >= 0.7:
                has_high_risk = True
            total_risk += result.risk_score

        avg_risk = total_risk / len(commands) if commands else 0.0

        return {
            "success": True,
            "commands_checked": len(results),
            "results": results,
            "summary": {
                "has_blocked_commands": has_blocked,
                "has_high_risk_commands": has_high_risk,
                "average_risk_score": round(avg_risk, 2),
                "safe_to_execute": not has_blocked,
            }
        }

    @mcp_tool(
        name="terminal_health_check",
        title="Terminal Health Check",
        description="Check the health status of the Terminal MCP Server",
        estimated_duration=DurationEstimate.INSTANT
    )
    async def health_check(self) -> Dict[str, Any]:
        """Check server health."""
        return {
            "status": "healthy",
            "server": self.name,
            "version": self.version,
            "tools_available": len(self.get_tool_handlers()),
            "max_timeout": self.max_timeout,
            "output_limit": self.output_limit,
        }

    @mcp_tool(
        name="execute_development_task",
        title="Execute Development Task",
        description="Execute a complex development task via Claude Code CLI",
        destructive=True,
        confirmation_required=True,
        estimated_duration=DurationEstimate.SLOW
    )
    async def _execute_development_task(
        self,
        task: str,
        max_turns: int = 5,
        allowed_tools: Optional[List[str]] = None,
        working_directory: Optional[str] = None,
        timeout_seconds: int = 300,
        db: Optional[Any] = None,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Execute a complex development task via Claude Code.

        Use this for natural language tasks like:
        - "Fix the failing tests in src/api/"
        - "Refactor the authentication module"
        - "Add error handling to the database layer"

        Claude Code will analyze the codebase, make changes, and iterate.

        Args:
            task: Natural language description of the task
            max_turns: Maximum agentic turns (1-20)
            allowed_tools: Restrict to specific tools (default: all safe tools)
            working_directory: Project directory
            timeout_seconds: Maximum time (default 5 minutes)

        Returns:
            Dict with success, response, files_modified, turns_used, conversation_id
        """
        from modules.mcp_servers.terminal.executors import (
            ExecutorRouter,
            ExecutionRequest,
            ExecutionTier,
        )

        request = ExecutionRequest(
            command=task,
            tier=ExecutionTier.CLAUDE_CODE,
            working_directory=working_directory,
            timeout_seconds=min(max(60, timeout_seconds), 1800),  # 1 min to 30 min
            max_turns=min(max(1, max_turns), 20),
            allowed_tools=allowed_tools,
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            request_id=str(uuid.uuid4()),
        )

        # Create audit entry
        audit_id = await self._create_audit_entry(
            db=db,
            execution_id=str(uuid.uuid4()),
            command=f"[CLAUDE_CODE] {task}",
            command_hash=hashlib.sha256(task.encode()).hexdigest(),
            working_directory=working_directory,
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            classification="development_task",
            risk_score=0.3,
            policy_name=None,
        )

        await self._update_audit_entry(
            db=db,
            audit_id=audit_id,
            status="running",
            started_at=datetime.now(timezone.utc),
        )

        # Get router and execute
        router = ExecutorRouter()
        result = await router.execute_with_tier(ExecutionTier.CLAUDE_CODE, request)

        await self._update_audit_entry(
            db=db,
            audit_id=audit_id,
            status="completed" if result.success else "failed",
            completed_at=datetime.now(timezone.utc),
            duration_ms=result.duration_ms,
            stdout=result.stdout[:2000] if result.stdout else None,
            stderr=result.stderr[:2000] if result.stderr else None,
            success=result.success,
        )

        return {
            "success": result.success,
            "response": result.stdout,
            "stderr": result.stderr,
            "turns_used": result.turns_used,
            "files_modified": result.files_modified or [],
            "conversation_id": result.conversation_id,
            "duration_ms": result.duration_ms,
            "audit_id": audit_id,
        }

    @mcp_tool(
        name="continue_development_task",
        title="Continue Development Task",
        description="Continue an existing Claude Code conversation with follow-up instructions",
        destructive=True,
        confirmation_required=True,
        estimated_duration=DurationEstimate.SLOW
    )
    async def _continue_development_task(
        self,
        conversation_id: str,
        message: str,
        max_turns: int = 5,
        timeout_seconds: int = 300
    ) -> Dict[str, Any]:
        """
        Continue an existing Claude Code conversation.

        Use this for follow-up instructions like:
        - "Now add tests for the changes you made"
        - "Also update the documentation"
        - "Undo the last change"

        Args:
            conversation_id: ID from previous execute_development_task
            message: Follow-up instructions
            max_turns: Additional turns allowed
            timeout_seconds: Timeout for this interaction

        Returns:
            Dict with success, response, files_modified
        """
        from modules.mcp_servers.terminal.executors import ClaudeCodeExecutor

        executor = ClaudeCodeExecutor()
        if not executor.is_available:
            return {
                "success": False,
                "error": "Claude Code CLI not available",
            }

        result = await executor.continue_conversation(
            conversation_id=conversation_id,
            message=message,
            max_turns=min(max(1, max_turns), 10),
            timeout_seconds=min(max(30, timeout_seconds), 600),
        )

        return {
            "success": result.success,
            "response": result.stdout,
            "stderr": result.stderr,
            "turns_used": result.turns_used,
            "files_modified": result.files_modified or [],
            "conversation_id": conversation_id,
            "duration_ms": result.duration_ms,
        }

    @mcp_tool(
        name="execute_sandboxed_code",
        title="Execute Sandboxed Code",
        description="Execute code in an isolated E2B Firecracker sandbox",
        destructive=True,
        confirmation_required=True,
        estimated_duration=DurationEstimate.MODERATE
    )
    async def _execute_sandboxed_code(
        self,
        code: str,
        language: str = "python",
        install_packages: Optional[List[str]] = None,
        timeout_seconds: int = 60,
        persist_sandbox: bool = False,
        sandbox_id: Optional[str] = None,
        db: Optional[Any] = None,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Execute code in an isolated E2B Firecracker sandbox.

        Use for:
        - Untrusted or agent-generated code
        - Code that modifies system state
        - Testing potentially dangerous operations

        Each sandbox has isolated filesystem, network, and processes.

        Args:
            code: Code to execute
            language: Language ("python", "shell", "node")
            install_packages: Packages to install first (e.g., ["pandas", "npm:lodash"])
            timeout_seconds: Execution timeout (1-300)
            persist_sandbox: Keep sandbox alive for follow-up
            sandbox_id: Reuse existing sandbox

        Returns:
            Dict with success, stdout, stderr, sandbox_id (if persisted), artifacts
        """
        from modules.mcp_servers.terminal.executors import (
            ExecutorRouter,
            ExecutionRequest,
            ExecutionTier,
        )

        # Map language to template
        template_map = {
            "python": "base",
            "shell": "base",
            "bash": "base",
            "node": "node-v20",
            "javascript": "node-v20",
            "data-science": "data-science",
        }
        template = template_map.get(language.lower(), "base")

        request = ExecutionRequest(
            command=code,
            tier=ExecutionTier.E2B_SANDBOX,
            timeout_seconds=min(max(1, timeout_seconds), 300),
            sandbox_template=template,
            install_packages=install_packages,
            persist_sandbox=persist_sandbox,
            sandbox_id=sandbox_id,
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            request_id=str(uuid.uuid4()),
        )

        # Create audit entry
        audit_id = await self._create_audit_entry(
            db=db,
            execution_id=str(uuid.uuid4()),
            command=f"[E2B:{language}] {code[:200]}...",
            command_hash=hashlib.sha256(code.encode()).hexdigest(),
            working_directory=None,
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            classification="sandboxed",
            risk_score=0.2,
            policy_name=None,
        )

        await self._update_audit_entry(
            db=db,
            audit_id=audit_id,
            status="running",
            started_at=datetime.now(timezone.utc),
        )

        # Get router and execute
        router = ExecutorRouter()
        result = await router.execute_with_tier(ExecutionTier.E2B_SANDBOX, request)

        await self._update_audit_entry(
            db=db,
            audit_id=audit_id,
            status="completed" if result.success else "failed",
            completed_at=datetime.now(timezone.utc),
            duration_ms=result.duration_ms,
            stdout=result.stdout[:2000] if result.stdout else None,
            stderr=result.stderr[:2000] if result.stderr else None,
            success=result.success,
        )

        return {
            "success": result.success,
            "stdout": result.stdout,
            "stderr": result.stderr,
            "exit_code": result.exit_code,
            "sandbox_id": result.sandbox_id,
            "artifacts": result.artifacts,
            "duration_ms": result.duration_ms,
            "audit_id": audit_id,
        }

    @mcp_tool(
        name="close_sandbox",
        title="Close Sandbox",
        description="Close a persisted E2B sandbox",
        destructive=True,
        confirmation_required=True,
        estimated_duration=DurationEstimate.FAST
    )
    async def _close_sandbox(
        self,
        sandbox_id: str
    ) -> Dict[str, Any]:
        """
        Close a persisted E2B sandbox.

        Args:
            sandbox_id: ID of sandbox to close

        Returns:
            Dict with success status
        """
        from modules.mcp_servers.terminal.executors import E2BSandboxExecutor

        executor = E2BSandboxExecutor()
        closed = await executor.close_sandbox(sandbox_id)

        return {
            "success": closed,
            "message": f"Sandbox {sandbox_id} closed" if closed else f"Sandbox {sandbox_id} not found",
        }

    @mcp_tool(
        name="get_executor_health",
        title="Get Executor Health",
        description="Get health status of all execution tiers",
        estimated_duration=DurationEstimate.FAST
    )
    async def _get_executor_health(self) -> Dict[str, Any]:
        """
        Get health status of all execution tiers.

        Returns:
            Dict with health status for each tier (direct, claude_code, e2b_sandbox)
        """
        from modules.mcp_servers.terminal.executors import ExecutorRouter

        router = ExecutorRouter()
        return await router.health_check()

    # =========================================================================
    # Audit Logging Helpers
    # =========================================================================

    async def _create_audit_entry(
        self,
        db,
        execution_id: str,
        command: str,
        command_hash: str,
        working_directory: Optional[str],
        agent_id: Optional[int],
        ecosystem_id: Optional[int],
        classification: str,
        risk_score: float,
        policy_name: Optional[str],
    ) -> Optional[int]:
        """Create an audit log entry."""
        if not db:
            return None

        try:
            from modules.models import TerminalAuditLog

            entry = TerminalAuditLog(
                execution_id=execution_id,
                command=command,
                command_hash=command_hash,
                working_directory=working_directory,
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
                classification=classification,
                risk_score=risk_score,
                status="pending",
                started_at=datetime.now(timezone.utc),
            )

            db.add(entry)
            db.commit()
            db.refresh(entry)

            return entry.id

        except Exception as e:
            logger.error(f"Error creating audit entry: {e}")
            db.rollback()
            return None

    async def _update_audit_entry(
        self,
        db,
        audit_id: Optional[int],
        **kwargs
    ):
        """Update an audit log entry."""
        if not db or not audit_id:
            return

        try:
            from modules.models import TerminalAuditLog

            entry = db.query(TerminalAuditLog).filter(
                TerminalAuditLog.id == audit_id
            ).first()

            if entry:
                for key, value in kwargs.items():
                    if hasattr(entry, key):
                        setattr(entry, key, value)

                db.commit()

        except Exception as e:
            logger.error(f"Error updating audit entry: {e}")
            db.rollback()
