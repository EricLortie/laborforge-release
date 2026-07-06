"""Unit tests for ``modules.conversations.content_extraction``.

The helper is the canonical reducer for LangChain ``BaseMessage.content``
shapes. It's exercised by the Tier-3 output validator, the streaming
token accumulator, and the persistence save path — all three would
silently drop or corrupt responses if the coercion was wrong.
"""

from langchain_core.messages import AIMessage, HumanMessage

from modules.conversations.content_extraction import (
    coerce_to_text,
    extract_text_and_reasoning,
    normalize_lc_messages_for_litellm,
)


class TestCoerceToTextTrivial:
    def test_none_returns_empty(self):
        assert coerce_to_text(None) == ""

    def test_empty_string_passthrough(self):
        assert coerce_to_text("") == ""

    def test_string_passthrough(self):
        assert coerce_to_text("hello world") == "hello world"


class TestCoerceToTextListBlocks:
    def test_single_anthropic_text_block(self):
        assert coerce_to_text([{"type": "text", "text": "Hello."}]) == "Hello."

    def test_multiple_text_blocks_concatenated(self):
        content = [
            {"type": "text", "text": "Part one. "},
            {"type": "text", "text": "Part two."},
        ]
        assert coerce_to_text(content) == "Part one. Part two."

    def test_string_entries_kept(self):
        assert coerce_to_text(["Hello ", "world"]) == "Hello world"

    def test_mixed_string_and_block_entries(self):
        content = ["Prefix ", {"type": "text", "text": "middle"}, " suffix"]
        assert coerce_to_text(content) == "Prefix middle suffix"

    def test_empty_list_returns_empty_string(self):
        assert coerce_to_text([]) == ""

    def test_tool_use_block_dropped(self):
        # Tool calls go through the dedicated tool path, not the text channel.
        content = [
            {"type": "text", "text": "Looking up. "},
            {"type": "tool_use", "id": "x", "name": "search", "input": {"q": "y"}},
            {"type": "text", "text": "Done."},
        ]
        assert coerce_to_text(content) == "Looking up. Done."

    def test_image_block_dropped_no_base64_leak(self):
        # The whole point: a base64 image URL must never end up in the
        # response string. If this regresses, agent responses will contain
        # multi-MB binary blobs.
        content = [
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,iVBORw0KGgoA" * 1000}},
            {"type": "text", "text": "Cat photo."},
        ]
        assert coerce_to_text(content) == "Cat photo."

    def test_anthropic_image_block_dropped(self):
        content = [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "xxx"}},
            {"type": "text", "text": "Caption."},
        ]
        assert coerce_to_text(content) == "Caption."

    def test_thinking_blocks_excluded_from_visible_text(self):
        # qwen3 / deepseek-r1 / claude-thinking interleave reasoning blocks.
        # The visible response must not contain them — they belong on a
        # separate stream channel.
        content = [
            {"type": "thinking", "thinking": "I should consider the user's intent..."},
            {"type": "text", "text": "The answer is 42."},
        ]
        assert coerce_to_text(content) == "The answer is 42."

    def test_redacted_thinking_excluded(self):
        content = [
            {"type": "redacted_thinking", "data": "<encrypted>"},
            {"type": "text", "text": "Sure."},
        ]
        assert coerce_to_text(content) == "Sure."

    def test_unknown_block_type_with_text_field_included(self):
        # New provider block shapes shouldn't silently drop the response —
        # include unknown types if they carry text-shaped fields.
        content = [{"type": "wibble", "text": "still readable"}]
        assert coerce_to_text(content) == "still readable"

    def test_block_with_no_type_but_text_field(self):
        # LiteLLM sometimes normalizes to ``{"text": "..."}`` without a type.
        content = [{"text": "no type here"}]
        assert coerce_to_text(content) == "no type here"

    def test_openai_refusal_block(self):
        # OpenAI refusal — the refusal message IS the response text.
        content = [{"type": "refusal", "refusal": "I cannot help with that."}]
        assert coerce_to_text(content) == "I cannot help with that."

    def test_tool_result_block_dropped(self):
        content = [
            {"type": "tool_result", "tool_use_id": "x", "content": "raw tool output"},
            {"type": "text", "text": "Summary."},
        ]
        assert coerce_to_text(content) == "Summary."

    def test_block_object_with_text_attribute(self):
        # Some LangChain wrappers expose ``.text`` directly.
        class _Block:
            text = "from attr"

        assert coerce_to_text([_Block()]) == "from attr"


class TestCoerceToTextDict:
    def test_dict_with_content_field(self):
        result = coerce_to_text({"content": "from content field"})
        assert "from content field" in result

    def test_dict_with_no_content_field_stringifies(self):
        # No graceful extraction — falls back to ``str()`` in worst case.
        # We just need a string out, not perfection.
        out = coerce_to_text({"random": "key"})
        assert isinstance(out, str)


class TestCoerceToTextOther:
    def test_pydantic_model_dump(self):
        class FakeModel:
            def model_dump(self):
                return {"content": "from pydantic"}

        result = coerce_to_text(FakeModel())
        assert "from pydantic" in result

    def test_integer_falls_back_to_str(self):
        assert coerce_to_text(42) == "42"

    def test_never_raises_on_weird_input(self):
        class Weird:
            def __repr__(self):
                raise RuntimeError("repr exploded")

            def __str__(self):
                return "weird_object"

        # Must return a string, not propagate the exception.
        assert isinstance(coerce_to_text(Weird()), str)


class TestExtractTextAndReasoning:
    def test_string_input_no_reasoning_channel(self):
        text, reasoning = extract_text_and_reasoning("hello")
        assert text == "hello"
        assert reasoning == ""

    def test_list_with_thinking_splits(self):
        content = [
            {"type": "thinking", "thinking": "Let me think..."},
            {"type": "text", "text": "Result."},
        ]
        text, reasoning = extract_text_and_reasoning(content)
        assert text == "Result."
        assert reasoning == "Let me think..."

    def test_list_with_only_text_has_empty_reasoning(self):
        text, reasoning = extract_text_and_reasoning([{"type": "text", "text": "only answer"}])
        assert text == "only answer"
        assert reasoning == ""

    def test_list_with_only_thinking_has_empty_text(self):
        content = [{"type": "thinking", "thinking": "endless rumination"}]
        text, reasoning = extract_text_and_reasoning(content)
        assert text == ""
        assert reasoning == "endless rumination"

    def test_reasoning_aggregates_multiple_blocks(self):
        content = [
            {"type": "thinking", "thinking": "step 1"},
            {"type": "reasoning", "reasoning": "step 2"},
            {"type": "text", "text": "answer"},
        ]
        text, reasoning = extract_text_and_reasoning(content)
        assert text == "answer"
        assert "step 1" in reasoning
        assert "step 2" in reasoning


class TestRegressionScenarios:
    """Scenarios that produced empty responses in prod before this fix."""

    def test_qwen3_reasoning_mode_response(self):
        # qwen3:8b in thinking mode emits a reasoning_content stream and
        # leaves message.content as a list of blocks. Without coercion,
        # the Tier-3 validator regex would explode on the list and the
        # save path would persist ``""``.
        content = [
            {"type": "thinking", "thinking": "User asked about migrations. " * 50},
            {"type": "text", "text": "Use --autogenerate."},
        ]
        result = coerce_to_text(content)
        assert result == "Use --autogenerate."
        assert "thinking" not in result.lower() or len(result) < 30

    def test_anthropic_tool_use_turn_with_text(self):
        # Claude often emits "let me check X" + tool_use + final answer
        # all in one content list. Only the text spans are user-facing.
        content = [
            {"type": "text", "text": "Let me search for that. "},
            {"type": "tool_use", "id": "t1", "name": "search", "input": {"q": "x"}},
            {"type": "text", "text": "Found it: result."},
        ]
        assert coerce_to_text(content) == "Let me search for that. Found it: result."

    def test_vision_request_response_does_not_leak_image(self):
        # If the response somehow round-tripped the image (broken provider),
        # we still must not stringify base64 into the user response.
        content = [
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + "A" * 100000}},
            {"type": "text", "text": "A cat."},
        ]
        result = coerce_to_text(content)
        assert result == "A cat."
        assert "base64" not in result
        assert "AAAA" not in result


class TestNormalizeLcMessagesForLitellm:
    def test_list_content_coerced_to_string(self):
        history = [
            HumanMessage(content="hi"),
            AIMessage(
                content=[
                    {"type": "thinking", "thinking": "internal"},
                    {"type": "text", "text": "pong"},
                ]
            ),
        ]
        normalized = normalize_lc_messages_for_litellm(history)
        assert normalized[0].content == "hi"
        assert normalized[1].content == "pong"

    def test_string_list_content_coerced(self):
        """litellm ollama_chat chokes on list[str] blocks — coerce to str."""
        msg = AIMessage(content=["hello ", "world"])
        normalized = normalize_lc_messages_for_litellm([msg])
        assert normalized[0].content == "hello world"
