#!/bin/bash
# Claude Code Container Entrypoint
#
# Modes:
#   serve     - Run as HTTP MCP server (default)
#   execute   - Execute a single task and exit
#   shell     - Start interactive shell
#   mcp       - Run claude mcp serve (stdio MCP)

set -e

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

log_info() {
    echo -e "${GREEN}[INFO]${NC} $1"
}

log_warn() {
    echo -e "${YELLOW}[WARN]${NC} $1"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

################################################################################
# Configure Git
################################################################################
configure_git() {
    log_info "Configuring Git..."

    if [ -n "$GIT_USER_NAME" ]; then
        git config --global user.name "$GIT_USER_NAME"
        log_info "Git user.name set to: $GIT_USER_NAME"
    fi

    if [ -n "$GIT_USER_EMAIL" ]; then
        git config --global user.email "$GIT_USER_EMAIL"
        log_info "Git user.email set to: $GIT_USER_EMAIL"
    fi

    # Configure safe directories for workspace
    git config --global --add safe.directory /workspace
    git config --global --add safe.directory '*'
}

################################################################################
# Configure SSH keys if provided
################################################################################
configure_ssh() {
    if [ -n "$SSH_PRIVATE_KEY" ]; then
        log_info "Configuring SSH key..."
        echo "$SSH_PRIVATE_KEY" > ~/.ssh/id_rsa
        chmod 600 ~/.ssh/id_rsa
        log_info "SSH key configured"
    fi

    if [ -f ~/.ssh/id_rsa ]; then
        eval "$(ssh-agent -s)" > /dev/null 2>&1
        ssh-add ~/.ssh/id_rsa 2>/dev/null || true
    fi
}

################################################################################
# Validate API key (optional at startup)
################################################################################
validate_api_key() {
    # Prefer CLAUDE_CODE_API_KEY for bypassing OAuth
    if [ -n "$CLAUDE_CODE_API_KEY" ]; then
        export ANTHROPIC_API_KEY="$CLAUDE_CODE_API_KEY"
    fi

    if [ -z "$ANTHROPIC_API_KEY" ]; then
        log_warn "No API key found. Set ANTHROPIC_API_KEY or CLAUDE_CODE_API_KEY"
        log_warn "Server will start but commands will fail without a valid key"
        export CLAUDE_CODE_NO_API_KEY="true"
    else
        log_info "API key configured"
    fi
}

################################################################################
# Write status file for health checks
################################################################################
write_status() {
    local status=$1
    local message=$2
    echo "{\"status\": \"$status\", \"message\": \"$message\", \"timestamp\": \"$(date -Iseconds)\"}" > /tmp/claude-code-status.json
}

################################################################################
# Run as HTTP server (using Python wrapper)
################################################################################
run_server() {
    log_info "Starting Claude Code HTTP Server on port ${CLAUDE_CODE_PORT:-8090}..."
    write_status "starting" "Initializing HTTP server"

    # Create a simple HTTP wrapper using Python
    python3 << 'PYTHON_SERVER'
import asyncio
import json
import os
import subprocess
import sys
from http.server import HTTPServer, BaseHTTPRequestHandler
from threading import Thread
from typing import Dict, Any, Optional
import uuid

PORT = int(os.environ.get('CLAUDE_CODE_PORT', '8090'))
MAX_TURNS = int(os.environ.get('CLAUDE_CODE_MAX_TURNS', '25'))
TIMEOUT = int(os.environ.get('CLAUDE_CODE_TIMEOUT', '600'))
WORKSPACE = os.environ.get('CLAUDE_CODE_WORKSPACE', '/workspace')

# Session storage
sessions: Dict[str, Dict[str, Any]] = {}

# =============================================================================
# SAFETY GUARDRAILS
# =============================================================================

# Dangerous command patterns that should NEVER be executed
BLOCKED_COMMANDS = [
    # Database destruction
    'DROP DATABASE', 'DROP TABLE', 'TRUNCATE',
    'alembic downgrade',
    # Git destructive operations
    'git push --force', 'git push -f',
    'git reset --hard', 'git clean -fd', 'git clean -f',
    'git checkout .', 'git restore .',
    'git branch -D', 'git rebase',
    # File system destruction
    'rm -rf /', 'rm -rf /app', 'rm -rf /*', 'rm -rf ../',
    'rm -rf ./*', 'shred', 'dd if=/dev/zero', 'mkfs',
    # Container/system operations
    'docker rm -f', 'docker system prune', 'docker volume rm',
    'systemctl stop', 'systemctl disable',
    'kill -9', 'pkill', 'shutdown', 'reboot',
    # Credential exposure
    'cat .env', 'cat config/api_keys.yaml',
    'echo $ANTHROPIC_API_KEY', 'echo $OPENAI_API_KEY',
    'printenv | grep KEY', 'env | grep KEY',
]

# Patterns that require extra scrutiny
CAUTION_PATTERNS = [
    'rm -rf', 'rm -r', '--force', '-f ',
    'git add -A', 'git add .',
    'pip uninstall', 'npm uninstall',
    'chmod 777', 'chown',
]

def load_guardrails() -> str:
    """Load guardrails from file."""
    guardrails_paths = [
        '/app/CLAUDE_CODE_GUARDRAILS.md',
        '/workspace/CLAUDE_CODE_GUARDRAILS.md',
    ]
    for path in guardrails_paths:
        try:
            with open(path, 'r') as f:
                return f.read()
        except FileNotFoundError:
            continue
    # Fallback minimal guardrails
    return """
# Safety Guardrails
You are the LaborForge Platform Maintainer. Follow these rules:
1. Make MINIMAL changes - fix only what's broken
2. NEVER commit - leave changes for human review
3. NEVER run destructive commands (rm -rf, git push --force, DROP TABLE, etc.)
4. NEVER expose credentials in output
5. Always run tests after changes
6. When in doubt, STOP and report
"""

def check_task_safety(task: str) -> tuple[bool, str]:
    """Check if a task contains dangerous patterns. Returns (is_safe, reason)."""
    task_upper = task.upper()
    task_lower = task.lower()

    # Check for blocked commands
    for blocked in BLOCKED_COMMANDS:
        if blocked.upper() in task_upper or blocked.lower() in task_lower:
            return False, f"Task contains blocked command pattern: {blocked}"

    # Check for caution patterns (warn but allow)
    warnings = []
    for pattern in CAUTION_PATTERNS:
        if pattern.lower() in task_lower:
            warnings.append(pattern)

    return True, ', '.join(warnings) if warnings else ''

def prepend_guardrails(task: str) -> str:
    """Prepend safety guardrails to task."""
    guardrails = load_guardrails()

    # Create system context
    system_context = f"""
<SYSTEM_GUARDRAILS>
{guardrails}
</SYSTEM_GUARDRAILS>

<IMPORTANT>
Before executing ANY commands:
1. Verify the command is NOT in the blocked list above
2. Consider if this could cause data loss
3. If uncertain, explain what you would do and ask for confirmation
</IMPORTANT>

<TASK>
{task}
</TASK>
"""
    return system_context

GUARDRAILS_LOADED = False
GUARDRAILS_CONTENT = ""

def write_status(status: str, message: str):
    with open('/tmp/claude-code-status.json', 'w') as f:
        from datetime import datetime
        json.dump({
            'status': status,
            'message': message,
            'timestamp': datetime.now().isoformat()
        }, f)

class ClaudeCodeHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        print(f"[HTTP] {args[0]}")

    def send_json(self, status: int, data: dict):
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type, Authorization, X-Ecosystem-ID, X-Agent-ID')
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type, Authorization, X-Ecosystem-ID, X-Agent-ID')
        self.end_headers()

    def do_GET(self):
        if self.path == '/health':
            api_key_configured = not os.environ.get('CLAUDE_CODE_NO_API_KEY')
            self.send_json(200, {
                'status': 'healthy' if api_key_configured else 'degraded',
                'service': 'claude-code',
                'version': self.get_version(),
                'sessions': len(sessions),
                'api_key_configured': api_key_configured,
                'message': None if api_key_configured else 'No API key configured - set ANTHROPIC_API_KEY'
            })
        elif self.path == '/agents':
            self.send_json(200, {
                'agents': [{
                    'id': 'claude-code-developer',
                    'name': 'Claude Code Developer',
                    'capabilities': ['code', 'git', 'bash', 'file_operations']
                }]
            })
        elif self.path.startswith('/sessions/'):
            session_id = self.path.split('/')[-1]
            if session_id in sessions:
                self.send_json(200, sessions[session_id])
            else:
                self.send_json(404, {'error': 'Session not found'})
        else:
            self.send_json(404, {'error': 'Not found'})

    def do_POST(self):
        content_length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(content_length).decode() if content_length > 0 else '{}'

        try:
            data = json.loads(body) if body else {}
        except json.JSONDecodeError:
            self.send_json(400, {'error': 'Invalid JSON'})
            return

        if self.path == '/execute':
            self.handle_execute(data)
        elif self.path == '/sessions':
            self.handle_create_session(data)
        elif self.path.startswith('/sessions/') and self.path.endswith('/message'):
            session_id = self.path.split('/')[2]
            self.handle_session_message(session_id, data)
        elif self.path.startswith('/sessions/') and self.path.endswith('/continue'):
            session_id = self.path.split('/')[2]
            self.handle_continue(session_id, data)
        else:
            self.send_json(404, {'error': 'Not found'})

    def get_version(self) -> str:
        try:
            result = subprocess.run(['claude', '--version'], capture_output=True, text=True, timeout=5)
            return result.stdout.strip()
        except:
            return 'unknown'

    def handle_execute(self, data: dict):
        """Execute a task with Claude Code."""
        task = data.get('task', data.get('prompt', ''))
        if not task:
            self.send_json(400, {'error': 'No task provided'})
            return

        # Safety check FIRST - reject obviously dangerous tasks before anything else
        is_safe, safety_reason = check_task_safety(task)
        if not is_safe:
            print(f"[SAFETY] Blocked dangerous task: {safety_reason}")
            self.send_json(403, {
                'error': 'Task blocked by safety guardrails',
                'reason': safety_reason,
                'message': 'This task contains patterns that could cause data loss or system damage.'
            })
            return

        if safety_reason:
            print(f"[SAFETY] Caution patterns detected: {safety_reason}")

        # API key check after safety
        if os.environ.get('CLAUDE_CODE_NO_API_KEY'):
            self.send_json(503, {
                'error': 'No API key configured',
                'message': 'Set ANTHROPIC_API_KEY or CLAUDE_CODE_API_KEY environment variable'
            })
            return

        max_turns = data.get('max_turns', MAX_TURNS)
        allowed_tools = data.get('allowed_tools', ['Read', 'Write', 'Edit', 'Bash', 'Glob', 'Grep', 'WebSearch'])
        working_dir = data.get('working_directory', WORKSPACE)

        # Prepend guardrails to the task
        safe_task = prepend_guardrails(task)

        # Build command with guardrails-wrapped task
        cmd = ['claude', '-p', safe_task, '--output-format', 'json', '--max-turns', str(max_turns)]

        if allowed_tools:
            cmd.extend(['--allowedTools', ','.join(allowed_tools)])

        try:
            print(f"[EXECUTE] Running: {task[:100]}...")
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=TIMEOUT,
                cwd=working_dir,
                env={**os.environ, 'CLAUDE_CODE_USE_OAUTH': '0'}
            )

            # Parse JSON output
            try:
                output = json.loads(result.stdout)
            except json.JSONDecodeError:
                output = {'result': result.stdout}

            response = {
                'success': result.returncode == 0,
                'exit_code': result.returncode,
                'result': output.get('result', result.stdout),
                'session_id': output.get('session_id'),
                'num_turns': output.get('num_turns', 0),
                'total_cost_usd': output.get('total_cost_usd'),
                'stderr': result.stderr if result.stderr else None
            }

            self.send_json(200, response)

        except subprocess.TimeoutExpired:
            self.send_json(408, {'error': f'Task timed out after {TIMEOUT}s'})
        except Exception as e:
            self.send_json(500, {'error': str(e)})

    def handle_create_session(self, data: dict):
        """Create a new session."""
        session_id = str(uuid.uuid4())
        workspace = data.get('workspace', WORKSPACE)

        sessions[session_id] = {
            'id': session_id,
            'status': 'active',
            'workspace': workspace,
            'messages': [],
            'metadata': data.get('metadata', {})
        }

        self.send_json(201, sessions[session_id])

    def handle_session_message(self, session_id: str, data: dict):
        """Send message to existing session."""
        if os.environ.get('CLAUDE_CODE_NO_API_KEY'):
            self.send_json(503, {
                'error': 'No API key configured',
                'message': 'Set ANTHROPIC_API_KEY or CLAUDE_CODE_API_KEY environment variable'
            })
            return

        if session_id not in sessions:
            self.send_json(404, {'error': 'Session not found'})
            return

        message = data.get('message', data.get('prompt', ''))
        if not message:
            self.send_json(400, {'error': 'No message provided'})
            return

        # Safety check
        is_safe, safety_reason = check_task_safety(message)
        if not is_safe:
            print(f"[SAFETY] Blocked dangerous message: {safety_reason}")
            self.send_json(403, {
                'error': 'Message blocked by safety guardrails',
                'reason': safety_reason,
            })
            return

        session = sessions[session_id]
        session['messages'].append({'role': 'user', 'content': message})

        # Execute with --continue if we have a Claude session ID
        claude_session = session.get('claude_session_id')

        cmd = ['claude', '-p', message, '--output-format', 'json']
        if claude_session:
            cmd.extend(['--resume', claude_session])

        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=TIMEOUT,
                cwd=session['workspace'],
                env={**os.environ, 'CLAUDE_CODE_USE_OAUTH': '0'}
            )

            try:
                output = json.loads(result.stdout)
            except json.JSONDecodeError:
                output = {'result': result.stdout}

            # Store Claude's session ID for continuation
            if output.get('session_id'):
                session['claude_session_id'] = output.get('session_id')

            session['messages'].append({'role': 'assistant', 'content': output.get('result', result.stdout)})

            self.send_json(200, {
                'success': result.returncode == 0,
                'result': output.get('result', result.stdout),
                'session_id': session_id,
                'claude_session_id': session.get('claude_session_id'),
                'messages': session['messages']
            })

        except subprocess.TimeoutExpired:
            self.send_json(408, {'error': f'Message timed out after {TIMEOUT}s'})
        except Exception as e:
            self.send_json(500, {'error': str(e)})

    def handle_continue(self, session_id: str, data: dict):
        """Continue a conversation in a session."""
        self.handle_session_message(session_id, data)

def run_server():
    write_status('running', f'HTTP server listening on port {PORT}')
    server = HTTPServer(('0.0.0.0', PORT), ClaudeCodeHandler)
    print(f'Claude Code HTTP Server running on port {PORT}')
    server.serve_forever()

if __name__ == '__main__':
    run_server()
PYTHON_SERVER
}

################################################################################
# Run as MCP server (stdio)
################################################################################
run_mcp() {
    log_info "Starting Claude Code MCP Server (stdio mode)..."
    write_status "running" "MCP server active"
    exec claude mcp serve
}

################################################################################
# Execute single task
################################################################################
run_execute() {
    local task="$1"
    if [ -z "$task" ]; then
        log_error "No task provided"
        exit 1
    fi

    log_info "Executing task: $task"
    write_status "executing" "Running task"

    claude -p "$task" \
        --output-format json \
        --max-turns "${CLAUDE_CODE_MAX_TURNS:-25}" \
        --allowedTools "Read,Write,Edit,Bash,Glob,Grep,WebSearch,WebFetch"
}

################################################################################
# Main
################################################################################
main() {
    log_info "Claude Code Container starting..."

    # Configure environment
    validate_api_key
    configure_git
    configure_ssh

    # Check Claude Code installation
    if ! command -v claude &> /dev/null; then
        log_error "Claude Code CLI not found"
        exit 1
    fi

    VERSION=$(claude --version 2>/dev/null || echo "unknown")
    log_info "Claude Code version: $VERSION"

    # Handle mode
    MODE="${1:-serve}"
    shift || true

    case "$MODE" in
        serve)
            run_server
            ;;
        mcp)
            run_mcp
            ;;
        execute)
            run_execute "$@"
            ;;
        shell)
            log_info "Starting interactive shell..."
            write_status "shell" "Interactive shell active"
            exec /bin/bash
            ;;
        *)
            log_error "Unknown mode: $MODE"
            log_info "Available modes: serve, mcp, execute, shell"
            exit 1
            ;;
    esac
}

main "$@"
