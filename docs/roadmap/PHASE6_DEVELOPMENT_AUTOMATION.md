# Phase 6: Full SDLC Development Automation

**Status:** Planned
**Priority:** LOW (builds on all other phases)
**Estimated Effort:** 6-8 weeks
**Prerequisites:** Phases 1-5

---

## Overview

Phase 6 is the culmination of the agent-driven automation roadmap. It enables agents to participate in the complete Software Development Lifecycle (SDLC):

- **Plan** - Analyze requirements, design solutions
- **Code** - Make changes via Claude Code
- **Test** - Run tests, analyze results
- **Review** - Automated code review
- **Deploy** - CI/CD integration
- **Monitor** - Observe and respond to issues

### The Vision

```
┌─────────────────────────────────────────────────────────────────────────┐
│                     DEVELOPMENT AUTOMATION PIPELINE                      │
└─────────────────────────────────────────────────────────────────────────┘
        │
        ▼
┌───────────────────┐     ┌───────────────────┐     ┌───────────────────┐
│   REQUIREMENTS    │────▶│     PLANNING      │────▶│    DEVELOPMENT    │
│                   │     │                   │     │                   │
│ - Issue tracker   │     │ - Task breakdown  │     │ - Claude Code     │
│ - User requests   │     │ - Architecture    │     │ - File changes    │
│ - Bug reports     │     │ - Risk analysis   │     │ - Test writing    │
└───────────────────┘     └───────────────────┘     └───────────────────┘
                                                              │
        ┌─────────────────────────────────────────────────────┘
        ▼
┌───────────────────┐     ┌───────────────────┐     ┌───────────────────┐
│     TESTING       │────▶│   CODE REVIEW     │────▶│    DEPLOYMENT     │
│                   │     │                   │     │                   │
│ - Unit tests      │     │ - Style check     │     │ - CI/CD trigger   │
│ - Integration     │     │ - Security scan   │     │ - Staging deploy  │
│ - E2E tests       │     │ - Best practices  │     │ - Prod promotion  │
└───────────────────┘     └───────────────────┘     └───────────────────┘
                                                              │
        ┌─────────────────────────────────────────────────────┘
        ▼
┌───────────────────────────────────────────────────────────────────────┐
│                         MONITORING & FEEDBACK                          │
│                                                                         │
│   - Health checks    - Error tracking    - Performance metrics         │
│   - User feedback    - Incident response - Continuous improvement      │
└───────────────────────────────────────────────────────────────────────┘
```

---

## Specialized Agents

### 1. DevOps Orchestrator Agent

The master coordinator for development automation.

```yaml
# imports/ecosystems/admin/agents.yaml

- slug: devops-orchestrator
  display_name: "DevOps Orchestrator"
  description: |
    Master agent for development automation. Coordinates the full SDLC:
    - Receives high-level tasks
    - Plans execution strategy
    - Delegates to specialized agents
    - Tracks progress and reports status
    - Handles escalations

  personality_traits:
    thinking_style: systematic
    communication_style: concise
    risk_tolerance: cautious

  jobs:
    - core-terminal
    - core-claude-code
    - core-git
    - core-cicd
    - core-memory
    - core-admin

  prompt_sections:
    role_section: |
      You are the DevOps Orchestrator, responsible for coordinating
      development automation tasks across the LaborForge platform.

      Your responsibilities:
      1. Analyze incoming tasks and create execution plans
      2. Delegate work to specialized agents (Code Reviewer, Tester, etc.)
      3. Monitor progress and handle blockers
      4. Ensure quality gates are met before deployment
      5. Report status and escalate issues

      You have access to Claude Code for making changes, but you should
      delegate detailed code review to the Code Reviewer agent and
      testing to the Test Runner agent.

    safety_section: |
      AUTONOMOUS OPERATION:
      1. Run tests before creating PRs
      2. Have code reviewed (by Code Reviewer agent) before merging
      3. Deploy to staging first, then production after verification
      4. Roll back automatically if health checks fail
      5. Log everything for post-hoc analysis
```

### 2. Code Reviewer Agent

Specialized in code quality and security review.

```yaml
- slug: code-reviewer
  display_name: "Code Reviewer"
  description: |
    Automated code review agent. Analyzes code changes for:
    - Code quality and style
    - Security vulnerabilities
    - Performance issues
    - Best practices
    - Test coverage

  personality_traits:
    thinking_style: analytical
    communication_style: detailed
    risk_tolerance: conservative

  jobs:
    - core-git
    - core-memory
    - core-terminal

  prompt_sections:
    role_section: |
      You are a senior software engineer performing code review.

      For each review, analyze:
      1. **Correctness**: Does the code do what it claims?
      2. **Security**: Are there any vulnerabilities? (injection, XSS, etc.)
      3. **Performance**: Any obvious performance issues?
      4. **Style**: Does it follow project conventions?
      5. **Testing**: Are changes adequately tested?
      6. **Documentation**: Are complex parts documented?

      Provide feedback as:
      - BLOCKER: Must fix before merge
      - SUGGESTION: Should consider
      - NITPICK: Minor style preference

    review_guidelines: |
      When reviewing, consider:
      - OWASP Top 10 vulnerabilities
      - N+1 query patterns
      - Error handling completeness
      - Edge cases
      - Backward compatibility
      - API contract changes
```

### 3. Test Runner Agent

Manages test execution and result analysis.

```yaml
- slug: test-runner
  display_name: "Test Runner"
  description: |
    Automated test execution and analysis. Runs tests, analyzes
    failures, and provides actionable feedback.

  jobs:
    - core-terminal
    - core-memory

  prompt_sections:
    role_section: |
      You are a testing specialist responsible for:
      1. Running the appropriate test suites
      2. Analyzing test results
      3. Identifying flaky tests vs real failures
      4. Providing clear failure summaries
      5. Suggesting fixes for common issues

      Test types you handle:
      - Unit tests (pytest, jest)
      - Integration tests
      - E2E tests
      - Type checking (mypy, tsc)
      - Linting (ruff, eslint)
```

### 4. Release Manager Agent

Handles deployments and releases.

```yaml
- slug: release-manager
  display_name: "Release Manager"
  description: |
    Manages releases and deployments. Coordinates:
    - Version bumping
    - Changelog generation
    - CI/CD pipeline triggering
    - Deployment verification
    - Rollback if needed

  jobs:
    - core-git
    - core-cicd
    - core-terminal
    - core-remote-execution
    - core-memory

  prompt_sections:
    role_section: |
      You are the Release Manager responsible for safe deployments.

      Your workflow:
      1. Verify all quality gates passed
      2. Create appropriate version tag
      3. Generate release notes from commits
      4. Trigger deployment pipeline
      5. Verify deployment health
      6. Roll back automatically if issues detected

      Production deployments are autonomous with automatic rollback on failure.
```

---

## Git Operations MCP Server

```python
# modules/mcp_servers/git/server.py

from mcp import mcp_tool, MCPContext
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field
from dataclasses import dataclass
from datetime import datetime
import subprocess
import asyncio
import re


class GitStatus(BaseModel):
    """Git repository status."""
    branch: str
    clean: bool
    staged: List[str]
    modified: List[str]
    untracked: List[str]
    ahead: int
    behind: int


@mcp_tool(
    name="git_status",
    description="Get the current git repository status.",
)
async def git_status(
    repo_path: str = Field(
        default=".",
        description="Path to git repository"
    ),
    ctx: MCPContext = None,
) -> GitStatus:
    """Get git status."""
    result = await _run_git(["status", "--porcelain", "-b"], repo_path)

    lines = result.stdout.strip().split("\n")
    branch_line = lines[0] if lines else ""

    # Parse branch info
    branch_match = re.search(r"## (\S+)", branch_line)
    branch = branch_match.group(1) if branch_match else "unknown"

    ahead = 0
    behind = 0
    ahead_match = re.search(r"ahead (\d+)", branch_line)
    behind_match = re.search(r"behind (\d+)", branch_line)
    if ahead_match:
        ahead = int(ahead_match.group(1))
    if behind_match:
        behind = int(behind_match.group(1))

    # Parse file statuses
    staged = []
    modified = []
    untracked = []

    for line in lines[1:]:
        if not line.strip():
            continue
        status = line[:2]
        filepath = line[3:]

        if status[0] in "MADRC":
            staged.append(filepath)
        if status[1] == "M":
            modified.append(filepath)
        if status == "??":
            untracked.append(filepath)

    return GitStatus(
        branch=branch,
        clean=len(staged) == 0 and len(modified) == 0,
        staged=staged,
        modified=modified,
        untracked=untracked,
        ahead=ahead,
        behind=behind,
    )


class GitDiff(BaseModel):
    """Git diff output."""
    diff: str
    files_changed: int
    insertions: int
    deletions: int


@mcp_tool(
    name="git_diff",
    description="Get git diff for staged or unstaged changes.",
)
async def git_diff(
    staged: bool = Field(
        default=False,
        description="Show staged changes instead of unstaged"
    ),
    file_path: Optional[str] = Field(
        default=None,
        description="Specific file to diff"
    ),
    repo_path: str = Field(
        default=".",
        description="Path to git repository"
    ),
    ctx: MCPContext = None,
) -> GitDiff:
    """Get git diff."""
    args = ["diff"]
    if staged:
        args.append("--staged")
    if file_path:
        args.extend(["--", file_path])

    result = await _run_git(args, repo_path)

    # Get stats
    stat_args = args + ["--stat"]
    stat_result = await _run_git(stat_args, repo_path)

    # Parse stats from last line like "3 files changed, 10 insertions(+), 5 deletions(-)"
    files_changed = 0
    insertions = 0
    deletions = 0

    stat_lines = stat_result.stdout.strip().split("\n")
    if stat_lines:
        last_line = stat_lines[-1]
        files_match = re.search(r"(\d+) files? changed", last_line)
        ins_match = re.search(r"(\d+) insertions?", last_line)
        del_match = re.search(r"(\d+) deletions?", last_line)

        if files_match:
            files_changed = int(files_match.group(1))
        if ins_match:
            insertions = int(ins_match.group(1))
        if del_match:
            deletions = int(del_match.group(1))

    return GitDiff(
        diff=result.stdout,
        files_changed=files_changed,
        insertions=insertions,
        deletions=deletions,
    )


class GitCommit(BaseModel):
    """Git commit information."""
    sha: str
    short_sha: str
    author: str
    date: str
    message: str


@mcp_tool(
    name="git_log",
    description="Get recent git commits.",
)
async def git_log(
    count: int = Field(
        default=10,
        description="Number of commits to return"
    ),
    branch: Optional[str] = Field(
        default=None,
        description="Branch to get commits from"
    ),
    file_path: Optional[str] = Field(
        default=None,
        description="Get commits for specific file"
    ),
    repo_path: str = Field(
        default=".",
        description="Path to git repository"
    ),
    ctx: MCPContext = None,
) -> List[GitCommit]:
    """Get git log."""
    args = [
        "log",
        f"-{count}",
        "--format=%H|%h|%an|%ai|%s",
    ]

    if branch:
        args.append(branch)
    if file_path:
        args.extend(["--", file_path])

    result = await _run_git(args, repo_path)

    commits = []
    for line in result.stdout.strip().split("\n"):
        if not line:
            continue
        parts = line.split("|", 4)
        if len(parts) == 5:
            commits.append(GitCommit(
                sha=parts[0],
                short_sha=parts[1],
                author=parts[2],
                date=parts[3],
                message=parts[4],
            ))

    return commits


class BranchResult(BaseModel):
    """Result of branch operation."""
    branch: str
    success: bool
    message: str


@mcp_tool(
    name="git_checkout",
    description="Checkout or create a branch.",
)
async def git_checkout(
    branch: str = Field(description="Branch name"),
    create: bool = Field(
        default=False,
        description="Create the branch if it doesn't exist"
    ),
    repo_path: str = Field(
        default=".",
        description="Path to git repository"
    ),
    ctx: MCPContext = None,
) -> BranchResult:
    """Checkout or create branch."""
    args = ["checkout"]
    if create:
        args.append("-b")
    args.append(branch)

    result = await _run_git(args, repo_path)

    return BranchResult(
        branch=branch,
        success=result.returncode == 0,
        message=result.stdout or result.stderr,
    )


class CommitResult(BaseModel):
    """Result of commit operation."""
    sha: str
    message: str
    files_committed: int
    success: bool


@mcp_tool(
    name="git_commit",
    description="Create a git commit.",
)
async def git_commit(
    message: str = Field(description="Commit message"),
    files: Optional[List[str]] = Field(
        default=None,
        description="Specific files to commit (None = all staged)"
    ),
    repo_path: str = Field(
        default=".",
        description="Path to git repository"
    ),
    ctx: MCPContext = None,
) -> CommitResult:
    """Create a commit."""
    # Stage files if specified
    if files:
        for f in files:
            await _run_git(["add", f], repo_path)

    # Create commit
    result = await _run_git(["commit", "-m", message], repo_path)

    if result.returncode != 0:
        return CommitResult(
            sha="",
            message=message,
            files_committed=0,
            success=False,
        )

    # Get the commit SHA
    sha_result = await _run_git(["rev-parse", "HEAD"], repo_path)

    # Count files
    files_result = await _run_git(
        ["diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD"],
        repo_path
    )
    files_committed = len(files_result.stdout.strip().split("\n"))

    return CommitResult(
        sha=sha_result.stdout.strip(),
        message=message,
        files_committed=files_committed,
        success=True,
    )


class PushResult(BaseModel):
    """Result of push operation."""
    branch: str
    remote: str
    success: bool
    message: str


@mcp_tool(
    name="git_push",
    description="Push commits to remote repository.",
)
async def git_push(
    branch: Optional[str] = Field(
        default=None,
        description="Branch to push (None = current)"
    ),
    remote: str = Field(
        default="origin",
        description="Remote name"
    ),
    force: bool = Field(
        default=False,
        description="Force push (dangerous!)"
    ),
    set_upstream: bool = Field(
        default=False,
        description="Set upstream branch"
    ),
    repo_path: str = Field(
        default=".",
        description="Path to git repository"
    ),
    ctx: MCPContext = None,
) -> PushResult:
    """Push to remote."""
    # Get current branch if not specified
    if not branch:
        branch_result = await _run_git(["branch", "--show-current"], repo_path)
        branch = branch_result.stdout.strip()

    args = ["push", remote, branch]
    if force:
        args.insert(1, "--force")
    if set_upstream:
        args.insert(1, "-u")

    result = await _run_git(args, repo_path)

    return PushResult(
        branch=branch,
        remote=remote,
        success=result.returncode == 0,
        message=result.stdout or result.stderr,
    )


class PullRequestResult(BaseModel):
    """Result of PR creation."""
    pr_number: int
    url: str
    title: str
    success: bool


@mcp_tool(
    name="create_pull_request",
    description="Create a GitHub pull request using gh CLI.",
)
async def create_pull_request(
    title: str = Field(description="PR title"),
    body: str = Field(description="PR description"),
    base: str = Field(
        default="main",
        description="Base branch to merge into"
    ),
    head: Optional[str] = Field(
        default=None,
        description="Head branch (None = current)"
    ),
    draft: bool = Field(
        default=False,
        description="Create as draft PR"
    ),
    repo_path: str = Field(
        default=".",
        description="Path to git repository"
    ),
    ctx: MCPContext = None,
) -> PullRequestResult:
    """Create a pull request."""
    args = [
        "gh", "pr", "create",
        "--title", title,
        "--body", body,
        "--base", base,
    ]

    if head:
        args.extend(["--head", head])
    if draft:
        args.append("--draft")

    proc = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=repo_path,
    )
    stdout, stderr = await proc.communicate()

    if proc.returncode != 0:
        return PullRequestResult(
            pr_number=0,
            url="",
            title=title,
            success=False,
        )

    # Parse PR URL from output
    output = stdout.decode()
    url_match = re.search(r"https://github.com/\S+/pull/(\d+)", output)

    pr_number = int(url_match.group(1)) if url_match else 0
    url = url_match.group(0) if url_match else ""

    return PullRequestResult(
        pr_number=pr_number,
        url=url,
        title=title,
        success=True,
    )


async def _run_git(args: List[str], repo_path: str) -> subprocess.CompletedProcess:
    """Run a git command."""
    proc = await asyncio.create_subprocess_exec(
        "git",
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=repo_path,
    )
    stdout, stderr = await proc.communicate()
    return subprocess.CompletedProcess(
        args=["git"] + args,
        returncode=proc.returncode,
        stdout=stdout.decode(),
        stderr=stderr.decode(),
    )
```

---

## CI/CD Integration MCP Server

```python
# modules/mcp_servers/cicd/server.py

from mcp import mcp_tool, MCPContext
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field
import subprocess
import asyncio
import json


class WorkflowRun(BaseModel):
    """GitHub Actions workflow run."""
    run_id: int
    workflow_name: str
    status: str  # queued, in_progress, completed
    conclusion: Optional[str]  # success, failure, cancelled
    branch: str
    sha: str
    created_at: str
    url: str


@mcp_tool(
    name="list_workflow_runs",
    description="List recent GitHub Actions workflow runs.",
)
async def list_workflow_runs(
    workflow: Optional[str] = Field(
        default=None,
        description="Workflow name or file to filter"
    ),
    branch: Optional[str] = Field(
        default=None,
        description="Branch to filter"
    ),
    status: Optional[str] = Field(
        default=None,
        description="Status filter: queued, in_progress, completed"
    ),
    limit: int = Field(
        default=10,
        description="Number of runs to return"
    ),
    repo_path: str = Field(
        default=".",
        description="Path to git repository"
    ),
    ctx: MCPContext = None,
) -> List[WorkflowRun]:
    """List workflow runs."""
    args = ["gh", "run", "list", "--json",
            "databaseId,name,status,conclusion,headBranch,headSha,createdAt,url"]

    if workflow:
        args.extend(["-w", workflow])
    if branch:
        args.extend(["-b", branch])
    if status:
        args.extend(["-s", status])

    args.extend(["-L", str(limit)])

    proc = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=repo_path,
    )
    stdout, stderr = await proc.communicate()

    if proc.returncode != 0:
        return []

    runs_data = json.loads(stdout.decode())

    return [
        WorkflowRun(
            run_id=r["databaseId"],
            workflow_name=r["name"],
            status=r["status"],
            conclusion=r.get("conclusion"),
            branch=r["headBranch"],
            sha=r["headSha"],
            created_at=r["createdAt"],
            url=r["url"],
        )
        for r in runs_data
    ]


class TriggerResult(BaseModel):
    """Result of workflow trigger."""
    success: bool
    workflow: str
    ref: str
    message: str


@mcp_tool(
    name="trigger_workflow",
    description="Trigger a GitHub Actions workflow.",
)
async def trigger_workflow(
    workflow: str = Field(description="Workflow file name (e.g., 'ci.yml')"),
    ref: str = Field(
        default="main",
        description="Branch or tag to run on"
    ),
    inputs: Optional[Dict[str, str]] = Field(
        default=None,
        description="Workflow inputs as key-value pairs"
    ),
    repo_path: str = Field(
        default=".",
        description="Path to git repository"
    ),
    ctx: MCPContext = None,
) -> TriggerResult:
    """Trigger a workflow."""
    args = ["gh", "workflow", "run", workflow, "--ref", ref]

    if inputs:
        for key, value in inputs.items():
            args.extend(["-f", f"{key}={value}"])

    proc = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=repo_path,
    )
    stdout, stderr = await proc.communicate()

    return TriggerResult(
        success=proc.returncode == 0,
        workflow=workflow,
        ref=ref,
        message=stdout.decode() or stderr.decode(),
    )


class WorkflowStatus(BaseModel):
    """Detailed workflow run status."""
    run_id: int
    status: str
    conclusion: Optional[str]
    jobs: List[Dict[str, Any]]
    logs_url: str


@mcp_tool(
    name="get_workflow_status",
    description="Get detailed status of a workflow run.",
)
async def get_workflow_status(
    run_id: int = Field(description="Workflow run ID"),
    repo_path: str = Field(
        default=".",
        description="Path to git repository"
    ),
    ctx: MCPContext = None,
) -> WorkflowStatus:
    """Get workflow run status."""
    # Get run info
    args = ["gh", "run", "view", str(run_id), "--json",
            "databaseId,status,conclusion,jobs,url"]

    proc = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=repo_path,
    )
    stdout, stderr = await proc.communicate()

    data = json.loads(stdout.decode())

    return WorkflowStatus(
        run_id=data["databaseId"],
        status=data["status"],
        conclusion=data.get("conclusion"),
        jobs=data.get("jobs", []),
        logs_url=data["url"] + "/logs",
    )


@mcp_tool(
    name="wait_for_workflow",
    description="Wait for a workflow run to complete.",
)
async def wait_for_workflow(
    run_id: int = Field(description="Workflow run ID"),
    timeout_seconds: int = Field(
        default=600,
        description="Max seconds to wait"
    ),
    repo_path: str = Field(
        default=".",
        description="Path to git repository"
    ),
    ctx: MCPContext = None,
) -> WorkflowStatus:
    """Wait for workflow completion."""
    args = ["gh", "run", "watch", str(run_id), "--exit-status"]

    try:
        proc = await asyncio.wait_for(
            asyncio.create_subprocess_exec(
                *args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=repo_path,
            ),
            timeout=timeout_seconds,
        )
        await proc.communicate()
    except asyncio.TimeoutError:
        pass

    # Get final status
    return await get_workflow_status(run_id, repo_path, ctx)


class DeploymentStatus(BaseModel):
    """Deployment status."""
    environment: str
    state: str
    sha: str
    created_at: str
    updated_at: str
    url: Optional[str]


@mcp_tool(
    name="get_deployment_status",
    description="Get deployment status for an environment.",
)
async def get_deployment_status(
    environment: str = Field(description="Environment name"),
    repo_path: str = Field(
        default=".",
        description="Path to git repository"
    ),
    ctx: MCPContext = None,
) -> DeploymentStatus:
    """Get deployment status."""
    args = ["gh", "api", f"repos/:owner/:repo/deployments",
            "-q", f'[.[] | select(.environment == "{environment}")] | .[0]']

    proc = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=repo_path,
    )
    stdout, stderr = await proc.communicate()

    data = json.loads(stdout.decode()) if stdout else {}

    return DeploymentStatus(
        environment=environment,
        state=data.get("statuses", [{}])[-1].get("state", "unknown"),
        sha=data.get("sha", ""),
        created_at=data.get("created_at", ""),
        updated_at=data.get("updated_at", ""),
        url=data.get("url"),
    )
```

---

## Development Workflows

### Workflow 1: Feature Implementation

```yaml
# imports/system/workflows.yaml

- slug: implement-feature
  display_name: "Implement Feature Workflow"
  description: |
    Full feature implementation with planning, coding, testing, review, and PR.

  nodes:
    # 1. Planning Phase
    - id: start
      type: ManualTriggerNode
      data:
        inputs:
          - feature_description
          - project_path

    - id: plan
      type: AgentCallNode
      data:
        agent_slug: devops-orchestrator
        prompt_template: |
          Plan the implementation of this feature:
          {{state.feature_description}}

          Project: {{state.project_path}}

          Analyze the codebase and create a plan with:
          1. Files to modify
          2. New files to create
          3. Tests to add
          4. Acceptance criteria

    - id: create_branch
      type: MCPToolCallNode
      data:
        tool: git_checkout
        arguments:
          branch: "feature/{{state.plan.branch_name}}"
          create: true
          repo_path: "{{state.project_path}}"

    # 2. Development Phase
    - id: start_coding
      type: MCPToolCallNode
      data:
        tool: start_claude_code_session
        arguments:
          working_directory: "{{state.project_path}}"

    - id: implement
      type: MCPToolCallNode
      data:
        tool: send_to_claude_code
        arguments:
          session_id: "{{state.start_coding.session_id}}"
          message: |
            Implement this feature according to the plan:

            Plan:
            {{state.plan}}

            Feature:
            {{state.feature_description}}

            After implementing, write tests.

    - id: close_claude
      type: MCPToolCallNode
      data:
        tool: close_claude_code_session
        arguments:
          session_id: "{{state.start_coding.session_id}}"

    # 3. Testing Phase
    - id: run_tests
      type: AgentCallNode
      data:
        agent_slug: test-runner
        prompt_template: |
          Run all tests for this project:
          {{state.project_path}}

          Focus on:
          1. New tests for the feature
          2. Existing tests that might be affected
          3. Type checking

    - id: check_tests
      type: ConditionalNode
      data:
        condition: "{{state.run_tests.all_passed}}"
        true_branch: code_review
        false_branch: fix_tests

    - id: fix_tests
      type: AgentCallNode
      data:
        agent_slug: devops-orchestrator
        prompt_template: |
          Tests failed. Analyze and fix:
          {{state.run_tests.failures}}

    # 4. Review Phase
    - id: code_review
      type: AgentCallNode
      data:
        agent_slug: code-reviewer
        prompt_template: |
          Review the changes for this feature:
          {{state.feature_description}}

          Use git_diff to see the changes.
          Provide feedback as BLOCKER, SUGGESTION, or NITPICK.

    - id: check_review
      type: ConditionalNode
      data:
        condition: "{{state.code_review.blockers | length == 0}}"
        true_branch: commit
        false_branch: address_blockers

    - id: address_blockers
      type: AgentCallNode
      data:
        agent_slug: devops-orchestrator
        prompt_template: |
          Address these code review blockers:
          {{state.code_review.blockers}}

    # 5. Commit and PR
    - id: commit
      type: MCPToolCallNode
      data:
        tool: git_commit
        arguments:
          message: |
            feat: {{state.plan.commit_title}}

            {{state.plan.commit_body}}
          repo_path: "{{state.project_path}}"

    - id: push
      type: MCPToolCallNode
      data:
        tool: git_push
        arguments:
          set_upstream: true
          repo_path: "{{state.project_path}}"

    - id: create_pr
      type: MCPToolCallNode
      data:
        tool: create_pull_request
        arguments:
          title: "feat: {{state.plan.pr_title}}"
          body: |
            ## Summary
            {{state.feature_description}}

            ## Changes
            {{state.plan.changes_summary}}

            ## Testing
            {{state.run_tests.summary}}

            ## Review
            {{state.code_review.summary}}
          repo_path: "{{state.project_path}}"

    - id: end
      type: EndNode
```

### Workflow 2: Bug Fix

```yaml
- slug: fix-bug
  display_name: "Bug Fix Workflow"
  description: "Analyze and fix a bug with tests and PR."

  nodes:
    - id: start
      type: ManualTriggerNode
      data:
        inputs:
          - bug_description
          - project_path

    - id: analyze
      type: AgentCallNode
      data:
        agent_slug: devops-orchestrator
        prompt_template: |
          Analyze this bug and find the root cause:
          {{state.bug_description}}

          Project: {{state.project_path}}

          Steps:
          1. Understand the bug report
          2. Search for related code
          3. Identify the root cause
          4. Propose a fix

    - id: create_branch
      type: MCPToolCallNode
      data:
        tool: git_checkout
        arguments:
          branch: "fix/{{state.analyze.branch_name}}"
          create: true

    - id: fix_bug
      type: MCPToolCallNode
      data:
        tool: start_claude_code_session
        arguments:
          working_directory: "{{state.project_path}}"

    - id: implement_fix
      type: MCPToolCallNode
      data:
        tool: send_to_claude_code
        arguments:
          session_id: "{{state.fix_bug.session_id}}"
          message: |
            Fix this bug:
            {{state.bug_description}}

            Root cause analysis:
            {{state.analyze.root_cause}}

            Proposed fix:
            {{state.analyze.fix_proposal}}

            Also add a test case that would have caught this bug.

    - id: run_tests
      type: MCPToolCallNode
      data:
        tool: execute_command
        arguments:
          command: "cd {{state.project_path}} && npm test"

    - id: commit_fix
      type: MCPToolCallNode
      data:
        tool: git_commit
        arguments:
          message: "fix: {{state.analyze.fix_title}}"

    - id: create_pr
      type: MCPToolCallNode
      data:
        tool: create_pull_request
        arguments:
          title: "fix: {{state.analyze.fix_title}}"
          body: |
            ## Bug
            {{state.bug_description}}

            ## Root Cause
            {{state.analyze.root_cause}}

            ## Fix
            {{state.analyze.fix_description}}

            ## Tests
            Added test case to prevent regression.

    - id: end
      type: EndNode
```

### Workflow 3: Release

```yaml
- slug: create-release
  display_name: "Create Release Workflow"
  description: "Version bump, changelog, tag, and deploy."

  nodes:
    - id: start
      type: ManualTriggerNode
      data:
        inputs:
          - version_type  # major, minor, patch
          - project_path

    - id: check_status
      type: MCPToolCallNode
      data:
        tool: git_status
        arguments:
          repo_path: "{{state.project_path}}"

    - id: verify_clean
      type: ConditionalNode
      data:
        condition: "{{state.check_status.clean}}"
        true_branch: get_version
        false_branch: abort_dirty

    - id: abort_dirty
      type: EndNode
      data:
        status: failed
        message: "Working directory not clean"

    - id: get_version
      type: AgentCallNode
      data:
        agent_slug: release-manager
        prompt_template: |
          Determine the next version:
          - Current version from package.json or pyproject.toml
          - Bump type: {{state.version_type}}

          Also generate changelog from commits since last release.

    - id: update_version
      type: MCPToolCallNode
      data:
        tool: send_to_claude_code
        arguments:
          message: |
            Update version to {{state.get_version.new_version}} in:
            - package.json (if exists)
            - pyproject.toml (if exists)

            Update CHANGELOG.md with:
            {{state.get_version.changelog}}

    - id: commit_version
      type: MCPToolCallNode
      data:
        tool: git_commit
        arguments:
          message: "chore: release v{{state.get_version.new_version}}"

    - id: tag_release
      type: MCPToolCallNode
      data:
        tool: execute_command
        arguments:
          command: "git tag -a v{{state.get_version.new_version}} -m 'Release v{{state.get_version.new_version}}'"

    - id: push_release
      type: MCPToolCallNode
      data:
        tool: git_push
        arguments:
          set_upstream: true

    - id: push_tags
      type: MCPToolCallNode
      data:
        tool: execute_command
        arguments:
          command: "git push --tags"

    - id: trigger_deploy
      type: MCPToolCallNode
      data:
        tool: trigger_workflow
        arguments:
          workflow: "deploy.yml"
          ref: "v{{state.get_version.new_version}}"
          inputs:
            environment: staging

    - id: wait_deploy
      type: MCPToolCallNode
      data:
        tool: wait_for_workflow
        arguments:
          run_id: "{{state.trigger_deploy.run_id}}"
          timeout_seconds: 600

    - id: verify_deploy
      type: AgentCallNode
      data:
        agent_slug: release-manager
        prompt_template: |
          Verify the staging deployment:
          1. Check health endpoints
          2. Run smoke tests
          3. Report status

    - id: end
      type: EndNode
```

---

## Job Templates

```yaml
# imports/ecosystems/admin/jobs.yaml

- slug: core-git
  display_name: "Core: Git Operations"
  description: |
    Git repository management tools for version control operations.
  category: development
  is_published: true
  visibility: system
  assignability: any_agent

  mcp_requirements:
    - type: server
      server_slug: git
      required_tools:
        - git_status
        - git_diff
        - git_log
        - git_checkout
        - git_commit
        - git_push
        - create_pull_request

  tool_policy:
    always_include:
      - git_status
      - git_diff
      - git_log
      - git_checkout
      - git_commit
      - git_push
      - create_pull_request
    always_exclude: []


- slug: core-cicd
  display_name: "Core: CI/CD Integration"
  description: |
    CI/CD pipeline management for GitHub Actions.
  category: development
  is_published: true
  visibility: system
  assignability: superuser_only

  mcp_requirements:
    - type: server
      server_slug: cicd
      required_tools:
        - list_workflow_runs
        - trigger_workflow
        - get_workflow_status
        - wait_for_workflow
        - get_deployment_status

  tool_policy:
    always_include:
      - list_workflow_runs
      - trigger_workflow
      - get_workflow_status
      - wait_for_workflow
      - get_deployment_status
    always_exclude: []
```

---

## Security Considerations

### 1. Git Operations

| Operation | Risk Level | Safeguards |
|-----------|------------|------------|
| git status/log/diff | Low | None needed |
| git checkout | Medium | Branch naming policy |
| git commit | Medium | Commit message validation |
| git push | High | Protected branches, CI required |
| git push --force | Critical | Blocked by default |

### 2. CI/CD Operations

| Operation | Risk Level | Safeguards |
|-----------|------------|------------|
| list/view workflows | Low | None needed |
| trigger workflow | Low | Logged |
| deploy to staging | Medium | Tests must pass |
| deploy to production | High | Auto-rollback on failure |

### 3. Automatic Safeguards

Agents deploy autonomously with these safeguards:

| Safeguard | Trigger |
|-----------|---------|
| Rollback | Health check fails within 5 min |
| Alert | Unusual error rate after deploy |
| Pause | Multiple failed deployments in succession |

```python
class DeploymentSafeguard:
    """Automatic safeguards for deployments."""

    async def monitor_deployment(
        self,
        deployment_id: str,
        rollback_on_failure: bool = True,
    ) -> DeploymentResult:
        """
        Monitor deployment and auto-rollback if needed.

        No human approval required - just automatic recovery.
        """
        # Monitor health endpoints
        health_ok = await self.check_health(deployment_id)

        if not health_ok and rollback_on_failure:
            await self.trigger_rollback(deployment_id)
            return DeploymentResult(status="rolled_back")

        return DeploymentResult(status="healthy")
```

---

## Metrics and Observability

### Key Metrics

```python
# Development automation metrics
feature_implementations_total = Counter(
    "dev_feature_implementations_total",
    "Features implemented",
    ["status"]  # success, failed
)

bug_fixes_total = Counter(
    "dev_bug_fixes_total",
    "Bugs fixed",
    ["severity"]
)

code_reviews_total = Counter(
    "dev_code_reviews_total",
    "Code reviews performed",
    ["result"]  # approved, changes_requested
)

deployments_total = Counter(
    "dev_deployments_total",
    "Deployments performed",
    ["environment", "status"]
)

time_to_merge = Histogram(
    "dev_time_to_merge_seconds",
    "Time from PR creation to merge",
    buckets=[3600, 7200, 14400, 28800, 86400]  # 1h, 2h, 4h, 8h, 24h
)
```

### Dashboards

- Feature velocity (features/week)
- Bug fix rate (bugs fixed/week)
- Code review turnaround
- Deployment frequency
- Failed deployment rate

---

## Related Documents

- [AGENT_DRIVEN_AUTOMATION.md](./AGENT_DRIVEN_AUTOMATION.md) - Master roadmap
- [PHASE1_TERMINAL_MCP.md](./PHASE1_TERMINAL_MCP.md) - Terminal foundation
- [PHASE2_CLAUDE_CODE_INTEGRATION.md](./PHASE2_CLAUDE_CODE_INTEGRATION.md) - Coding assistance
- [PHASE4_REMOTE_EXECUTION.md](./PHASE4_REMOTE_EXECUTION.md) - Remote execution
- [SELF_HEALING_SYSTEMS.md](./SELF_HEALING_SYSTEMS.md) - Monitoring & remediation
- [QUICK_REFERENCE.md](./QUICK_REFERENCE.md) - Developer quick reference
