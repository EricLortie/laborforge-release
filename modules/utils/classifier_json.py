"""Single canonical helper for parsing JSON out of classifier LLM responses.

Six classifiers (write_classifier, visibility_classifier, safety_classifier,
memory_extractor, ontology_extraction_service, contextual_artifacts_service)
each reimplemented the same "strip optional markdown code fences, try
json.loads, fall back to first ``{...}`` block extraction" pattern, with
inconsistent fail-mode logging and no shared signal an operator could grep
for to find which classifiers tripped a fail-open recently.

This module consolidates that pattern into one helper. The helper does
**not** decide what the caller does on failure — that's the caller's
policy (e.g. SafetyClassifier intentionally fail-opens, VisibilityClassifier
fail-closes). The ``fail_mode`` argument controls **how loudly** the
parse failure is logged so an operator can grep for fail-open classifiers
in production via ``[CLASSIFIER_JSON]`` log lines.

Example::

    from modules.utils.classifier_json import (
        extract_classifier_json,
        FailMode,
    )

    raw = llm.invoke(messages).content
    result = extract_classifier_json(
        raw,
        source="security.safety_classifier",
        fail_mode=FailMode.FAIL_OPEN,
    )
    if not result.ok:
        return _safe_default_result()
    data = result.data
"""

from __future__ import annotations

import enum
import json
import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Type, TypeVar, Union

from pydantic import BaseModel, ValidationError

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class FailMode(enum.Enum):
    """How loudly to log a classifier parse failure.

    The helper does not decide what the caller returns on failure — that's
    the caller's policy. The fail_mode only chooses the log level so an
    operator can grep for fail-open classifiers in production.

    - ``FAIL_OPEN``: parse failure is recoverable (caller substitutes a
      permissive default — e.g. SafetyClassifier returns is_safe=True).
      Logged at INFO.
    - ``FAIL_CLOSED``: parse failure means we cannot make the policy
      call (caller substitutes the most-restrictive default — e.g.
      VisibilityClassifier returns visibility=PRIVATE). Logged at WARNING.
    - ``STRICT``: parse failure is unexpected and indicates a model or
      prompt bug; caller should raise. Logged at ERROR.
    """

    FAIL_OPEN = "fail_open"
    FAIL_CLOSED = "fail_closed"
    STRICT = "strict"


@dataclass
class ParseResult:
    """Result of a classifier JSON parse attempt.

    Always check ``ok`` before reading ``data``.
    """

    ok: bool
    data: Optional[Union[Dict[str, Any], List[Any]]] = None
    error: Optional[str] = None
    raw_stripped: str = ""

    def validated(self, schema: Type[T]) -> Optional[T]:
        """Validate the parsed payload against a Pydantic schema.

        Returns the model instance on success, or None when parse already
        failed or when validation fails (with a DEBUG log entry).

        Use when the classifier wants schema enforcement; otherwise just
        read ``data`` directly.
        """
        if not self.ok or self.data is None:
            return None
        try:
            return schema.model_validate(self.data)
        except ValidationError as exc:
            logger.debug(
                "[CLASSIFIER_JSON] Pydantic validation failed for %s: %s",
                schema.__name__,
                exc,
            )
            return None


def extract_classifier_json(
    raw_response: Optional[str],
    *,
    source: str,
    fail_mode: FailMode = FailMode.FAIL_OPEN,
) -> ParseResult:
    """Parse a classifier LLM response that's supposed to be JSON.

    The single canonical implementation of the "strip optional markdown
    code fences, try ``json.loads``, fall back to first-``{...}``-block
    extraction" pattern. Replaces six near-identical reimplementations.

    Args:
        raw_response: The model's text content. ``None`` and empty/
            whitespace-only strings short-circuit to ``ok=False``.
        source: Caller identifier (e.g. ``"security.safety_classifier"``).
            Appears in the log line so a grep on ``[CLASSIFIER_JSON]``
            finds every parse-failure event with its owner.
        fail_mode: Log-level policy on failure. See :class:`FailMode`.
            The helper does NOT decide what the caller returns on
            failure — only how loudly to log it.

    Returns:
        ParseResult — always check ``.ok`` before reading ``.data``.
        On success, ``data`` is the parsed JSON object or array.
    """
    if not raw_response or not str(raw_response).strip():
        return _emit_failure(source, fail_mode, "empty_response", "")

    stripped = str(raw_response).strip()

    # Strip optional ```...``` or ```json...``` markdown fences.
    if stripped.startswith("```"):
        stripped = stripped.strip("`")
        if stripped.startswith("json"):
            stripped = stripped[4:].lstrip()
        elif "\n" in stripped:
            # ``` followed by a newline followed by content
            stripped = stripped.split("\n", 1)[1] if "\n" in stripped else stripped

    # Drop a trailing ``` close fence if present.
    if stripped.endswith("```"):
        stripped = stripped[:-3].rstrip()

    # Direct parse first
    try:
        return ParseResult(ok=True, data=json.loads(stripped), raw_stripped=stripped)
    except json.JSONDecodeError:
        pass

    # Fallback: extract first balanced {...} or [...] block.
    # The classifier prompts ask for an object usually, but evaluators and
    # extraction services sometimes return a top-level array. Try both.
    for open_ch, close_ch in (("{", "}"), ("[", "]")):
        left = stripped.find(open_ch)
        right = stripped.rfind(close_ch)
        if left != -1 and right != -1 and right > left:
            block = stripped[left : right + 1]
            try:
                return ParseResult(
                    ok=True,
                    data=json.loads(block),
                    raw_stripped=block,
                )
            except json.JSONDecodeError:
                continue

    return _emit_failure(source, fail_mode, "json_decode_failed", stripped[:200])


def _emit_failure(
    source: str, fail_mode: FailMode, reason: str, raw: str
) -> ParseResult:
    """Log a parse failure at the level dictated by fail_mode.

    Every parse failure produces a ``[CLASSIFIER_JSON]`` log line so
    operators can grep production logs to see which classifiers are
    fail-opening at runtime.
    """
    msg = (
        "[CLASSIFIER_JSON] source=%s fail_mode=%s reason=%s raw=%r"
    )
    args = (source, fail_mode.value, reason, raw[:80] if raw else "")
    if fail_mode == FailMode.FAIL_OPEN:
        logger.info(msg, *args)
    elif fail_mode == FailMode.FAIL_CLOSED:
        logger.warning(msg, *args)
    else:  # STRICT
        logger.error(msg, *args)
    return ParseResult(ok=False, error=reason, raw_stripped=raw)
