"""Unit tests for the positive-scope ("allow-list") seed filter.

Covers the safety contract that lets `lf db_seed --only <scope>` run surgically
on an already-seeded DB:
  * empty/unset => unscoped => include everything (back-compat)
  * unknown scope => hard error (fail-closed)
  * section/step gating is driven entirely by the registry
  * a steps-only scope skips the seed_all monolith
"""

import pytest

from modules.seeding.seed_scopes import (
    SECTION_SCOPE_ORDER,
    SEED_SCOPES,
    SeedScope,
    all_scope_names,
    parse_seed_scope,
)


class TestParse:
    def test_empty_is_unscoped(self):
        for raw in (None, "", "   ", ",", " , "):
            scope = parse_seed_scope(raw)
            assert scope.is_scoped is False
            assert scope.label == "all"

    def test_single_scope(self):
        scope = parse_seed_scope("jobs")
        assert scope.is_scoped is True
        assert scope.names == frozenset({"jobs"})
        assert scope.label == "jobs"

    def test_multi_scope_comma_and_whitespace(self):
        assert parse_seed_scope("jobs,skills").names == frozenset({"jobs", "skills"})
        assert parse_seed_scope("jobs skills").names == frozenset({"jobs", "skills"})
        assert parse_seed_scope(" jobs , skills ").names == frozenset({"jobs", "skills"})

    def test_case_insensitive(self):
        assert parse_seed_scope("JOBS").names == frozenset({"jobs"})

    def test_aliases_resolve(self):
        assert parse_seed_scope("job").names == frozenset({"jobs"})
        assert parse_seed_scope("agent").names == frozenset({"agents"})
        assert parse_seed_scope("docs").names == frozenset({"documents"})
        assert parse_seed_scope("memory").names == frozenset({"memories"})

    def test_unknown_scope_fails_closed(self):
        with pytest.raises(ValueError) as exc:
            parse_seed_scope("frobnicate")
        # The message must list the valid scopes so the operator can self-correct.
        assert "frobnicate" in str(exc.value)
        assert "jobs" in str(exc.value)

    def test_one_unknown_among_valid_still_fails(self):
        with pytest.raises(ValueError):
            parse_seed_scope("jobs,frobnicate")

    def test_reads_env_when_raw_is_none(self, monkeypatch):
        monkeypatch.setenv("SEED_ONLY", "mcp")
        assert parse_seed_scope().names == frozenset({"mcp"})
        monkeypatch.delenv("SEED_ONLY", raising=False)
        assert parse_seed_scope().is_scoped is False


class TestUnscopedIncludesEverything:
    def test_sections_and_steps_all_true(self):
        scope = SeedScope()  # default empty == unscoped
        assert scope.includes_section("anything") is True
        assert scope.includes_section("jobs") is True
        assert scope.includes_step("seed_mcp_definitions") is True
        assert scope.includes_step("whatever") is True
        assert scope.runs_seed_all is True


class TestSectionGating:
    def test_jobs_includes_only_job_sections(self):
        scope = parse_seed_scope("jobs")
        assert scope.includes_section("jobs") is True
        assert scope.includes_section("role_job_assignments") is True
        assert scope.includes_section("agents") is False
        assert scope.includes_section("documents") is False

    def test_jobs_excludes_unrelated_steps(self):
        scope = parse_seed_scope("jobs")
        assert scope.includes_step("seed_prompt_templates") is False
        assert scope.includes_step("seed_mcp_definitions") is False

    def test_runs_seed_all_true_for_entity_scope(self):
        assert parse_seed_scope("jobs").runs_seed_all is True
        assert parse_seed_scope("agents").runs_seed_all is True


class TestStepGating:
    def test_mcp_includes_only_mcp_steps(self):
        scope = parse_seed_scope("mcp")
        assert scope.includes_step("seed_mcp_definitions") is True
        assert scope.includes_step("seed_platform_mcp_instances") is True
        assert scope.includes_step("seed_all_agents_mcp_permissions") is True
        assert scope.includes_step("seed_prompt_templates") is False

    def test_steps_only_scope_skips_seed_all(self):
        # --only mcp is infra/config only: the seed_all monolith must not run.
        assert parse_seed_scope("mcp").runs_seed_all is False
        assert parse_seed_scope("prompts").runs_seed_all is False

    def test_mcp_excludes_entity_sections(self):
        scope = parse_seed_scope("mcp")
        assert scope.includes_section("jobs") is False
        assert scope.includes_section("agents") is False


class TestComposite:
    def test_mixed_section_and_step_scope(self):
        scope = parse_seed_scope("jobs,skills")
        # jobs -> section, skills -> step; both must be honored
        assert scope.includes_section("jobs") is True
        assert scope.includes_step("seed_skill_registries") is True
        # and it still runs seed_all (because jobs has sections)
        assert scope.runs_seed_all is True
        # but excludes unrelated phases
        assert scope.includes_section("agents") is False
        assert scope.includes_step("seed_mcp_definitions") is False


class TestRegistryIntegrity:
    def test_every_scope_controls_at_least_one_phase(self):
        for name, d in SEED_SCOPES.items():
            assert d.sections or d.steps, f"scope {name!r} controls no phase"

    def test_scope_name_matches_key(self):
        for name, d in SEED_SCOPES.items():
            assert d.name == name

    def test_all_scope_names_sorted_and_complete(self):
        names = all_scope_names()
        assert names == sorted(SEED_SCOPES)
        assert "jobs" in names

    def test_no_step_owned_by_two_scopes(self):
        # A phase belonging to two scopes would make gating ambiguous; keep the
        # registry a clean partition over step names.
        seen = {}
        for name, d in SEED_SCOPES.items():
            for step in d.steps:
                assert step not in seen, (
                    f"step {step!r} claimed by both {seen[step]!r} and {name!r}"
                )
                seen[step] = name

    def test_no_section_owned_by_two_scopes(self):
        seen = {}
        for name, d in SEED_SCOPES.items():
            for section in d.sections:
                assert section not in seen, (
                    f"section {section!r} claimed by both {seen[section]!r} and {name!r}"
                )
                seen[section] = name


class TestSectionScopes:
    def test_unscoped_returns_empty(self):
        assert SeedScope().section_scopes() == []

    def test_single_section_scope(self):
        assert parse_seed_scope("jobs").section_scopes() == ["jobs"]

    def test_steps_only_scope_has_no_section_scopes(self):
        assert parse_seed_scope("mcp").section_scopes() == []
        assert parse_seed_scope("prompts").section_scopes() == []

    def test_skills_is_both_section_and_step_scope(self):
        scope = parse_seed_scope("skills")
        # section side: dispatched by the executor
        assert scope.section_scopes() == ["skills"]
        assert scope.runs_seed_all is True
        # step side: still filtered in run_seed
        assert scope.includes_step("seed_skill_registries") is True

    def test_returned_in_dependency_order_not_request_order(self):
        # request documents,jobs,agents -> canonical order agents < jobs < documents
        scope = parse_seed_scope("documents,jobs,agents")
        assert scope.section_scopes() == ["agents", "jobs", "documents"]

    def test_mixed_section_and_step_scope_returns_only_section(self):
        # jobs (section) + mcp (steps-only) -> executor only sees jobs
        assert parse_seed_scope("jobs,mcp").section_scopes() == ["jobs"]


class TestSectionScopeOrderIntegrity:
    def test_order_covers_exactly_the_section_bearing_scopes(self):
        section_bearing = {n for n, d in SEED_SCOPES.items() if d.sections}
        assert set(SECTION_SCOPE_ORDER) == section_bearing, (
            "SECTION_SCOPE_ORDER drifted from the registry's section-bearing scopes"
        )

    def test_order_has_no_duplicates(self):
        assert len(SECTION_SCOPE_ORDER) == len(set(SECTION_SCOPE_ORDER))

    def test_every_ordered_name_is_registered(self):
        for name in SECTION_SCOPE_ORDER:
            assert name in SEED_SCOPES
