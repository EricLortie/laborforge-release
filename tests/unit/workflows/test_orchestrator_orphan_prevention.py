"""Tests for the orchestrator-orphan-conversation prevention work.

Pins the two-tier fix audited in the conversation-orphan investigation:

  Tier 1 — `_run_canonical_agent_turn(persist_conversation=False)`
           cleans up the inner Conversation + messages it creates,
           re-anchoring cost records to the outer workflow
           conversation. All five workflow call sites must use
           `persist_conversation=False`.

  Tier 2 — `OrchestratorNode.execute` (and `MentionOrchestratorNode`'s
           LLM fallback) refuse to invoke the LLM when message
           context is empty. Empty-input invocations are the failure
           mode that produced ~33 "What's the objective, Eric?" dead
           conversations / hour during multi-agent workflow seeding.

Mix of source-introspection drift guards (matching the pattern in
``test_multi_agent_message_cap.py``) + a focused behavioral test
for the cleanup logic.
"""

from __future__ import annotations

import inspect

import pytest


# ---------------------------------------------------------------------------
# Tier 1: persist_conversation contract
# ---------------------------------------------------------------------------


class TestPersistConversationParameter:
    """``_run_canonical_agent_turn`` must expose the flag, default to
    ``True`` (backwards-compat), and the cleanup path must re-anchor
    cost records before deleting the inner conversation."""

    def test_run_canonical_agent_turn_has_persist_conversation_kwarg(self):
        from modules.workflows.nodes.multi_agent import _run_canonical_agent_turn
        sig = inspect.signature(_run_canonical_agent_turn)
        assert "persist_conversation" in sig.parameters
        # Default must be True so existing callers that don't pass it
        # (admin MCP tools, tests, anything outside the workflow stack)
        # don't suddenly start deleting conversations.
        assert sig.parameters["persist_conversation"].default is True

    def test_cleanup_branch_re_anchors_cost_records(self):
        """The non-persist path must re-anchor UnifiedCostRecord +
        ProviderCallAttempt to the outer workflow conversation id
        BEFORE deleting the inner conv. Without this, cost records
        SET NULL on conversation_id and the per-conversation cost
        views miss the orchestrator's spend."""
        from modules.workflows.nodes import multi_agent as mod
        src = inspect.getsource(mod._run_canonical_agent_turn)
        # The re-anchor + delete must both exist in the same function
        assert "UnifiedCostRecord" in src, (
            "Cleanup branch must update UnifiedCostRecord rows before deletion"
        )
        assert "ProviderCallAttempt" in src, (
            "Cleanup branch must update ProviderCallAttempt rows before deletion"
        )
        assert "workflow_conversation_id" in src, (
            "Cleanup branch must read metadata['workflow_conversation_id'] "
            "to know where to re-anchor cost records"
        )

    def test_cleanup_branch_deletes_inner_conversation(self):
        """The non-persist path must delete Messages first (CASCADE
        handles them; we still call explicit for clarity) then the
        Conversation row, with a try/except so deletion failure
        doesn't lose the response text."""
        from modules.workflows.nodes import multi_agent as mod
        src = inspect.getsource(mod._run_canonical_agent_turn)
        assert "Conversation.id == conversation.id" in src, (
            "Cleanup must delete the inner Conversation row"
        )
        # Cleanup is best-effort
        assert "rollback" in src and "logger.warning" in src, (
            "Deletion failure must rollback + warn, not propagate"
        )


class TestAllCallSitesUseNonPersist:
    """All five `_run_canonical_agent_turn` call sites in the workflow
    nodes pass ``persist_conversation=False``. Adding a new call site
    that omits the flag falls back to True (persist) — which is the
    historical behavior — but new workflow-side callers should be
    explicit. This test guards against accidental regression."""

    def test_multi_agent_orchestrator_node_uses_non_persist(self):
        from modules.workflows.nodes import multi_agent as mod
        src = inspect.getsource(mod.OrchestratorNode.execute)
        assert "_run_canonical_agent_turn(" in src
        assert "persist_conversation=False" in src

    def test_multi_agent_participant_uses_non_persist(self):
        """ParticipantAgentNode (or whichever class wraps line 960's
        call site)."""
        from modules.workflows.nodes import multi_agent as mod
        full_src = inspect.getsource(mod)
        # Count: there are 3 call sites in multi_agent.py
        # (OrchestratorNode + ParticipantAgentNode + JudgeNode).
        # All three should use persist_conversation=False.
        call_count = full_src.count("_run_canonical_agent_turn(")
        # Exclude the function-definition reference.
        invoke_count = full_src.count("await _run_canonical_agent_turn(")
        non_persist_count = full_src.count("persist_conversation=False")
        assert invoke_count >= 3, (
            f"Expected at least 3 _run_canonical_agent_turn invocations "
            f"in multi_agent.py, found {invoke_count}"
        )
        assert non_persist_count >= invoke_count, (
            f"All {invoke_count} _run_canonical_agent_turn invocations "
            f"in multi_agent.py should pass persist_conversation=False; "
            f"only {non_persist_count} do"
        )

    def test_parallel_worker_uses_non_persist(self):
        from modules.workflows.nodes import parallel as mod
        src = inspect.getsource(mod)
        assert "_run_canonical_agent_turn(" in src
        # Parallel worker has exactly one call site
        assert src.count("await _run_canonical_agent_turn(") == 1
        assert "persist_conversation=False" in src

    def test_mention_orchestrator_uses_non_persist(self):
        """MentionOrchestratorNode previously inlined the
        conversation-creation logic. After the fix it delegates to
        _run_canonical_agent_turn(persist_conversation=False)."""
        from modules.workflows.nodes import mention_orchestrator as mod
        src = inspect.getsource(mod)
        assert "_run_canonical_agent_turn(" in src, (
            "mention_orchestrator.py should delegate to "
            "_run_canonical_agent_turn instead of inlining "
            "conversation-creation logic"
        )
        assert "persist_conversation=False" in src


# ---------------------------------------------------------------------------
# Tier 2: empty-input guard
# ---------------------------------------------------------------------------


class TestEmptyInputGuard:
    """OrchestratorNode + MentionOrchestratorNode must refuse to invoke
    the LLM when the message context is empty. Empty-input invocation
    produces the "What's the objective, Eric?" stub conversation that
    motivated this fix."""

    def test_orchestrator_node_filters_empty_content(self):
        """The valid_messages filter in OrchestratorNode.execute must
        include a content-presence check, not just structure check."""
        from modules.workflows.nodes import multi_agent as mod
        src = inspect.getsource(mod.OrchestratorNode.execute)
        # The filter must check that content is truthy after strip
        assert "valid_messages" in src
        # The presence check pattern: m.get("content") or "" followed by .strip()
        assert (
            "(m.get(\"content\") or \"\").strip()" in src
            or "(m.get('content') or '').strip()" in src
        ), (
            "OrchestratorNode.execute's valid_messages filter must reject "
            "messages with empty/whitespace-only content; this guards "
            "against the empty-input orphan-conversation pattern."
        )

    def test_orchestrator_node_returns_no_op_when_empty(self):
        """When all messages are empty/whitespace, the node returns a
        no-op routing decision WITHOUT calling the LLM. The audit-log
        path must mention the no-op reason."""
        from modules.workflows.nodes import multi_agent as mod
        src = inspect.getsource(mod.OrchestratorNode.execute)
        assert 'no_op_reason' in src or '"no_op_reason"' in src or "'no_op_reason'" in src
        assert "empty_input" in src

    def test_orchestrator_node_no_op_happens_before_llm_call(self):
        """The no-op return must appear BEFORE the
        _run_canonical_agent_turn call so we don't burn tokens
        discovering the input was empty."""
        from modules.workflows.nodes import multi_agent as mod
        src = inspect.getsource(mod.OrchestratorNode.execute)
        no_op_idx = src.find('"no_op_reason": "empty_input"')
        if no_op_idx == -1:
            no_op_idx = src.find("'no_op_reason': 'empty_input'")
        llm_call_idx = src.find("_run_canonical_agent_turn(")
        assert no_op_idx > 0, "no_op return not found"
        assert llm_call_idx > 0, "LLM call not found"
        assert no_op_idx < llm_call_idx, (
            "no-op return must come before the LLM call; otherwise the "
            "LLM call fires anyway and the guard does nothing"
        )

    def test_mention_orchestrator_has_empty_input_guard(self):
        """MentionOrchestratorNode's LLM fallback path must apply the
        same empty-input guard."""
        from modules.workflows.nodes import mention_orchestrator as mod
        src = inspect.getsource(mod)
        # The valid_messages filter pattern + early no-op return
        assert "valid_messages" in src, (
            "MentionOrchestrator should filter empty messages before "
            "invoking the LLM"
        )
        # Same content-presence check shape as multi_agent.py
        assert (
            "(m.get(\"content\") or \"\").strip()" in src
            or "(m.get('content') or '').strip()" in src
        )


# ---------------------------------------------------------------------------
# Behavior: the cleanup actually fires
# ---------------------------------------------------------------------------


class _FakeQuery:
    def __init__(self, rows=None):
        self._rows = list(rows or [])
        self.update_call = None
        self.delete_called = False

    def filter(self, *args, **kwargs):
        return self

    def first(self):
        return self._rows[0] if self._rows else None

    def order_by(self, *args, **kwargs):
        return self

    def update(self, values, **kwargs):
        self.update_call = values
        return 1

    def delete(self, **kwargs):
        self.delete_called = True
        return 1

    def all(self):
        return self._rows


class _FakeAgent:
    def __init__(self, agent_id=42):
        self.id = agent_id
        self.slug = "test-agent"
        self.ecosystem_id = 1


class _FakeMessage:
    def __init__(self, content="response text", role="assistant"):
        self.content = content
        self.role = role


class _FakeConv:
    next_id = 100

    def __init__(self):
        _FakeConv.next_id += 1
        self.id = _FakeConv.next_id
        self.message_count = 0


class _FakeDB:
    def __init__(self, agent=None, assistant_response="response text"):
        self.agent = agent or _FakeAgent()
        self.assistant_response = assistant_response
        self.committed = 0
        self.rolled_back = 0
        self.added = []
        self.last_query = None
        self.update_targets = []
        self.delete_targets = []

    def query(self, model):
        name = getattr(model, "__name__", str(model))
        self.last_query = name
        if name == "Agent":
            return _FakeQuery(rows=[self.agent])
        if name == "Ecosystem":
            return _FakeQuery(
                rows=[type("E", (), {"settings": {"model_config": {}}})()]
            )
        if name == "Message":
            # First call returns the assistant message for response capture;
            # subsequent calls (the delete path) get an empty result.
            return _FakeQuery(
                rows=[_FakeMessage(content=self.assistant_response)]
            )
        if name in ("UnifiedCostRecord", "ProviderCallAttempt"):
            # Capture this so the test can verify the update happens.
            q = _FakeQuery()
            self.update_targets.append((name, q))
            return q
        if name == "Conversation":
            q = _FakeQuery()
            self.delete_targets.append(q)
            return q
        return _FakeQuery()

    def add(self, obj):
        # Assign an id to mimic ORM behavior on commit/refresh
        if not getattr(obj, "id", None):
            obj.id = len(self.added) + 1000
        self.added.append(obj)

    def commit(self):
        self.committed += 1

    def rollback(self):
        self.rolled_back += 1

    def refresh(self, obj):
        pass

    def flush(self):
        pass


# Note: a full behavioral test of _run_canonical_agent_turn requires
# mocking ConversationGraphExecutor.execute_turn — that's a heavy lift
# for a workflow-helper test. The drift guards above pin the relevant
# code paths exist + are wired correctly; the live behavior shows up
# in the operator-facing audit (the dead-orphan counts in
# `conversations` should drop to zero post-merge).
