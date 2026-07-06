"""
Prompt contract primitives for conversation execution.

This module formalizes prompt composition into stable and dynamic segments so
callers can reason about cache behavior and invalidation without introducing a
parallel prompt assembly system.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
from typing import Dict, List


# Segments that typically remain stable across turns for the same
# (ecosystem, agent, toolset) envelope.
#
# Ordered for cache-first layout: platform content (cross-agent stable) → agent
# content (cross-conversation stable) → ecosystem content → platform templates.
# See ASSEMBLY_ORDER in unified_prompt_builder.py.
STABLE_SEGMENT_KEYS = {
    "platform_prompt",          # from admin.system_prompt (cross-agent stable)
    "instance_context",         # env/capabilities (stable per instance)
    "agent_identity",
    "agent_instructions",
    "agent_voice_contract",
    "ecosystem_prompt",
    "ecosystem_system_delta",   # rare per-ecosystem platform override
    "ecosystem_resources",
    "agent_capabilities",
    "behavior_guidelines",      # cascading-config platform template
    "tool_strategy",            # cascading-config platform template
    "tool_descriptions",
    "structured_output_instructions",
    # Phase 3 (memory launch redesign): the "stable memory" slice — institutional
    # + top-N high-importance about-entity facts. Changes only when a relevant
    # memory write lands, not every turn. Keeping it in the stable prefix lets
    # the prompt prefix hash stay constant across back-to-back user messages,
    # which is essential for Anthropic prompt cache hits.
    "memory_stable",
}


@dataclass
class PromptSegment:
    key: str
    content: str
    is_stable: bool
    token_count: int = 0

    @property
    def content_hash(self) -> str:
        return hashlib.sha256((self.content or "").encode("utf-8")).hexdigest()[:16]


@dataclass
class PromptContract:
    """
    Structured prompt contract with stable/dynamic boundaries.
    """

    version: str = "v1"
    segments: List[PromptSegment] = field(default_factory=list)
    section_order: List[str] = field(default_factory=list)
    section_token_counts: Dict[str, int] = field(default_factory=dict)
    cache_break_reasons: List[str] = field(default_factory=list)

    @property
    def stable_segments(self) -> List[PromptSegment]:
        return [s for s in self.segments if s.is_stable]

    @property
    def dynamic_segments(self) -> List[PromptSegment]:
        return [s for s in self.segments if not s.is_stable]

    @property
    def stable_prompt(self) -> str:
        return "\n\n".join(s.content.strip() for s in self.stable_segments if s.content and s.content.strip())

    @property
    def dynamic_prompt(self) -> str:
        return "\n\n".join(s.content.strip() for s in self.dynamic_segments if s.content and s.content.strip())

    @property
    def stable_hash(self) -> str:
        return hashlib.sha256(self.stable_prompt.encode("utf-8")).hexdigest()[:24]

    @property
    def dynamic_hash(self) -> str:
        return hashlib.sha256(self.dynamic_prompt.encode("utf-8")).hexdigest()[:24]

    @property
    def stable_tokens(self) -> int:
        return sum(s.token_count for s in self.stable_segments)

    @property
    def dynamic_tokens(self) -> int:
        return sum(s.token_count for s in self.dynamic_segments)

    @property
    def total_tokens(self) -> int:
        return self.stable_tokens + self.dynamic_tokens


def build_prompt_contract(
    *,
    section_order: List[str],
    sections: Dict[str, str],
    section_token_counts: Dict[str, int],
    stable_override: Dict[str, bool] | None = None,
    cache_break_reasons: List[str] | None = None,
) -> PromptContract:
    """
    Build a prompt contract from assembled sections.
    """
    stable_override = stable_override or {}
    segments: List[PromptSegment] = []
    for key in section_order:
        content = sections.get(key, "") or ""
        if not content.strip():
            continue
        is_stable = stable_override.get(key, key in STABLE_SEGMENT_KEYS)
        segments.append(
            PromptSegment(
                key=key,
                content=content,
                is_stable=is_stable,
                token_count=int(section_token_counts.get(key, 0) or 0),
            )
        )

    return PromptContract(
        segments=segments,
        section_order=list(section_order),
        section_token_counts=dict(section_token_counts or {}),
        cache_break_reasons=list(cache_break_reasons or []),
    )
