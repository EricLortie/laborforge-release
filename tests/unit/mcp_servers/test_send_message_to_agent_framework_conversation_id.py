"""Regression test: send_message_to_agent treats framework-injected
``conversation_id`` as advisory, not authoritative.

The May 2026 substance audit caught a 100%-failure pattern:
Robopsychologist's send_message_to_agent calls were all returning
``Conversation X not found`` — same conversation id repeated across
many recipients. Root cause:

  - The MCP framework auto-injects ``conversation_id`` into every tool
    call from the agent's CURRENT chat context (for telemetry + cost
    attribution).
  - send_message_to_agent interpreted that value as an explicit "use
    this A2A conversation" reference.
  - Robopsychologist's current chat is a user-agent conversation, not
    an agent-agent one — the type filter excluded it, the tool early-
    returned an error, and every DM died silently.

The fix: only treat ``conversation_id`` as authoritative when it
resolves to an agent-agent conversation AND involves both agents.
Otherwise ignore it and fall through to the lookup/create branch.
The framework-injected calling context can't break the tool.

We verify the regression at the source level since the alternative
(spinning up the full MCP framework + DB to exercise the tool) is
heavy for the surface area being pinned, and the tool's logic here
is straightforward enough that a source-level guard catches the
regression cleanly.
"""

from __future__ import annotations

from pathlib import Path


_TARGET = (
    Path(__file__).resolve().parents[3]
    / "modules"
    / "mcp_servers"
    / "collaboration"
    / "server.py"
)


def _read_source() -> str:
    return _TARGET.read_text(encoding="utf-8")


def test_no_longer_early_returns_on_unknown_conversation_id():
    """The previous logic was:

        if conversation_id:
            ... query ...
            if not conversation:
                return {"status": "error", "error": f"Conversation {id} not found"}

    That early-return was the bug — framework-injected calling context
    that wasn't an A2A conversation would fail every call. After the
    fix, the not-found path must fall through to the lookup/create
    branch, not return an error."""
    source = _read_source()

    # Find the send_message_to_agent handler region.
    start = source.find('name="send_message_to_agent"')
    assert start >= 0
    # Bound the search to a reasonable window after the tool name (the
    # handler body).
    end = source.find('@mcp_tool', start + 1)
    body = source[start:end] if end > start else source[start:start + 8000]

    # The exact "Conversation X not found" error string the failing
    # calls returned must no longer appear as an early-return inside
    # this handler.
    assert 'return {"status": "error", "error": f"Conversation {conversation_id} not found"}' not in body, (
        "The bug was an early-return on framework-injected conversation_id "
        "that didn't match the agent-agent type filter. Replacing this "
        "early-return with fall-through is the whole point of the fix."
    )


def test_conversation_id_only_authoritative_when_a2a_pair_matches():
    """The fix's intent: an explicitly-passed conversation_id is honored
    ONLY when it resolves to an agent-agent conversation between the
    two agents in question. Otherwise we fall through to lookup/create.

    We pin this by checking the source has the new gated check:
    `{agent_id, target_agent_id}.issubset(participants)`.
    """
    source = _read_source()
    start = source.find('name="send_message_to_agent"')
    end = source.find('@mcp_tool', start + 1)
    body = source[start:end] if end > start else source[start:start + 8000]

    assert "{agent_id, target_agent_id}.issubset(participants)" in body, (
        "The fix gates the explicit-thread acceptance on the A2A pair "
        "actually matching the conversation's participant set. Without "
        "this guard, the tool accepts the framework-injected calling-"
        "context conversation_id even when it's not between these two "
        "agents — which is the regression we're protecting against."
    )


def test_fallthrough_uses_unconditional_lookup_create_branch():
    """The fix swapped ``else:`` for ``if conversation is None:`` so the
    lookup/create branch runs whether conversation_id was unsupplied
    OR was unusable. Pin the structural change."""
    source = _read_source()
    start = source.find('name="send_message_to_agent"')
    end = source.find('@mcp_tool', start + 1)
    body = source[start:end] if end > start else source[start:start + 8000]

    # The lookup/create section now sits behind "if conversation is None".
    assert "if conversation is None:" in body, (
        "The lookup/create branch must run when the explicit-thread "
        "path didn't find a valid conversation. Without the explicit "
        "None check, an invalid conversation_id leaks past the gate."
    )
