"""
Defensive patch for the litellm 1.81.12 ``ollama_chat`` function-calling bug.

Bug location: ``litellm.llms.ollama.chat.transformation.OllamaChatConfig.transform_response``.
When the request is in JSON mode AND has a ``function_name`` set, the
transformer does:

    function_call = json.loads(response_json_message["content"])
    # ...
    function_call.get("name", litellm_params.get("function_name"))

If ``json.loads`` returns a string (e.g. qwen3:8b answers with
``"sounds good."`` and that string is itself valid JSON for a string
value), the ``.get`` call raises:

    AttributeError: 'str' object has no attribute 'get'

The bug fires whenever a model in JSON mode + tool calling produces a
text-shaped answer instead of an object. We observed it on qwen3:8b's
function-calling onboarding turns — the agent's turn fails, the task
retries 3x with the same error, agent's response shows up as
``[ALL PROVIDERS FAILED]``.

Fix strategy: pre-check the content before letting the upstream code
take the function-call path. If parsing yields a non-dict, drop
``function_name`` from the in-flight ``litellm_params`` so the
upstream's ``if`` falls to the else (normal text-message path). The
agent gets a text answer instead of a tool call for that turn, which
is the right answer when the model didn't actually emit a tool call.

Safe to install repeatedly (no-op on second call). Failures during
install are logged but never raised — upstream library shape may
change in future litellm versions.
"""

from __future__ import annotations

import json
import logging
import threading
from typing import Any

logger = logging.getLogger(__name__)

_INSTALLED = False
_INSTALL_LOCK = threading.Lock()
_ORIGINAL_TRANSFORM_RESPONSE: Any = None


def install_ollama_chat_patch() -> bool:
    """Install the defensive transform_response wrapper. Returns True on success."""
    global _INSTALLED, _ORIGINAL_TRANSFORM_RESPONSE

    with _INSTALL_LOCK:
        if _INSTALLED:
            return True

        try:
            from litellm.llms.ollama.chat.transformation import OllamaChatConfig
        except Exception as e:
            logger.debug(
                "litellm ollama_chat patch: import failed (litellm version "
                "may have moved the module): %s", e,
            )
            return False

        original = getattr(OllamaChatConfig, "transform_response", None)
        if original is None or not callable(original):
            logger.warning(
                "litellm ollama_chat patch: no transform_response on "
                "OllamaChatConfig (litellm shape changed)",
            )
            return False

        _ORIGINAL_TRANSFORM_RESPONSE = original

        def patched_transform_response(
            self,
            model,
            raw_response,
            model_response,
            logging_obj,
            request_data,
            messages,
            optional_params,
            litellm_params,
            encoding,
            api_key=None,
            json_mode=None,
        ):
            try:
                # Replicate the upstream check just well enough to know
                # whether we'd hit the dangerous json+function_call branch.
                if (
                    isinstance(request_data, dict)
                    and request_data.get("format", "") == "json"
                    and isinstance(litellm_params, dict)
                    and litellm_params.get("function_name") is not None
                ):
                    response_json = raw_response.json()
                    response_json_message = response_json.get("message") or {}
                    content = response_json_message.get("content", "")
                    parsed = None
                    if isinstance(content, str) and content.strip():
                        try:
                            parsed = json.loads(content)
                        except (ValueError, TypeError):
                            parsed = None

                    if not isinstance(parsed, dict):
                        # Upstream would have called `parsed.get(...)`
                        # on a non-dict and exploded with
                        # AttributeError: 'str' object has no attribute 'get'.
                        # Strip function_name so the upstream `if` evaluates
                        # False and the response goes through the normal
                        # text path. The agent's turn becomes a plain text
                        # answer for this call (no tool_calls), which is
                        # accurate — the model didn't actually emit one.
                        litellm_params = dict(litellm_params)
                        litellm_params.pop("function_name", None)
                        logger.info(
                            "[OLLAMA_CHAT_PATCH] Dropped function_name from "
                            "litellm_params (model=%s) — content parsed to "
                            "%s, not a dict; falling back to text response.",
                            model, type(parsed).__name__,
                        )
            except Exception as e:  # noqa: BLE001
                # Patch is best-effort. Any failure here means we just call
                # the original; downstream may still hit the upstream bug,
                # but we don't make things worse.
                logger.debug(
                    "[OLLAMA_CHAT_PATCH] Pre-check failed (non-fatal, falling "
                    "through to original): %s", e,
                )

            return _ORIGINAL_TRANSFORM_RESPONSE(
                self,
                model,
                raw_response,
                model_response,
                logging_obj,
                request_data,
                messages,
                optional_params,
                litellm_params,
                encoding,
                api_key=api_key,
                json_mode=json_mode,
            )

        try:
            OllamaChatConfig.transform_response = patched_transform_response
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "litellm ollama_chat patch: setattr failed: %s", e,
            )
            return False

        _INSTALLED = True
        logger.info(
            "[OLLAMA_CHAT_PATCH] Installed defensive transform_response "
            "wrapper for litellm.llms.ollama.chat — guards against "
            "AttributeError when qwen3 returns a non-object content in "
            "JSON+function-call mode."
        )
        return True
