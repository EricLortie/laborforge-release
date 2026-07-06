# Phase 2: Claude Code Integration

**Status:** Planned
**Priority:** HIGH
**Estimated Effort:** 2-3 weeks
**Prerequisites:** Phase 1 (Terminal MCP Server)

---

## Overview

Phase 2 enables LaborForge agents to interact with Claude Code (Anthropic's AI coding assistant) programmatically. This creates a powerful paradigm: agents don't write code themselves, they **command Claude Code** to write code, with full oversight and control.

### Why This Matters

```
Traditional:
  Human → Claude Code → Code Changes

With Phase 2:
  Human → LaborForge Agent → Claude Code → Code Changes
              ↑
      Oversight, planning, verification, memory
```

The LaborForge agent adds:
- **Planning**: Break complex tasks into steps
- **Verification**: Run tests after changes
- **Memory**: Remember what was tried, what worked
- **Orchestration**: Coordinate multiple changes
- **Audit Trail**: Full logging of all actions

---

## Architecture

### Component Diagram

```
┌─────────────────────────────────────────────────────────────────────┐
│                     LABORFORGE AGENT                                 │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐                 │
│  │   Planner   │  │  Executor   │  │  Verifier   │                 │
│  │   (LLM)     │  │  (MCP)      │  │  (Tests)    │                 │
│  └─────────────┘  └─────────────┘  └─────────────┘                 │
└─────────────────────────────────────────────────────────────────────┘
              │                │                │
              ▼                ▼                ▼
┌─────────────────────────────────────────────────────────────────────┐
│                 CLAUDE CODE INTEGRATION LAYER                        │
│  ┌─────────────────────────────────────────────────────────────┐   │
│  │  TerminalSessionManager                                      │   │
│  │  - Manages PTY sessions                                      │   │
│  │  - Handles I/O streaming                                     │   │
│  │  - Tracks session state                                      │   │
│  └─────────────────────────────────────────────────────────────┘   │
│  ┌─────────────────────────────────────────────────────────────┐   │
│  │  ClaudeCodeController                                        │   │
│  │  - Launches claude CLI                                       │   │
│  │  - Sends messages/commands                                   │   │
│  │  - Parses responses                                          │   │
│  │  - Monitors tool usage                                       │   │
│  └─────────────────────────────────────────────────────────────┘   │
│  ┌─────────────────────────────────────────────────────────────┐   │
│  │  OutputParser                                                │   │
│  │  - Extracts structured data                                  │   │
│  │  - Identifies file changes                                   │   │
│  │  - Captures commands executed                                │   │
│  │  - Detects errors/warnings                                   │   │
│  └─────────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────────┘
              │
              ▼
┌─────────────────────────────────────────────────────────────────────┐
│                      CLAUDE CODE PROCESS                             │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐                 │
│  │    CLI      │  │   Tools     │  │   Model     │                 │
│  │  Interface  │  │  (Read,     │  │  (Claude)   │                 │
│  │             │  │   Edit,     │  │             │                 │
│  │             │  │   Bash)     │  │             │                 │
│  └─────────────┘  └─────────────┘  └─────────────┘                 │
└─────────────────────────────────────────────────────────────────────┘
```

### Interaction Flow

```
1. Agent receives task: "Fix the type error in api.py"
                    │
2. Agent plans approach using its LLM
                    │
3. Agent calls start_claude_code_session()
                    │
4. Claude Code process starts in PTY
                    │
5. Agent sends message via send_to_claude_code()
                    │
6. Claude Code works (reads files, makes edits, runs commands)
                    │
7. Agent receives output via get_claude_code_output()
                    │
8. Agent verifies changes (runs tests, checks types)
                    │
9. Agent reports results and saves to memory
```

---

## Implementation

### 1. Terminal Session Manager

```python
# modules/terminal/session_manager.py

import asyncio
import pty
import os
import select
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Dict, Any, Literal
from enum import Enum
import uuid

class SessionState(Enum):
    """Terminal session states."""
    STARTING = "starting"
    READY = "ready"
    BUSY = "busy"          # Command in progress
    WAITING = "waiting"    # Waiting for input
    CLOSED = "closed"
    ERROR = "error"


@dataclass
class SessionOutput:
    """Output from a terminal session."""
    text: str
    sequence_number: int
    timestamp: datetime
    is_complete: bool       # True if command finished
    exit_code: Optional[int] = None


@dataclass
class TerminalSession:
    """Represents an active terminal session."""
    session_id: str
    session_type: str       # "local", "ssh", "claude_code"
    pid: int
    master_fd: int
    state: SessionState
    created_at: datetime
    last_activity: datetime
    working_directory: str
    environment: Dict[str, str]
    output_buffer: str
    sequence_number: int


class TerminalSessionManager:
    """
    Manage persistent terminal sessions for agent interaction.

    Supports:
    - Local terminals (subprocess with PTY)
    - SSH terminals (remote execution)
    - Claude Code sessions (specialized handling)

    Thread-safe and supports concurrent sessions.
    """

    def __init__(
        self,
        max_sessions_per_agent: int = 3,
        session_timeout_seconds: int = 3600,  # 1 hour
        output_buffer_size: int = 1_000_000,  # 1MB
    ):
        self.max_sessions_per_agent = max_sessions_per_agent
        self.session_timeout = session_timeout_seconds
        self.output_buffer_size = output_buffer_size
        self._sessions: Dict[str, TerminalSession] = {}
        self._agent_sessions: Dict[int, set] = {}  # agent_id -> session_ids
        self._lock = asyncio.Lock()

    async def create_session(
        self,
        agent_id: int,
        session_type: Literal["local", "ssh", "claude_code"],
        working_directory: str = ".",
        environment: Optional[Dict[str, str]] = None,
        ssh_config: Optional[Dict[str, Any]] = None,
    ) -> TerminalSession:
        """
        Create a new terminal session.

        Args:
            agent_id: ID of the agent requesting the session
            session_type: Type of terminal session
            working_directory: Starting directory
            environment: Additional environment variables
            ssh_config: SSH connection config (for ssh type)

        Returns:
            TerminalSession object

        Raises:
            ValueError: If max sessions exceeded
            RuntimeError: If session creation fails
        """
        async with self._lock:
            # Check session limits
            agent_sessions = self._agent_sessions.get(agent_id, set())
            if len(agent_sessions) >= self.max_sessions_per_agent:
                raise ValueError(
                    f"Agent {agent_id} has reached max sessions "
                    f"({self.max_sessions_per_agent})"
                )

            # Generate session ID
            session_id = f"{session_type}_{agent_id}_{uuid.uuid4().hex[:8]}"

            # Create PTY
            master_fd, slave_fd = pty.openpty()

            # Set up environment
            env = os.environ.copy()
            env["TERM"] = "xterm-256color"
            env["COLUMNS"] = "200"
            env["LINES"] = "50"
            if environment:
                env.update(environment)

            # Fork process based on session type
            if session_type == "local":
                pid = os.fork()
                if pid == 0:  # Child process
                    os.setsid()
                    os.dup2(slave_fd, 0)  # stdin
                    os.dup2(slave_fd, 1)  # stdout
                    os.dup2(slave_fd, 2)  # stderr
                    os.chdir(working_directory)
                    os.execvpe("/bin/bash", ["/bin/bash", "-i"], env)

            elif session_type == "claude_code":
                pid = os.fork()
                if pid == 0:  # Child process
                    os.setsid()
                    os.dup2(slave_fd, 0)
                    os.dup2(slave_fd, 1)
                    os.dup2(slave_fd, 2)
                    os.chdir(working_directory)
                    # Launch Claude Code CLI
                    os.execvpe(
                        "claude",
                        ["claude", "--dangerously-skip-permissions"],
                        env
                    )

            elif session_type == "ssh":
                if not ssh_config:
                    raise ValueError("ssh_config required for SSH sessions")
                pid = os.fork()
                if pid == 0:
                    os.setsid()
                    os.dup2(slave_fd, 0)
                    os.dup2(slave_fd, 1)
                    os.dup2(slave_fd, 2)
                    ssh_cmd = [
                        "ssh",
                        "-t",  # Force TTY
                        "-o", "StrictHostKeyChecking=no",
                        f"{ssh_config['user']}@{ssh_config['host']}",
                    ]
                    if ssh_config.get("port"):
                        ssh_cmd.extend(["-p", str(ssh_config["port"])])
                    if ssh_config.get("key_file"):
                        ssh_cmd.extend(["-i", ssh_config["key_file"]])
                    os.execvp("ssh", ssh_cmd)

            os.close(slave_fd)

            # Create session object
            session = TerminalSession(
                session_id=session_id,
                session_type=session_type,
                pid=pid,
                master_fd=master_fd,
                state=SessionState.STARTING,
                created_at=datetime.utcnow(),
                last_activity=datetime.utcnow(),
                working_directory=working_directory,
                environment=env,
                output_buffer="",
                sequence_number=0,
            )

            # Register session
            self._sessions[session_id] = session
            if agent_id not in self._agent_sessions:
                self._agent_sessions[agent_id] = set()
            self._agent_sessions[agent_id].add(session_id)

            # Wait for session to be ready
            await self._wait_for_ready(session)

            return session

    async def _wait_for_ready(
        self,
        session: TerminalSession,
        timeout: float = 10.0,
    ) -> None:
        """Wait for session to show initial prompt."""
        start = asyncio.get_event_loop().time()
        while asyncio.get_event_loop().time() - start < timeout:
            # Check for output
            if select.select([session.master_fd], [], [], 0.1)[0]:
                try:
                    data = os.read(session.master_fd, 4096)
                    session.output_buffer += data.decode("utf-8", errors="replace")
                except Exception:
                    pass

            # Check for prompt indicators
            if self._looks_ready(session):
                session.state = SessionState.READY
                return

            await asyncio.sleep(0.1)

        # Timeout but continue anyway
        session.state = SessionState.READY

    def _looks_ready(self, session: TerminalSession) -> bool:
        """Check if session output looks like it's ready for input."""
        buffer = session.output_buffer.strip()
        if session.session_type == "claude_code":
            # Claude Code shows a prompt like "> " when ready
            return buffer.endswith(">") or "claude" in buffer.lower()
        else:
            # Bash shows $ or # prompt
            return buffer.endswith("$") or buffer.endswith("#")

    async def send_input(
        self,
        session_id: str,
        input_text: str,
        wait_for_response: bool = True,
        timeout_seconds: int = 300,
    ) -> SessionOutput:
        """
        Send input to terminal and optionally wait for response.

        Args:
            session_id: ID of the session
            input_text: Text to send (newline appended if missing)
            wait_for_response: Whether to wait for command completion
            timeout_seconds: Max time to wait for response

        Returns:
            SessionOutput with response text
        """
        session = self._sessions.get(session_id)
        if not session:
            raise ValueError(f"Session {session_id} not found")

        if session.state == SessionState.CLOSED:
            raise RuntimeError(f"Session {session_id} is closed")

        # Ensure input ends with newline
        if not input_text.endswith("\n"):
            input_text += "\n"

        # Clear buffer and send
        session.output_buffer = ""
        session.sequence_number += 1
        session.state = SessionState.BUSY
        session.last_activity = datetime.utcnow()

        os.write(session.master_fd, input_text.encode("utf-8"))

        if not wait_for_response:
            return SessionOutput(
                text="",
                sequence_number=session.sequence_number,
                timestamp=datetime.utcnow(),
                is_complete=False,
            )

        # Wait for response
        return await self._wait_for_response(session, timeout_seconds)

    async def _wait_for_response(
        self,
        session: TerminalSession,
        timeout: float,
    ) -> SessionOutput:
        """Wait for command to complete and return output."""
        start = asyncio.get_event_loop().time()
        last_output_time = start

        while asyncio.get_event_loop().time() - start < timeout:
            # Check for output
            if select.select([session.master_fd], [], [], 0.5)[0]:
                try:
                    data = os.read(session.master_fd, 4096)
                    if data:
                        session.output_buffer += data.decode("utf-8", errors="replace")
                        last_output_time = asyncio.get_event_loop().time()

                        # Truncate buffer if too large
                        if len(session.output_buffer) > self.output_buffer_size:
                            session.output_buffer = session.output_buffer[-self.output_buffer_size:]
                except Exception:
                    pass

            # Check if command looks complete
            # (prompt returned, or no output for a while)
            if self._looks_complete(session, last_output_time):
                session.state = SessionState.READY
                return SessionOutput(
                    text=session.output_buffer,
                    sequence_number=session.sequence_number,
                    timestamp=datetime.utcnow(),
                    is_complete=True,
                )

            await asyncio.sleep(0.1)

        # Timeout
        session.state = SessionState.READY
        return SessionOutput(
            text=session.output_buffer,
            sequence_number=session.sequence_number,
            timestamp=datetime.utcnow(),
            is_complete=False,  # Timed out
        )

    def _looks_complete(
        self,
        session: TerminalSession,
        last_output_time: float,
        idle_threshold: float = 2.0,
    ) -> bool:
        """Check if command output looks complete."""
        buffer = session.output_buffer.strip()
        now = asyncio.get_event_loop().time()

        # Been idle for a while and has prompt
        if now - last_output_time > idle_threshold:
            if session.session_type == "claude_code":
                return buffer.endswith(">")
            else:
                return buffer.endswith("$") or buffer.endswith("#")

        return False

    async def get_output(
        self,
        session_id: str,
        since_sequence: int = 0,
    ) -> SessionOutput:
        """
        Get output from session since a sequence number.

        Non-blocking - returns immediately with current buffer.
        """
        session = self._sessions.get(session_id)
        if not session:
            raise ValueError(f"Session {session_id} not found")

        # Read any pending output
        while select.select([session.master_fd], [], [], 0)[0]:
            try:
                data = os.read(session.master_fd, 4096)
                if data:
                    session.output_buffer += data.decode("utf-8", errors="replace")
            except Exception:
                break

        return SessionOutput(
            text=session.output_buffer,
            sequence_number=session.sequence_number,
            timestamp=datetime.utcnow(),
            is_complete=session.state == SessionState.READY,
        )

    async def close_session(self, session_id: str) -> None:
        """Close a terminal session."""
        async with self._lock:
            session = self._sessions.get(session_id)
            if not session:
                return

            session.state = SessionState.CLOSED

            # Send exit command
            try:
                os.write(session.master_fd, b"exit\n")
                await asyncio.sleep(0.5)
            except Exception:
                pass

            # Close file descriptor
            try:
                os.close(session.master_fd)
            except Exception:
                pass

            # Kill process
            try:
                os.kill(session.pid, 9)
            except Exception:
                pass

            # Remove from tracking
            del self._sessions[session_id]
            for agent_sessions in self._agent_sessions.values():
                agent_sessions.discard(session_id)

    async def list_sessions(
        self,
        agent_id: Optional[int] = None,
    ) -> list[TerminalSession]:
        """List active sessions, optionally filtered by agent."""
        sessions = list(self._sessions.values())
        if agent_id is not None:
            session_ids = self._agent_sessions.get(agent_id, set())
            sessions = [s for s in sessions if s.session_id in session_ids]
        return sessions
```

### 2. Claude Code Controller

```python
# modules/terminal/claude_code.py

import asyncio
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, List, Dict, Any
from enum import Enum

from modules.terminal.session_manager import TerminalSessionManager, SessionOutput


class ClaudeCodeState(Enum):
    """State of Claude Code session."""
    IDLE = "idle"
    THINKING = "thinking"
    TOOL_USE = "tool_use"
    WAITING_PERMISSION = "waiting_permission"
    ERROR = "error"


@dataclass
class ToolCall:
    """A tool call made by Claude Code."""
    tool_name: str
    arguments: Dict[str, Any]
    result: Optional[str] = None
    success: bool = True
    timestamp: datetime = field(default_factory=datetime.utcnow)


@dataclass
class FileChange:
    """A file modification made by Claude Code."""
    file_path: str
    change_type: str  # "create", "edit", "delete"
    lines_added: int = 0
    lines_removed: int = 0
    preview: str = ""


@dataclass
class ClaudeCodeResponse:
    """Response from Claude Code."""
    text: str
    tool_calls: List[ToolCall]
    file_changes: List[FileChange]
    commands_executed: List[str]
    state: ClaudeCodeState
    duration_seconds: float
    is_complete: bool
    error: Optional[str] = None


class ClaudeCodeController:
    """
    Controller for Claude Code sessions.

    Provides high-level interface for interacting with Claude Code,
    including parsing output, tracking tool usage, and monitoring state.
    """

    def __init__(self, session_manager: TerminalSessionManager):
        self.session_manager = session_manager
        self._active_sessions: Dict[str, str] = {}  # session_id -> working_dir

    async def start_session(
        self,
        agent_id: int,
        working_directory: str,
        initial_context: Optional[str] = None,
    ) -> str:
        """
        Start a new Claude Code session.

        Args:
            agent_id: ID of the agent starting the session
            working_directory: Directory to work in
            initial_context: Optional context to send after startup

        Returns:
            Session ID
        """
        session = await self.session_manager.create_session(
            agent_id=agent_id,
            session_type="claude_code",
            working_directory=working_directory,
        )

        self._active_sessions[session.session_id] = working_directory

        # Send initial context if provided
        if initial_context:
            await self.send_message(
                session.session_id,
                initial_context,
                wait_for_completion=False,
            )

        return session.session_id

    async def send_message(
        self,
        session_id: str,
        message: str,
        wait_for_completion: bool = True,
        max_wait_seconds: int = 600,
        auto_approve_tools: bool = False,
    ) -> ClaudeCodeResponse:
        """
        Send a message to Claude Code.

        Args:
            session_id: Session to send to
            message: Message text
            wait_for_completion: Wait for Claude to finish
            max_wait_seconds: Max wait time
            auto_approve_tools: Automatically approve tool use (dangerous!)

        Returns:
            ClaudeCodeResponse with parsed output
        """
        start_time = datetime.utcnow()

        # Send the message
        output = await self.session_manager.send_input(
            session_id=session_id,
            input_text=message,
            wait_for_response=wait_for_completion,
            timeout_seconds=max_wait_seconds,
        )

        # Parse the output
        response = self._parse_output(output.text)
        response.duration_seconds = (datetime.utcnow() - start_time).total_seconds()
        response.is_complete = output.is_complete

        # Handle permission requests if auto-approving
        if auto_approve_tools and response.state == ClaudeCodeState.WAITING_PERMISSION:
            # Send 'y' to approve
            approval_output = await self.session_manager.send_input(
                session_id=session_id,
                input_text="y",
                wait_for_response=True,
                timeout_seconds=max_wait_seconds,
            )
            # Parse combined output
            combined_text = output.text + "\n" + approval_output.text
            response = self._parse_output(combined_text)
            response.duration_seconds = (datetime.utcnow() - start_time).total_seconds()
            response.is_complete = approval_output.is_complete

        return response

    def _parse_output(self, text: str) -> ClaudeCodeResponse:
        """Parse Claude Code output into structured response."""
        tool_calls = []
        file_changes = []
        commands_executed = []
        state = ClaudeCodeState.IDLE
        error = None

        # Detect tool usage patterns
        # Claude Code uses markers like "Reading file...", "Editing file...", etc.

        # File reads
        for match in re.finditer(r"Reading (?:file )?['\"]?(.+?)['\"]?\.\.\.", text):
            tool_calls.append(ToolCall(
                tool_name="Read",
                arguments={"file_path": match.group(1)},
            ))

        # File edits
        for match in re.finditer(r"(?:Editing|Wrote to) ['\"]?(.+?)['\"]?", text):
            file_path = match.group(1)
            tool_calls.append(ToolCall(
                tool_name="Edit",
                arguments={"file_path": file_path},
            ))
            file_changes.append(FileChange(
                file_path=file_path,
                change_type="edit",
            ))

        # File creates
        for match in re.finditer(r"(?:Creating|Created) ['\"]?(.+?)['\"]?", text):
            file_path = match.group(1)
            tool_calls.append(ToolCall(
                tool_name="Write",
                arguments={"file_path": file_path},
            ))
            file_changes.append(FileChange(
                file_path=file_path,
                change_type="create",
            ))

        # Bash commands
        for match in re.finditer(r"(?:Running|Executing|Running command)[:\s]+[`'\"]?(.+?)[`'\"]?(?:\n|$)", text):
            cmd = match.group(1).strip()
            if cmd:
                commands_executed.append(cmd)
                tool_calls.append(ToolCall(
                    tool_name="Bash",
                    arguments={"command": cmd},
                ))

        # Detect state
        if "permission" in text.lower() or "approve" in text.lower():
            if "y/n" in text.lower() or "[y]" in text.lower():
                state = ClaudeCodeState.WAITING_PERMISSION
        elif "thinking" in text.lower() or "..." in text[-50:]:
            state = ClaudeCodeState.THINKING
        elif any(t.tool_name in ["Read", "Edit", "Write", "Bash"] for t in tool_calls):
            state = ClaudeCodeState.TOOL_USE

        # Detect errors
        error_patterns = [
            r"error[:\s]+(.+)",
            r"failed[:\s]+(.+)",
            r"exception[:\s]+(.+)",
        ]
        for pattern in error_patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                error = match.group(1)[:200]
                state = ClaudeCodeState.ERROR
                break

        return ClaudeCodeResponse(
            text=text,
            tool_calls=tool_calls,
            file_changes=file_changes,
            commands_executed=commands_executed,
            state=state,
            duration_seconds=0,
            is_complete=True,
            error=error,
        )

    async def get_session_output(
        self,
        session_id: str,
    ) -> ClaudeCodeResponse:
        """Get current output from session without sending new input."""
        output = await self.session_manager.get_output(session_id)
        response = self._parse_output(output.text)
        response.is_complete = output.is_complete
        return response

    async def send_command(
        self,
        session_id: str,
        command: str,
    ) -> ClaudeCodeResponse:
        """
        Send a Claude Code command (like /clear, /help, etc.).

        Args:
            session_id: Session ID
            command: Command including slash (e.g., "/clear")

        Returns:
            ClaudeCodeResponse
        """
        return await self.send_message(
            session_id=session_id,
            message=command,
            wait_for_completion=True,
            max_wait_seconds=30,
        )

    async def close_session(self, session_id: str) -> None:
        """Close a Claude Code session."""
        await self.session_manager.close_session(session_id)
        self._active_sessions.pop(session_id, None)

    async def list_sessions(self, agent_id: int) -> List[Dict[str, Any]]:
        """List active Claude Code sessions for an agent."""
        sessions = await self.session_manager.list_sessions(agent_id)
        return [
            {
                "session_id": s.session_id,
                "working_directory": self._active_sessions.get(s.session_id),
                "state": s.state.value,
                "created_at": s.created_at.isoformat(),
                "last_activity": s.last_activity.isoformat(),
            }
            for s in sessions
            if s.session_type == "claude_code"
        ]
```

### 3. MCP Tools

```python
# modules/mcp_servers/terminal/claude_code_tools.py

from mcp import mcp_tool, MCPContext
from typing import Optional, Dict, Any, List
from pydantic import BaseModel, Field

from modules.terminal.claude_code import (
    ClaudeCodeController,
    ClaudeCodeResponse,
    ClaudeCodeState,
)
from modules.terminal.session_manager import TerminalSessionManager


# Global instances (initialized on server startup)
_session_manager: Optional[TerminalSessionManager] = None
_controller: Optional[ClaudeCodeController] = None


def get_controller() -> ClaudeCodeController:
    """Get or create the Claude Code controller."""
    global _session_manager, _controller
    if _controller is None:
        _session_manager = TerminalSessionManager()
        _controller = ClaudeCodeController(_session_manager)
    return _controller


class StartSessionResult(BaseModel):
    """Result from starting a Claude Code session."""
    session_id: str
    working_directory: str
    status: str


@mcp_tool(
    name="start_claude_code_session",
    description="""
    Start an interactive Claude Code session for AI-assisted coding.

    Use this to have Claude Code help with:
    - Fixing bugs or type errors
    - Implementing new features
    - Refactoring code
    - Writing tests
    - Code review and improvements

    Returns a session_id for subsequent interactions.
    """,
)
async def start_claude_code_session(
    working_directory: str = Field(
        description="Directory to work in (absolute path)"
    ),
    initial_context: Optional[str] = Field(
        default=None,
        description="Optional context to provide (e.g., 'This project uses React and TypeScript')"
    ),
    ctx: MCPContext = None,
) -> StartSessionResult:
    """Start a Claude Code session."""
    controller = get_controller()

    # Get agent ID from context
    agent_id = ctx.agent_id if ctx else 0

    session_id = await controller.start_session(
        agent_id=agent_id,
        working_directory=working_directory,
        initial_context=initial_context,
    )

    return StartSessionResult(
        session_id=session_id,
        working_directory=working_directory,
        status="ready",
    )


class SendMessageResult(BaseModel):
    """Result from sending a message to Claude Code."""
    response_text: str
    tool_calls: List[Dict[str, Any]]
    file_changes: List[Dict[str, Any]]
    commands_executed: List[str]
    state: str
    is_complete: bool
    duration_seconds: float
    error: Optional[str] = None


@mcp_tool(
    name="send_to_claude_code",
    description="""
    Send a message to Claude Code and get the response.

    The message can be:
    - A task: "Fix the type error in api.py"
    - A question: "How does the authentication work?"
    - A request: "Add error handling to the login function"

    Set wait_for_completion=True (default) to wait for Claude Code
    to finish working before returning the response.
    """,
)
async def send_to_claude_code(
    session_id: str = Field(
        description="Session ID from start_claude_code_session"
    ),
    message: str = Field(
        description="Message to send to Claude Code"
    ),
    wait_for_completion: bool = Field(
        default=True,
        description="Wait for Claude Code to finish before returning"
    ),
    max_wait_seconds: int = Field(
        default=600,
        description="Maximum seconds to wait for completion"
    ),
    ctx: MCPContext = None,
) -> SendMessageResult:
    """Send a message to Claude Code."""
    controller = get_controller()

    response = await controller.send_message(
        session_id=session_id,
        message=message,
        wait_for_completion=wait_for_completion,
        max_wait_seconds=max_wait_seconds,
    )

    return SendMessageResult(
        response_text=response.text,
        tool_calls=[
            {
                "tool": tc.tool_name,
                "arguments": tc.arguments,
                "result": tc.result,
                "success": tc.success,
            }
            for tc in response.tool_calls
        ],
        file_changes=[
            {
                "file": fc.file_path,
                "type": fc.change_type,
                "lines_added": fc.lines_added,
                "lines_removed": fc.lines_removed,
            }
            for fc in response.file_changes
        ],
        commands_executed=response.commands_executed,
        state=response.state.value,
        is_complete=response.is_complete,
        duration_seconds=response.duration_seconds,
        error=response.error,
    )


class GetOutputResult(BaseModel):
    """Result from getting Claude Code output."""
    response_text: str
    state: str
    is_complete: bool
    file_changes: List[Dict[str, Any]]


@mcp_tool(
    name="get_claude_code_output",
    description="""
    Get the latest output from a Claude Code session.

    Use this to check on progress when wait_for_completion=False,
    or to get the full output after an operation.
    """,
)
async def get_claude_code_output(
    session_id: str = Field(
        description="Session ID to get output from"
    ),
    ctx: MCPContext = None,
) -> GetOutputResult:
    """Get current output from Claude Code session."""
    controller = get_controller()

    response = await controller.get_session_output(session_id)

    return GetOutputResult(
        response_text=response.text,
        state=response.state.value,
        is_complete=response.is_complete,
        file_changes=[
            {
                "file": fc.file_path,
                "type": fc.change_type,
            }
            for fc in response.file_changes
        ],
    )


@mcp_tool(
    name="close_claude_code_session",
    description="Close a Claude Code session when done.",
)
async def close_claude_code_session(
    session_id: str = Field(
        description="Session ID to close"
    ),
    ctx: MCPContext = None,
) -> Dict[str, str]:
    """Close a Claude Code session."""
    controller = get_controller()
    await controller.close_session(session_id)
    return {"status": "closed", "session_id": session_id}


@mcp_tool(
    name="list_claude_code_sessions",
    description="List active Claude Code sessions.",
)
async def list_claude_code_sessions(
    ctx: MCPContext = None,
) -> List[Dict[str, Any]]:
    """List active Claude Code sessions for the current agent."""
    controller = get_controller()
    agent_id = ctx.agent_id if ctx else 0
    return await controller.list_sessions(agent_id)
```

---

## Job Template

```yaml
# imports/ecosystems/admin/jobs.yaml

- slug: core-claude-code
  display_name: "Core: Claude Code Integration"
  description: |
    Enable agents to interact with Claude Code for AI-assisted development.

    Capabilities:
    - Start Claude Code sessions in any directory
    - Send tasks and questions to Claude Code
    - Monitor code changes and tool usage
    - Verify changes with tests

    Requires: Terminal Operations job
  category: development
  is_published: true
  visibility: system
  assignability: superuser_only  # Restrict access

  mcp_requirements:
    - type: server
      server_slug: terminal
      required_tools:
        - start_claude_code_session
        - send_to_claude_code
        - get_claude_code_output
        - close_claude_code_session
        - list_claude_code_sessions

  tool_policy:
    always_include:
      - start_claude_code_session
      - send_to_claude_code
      - get_claude_code_output
      - close_claude_code_session
      - list_claude_code_sessions
      # Also include terminal tools for verification
      - execute_command
    always_exclude: []
```

---

## Database Schema

```sql
-- Claude Code session tracking
CREATE TABLE claude_code_sessions (
    id SERIAL PRIMARY KEY,
    session_id VARCHAR(100) UNIQUE NOT NULL,
    agent_id INTEGER NOT NULL REFERENCES agents(id),
    ecosystem_id INTEGER NOT NULL REFERENCES ecosystems(id),

    working_directory TEXT NOT NULL,
    state VARCHAR(30) NOT NULL DEFAULT 'starting',

    -- Statistics
    messages_sent INTEGER DEFAULT 0,
    tool_calls_made INTEGER DEFAULT 0,
    files_changed INTEGER DEFAULT 0,
    commands_executed INTEGER DEFAULT 0,

    -- Timing
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    last_activity_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    closed_at TIMESTAMP WITH TIME ZONE,

    -- Error tracking
    error_count INTEGER DEFAULT 0,
    last_error TEXT
);

CREATE INDEX idx_claude_code_sessions_agent ON claude_code_sessions(agent_id);
CREATE INDEX idx_claude_code_sessions_state ON claude_code_sessions(state);

-- Claude Code interactions log
CREATE TABLE claude_code_interactions (
    id SERIAL PRIMARY KEY,
    session_id VARCHAR(100) NOT NULL,

    -- Request
    message_text TEXT NOT NULL,
    message_type VARCHAR(30) NOT NULL,  -- 'task', 'question', 'command'

    -- Response
    response_text TEXT,
    response_state VARCHAR(30),

    -- Extracted data
    tool_calls JSONB DEFAULT '[]',
    file_changes JSONB DEFAULT '[]',
    commands_executed JSONB DEFAULT '[]',

    -- Metrics
    duration_seconds FLOAT,
    is_complete BOOLEAN DEFAULT false,
    error TEXT,

    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE INDEX idx_claude_code_interactions_session ON claude_code_interactions(session_id);
CREATE INDEX idx_claude_code_interactions_created ON claude_code_interactions(created_at);
```

---

## Workflow Examples

### Example 1: Fix Type Errors

```yaml
- slug: fix-type-errors
  display_name: "Fix Type Errors Workflow"
  description: "Use Claude Code to fix TypeScript/Python type errors"

  nodes:
    - id: start
      type: ManualTriggerNode

    - id: detect_errors
      type: MCPToolCallNode
      data:
        tool: execute_command
        arguments:
          command: "cd {{state.project_path}} && npm run typecheck 2>&1 || true"

    - id: parse_errors
      type: AgentCallNode
      data:
        agent_slug: devops-agent
        prompt_template: |
          Parse these type errors and return a JSON list:
          {{state.detect_errors.output}}

          Format: [{"file": "...", "line": ..., "error": "..."}]

    - id: start_claude
      type: MCPToolCallNode
      data:
        tool: start_claude_code_session
        arguments:
          working_directory: "{{state.project_path}}"
          initial_context: |
            This is a TypeScript project.
            I need you to fix the following type errors.

    - id: fix_errors
      type: MCPToolCallNode
      data:
        tool: send_to_claude_code
        arguments:
          session_id: "{{state.start_claude.session_id}}"
          message: |
            Please fix these type errors:
            {{state.parse_errors | json}}

            After fixing, run the typecheck again to verify.

    - id: verify
      type: MCPToolCallNode
      data:
        tool: execute_command
        arguments:
          command: "cd {{state.project_path}} && npm run typecheck"

    - id: close_session
      type: MCPToolCallNode
      data:
        tool: close_claude_code_session
        arguments:
          session_id: "{{state.start_claude.session_id}}"

    - id: end
      type: EndNode
```

### Example 2: Implement Feature

```yaml
- slug: implement-feature
  display_name: "Implement Feature Workflow"
  description: "Use Claude Code to implement a new feature with tests"

  nodes:
    - id: start
      type: ManualTriggerNode

    - id: analyze_codebase
      type: MCPToolCallNode
      data:
        tool: start_claude_code_session
        arguments:
          working_directory: "{{state.project_path}}"

    - id: understand_structure
      type: MCPToolCallNode
      data:
        tool: send_to_claude_code
        arguments:
          session_id: "{{state.analyze_codebase.session_id}}"
          message: |
            I need to implement: {{state.feature_description}}

            First, help me understand:
            1. What existing code is related?
            2. What patterns should I follow?
            3. What files need to be created/modified?

            Don't make changes yet, just analyze.

    - id: get_plan
      type: AgentCallNode
      data:
        agent_slug: devops-agent
        prompt_template: |
          Based on Claude Code's analysis:
          {{state.understand_structure.response_text}}

          Create an implementation plan with:
          1. Files to modify (in order)
          2. New files to create
          3. Tests to add
          4. Commands to run for verification

    - id: implement
      type: MCPToolCallNode
      data:
        tool: send_to_claude_code
        arguments:
          session_id: "{{state.analyze_codebase.session_id}}"
          message: |
            Now implement the feature according to this plan:
            {{state.get_plan}}

            Make sure to:
            1. Follow existing patterns
            2. Add appropriate tests
            3. Run tests after changes

    - id: run_tests
      type: MCPToolCallNode
      data:
        tool: execute_command
        arguments:
          command: "cd {{state.project_path}} && npm test"

    - id: cleanup
      type: MCPToolCallNode
      data:
        tool: close_claude_code_session
        arguments:
          session_id: "{{state.analyze_codebase.session_id}}"

    - id: end
      type: EndNode
```

---

## Security Considerations

### 1. Session Isolation

- Each agent gets isolated PTY sessions
- Sessions cannot access each other
- Working directory is restricted

### 2. Permission Model

```python
class ClaudeCodePermissions:
    """Permissions for Claude Code operations."""

    # Who can start sessions
    can_start_session: bool = False

    # Allowed working directories (glob patterns)
    allowed_directories: List[str] = []

    # Whether auto-approve is allowed
    can_auto_approve: bool = False

    # Max concurrent sessions
    max_sessions: int = 1

    # Max session duration
    max_duration_hours: int = 2
```

### 3. Audit Logging

All Claude Code interactions are logged:
- Session start/end
- Messages sent
- Files changed
- Commands executed
- Errors encountered

### 4. Rate Limiting

- Max sessions per agent
- Max messages per hour
- Cooldown after errors

---

## Monitoring & Observability

### Metrics

```python
# Prometheus metrics
claude_code_sessions_total = Counter(
    "claude_code_sessions_total",
    "Total Claude Code sessions started",
    ["agent_id", "ecosystem_id"]
)

claude_code_messages_total = Counter(
    "claude_code_messages_total",
    "Total messages sent to Claude Code",
    ["agent_id"]
)

claude_code_file_changes_total = Counter(
    "claude_code_file_changes_total",
    "Total file changes made via Claude Code",
    ["change_type"]
)

claude_code_session_duration = Histogram(
    "claude_code_session_duration_seconds",
    "Duration of Claude Code sessions",
    buckets=[60, 300, 600, 1800, 3600]
)
```

### Alerts

- Session timeout without completion
- High error rate
- Unusual file change patterns
- Long-running sessions

---

## Testing Strategy

### Unit Tests

```python
@pytest.mark.asyncio
async def test_session_creation():
    """Test creating a Claude Code session."""
    manager = TerminalSessionManager()
    session = await manager.create_session(
        agent_id=1,
        session_type="local",  # Use local for testing
        working_directory="/tmp",
    )
    assert session.state == SessionState.READY
    await manager.close_session(session.session_id)


@pytest.mark.asyncio
async def test_output_parsing():
    """Test parsing Claude Code output."""
    controller = ClaudeCodeController(TerminalSessionManager())

    sample_output = """
    Reading file 'src/api.py'...
    I see the issue. Let me fix it.
    Editing 'src/api.py'...
    Running command: npm test
    """

    response = controller._parse_output(sample_output)

    assert len(response.tool_calls) == 3
    assert response.tool_calls[0].tool_name == "Read"
    assert response.tool_calls[1].tool_name == "Edit"
    assert response.tool_calls[2].tool_name == "Bash"
```

### Integration Tests

```python
@pytest.mark.integration
async def test_claude_code_fix_task():
    """Test end-to-end Claude Code interaction."""
    # Requires actual claude CLI installed
    controller = get_controller()

    session_id = await controller.start_session(
        agent_id=1,
        working_directory="/tmp/test-project",
    )

    response = await controller.send_message(
        session_id=session_id,
        message="What files are in this directory?",
        wait_for_completion=True,
    )

    assert response.is_complete
    assert "file" in response.text.lower() or "directory" in response.text.lower()

    await controller.close_session(session_id)
```

---

## Related Documents

- [AGENT_DRIVEN_AUTOMATION.md](./AGENT_DRIVEN_AUTOMATION.md) - Master roadmap
- [PHASE1_TERMINAL_MCP.md](./PHASE1_TERMINAL_MCP.md) - Terminal foundation (prerequisite)
- [QUICK_REFERENCE.md](./QUICK_REFERENCE.md) - Developer quick reference
