"""
Claude Code Backend

Implements the coding agent interface for Claude Code (Anthropic's CLI coding agent).
Wraps the existing Claude Code client infrastructure.
"""

import logging
import uuid
from typing import Any, AsyncIterator, Dict, List, Optional

from modules.providers.coding_agents.base import (
    BaseCodingAgentBackend,
    CodingAgentConfig,
    CodingCapability,
    CodingTask,
    CodingTaskResult,
)

logger = logging.getLogger(__name__)


class ClaudeCodeBackend(BaseCodingAgentBackend):
    """
    Claude Code backend implementation.

    Uses the existing Claude Code client to execute coding tasks.
    """

    def __init__(self, config: CodingAgentConfig):
        super().__init__(config)
        self._client = None

    @property
    def backend_id(self) -> str:
        return "claude_code"

    @property
    def display_name(self) -> str:
        return "Claude Code"

    @property
    def capabilities(self) -> List[CodingCapability]:
        return [
            CodingCapability.CODE_GENERATION,
            CodingCapability.CODE_REVIEW,
            CodingCapability.BUG_FIXING,
            CodingCapability.REFACTORING,
            CodingCapability.TESTING,
            CodingCapability.DOCUMENTATION,
            CodingCapability.GIT_CLONE,
            CodingCapability.GIT_COMMIT,
            CodingCapability.GIT_PUSH,
            CodingCapability.GIT_PR,
            CodingCapability.DOCKER_BUILD,
            CodingCapability.CODEBASE_ANALYSIS,
            CodingCapability.MULTI_TURN_SESSIONS,
            CodingCapability.SESSION_PERSISTENCE,
        ]

    def _get_client(self):
        """Get or create the Claude Code client."""
        if self._client is None:
            try:
                from modules.providers.external_agents.runtimes.claude_code.client import (
                    ClaudeCodeClient,
                )
                from modules.providers.external_agents.runtimes.claude_code.config import (
                    ClaudeCodeConfig,
                )

                cc_config = ClaudeCodeConfig(
                    gateway_url=self.config.gateway_url or "http://claude-code:8090",
                    max_turns=self.config.max_turns,
                    timeout=self.config.timeout_seconds,
                )
                self._client = ClaudeCodeClient(cc_config)
            except ImportError:
                logger.warning("Claude Code client not available")
                return None
        return self._client

    async def health_check(self) -> bool:
        """Check if Claude Code is healthy."""
        client = self._get_client()
        if not client:
            return False
        try:
            return await client.health_check()
        except Exception as e:
            logger.warning(f"Claude Code health check failed: {e}")
            return False

    async def execute(self, task: CodingTask) -> CodingTaskResult:
        """Execute a coding task using Claude Code."""
        client = self._get_client()
        if not client:
            return CodingTaskResult(
                success=False,
                task_id=str(uuid.uuid4()),
                output="",
                error="Claude Code client not available",
            )

        try:
            # Build the prompt based on task type
            prompt = self._build_prompt(task)

            # Execute via the client
            result = await client.execute_task(
                task=prompt,
                working_directory=task.working_directory,
                max_turns=task.max_turns or self.config.max_turns,
            )

            return CodingTaskResult(
                success=result.get("success", True),
                task_id=result.get("task_id", str(uuid.uuid4())),
                output=result.get("output", ""),
                artifacts=result.get("artifacts", []),
                files_modified=result.get("files_modified", []),
                files_created=result.get("files_created", []),
                session_id=result.get("session_id"),
                metadata=result.get("metadata", {}),
            )

        except Exception as e:
            logger.error(f"Claude Code execution failed: {e}")
            return CodingTaskResult(
                success=False,
                task_id=str(uuid.uuid4()),
                output="",
                error=str(e),
            )

    async def execute_streaming(
        self, task: CodingTask
    ) -> AsyncIterator[Dict[str, Any]]:
        """Execute with streaming output."""
        client = self._get_client()
        if not client:
            yield {
                "type": "error",
                "error": "Claude Code client not available",
            }
            return

        try:
            prompt = self._build_prompt(task)

            async for event in client.execute_streaming(
                task=prompt,
                working_directory=task.working_directory,
                max_turns=task.max_turns or self.config.max_turns,
            ):
                yield event

        except Exception as e:
            logger.error(f"Claude Code streaming execution failed: {e}")
            yield {
                "type": "error",
                "error": str(e),
            }

    def _build_prompt(self, task: CodingTask) -> str:
        """Build the prompt for Claude Code based on task type."""
        task_type = task.task_type
        description = task.description
        context = task.context or {}

        if task_type == "implement_feature":
            return f"Please implement the following feature:\n\n{description}"

        elif task_type == "fix_bug":
            prompt = f"Please fix the following bug:\n\n{description}"
            if context.get("error_message"):
                prompt += f"\n\nError message:\n{context['error_message']}"
            if context.get("stack_trace"):
                prompt += f"\n\nStack trace:\n{context['stack_trace']}"
            return prompt

        elif task_type == "refactor":
            prompt = f"Please refactor:\n\n{description}"
            if context.get("preserve_behavior"):
                prompt += "\n\nPreserve the existing behavior."
            return prompt

        elif task_type == "review":
            return description  # Already formatted

        elif task_type == "write_tests":
            prompt = description
            if context.get("framework"):
                prompt += f"\n\nUse the {context['framework']} framework."
            return prompt

        elif task_type == "run_tests":
            prompt = description
            if context.get("test_command"):
                prompt += f"\n\nRun: {context['test_command']}"
            return prompt

        elif task_type == "analyze":
            return description

        elif task_type == "git_commit":
            prompt = "Create a git commit"
            if context.get("message"):
                prompt += f" with message: {context['message']}"
            if context.get("all_changes"):
                prompt += "\n\nInclude all changes."
            return prompt

        elif task_type == "git_push":
            return f"Push to {context.get('remote', 'origin')}"

        elif task_type == "create_pr":
            prompt = f"Create a pull request: {context.get('title', description)}"
            if context.get("pr_description"):
                prompt += f"\n\n{context['pr_description']}"
            return prompt

        elif task_type == "create_session":
            prompt = "Create a new development session"
            if context.get("project_description"):
                prompt += f"\n\nProject: {context['project_description']}"
            return prompt

        elif task_type == "continue_session":
            return description

        else:
            # Generic execute
            return description
