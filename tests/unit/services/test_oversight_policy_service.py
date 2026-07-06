"""Unit tests for OversightPolicyService (the AEP v0 decision spine).

Pure-Python: the DB session is a MagicMock, the platform policy document
and the cascading overlay are patched dicts, and the environment helper is
patched — no database, no YAML file reads.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from modules.services.oversight_policy_service import (
    ENFORCEMENT_DISABLED,
    ENFORCEMENT_ENFORCED,
    ENFORCEMENT_LOG_ONLY,
    LEVEL_AGENT_REVIEW,
    LEVEL_AUTONOMOUS,
    LEVEL_DUAL_CONTROL,
    LEVEL_FORBIDDEN,
    LEVEL_HUMAN_APPROVAL,
    LEVEL_NOTIFY,
    LEVEL_OBSERVED,
    OVERSIGHT_LEVEL_RANKS,
    OversightPolicyService,
)

MOD = "modules.services.oversight_policy_service"


def _decide(
    capability,
    merged,
    *,
    platform=None,
    env="dev",
    agent=None,
    residency_row=None,
    manager_raises=False,
):
    """Run decide() with every external surface patched."""
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = residency_row

    manager = MagicMock()
    if manager_raises:
        manager.return_value.get_oversight_config.side_effect = RuntimeError("boom")
    else:
        manager.return_value.get_oversight_config.return_value = (
            merged, "ecosystem", False,
        )

    with patch(f"{MOD}._load_platform_yaml", return_value=platform or merged), \
         patch(f"{MOD}.CascadingConfigManager", manager), \
         patch(f"{MOD}.get_current_environment", return_value=env):
        return OversightPolicyService(db, ecosystem_id=7).decide(
            capability, agent=agent,
        )


# ---------------------------------------------------------------------------
# Ladder
# ---------------------------------------------------------------------------


class TestLadder:
    def test_ladder_is_complete_and_ordered(self):
        expected = [
            LEVEL_AUTONOMOUS, LEVEL_OBSERVED, LEVEL_AGENT_REVIEW, LEVEL_NOTIFY,
            LEVEL_HUMAN_APPROVAL, LEVEL_DUAL_CONTROL, LEVEL_FORBIDDEN,
        ]
        assert [OVERSIGHT_LEVEL_RANKS[lvl] for lvl in expected] == list(range(7))

    def test_decision_properties(self):
        d = _decide("content.create", {"capabilities": {"content.*": "autonomous"}})
        assert not d.requires_gate and not d.human_in_loop

        d = _decide("admin.diagnostics", {"capabilities": {"admin.*": "agent_review"}})
        assert d.requires_gate and not d.human_in_loop

        d = _decide(
            "admin.create_ecosystem",
            {
                "capabilities": {"admin.create_ecosystem": "dual_control"},
                "enforcement": "enforced",
            },
        )
        assert d.requires_gate and d.human_in_loop and d.is_binding


# ---------------------------------------------------------------------------
# Base-level resolution
# ---------------------------------------------------------------------------


class TestBaseLevel:
    def test_default_when_nothing_matches(self):
        d = _decide("content.create", {"capabilities": {"memory.*": "autonomous"}})
        assert d.level == LEVEL_OBSERVED
        assert d.source == "policy_default"

    def test_configured_default_level_used(self):
        d = _decide("content.create", {"defaults": {"level": "notify"}})
        assert d.level == LEVEL_NOTIFY

    def test_exact_beats_wildcard_beats_category(self):
        merged = {
            "capabilities": {
                "admin": "observed",
                "admin.*": "agent_review",
                "admin.create_ecosystem": "dual_control",
            }
        }
        assert _decide("admin.create_ecosystem", merged).level == LEVEL_DUAL_CONTROL
        assert _decide("admin.diagnostics", merged).level == LEVEL_AGENT_REVIEW

        category_only = {"capabilities": {"admin": "observed"}}
        assert _decide("admin.diagnostics", category_only).level == LEVEL_OBSERVED

    def test_equal_specificity_more_cautious_wins(self):
        # Two wildcard patterns can't both match unless identical prefixes,
        # but exact duplicates via category + bare-category collisions can:
        merged = {"capabilities": {"admin": "forbidden", "security": "observed"}}
        d = _decide("admin.diagnostics", merged)
        assert d.level == LEVEL_FORBIDDEN

    def test_unknown_level_string_fails_closed(self):
        d = _decide("content.create", {"capabilities": {"content.*": "yolo"}})
        assert d.level == LEVEL_HUMAN_APPROVAL

    def test_source_carries_winning_pattern(self):
        d = _decide("content.create", {"capabilities": {"content.*": "autonomous"}})
        assert d.source == "policy:content.*"


# ---------------------------------------------------------------------------
# Agent floor — raise-only
# ---------------------------------------------------------------------------


class TestAgentFloor:
    def _agent(self, oversight):
        return SimpleNamespace(id=3, settings={"oversight": oversight})

    def test_agent_can_raise(self):
        d = _decide(
            "content.create",
            {"capabilities": {"content.*": "autonomous"}},
            agent=self._agent({"capabilities": {"content.*": "agent_review"}}),
        )
        assert d.level == LEVEL_AGENT_REVIEW
        assert "agent:content.*" in d.floors_applied

    def test_agent_cannot_lower(self):
        d = _decide(
            "admin.diagnostics",
            {"capabilities": {"admin.*": "human_approval"}},
            agent=self._agent({"capabilities": {"admin.*": "autonomous"}}),
        )
        assert d.level == LEVEL_HUMAN_APPROVAL
        assert d.floors_applied == ()

    def test_agent_without_oversight_settings_ignored(self):
        agent = SimpleNamespace(id=3, settings={"theme": "dark"})
        d = _decide(
            "content.create",
            {"capabilities": {"content.*": "autonomous"}},
            agent=agent,
        )
        assert d.level == LEVEL_AUTONOMOUS

    def test_agent_with_non_dict_settings_ignored(self):
        agent = MagicMock()  # .settings is a MagicMock, not a dict
        d = _decide(
            "content.create",
            {"capabilities": {"content.*": "autonomous"}},
            agent=agent,
        )
        assert d.level == LEVEL_AUTONOMOUS


# ---------------------------------------------------------------------------
# Environment floor
# ---------------------------------------------------------------------------


class TestEnvironmentFloor:
    MERGED = {
        "capabilities": {"terminal.*": "agent_review"},
        "environment_floors": {"prod": {"terminal.*": "human_approval"}},
    }

    def test_prod_floor_applies(self):
        d = _decide("terminal.execute", self.MERGED, env="prod")
        assert d.level == LEVEL_HUMAN_APPROVAL
        assert "environment:prod:terminal.*" in d.floors_applied

    def test_dev_has_no_floor(self):
        d = _decide("terminal.execute", self.MERGED, env="dev")
        assert d.level == LEVEL_AGENT_REVIEW
        assert d.floors_applied == ()

    def test_floor_never_lowers(self):
        merged = {
            "capabilities": {"terminal.*": "forbidden"},
            "environment_floors": {"prod": {"terminal.*": "observed"}},
        }
        d = _decide("terminal.execute", merged, env="prod")
        assert d.level == LEVEL_FORBIDDEN


# ---------------------------------------------------------------------------
# Jurisdiction (region) floor
# ---------------------------------------------------------------------------


class TestRegionFloor:
    MERGED = {
        "capabilities": {"communication.*": "observed"},
        "region_floors": {"PIPEDA": {"communication.*": "human_approval"}},
    }

    def _residency(self, frameworks, custom=None):
        return SimpleNamespace(
            policy=SimpleNamespace(
                strategy_config={"compliance_frameworks": frameworks}
            ),
            custom_strategy_config=custom,
        )

    def test_declared_framework_applies_floor(self):
        d = _decide(
            "communication.send", self.MERGED,
            residency_row=self._residency(["PIPEDA"]),
        )
        assert d.level == LEVEL_HUMAN_APPROVAL
        assert "region:PIPEDA:communication.*" in d.floors_applied

    def test_no_residency_row_no_floor(self):
        d = _decide("communication.send", self.MERGED, residency_row=None)
        assert d.level == LEVEL_OBSERVED

    def test_undeclared_framework_no_floor(self):
        d = _decide(
            "communication.send", self.MERGED,
            residency_row=self._residency(["SOC2"]),
        )
        assert d.level == LEVEL_OBSERVED

    def test_custom_strategy_config_overlays_frameworks(self):
        row = self._residency(
            ["SOC2"], custom={"compliance_frameworks": ["PIPEDA"]},
        )
        d = _decide("communication.send", self.MERGED, residency_row=row)
        assert d.level == LEVEL_HUMAN_APPROVAL


# ---------------------------------------------------------------------------
# Enforcement semantics
# ---------------------------------------------------------------------------


class TestEnforcement:
    def test_tenant_cannot_self_disable(self):
        d = _decide(
            "content.create",
            {"capabilities": {}, "enforcement": ENFORCEMENT_DISABLED},
            platform={"enforcement": ENFORCEMENT_LOG_ONLY},
        )
        assert d.enforcement == ENFORCEMENT_LOG_ONLY

    def test_tenant_can_raise_enforcement(self):
        d = _decide(
            "content.create",
            {"capabilities": {}, "enforcement": ENFORCEMENT_ENFORCED},
            platform={"enforcement": ENFORCEMENT_LOG_ONLY},
        )
        assert d.enforcement == ENFORCEMENT_ENFORCED

    def test_unknown_enforcement_coerces_to_log_only(self):
        d = _decide(
            "content.create",
            {"capabilities": {}, "enforcement": "wat"},
            platform={"enforcement": "also-wat"},
        )
        assert d.enforcement == ENFORCEMENT_LOG_ONLY


# ---------------------------------------------------------------------------
# Fail-closed
# ---------------------------------------------------------------------------


class TestFailClosed:
    def test_resolver_error_yields_human_approval(self):
        d = _decide(
            "content.create",
            {"capabilities": {"content.*": "autonomous"}},
            manager_raises=True,
        )
        assert d.level == LEVEL_HUMAN_APPROVAL
        assert d.source == "resolver_error"
        assert d.reason  # plain-language explanation present

    def test_decide_never_raises_even_on_weird_agent(self):
        class Hostile:
            @property
            def settings(self):
                raise RuntimeError("nope")

        d = _decide(
            "content.create",
            {"capabilities": {"content.*": "autonomous"}},
            agent=Hostile(),
        )
        assert d.level == LEVEL_HUMAN_APPROVAL
        assert d.source == "resolver_error"


# ---------------------------------------------------------------------------
# Reason text (agent-legibility)
# ---------------------------------------------------------------------------


class TestReason:
    def test_autonomous_reason_is_plain_language(self):
        d = _decide("content.create", {"capabilities": {"content.*": "autonomous"}})
        assert "autonomously" in (d.reason or "")

    def test_floored_reason_names_the_floor(self):
        d = _decide(
            "terminal.execute",
            {
                "capabilities": {"terminal.*": "agent_review"},
                "environment_floors": {"prod": {"terminal.*": "human_approval"}},
            },
            env="prod",
        )
        assert "environment:prod" in (d.reason or "")
