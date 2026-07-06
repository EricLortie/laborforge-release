"""
Canonical LLM message-content coercion.

LangChain BaseMessage.content can take many shapes depending on which
provider/transport produced it:
  - a plain ``str`` (most cloud models)
  - a ``list`` of typed content blocks (Anthropic-native tool-use turns,
    OpenAI vision, prompt-cached responses, reasoning-mode models like
    qwen3 that emit thinking + answer in separate blocks)
  - a ``dict`` (LiteLLM raw responses, structured-output payloads)
  - a Pydantic ``BaseModel`` (rare; structured output path handles it elsewhere)

Three callers all expect plain text but historically each rolled its own
extractor:
  1. Tier-3 output security validator (regex-matches against the response)
  2. Persistence into ``Message.content`` (DB ``str`` column)
  3. SSE streaming back to the user

Drift between those three meant a list-shape response would slip past one
extractor and explode the other — typically the security validator,
which would fail with ``TypeError: expected string or bytes-like object,
got 'list'`` and the save path would then treat the response as empty.

This module is the single source of truth. Every code path that needs to
view ``message.content`` as text goes through ``coerce_to_text``.
"""

from __future__ import annotations

import logging
from typing import Any, Iterable, List, Sequence, Tuple

logger = logging.getLogger(__name__)


# Block ``type`` values that render as user-facing text.
_TEXT_BLOCK_TYPES = frozenset({
    "text",            # Anthropic / OpenAI chat-completions / LiteLLM normalized
    "output_text",     # OpenAI Responses API
    "refusal",         # OpenAI refusal — the refusal message itself is text
    "input_text",      # Anthropic user-role text (rare on assistant turns)
    "message",         # Some LiteLLM transports wrap the assistant message
})

# Block ``type`` values that are model-internal reasoning. Those belong on a
# separate stream channel (see ``extract_text_and_reasoning``), never inlined
# into the user-facing response.
_REASONING_BLOCK_TYPES = frozenset({
    "thinking",
    "reasoning",
    "redacted_thinking",
})

# Block ``type`` values we must never inline as text. ``tool_use`` etc. carry
# structured tool-call payloads that go through a different code path;
# ``image`` / ``input_audio`` carry base64 binary that would corrupt the
# response if leaked into a string.
_NON_TEXT_BLOCK_TYPES = frozenset({
    "tool_use",
    "tool_result",
    "tool_calls",
    "image",
    "image_url",
    "input_audio",
    "audio",
    "document",
    "cache_control",
    "server_tool_use",  # Anthropic computer-use stream
})


def _block_text(block: Any) -> Tuple[str, str]:
    """Classify one content block.

    Returns ``(text, kind)`` where ``kind`` is one of ``"text"``,
    ``"reasoning"``, or ``"skip"``.
    """
    if isinstance(block, str):
        return block, "text"

    if isinstance(block, dict):
        block_type = str(block.get("type", "")).lower()

        if block_type in _REASONING_BLOCK_TYPES:
            for key in ("thinking", "reasoning", "text"):
                value = block.get(key)
                if isinstance(value, str):
                    return value, "reasoning"
            return "", "reasoning"

        if block_type in _NON_TEXT_BLOCK_TYPES:
            return "", "skip"

        # Known text types, or unknown type that carries a text-shaped field.
        # We include unknown types so a new provider block shape isn't
        # silently dropped — better to show an extra string than to lose
        # the response.
        for key in ("text", "content", "output_text", "refusal", "message"):
            value = block.get(key)
            if isinstance(value, str) and value:
                if block_type and block_type not in _TEXT_BLOCK_TYPES:
                    logger.debug(
                        "Unknown content block type '%s' with text field; including",
                        block_type,
                    )
                return value, "text"

        return "", "skip"

    # Pydantic-like objects expose ``.text`` directly (some LangChain wrappers).
    block_text = getattr(block, "text", None)
    if isinstance(block_text, str) and block_text:
        return block_text, "text"

    return "", "skip"


def _iter_text_parts(blocks: Iterable[Any]) -> Iterable[str]:
    for block in blocks:
        text, kind = _block_text(block)
        if kind == "text" and text:
            yield text


def coerce_to_text(content: Any) -> str:
    """Reduce any LangChain-shaped message content to a plain string.

    - ``None`` -> ``""``
    - ``str``  -> as-is
    - ``list`` -> text-bearing blocks concatenated; tool_use / image /
      thinking blocks dropped
    - ``dict`` -> delegated to ``json_extractor.extract_conversational_text``
    - Pydantic-like (``model_dump`` / ``dict`` method) -> recurse on
      ``model_dump()`` output
    - anything else -> ``str(content)``

    Never raises. Always returns ``str``.
    """
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(_iter_text_parts(content))
    if isinstance(content, dict):
        try:
            from modules.conversations.json_extractor import extract_conversational_text

            text = extract_conversational_text(content, min_length=1)
            return text or ""
        except Exception:
            return str(content)
    try:
        if hasattr(content, "model_dump"):
            return coerce_to_text(content.model_dump())
        if hasattr(content, "dict") and callable(content.dict):
            return coerce_to_text(content.dict())
    except Exception:
        pass
    return str(content)


def extract_text_and_reasoning(content: Any) -> Tuple[str, str]:
    """Split a list-shape message into ``(visible_text, reasoning_payload)``.

    Reasoning-mode models (qwen3, deepseek-r1, claude-thinking) emit
    interleaved ``thinking`` / ``reasoning`` blocks alongside the actual
    answer. The thinking belongs on a separate SSE channel; this helper
    routes it accordingly.

    For non-list inputs the reasoning channel is empty and visible text is
    just ``coerce_to_text(content)``.
    """
    if not isinstance(content, list):
        return coerce_to_text(content), ""

    text_parts: list[str] = []
    reasoning_parts: list[str] = []
    for block in content:
        text, kind = _block_text(block)
        if not text:
            continue
        if kind == "reasoning":
            reasoning_parts.append(text)
        else:
            text_parts.append(text)
    return "".join(text_parts), "".join(reasoning_parts)


def normalize_lc_messages_for_litellm(messages: Sequence[Any]) -> List[Any]:
    """Coerce list/dict-shaped message content to plain strings before LiteLLM.

    litellm's ollama_chat ``transform_request`` calls
    ``convert_content_list_to_str``, which assumes list content blocks are
    dicts with a ``text`` key. Reasoning-mode turns (qwen3, etc.) can leave
    LangChain ``BaseMessage.content`` as ``list[str]`` or mixed blocks; on the
    next turn that raises ``AttributeError: 'str' object has no attribute
    'get'`` and surfaces as ``[ALL PROVIDERS FAILED]``.

    Safe for cloud providers too — ``coerce_to_text`` preserves visible text
    and drops tool/image blocks that should not be replayed as prose.
    """
    from langchain_core.messages import BaseMessage

    normalized: List[Any] = []
    for msg in messages:
        if not isinstance(msg, BaseMessage):
            normalized.append(msg)
            continue

        content = getattr(msg, "content", None)
        if not isinstance(content, (list, dict)):
            normalized.append(msg)
            continue

        text = coerce_to_text(content)
        try:
            normalized.append(msg.model_copy(update={"content": text}))
        except Exception:
            try:
                normalized.append(type(msg)(content=text))
            except Exception:
                logger.warning(
                    "Could not normalize %s content for litellm; using original",
                    type(msg).__name__,
                )
                normalized.append(msg)
    return normalized
