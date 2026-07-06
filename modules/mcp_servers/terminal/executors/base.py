"""
Base Executor Interface and Data Models

Defines the contract for all execution backends and the
data structures used for requests and results.
"""

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


class ExecutionTier(Enum):
    """Execution tier determines which backend handles the request."""

    DIRECT = "direct"
    """Tier 1: Direct subprocess execution. Fast, no isolation."""

    CLAUDE_CODE = "claude_code"
    """Tier 2: Claude Code CLI. For complex development tasks."""

    E2B_SANDBOX = "e2b_sandbox"
    """Tier 3: E2B Firecracker microVM. Maximum isolation."""

    LOCAL_SANDBOX = "local_sandbox"
    """Self-hosted subprocess sandbox: scrubbed env + POSIX rlimits + hard timeout.
    No key, no daemon, no external containers. For deterministic / low-risk plugin
    execution in dev (see docs/plans/TENANT_PLUGIN_SYSTEM.md §2)."""

    AUTO = "auto"
    """Automatically select tier based on command analysis."""


class ExecutionStatus(Enum):
    """Status of an execution request."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    TIMEOUT = "timeout"
    BLOCKED = "blocked"
    CANCELLED = "cancelled"


@dataclass
class ExecutionRequest:
    """
    Request to execute a command or task.

    Supports both simple commands (Tier 1) and complex natural
    language tasks (Tier 2/3).
    """

    # Core request
    command: str
    """The command or task description to execute."""

    tier: ExecutionTier = ExecutionTier.AUTO
    """Which execution tier to use (or AUTO for automatic selection)."""

    # Execution context
    working_directory: Optional[str] = None
    """Working directory for command execution."""

    environment: Optional[Dict[str, str]] = None
    """Additional environment variables."""

    timeout_seconds: int = 60
    """Maximum execution time in seconds."""

    # For Claude Code (Tier 2)
    max_turns: int = 5
    """Maximum agentic turns for Claude Code."""

    allowed_tools: Optional[List[str]] = None
    """Restrict Claude Code to specific tools."""

    # For E2B Sandbox (Tier 3)
    sandbox_template: Optional[str] = None
    """E2B sandbox template to use."""

    install_packages: Optional[List[str]] = None
    """Packages to install in sandbox before execution."""

    persist_sandbox: bool = False
    """Keep sandbox alive for follow-up commands."""

    sandbox_id: Optional[str] = None
    """Reuse existing sandbox by ID."""

    # Metadata
    agent_id: Optional[int] = None
    ecosystem_id: Optional[int] = None
    request_id: Optional[str] = None

    # Classification (filled by policy engine)
    classification: Optional[str] = None
    risk_score: Optional[float] = None


@dataclass
class ExecutionResult:
    """
    Result of command/task execution.

    Unified result format across all execution tiers.
    """

    # Status
    success: bool
    status: ExecutionStatus
    tier_used: ExecutionTier

    # Output
    exit_code: int = -1
    stdout: str = ""
    stderr: str = ""

    # For Claude Code results
    conversation_id: Optional[str] = None
    """Claude Code conversation ID for follow-up."""

    turns_used: int = 0
    """Number of agentic turns used."""

    files_modified: Optional[List[str]] = None
    """Files modified during execution."""

    # For E2B results
    sandbox_id: Optional[str] = None
    """Sandbox ID if persisted."""

    artifacts: Optional[Dict[str, Any]] = None
    """Generated artifacts (files, images, etc.)."""

    # Timing
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    duration_ms: int = 0

    # Audit
    audit_id: Optional[int] = None
    request_id: Optional[str] = None

    # Errors
    error: Optional[str] = None
    error_type: Optional[str] = None

    # Output metadata
    truncated: bool = False
    output_bytes: int = 0


class BaseExecutor(ABC):
    """
    Abstract base class for execution backends.

    All executors must implement the execute() method and
    provide information about their capabilities.
    """

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        """
        Initialize executor with optional configuration.

        Args:
            config: Executor-specific configuration
        """
        self.config = config or {}
        self.name = self.__class__.__name__
        logger.info(f"Initialized {self.name}")

    @property
    @abstractmethod
    def tier(self) -> ExecutionTier:
        """Return the execution tier this executor handles."""
        pass

    @property
    @abstractmethod
    def is_available(self) -> bool:
        """Check if this executor is available and properly configured."""
        pass

    @abstractmethod
    async def execute(self, request: ExecutionRequest) -> ExecutionResult:
        """
        Execute a command/task.

        Args:
            request: The execution request

        Returns:
            ExecutionResult with output and status
        """
        pass

    async def health_check(self) -> Dict[str, Any]:
        """
        Check health of the executor.

        Returns:
            Dict with health status and details
        """
        return {
            "executor": self.name,
            "tier": self.tier.value,
            "available": self.is_available,
            "config": {k: v for k, v in self.config.items() if not k.lower().endswith("key")},
        }

    def _create_error_result(
        self,
        request: ExecutionRequest,
        error: str,
        error_type: str = "execution_error",
        status: ExecutionStatus = ExecutionStatus.FAILED,
    ) -> ExecutionResult:
        """Helper to create error result."""
        return ExecutionResult(
            success=False,
            status=status,
            tier_used=self.tier,
            exit_code=-1,
            error=error,
            error_type=error_type,
            request_id=request.request_id,
        )
