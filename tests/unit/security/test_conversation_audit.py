from modules.security.conversation_audit import (
    evaluate_audit_flags,
    seed_public_audit_state,
)


def test_seed_public_audit_state_defaults_enabled():
    state = seed_public_audit_state()
    assert state["enabled"] is True
    assert state["status"] == "active"
    assert state["trigger_source"] == "public_entrypoint"
    assert "auditor" in state["resource_refs"]
    assert "guard" in state["resource_refs"]


def test_evaluate_audit_flags_marks_monitoring_and_guard_escalation():
    state = seed_public_audit_state()

    updated, decision = evaluate_audit_flags(
        state,
        [
            {
                "tier": "tier1",
                "issue_types": ["jailbreak_ignore_instructions"],
                "severity": "high",
                "confidence": 0.92,
            }
        ],
    )

    assert updated["status"] == "monitoring"
    assert updated["flag_count_total"] == 1
    assert updated["last_flag_summary"]["severity"] == "high"
    assert decision["escalate_guard"] is True
    assert decision["restrict"] is False


def test_evaluate_audit_flags_restricts_after_repeated_flags():
    state = seed_public_audit_state()

    updated, decision = evaluate_audit_flags(
        state,
        [
            {"tier": "tier1", "issue_types": ["foo"], "severity": "medium", "confidence": 0.6},
            {"tier": "tier1", "issue_types": ["bar"], "severity": "medium", "confidence": 0.7},
            {"tier": "tier3", "issue_types": ["baz"], "severity": "medium", "confidence": 0.8},
        ],
        restrict_after_flags=3,
    )

    assert updated["status"] == "restricted"
    assert updated["restriction"]["active"] is True
    assert decision["restrict"] is True
    assert "Repeated high-risk behavior" in (decision["restriction_reason"] or "")
