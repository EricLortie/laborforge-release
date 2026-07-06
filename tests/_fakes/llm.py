"""
Scriptable fake LLM for LaborForge tests.

The LaborForge LLM stack is:

    get_llm_client(provider, cfg, ecosystem_id, agent_id) -> BaseLLMClient
                                  │
                                  └── .to_langchain_model(model, temperature, ...) -> BaseChatModel
                                                                                            │
                                              LangGraph and the executor consume this model
                                              via .invoke / .ainvoke / .astream

Real provider clients (OpenAI, Anthropic, OpenRouter, etc.) all derive from
``modules.providers.base.BaseLLMClient`` and hand back a LangChain
``BaseChatModel`` for graph integration.

This module provides:

  - :class:`FakeChatModel` — a LangChain ``BaseChatModel`` that returns
    pre-scripted responses, supports streaming, tool calls, finish reasons,
    and mid-stream errors. Each call records the input messages so tests
    can assert on what the agent actually sent.

  - :class:`FakeLLMClient` — a minimal :class:`BaseLLMClient` subclass that
    returns a :class:`FakeChatModel` from ``to_langchain_model``. Non-LLM
    abstract methods (``list_models``, ``get_model_metadata``,
    ``embeddings``) are stubbed enough to keep type checkers and consumers
    happy without doing real work.

  - :func:`patch_llm_client_factory` — monkeypatch helper that swaps
    ``modules.providers.factory.get_llm_client`` to return a given
    :class:`FakeLLMClient`. Use this when the code under test calls the
    factory directly.

  - :func:`fake_llm` — pytest fixture exposing the helper as a one-liner.

Design notes:

  - The fake is **scripted, not generative**. Each ``.invoke()`` /
    ``.ainvoke()`` consumes one response from the script queue. Tests that
    need different responses across turns push multiple ``FakeResponse``s.

  - When the script is empty, the fake raises a clear error rather than
    falling back to a generic echo. This keeps test failures legible —
    "you scripted 1 response but the agent made 2 calls" instead of
    "assertion failed on echo content".

  - Tool calls are first-class: a ``FakeResponse`` may carry ``tool_calls``
    and an empty ``content``. The fake renders these into the LangChain
    ``AIMessage(content=..., tool_calls=[...])`` shape the graph expects.

  - Mid-stream errors are scripted by setting ``raises`` on a ``FakeResponse``.
    Useful for testing the executor's retry / circuit-breaker paths without
    needing a real provider to misbehave.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Dict, Iterator, List, Optional

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    HumanMessage,
    SystemMessage,
)
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult

from modules.providers.base import BaseLLMClient


# ---------------------------------------------------------------------------
# Scripted response shape
# ---------------------------------------------------------------------------


@dataclass
class FakeResponse:
    """A single scripted response from the fake LLM.

    Use ``content`` for plain text replies. Use ``tool_calls`` for function /
    tool-calling shapes — each entry is a ``{"name": str, "args": dict,
    "id": str}`` dict in the format LangChain expects on ``AIMessage``. Use
    ``chunks`` to script streaming behaviour explicitly; if omitted, streaming
    consumers receive ``content`` as a single chunk.

    ``raises`` causes the fake to raise the given exception INSTEAD of
    returning this response. For streaming, set ``raise_after_chunk`` to
    raise mid-stream (after N chunks have been yielded).

    ``finish_reason`` is informational only — the LangChain shape uses
    response_metadata to convey this, and the executor inspects it when
    deciding whether to retry.
    """

    content: str = ""
    tool_calls: List[Dict[str, Any]] = field(default_factory=list)
    chunks: Optional[List[str]] = None
    finish_reason: str = "stop"
    raises: Optional[BaseException] = None
    raise_after_chunk: Optional[int] = None
    # Extra metadata to expose via response_metadata, e.g. token usage.
    response_metadata: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def text(cls, content: str, **kwargs) -> "FakeResponse":
        """Shorthand: plain text response."""
        return cls(content=content, **kwargs)

    @classmethod
    def tool_call(
        cls,
        name: str,
        args: Dict[str, Any],
        *,
        call_id: str = "call_fake_001",
        **kwargs,
    ) -> "FakeResponse":
        """Shorthand: single tool call."""
        return cls(
            content="",
            tool_calls=[{"name": name, "args": args, "id": call_id}],
            finish_reason="tool_calls",
            **kwargs,
        )

    @classmethod
    def error(cls, exc: BaseException) -> "FakeResponse":
        """Shorthand: raise an exception on invocation."""
        return cls(raises=exc)


@dataclass
class FakeInvocation:
    """Record of a single call into the fake LLM."""

    messages: List[BaseMessage]
    streaming: bool
    kwargs: Dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# LangChain BaseChatModel implementation
# ---------------------------------------------------------------------------


class FakeChatModel(BaseChatModel):
    """A LangChain BaseChatModel that yields scripted responses.

    Use ``script(...)`` to load responses, or pass them via the
    :class:`FakeLLMClient` constructor. The model consumes one response per
    invocation (sync or async, streaming or not). Empty queue raises
    ``RuntimeError`` so tests fail loudly rather than silently echoing.
    """

    # BaseChatModel uses pydantic — declare fields it doesn't already know.
    # We use object.__setattr__ in __init__ to bypass pydantic validation
    # because list/queue/state types don't round-trip cleanly otherwise.

    class Config:
        arbitrary_types_allowed = True
        # Allow extra so pydantic doesn't reject our state attributes.
        extra = "allow"

    def __init__(self, responses: Optional[List[FakeResponse]] = None, **kwargs):
        super().__init__(**kwargs)
        object.__setattr__(self, "_queue", list(responses or []))
        object.__setattr__(self, "_invocations", [])

    # ------------------------------------------------------------------
    # Public scripting API
    # ------------------------------------------------------------------

    def script(self, *responses: FakeResponse) -> "FakeChatModel":
        """Append responses to the queue. Returns self for chaining."""
        self._queue.extend(responses)
        return self

    def script_text(self, *texts: str) -> "FakeChatModel":
        """Append plain-text responses (shorthand)."""
        self._queue.extend(FakeResponse.text(t) for t in texts)
        return self

    @property
    def invocations(self) -> List[FakeInvocation]:
        """Calls made into this model, in order."""
        return list(self._invocations)

    @property
    def queued(self) -> int:
        """Number of responses still queued to be consumed."""
        return len(self._queue)

    def reset(self) -> None:
        """Clear queue and invocation history."""
        self._queue.clear()
        self._invocations.clear()

    # ------------------------------------------------------------------
    # BaseChatModel hooks
    # ------------------------------------------------------------------

    @property
    def _llm_type(self) -> str:
        return "fake-laborforge"

    def _pop_response(self) -> FakeResponse:
        if not self._queue:
            raise RuntimeError(
                "FakeChatModel exhausted: the agent made more LLM calls than "
                "were scripted. Add more FakeResponse entries to the queue, "
                "or assert on .invocations to see what was called."
            )
        return self._queue.pop(0)

    def _to_ai_message(self, response: FakeResponse) -> AIMessage:
        metadata = {
            "finish_reason": response.finish_reason,
            **response.response_metadata,
        }
        return AIMessage(
            content=response.content,
            tool_calls=list(response.tool_calls),
            response_metadata=metadata,
        )

    def _generate(
        self,
        messages: List[BaseMessage],
        stop: Optional[List[str]] = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        self._invocations.append(
            FakeInvocation(messages=list(messages), streaming=False, kwargs=dict(kwargs))
        )
        response = self._pop_response()
        if response.raises is not None:
            raise response.raises
        ai_msg = self._to_ai_message(response)
        return ChatResult(generations=[ChatGeneration(message=ai_msg)])

    async def _agenerate(
        self,
        messages: List[BaseMessage],
        stop: Optional[List[str]] = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        # Reuse sync path — no real async work to do.
        return self._generate(messages, stop=stop, run_manager=run_manager, **kwargs)

    def _stream(
        self,
        messages: List[BaseMessage],
        stop: Optional[List[str]] = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> Iterator[ChatGenerationChunk]:
        self._invocations.append(
            FakeInvocation(messages=list(messages), streaming=True, kwargs=dict(kwargs))
        )
        response = self._pop_response()
        if response.raises is not None:
            raise response.raises

        chunks = response.chunks if response.chunks is not None else [response.content]
        for i, chunk in enumerate(chunks):
            if (
                response.raise_after_chunk is not None
                and i >= response.raise_after_chunk
            ):
                # raise_after_chunk=N: yielded N chunks already, raise now.
                raise RuntimeError(
                    f"FakeChatModel mid-stream error after {i} chunk(s)"
                )
            yield ChatGenerationChunk(message=AIMessageChunk(content=chunk))

        # Final chunk carries tool_calls + finish_reason when scripted.
        if response.tool_calls or response.response_metadata or response.finish_reason != "stop":
            yield ChatGenerationChunk(
                message=AIMessageChunk(
                    content="",
                    tool_calls=list(response.tool_calls),
                    response_metadata={
                        "finish_reason": response.finish_reason,
                        **response.response_metadata,
                    },
                )
            )

    async def _astream(
        self,
        messages: List[BaseMessage],
        stop: Optional[List[str]] = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> AsyncIterator[ChatGenerationChunk]:
        for chunk in self._stream(messages, stop=stop, run_manager=run_manager, **kwargs):
            yield chunk


# ---------------------------------------------------------------------------
# BaseLLMClient implementation
# ---------------------------------------------------------------------------


class FakeLLMClient(BaseLLMClient):
    """A BaseLLMClient that wraps a FakeChatModel.

    Use this when the code under test goes through ``get_llm_client(...)``.
    For tests that only need the LangChain side, instantiate
    :class:`FakeChatModel` directly.
    """

    def __init__(self, responses: Optional[List[FakeResponse]] = None):
        self.chat_model = FakeChatModel(responses)

    # Forwarded scripting API for convenience.

    def script(self, *responses: FakeResponse) -> "FakeLLMClient":
        self.chat_model.script(*responses)
        return self

    def script_text(self, *texts: str) -> "FakeLLMClient":
        self.chat_model.script_text(*texts)
        return self

    @property
    def invocations(self) -> List[FakeInvocation]:
        return self.chat_model.invocations

    @property
    def queued(self) -> int:
        return self.chat_model.queued

    def reset(self) -> None:
        self.chat_model.reset()

    # BaseLLMClient abstract surface — stubbed to "enough to not raise".

    def list_models(self) -> List[Dict[str, Any]]:
        return [{"name": "fake-model", "display_name": "FakeLLM"}]

    def get_model_metadata(self, model_name: str) -> Dict[str, Any]:
        return {"name": model_name, "context_window": 8192}

    def chat(self, messages: List[Dict[str, str]]) -> str:
        """Sync flat-message chat, used by code paths that bypass LangChain.

        Returns the next scripted response's content (or empty string if a
        tool-call-only response is next). Tool calls are NOT returned via
        this path — code that needs them must go through the LangChain model.
        """
        # Re-use the LangChain pop but convert flat messages to BaseMessage.
        base_messages: List[BaseMessage] = []
        for m in messages:
            role = m.get("role")
            content = m.get("content", "")
            if role == "system":
                base_messages.append(SystemMessage(content=content))
            elif role == "assistant":
                base_messages.append(AIMessage(content=content))
            else:
                base_messages.append(HumanMessage(content=content))
        result = self.chat_model._generate(base_messages)
        return result.generations[0].message.content

    def embeddings(self, text: str) -> List[float]:
        # Deterministic, non-empty, fixed-dimension vector. Real fake-embedding
        # tests should use a dedicated embedding fake; this is just enough to
        # satisfy the abstract.
        return [0.0] * 384

    def to_langchain_model(self, **kwargs) -> BaseChatModel:
        # kwargs (model, temperature, etc.) are recorded into invocations
        # via the LangChain layer, not here — this just returns the model.
        return self.chat_model


# ---------------------------------------------------------------------------
# Monkeypatch helpers
# ---------------------------------------------------------------------------


def patch_llm_client_factory(
    monkeypatch,
    client: FakeLLMClient,
    *,
    factory_path: str = "modules.providers.factory.get_llm_client",
) -> FakeLLMClient:
    """Replace ``get_llm_client`` so every caller in this test gets ``client``.

    Returns the client so callers can ``patch_llm_client_factory(mp, client).script(...)``.

    Most graph/executor tests go through ``modules.providers.factory.get_llm_client``.
    Tests that import that function with ``from modules.providers.factory import get_llm_client``
    bind the name at import time — for those, patch the SPECIFIC caller's reference
    too (e.g. ``modules.conversations.graph_factory.get_llm_client``). Pass that path
    as ``factory_path`` or call this twice.
    """
    monkeypatch.setattr(factory_path, lambda *args, **kwargs: client)
    return client


# Pytest fixture form — import from this module if you prefer fixture style.
import pytest  # noqa: E402  (deferred so the module imports cleanly without pytest)


@pytest.fixture
def fake_llm(monkeypatch):
    """Pytest fixture: a FakeLLMClient + factory patch.

    Usage::

        def test_chat(fake_llm):
            fake_llm.script_text("Hi there", "And again")
            # ... trigger code that calls get_llm_client(...).to_langchain_model().invoke([...])
            assert fake_llm.invocations[0].messages[-1].content == "..."

    For finer control, instantiate ``FakeLLMClient`` directly and use
    :func:`patch_llm_client_factory` with a custom ``factory_path``.
    """
    client = FakeLLMClient()
    patch_llm_client_factory(monkeypatch, client)
    # Also patch the graph_factory's already-imported reference so tests that
    # exercise graph_factory.get_llm_client are covered.
    monkeypatch.setattr(
        "modules.conversations.graph_factory.get_llm_client",
        lambda *args, **kwargs: client,
        raising=False,
    )
    return client
