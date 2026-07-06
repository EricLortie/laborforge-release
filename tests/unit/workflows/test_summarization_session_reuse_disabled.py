"""Source-contract tests pinning the fix for the runaway-conversation
bug that took the Summarizer offline on 2026-05-16.

Background:
    `document-summarization.yaml` and `conversation-analysis.yaml`
    previously called `get_or_create_summarization_session` and passed
    the returned conversation id to `AgentCallNode` as
    `reuse_conversation_id`. The intent was to "reduce conversation
    spam" by sharing one Summarizer conversation per ecosystem across
    runs within a 30-minute idle window.

    Reality: AgentCallNode appends a fresh `Summarize this document...`
    system message to the reused conversation on each run, and the LLM
    receives the full message history every turn. After ~30 minutes of
    activity the conversation accumulated 200+ unrelated system
    prompts. The Summarizer's payload grew large enough that the model
    emitted duplicate tool calls + orphan tool_call_ids, and every
    provider (OpenAI direct via OpenRouter; deepseek-v4 via AtlasCloud)
    rejected the malformed payload with `AllProvidersFailedError`.
    Five Summarizer session conversations bloated to 75-445 messages.

    The fix removed `reuse_conversation_id` from both workflows AND
    added a hard guard in `AgentCallNode` that refuses to reuse any
    conversation with >20 existing messages, falling through to a
    fresh conversation and logging an error.

    These tests pin both the workflow shape (no session-reuse wiring)
    AND the code guard so a future refactor can't silently re-introduce
    the bug.
"""

from __future__ import annotations

import inspect
from pathlib import Path

import yaml


def _load_workflow(slug: str) -> dict:
    path = Path("imports/packages/platform/system/workflows") / f"{slug}.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


class TestWorkflowsDoNotUseSessionReuse:
    """The two workflows that used to wire `reuse_conversation_id` must
    not do so anymore. If a future change re-introduces it, that change
    must ALSO satisfy the `SummarizationSessionService` re-instate
    criteria — and then come back and explicitly delete this test with
    a reason in the commit."""

    REGRESSION_WORKFLOWS = ("document-summarization", "conversation-analysis")

    def test_no_get_session_node(self):
        """The `get_session` function_call node — whose only purpose was
        to feed `reuse_conversation_id` — must not exist in either
        workflow's reactflow_definition or langgraph_definition."""
        for slug in self.REGRESSION_WORKFLOWS:
            wf = _load_workflow(slug)
            rf_nodes = [n.get("id") for n in wf["reactflow_definition"]["nodes"]]
            lg_nodes = list(wf["langgraph_definition"]["nodes"])
            assert "get_session" not in rf_nodes, (
                f"{slug}.yaml reactflow_definition contains a `get_session` "
                "node. This was removed because the session-reuse path "
                "caused unbounded system-prompt accumulation on the "
                "Summarizer's conversation. See module docstring of "
                "modules/services/summarization_session_service.py for "
                "re-instate criteria."
            )
            assert "get_session" not in lg_nodes, (
                f"{slug}.yaml langgraph_definition contains a `get_session` "
                "node. Same reason as above."
            )

    def test_no_reuse_conversation_id_wiring(self):
        """No `agent_call` node in either workflow may set
        `reuse_conversation_id`. Per-run conversations are the only
        supported shape until the session-reuse path is rebuilt with
        proper compaction."""
        for slug in self.REGRESSION_WORKFLOWS:
            wf = _load_workflow(slug)
            for node in wf["reactflow_definition"]["nodes"]:
                if node.get("type") != "agent_call":
                    continue
                cfg = (node.get("data") or {}).get("config") or {}
                assert "reuse_conversation_id" not in cfg, (
                    f"{slug}.yaml node {node.get('id')!r} sets "
                    "`reuse_conversation_id`. This is the broken path "
                    "that caused the 2026-05-16 Summarizer outage. "
                    "Until SummarizationSessionService's re-instate "
                    "criteria are met, agent_call nodes must run with "
                    "fresh per-run conversations."
                )

    def test_no_session_service_call(self):
        """The session-service function-call must not appear in either
        workflow. If it ever does, the workflow should explicitly
        document why it's safe and link to the compaction layer."""
        needle = "modules.services.summarization_session_service.get_or_create_summarization_session"
        for slug in self.REGRESSION_WORKFLOWS:
            text = (Path("imports/packages/platform/system/workflows") / f"{slug}.yaml").read_text(encoding="utf-8")
            # Note: the explanatory comment block IS allowed to mention
            # the module path (e.g. inside a `# NOTE:` block), so we look
            # for the YAML key-form `function: <path>` which only appears
            # in an actual function_call config.
            assert f"function: {needle}" not in text, (
                f"{slug}.yaml wires {needle} as a function_call. This "
                "module is deprecated for workflow use — see its "
                "docstring for the re-instate criteria."
            )


class TestAgentCallNodeHasReuseGuard:
    """AgentCallNode must refuse to reuse a conversation that has
    accumulated more than a safe number of prior messages. This is the
    backstop if a future workflow change wires `reuse_conversation_id`
    back in without the prerequisite history-compaction layer."""

    def test_max_messages_constant_defined(self):
        """The guard threshold must be a named constant so the policy
        is auditable and changeable in one place."""
        from modules.workflows.nodes import agents

        source = inspect.getsource(agents)
        assert "SESSION_REUSE_MAX_MESSAGES" in source, (
            "AgentCallNode must define a SESSION_REUSE_MAX_MESSAGES "
            "constant. The bug we're guarding against put 75-445 "
            "messages into a single conversation — even 20 is a strong "
            "smell, so the threshold should be low."
        )

    def test_guard_falls_through_to_fresh_create(self):
        """When the threshold is exceeded the guard must NOT raise —
        it must log, drop the reuse reference, and let the existing
        fresh-create path run. Raising would surface to the workflow
        as a hard failure on the workflow's first run after a
        misconfiguration, even though every other workflow execution
        before that point succeeded — confusing failure mode."""
        from modules.workflows.nodes.agents import AgentCallNode

        source = inspect.getsource(AgentCallNode.execute)
        # The guard must reset `conversation = None` so the downstream
        # `if not conversation:` block creates a fresh one.
        assert "conversation = None  # fall through" in source, (
            "AgentCallNode guard must set `conversation = None` to fall "
            "through to fresh-create. Raising would break workflows "
            "that were succeeding right up until the guard tripped."
        )
        # And the error log must include both the threshold and the
        # actual count so operators can see what tripped.
        assert "SESSION_REUSE_MAX_MESSAGES" in source, (
            "Guard error log must include the threshold constant name."
        )
        assert "existing_msg_count" in source, (
            "Guard error log must include the offending message count."
        )


class TestSessionServiceIsDeprecatedForWorkflowUse:
    """The session service module must carry a deprecation note that
    explains what broke AND lists the criteria future engineers need
    to meet before re-wiring it. Without this, the next person to
    notice the module will look at the (still working) code and
    re-instate it."""

    def test_module_docstring_mentions_deprecation(self):
        from modules.services import summarization_session_service

        doc = inspect.getdoc(summarization_session_service) or ""
        assert "DEPRECATED in workflow use" in doc, (
            "Module docstring must mark this service as deprecated for "
            "workflow use. Otherwise the next engineer who reads it "
            "will assume it's the canonical way to share Summarizer "
            "context across runs and re-introduce the bug."
        )

    def test_module_docstring_lists_reinstate_criteria(self):
        from modules.services import summarization_session_service

        doc = inspect.getdoc(summarization_session_service) or ""
        for marker in (
            "compaction",  # the missing prerequisite
            "tool_call",  # the failure mode
            "Re-instate criteria",  # the explicit checklist heading
        ):
            assert marker in doc, (
                f"Module docstring must mention {marker!r} so a future "
                "engineer evaluating re-instate has the full context."
            )
