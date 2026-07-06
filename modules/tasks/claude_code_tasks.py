"""Compatibility wrapper for the legacy Claude Code task module."""

from modules.tasks.local_coding_agent_tasks import (
    bootstrap_local_coding_agent_on_startup as bootstrap_claude_code_on_startup,
    bootstrap_local_coding_agent_task as bootstrap_claude_code_task,
    get_local_coding_agent_status_task as get_claude_code_status_task,
    verify_local_coding_agent_token_task as verify_claude_code_token_task,
)
