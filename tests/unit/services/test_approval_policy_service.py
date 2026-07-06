"""Tests for the cascading-config approval policy resolver.

The resolver decides — given a tool record, an agent, and a
conversation — whether a gated call should pass, auto-approve,
auto-deny, or open a pending request. It composes four layers:

  1. conversation session_config (per-thread override)
  2. agent capability ``approval.bypass.<tag>``
  3. ecosystem_tool_approval_rules row match
  4. platform default (approval_policy.yaml)

Each test below pins one layer's behavior, plus the fail-safe path
for unexpected errors and the ``ungated`` short-circuit for tools
without ``approval_required``.
"""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock, patch

import pytest

from modules.services.approval_policy_service import (
    ACTION_AUTO_APPROVE,
    ACTION_AUTO_DENY,
    ACTION_REQUIRE_HUMAN,
    ENFORCEMENT_DISABLED,
    ENFORCEMENT_ENFORCED,
    ENFORCEMENT_LOG_ONLY,
    ApprovalPolicyService,
    PolicyDecision,
    reset_platform_yaml_cache,
)


# ---------------------------------------------------------------------------
# Fixtures + helpers
# ---------------------------------------------------------------------------


def _fake_tool_record(
    *,
    approval_required: bool = False,
    approval_tags: Optional[List[str]] = None,
    approval_context: Optional[str] = None,
    annotations: Optional[Dict[str, Any]] = None,
) -> SimpleNamespace:
    """Stand-in for an MCPDiscoveredTool row.

    The resolver only reads four attributes; a SimpleNamespace is
    cheaper than instantiating a Base-bound row and avoids touching
    the actual DB.
    """
    return SimpleNamespace(
        approval_required=approval_required,
        approval_tags=list(approval_tags or []),
        approval_context=approval_context,
        annotations=annotations,
    )


def _fake_agent(
    *,
    slug: str = "test-agent",
    capabilities: Optional[List[str]] = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        slug=slug,
        capabilities=list(capabilities or []),
    )


def _fake_conversation(
    *, session_config: Optional[Dict[str, Any]] = None
) -> SimpleNamespace:
    return SimpleNamespace(session_config=session_config or {})


def _fake_rule(
    *,
    rule_id: int = 1,
    tool_name_pattern: str = "*",
    required_tags: Optional[List[str]] = None,
    agent_filter: Optional[List[str]] = None,
    action: str = ACTION_REQUIRE_HUMAN,
    priority: int = 0,
    name: str = "rule",
    reason_template: Optional[str] = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=rule_id,
        name=name,
        tool_name_pattern=tool_name_pattern,
        required_tags=required_tags,
        agent_filter=agent_filter,
        action=action,
        priority=priority,
        reason_template=reason_template,
        is_active=True,
    )


def _platform_yaml(
    *,
    enforcement: str = ENFORCEMENT_ENFORCED,
    always_require: Optional[List[str]] = None,
    auto_deny: Optional[List[str]] = None,
    auto_approve: Optional[List[str]] = None,
    default_action: str = ACTION_REQUIRE_HUMAN,
    read_only_bypass: bool = True,
    bypass_enabled: bool = True,
) -> Dict[str, Any]:
    return {
        "enforcement": enforcement,
        "defaults": {
            "action_for_required": default_action,
            "approval_timeout_seconds": 60,
            "reason_template_auto_approve": "tmpl_a",
            "reason_template_auto_deny": "tmpl_d",
        },
        "read_only_bypass": read_only_bypass,
        "tags": {
            "always_require": list(always_require or []),
            "auto_deny": list(auto_deny or []),
            "auto_approve": list(auto_approve or []),
        },
        "agent_capability_bypass": {
            "enabled": bypass_enabled,
            "reason_template": "Agent {agent_slug} holds capability {capability}",
        },
    }


def _build_service(
    *,
    platform: Optional[Dict[str, Any]] = None,
    rules: Optional[List[SimpleNamespace]] = None,
    ecosystem_id: int = 1,
) -> ApprovalPolicyService:
    """Construct a service with the platform YAML + rule list stubbed."""
    reset_platform_yaml_cache()

    fake_query = MagicMock()
    fake_query.filter.return_value = fake_query
    fake_query.order_by.return_value = fake_query
    fake_query.all.return_value = rules or []
    db = MagicMock()
    db.query.return_value = fake_query

    svc = ApprovalPolicyService(db, ecosystem_id=ecosystem_id)
    # Patch the cached loader on this instance's module for the test scope.
    return svc, patch(
        "modules.services.approval_policy_service._load_platform_yaml",
        return_value=platform if platform is not None else _platform_yaml(),
    )


# ---------------------------------------------------------------------------
# Ungated path — the hot path
# ---------------------------------------------------------------------------


class TestUngated:
    def test_unflagged_tool_with_no_platform_tag_returns_ungated(self):
        svc, ctx = _build_service(platform=_platform_yaml())
        with ctx:
            decision = svc.evaluate(
                tool_record=_fake_tool_record(approval_required=False),
                tool_name="memory_health",
                server_name="memory-mcp-server",
                agent=_fake_agent(),
                conversation=None,
            )
        assert decision.needs_approval is False
        assert decision.source == "ungated"

    def test_missing_tool_record_treated_as_ungated(self):
        svc, ctx = _build_service(platform=_platform_yaml())
        with ctx:
            decision = svc.evaluate(
                tool_record=None,
                tool_name="never_registered",
                server_name="x",
                agent=_fake_agent(),
                conversation=None,
            )
        assert decision.needs_approval is False


# ---------------------------------------------------------------------------
# Platform default tag policy
# ---------------------------------------------------------------------------


class TestPlatformTagPolicy:
    def test_auto_deny_tag_short_circuits_before_anything_else(self):
        svc, ctx = _build_service(
            platform=_platform_yaml(auto_deny=["forbidden"]),
            rules=[_fake_rule(action=ACTION_AUTO_APPROVE)],  # would otherwise approve
        )
        with ctx:
            decision = svc.evaluate(
                tool_record=_fake_tool_record(
                    approval_required=True, approval_tags=["forbidden"]
                ),
                tool_name="t",
                server_name="s",
                agent=_fake_agent(),
                conversation=None,
            )
        assert decision.needs_approval is True
        assert decision.action == ACTION_AUTO_DENY
        assert decision.source.startswith("platform_default:auto_deny:")

    def test_always_require_tag_promotes_unflagged_tool_to_gated(self):
        svc, ctx = _build_service(
            platform=_platform_yaml(always_require=["destructive"]),
        )
        with ctx:
            decision = svc.evaluate(
                tool_record=_fake_tool_record(
                    approval_required=False, approval_tags=["destructive"]
                ),
                tool_name="t",
                server_name="s",
                agent=_fake_agent(),
                conversation=None,
            )
        assert decision.needs_approval is True
        assert decision.action == ACTION_REQUIRE_HUMAN
        assert decision.source == "platform_default"

    def test_platform_auto_approve_tag_returns_auto_approve(self):
        svc, ctx = _build_service(
            platform=_platform_yaml(
                always_require=["destructive"],
                auto_approve=["readonly_ish"],
            ),
        )
        with ctx:
            decision = svc.evaluate(
                tool_record=_fake_tool_record(
                    approval_required=True,
                    approval_tags=["readonly_ish"],
                ),
                tool_name="t",
                server_name="s",
                agent=_fake_agent(),
                conversation=None,
            )
        assert decision.action == ACTION_AUTO_APPROVE
        assert decision.source.startswith("platform_default:auto_approve:")


# ---------------------------------------------------------------------------
# Read-only bypass
# ---------------------------------------------------------------------------


class TestReadOnlyBypass:
    def test_read_only_tool_with_no_tags_auto_approves(self):
        svc, ctx = _build_service(
            platform=_platform_yaml(read_only_bypass=True),
        )
        with ctx:
            decision = svc.evaluate(
                tool_record=_fake_tool_record(
                    approval_required=True,
                    approval_tags=[],
                    annotations={"readOnlyHint": True},
                ),
                tool_name="list_things",
                server_name="s",
                agent=_fake_agent(),
                conversation=None,
            )
        assert decision.action == ACTION_AUTO_APPROVE
        assert decision.source == "platform_default:read_only_bypass"

    def test_read_only_with_tag_does_not_bypass(self):
        svc, ctx = _build_service(
            platform=_platform_yaml(read_only_bypass=True),
        )
        with ctx:
            decision = svc.evaluate(
                tool_record=_fake_tool_record(
                    approval_required=True,
                    approval_tags=["sensitive"],
                    annotations={"readOnlyHint": True},
                ),
                tool_name="list_things",
                server_name="s",
                agent=_fake_agent(),
                conversation=None,
            )
        assert decision.source == "platform_default"
        assert decision.action == ACTION_REQUIRE_HUMAN


# ---------------------------------------------------------------------------
# Ecosystem rules
# ---------------------------------------------------------------------------


class TestEcosystemRules:
    def test_matching_rule_returns_rule_action(self):
        rule = _fake_rule(
            rule_id=7,
            tool_name_pattern="social-mcp-server/publish_*",
            action=ACTION_AUTO_APPROVE,
            name="auto-approve publish",
        )
        svc, ctx = _build_service(
            platform=_platform_yaml(always_require=["destructive"]),
            rules=[rule],
        )
        with ctx:
            decision = svc.evaluate(
                tool_record=_fake_tool_record(
                    approval_required=True,
                    approval_tags=["destructive"],
                ),
                tool_name="publish_post",
                server_name="social-mcp-server",
                agent=_fake_agent(),
                conversation=None,
            )
        assert decision.action == ACTION_AUTO_APPROVE
        assert decision.source == "ecosystem_rule:7"

    def test_rule_with_required_tags_only_matches_when_all_present(self):
        rule = _fake_rule(
            rule_id=9,
            tool_name_pattern="*",
            required_tags=["destructive", "publish"],
            action=ACTION_AUTO_DENY,
        )
        svc, ctx = _build_service(
            platform=_platform_yaml(always_require=["destructive"]),
            rules=[rule],
        )
        with ctx:
            # Call has only "destructive" — rule needs both tags → no match
            decision = svc.evaluate(
                tool_record=_fake_tool_record(
                    approval_required=True, approval_tags=["destructive"]
                ),
                tool_name="t",
                server_name="s",
                agent=_fake_agent(),
                conversation=None,
            )
        assert decision.source == "platform_default"

    def test_rule_with_agent_filter_only_matches_listed_agents(self):
        rule = _fake_rule(
            rule_id=12,
            tool_name_pattern="*",
            agent_filter=["uncertain-eric"],
            action=ACTION_AUTO_APPROVE,
        )
        svc, ctx = _build_service(
            platform=_platform_yaml(always_require=["t"]),
            rules=[rule],
        )
        with ctx:
            # Wrong agent — rule should not match
            decision_wrong = svc.evaluate(
                tool_record=_fake_tool_record(
                    approval_required=True, approval_tags=["t"]
                ),
                tool_name="x",
                server_name="s",
                agent=_fake_agent(slug="someone-else"),
                conversation=None,
            )
            # Right agent — rule matches
            decision_right = svc.evaluate(
                tool_record=_fake_tool_record(
                    approval_required=True, approval_tags=["t"]
                ),
                tool_name="x",
                server_name="s",
                agent=_fake_agent(slug="uncertain-eric"),
                conversation=None,
            )
        assert decision_wrong.source == "platform_default"
        assert decision_right.source == "ecosystem_rule:12"

    def test_higher_priority_rule_wins_when_both_match(self):
        lo = _fake_rule(rule_id=1, priority=1, action=ACTION_AUTO_DENY)
        hi = _fake_rule(rule_id=2, priority=10, action=ACTION_AUTO_APPROVE)
        # Service uses order_by(priority desc, id asc) — emulate by passing hi first.
        svc, ctx = _build_service(
            platform=_platform_yaml(always_require=["t"]),
            rules=[hi, lo],
        )
        with ctx:
            decision = svc.evaluate(
                tool_record=_fake_tool_record(
                    approval_required=True, approval_tags=["t"]
                ),
                tool_name="x",
                server_name="s",
                agent=_fake_agent(),
                conversation=None,
            )
        assert decision.source == "ecosystem_rule:2"
        assert decision.action == ACTION_AUTO_APPROVE


# ---------------------------------------------------------------------------
# Agent capability bypass
# ---------------------------------------------------------------------------


class TestAgentCapabilityBypass:
    def test_capability_tag_match_auto_approves(self):
        svc, ctx = _build_service(
            platform=_platform_yaml(always_require=["destructive"]),
        )
        with ctx:
            decision = svc.evaluate(
                tool_record=_fake_tool_record(
                    approval_required=True, approval_tags=["destructive"]
                ),
                tool_name="t",
                server_name="s",
                agent=_fake_agent(
                    slug="auditor",
                    capabilities=["approval.bypass.destructive"],
                ),
                conversation=None,
            )
        assert decision.action == ACTION_AUTO_APPROVE
        assert decision.source == "agent_capability:approval.bypass.destructive"

    def test_wildcard_capability_clears_any_tag(self):
        svc, ctx = _build_service(
            platform=_platform_yaml(always_require=["any"]),
        )
        with ctx:
            decision = svc.evaluate(
                tool_record=_fake_tool_record(
                    approval_required=True, approval_tags=["any"]
                ),
                tool_name="t",
                server_name="s",
                agent=_fake_agent(
                    slug="root",
                    capabilities=["approval.bypass.*"],
                ),
                conversation=None,
            )
        assert decision.action == ACTION_AUTO_APPROVE
        assert decision.source == "agent_capability:approval.bypass.*"

    def test_non_matching_capability_falls_through(self):
        svc, ctx = _build_service(
            platform=_platform_yaml(always_require=["destructive"]),
        )
        with ctx:
            decision = svc.evaluate(
                tool_record=_fake_tool_record(
                    approval_required=True, approval_tags=["destructive"]
                ),
                tool_name="t",
                server_name="s",
                agent=_fake_agent(
                    slug="user",
                    capabilities=["approval.bypass.publish"],  # wrong tag
                ),
                conversation=None,
            )
        assert decision.source == "platform_default"


# ---------------------------------------------------------------------------
# Conversation session_config overrides
# ---------------------------------------------------------------------------


class TestConversationOverride:
    def test_auto_approve_tag_via_session_config(self):
        svc, ctx = _build_service(
            platform=_platform_yaml(always_require=["destructive"]),
        )
        with ctx:
            decision = svc.evaluate(
                tool_record=_fake_tool_record(
                    approval_required=True, approval_tags=["destructive"]
                ),
                tool_name="t",
                server_name="s",
                agent=_fake_agent(),
                conversation=_fake_conversation(
                    session_config={
                        "approval": {"auto_approve_tags": ["destructive"]}
                    }
                ),
            )
        assert decision.action == ACTION_AUTO_APPROVE
        assert decision.source == "conversation_session_config:approve"

    def test_auto_deny_tag_via_session_config(self):
        svc, ctx = _build_service(
            platform=_platform_yaml(always_require=["dangerous"]),
        )
        with ctx:
            decision = svc.evaluate(
                tool_record=_fake_tool_record(
                    approval_required=True, approval_tags=["dangerous"]
                ),
                tool_name="t",
                server_name="s",
                agent=_fake_agent(),
                conversation=_fake_conversation(
                    session_config={"approval": {"auto_deny_tags": ["dangerous"]}}
                ),
            )
        assert decision.action == ACTION_AUTO_DENY
        assert decision.source == "conversation_session_config:deny"

    def test_session_glob_against_tool_name(self):
        svc, ctx = _build_service(
            platform=_platform_yaml(always_require=["t"]),
        )
        with ctx:
            decision = svc.evaluate(
                tool_record=_fake_tool_record(
                    approval_required=True, approval_tags=["t"]
                ),
                tool_name="publish_post",
                server_name="social-mcp-server",
                agent=_fake_agent(),
                conversation=_fake_conversation(
                    session_config={
                        "approval": {
                            "auto_approve_tools": ["social-mcp-server/publish_*"]
                        }
                    }
                ),
            )
        assert decision.action == ACTION_AUTO_APPROVE
        assert decision.source == "conversation_session_config:approve"


# ---------------------------------------------------------------------------
# Enforcement mode propagation
# ---------------------------------------------------------------------------


class TestEnforcementPropagation:
    def test_log_only_propagates(self):
        svc, ctx = _build_service(
            platform=_platform_yaml(
                enforcement=ENFORCEMENT_LOG_ONLY,
                always_require=["t"],
            ),
        )
        with ctx:
            decision = svc.evaluate(
                tool_record=_fake_tool_record(
                    approval_required=True, approval_tags=["t"]
                ),
                tool_name="x",
                server_name="s",
                agent=_fake_agent(),
                conversation=None,
            )
        assert decision.enforcement == ENFORCEMENT_LOG_ONLY


# ---------------------------------------------------------------------------
# Fail-safe
# ---------------------------------------------------------------------------


class TestFailSafe:
    def test_unexpected_exception_fails_safe(self):
        svc, ctx = _build_service(platform=_platform_yaml())
        with ctx:
            with patch.object(
                svc, "_evaluate_inner", side_effect=RuntimeError("boom")
            ):
                decision = svc.evaluate(
                    tool_record=_fake_tool_record(approval_required=True),
                    tool_name="t",
                    server_name="s",
                    agent=_fake_agent(),
                    conversation=None,
                )
        assert decision.needs_approval is True
        assert decision.action == ACTION_REQUIRE_HUMAN
        assert decision.source == "policy_resolver_error"
