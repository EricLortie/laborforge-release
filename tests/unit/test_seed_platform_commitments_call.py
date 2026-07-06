"""Tests for the CLI seed's platform-commitments call.

Pins the fix audited in the 2026-06-01 post-seed inspection:
``run_seed.py`` must explicitly call ``seed_platform_commitments``
because ``PlatformBootstrapService.run`` is only triggered by the
HTTP ``/api/platform-setup`` endpoint, not by the CLI seed flow. Live
observation showed 0 ``scope='platform'`` rows in
``ecosystem_commitments`` after a full CLI reset+seed despite 13
ecosystem-scoped commitments seeding fine.

Drift guard via source introspection so future changes that drop the
call show up loud.
"""

from __future__ import annotations

from pathlib import Path


_RUN_SEED = Path("scripts/seed/run_seed.py")


def _read_run_seed_source() -> str:
    return _RUN_SEED.read_text(encoding="utf-8")


class TestPlatformCommitmentsCallSiteExists:
    def test_seed_platform_commitments_imported(self):
        source = _read_run_seed_source()
        assert "from modules.services.commitment_seeder_service import" in source, (
            "run_seed.py must import from commitment_seeder_service to "
            "seed platform-scope commitments"
        )
        assert "seed_platform_commitments" in source, (
            "run_seed.py must call seed_platform_commitments — without "
            "it the ecosystem_commitments table has zero platform-scope "
            "rows after a CLI reset+seed, breaking auto-match for every "
            "platform commitment_type (ethical_escalation_channel, "
            "endangered_persons_protocol, agent_chat_policy_transparency, "
            "etc.)"
        )

    def test_call_runs_after_seeder_seed_all(self):
        """Platform commitments must seed AFTER YAMLSeeder.seed_all so
        the ecosystems referenced by ``scope='ecosystem'`` rows already
        exist (the seeder upserts on ``(scope, ecosystem_id,
        commitment_type)``). The new call site is positioned at step 3d,
        well after ``seeder.seed_all`` at step 1."""
        source = _read_run_seed_source()
        seed_all_pos = source.find("seeder.seed_all(")
        platform_commit_pos = source.find("seed_platform_commitments(db)")
        assert seed_all_pos > 0, "seeder.seed_all call not found"
        assert platform_commit_pos > 0, (
            "seed_platform_commitments call not found in run_seed.py"
        )
        assert seed_all_pos < platform_commit_pos, (
            "seed_platform_commitments must come AFTER seeder.seed_all"
        )

    def test_call_wrapped_in_try_except(self):
        """Best-effort: failure here must not abort the rest of the
        seed. Same pattern as adjacent steps (3a / 3b / 3c)."""
        source = _read_run_seed_source()
        idx = source.find("seed_platform_commitments(db)")
        assert idx > 0
        ctx = source[max(0, idx - 400) : idx + 400]
        assert "try:" in ctx, "Platform-commit seed must be wrapped in try:"
        assert "except Exception" in ctx, "Platform-commit seed must catch Exception"
        assert "db.rollback()" in ctx, (
            "Platform-commit seed failure must rollback its own work"
        )
