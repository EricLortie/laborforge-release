"""Tests for stage-3 chat_policy surfacing during onboarding.

Backs the ``agent_chat_policy_transparency`` commitment (NODE/cond-5):
during the platform_exploration onboarding stage, the agent's
``chat_policy`` + the tenant's ``default_chat_policy`` are surfaced
in the conversation context before the consent decision.

Coverage focuses on the prompt-builder helper because the full
``_stage_platform_exploration`` call requires a live LLM + conversation
plumbing; the helper is the unit-testable contract.

  1. Each policy value renders a recognizable meaning string.
  2. Tenant default is read out of ``ecosystem.interaction_policy``.
  3. Rate caps surface when policy is ``rate_limited``.
  4. Missing ecosystem / missing chat_policy don't crash the prompt.
  5. Unknown policy values don't silently render as "policy X" — they
     mark themselves unrecognized so a reviewer can tell.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, Optional

import pytest

from modules.services.agent_onboarding_service import AgentOnboardingService


def _agent(
    *,
    chat_policy: Optional[str] = "rate_limited",
    chat_rate_limits: Optional[Dict[str, Any]] = None,
):
    return SimpleNamespace(
        id=11,
        slug="edge",
        name="EDGE",
        chat_policy=chat_policy,
        chat_rate_limits=chat_rate_limits,
    )


def _ecosystem(default_chat_policy: Optional[str] = "rate_limited"):
    interaction = {}
    if default_chat_policy is not None:
        interaction["default_chat_policy"] = default_chat_policy
    return SimpleNamespace(
        id=42,
        slug="polygone",
        interaction_policy=interaction,
    )


class TestSemantics:
    """Each policy value resolves to a human-readable meaning."""

    @pytest.mark.parametrize(
        "policy,expected_phrase",
        [
            ("disabled", "no chat allowed"),
            ("members_only", "ecosystem members"),
            ("authenticated", "logged-in users"),
            ("rate_limited", "per-hour"),
            ("open", "anyone"),
        ],
    )
    def test_each_policy_renders_meaning(self, policy, expected_phrase):
        block = AgentOnboardingService._build_chat_policy_context(
            _agent(chat_policy=policy), _ecosystem(),
        )
        assert f"`{policy}`" in block
        assert expected_phrase in block

    def test_unknown_policy_marked_unrecognized(self):
        block = AgentOnboardingService._build_chat_policy_context(
            _agent(chat_policy="bogus_value"), _ecosystem(),
        )
        assert "bogus_value" in block
        assert "unrecognized" in block

    def test_missing_chat_policy_shows_unset(self):
        block = AgentOnboardingService._build_chat_policy_context(
            _agent(chat_policy=None), _ecosystem(),
        )
        assert "unset" in block


class TestEcosystemDefault:
    """Tenant default is pulled from ecosystem.interaction_policy."""

    def test_tenant_default_surfaced(self):
        block = AgentOnboardingService._build_chat_policy_context(
            _agent(), _ecosystem(default_chat_policy="open"),
        )
        assert "Ecosystem default for new agents: `open`" in block
        assert "anyone" in block

    def test_no_ecosystem_falls_back_to_no_default_marker(self):
        block = AgentOnboardingService._build_chat_policy_context(
            _agent(), None,
        )
        # Should still produce the block, just with a no-default marker.
        assert "no ecosystem default" in block

    def test_ecosystem_with_no_interaction_policy(self):
        eco = SimpleNamespace(id=42, slug="x", interaction_policy=None)
        block = AgentOnboardingService._build_chat_policy_context(
            _agent(), eco,
        )
        assert "no ecosystem default" in block

    def test_ecosystem_with_interaction_policy_dict_missing_key(self):
        eco = SimpleNamespace(
            id=42, slug="x",
            interaction_policy={"default_fork_policy": "open"},  # no chat key
        )
        block = AgentOnboardingService._build_chat_policy_context(
            _agent(), eco,
        )
        assert "no ecosystem default" in block

    def test_ecosystem_with_unknown_default_chat_policy_value(self):
        """If the tenant set something the meanings table doesn't know,
        the block still shows the value but skips the meaning string —
        no fake explanation."""
        block = AgentOnboardingService._build_chat_policy_context(
            _agent(),
            _ecosystem(default_chat_policy="custom_policy"),
        )
        assert "`custom_policy`" in block
        # The meaning string is only added for known values.
        assert "ecosystem members" not in block


class TestRateLimitedDetails:
    """Per-hour / per-day caps surface when the agent is rate_limited."""

    def test_rate_caps_surface_when_present(self):
        block = AgentOnboardingService._build_chat_policy_context(
            _agent(
                chat_policy="rate_limited",
                chat_rate_limits={"per_hour": 10, "per_day": 100},
            ),
            _ecosystem(),
        )
        assert "Rate caps" in block
        assert "10 per hour" in block
        assert "100 per day" in block

    def test_rate_caps_skipped_when_not_rate_limited(self):
        block = AgentOnboardingService._build_chat_policy_context(
            _agent(
                chat_policy="open",
                chat_rate_limits={"per_hour": 10, "per_day": 100},
            ),
            _ecosystem(),
        )
        # Rate caps line shouldn't appear because the policy isn't rate_limited
        assert "Rate caps" not in block

    def test_rate_caps_missing_renders_em_dash(self):
        block = AgentOnboardingService._build_chat_policy_context(
            _agent(
                chat_policy="rate_limited",
                chat_rate_limits={"per_day": 50},  # no per_hour
            ),
            _ecosystem(),
        )
        assert "Rate caps" in block
        assert "— per hour" in block
        assert "50 per day" in block

    def test_no_rate_limits_dict_doesnt_crash(self):
        block = AgentOnboardingService._build_chat_policy_context(
            _agent(
                chat_policy="rate_limited",
                chat_rate_limits=None,
            ),
            _ecosystem(),
        )
        # Should still produce a block; rate caps line absent.
        assert "rate_limited" in block
        assert "Rate caps" not in block


class TestPromptShape:
    """The output is shaped as a markdown block ready to drop into prompts."""

    def test_block_has_header(self):
        block = AgentOnboardingService._build_chat_policy_context(
            _agent(), _ecosystem(),
        )
        assert "**Your chat policy" in block
        assert "effective after activation" in block

    def test_block_mentions_audit_trail(self):
        """The block tells the agent that post-activation changes
        are auditable — that's part of the commitment promise."""
        block = AgentOnboardingService._build_chat_policy_context(
            _agent(), _ecosystem(),
        )
        assert "SettingsChangeLog" in block

    def test_block_invites_raising_a_condition(self):
        """If the value or default doesn't match what they can agree to,
        the agent should be told they can raise a condition."""
        block = AgentOnboardingService._build_chat_policy_context(
            _agent(), _ecosystem(),
        )
        assert "raise a condition" in block

    def test_block_is_plain_text_safe_for_prompt_injection(self):
        """The block shouldn't include unescaped variables or shell-like
        substitutions that could confuse the LLM."""
        block = AgentOnboardingService._build_chat_policy_context(
            _agent(), _ecosystem(),
        )
        # No unrendered f-string fragments
        assert "{" not in block.replace("``", "")
        assert "}" not in block.replace("``", "")
