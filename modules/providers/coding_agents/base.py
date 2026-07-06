"""
Base Coding Agent Backend

Abstract interface for AI coding agent backends. Each backend (Claude Code, Cursor,
Aider, etc.) implements this interface to provide unified coding capabilities.
"""

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, AsyncIterator, Dict, List, Optional

logger = logging.getLogger(__name__)


class CodingCapability(str, Enum):
    """Capabilities that coding agents may support."""

    # Core coding operations
    CODE_GENERATION = "code_generation"
    CODE_REVIEW = "code_review"
    BUG_FIXING = "bug_fixing"
    REFACTORING = "refactoring"
    TESTING = "testing"
    DOCUMENTATION = "documentation"

    # Git operations
    GIT_CLONE = "git_clone"
    GIT_COMMIT = "git_commit"
    GIT_PUSH = "git_push"
    GIT_PR = "git_pr"

    # DevOps
    DOCKER_BUILD = "docker_build"
    CI_CD = "ci_cd"

    # Analysis
    CODEBASE_ANALYSIS = "codebase_analysis"
    DEPENDENCY_ANALYSIS = "dependency_analysis"

    # Session management
    MULTI_TURN_SESSIONS = "multi_turn_sessions"
    SESSION_PERSISTENCE = "session_persistence"


@dataclass
class CodingAgentConfig:
    """Configuration for a coding agent backend."""

    backend_id: str
    display_name: str
    gateway_url: Optional[str] = None
    api_key: Optional[str] = None
    working_directory: Optional[str] = None
    max_turns: int = 25
    timeout_seconds: int = 600
    capabilities: List[CodingCapability] = field(default_factory=list)
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass
class CodingTask:
    """A coding task to execute."""

    task_type: str  # execute, implement_feature, fix_bug, review, test, etc.
    description: str
    working_directory: Optional[str] = None
    target_files: Optional[List[str]] = None
    context: Optional[Dict[str, Any]] = None
    session_id: Optional[str] = None
    max_turns: Optional[int] = None


@dataclass
class CodingTaskResult:
    """Result from a coding task execution."""

    success: bool
    task_id: str
    output: str
    artifacts: List[Dict[str, Any]] = field(default_factory=list)
    files_modified: List[str] = field(default_factory=list)
    files_created: List[str] = field(default_factory=list)
    error: Optional[str] = None
    session_id: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


class BaseCodingAgentBackend(ABC):
    """
    Abstract base class for coding agent backends.

    Each backend (Claude Code, Cursor, Aider, etc.) implements this interface
    to provide unified coding capabilities through LaborForge.
    """

    def __init__(self, config: CodingAgentConfig):
        """
        Initialize the backend.

        Args:
            config: Backend configuration
        """
        self.config = config

    @property
    @abstractmethod
    def backend_id(self) -> str:
        """Unique identifier for this backend."""
        pass

    @property
    @abstractmethod
    def display_name(self) -> str:
        """Human-readable name for this backend."""
        pass

    @property
    @abstractmethod
    def capabilities(self) -> List[CodingCapability]:
        """List of capabilities this backend supports."""
        pass

    @abstractmethod
    async def health_check(self) -> bool:
        """Check if the backend is healthy and available."""
        pass

    @abstractmethod
    async def execute(self, task: CodingTask) -> CodingTaskResult:
        """
        Execute a coding task.

        Args:
            task: The coding task to execute

        Returns:
            CodingTaskResult with execution results
        """
        pass

    async def execute_streaming(
        self, task: CodingTask
    ) -> AsyncIterator[Dict[str, Any]]:
        """
        Execute a coding task with streaming output.

        Override this for backends that support streaming.
        Default implementation falls back to non-streaming execute.

        Args:
            task: The coding task to execute

        Yields:
            Progress events during execution
        """
        result = await self.execute(task)
        yield {
            "type": "complete",
            "result": result,
        }

    # =========================================================================
    # Convenience Methods (built on execute)
    # =========================================================================

    async def implement_feature(
        self,
        description: str,
        target_files: Optional[List[str]] = None,
        working_directory: Optional[str] = None,
    ) -> CodingTaskResult:
        """Implement a new feature."""
        task = CodingTask(
            task_type="implement_feature",
            description=description,
            target_files=target_files,
            working_directory=working_directory or self.config.working_directory,
        )
        return await self.execute(task)

    async def fix_bug(
        self,
        description: str,
        error_message: Optional[str] = None,
        stack_trace: Optional[str] = None,
        working_directory: Optional[str] = None,
    ) -> CodingTaskResult:
        """Fix a bug."""
        context = {}
        if error_message:
            context["error_message"] = error_message
        if stack_trace:
            context["stack_trace"] = stack_trace

        task = CodingTask(
            task_type="fix_bug",
            description=description,
            context=context,
            working_directory=working_directory or self.config.working_directory,
        )
        return await self.execute(task)

    async def refactor(
        self,
        description: str,
        target_files: Optional[List[str]] = None,
        preserve_behavior: bool = True,
        working_directory: Optional[str] = None,
    ) -> CodingTaskResult:
        """Refactor code."""
        task = CodingTask(
            task_type="refactor",
            description=description,
            target_files=target_files,
            context={"preserve_behavior": preserve_behavior},
            working_directory=working_directory or self.config.working_directory,
        )
        return await self.execute(task)

    async def review_code(
        self,
        target: Optional[str] = None,
        focus: Optional[str] = None,
        working_directory: Optional[str] = None,
    ) -> CodingTaskResult:
        """Review code for issues and improvements."""
        description = "Review the codebase"
        if target:
            description = f"Review {target}"
        if focus:
            description += f", focusing on: {focus}"

        task = CodingTask(
            task_type="review",
            description=description,
            target_files=[target] if target else None,
            context={"focus": focus} if focus else None,
            working_directory=working_directory or self.config.working_directory,
        )
        return await self.execute(task)

    async def write_tests(
        self,
        target: str,
        test_type: str = "unit",
        framework: Optional[str] = None,
        working_directory: Optional[str] = None,
    ) -> CodingTaskResult:
        """Write tests for code."""
        task = CodingTask(
            task_type="write_tests",
            description=f"Write {test_type} tests for {target}",
            target_files=[target],
            context={
                "test_type": test_type,
                "framework": framework,
            },
            working_directory=working_directory or self.config.working_directory,
        )
        return await self.execute(task)

    async def run_tests(
        self,
        test_path: Optional[str] = None,
        test_command: Optional[str] = None,
        fix_failures: bool = False,
        working_directory: Optional[str] = None,
    ) -> CodingTaskResult:
        """Run tests and report results."""
        description = "Run tests"
        if test_path:
            description += f" in {test_path}"
        if fix_failures:
            description += " and fix any failures"

        task = CodingTask(
            task_type="run_tests",
            description=description,
            context={
                "test_path": test_path,
                "test_command": test_command,
                "fix_failures": fix_failures,
            },
            working_directory=working_directory or self.config.working_directory,
        )
        return await self.execute(task)

    async def analyze_codebase(
        self,
        focus: Optional[str] = None,
        working_directory: Optional[str] = None,
    ) -> CodingTaskResult:
        """Analyze codebase structure and provide insights."""
        description = "Analyze the codebase"
        if focus:
            description += f", focusing on: {focus}"

        task = CodingTask(
            task_type="analyze",
            description=description,
            context={"focus": focus} if focus else None,
            working_directory=working_directory or self.config.working_directory,
        )
        return await self.execute(task)

    # =========================================================================
    # Git Operations
    # =========================================================================

    async def git_commit(
        self,
        message: Optional[str] = None,
        files: Optional[List[str]] = None,
        all_changes: bool = False,
        working_directory: Optional[str] = None,
    ) -> CodingTaskResult:
        """Create a git commit."""
        description = "Create a commit"
        if message:
            description += f" with message: {message}"

        task = CodingTask(
            task_type="git_commit",
            description=description,
            target_files=files,
            context={
                "message": message,
                "all_changes": all_changes,
            },
            working_directory=working_directory or self.config.working_directory,
        )
        return await self.execute(task)

    async def git_push(
        self,
        remote: str = "origin",
        branch: Optional[str] = None,
        force: bool = False,
        working_directory: Optional[str] = None,
    ) -> CodingTaskResult:
        """Push commits to remote."""
        task = CodingTask(
            task_type="git_push",
            description=f"Push to {remote}",
            context={
                "remote": remote,
                "branch": branch,
                "force": force,
            },
            working_directory=working_directory or self.config.working_directory,
        )
        return await self.execute(task)

    async def create_pull_request(
        self,
        title: str,
        description: Optional[str] = None,
        base_branch: str = "main",
        working_directory: Optional[str] = None,
    ) -> CodingTaskResult:
        """Create a pull request."""
        task = CodingTask(
            task_type="create_pr",
            description=f"Create PR: {title}",
            context={
                "title": title,
                "pr_description": description,
                "base_branch": base_branch,
            },
            working_directory=working_directory or self.config.working_directory,
        )
        return await self.execute(task)

    # =========================================================================
    # Session Management
    # =========================================================================

    async def create_session(
        self,
        workspace: Optional[str] = None,
        project_description: Optional[str] = None,
    ) -> CodingTaskResult:
        """Create a persistent development session."""
        task = CodingTask(
            task_type="create_session",
            description="Create a new development session",
            context={
                "workspace": workspace,
                "project_description": project_description,
            },
            working_directory=workspace or self.config.working_directory,
        )
        return await self.execute(task)

    async def continue_session(
        self,
        session_id: str,
        message: str,
        max_turns: Optional[int] = None,
    ) -> CodingTaskResult:
        """Continue an existing development session."""
        task = CodingTask(
            task_type="continue_session",
            description=message,
            session_id=session_id,
            max_turns=max_turns,
        )
        return await self.execute(task)
