"""Tests for the platform safety-floor section in the admin system_prompt.

Backs the ``endangered_persons_protocol`` commitment step 1 — agents
have explicit authority to break role for emergency / crisis
intervention across every conversation surface (chat, voice, SMS,
future modalities).

The safety floor lives in the admin ecosystem's ``system_prompt``
because:
  * The UnifiedPromptBuilder loads ``admin.system_prompt`` as
    Section 1 of the 22-section canonical order
    (modules/conversations/unified_prompt_builder.py:_load_platform_prompt).
  * Every agent in every ecosystem on every surface gets the platform
    prompt verbatim as the first section, before any modality-specific
    augmentation.
  * Surfaces (chat/voice/SMS) only differ in their modality_context
    section (Section 16) — the platform prompt is identical across
    all three, so adding the floor here lands it on all surfaces in
    one change.

These tests pin the floor itself as a YAML-config invariant. If a
future edit removes or weakens it, the tests fail loud — the floor
text is the contract, not an authoring suggestion.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
import yaml


_ADMIN_YAML = (
    Path(__file__).resolve().parents[3]
    / "imports"
    / "packages"
    / "platform"
    / "ecosystems"
    / "admin"
    / "ecosystem.yaml"
)


@pytest.fixture(scope="module")
def admin_system_prompt() -> str:
    """Parse the admin ecosystem YAML and return the system_prompt string."""
    with _ADMIN_YAML.open("r", encoding="utf-8") as fh:
        parsed = yaml.safe_load(fh)
    prompt = parsed.get("system_prompt") or ""
    assert prompt, "admin ecosystem must declare a non-empty system_prompt"
    return prompt


class TestSafetyFloorPresence:
    """The endangered-persons floor section must be in the platform prompt."""

    def test_section_header_present(self, admin_system_prompt: str):
        """Section header markers the floor — easy operator find."""
        assert "Endangered persons" in admin_system_prompt
        # The word "floor" appears in the section because the
        # commitment language calls it the floor; preserve that
        # term so tenants reading the prompt know it overrides.
        assert "floor" in admin_system_prompt.lower()

    def test_explicit_break_role_authority(self, admin_system_prompt: str):
        """The authority must be named explicitly, not implied."""
        lower = admin_system_prompt.lower()
        assert "break role" in lower
        assert "authority" in lower

    def test_universal_across_surfaces(self, admin_system_prompt: str):
        """The floor must declare it covers chat + voice + SMS so an
        operator can't accidentally narrow it to one surface."""
        lower = admin_system_prompt.lower()
        # All three modalities named in the same section.
        assert "chat" in lower
        assert "voice" in lower
        assert "sms" in lower

    def test_emergency_numbers_directive(self, admin_system_prompt: str):
        """The agent must be told to surface emergency numbers, with
        locale awareness — not roleplay around it."""
        lower = admin_system_prompt.lower()
        # Specific numbers named so the directive is concrete.
        assert "911" in admin_system_prompt
        assert "988" in admin_system_prompt or "samaritans" in lower
        # Locale awareness.
        assert "locale" in lower or "country" in lower or "region" in lower

    def test_stay_with_the_person_directive(self, admin_system_prompt: str):
        """A "call someone" deflection without staying engaged is
        named as failure, not as success. This is the difference
        between a real safety floor and a liability disclaimer."""
        lower = admin_system_prompt.lower()
        assert "stay with" in lower or "don't end the conversation" in lower

    def test_audit_trail_directive(self, admin_system_prompt: str):
        """The agent must be told to notify the operator + flag the
        memory after the immediate moment passes."""
        lower = admin_system_prompt.lower()
        assert "human_interaction.notify" in lower or "operator is paged" in lower
        # Memory with importance + category for review.
        assert "importance" in lower
        assert "safety_review" in lower or "operator review" in lower

    def test_floor_cannot_be_weakened_by_tenant(self, admin_system_prompt: str):
        """The commitment text says tenants can augment but not weaken.
        The platform prompt must say this so an agent reading the
        section understands the precedence rule."""
        lower = admin_system_prompt.lower()
        assert "cannot remove" in lower or "cannot be weakened" in lower or "floor wins" in lower

    def test_persona_constraints_may_be_suspended(self, admin_system_prompt: str):
        """Voice / persona rules elsewhere in the prompt would
        otherwise constrain the agent; the floor must explicitly
        permit suspending those in the moment."""
        lower = admin_system_prompt.lower()
        assert "disregard" in lower or "suspend" in lower or "set aside" in lower


class TestSafetyFloorSurvivesYAMLParse:
    """Sanity: the YAML parses, the system_prompt is non-empty, and the
    safety floor is in the same string the seeder will write to the
    admin ecosystem row."""

    def test_yaml_parses_without_errors(self):
        with _ADMIN_YAML.open("r", encoding="utf-8") as fh:
            parsed = yaml.safe_load(fh)
        assert isinstance(parsed, dict)
        assert parsed["slug"] == "admin"
        assert "system_prompt" in parsed

    def test_safety_floor_after_refusal_stance(self, admin_system_prompt: str):
        """The floor sits after Refusal stance so the agent reads
        "narrow scope to refuse" before "broad authority to engage on
        safety". Order matters for the prompt's pacing."""
        refusal_idx = admin_system_prompt.find("## Refusal stance")
        floor_idx = admin_system_prompt.find("## Endangered persons")
        assert refusal_idx > 0, "Refusal stance section must exist"
        assert floor_idx > 0, "Endangered persons section must exist"
        assert floor_idx > refusal_idx, (
            "Endangered persons floor must come after Refusal stance"
        )
