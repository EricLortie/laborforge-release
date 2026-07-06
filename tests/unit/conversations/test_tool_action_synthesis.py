"""Tool-action synthesis surfaces publish outcomes and never punts to the user.

When the model runs a tool but writes no text, graph_executor synthesizes a
fallback message. For the authoring flow it must surface the durable outcome
(the published Content row, or a held draft) and must NOT emit the old
"didn't provide a summary. Please ask for clarification" punt.
"""
import json

from modules.conversations.graph_executor import ConversationGraphExecutor

synth = ConversationGraphExecutor._synthesize_tool_action_content


def _detail(tool_name, output, status="success"):
    return {"tool_name": tool_name, "status": status, "tool_output": json.dumps(output)}


def test_publish_result_is_surfaced():
    details = [_detail("publish_content", {"status": "success", "content_id": 555, "slug": "the-lights-are-on"})]
    content, _meta = synth(tool_usage_details=details, response_mode="text_required")
    assert "published content #555" in content
    assert "Results:" in content
    assert "ask for clarification" not in content


def test_quality_hold_is_surfaced():
    details = [_detail("author_document_workflow", {"status": "quality_hold", "quality_issues": ["empty content"]})]
    content, _meta = synth(tool_usage_details=details, response_mode="text_required")
    assert "held draft" in content
    assert "ask for clarification" not in content


def test_fallback_message_does_not_punt_to_user():
    # A tool with no parseable result and no text -> honest fallback, no punt.
    details = [_detail("recall_agent_memory", {"status": "success"})]
    content, _meta = synth(tool_usage_details=details, response_mode="text_required")
    assert "ask for clarification" not in content
    assert "didn't provide a summary" not in content
    assert "Tools used: recall_agent_memory" in content


def test_internal_mode_stays_minimal():
    details = [_detail("recall_agent_memory", {"status": "success"})]
    content, _meta = synth(tool_usage_details=details, response_mode="tool_outputs_only")
    assert "Tell me how you'd like to proceed" not in content
    assert "Tools used: recall_agent_memory" in content
