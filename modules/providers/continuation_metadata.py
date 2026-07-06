"""
Provider continuation metadata helpers.

Reasoning/tool-call models can return opaque assistant-side metadata that must
be sent back during the same tool-call loop. Keep this separate from user-visible
content; it is routing state, not response text.
"""

from __future__ import annotations

from typing import Any, Dict

from langchain_core.messages import AIMessage


CONTINUATION_FIELDS = (
    "reasoning_content",
    "reasoning",
    "thinking_blocks",
    "reasoning_details",
    "encrypted_content",
    "provider_specific_fields",
)


def _get_value(source: Any, key: str) -> Any:
    if source is None:
        return None
    if isinstance(source, dict):
        return source.get(key)
    return getattr(source, key, None)


def _is_present(value: Any) -> bool:
    return value is not None and value != "" and value != [] and value != {}


def extract_continuation_metadata(message: Any) -> Dict[str, Any]:
    """
    Extract provider-specific assistant metadata required for continuation turns.

    LiteLLM and LangChain expose these fields differently across providers:
    some are direct attributes, some live in additional_kwargs, and OpenRouter
    may use provider_specific_fields or a `reasoning` alias.
    """
    metadata: Dict[str, Any] = {}

    additional_kwargs = _get_value(message, "additional_kwargs")
    if isinstance(additional_kwargs, dict):
        for key in CONTINUATION_FIELDS:
            value = additional_kwargs.get(key)
            if _is_present(value):
                metadata[key] = value

    for key in CONTINUATION_FIELDS:
        value = _get_value(message, key)
        if _is_present(value):
            metadata.setdefault(key, value)

    provider_specific = metadata.get("provider_specific_fields")
    if isinstance(provider_specific, dict):
        for key in CONTINUATION_FIELDS:
            value = provider_specific.get(key)
            if _is_present(value):
                metadata.setdefault(key, value)

    # OpenRouter has historically exposed reasoning as `reasoning`, while
    # other LiteLLM paths use `reasoning_content`. Preserve both names so the
    # next request can be serialized by whichever adapter is active.
    if "reasoning" in metadata and "reasoning_content" not in metadata:
        metadata["reasoning_content"] = metadata["reasoning"]
    if "reasoning_content" in metadata and "reasoning" not in metadata:
        metadata["reasoning"] = metadata["reasoning_content"]

    return metadata


def apply_continuation_metadata(message: Any) -> Any:
    """
    Normalize continuation metadata onto AIMessage.additional_kwargs.

    LangGraph will pass the returned AIMessage through the in-memory state for
    the active tool loop. Persisted conversation-history rebuilds intentionally
    do not restore these fields for fresh user turns.
    """
    if not isinstance(message, AIMessage):
        return message

    metadata = extract_continuation_metadata(message)
    if not metadata:
        return message

    existing = dict(getattr(message, "additional_kwargs", None) or {})
    changed = False
    for key, value in metadata.items():
        if key not in existing and _is_present(value):
            existing[key] = value
            changed = True

    if not changed:
        return message

    message.additional_kwargs = existing
    return message
