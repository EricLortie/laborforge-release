"""
Reusable checks for agential persona and message-pipeline audits.

The helpers in this module are intentionally mechanical. They do not try to
judge style quality; they flag defects that should never depend on taste:
thinking payloads exposed as content, provider/runtime blobs stored as agent
speech, strict output contracts, and mismatched speaker labels.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from typing import Any, Optional


class MessageContentClass:
    """Stable labels used by diagnostics, scripts, and tests."""

    NATURAL_OUTPUT = "natural_output"
    THINKING_LEAK = "thinking_leak"
    PROVIDER_FAILURE = "provider_failure"
    RUNTIME_ERROR_BLOB = "runtime_error_blob"
    TOOL_SUMMARY_ONLY = "tool_summary_only"
    EMPTY_OR_TINY = "empty_or_tiny"
    NO_RESPONSE_PLACEHOLDER = "no_response_placeholder"


THINKING_TYPE_RE = re.compile(r"['\"]type['\"]\s*:\s*['\"]thinking['\"]", re.IGNORECASE)
LEADING_SPEAKER_RE = re.compile(r"^\s*\[(?P<label>[^\]\n]{1,140})\]\s*:")
WORD_RE = re.compile(r"[A-Za-z]+")


@dataclass(frozen=True)
class SpeakerLabelMismatch:
    """Detected leading speaker label that disagrees with stored attribution."""

    expected: str
    observed: str


def classify_message_content(content: Optional[str]) -> str:
    """Classify stored assistant content into audit-relevant buckets."""

    if content is None:
        return MessageContentClass.EMPTY_OR_TINY

    text = str(content).strip()
    if not text:
        return MessageContentClass.EMPTY_OR_TINY

    if text == "[No response generated]":
        return MessageContentClass.NO_RESPONSE_PLACEHOLDER

    if text.startswith("[ALL PROVIDERS FAILED]"):
        return MessageContentClass.PROVIDER_FAILURE

    if text.startswith("[Tools used:"):
        return MessageContentClass.TOOL_SUMMARY_ONLY

    if text.startswith("[ERROR]"):
        return MessageContentClass.RUNTIME_ERROR_BLOB

    if looks_like_thinking_payload(text):
        return MessageContentClass.THINKING_LEAK

    if len(text) < 20:
        return MessageContentClass.EMPTY_OR_TINY

    return MessageContentClass.NATURAL_OUTPUT


def looks_like_thinking_payload(content: str) -> bool:
    """Return true when content appears to be raw model thinking blocks."""

    text = content.strip()
    if THINKING_TYPE_RE.search(text[:1000]):
        return True

    if not (text.startswith("[") or text.startswith("{")):
        return False

    try:
        parsed = ast.literal_eval(text)
    except (ValueError, SyntaxError):
        return False

    blocks: list[Any]
    if isinstance(parsed, dict):
        blocks = [parsed]
    elif isinstance(parsed, list):
        blocks = parsed
    else:
        return False

    if not blocks:
        return False

    typed_blocks = [block for block in blocks if isinstance(block, dict) and "type" in block]
    if not typed_blocks:
        return False

    thinking_blocks = [
        block for block in typed_blocks
        if str(block.get("type", "")).lower() in {"thinking", "reasoning"}
    ]
    return bool(thinking_blocks) and len(thinking_blocks) >= max(1, len(typed_blocks) // 2)


def strict_persona_violation(agent: Any, content: Optional[str]) -> Optional[str]:
    """Check strict, deterministic persona contracts.

    Most persona fidelity should be evaluated with rubrics/evals, not hard rules.
    This only covers explicit lexical constraints where violations are obvious.
    """

    if not agent or content is None:
        return None

    slug = (getattr(agent, "slug", "") or "").lower()
    name = (getattr(agent, "name", "") or "").lower()
    instructions = (getattr(agent, "instructions", "") or "").lower()
    text = str(content).strip()

    is_bot_contract = (
        slug == "bot"
        or name == "bot"
        or 'verbal output must only contain "bot"' in instructions
        or "your verbal output must only contain \"bot\"" in instructions
    )
    if not is_bot_contract:
        return None

    words = [word.lower() for word in WORD_RE.findall(text)]
    non_bot_words = [word for word in words if word != "bot"]
    if non_bot_words:
        preview = ", ".join(non_bot_words[:8])
        return f"Bot speech contract violated by words: {preview}"

    return None


def detect_speaker_label_mismatch(agent: Any, content: Optional[str]) -> Optional[SpeakerLabelMismatch]:
    """Detect leading labels like ``[Robopsychologist]:`` that conflict with attribution."""

    if not agent or not content:
        return None

    match = LEADING_SPEAKER_RE.match(str(content))
    if not match:
        return None

    observed = _normalize_label(match.group("label"))
    expected_name = _normalize_label(getattr(agent, "name", "") or "")
    expected_slug = _normalize_label(getattr(agent, "slug", "") or "")

    if not observed:
        return None

    if expected_name and (observed in expected_name or expected_name in observed):
        return None
    if expected_slug and (observed in expected_slug or expected_slug in observed):
        return None

    return SpeakerLabelMismatch(
        expected=getattr(agent, "name", "") or getattr(agent, "slug", "") or "unknown",
        observed=match.group("label").strip(),
    )


def strip_leading_speaker_label(content: Optional[str]) -> tuple[str, Optional[str]]:
    """Remove a leading ``[Speaker]:`` label when present."""
    if not content:
        return "", None
    text = str(content)
    match = LEADING_SPEAKER_RE.match(text)
    if not match:
        return text, None
    return text[match.end():].lstrip(), match.group("label").strip()


def speaker_label_matches_agent(label: str, agent: Any) -> bool:
    """Return true when a leading label names the attributed agent."""
    if not label or not agent:
        return False
    observed = _normalize_label(label)
    expected_name = _normalize_label(getattr(agent, "name", "") or "")
    expected_slug = _normalize_label(getattr(agent, "slug", "") or "")
    return bool(
        observed
        and (
            (expected_name and (observed in expected_name or expected_name in observed))
            or (expected_slug and (observed in expected_slug or expected_slug in observed))
        )
    )


def normalize_leading_speaker_label(content: Optional[str], agent: Any) -> tuple[str, dict[str, Any]]:
    """Strip a leading speaker label and return metadata about the normalization."""
    cleaned, label = strip_leading_speaker_label(content)
    metadata: dict[str, Any] = {}
    if label:
        metadata["stripped_speaker_label"] = label
        if agent and not speaker_label_matches_agent(label, agent):
            metadata["speaker_label_mismatch_suppressed"] = True
            metadata["intended_speaker"] = (
                getattr(agent, "name", None)
                or getattr(agent, "slug", None)
                or getattr(agent, "id", None)
            )
    return cleaned or "[No response generated]", metadata


def _normalize_label(value: str) -> str:
    value = value.lower()
    value = re.sub(r"\([^)]*\)", "", value)
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return " ".join(value.split())
