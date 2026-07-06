"""Native structured-output capability detection for LaborForge providers.

This module is intentionally narrow: it answers two questions the chat
graph builder asks every turn:

1. ``supports_native_json_mode(provider, model)`` — does this (provider,
   model) pair accept native JSON / JSON-schema enforcement at the API
   layer? When True, the graph builder strips the prose JSON instructions
   from the system prompt and binds a native ``response_format`` kwarg
   instead.
2. ``resolve_native_response_format(provider, model, schema)`` — return
   the actual kwarg dict to pass to the LangChain model's ``.bind(...)``
   or ``.bind_tools(...)`` call. Returns None when native mode isn't
   applicable for this provider; the caller falls back to prose.

The chat path in ``modules.conversations.graph_factory`` calls
``llm.bind_tools(active_tools, response_format=...)`` (with tools) and
``llm.bind(response_format=...)`` (without tools) directly, using the
dict returned by ``resolve_native_response_format``. There is no wrapper
class layer — that's a deliberate design choice. An earlier wrapper
factory (``get_structured_llm`` + ToolCallingWrapper / JsonConstrainedWrapper
/ PlainTextFallback / JSONFallbackWrapper) was about a thousand lines of
code that the live graph never invoked; it was deleted in the same
change that wrote this docstring.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional, Type

from pydantic import BaseModel

logger = logging.getLogger(__name__)


# Providers with native structured output support (via function calling
# or response_format). Used by supports_native_json_mode below as a
# coarse pre-filter; the per-model check inside that function is more
# authoritative.
NATIVE_STRUCTURED_OUTPUT_PROVIDERS = {
    "openai",
    "anthropic",
    "openrouter",  # Proxies OpenAI/Anthropic/Gemini/Mistral
    "gemini",
    "mistral",
}


# ----------------------------------------------------------------------------
# Capability check
# ----------------------------------------------------------------------------


def supports_native_json_mode(provider: Optional[str], model: Optional[str]) -> bool:
    """Return True when this (provider, model) pair supports native JSON /
    JSON-schema enforcement at the API layer.

    When True, callers can set ``include_structured_output=False`` on the
    prompt builder (stripping ~60 lines of prose JSON instructions) and
    instead pass ``response_format`` / ``response_mime_type`` on the LLM
    call.

    This is a conservative allow-list rather than a block-list — unknown
    (provider, model) pairs return False so the existing prose fallback
    keeps working.
    """
    if not provider or not model:
        return False

    p = provider.lower()
    m = model.lower()

    # Local models — always prose fallback. They tend to hallucinate schema
    # fields or output raw JSON even when asked for text.
    if p in {"ollama", "huggingface"}:
        return False

    # OpenAI — modern function-calling / structured-output models only
    if p == "openai":
        return any(tag in m for tag in (
            "gpt-4o", "gpt-4-turbo", "gpt-4.1",
            "gpt-5", "gpt-5-mini", "gpt-5-nano",
            "o1", "o3", "o4",
        ))

    # Anthropic — modern Claude models with reliable tool-calling mode
    if p == "anthropic":
        return any(tag in m for tag in (
            "claude-3-5", "claude-3.5",
            "claude-3-7", "claude-3.7",
            "claude-4", "claude-opus-4", "claude-sonnet-4", "claude-haiku-4",
        ))

    # Google / Gemini — 1.5+ supports response_mime_type; 2.x supports schema
    if p in {"gemini", "google"}:
        return any(tag in m for tag in (
            "gemini-1.5", "gemini-2", "gemma-2", "gemma-3", "gemma-4",
        ))

    # OpenRouter — proxies other providers. Check the model slug.
    if p == "openrouter":
        # Model slugs look like "google/gemini-2.5-flash", "openai/gpt-5-mini",
        # "anthropic/claude-sonnet-4-5", etc.
        if m.startswith("openai/"):
            return any(tag in m for tag in (
                "gpt-4o", "gpt-4-turbo", "gpt-4.1",
                "gpt-5", "o1", "o3", "o4",
            ))
        if m.startswith("anthropic/"):
            return "claude-" in m and any(
                v in m for v in ("3-5", "3.5", "3-7", "3.7", "4", "opus", "sonnet", "haiku")
            )
        if m.startswith(("google/", "gemini/")):
            return any(tag in m for tag in ("gemini-1.5", "gemini-2", "gemma"))
        if m.startswith("mistralai/"):
            return any(tag in m for tag in ("mistral-large", "mistral-medium"))
        return False

    # Mistral direct
    if p == "mistral":
        return any(tag in m for tag in ("mistral-large", "mistral-medium"))

    return False


# ----------------------------------------------------------------------------
# Native response_format resolver
# ----------------------------------------------------------------------------


def resolve_native_response_format(
    provider: Optional[str],
    model: Optional[str],
    schema: Optional[Type[BaseModel]],
) -> Optional[Dict[str, Any]]:
    """Return the kwarg dict to bind to the LLM for native JSON/schema mode.

    Pass the returned dict as ``response_format=...`` (for OpenAI-compat
    providers) or equivalent into ``bind_tools(tools, **kwargs)``. Returns
    None when native mode is not applicable for this (provider, model)
    pair — callers should fall back to the prose schema in that case.

    Strategy per provider (conservative):

    - ``openai`` direct, ``openrouter/openai/*`` — ``json_schema`` mode
      with ``strict=False`` so Pydantic's ``Dict[str, Any]`` + Optional
      fields work without surgery. Schema is Pydantic's
      ``model_json_schema()``.
    - ``anthropic`` direct — Anthropic enforces schemas via tool-calling;
      the platform already passes tools, so we return None here and
      rely on the model following the prose (which stays shorter than
      CuratorResponse's 60-line inline spec thanks to Pydantic-backed
      pointers). Future work can register the schema as a dedicated
      ``respond_with_schema`` tool.
    - ``gemini`` direct — returns a ``generation_config``-shaped dict;
      callers need to bind it via the appropriate LangChain kwarg.
    - ``openrouter`` with non-OpenAI backends — returns the looser
      ``json_object`` mode. The LLM will emit valid JSON but the exact
      shape is guided by the prompt. Still a reliability win over
      free-form text.
    """
    if not provider or not model or not schema:
        return None

    p = provider.lower()
    m = model.lower()

    # OpenAI direct
    if p == "openai":
        return {
            "type": "json_schema",
            "json_schema": {
                "name": schema.__name__,
                "schema": schema.model_json_schema(),
                "strict": False,
            },
        }

    # OpenRouter — translates ``response_format`` to the underlying
    # provider's mechanism. Modern OpenAI, Anthropic, and Gemini backends
    # all support json_schema through OpenRouter, so we prefer schema
    # mode; fall back to the looser json_object for backends that only
    # support that.
    if p == "openrouter":
        if supports_native_json_mode(provider, model):
            # Mistral backends on OpenRouter don't reliably accept
            # json_schema at the proxy layer — use json_object for those.
            if m.startswith("mistralai/"):
                return {"type": "json_object"}
            return {
                "type": "json_schema",
                "json_schema": {
                    "name": schema.__name__,
                    "schema": schema.model_json_schema(),
                    "strict": False,
                },
            }
        return None

    # Gemini direct — uses ``generation_config`` not ``response_format``.
    # Return a distinctly-shaped dict so callers can detect and route to
    # the right kwarg.
    if p in {"gemini", "google"}:
        return {
            "_kind": "gemini_generation_config",
            "response_mime_type": "application/json",
        }

    # Anthropic direct — schemas go through tool calling, not a
    # response_format kwarg. Let the caller fall back to prose.
    if p == "anthropic":
        return None

    return None
