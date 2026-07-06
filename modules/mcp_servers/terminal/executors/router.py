"""
Executor Router

Automatically selects the appropriate execution tier based on:
- Explicit tier specification
- Command classification and risk score
- Task complexity analysis
- Available executors

Provides a unified interface for all execution backends.
"""

import logging
import re
from typing import Any, Dict, List, Optional

from modules.mcp_servers.terminal.executors.base import (
    BaseExecutor,
    ExecutionRequest,
    ExecutionResult,
    ExecutionStatus,
    ExecutionTier,
)
from modules.mcp_servers.terminal.executors.direct import DirectExecutor
from modules.mcp_servers.terminal.executors.claude_code import ClaudeCodeExecutor
from modules.mcp_servers.terminal.executors.e2b_sandbox import E2BSandboxExecutor
from modules.mcp_servers.terminal.policy_engine import PolicyEngine

logger = logging.getLogger(__name__)


class ExecutorRouter:
    """
    Routes execution requests to the appropriate executor tier.

    Tier selection logic:
    1. If tier explicitly specified, use that tier
    2. If command is natural language task → Tier 2 (Claude Code)
    3. If code needs isolation (untrusted, risky) → Tier 3 (E2B)
    4. Otherwise → Tier 1 (Direct)
    """

    # Patterns indicating natural language task (use Claude Code)
    NATURAL_LANGUAGE_PATTERNS = [
        r"^(fix|refactor|implement|add|create|update|change|modify|improve|optimize)\s+",
        r"^(write|generate|build|make|develop)\s+",
        r"^(debug|troubleshoot|diagnose|investigate|analyze)\s+",
        r"^(review|check|validate|verify|test)\s+(the|this|my|our)\s+",
        r"(and then|after that|once done|when finished)",
        r"^(can you|could you|please|help me)\s+",
    ]

    # Patterns indicating need for isolation (use E2B)
    ISOLATION_PATTERNS = [
        r"```(python|javascript|typescript|bash|sh)",  # Code blocks
        r"(eval|exec|compile)\s*\(",  # Dynamic code execution
        r"import\s+(os|subprocess|sys|shutil)",  # System imports
        r"(requests|urllib(\.request)?|httpx)\.(get|post|put|delete|urlopen)",  # Network calls
        r"open\s*\([^)]*,\s*['\"]w",  # File writes
        r"(rm|mv|cp)\s+-[rf]",  # Dangerous file ops
    ]

    # Quick commands that should always use direct execution
    QUICK_COMMANDS = [
        r"^(ls|pwd|whoami|hostname|date|uptime|df|du|free)(\s|$)",
        r"^git\s+(status|log|diff|branch|show|ls-files)",
        r"^docker\s+(ps|images|logs|inspect)",
        r"^(cat|head|tail|wc|file|which|type)\s+",
        r"^(echo|printf)\s+",
        r"^(env|printenv|export)(\s|$)",
    ]

    def __init__(
        self,
        config: Optional[Dict[str, Any]] = None,
        policy_engine: Optional[PolicyEngine] = None,
    ):
        """
        Initialize router with executors.

        Args:
            config: Configuration for executors
            policy_engine: Optional policy engine for classification
        """
        self.config = config or {}
        self.policy_engine = policy_engine

        # Initialize executors
        self.executors: Dict[ExecutionTier, BaseExecutor] = {
            ExecutionTier.DIRECT: DirectExecutor(
                self.config.get("direct", {})
            ),
            ExecutionTier.CLAUDE_CODE: ClaudeCodeExecutor(
                self.config.get("claude_code", {})
            ),
            ExecutionTier.E2B_SANDBOX: E2BSandboxExecutor(
                self.config.get("e2b_sandbox", {})
            ),
        }

        logger.info(f"ExecutorRouter initialized with {len(self.executors)} executors")

    async def execute(self, request: ExecutionRequest) -> ExecutionResult:
        """
        Execute request using appropriate tier.

        Args:
            request: Execution request

        Returns:
            ExecutionResult from selected executor
        """
        # Determine tier
        tier = self._select_tier(request)
        request.tier = tier

        logger.info(f"Routing to {tier.value}: {request.command[:50]}...")

        # Get executor
        executor = self.executors.get(tier)

        if not executor:
            return ExecutionResult(
                success=False,
                status=ExecutionStatus.FAILED,
                tier_used=tier,
                exit_code=-1,
                error=f"No executor available for tier: {tier.value}",
                error_type="no_executor",
            )

        # Check availability
        if not executor.is_available:
            # Try fallback
            fallback_tier = self._get_fallback_tier(tier)
            if fallback_tier and self.executors.get(fallback_tier, {}).is_available:
                logger.warning(f"{tier.value} not available, falling back to {fallback_tier.value}")
                executor = self.executors[fallback_tier]
                request.tier = fallback_tier
            else:
                return ExecutionResult(
                    success=False,
                    status=ExecutionStatus.FAILED,
                    tier_used=tier,
                    exit_code=-1,
                    error=f"Executor {tier.value} not available and no fallback",
                    error_type="executor_unavailable",
                )

        # Execute
        return await executor.execute(request)

    def _select_tier(self, request: ExecutionRequest) -> ExecutionTier:
        """
        Select appropriate execution tier.

        Args:
            request: Execution request

        Returns:
            Selected ExecutionTier
        """
        # Explicit tier specified
        if request.tier != ExecutionTier.AUTO:
            return request.tier

        command = request.command.strip()

        # Quick commands → Direct
        if self._is_quick_command(command):
            return ExecutionTier.DIRECT

        # Natural language task → Claude Code
        if self._is_natural_language_task(command):
            return ExecutionTier.CLAUDE_CODE

        # Needs isolation → E2B
        if self._needs_isolation(command, request):
            return ExecutionTier.E2B_SANDBOX

        # Use policy engine classification if available
        if self.policy_engine and request.risk_score:
            if request.risk_score >= 0.7:
                return ExecutionTier.E2B_SANDBOX
            elif request.classification == "needs_backup":
                return ExecutionTier.E2B_SANDBOX

        # Default to direct execution
        return ExecutionTier.DIRECT

    def _is_quick_command(self, command: str) -> bool:
        """Check if command is a quick read-only command."""
        for pattern in self.QUICK_COMMANDS:
            if re.search(pattern, command, re.IGNORECASE):
                return True
        return False

    def _is_natural_language_task(self, command: str) -> bool:
        """Check if command is a natural language task description."""
        # Multi-word sentences are likely natural language
        words = command.split()
        if len(words) > 10:
            return True

        # Check patterns
        for pattern in self.NATURAL_LANGUAGE_PATTERNS:
            if re.search(pattern, command, re.IGNORECASE):
                return True

        return False

    def _needs_isolation(self, command: str, request: ExecutionRequest) -> bool:
        """Check if command needs sandboxed execution."""
        # Check isolation patterns
        for pattern in self.ISOLATION_PATTERNS:
            if re.search(pattern, command, re.IGNORECASE | re.MULTILINE):
                return True

        # Sandbox explicitly requested
        if request.sandbox_id or request.sandbox_template:
            return True

        # Packages to install suggest sandbox
        if request.install_packages:
            return True

        return False

    def _get_fallback_tier(self, tier: ExecutionTier) -> Optional[ExecutionTier]:
        """Get fallback tier if preferred not available."""
        fallbacks = {
            ExecutionTier.CLAUDE_CODE: ExecutionTier.DIRECT,
            ExecutionTier.E2B_SANDBOX: ExecutionTier.DIRECT,
        }
        return fallbacks.get(tier)

    async def execute_with_tier(
        self,
        tier: ExecutionTier,
        request: ExecutionRequest,
    ) -> ExecutionResult:
        """
        Execute with specific tier (no auto-selection).

        Args:
            tier: Specific tier to use
            request: Execution request

        Returns:
            ExecutionResult
        """
        request.tier = tier
        executor = self.executors.get(tier)

        if not executor or not executor.is_available:
            return ExecutionResult(
                success=False,
                status=ExecutionStatus.FAILED,
                tier_used=tier,
                exit_code=-1,
                error=f"Executor {tier.value} not available",
                error_type="executor_unavailable",
            )

        return await executor.execute(request)

    async def health_check(self) -> Dict[str, Any]:
        """Check health of all executors."""
        health = {
            "router": "healthy",
            "executors": {},
        }

        for tier, executor in self.executors.items():
            try:
                executor_health = await executor.health_check()
                health["executors"][tier.value] = executor_health
            except Exception as e:
                health["executors"][tier.value] = {
                    "available": False,
                    "error": str(e),
                }

        # Overall health
        available_count = sum(
            1 for h in health["executors"].values()
            if h.get("available", False)
        )
        health["available_executors"] = available_count
        health["total_executors"] = len(self.executors)

        return health

    def get_executor(self, tier: ExecutionTier) -> Optional[BaseExecutor]:
        """Get executor for specific tier."""
        return self.executors.get(tier)

    def list_available_tiers(self) -> List[ExecutionTier]:
        """List tiers with available executors."""
        return [
            tier for tier, executor in self.executors.items()
            if executor.is_available
        ]
