"""
Claude Code MCP Server

Exposes Claude Code development capabilities as MCP tools for LaborForge agents.
Enables agents to delegate complex development tasks to Claude Code.
"""

import logging
from typing import Any, Dict, List, Optional

from modules.mcp_servers._framework.base_server import BaseMCPServer
from modules.mcp_servers._framework.decorators import mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate
from modules.providers.external_agents.runtimes.claude_code.client import (
    ClaudeCodeClient,
    ClaudeCodeResult,
    get_claude_code_client,
)
from modules.providers.external_agents.runtimes.claude_code.config import (
    get_claude_code_config,
)

logger = logging.getLogger(__name__)


class ClaudeCodeServer(BaseMCPServer):
    """
    MCP Server exposing Claude Code development capabilities.

    This server allows LaborForge agents to delegate complex development tasks
    to Claude Code, including:
    - Code generation and refactoring
    - Bug fixing and debugging
    - Test writing and execution
    - Git operations
    - DevOps tasks
    - Code review
    - Documentation generation

    Claude Code runs in an isolated container with full development tooling.
    """

    SERVER_NAME = "claude-code"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Claude Code development agent integration"

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        """Initialize Claude Code MCP Server."""
        super().__init__(config)
        self._client: Optional[ClaudeCodeClient] = None
        self._cc_config = get_claude_code_config()

    def _get_client(self) -> ClaudeCodeClient:
        """Get or create Claude Code client."""
        if self._client is None:
            self._client = get_claude_code_client()
        return self._client

    # =========================================================================
    # Core Development Tools
    # =========================================================================

    @mcp_tool(
        name="claude_code_execute",
        title="Execute Development Task",
        description="""
        Execute a development task using Claude Code.

        Claude Code is a senior developer agent capable of:
        - Reading and understanding codebases
        - Writing and editing code
        - Running commands and tests
        - Using git for version control
        - Searching the web for documentation

        Use this for complex, multi-step development tasks.
        """,
        estimated_duration=DurationEstimate.MODERATE,
        progress=True,
        action_cost=10,
    )
    async def _claude_code_execute(
        self,
        task: str,
        working_directory: Optional[str] = None,
        max_turns: Optional[int] = None,
        allowed_tools: Optional[List[str]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Execute a development task.

        Args:
            task: Natural language description of the task
            working_directory: Working directory for execution
            max_turns: Maximum conversation turns (default: 25)
            allowed_tools: Restrict tools (default: all dev tools)

        Returns:
            Task execution result with output and metadata
        """
        client = self._get_client()

        result = await client.execute(
            task=task,
            working_directory=working_directory,
            max_turns=max_turns,
            allowed_tools=allowed_tools,
            metadata={
                "ecosystem_id": ecosystem_id,
                "agent_id": agent_id,
            },
        )

        return self._format_result(result)

    @mcp_tool(
        name="claude_code_implement_feature",
        title="Implement Feature",
        description="""
        Implement a new feature in the codebase.

        Claude Code will:
        1. Analyze the codebase structure
        2. Identify relevant files
        3. Write the implementation
        4. Add tests if appropriate
        5. Ensure code compiles/passes linting
        """,
        estimated_duration=DurationEstimate.SLOW,
        progress=True,
        action_cost=15,
    )
    async def _claude_code_implement_feature(
        self,
        description: str,
        files: Optional[List[str]] = None,
        test_requirements: Optional[str] = None,
        working_directory: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Implement a feature.

        Args:
            description: Detailed feature description
            files: Specific files to modify
            test_requirements: Testing requirements
            working_directory: Working directory

        Returns:
            Implementation result with files modified
        """
        client = self._get_client()

        task = f"Implement the following feature:\n\n{description}"
        if files:
            task += f"\n\nRelevant files: {', '.join(files)}"
        if test_requirements:
            task += f"\n\nTesting requirements: {test_requirements}"

        result = await client.execute(
            task=task,
            working_directory=working_directory,
            allowed_tools=["Read", "Write", "Edit", "Bash", "Glob", "Grep", "WebSearch"],
        )

        return self._format_result(result)

    @mcp_tool(
        name="claude_code_fix_bug",
        title="Fix Bug",
        description="""
        Diagnose and fix a bug in the codebase.

        Claude Code will:
        1. Analyze the error or bug description
        2. Search for relevant code
        3. Identify the root cause
        4. Implement a fix
        5. Verify the fix works
        """,
        estimated_duration=DurationEstimate.MODERATE,
        progress=True,
        action_cost=12,
    )
    async def _claude_code_fix_bug(
        self,
        description: str,
        error_message: Optional[str] = None,
        stack_trace: Optional[str] = None,
        reproduction_steps: Optional[str] = None,
        working_directory: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Fix a bug.

        Args:
            description: Bug description
            error_message: Error message if available
            stack_trace: Stack trace if available
            reproduction_steps: How to reproduce
            working_directory: Working directory

        Returns:
            Fix result with changes made
        """
        client = self._get_client()

        task = f"Fix the following bug:\n\n{description}"
        if error_message:
            task += f"\n\nError message:\n{error_message}"
        if stack_trace:
            task += f"\n\nStack trace:\n{stack_trace}"
        if reproduction_steps:
            task += f"\n\nReproduction steps:\n{reproduction_steps}"

        result = await client.fix_bug(description, error_message)

        return self._format_result(result)

    @mcp_tool(
        name="claude_code_refactor",
        title="Refactor Code",
        description="""
        Refactor code to improve quality.

        Claude Code can:
        - Extract functions/methods
        - Rename variables/functions
        - Simplify complex logic
        - Apply design patterns
        - Improve performance
        - Add type annotations
        """,
        estimated_duration=DurationEstimate.MODERATE,
        progress=True,
        action_cost=10,
    )
    async def _claude_code_refactor(
        self,
        description: str,
        files: Optional[List[str]] = None,
        preserve_behavior: bool = True,
        working_directory: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Refactor code.

        Args:
            description: What to refactor and how
            files: Specific files to refactor
            preserve_behavior: Whether to preserve existing behavior
            working_directory: Working directory

        Returns:
            Refactoring result
        """
        client = self._get_client()

        task = f"Refactor the following:\n\n{description}"
        if preserve_behavior:
            task += "\n\nIMPORTANT: Preserve existing behavior. This is a refactoring, not a feature change."

        result = await client.refactor(description, files)

        return self._format_result(result)

    @mcp_tool(
        name="claude_code_review",
        title="Code Review",
        description="""
        Review code for issues and improvements.

        Claude Code will analyze:
        - Code quality and readability
        - Potential bugs
        - Security vulnerabilities
        - Performance issues
        - Best practices violations
        - Test coverage gaps
        """,
        estimated_duration=DurationEstimate.MODERATE,
        read_only=True,
        action_cost=8,
    )
    async def _claude_code_review(
        self,
        file_path: Optional[str] = None,
        focus: Optional[str] = None,
        include_suggestions: bool = True,
        working_directory: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Review code.

        Args:
            file_path: Specific file to review (or review entire project)
            focus: Specific aspects to focus on
            include_suggestions: Include improvement suggestions
            working_directory: Working directory

        Returns:
            Review findings and suggestions
        """
        client = self._get_client()

        result = await client.review_code(file_path, focus)

        return self._format_result(result)

    @mcp_tool(
        name="claude_code_write_tests",
        title="Write Tests",
        description="""
        Write tests for code.

        Claude Code will:
        1. Analyze the code to test
        2. Identify test scenarios
        3. Write comprehensive tests
        4. Ensure tests pass
        """,
        estimated_duration=DurationEstimate.MODERATE,
        progress=True,
        action_cost=10,
    )
    async def _claude_code_write_tests(
        self,
        target: str,
        test_type: str = "unit",
        framework: Optional[str] = None,
        working_directory: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Write tests.

        Args:
            target: File or function to test
            test_type: Type of tests (unit, integration, e2e)
            framework: Test framework to use
            working_directory: Working directory

        Returns:
            Tests written and their status
        """
        client = self._get_client()

        task = f"Write {test_type} tests for: {target}"
        if framework:
            task += f"\n\nUse the {framework} testing framework."

        result = await client.execute(
            task=task,
            working_directory=working_directory,
            allowed_tools=["Read", "Write", "Edit", "Bash", "Glob", "Grep"],
        )

        return self._format_result(result)

    @mcp_tool(
        name="claude_code_run_tests",
        title="Run Tests",
        description="Run tests in the project and report results.",
        estimated_duration=DurationEstimate.MODERATE,
        progress=True,
        action_cost=5,
    )
    async def _claude_code_run_tests(
        self,
        test_path: Optional[str] = None,
        test_command: Optional[str] = None,
        fix_failures: bool = False,
        working_directory: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Run tests.

        Args:
            test_path: Specific test path
            test_command: Custom test command
            fix_failures: Whether to attempt fixing failures
            working_directory: Working directory

        Returns:
            Test results
        """
        client = self._get_client()

        result = await client.run_tests(test_path, test_command)

        if fix_failures and not result.success:
            # Attempt to fix failing tests
            fix_task = f"The tests failed with the following output:\n\n{result.result}\n\nPlease fix the failing tests."
            result = await client.execute(
                task=fix_task,
                working_directory=working_directory,
            )

        return self._format_result(result)

    # =========================================================================
    # Git Operations
    # =========================================================================

    @mcp_tool(
        name="claude_code_git_clone",
        title="Clone Repository",
        description="Clone a git repository into the workspace.",
        estimated_duration=DurationEstimate.MODERATE,
        action_cost=5,
    )
    async def _claude_code_git_clone(
        self,
        repo_url: str,
        target_dir: Optional[str] = None,
        branch: Optional[str] = None,
        working_directory: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Clone a repository.

        Args:
            repo_url: Repository URL
            target_dir: Target directory
            branch: Branch to checkout
            working_directory: Working directory

        Returns:
            Clone result
        """
        client = self._get_client()

        result = await client.git_clone(repo_url, target_dir, branch)

        return self._format_result(result)

    @mcp_tool(
        name="claude_code_git_commit",
        title="Create Commit",
        description="Stage changes and create a git commit with an appropriate message.",
        estimated_duration=DurationEstimate.FAST,
        action_cost=3,
    )
    async def _claude_code_git_commit(
        self,
        message: Optional[str] = None,
        files: Optional[List[str]] = None,
        all_changes: bool = False,
        working_directory: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Create a git commit.

        Args:
            message: Commit message (auto-generated if not provided)
            files: Specific files to stage
            all_changes: Stage all changes
            working_directory: Working directory

        Returns:
            Commit result
        """
        client = self._get_client()

        if message:
            task = f'Stage the changes and create a commit with message: "{message}"'
        else:
            task = "Review the changes, stage them, and create a commit with an appropriate message"

        if files:
            task += f"\n\nOnly include these files: {', '.join(files)}"
        elif all_changes:
            task += "\n\nInclude all changed files."

        result = await client.execute(
            task=task,
            working_directory=working_directory,
            allowed_tools=["Bash", "Read", "Glob"],
        )

        return self._format_result(result)

    @mcp_tool(
        name="claude_code_git_push",
        title="Push Changes",
        description="Push commits to remote repository.",
        estimated_duration=DurationEstimate.FAST,
        action_cost=3,
    )
    async def _claude_code_git_push(
        self,
        remote: str = "origin",
        branch: Optional[str] = None,
        force: bool = False,
        working_directory: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Push to remote.

        Args:
            remote: Remote name
            branch: Branch to push
            force: Force push (dangerous)
            working_directory: Working directory

        Returns:
            Push result
        """
        client = self._get_client()

        task = f"Push commits to {remote}"
        if branch:
            task += f" on branch {branch}"
        if force:
            task += " (force push)"

        result = await client.execute(
            task=task,
            working_directory=working_directory,
            allowed_tools=["Bash"],
        )

        return self._format_result(result)

    @mcp_tool(
        name="claude_code_create_pr",
        title="Create Pull Request",
        description="Create a pull request on GitHub/GitLab.",
        estimated_duration=DurationEstimate.FAST,
        action_cost=5,
    )
    async def _claude_code_create_pr(
        self,
        title: str,
        description: Optional[str] = None,
        base_branch: str = "main",
        working_directory: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Create a pull request.

        Args:
            title: PR title
            description: PR description (auto-generated if not provided)
            base_branch: Target branch
            working_directory: Working directory

        Returns:
            PR creation result with URL
        """
        client = self._get_client()

        task = f'Create a pull request with title: "{title}"'
        task += f"\n\nBase branch: {base_branch}"
        if description:
            task += f"\n\nDescription:\n{description}"
        else:
            task += "\n\nGenerate an appropriate description based on the changes."

        result = await client.execute(
            task=task,
            working_directory=working_directory,
            allowed_tools=["Bash", "Read", "Glob", "Grep"],
        )

        return self._format_result(result)

    # =========================================================================
    # Session Management
    # =========================================================================

    @mcp_tool(
        name="claude_code_create_session",
        title="Create Development Session",
        description="""
        Create a persistent session for multi-turn development conversations.

        Sessions maintain context across multiple interactions, allowing for
        iterative development workflows.
        """,
        estimated_duration=DurationEstimate.FAST,
        action_cost=2,
    )
    async def _claude_code_create_session(
        self,
        workspace: Optional[str] = None,
        project_description: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Create a development session.

        Args:
            workspace: Working directory for the session
            project_description: Description of the project

        Returns:
            Session details including ID
        """
        client = self._get_client()

        session = await client.create_session(
            workspace=workspace,
            metadata={
                "project_description": project_description,
                "ecosystem_id": ecosystem_id,
                "agent_id": agent_id,
            },
        )

        return {
            "success": True,
            "session_id": session.session_id,
            "workspace": session.workspace,
            "status": session.status,
            "message": "Development session created. Use this session_id for follow-up interactions.",
        }

    @mcp_tool(
        name="claude_code_continue_session",
        title="Continue Session",
        description="Continue an existing development session with a new message.",
        estimated_duration=DurationEstimate.MODERATE,
        progress=True,
        action_cost=8,
    )
    async def _claude_code_continue_session(
        self,
        session_id: str,
        message: str,
        max_turns: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Continue a session.

        Args:
            session_id: Session ID from create_session
            message: Message to send
            max_turns: Maximum turns for this interaction

        Returns:
            Response from Claude Code
        """
        client = self._get_client()

        result = await client.continue_session(session_id, message)

        response = self._format_result(result)
        response["session_id"] = session_id
        return response

    # =========================================================================
    # DevOps Tools
    # =========================================================================

    @mcp_tool(
        name="claude_code_docker_build",
        title="Docker Build",
        description="Build a Docker image from the project.",
        estimated_duration=DurationEstimate.SLOW,
        progress=True,
        action_cost=10,
    )
    async def _claude_code_docker_build(
        self,
        dockerfile: str = "Dockerfile",
        image_name: str = "app",
        tag: str = "latest",
        build_args: Optional[Dict[str, str]] = None,
        working_directory: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Build Docker image.

        Args:
            dockerfile: Path to Dockerfile
            image_name: Image name
            tag: Image tag
            build_args: Build arguments
            working_directory: Working directory

        Returns:
            Build result
        """
        client = self._get_client()

        task = f"Build a Docker image using {dockerfile}"
        task += f"\n\nImage name: {image_name}:{tag}"
        if build_args:
            args_str = " ".join([f"--build-arg {k}={v}" for k, v in build_args.items()])
            task += f"\n\nBuild args: {args_str}"

        result = await client.execute(
            task=task,
            working_directory=working_directory,
            allowed_tools=["Bash", "Read"],
        )

        return self._format_result(result)

    @mcp_tool(
        name="claude_code_analyze_codebase",
        title="Analyze Codebase",
        description="""
        Analyze the codebase structure and provide insights.

        Returns:
        - Project structure overview
        - Technology stack
        - Entry points
        - Key components
        - Dependencies
        """,
        estimated_duration=DurationEstimate.MODERATE,
        read_only=True,
        action_cost=5,
    )
    async def _claude_code_analyze_codebase(
        self,
        focus: Optional[str] = None,
        working_directory: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Analyze codebase.

        Args:
            focus: Specific aspect to focus on
            working_directory: Working directory

        Returns:
            Codebase analysis
        """
        client = self._get_client()

        task = "Analyze this codebase and provide a comprehensive overview including:"
        task += "\n- Project structure"
        task += "\n- Technology stack"
        task += "\n- Key components and their responsibilities"
        task += "\n- Entry points"
        task += "\n- Important patterns or conventions"

        if focus:
            task += f"\n\nFocus especially on: {focus}"

        result = await client.execute(
            task=task,
            working_directory=working_directory,
            allowed_tools=["Read", "Glob", "Grep"],
        )

        return self._format_result(result)

    # =========================================================================
    # Platform Self-Healing Tools
    # =========================================================================
    # These tools are specifically designed for system agents (Admin, Diagnostics)
    # to fix issues in the LaborForge platform itself after investigation.

    @mcp_tool(
        name="claude_code_fix_integrity_failure",
        title="Fix Integrity Failure",
        description="""
        Fix a platform integrity check failure.

        Called by system agents after investigating an integrity report.
        Provide the check key, failure message, and any related context.
        Claude Code will analyze the issue and implement a fix.

        Common integrity failures:
        - agent_model_valid: Invalid model IDs in agent configuration
        - provider_config_valid: Misconfigured provider settings
        - ecosystem_settings_valid: Invalid ecosystem configuration
        - mcp_server_healthy: MCP server connection issues
        """,
        estimated_duration=DurationEstimate.MODERATE,
        progress=True,
        action_cost=15,
    )
    async def _claude_code_fix_integrity_failure(
        self,
        check_key: str,
        failure_message: str,
        severity: str = "error",
        related_entities: Optional[List[str]] = None,
        additional_context: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Fix a platform integrity check failure.

        Args:
            check_key: The integrity check key (e.g., 'agent_model_valid')
            failure_message: The failure message from the integrity check
            severity: Severity level (error, warning)
            related_entities: Related entities (e.g., ['agent:researcher', 'ecosystem:admin'])
            additional_context: Any additional context from investigation

        Returns:
            Fix result with changes made
        """
        client = self._get_client()

        task = f"""Fix the following LaborForge platform integrity check failure:

## Check Key
{check_key}

## Failure Message
{failure_message}

## Severity
{severity}
"""

        if related_entities:
            task += f"\n## Related Entities\n{', '.join(related_entities)}\n"

        if additional_context:
            task += f"\n## Additional Context\n{additional_context}\n"

        task += """
## Instructions
1. Read the CLAUDE.md file for project context
2. Investigate the root cause of this integrity failure
3. Find the relevant configuration or code
4. Implement a fix
5. Run relevant tests to verify the fix
6. Do NOT commit - just make the changes
"""

        result = await client.execute(
            task=task,
            working_directory="/app",
            allowed_tools=["Read", "Write", "Edit", "Bash", "Glob", "Grep"],
        )

        return self._format_result(result)

    @mcp_tool(
        name="claude_code_fix_failing_tests",
        title="Fix Failing Tests",
        description="""
        Fix failing tests in the LaborForge platform.

        Called by system agents after test failures are detected.
        Provide the test output and optionally the specific test path.
        Claude Code will analyze failures and implement fixes.
        """,
        estimated_duration=DurationEstimate.MODERATE,
        progress=True,
        action_cost=12,
    )
    async def _claude_code_fix_failing_tests(
        self,
        test_output: str,
        test_path: Optional[str] = None,
        fix_tests_only: bool = False,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Fix failing tests.

        Args:
            test_output: The test output showing failures
            test_path: Specific test path if known
            fix_tests_only: If True, only fix tests, not implementation

        Returns:
            Fix result
        """
        client = self._get_client()

        task = f"""Fix the following failing tests in the LaborForge platform:

## Test Output
```
{test_output}
```
"""

        if test_path:
            task += f"\n## Test Path\n{test_path}\n"

        if fix_tests_only:
            task += "\n## Instructions\nOnly fix the tests themselves, not the implementation.\n"
        else:
            task += "\n## Instructions\nFix either the implementation or the tests as appropriate.\n"

        task += """
After fixing:
1. Run the tests again to verify
2. Make sure no other tests are broken
3. Do NOT commit - just make the changes
"""

        result = await client.execute(
            task=task,
            working_directory="/app",
            allowed_tools=["Read", "Write", "Edit", "Bash", "Glob", "Grep"],
        )

        return self._format_result(result)

    @mcp_tool(
        name="claude_code_fix_error",
        title="Fix Platform Error",
        description="""
        Fix a specific error in the LaborForge platform.

        Called by system agents after investigating error logs.
        Provide error details, stack trace, and any context from investigation.
        """,
        estimated_duration=DurationEstimate.MODERATE,
        progress=True,
        action_cost=12,
    )
    async def _claude_code_fix_error(
        self,
        error_description: str,
        error_message: Optional[str] = None,
        stack_trace: Optional[str] = None,
        file_path: Optional[str] = None,
        log_entries: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Fix a platform error.

        Args:
            error_description: Description of the error
            error_message: The error message
            stack_trace: Stack trace if available
            file_path: Known file path if identified
            log_entries: Relevant log entries

        Returns:
            Fix result
        """
        client = self._get_client()

        task = f"""Fix the following error in the LaborForge platform:

## Error Description
{error_description}
"""

        if error_message:
            task += f"\n## Error Message\n{error_message}\n"

        if stack_trace:
            task += f"\n## Stack Trace\n```\n{stack_trace}\n```\n"

        if file_path:
            task += f"\n## Suspected File\n{file_path}\n"

        if log_entries:
            task += f"\n## Related Log Entries\n```\n{log_entries}\n```\n"

        task += """
## Instructions
1. Analyze the error and identify the root cause
2. Implement a fix
3. Add error handling if appropriate
4. Run relevant tests
5. Do NOT commit - just make the changes
"""

        result = await client.execute(
            task=task,
            working_directory="/app",
            allowed_tools=["Read", "Write", "Edit", "Bash", "Glob", "Grep"],
        )

        return self._format_result(result)

    @mcp_tool(
        name="claude_code_fix_degradation",
        title="Fix Degraded Service",
        description="""
        Fix a degraded or disabled service/agent in LaborForge.

        Called by system agents when DegradationState indicates a problem.
        Provide the degradation details and any diagnostic information.
        """,
        estimated_duration=DurationEstimate.MODERATE,
        progress=True,
        action_cost=12,
    )
    async def _claude_code_fix_degradation(
        self,
        entity_type: str,
        entity_id: str,
        degradation_reason: str,
        degradation_events: Optional[str] = None,
        current_status: str = "degraded",
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Fix a degraded service.

        Args:
            entity_type: Type of entity (agent, ecosystem, mcp_server)
            entity_id: ID or slug of the entity
            degradation_reason: Reason for degradation
            degradation_events: Recent degradation events
            current_status: Current status (degraded, disabled)

        Returns:
            Fix result
        """
        client = self._get_client()

        task = f"""Fix the following degraded/disabled entity in LaborForge:

## Entity
Type: {entity_type}
ID: {entity_id}
Current Status: {current_status}

## Degradation Reason
{degradation_reason}
"""

        if degradation_events:
            task += f"\n## Recent Events\n{degradation_events}\n"

        task += """
## Instructions
1. Investigate why this entity was degraded/disabled
2. Check the DegradationState and DegradationEvent tables for context
3. Fix the underlying issue (configuration, code, etc.)
4. The entity will be automatically re-enabled by integrity checks after fix
5. Do NOT manually re-enable - fix the root cause
6. Do NOT commit - just make the changes
"""

        result = await client.execute(
            task=task,
            working_directory="/app",
            allowed_tools=["Read", "Write", "Edit", "Bash", "Glob", "Grep"],
        )

        return self._format_result(result)

    @mcp_tool(
        name="claude_code_investigate_and_fix",
        title="Investigate and Fix Issue",
        description="""
        General-purpose tool for investigating and fixing platform issues.

        Use when the specific tool (fix_integrity_failure, fix_error, etc.)
        doesn't fit. Provide as much context as possible.
        """,
        estimated_duration=DurationEstimate.SLOW,
        progress=True,
        action_cost=15,
    )
    async def _claude_code_investigate_and_fix(
        self,
        issue_description: str,
        investigation_findings: Optional[str] = None,
        suggested_approach: Optional[str] = None,
        verify_command: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Investigate and fix a general issue.

        Args:
            issue_description: Description of the issue
            investigation_findings: What was found during investigation
            suggested_approach: Suggested fix approach if known
            verify_command: Command to verify the fix worked

        Returns:
            Fix result
        """
        client = self._get_client()

        task = f"""Investigate and fix the following issue in the LaborForge platform:

## Issue Description
{issue_description}
"""

        if investigation_findings:
            task += f"\n## Investigation Findings\n{investigation_findings}\n"

        if suggested_approach:
            task += f"\n## Suggested Approach\n{suggested_approach}\n"

        task += "\n## Instructions\n"
        task += "1. Read CLAUDE.md for project context\n"
        task += "2. Investigate the issue thoroughly\n"
        task += "3. Implement a fix\n"
        task += "4. Run tests to verify\n"

        if verify_command:
            task += f"5. Run verification: {verify_command}\n"

        task += "6. Do NOT commit - just make the changes\n"

        result = await client.execute(
            task=task,
            working_directory="/app",
            allowed_tools=["Read", "Write", "Edit", "Bash", "Glob", "Grep", "WebSearch"],
        )

        return self._format_result(result)

    # =========================================================================
    # Platform API Tools (Using External Agent Access Token)
    # =========================================================================
    # These tools allow Claude Code to interact with the LaborForge platform
    # through its registered external agent access token.

    @mcp_tool(
        name="claude_code_platform_status",
        title="Get Platform Status",
        description="""
        Get current platform health and status using Claude Code's registered
        access token. Returns service health, active issues, and diagnostics.
        """,
        estimated_duration=DurationEstimate.FAST,
        read_only=True,
        action_cost=2,
    )
    async def _claude_code_platform_status(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get platform status and diagnostics.

        Returns:
            Platform health and diagnostic information
        """
        from modules.providers.external_agents.runtimes.claude_code.platform_client import (
            get_platform_client,
        )

        client = get_platform_client()

        try:
            # Get health check
            health = await client.health_check()

            # Get diagnostics if healthy
            diagnostics = {}
            if health.status in ("ok", "healthy"):
                diagnostics = await client.get_diagnostics()

            return {
                "success": True,
                "health": {
                    "status": health.status,
                    "services": health.services,
                },
                "diagnostics": diagnostics,
            }
        except Exception as e:
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool(
        name="claude_code_run_platform_tool",
        title="Execute Platform Tool",
        description="""
        Execute any available platform MCP tool using Claude Code's access token.

        Use claude_code_list_platform_tools to see available tools first.
        """,
        estimated_duration=DurationEstimate.MODERATE,
        action_cost=5,
    )
    async def _claude_code_run_platform_tool(
        self,
        tool_name: str,
        params: Optional[Dict[str, Any]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Execute a platform tool.

        Args:
            tool_name: Name of the tool to execute
            params: Tool parameters

        Returns:
            Tool execution result
        """
        from modules.providers.external_agents.runtimes.claude_code.platform_client import (
            get_platform_client,
        )

        client = get_platform_client()

        try:
            result = await client.execute_tool(tool_name, params or {})
            return {
                "success": result.success,
                "tool": result.tool,
                "result": result.result,
                "error": result.error,
                "execution_time_ms": result.execution_time_ms,
            }
        except Exception as e:
            return {
                "success": False,
                "tool": tool_name,
                "error": str(e),
            }

    @mcp_tool(
        name="claude_code_list_platform_tools",
        title="List Platform Tools",
        description="List all platform tools available to Claude Code.",
        estimated_duration=DurationEstimate.FAST,
        read_only=True,
        action_cost=1,
    )
    async def _claude_code_list_platform_tools(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List available platform tools.

        Returns:
            List of tool definitions
        """
        from modules.providers.external_agents.runtimes.claude_code.platform_client import (
            get_platform_client,
        )

        client = get_platform_client()

        try:
            tools = await client.list_available_tools()
            return {
                "success": True,
                "tool_count": len(tools),
                "tools": tools,
            }
        except Exception as e:
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool(
        name="claude_code_get_logs",
        title="Get Platform Logs",
        description="""
        Fetch platform logs for analysis. Useful for investigating errors
        and understanding system behavior.
        """,
        estimated_duration=DurationEstimate.FAST,
        read_only=True,
        action_cost=2,
    )
    async def _claude_code_get_logs(
        self,
        category: Optional[str] = None,
        level: str = "error",
        hours: int = 24,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get platform logs.

        Args:
            category: Log category filter (e.g., 'agent', 'conversation', 'mcp')
            level: Minimum log level ('debug', 'info', 'warning', 'error')
            hours: Hours of logs to fetch (default: 24)

        Returns:
            Log entries
        """
        from modules.providers.external_agents.runtimes.claude_code.platform_client import (
            get_platform_client,
        )

        client = get_platform_client()

        try:
            logs = await client.get_logs(
                category=category,
                level=level,
                hours=hours,
            )
            return {
                "success": True,
                "logs": logs,
            }
        except Exception as e:
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool(
        name="claude_code_run_integrity_check",
        title="Run Integrity Check",
        description="""
        Run a platform integrity check to identify issues with configuration,
        agents, ecosystems, or infrastructure.
        """,
        estimated_duration=DurationEstimate.MODERATE,
        read_only=True,
        action_cost=3,
    )
    async def _claude_code_run_integrity_check(
        self,
        mode: str = "light",
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Run an integrity check.

        Args:
            mode: Check mode ('light' for quick checks, 'deep' for comprehensive)

        Returns:
            Integrity check results
        """
        from modules.providers.external_agents.runtimes.claude_code.platform_client import (
            get_platform_client,
        )

        client = get_platform_client()

        try:
            result = await client.run_integrity_check(mode=mode)
            return {
                "success": True,
                "result": result,
            }
        except Exception as e:
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool(
        name="claude_code_run_platform_tests",
        title="Run Platform Tests",
        description="""
        Run platform tests to verify functionality. Can run all tests or
        specific test paths/markers.
        """,
        estimated_duration=DurationEstimate.SLOW,
        progress=True,
        action_cost=5,
    )
    async def _claude_code_run_platform_tests(
        self,
        test_path: Optional[str] = None,
        markers: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Run platform tests.

        Args:
            test_path: Specific test path (e.g., 'tests/unit/')
            markers: Pytest markers (e.g., 'unit', 'integration')

        Returns:
            Test results
        """
        from modules.providers.external_agents.runtimes.claude_code.platform_client import (
            get_platform_client,
        )

        client = get_platform_client()

        try:
            result = await client.run_tests(
                test_path=test_path,
                markers=markers,
            )
            return {
                "success": True,
                "result": result,
            }
        except Exception as e:
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool(
        name="claude_code_get_registration_status",
        title="Get Registration Status",
        description="Check Claude Code's external agent registration status.",
        estimated_duration=DurationEstimate.FAST,
        read_only=True,
        action_cost=1,
    )
    async def _claude_code_get_registration_status(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get Claude Code's registration status.

        Returns:
            Registration status and access details
        """
        from modules.database import SessionLocal
        from modules.services.local_coding_agent_registration_service import (
            get_local_coding_agent_status,
        )

        db = SessionLocal()
        try:
            status = get_local_coding_agent_status(db)
            return {
                "success": True,
                "status": status,
            }
        finally:
            db.close()

    @mcp_tool(
        name="claude_code_bootstrap_registration",
        title="Bootstrap Registration",
        description="""
        Bootstrap Claude Code's external agent registration.
        Creates the agent in admin ecosystem and generates access token.
        """,
        estimated_duration=DurationEstimate.FAST,
        action_cost=3,
    )
    async def _claude_code_bootstrap_registration(
        self,
        force: bool = False,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Bootstrap Claude Code registration.

        Args:
            force: Force regenerate token even if exists

        Returns:
            Bootstrap result
        """
        from modules.database import SessionLocal
        from modules.services.local_coding_agent_registration_service import (
            bootstrap_local_coding_agent,
        )

        db = SessionLocal()
        try:
            result = bootstrap_local_coding_agent(db, force=force)
            return result
        finally:
            db.close()

    # =========================================================================
    # Health Check
    # =========================================================================

    async def _health_check(self) -> Dict[str, Any]:
        """Custom health check for Claude Code server."""
        client = self._get_client()

        try:
            is_healthy = await client.health_check()
            version = await client.get_version() if is_healthy else "unknown"

            return {
                "healthy": is_healthy,
                "version": version,
                "gateway_url": self._cc_config.gateway_url,
                "max_turns": self._cc_config.max_turns,
                "timeout_seconds": self._cc_config.timeout_seconds,
            }
        except Exception as e:
            return {
                "healthy": False,
                "error": str(e),
            }

    # =========================================================================
    # Helpers
    # =========================================================================

    def _format_result(self, result: ClaudeCodeResult) -> Dict[str, Any]:
        """Format ClaudeCodeResult for MCP response."""
        response = {
            "success": result.success,
            "result": result.result,
        }

        if result.error:
            response["error"] = result.error

        if result.session_id:
            response["session_id"] = result.session_id

        if result.claude_session_id:
            response["claude_session_id"] = result.claude_session_id

        if result.num_turns:
            response["num_turns"] = result.num_turns

        if result.total_cost_usd is not None:
            response["cost_usd"] = result.total_cost_usd

        if result.files_modified:
            response["files_modified"] = result.files_modified

        if result.duration_ms:
            response["duration_ms"] = result.duration_ms

        return response
