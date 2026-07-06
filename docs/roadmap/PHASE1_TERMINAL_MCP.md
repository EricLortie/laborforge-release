# Phase 1: Terminal MCP Server - Technical Specification

This document provides detailed implementation guidance for the Terminal MCP Server, the foundational component for agent-driven automation.

## Design Philosophy

**Agents are autonomous.** The Terminal MCP Server is designed to let agents execute commands freely, with guardrails only to prevent catastrophic mistakes. This is NOT a permission system that requires human approval.

- **Autonomous by Default** - Commands execute without waiting for approval
- **Guardrails, Not Gates** - Only truly destructive patterns are blocked
- **Audit, Don't Block** - Log everything for post-hoc review
- **Tiered Execution** - Match execution strategy to task complexity

## Three-Tier Execution Architecture

The Terminal MCP Server implements a tiered execution architecture that automatically routes commands to the appropriate executor based on complexity and risk:

```
┌─────────────────────────────────────────────────────────────────────────┐
│                         Agent (via LangGraph)                            │
└─────────────────────────────────────────────────────────────────────────┘
                                    │
                                    ▼
┌─────────────────────────────────────────────────────────────────────────┐
│                        Executor Router                                   │
│  - Analyzes command/task                                                 │
│  - Auto-selects appropriate tier                                         │
│  - Falls back to available executors                                     │
└─────────────────────────────────────────────────────────────────────────┘
                                    │
                    ┌───────────────┼───────────────┐
                    ▼               ▼               ▼
            ┌─────────────┐ ┌─────────────┐ ┌─────────────┐
            │   TIER 1    │ │   TIER 2    │ │   TIER 3    │
            │   Direct    │ │ Claude Code │ │ E2B Sandbox │
            │  Subprocess │ │    CLI      │ │  (Firecracker)│
            └─────────────┘ └─────────────┘ └─────────────┘
                  │               │               │
                  ▼               ▼               ▼
            Quick commands   Multi-step      Isolated
            (ls, git status) dev tasks       untrusted
                            (fix tests)      code
```

### Tier 1: Direct Execution (DirectExecutor)

**Best for:** Quick, trusted commands

- Executes via `asyncio.subprocess`
- Fastest execution with no isolation overhead
- Used for read-only commands and trusted operations

**Auto-selected when:**
- Command matches quick patterns (ls, pwd, git status, docker ps, cat, etc.)
- Explicit `tier=direct` specified

**Examples:**
```bash
ls -la
git status
docker ps
cat README.md
python --version
```

### Tier 2: Claude Code CLI (ClaudeCodeExecutor)

**Best for:** Complex development tasks requiring reasoning

- Invokes `claude -p "task" --output-format json`
- Multi-turn execution with reasoning
- Can modify files, run tests, iterate on solutions

**Auto-selected when:**
- Natural language task description (>10 words)
- Starts with action verbs: fix, refactor, implement, debug, etc.
- Contains multi-step instructions ("and then", "after that")

**Examples:**
```
"Fix the failing tests in the user module"
"Refactor this function to use async/await"
"Implement the missing validation for the API endpoint"
"Debug why the login flow is broken"
```

**Programmatic invocation:**
```python
claude -p "task description" --output-format json --max-turns 5 --allowedTools Read,Write,Edit,Bash
```

### Tier 3: E2B Sandbox (E2BSandboxExecutor)

**Best for:** Untrusted code requiring isolation

- Firecracker microVM with full isolation
- Separate filesystem, network, process namespace
- Supports package installation
- Can persist sandboxes for multi-step workflows

**Auto-selected when:**
- Code contains code blocks (```python, ```javascript)
- Uses dynamic execution (eval, exec, compile)
- Imports system modules (os, subprocess, sys)
- Makes network calls (requests.get, urllib)
- Explicit sandbox template or packages requested

**Examples:**
```python
# Agent-generated code
import requests
data = requests.get("https://api.example.com/data").json()
```

```python
# Untrusted user script
exec(user_provided_code)
```

## File Structure

```
modules/mcp_servers/terminal/
├── __init__.py
├── server.py              # FastMCP server with tool definitions
├── policy_engine.py       # Security policy evaluation + hardcoded blocks
├── executors/
│   ├── __init__.py
│   ├── base.py            # ExecutionRequest, ExecutionResult, ExecutionTier
│   ├── direct.py          # Tier 1: Direct subprocess execution
│   ├── claude_code.py     # Tier 2: Claude Code CLI integration
│   ├── e2b_sandbox.py     # Tier 3: E2B Firecracker sandbox
│   └── router.py          # Auto tier selection and routing

mcp_server/
└── terminal_server.py     # FastMCP entry point for Docker container
```

## Database Schema

### Tables

```sql
-- Terminal execution audit log
CREATE TABLE terminal_audit_logs (
    id SERIAL PRIMARY KEY,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),

    -- Context
    ecosystem_id INTEGER REFERENCES ecosystems(id),
    agent_id INTEGER REFERENCES agents(id),
    conversation_id INTEGER REFERENCES conversations(id),
    request_id VARCHAR(100),  -- For correlation

    -- Command details
    command TEXT NOT NULL,
    command_hash VARCHAR(64) NOT NULL,
    working_directory TEXT,
    environment_vars JSONB,

    -- Classification
    classification VARCHAR(50),  -- reversible, needs_backup, catastrophic
    risk_score DECIMAL(5, 4),
    execution_tier VARCHAR(30),  -- direct, claude_code, e2b_sandbox
    policy_matched VARCHAR(100),

    -- Execution
    status VARCHAR(20) NOT NULL,  -- pending, running, completed, failed, blocked, timeout
    started_at TIMESTAMP WITH TIME ZONE,
    completed_at TIMESTAMP WITH TIME ZONE,
    duration_ms INTEGER,

    -- Results
    exit_code INTEGER,
    stdout_preview TEXT,
    stderr_preview TEXT,
    output_truncated BOOLEAN DEFAULT FALSE,

    -- Tier-specific
    sandbox_id VARCHAR(100),  -- E2B sandbox ID
    conversation_id_claude VARCHAR(100),  -- Claude Code conversation ID
    turns_used INTEGER,  -- Claude Code turns
    files_modified JSONB,  -- Files changed by Claude Code
    artifacts JSONB,  -- E2B artifacts (images, etc.)

    -- Error handling
    error_message TEXT,
    error_type VARCHAR(50)
);

-- Terminal sessions (for persistent sessions)
CREATE TABLE terminal_sessions (
    id SERIAL PRIMARY KEY,
    session_id UUID NOT NULL UNIQUE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),

    ecosystem_id INTEGER REFERENCES ecosystems(id),
    agent_id INTEGER REFERENCES agents(id),

    session_type VARCHAR(50) NOT NULL,  -- local, docker, e2b_sandbox, claude_code
    working_directory TEXT,
    environment JSONB,
    target_config JSONB,

    status VARCHAR(20) NOT NULL,
    last_activity_at TIMESTAMP WITH TIME ZONE,
    command_count INTEGER DEFAULT 0,

    idle_timeout_seconds INTEGER DEFAULT 300,
    max_duration_seconds INTEGER DEFAULT 3600
);

-- Command policy rules
CREATE TABLE terminal_policies (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER REFERENCES ecosystems(id),
    agent_id INTEGER REFERENCES agents(id),

    name VARCHAR(100) NOT NULL,
    description TEXT,
    priority INTEGER DEFAULT 100,
    enabled BOOLEAN DEFAULT TRUE,

    command_pattern TEXT NOT NULL,
    action VARCHAR(20) NOT NULL,  -- allow, deny, confirm, audit_only
    risk_level VARCHAR(20),

    max_executions_per_hour INTEGER,
    max_executions_per_day INTEGER,
    cooldown_seconds INTEGER
);
```

## Core Implementation

### Execution Request/Result

```python
# modules/mcp_servers/terminal/executors/base.py

@dataclass
class ExecutionRequest:
    """Request to execute a command or task."""
    command: str
    tier: ExecutionTier = ExecutionTier.AUTO
    working_directory: Optional[str] = None
    timeout_seconds: int = 60
    environment: Optional[Dict[str, str]] = None

    # Tier 2 (Claude Code) options
    max_turns: int = 5
    allowed_tools: Optional[List[str]] = None

    # Tier 3 (E2B) options
    sandbox_template: Optional[str] = None
    install_packages: Optional[List[str]] = None
    persist_sandbox: bool = False
    sandbox_id: Optional[str] = None

    # Context
    agent_id: Optional[int] = None
    ecosystem_id: Optional[int] = None
    request_id: Optional[str] = None

@dataclass
class ExecutionResult:
    """Result of command execution."""
    success: bool
    status: ExecutionStatus
    tier_used: ExecutionTier
    exit_code: int

    stdout: str = ""
    stderr: str = ""

    # Timing
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    duration_ms: int = 0

    # Tier 2 (Claude Code) results
    conversation_id: Optional[str] = None
    turns_used: int = 0
    files_modified: Optional[List[str]] = None

    # Tier 3 (E2B) results
    sandbox_id: Optional[str] = None
    artifacts: Optional[Dict[str, Any]] = None

    # Errors
    error: Optional[str] = None
    error_type: Optional[str] = None
```

### Executor Router (Auto Tier Selection)

```python
# modules/mcp_servers/terminal/executors/router.py

class ExecutorRouter:
    """Routes execution requests to appropriate tier."""

    # Quick commands → Direct (Tier 1)
    QUICK_COMMANDS = [
        r"^(ls|pwd|whoami|hostname|date|uptime|df|du|free)(\s|$)",
        r"^git\s+(status|log|diff|branch|show|ls-files)",
        r"^docker\s+(ps|images|logs|inspect)",
        r"^(cat|head|tail|wc|file|which|type)\s+",
    ]

    # Natural language → Claude Code (Tier 2)
    NATURAL_LANGUAGE_PATTERNS = [
        r"^(fix|refactor|implement|add|create|update|change|modify)\s+",
        r"^(debug|troubleshoot|diagnose|investigate|analyze)\s+",
        r"^(can you|could you|please|help me)\s+",
        r"(and then|after that|once done|when finished)",
    ]

    # Needs isolation → E2B (Tier 3)
    ISOLATION_PATTERNS = [
        r"```(python|javascript|typescript|bash|sh)",
        r"(eval|exec|compile)\s*\(",
        r"import\s+(os|subprocess|sys|shutil)",
        r"(requests|urllib|httpx)\.(get|post|put|delete)",
    ]

    def _select_tier(self, request: ExecutionRequest) -> ExecutionTier:
        if request.tier != ExecutionTier.AUTO:
            return request.tier

        if self._is_quick_command(request.command):
            return ExecutionTier.DIRECT

        if self._is_natural_language_task(request.command):
            return ExecutionTier.CLAUDE_CODE

        if self._needs_isolation(request.command, request):
            return ExecutionTier.E2B_SANDBOX

        return ExecutionTier.DIRECT
```

### Policy Engine (Hardcoded Blocks)

```python
# modules/mcp_servers/terminal/policy_engine.py

class PolicyEngine:
    """Evaluates commands against policies with hardcoded catastrophe prevention."""

    # HARDCODED BLOCKS - These CANNOT be overridden
    HARDCODED_BLOCKS = [
        {
            "pattern": r"rm\s+-rf\s+/(?:\s|$)",
            "reason": "Recursive deletion of root filesystem",
            "classification": "catastrophic",
        },
        {
            "pattern": r"dd\s+.*of=/dev/[sh]d[a-z]",
            "reason": "Direct disk write - data destruction",
            "classification": "catastrophic",
        },
        {
            "pattern": r"mkfs\.",
            "reason": "Filesystem format - data destruction",
            "classification": "catastrophic",
        },
        {
            "pattern": r":(){ :\|:& };:",
            "reason": "Fork bomb - system crash",
            "classification": "catastrophic",
        },
        {
            "pattern": r">\s*/dev/[sh]d[a-z]",
            "reason": "Direct disk overwrite",
            "classification": "catastrophic",
        },
        {
            "pattern": r"chmod\s+-R\s+777\s+/",
            "reason": "Recursive permission change on root",
            "classification": "catastrophic",
        },
    ]
```

## MCP Tools

### Available Tools

| Tool | Tier | Description |
|------|------|-------------|
| `execute_command` | Auto | Execute with automatic tier selection |
| `execute_development_task` | 2 | Complex tasks via Claude Code CLI |
| `continue_development_task` | 2 | Continue Claude Code conversation |
| `execute_sandboxed_code` | 3 | Isolated E2B Firecracker execution |
| `close_sandbox` | 3 | Close persisted sandbox |
| `execute_docker_command` | 1 | Docker container execution |
| `get_execution_history` | - | Audit log queries |
| `get_command_classification` | - | Dry-run classification |
| `get_executor_health` | - | Health check all tiers |

### Tool Examples

**execute_command (auto tier):**
```json
{
  "command": "git status",
  "tier": "auto"
}
// Routes to Tier 1 (Direct)
```

**execute_development_task (Tier 2):**
```json
{
  "task": "Fix the failing tests in modules/api/users.py",
  "max_turns": 10,
  "working_directory": "/app"
}
// Routes to Claude Code CLI
```

**execute_sandboxed_code (Tier 3):**
```json
{
  "code": "import pandas as pd\ndf = pd.read_csv('data.csv')\nprint(df.describe())",
  "language": "python",
  "install_packages": ["pandas"],
  "sandbox_template": "data-science"
}
// Routes to E2B Firecracker
```

## Docker Configuration

### Service Definition

```yaml
# docker/docker-compose.dev.yml

mcp-terminal:
  build:
    context: ..
    dockerfile: docker/Dockerfile
  command: python mcp_server/terminal_server.py
  volumes:
    - ..:/app
    - /var/run/docker.sock:/var/run/docker.sock  # For Docker execution
  environment:
    - MCP_PORT=8024
    - DATABASE_URL=${DATABASE_URL}
    - E2B_API_KEY=${E2B_API_KEY}  # Optional: for Tier 3
  ports:
    - "127.0.0.1:17124:8024"
  depends_on:
    - postgres
    - redis
```

## Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `DATABASE_URL` | Yes | PostgreSQL connection string |
| `E2B_API_KEY` | No | E2B API key for Tier 3 (sandbox execution) |
| `MCP_PORT` | No | Server port (default: 8024) |

## Security Considerations

### Hardcoded Blocks

These commands are **always blocked** regardless of policy configuration:

- `rm -rf /` - Root filesystem deletion
- `dd of=/dev/sd*` - Direct disk writes
- `mkfs.*` - Filesystem formatting
- Fork bombs - System crash
- `chmod -R 777 /` - Root permission changes

### Tier-Specific Security

**Tier 1 (Direct):**
- Runs with process permissions
- No isolation
- Use for trusted, read-only commands

**Tier 2 (Claude Code):**
- Configurable tool restrictions via `--allowedTools`
- Max turns limit prevents runaway execution
- Timeout protection

**Tier 3 (E2B Sandbox):**
- Full Firecracker microVM isolation
- Separate filesystem, network, processes
- Resource limits enforced by E2B
- Sandboxes auto-terminate on timeout

## Testing

```python
# tests/unit/mcp_servers/test_terminal_executors.py

@pytest.mark.asyncio
async def test_tier_selection_direct():
    """Quick commands route to direct execution."""
    router = ExecutorRouter()
    request = ExecutionRequest(command="ls -la")
    tier = router._select_tier(request)
    assert tier == ExecutionTier.DIRECT

@pytest.mark.asyncio
async def test_tier_selection_claude_code():
    """Natural language tasks route to Claude Code."""
    router = ExecutorRouter()
    request = ExecutionRequest(command="Fix the failing tests in the user module")
    tier = router._select_tier(request)
    assert tier == ExecutionTier.CLAUDE_CODE

@pytest.mark.asyncio
async def test_tier_selection_e2b():
    """Code with isolation patterns routes to E2B."""
    router = ExecutorRouter()
    request = ExecutionRequest(command="import os; os.system('ls')")
    tier = router._select_tier(request)
    assert tier == ExecutionTier.E2B_SANDBOX

@pytest.mark.asyncio
async def test_hardcoded_block():
    """Catastrophic commands are always blocked."""
    engine = PolicyEngine()
    result = engine.classify_command("rm -rf /")
    assert result.classification == "catastrophic"
    assert not result.allowed
```

## Deployment Checklist

- [x] Create database migration
- [x] Implement DirectExecutor (Tier 1)
- [x] Implement ClaudeCodeExecutor (Tier 2)
- [x] Implement E2BSandboxExecutor (Tier 3)
- [x] Implement ExecutorRouter with auto tier selection
- [x] Implement PolicyEngine with hardcoded blocks
- [x] Create FastMCP server entry point
- [x] Add MCP server definition
- [x] Add job template (core-terminal)
- [x] Add Docker service configuration
- [x] Add seeding for MCP instance
- [x] Write unit tests
- [ ] Write integration tests
- [ ] Performance testing
- [ ] Production deployment

## Dependencies

### Required
- Python 3.11+
- FastMCP
- asyncio

### Optional (for specific tiers)
- **Tier 2:** Claude Code CLI (`npm install -g @anthropic-ai/claude-code`)
- **Tier 3:** E2B SDK (`pip install e2b-code-interpreter`) + E2B API key

## Next Steps

After Phase 1 is complete:

1. **Phase 2**: Advanced Claude Code integration (already implemented in Tier 2)
2. **Phase 3**: Add computer use capabilities
3. **Phase 4**: Extend to remote targets (SSH, cloud VMs)
4. **Phase 5**: Build self-healing workflows
5. **Phase 6**: Full development automation
