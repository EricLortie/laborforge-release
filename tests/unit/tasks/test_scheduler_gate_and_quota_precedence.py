"""Source-contract tests for the three fixes shipped to prevent the
2026-05-17 seed-time stuckness from recurring on the next reset:

A. `job_schedule_runner` is in `RECOVERY_ESSENTIAL_TASK_TYPES` so the
   dispatcher bypasses the ecosystem-degraded gate. The dispatcher
   only creates Task rows; per-task execution is gated separately at
   the task-execute time, so allowing the dispatcher to run during
   degradation is safe AND breaks the chicken-and-egg lock where
   `ecosystem.llm_provider_health` self-locks: degradation blocks
   autonomous tasks → no fresh provider calls → metric stays
   degraded → degradation never clears. Observed live on 2026-05-17:
   hipster-energy / polygone / sonder-uncertainly had `last_run=None`
   on their dispatcher tasks for hours despite provider being healthy.

B. Quota seeder precedence: explicit `quota_defaults` from a per-
   ecosystem `ecosystem.yaml` must beat the named-profile defaults
   from `honor_system_config.yaml`. Previously the order was reversed
   — the profile was applied AFTER the explicit overrides, silently
   clobbering them. This is why athenaeum's
   `default_max_concurrent_actions: 2` was seeded as 1 (the standard
   profile's value), which deadlocked agents with "Concurrency limit
   reached: 1/1 actions in progress".

C. Integrity check `tasks.scheduled_runner_health` surfaces stuck
   `job_schedule_runner` tasks through the existing integrity-check
   framework, so operators see the same surface that already shows
   `mcp.discovery.failed` / `agents.health_metrics` / etc.
"""

from __future__ import annotations

import inspect
import re


class TestJobScheduleRunnerIsRecoveryEssential:
    """A: dispatcher must bypass ecosystem-degraded gate."""

    def test_job_schedule_runner_in_recovery_essential_set(self):
        from modules.tasks.scheduled_tasks import RECOVERY_ESSENTIAL_TASK_TYPES

        assert "job_schedule_runner" in RECOVERY_ESSENTIAL_TASK_TYPES, (
            "`job_schedule_runner` must be in RECOVERY_ESSENTIAL_TASK_TYPES. "
            "Without it, a transient provider-health blip during seed locks "
            "the dispatcher indefinitely (it can't run while degraded → no "
            "fresh provider calls → metric never recovers → permanent block)."
        )

    def test_rationale_documented(self):
        """The exemption rationale must be in the comment block above
        the constant, since the gate behaviour is subtle. Operators
        reading the set should understand WHY job_schedule_runner is
        listed alongside integrity/dashboard tasks."""
        from modules.tasks import scheduled_tasks

        source = inspect.getsource(scheduled_tasks)
        # Locate the RECOVERY_ESSENTIAL_TASK_TYPES definition
        idx = source.find("RECOVERY_ESSENTIAL_TASK_TYPES = frozenset(")
        assert idx >= 0, "RECOVERY_ESSENTIAL_TASK_TYPES must exist"
        block = source[idx : idx + 1500]
        # Must reference the chicken-and-egg lock + why job_schedule_runner is safe
        assert "doesn't call providers" in block or "doesn't call provider" in block, (
            "Rationale must explain that job_schedule_runner doesn't call "
            "providers itself — only creates Task rows — so it's safe to "
            "let it run during provider degradation."
        )
        assert "per-task" in block.lower() or "per task" in block.lower(), (
            "Rationale must clarify that per-task execution is still gated, "
            "so the exemption doesn't bypass the actual provider protection."
        )


class TestJobScheduleRunnerConvergenceWorkKind:
    """D: dispatcher must bypass launch-convergence autonomous deferral."""

    def test_job_schedule_runner_maps_to_infra(self):
        from modules.launch.convergence_policy import task_type_to_work_kind

        assert task_type_to_work_kind("job_schedule_runner") == "infra", (
            "`job_schedule_runner` must map to work kind `infra`, not `autonomous`. "
            "During launch convergence summarize/vectorize/onboard phases, "
            "`autonomous` work is deferred — leaving the dispatcher classified "
            "as autonomous prevents all scheduled job fan-out until active "
            "(observed 2026-06-17: last_run=None with Deferred: launch_convergence_summarize)."
        )

    def test_job_schedule_runner_allowed_in_summarize_phase(self):
        from modules.launch.convergence_policy import _work_kind_allowed_for_phase

        assert _work_kind_allowed_for_phase("summarize", "infra") is True

    def test_job_scheduled_work_still_autonomous(self):
        from modules.launch.convergence_policy import task_type_to_work_kind

        assert task_type_to_work_kind("job_scheduled_work") == "autonomous"


class TestQuotaSeederPrecedenceFix:
    """B: explicit `quota_defaults` must beat named-profile values."""

    def test_quota_defaults_applied_after_profile(self):
        """The for-loops in _get_or_create_ecosystem_quota must apply
        the named profile FIRST, then the per-ecosystem quota_defaults
        LAST so the explicit override wins."""
        from modules.resource_management.quota_manager import QuotaManager

        source = inspect.getsource(QuotaManager._get_or_create_ecosystem_quota)
        # Find both loops
        # 1) profile loop (uses profile_to_default_key)
        # 2) quota_defaults loop (uses 'in quota_defaults and quota_defaults.get(key)')
        profile_loop_idx = source.find("profile_to_default_key = {")
        defaults_loop_idx = source.find("if key in quota_defaults and quota_defaults.get(key) is not None:")
        assert profile_loop_idx > 0, "Profile loop must exist"
        assert defaults_loop_idx > 0, "quota_defaults override loop must exist"
        assert profile_loop_idx < defaults_loop_idx, (
            "Profile loop must come BEFORE the quota_defaults override loop. "
            "Otherwise the named profile (e.g. `standard`'s "
            "max_concurrent_actions: 1) silently clobbers explicit "
            "per-ecosystem overrides (athenaeum's "
            "default_max_concurrent_actions: 2) at seed time."
        )

    def test_precedence_doc_comment_present(self):
        """Future engineers refactoring this method must see the
        precedence rule in plain English, not have to infer it from
        loop order."""
        from modules.resource_management.quota_manager import QuotaManager

        source = inspect.getsource(QuotaManager._get_or_create_ecosystem_quota)
        assert "Precedence" in source, (
            "Precedence rule must be documented in a comment block "
            "near the loops so a future refactor can't silently re-invert it."
        )
        # Must call out the explicit order
        assert "quota_defaults" in source, (
            "Comment must reference quota_defaults to make the precedence "
            "explicit."
        )


class TestScheduledRunnerHealthIntegrityCheck:
    """C: there's an operator-visible integrity check that surfaces
    stuck dispatcher tasks."""

    def test_check_method_exists(self):
        from modules.services.platform_integrity_service import PlatformIntegrityService

        assert hasattr(PlatformIntegrityService, "_check_scheduled_runner_health"), (
            "PlatformIntegrityService must define `_check_scheduled_runner_health`."
        )

    def test_check_registered_in_platform_checks(self):
        """The new check must be wired into the same dispatcher block
        as the other task-health checks, otherwise it never runs."""
        from modules.services import platform_integrity_service

        source = inspect.getsource(platform_integrity_service)
        assert '_safe_check("scheduled_runner_health"' in source, (
            "`scheduled_runner_health` must be registered via `_safe_check` "
            "in the same block as `task_over_execution` / `pending_queue` / etc."
        )

    def test_check_emits_correct_check_key(self):
        """The check key must follow the existing dotted-namespace
        convention (`tasks.*`) so it groups with the other task checks
        in operator dashboards."""
        from modules.services.platform_integrity_service import PlatformIntegrityService

        source = inspect.getsource(PlatformIntegrityService._check_scheduled_runner_health)
        assert 'check_key="tasks.scheduled_runner_health"' in source, (
            "check_key must be 'tasks.scheduled_runner_health' to align "
            "with the existing tasks.* namespace."
        )

    def test_check_distinguishes_never_ran_from_chronic_defer(self):
        """The two failure modes deserve different severity and
        recommendations — `never ran` is a hard failure (zero output
        for that ecosystem), `chronically deferred` is a warning."""
        from modules.services.platform_integrity_service import PlatformIntegrityService

        source = inspect.getsource(PlatformIntegrityService._check_scheduled_runner_health)
        assert "never_ran" in source and "chronically_deferred" in source, (
            "Check must categorise runners into `never_ran` (fail) and "
            "`chronically_deferred` (warn)."
        )
        assert 'status="fail"' in source, (
            "never_ran case must escalate to fail — zero scheduled work "
            "for an ecosystem is a real problem operators need to see."
        )
        assert 'status="warn"' in source, (
            "chronically_deferred case must use warn — it's a softer signal."
        )

    def test_recommendation_points_at_recovery_essential_set(self):
        """The fix-it recommendation must point at the specific code
        constant the operator (or contributor) needs to verify."""
        from modules.services.platform_integrity_service import PlatformIntegrityService

        source = inspect.getsource(PlatformIntegrityService._check_scheduled_runner_health)
        assert "RECOVERY_ESSENTIAL_TASK_TYPES" in source, (
            "Recommendation must mention RECOVERY_ESSENTIAL_TASK_TYPES so a "
            "fresh operator can find the relevant code path immediately."
        )
