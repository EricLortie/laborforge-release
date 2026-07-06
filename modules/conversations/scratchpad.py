"""
Scratchpad Management for Agent Working Memory

Implements the scratchpad pattern from LangGraph best practices,
allowing agents to maintain working notes across tool calls and reasoning steps.

Reference: https://github.com/langchain-ai/langgraph/blob/main/docs/docs/tutorials/web-navigation/web_voyager.ipynb
"""

import logging
import re
from typing import Dict, Any
from datetime import datetime
from langchain_core.messages import ToolMessage, AIMessage, SystemMessage

from modules.conversations.extended_state import (
    LaborForgeAgentState,
    get_working_memory,
    create_namespaced_state_update,
    WorkingMemoryState,
)

logger = logging.getLogger(__name__)


def update_scratchpad(state: LaborForgeAgentState) -> Dict[str, Any]:
    """
    Update scratchpad after tool execution or significant reasoning step.

    This function maintains a running log of agent actions and observations,
    enabling the agent to:
    - Track progress across multiple tool calls
    - Reference previous observations
    - Avoid repeating actions
    - Build up multi-step reasoning

    Writes to both namespaced (working_memory.scratchpad) and legacy (scratchpad)
    fields for backward compatibility during migration.

    Args:
        state: Current agent state

    Returns:
        Dict with updated scratchpad (both namespaced and legacy)
    """
    # Get scratchpad from state (prefers namespaced, falls back to legacy)
    working_memory = get_working_memory(state)
    scratchpad = working_memory.get("scratchpad", []) or state.get("scratchpad", [])
    messages = state["messages"]

    # Find the last significant message to log
    last_message = messages[-1] if messages else None

    if not last_message:
        # Return both formats for consistency
        return create_namespaced_state_update(
            working_memory={"scratchpad": scratchpad}
        )

    # Determine step number
    if scratchpad:
        # Extract step number from last scratchpad entry
        last_entry = scratchpad[-1].content
        match = re.match(r"(\d+)\.", last_entry)
        step = int(match.group(1)) + 1 if match else len(scratchpad) + 1
    else:
        step = 1

    # Create scratchpad entry based on message type
    entry = None

    if isinstance(last_message, ToolMessage):
        # Tool execution result
        tool_name = last_message.name or "unknown_tool"
        content_preview = _truncate_content(last_message.content, 150)

        entry = f"{step}. Tool: {tool_name}\n   Result: {content_preview}"

        logger.debug(f"Scratchpad: Added tool result for {tool_name} (step {step})")

    elif isinstance(last_message, AIMessage):
        # AI reasoning or response
        # Only add to scratchpad if the message has tool calls (reasoning before tool use)
        if hasattr(last_message, 'tool_calls') and last_message.tool_calls:
            tool_names = [tc.get('name', 'unknown') for tc in last_message.tool_calls]
            entry = f"{step}. Planning: Will use tools: {', '.join(tool_names)}"

            logger.debug(f"Scratchpad: Added reasoning about tools (step {step})")

    # Add entry to scratchpad if we created one
    if entry:
        updated_scratchpad = scratchpad + [SystemMessage(content=entry)]
        # Return both namespaced and legacy fields
        return create_namespaced_state_update(
            working_memory={"scratchpad": updated_scratchpad}
        )

    # Return both formats for consistency
    return create_namespaced_state_update(
        working_memory={"scratchpad": scratchpad}
    )


def clear_scratchpad(state: LaborForgeAgentState) -> Dict[str, Any]:
    """
    Clear the scratchpad (for starting fresh tasks).

    Writes to both namespaced and legacy fields for backward compatibility.

    Args:
        state: Current agent state

    Returns:
        Dict with empty scratchpad (both namespaced and legacy)
    """
    logger.info("Scratchpad: Cleared")
    return create_namespaced_state_update(
        working_memory={"scratchpad": []}
    )


def add_scratchpad_note(
    state: LaborForgeAgentState,
    note: str,
    note_type: str = "observation"
) -> Dict[str, Any]:
    """
    Manually add a note to the scratchpad.

    Useful for:
    - Recording important observations
    - Marking milestones
    - Adding context from external sources

    Writes to both namespaced and legacy fields for backward compatibility.

    Args:
        state: Current agent state
        note: Note content
        note_type: Type of note (observation, milestone, context)

    Returns:
        Dict with updated scratchpad (both namespaced and legacy)
    """
    # Get scratchpad from state (prefers namespaced, falls back to legacy)
    working_memory = get_working_memory(state)
    scratchpad = working_memory.get("scratchpad", []) or state.get("scratchpad", [])

    # Determine step number
    step = len(scratchpad) + 1

    # Format note with type indicator
    formatted_note = f"{step}. [{note_type.upper()}] {note}"

    updated_scratchpad = scratchpad + [SystemMessage(content=formatted_note)]

    logger.debug(f"Scratchpad: Added manual note (step {step}, type: {note_type})")

    return create_namespaced_state_update(
        working_memory={"scratchpad": updated_scratchpad}
    )


def get_scratchpad_summary(state: LaborForgeAgentState) -> str:
    """
    Get a summary of scratchpad contents.

    Useful for:
    - Including in prompts
    - Debugging
    - Logging

    Reads from namespaced structure when available, falls back to legacy.

    Args:
        state: Current agent state

    Returns:
        Formatted scratchpad summary
    """
    # Get scratchpad from state (prefers namespaced, falls back to legacy)
    working_memory = get_working_memory(state)
    scratchpad = working_memory.get("scratchpad", []) or state.get("scratchpad", [])

    if not scratchpad:
        return "Scratchpad is empty (no steps taken yet)"

    summary = f"Scratchpad ({len(scratchpad)} steps):\n"
    for msg in scratchpad:
        summary += f"  {msg.content}\n"

    return summary


def _truncate_content(content: str, max_length: int = 150) -> str:
    """
    Truncate content for scratchpad display.
    
    Args:
        content: Content to truncate
        max_length: Maximum length
    
    Returns:
        Truncated content with ellipsis if needed
    """
    if not content:
        return "(empty)"
    
    # Remove excessive whitespace
    content = " ".join(content.split())
    
    if len(content) <= max_length:
        return content
    
    return content[:max_length] + "..."


# Tool for agents to explicitly add notes to scratchpad
def create_scratchpad_tool():
    """
    Create a tool that agents can use to add notes to their scratchpad.
    
    Returns:
        LangChain tool for scratchpad note-taking
    """
    from langchain_core.tools import tool
    from langgraph.prebuilt import InjectedState
    from typing import Annotated
    
    @tool
    def add_note_to_scratchpad(
        note: str,
        state: Annotated[LaborForgeAgentState, InjectedState]
    ) -> str:
        """
        Add an important observation or note to your working memory.
        
        Use this to remember key findings, track your progress, or note
        things you'll need for later steps.
        
        Args:
            note: The observation or note to remember
        
        Returns:
            Confirmation message
        """
        result = add_scratchpad_note(state, note, note_type="note")
        step_count = len(result["scratchpad"])
        return f"Added to working memory (step {step_count}): {note[:50]}..."
    
    return add_note_to_scratchpad

