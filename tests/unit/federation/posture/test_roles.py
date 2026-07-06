"""Governance-role registry matching (config-driven, no hardcoded names)."""

from __future__ import annotations

import textwrap

from modules.federation.posture.roles import load_governance_roles


def _roles_for(roles, *, slug, capabilities=None, tags=None):
    return sorted(
        r.role
        for r in roles
        if r.matches(slug=slug, capabilities=capabilities or [], tags=tags or [])
    )


def test_shipped_config_matches_the_three_seed_agents():
    """Uses the agents' REAL live capabilities/tags as seeded into the DB — the
    matcher runs against the agent row, not the package manifest. (The two
    vocabularies differ: live caps are taxonomy-style, e.g. consent.*)."""
    roles = load_governance_roles()
    assert roles, "shipped federation_posture.yaml should define governance roles"

    # Ethicist — taxonomy consent.* caps and/or 'ethics' tag
    assert "ethics_oversight" in _roles_for(
        roles,
        slug="ethicist",
        capabilities=["content.create", "consent.classify_condition", "consent.escalate_condition"],
        tags=["ethics", "safety", "governance", "philosophy"],
    )
    # Robopsychologist — distinguished by its tags (caps are generic + consent.*)
    assert "agent_psychology" in _roles_for(
        roles,
        slug="robopsychologist",
        capabilities=["content.summarize", "consent.classify_condition"],
        tags=["psychology", "cognition", "behavioral-analysis", "coaching"],
    )
    # Philosopher — generic caps; distinguished by tags
    assert "governance_philosophy" in _roles_for(
        roles,
        slug="philosopher",
        capabilities=["content.create", "social.post", "memory.persist"],
        tags=["philosophy", "epistemology", "public-intellectual", "systems-thinking"],
    )


def test_unrelated_agent_matches_nothing():
    roles = load_governance_roles()
    assert _roles_for(roles, slug="summarizer", capabilities=["content.summarize"], tags=["utility"]) == []


def test_tenant_agent_with_governance_capability_is_picked_up():
    """Extensibility: any agent declaring a governance capability counts —
    not just the seeded platform ones."""
    roles = load_governance_roles()
    assert "ethics_oversight" in _roles_for(
        roles, slug="some-tenant-compliance-bot", capabilities=["consent_auditing"]
    )


def test_custom_config_path_overrides(tmp_path):
    cfg = tmp_path / "federation_posture.yaml"
    cfg.write_text(
        textwrap.dedent(
            """
            schema_version: 1
            governance_roles:
              - role: custom_role
                title: Custom
                description: test
                match:
                  slugs_any: [special-agent]
            """
        ).strip(),
        encoding="utf-8",
    )
    roles = load_governance_roles(config_path=cfg)
    assert [r.role for r in roles] == ["custom_role"]
    assert _roles_for(roles, slug="special-agent") == ["custom_role"]
    assert _roles_for(roles, slug="other") == []
