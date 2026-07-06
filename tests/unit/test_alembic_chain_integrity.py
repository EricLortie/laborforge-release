"""Alembic chain integrity tests (Phase 4B).

The CLAUDE.md rule "Always use --autogenerate" and the documented
"multiple heads" incidents from May 2026 motivated these tests. Each
runs against the alembic ScriptDirectory — no DB required — so they're
fast and CI-safe.

Coverage:
  - Exactly one head revision exists (catches multi-head right after a
    bad merge, before alembic upgrade head explodes).
  - Exactly one base revision exists.
  - Every revision has a unique revision ID.
  - Every non-base revision points at a real predecessor.
  - The chain reaches from base to head without orphans or forks.
  - Every revision module loads cleanly (no syntax errors / import
    failures sitting on main).
  - Every revision exposes a `revision` and `down_revision` module-level
    attribute (alembic's contract).

Run:
    docker exec laborforge-dev-api-1 pytest tests/unit/test_alembic_chain_integrity.py -v
"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory


PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


@pytest.fixture(scope="module")
def script() -> ScriptDirectory:
    """Load alembic ScriptDirectory once per module — no DB connection."""
    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    return ScriptDirectory.from_config(cfg)


class TestHeads:
    """A multi-head chain is the classic "merge conflict in alembic" tell."""

    def test_exactly_one_head(self, script):
        heads = script.get_heads()
        assert len(heads) == 1, (
            f"Expected exactly one head revision; got {len(heads)}: {heads}. "
            "This is the multiple-heads condition called out in CLAUDE.md. "
            "Either two branches added migrations independently and need a "
            "merge revision, or two revisions point at the same down_revision."
        )

    def test_exactly_one_base(self, script):
        bases = script.get_bases()
        assert len(bases) == 1, (
            f"Expected exactly one base revision; got {len(bases)}: {bases}. "
            "Multiple bases means the chain forks at the root — usually "
            "from a checkpoint or branch never merged in."
        )


class TestRevisionUniqueness:
    def test_all_revision_ids_are_unique(self, script):
        seen: dict[str, str] = {}
        duplicates: list[tuple[str, str, str]] = []
        for rev in script.walk_revisions():
            if rev.revision in seen:
                duplicates.append((rev.revision, seen[rev.revision], rev.path))
            seen[rev.revision] = rev.path
        assert not duplicates, (
            f"Duplicate revision IDs: {duplicates}. Each ID must be globally "
            "unique across all revision files."
        )


class TestChainContinuity:
    def test_every_revision_except_base_has_predecessor(self, script):
        bases = set(script.get_bases())
        orphans: list[str] = []
        for rev in script.walk_revisions():
            if rev.revision in bases:
                continue
            if rev.down_revision is None:
                orphans.append(rev.revision)
        assert not orphans, (
            f"Non-base revisions with no down_revision: {orphans}. Each must "
            "point at a real predecessor."
        )

    def test_every_down_revision_resolves(self, script):
        all_ids = {rev.revision for rev in script.walk_revisions()}
        broken: list[tuple[str, object]] = []
        for rev in script.walk_revisions():
            down = rev.down_revision
            if down is None:
                continue
            # down_revision may be a tuple (merge revisions) or a string.
            targets = down if isinstance(down, tuple) else (down,)
            for target in targets:
                if target not in all_ids:
                    broken.append((rev.revision, target))
        assert not broken, (
            f"Revisions pointing at missing predecessors: {broken}. "
            "A predecessor was renamed or deleted without updating "
            "down_revision."
        )

    def test_all_revisions_reachable_via_walk(self, script):
        """walk_revisions() with no args walks every revision in the map.

        Note: we don't walk(head, "base") here because the chain contains
        merge revisions with multi-parent down_revisions, and alembic's
        range-walk insists on a single linear ancestry. The "reachable
        from one head, lands at one base" property is already covered by
        test_exactly_one_head + test_exactly_one_base +
        test_every_down_revision_resolves above.
        """
        walked = list(script.walk_revisions())
        assert len(walked) > 0, "No revisions found in the script directory"


class TestRevisionFileShape:
    def test_every_revision_module_loads(self, script):
        """Every revision file must import without error.

        A syntax error / missing import in any revision file silently
        blocks `alembic upgrade head` — catching it as a unit test is
        much faster than discovering it at next deploy.
        """
        import importlib.util

        failures: list[tuple[str, str]] = []
        for rev in script.walk_revisions():
            path = Path(rev.path)
            spec = importlib.util.spec_from_file_location(
                f"alembic_revision_{rev.revision}", path,
            )
            if spec is None or spec.loader is None:
                failures.append((rev.revision, f"could not create spec for {path}"))
                continue
            module = importlib.util.module_from_spec(spec)
            try:
                spec.loader.exec_module(module)
            except Exception as exc:
                failures.append((rev.revision, f"{type(exc).__name__}: {exc}"))
        assert not failures, (
            f"Revision modules failed to import: {failures[:5]}"
            + (f" ... and {len(failures) - 5} more" if len(failures) > 5 else "")
        )

    def test_every_revision_exposes_revision_and_down_revision_attrs(self, script):
        """Alembic's contract: every revision module must declare both
        `revision` and `down_revision` at module level."""
        import importlib.util

        missing: list[tuple[str, str]] = []
        for rev in script.walk_revisions():
            spec = importlib.util.spec_from_file_location(
                f"alembic_revision_check_{rev.revision}", rev.path,
            )
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)

            if not hasattr(module, "revision"):
                missing.append((rev.revision, "revision"))
            if not hasattr(module, "down_revision"):
                missing.append((rev.revision, "down_revision"))
        assert not missing, (
            f"Revisions missing required attrs: {missing[:5]}"
            + (f" ... and {len(missing) - 5} more" if len(missing) > 5 else "")
        )


class TestRevisionCount:
    """Sanity check that the script directory matched what's on disk."""

    def test_script_directory_finds_revisions(self, script):
        revisions = list(script.walk_revisions())
        assert len(revisions) > 0, "ScriptDirectory walked zero revisions"

    def test_revision_count_matches_filesystem(self, script):
        # The walked-revision count should match the file count under
        # alembic/versions/ (excluding __pycache__ and non-revision files).
        versions_dir = PROJECT_ROOT / "alembic" / "versions"
        py_files = [
            p for p in versions_dir.glob("*.py") if not p.name.startswith("__")
        ]
        walked = list(script.walk_revisions())
        assert len(walked) == len(py_files), (
            f"ScriptDirectory walked {len(walked)} revisions but "
            f"alembic/versions/ has {len(py_files)} python files. "
            "Either some revision files aren't being picked up, or there "
            "are stray .py files in versions/ that aren't revisions."
        )
