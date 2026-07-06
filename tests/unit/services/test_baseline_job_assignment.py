"""The baseline-job assignment resolver is the runtime-convergence twin of the
YAML seeder's seed_assignment logic. The pure pieces (universality detection +
per-rule agent matching) are tested here; the DB glue verifies in the stack pass.
"""
from modules.services.baseline_job_assignment_service import (
    capability_overlap_ratio,
    is_universal_baseline,
    universal_excluded_slugs,
    resolve_rule_target_ids,
    resolve_targets_for_ecosystem,
)


# Lightweight agent fixtures (id, slug, capabilities, tags, is_platform_agent)
AGENTS = [
    {"id": 1, "slug": "alpha", "capabilities": ["content.read", "memory.recall"], "tags": ["exec"], "is_platform_agent": False},
    {"id": 2, "slug": "beta", "capabilities": ["workflow.*"], "tags": ["ops"], "is_platform_agent": False},
    {"id": 3, "slug": "guard", "capabilities": ["admin.diagnostics"], "tags": ["security"], "is_platform_agent": True},
]


# --- universality detection -------------------------------------------------

def test_universal_when_all_rules_bare_match_all():
    sa = [{"ecosystem_slug": "a", "match_all": True}, {"ecosystem_slug": "b", "match_all": True}]
    assert is_universal_baseline(sa) is True


def test_match_all_with_exclude_is_still_universal():
    assert is_universal_baseline([{"match_all": True, "exclude_agents": ["bot"]}]) is True


def test_capability_or_tag_rule_is_not_universal():
    assert is_universal_baseline([{"ecosystem_slug": "a", "auto_capability_match": True}]) is False
    assert is_universal_baseline([{"match_all": True}, {"match_tags": ["exec"]}]) is False


def test_empty_assignments_not_universal():
    assert is_universal_baseline([]) is False
    assert is_universal_baseline(None) is False


def test_universal_excluded_slugs_collected():
    sa = [{"match_all": True, "exclude_agents": ["bot"]}, {"match_all": True, "exclude_agents": ["ghost", "bot"]}]
    assert universal_excluded_slugs(sa) == {"bot", "ghost"}


# --- capability overlap -----------------------------------------------------

def test_overlap_exact_and_wildcard_and_category():
    # agent has content.read + memory.recall
    assert capability_overlap_ratio(["content.read"], ["content.read"]) == 1.0
    # agent wildcard backs a specific required
    assert capability_overlap_ratio(["content.*"], ["content.read"]) == 1.0
    # agent bare category backs a specific required
    assert capability_overlap_ratio(["content"], ["content.read"]) == 1.0
    # half of the required satisfied
    assert capability_overlap_ratio(["content.read"], ["content.read", "memory.recall"]) == 0.5


def test_overlap_empty_required_is_zero():
    assert capability_overlap_ratio(["content.read"], []) == 0.0


# --- per-rule resolution ----------------------------------------------------

def test_match_all_targets_every_agent():
    assert resolve_rule_target_ids(AGENTS, {"match_all": True}) == {1, 2, 3}


def test_match_all_honours_exclude():
    assert resolve_rule_target_ids(AGENTS, {"match_all": True, "exclude_agents": ["guard"]}) == {1, 2}


def test_system_and_non_system_split():
    assert resolve_rule_target_ids(AGENTS, {"match_system_agents": True}) == {3}
    assert resolve_rule_target_ids(AGENTS, {"match_non_system_agents": True}) == {1, 2}


def test_explicit_agent_slug():
    assert resolve_rule_target_ids(AGENTS, {"agent_slug": "beta"}) == {2}


def test_match_tags_any_vs_all():
    assert resolve_rule_target_ids(AGENTS, {"match_tags": ["exec", "ops"]}) == {1, 2}
    assert resolve_rule_target_ids(AGENTS, {"match_tags": ["exec", "ops"], "match_mode": "all"}) == set()
    assert resolve_rule_target_ids(AGENTS, {"match_tags": ["exec"], "match_mode": "all"}) == {1}


def test_match_capabilities_explicit():
    assert resolve_rule_target_ids(AGENTS, {"match_capabilities": ["workflow.trigger"]}) == {2}  # beta has workflow.*


def test_auto_capability_match_ratio():
    rule = {"auto_capability_match": True, "min_match_ratio": 0.5}
    # required content.read+memory.recall: alpha satisfies both (1.0), beta neither, guard neither
    assert resolve_rule_target_ids(AGENTS, rule, required_capabilities=["content.read", "memory.recall"]) == {1}


# --- per-ecosystem union ----------------------------------------------------

def test_resolve_for_ecosystem_filters_by_slug_and_unions():
    sa = [
        {"ecosystem_slug": "home", "match_non_system_agents": True},  # -> 1,2
        {"ecosystem_slug": "other", "match_all": True},               # filtered out
        {"match_system_agents": True},                                # general -> 3
    ]
    assert resolve_targets_for_ecosystem(AGENTS, sa, ecosystem_slug="home") == {1, 2, 3}


def test_resolve_for_ecosystem_no_matching_rule_is_empty():
    sa = [{"ecosystem_slug": "elsewhere", "match_all": True}]
    assert resolve_targets_for_ecosystem(AGENTS, sa, ecosystem_slug="home") == set()
