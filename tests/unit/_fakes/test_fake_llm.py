"""Tests for the FakeLLM test fixture itself.

A bug in the fake would silently corrupt every test that depends on it,
so the fake has its own coverage. Run as a normal unit test:

    docker exec laborforge-dev-api-1 pytest tests/unit/_fakes/test_fake_llm.py -v
"""

from __future__ import annotations

import asyncio

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from tests._fakes.llm import (
    FakeChatModel,
    FakeLLMClient,
    FakeResponse,
    patch_llm_client_factory,
)


# ---------------------------------------------------------------------------
# FakeChatModel — LangChain BaseChatModel surface
# ---------------------------------------------------------------------------


class TestFakeChatModelSync:
    def test_invoke_returns_scripted_text(self):
        model = FakeChatModel([FakeResponse.text("hello world")])
        result = model.invoke([HumanMessage(content="hi")])
        assert isinstance(result, AIMessage)
        assert result.content == "hello world"

    def test_invoke_consumes_one_response_per_call(self):
        model = FakeChatModel().script_text("first", "second")
        r1 = model.invoke([HumanMessage(content="a")])
        r2 = model.invoke([HumanMessage(content="b")])
        assert r1.content == "first"
        assert r2.content == "second"
        assert model.queued == 0

    def test_invoke_empty_queue_raises_clearly(self):
        model = FakeChatModel()
        with pytest.raises(RuntimeError, match="exhausted"):
            model.invoke([HumanMessage(content="hi")])

    def test_invoke_tracks_messages(self):
        model = FakeChatModel().script_text("ok")
        model.invoke([SystemMessage(content="sys"), HumanMessage(content="usr")])
        assert len(model.invocations) == 1
        inv = model.invocations[0]
        assert [m.content for m in inv.messages] == ["sys", "usr"]
        assert inv.streaming is False

    def test_invoke_returns_tool_calls(self):
        model = FakeChatModel(
            [FakeResponse.tool_call("search", {"q": "foo"}, call_id="c1")]
        )
        result = model.invoke([HumanMessage(content="find foo")])
        assert result.content == ""
        # LangChain auto-adds {"type": "tool_call"} to dict-form tool_calls.
        # Compare on the fields we set; don't pin the auto-added one.
        assert len(result.tool_calls) == 1
        tc = result.tool_calls[0]
        assert tc["name"] == "search"
        assert tc["args"] == {"q": "foo"}
        assert tc["id"] == "c1"
        assert result.response_metadata["finish_reason"] == "tool_calls"

    def test_invoke_raises_when_scripted(self):
        model = FakeChatModel([FakeResponse.error(ValueError("nope"))])
        with pytest.raises(ValueError, match="nope"):
            model.invoke([HumanMessage(content="hi")])

    def test_finish_reason_propagates_to_response_metadata(self):
        model = FakeChatModel(
            [FakeResponse.text("truncated", finish_reason="length")]
        )
        result = model.invoke([HumanMessage(content="hi")])
        assert result.response_metadata["finish_reason"] == "length"


class TestFakeChatModelAsync:
    def test_ainvoke_returns_scripted_text(self):
        model = FakeChatModel().script_text("async hello")

        async def run():
            return await model.ainvoke([HumanMessage(content="hi")])

        result = asyncio.run(run())
        assert result.content == "async hello"

    def test_astream_yields_chunks(self):
        model = FakeChatModel(
            [FakeResponse(content="hello world", chunks=["he", "llo ", "world"])]
        )

        async def collect():
            chunks = []
            async for chunk in model.astream([HumanMessage(content="hi")]):
                chunks.append(chunk.content)
            return chunks

        chunks = asyncio.run(collect())
        # First three are content; final empty-content chunk carries metadata
        # but only when finish_reason != "stop" or tool_calls/extras present.
        # Default finish_reason="stop" and no tool_calls means no trailing chunk.
        assert chunks == ["he", "llo ", "world"]

    def test_astream_yields_final_chunk_when_tool_calls_present(self):
        model = FakeChatModel(
            [
                FakeResponse(
                    content="partial",
                    chunks=["partial"],
                    tool_calls=[{"name": "t", "args": {}, "id": "1"}],
                    finish_reason="tool_calls",
                )
            ]
        )

        async def collect():
            out = []
            async for chunk in model.astream([HumanMessage(content="hi")]):
                out.append(chunk)
            return out

        chunks = asyncio.run(collect())
        # 1 content chunk + 1 trailing tool_calls/metadata chunk.
        # BaseChatModel.astream extracts AIMessageChunk from ChatGenerationChunk,
        # so we get the chunk directly (no .message accessor).
        assert len(chunks) == 2
        assert chunks[0].content == "partial"
        assert chunks[1].tool_calls[0]["name"] == "t"

    def test_astream_mid_stream_error(self):
        model = FakeChatModel(
            [
                FakeResponse(
                    content="x",
                    chunks=["a", "b", "c", "d"],
                    raise_after_chunk=2,
                )
            ]
        )

        async def collect():
            out = []
            async for chunk in model.astream([HumanMessage(content="hi")]):
                out.append(chunk.content)
            return out

        with pytest.raises(RuntimeError, match="mid-stream"):
            asyncio.run(collect())


# ---------------------------------------------------------------------------
# FakeLLMClient — wraps the chat model
# ---------------------------------------------------------------------------


class TestFakeLLMClient:
    def test_to_langchain_model_returns_the_same_chat_model(self):
        client = FakeLLMClient()
        m1 = client.to_langchain_model()
        m2 = client.to_langchain_model(model="x", temperature=0.5)
        # Same underlying scriptable model; kwargs don't fork instances.
        assert m1 is m2

    def test_script_forwards_to_chat_model(self):
        client = FakeLLMClient()
        client.script_text("one", "two")
        assert client.queued == 2

    def test_chat_method_consumes_scripted_response(self):
        client = FakeLLMClient([FakeResponse.text("flat-message reply")])
        result = client.chat([{"role": "user", "content": "hi"}])
        assert result == "flat-message reply"

    def test_chat_method_records_invocation(self):
        client = FakeLLMClient().script_text("ok")
        client.chat(
            [
                {"role": "system", "content": "sys"},
                {"role": "user", "content": "u1"},
                {"role": "assistant", "content": "a1"},
            ]
        )
        inv = client.invocations[0]
        assert isinstance(inv.messages[0], SystemMessage)
        assert isinstance(inv.messages[1], HumanMessage)
        assert isinstance(inv.messages[2], AIMessage)

    def test_list_models_and_metadata_are_safe_stubs(self):
        client = FakeLLMClient()
        models = client.list_models()
        assert models and "name" in models[0]
        meta = client.get_model_metadata("anything")
        assert meta["name"] == "anything"
        assert meta["context_window"] > 0

    def test_embeddings_returns_fixed_dimension_vector(self):
        client = FakeLLMClient()
        vec = client.embeddings("any text")
        assert len(vec) == 384
        assert all(v == 0.0 for v in vec)


# ---------------------------------------------------------------------------
# patch_llm_client_factory — monkeypatch integration
# ---------------------------------------------------------------------------


class TestPatchHelper:
    def test_replaces_factory_returning_our_client(self, monkeypatch):
        # Import the factory by the same path patch_llm_client_factory targets,
        # not by the inner reference — patching the source module's attribute
        # affects anyone who imports `get_llm_client` AFTER the patch.
        import modules.providers.factory as factory_mod

        client = FakeLLMClient().script_text("patched")
        patch_llm_client_factory(monkeypatch, client)

        returned = factory_mod.get_llm_client(provider="anything", ecosystem_id=1)
        assert returned is client

        # And the chat call routes through our queue:
        result = returned.chat([{"role": "user", "content": "hi"}])
        assert result == "patched"

    def test_returns_the_client_for_chaining(self, monkeypatch):
        client = FakeLLMClient()
        returned = patch_llm_client_factory(monkeypatch, client)
        assert returned is client


# ---------------------------------------------------------------------------
# fake_llm fixture
# ---------------------------------------------------------------------------


class TestFakeLLMFixture:
    def test_fixture_is_a_scriptable_client(self, fake_llm):
        fake_llm.script_text("from fixture")
        # Now anyone calling get_llm_client gets our client.
        import modules.providers.factory as factory_mod

        client = factory_mod.get_llm_client(provider="x", ecosystem_id=1)
        assert client.chat([{"role": "user", "content": "go"}]) == "from fixture"
