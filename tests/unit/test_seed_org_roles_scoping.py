"""Unit tests for org-chart scoping under filtered seed contracts.

org_roles.yaml describes the full platform org chart; filtered profiles
(oss_minimal, SEED_ECOSYSTEM_SLUGS subsets) seed only some ecosystems.
The scoping helper must drop entries targeting absent ecosystems while
keeping role definitions global — without mutating the input config.
"""

import copy

from modules.seed_org_roles import _scope_org_config_to_seeded_ecosystems


def _full_config():
    return {
        "roles": [
            {
                "slug": "admin",
                "seed_assignments": [
                    {"ecosystem_slug": "admin", "agent_slug": "admin"},
                    {"ecosystem_slug": "brand", "agent_slug": "the-manager"},
                    {
                        "ecosystem_slug": "admin",
                        "agent_ecosystem_slug": "social",
                        "agent_slug": "the-host",
                    },
                ],
            },
            {"slug": "support", "seed_assignments": []},
        ],
        "routing_rules": [{"slug": "platform_rule", "target_role_slug": "admin"}],
        "ecosystem_routing_rules": [
            {"slug": "r1", "ecosystem_slug": "admin", "target_role_slug": "admin"},
            {"slug": "r2", "ecosystem_slug": "brand", "target_role_slug": "support"},
        ],
        "seed_delegations": [
            {"ecosystem_slug": "brand", "from_agent_slug": "a", "to_agent_slug": "b"},
            {
                "ecosystem_slug": "admin",
                "from_agent_slug": "a",
                "to_agent_slug": "b",
                "to_agent_ecosystem_slug": "social",
            },
        ],
        "seed_frontend_slots": [
            {"ecosystem_slug": "admin", "slot_name": "hero"},
            {"ecosystem_slug": "hipster-energy", "slot_name": "hero"},
        ],
    }


def test_scoping_drops_absent_ecosystem_entries_keeps_role_definitions():
    config = _full_config()
    original = copy.deepcopy(config)

    scoped, skipped, scoped_out = _scope_org_config_to_seeded_ecosystems(
        config, {"admin"}
    )

    # Role definitions are global — all kept.
    assert [r["slug"] for r in scoped["roles"]] == ["admin", "support"]
    # Only the assignment fully inside the seeded set survives; the
    # cross-ecosystem assignment whose agent home is absent is dropped.
    assert scoped["roles"][0]["seed_assignments"] == [
        {"ecosystem_slug": "admin", "agent_slug": "admin"}
    ]
    # Platform-wide routing rules reference only roles — untouched.
    assert scoped["routing_rules"] == original["routing_rules"]
    assert [r["slug"] for r in scoped["ecosystem_routing_rules"]] == ["r1"]
    # brand delegation dropped; admin delegation with absent cross-eco
    # target dropped too.
    assert scoped["seed_delegations"] == []
    assert scoped["seed_frontend_slots"] == [
        {"ecosystem_slug": "admin", "slot_name": "hero"}
    ]

    assert skipped == {
        "seed_assignments": 2,
        "ecosystem_routing_rules": 1,
        "seed_delegations": 2,
        "seed_frontend_slots": 1,
    }
    assert scoped_out == {"brand", "social", "hipster-energy"}

    # Input config must not be mutated (full-profile callers reuse it).
    assert config == original


def test_scoping_is_noop_when_all_ecosystems_seeded():
    config = _full_config()
    known = {"admin", "brand", "social", "hipster-energy"}

    scoped, skipped, scoped_out = _scope_org_config_to_seeded_ecosystems(config, known)

    assert scoped["roles"][0]["seed_assignments"] == config["roles"][0]["seed_assignments"]
    assert scoped["ecosystem_routing_rules"] == config["ecosystem_routing_rules"]
    assert scoped["seed_delegations"] == config["seed_delegations"]
    assert scoped["seed_frontend_slots"] == config["seed_frontend_slots"]
    assert not any(skipped.values())
    assert scoped_out == set()


def test_entries_with_missing_ecosystem_slug_are_kept_for_strict_validation():
    config = {
        "roles": [
            {
                "slug": "admin",
                "seed_assignments": [{"agent_slug": "admin"}],
            }
        ],
        "seed_frontend_slots": [{"slot_name": "hero"}],
    }

    scoped, skipped, scoped_out = _scope_org_config_to_seeded_ecosystems(
        config, {"admin"}
    )

    # Malformed entries still flow to the strict validator unchanged.
    assert scoped["roles"][0]["seed_assignments"] == [{"agent_slug": "admin"}]
    assert scoped["seed_frontend_slots"] == [{"slot_name": "hero"}]
    assert not any(skipped.values())
    assert scoped_out == set()
