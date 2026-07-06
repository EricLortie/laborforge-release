"""Convergence guardrail: flag direct ORM writes for converged entities.

The platform routes all writes to converged entities (Agent, Ecosystem,
LangGraphWorkflow, the Job entity graph, Skill) through
``modules.services.entity_management.*Service`` so a row created via one
door (REST / MCP / Seeder / Importer) is bit-identical to one created
via another. See ``docs/architecture/WRITE_SPINE_CONVERGENCE.md``.

This script scans the codebase for direct-ORM-write patterns --
``db.add(Agent(...))``, ``session.add(LangGraphWorkflow(...))``, etc. --
outside of the allow-list (the services themselves + a small set of
files that legitimately bypass the services for narrow, documented
reasons). Net-new findings should be treated as PR-blockers: route the
write through the service or extend the service to handle the case.

Run from the repo root:

    python scripts/maintenance/check_direct_orm_writes.py

Exit code 0 = no findings (or only findings in allow-listed files).
Exit code 1 = findings outside the allow-list (CI should fail).

Pass ``--json`` for machine-readable output to wire into CI dashboards.
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set


# Entity classes that must be written through entity_management services.
WATCHED_ENTITIES: Set[str] = {
    # Ecosystem + agent spine
    "Agent",
    "Ecosystem",
    "Skill",
    # Tenant plugins (runnable code) -- must route through PluginService
    "TenantPlugin",
    # Workflow
    "LangGraphWorkflow",
    # Job entity graph
    "JobTemplate",
    "JobRelease",
    "JobInstall",
    "AgentJobAssignment",
    # Agent operating modes (authored posture entity)
    "OperatingMode",
    # Prompt templates (cascading per-ecosystem overrides)
    "SystemPromptTemplate",
    # MCP topology
    "MCPServerInstance",
    # Social topology
    "SocialRoom",
    # Agent memory -- must route through LaborForgeMemoryStore so the
    # embedding pipeline, write classifier (duplicate/supersedes/
    # contradicts), tsvector indexing, and cache invalidation all fire.
    # The CLAUDE.md memory rule has documented this since launch; this
    # entry makes the rule machine-enforced.
    "AgentMemory",
}


# Files where direct ORM writes are LEGITIMATE. Either the file IS the
# service spine (entity_management/*), or it owns a specific bypass
# documented in the WRITE_SPINE_CONVERGENCE plan.
#
# Paths are stored as POSIX-style fragments matched against the file's
# repo-relative path. A file is allow-listed when its path STARTS WITH
# or CONTAINS any of these fragments.
ALLOW_LIST_PREFIXES: Sequence[str] = (
    # The services themselves -- they are the canonical write spine.
    "modules/services/entity_management/",
    # Frozen historical state. Alembic migrations write rows directly
    # against the historical schema and must not be retroactively
    # routed through current services.
    "alembic/versions/",
    "alembic/frozen_schemas/",
    # Tests fixture rows + factories.
    "tests/",
    # Ad-hoc scripts: backfills, one-off ops. Each script is reviewed
    # at merge time on its own merits; not part of the steady-state
    # write spine.
    "scripts/",
    # Frontend doesn't write Python ORM.
    "frontend/",
)


# Per-file overrides for files that have a narrow legitimate bypass.
# Each entry is a (path_fragment, list-of-entities) pair: writes for those
# entities are tolerated in that file. New files must NOT be added to this
# list without an accompanying note in WRITE_SPINE_CONVERGENCE.md.
ALLOW_LIST_FILES: dict = {
    # Migration helpers + import path that operate on raw rows during
    # data migration / restore. These are not steady-state code paths.
    "modules/migration/migrator.py": {
        "Agent", "Ecosystem", "Skill", "LangGraphWorkflow",
        "JobTemplate", "JobRelease", "JobInstall", "AgentJobAssignment",
    },
    "modules/import_data.py": {
        "Agent", "Ecosystem", "Skill", "LangGraphWorkflow",
        "JobTemplate", "JobRelease", "JobInstall", "AgentJobAssignment",
    },
    # Specific seeders that operate on entities not yet covered by a
    # convergence service. Remove the entry once the service exists.
    "modules/seed_complete_database.py": {
        "Agent", "Ecosystem", "Skill", "JobTemplate", "JobRelease",
        "JobInstall", "AgentJobAssignment", "SystemPromptTemplate",
        "MCPServerInstance", "SocialRoom",
    },
    # AgentMemory bypass paths. Each is a documented, narrow case
    # where the platform writes ``AgentMemory`` rows directly rather
    # than through ``LaborForgeMemoryStore.put()``:
    #
    #   * ``ecosystem_importer.py`` -- bundle restore on the
    #     ``import_ecosystem_from_zip`` path. Already-classified
    #     memories; running the classifier again would re-fire dup
    #     detection on every round-trip.
    #   * ``tenant_state_import.py`` -- the standalone tenant-restore
    #     equivalent of the above. Same rationale.
    #   * ``runtime_data_importer.py`` -- legacy import wrapper.
    #   * ``federation/environment_operations.py`` -- cross-environment
    #     promote moves already-classified rows wholesale.
    #   * ``seeding/launch_proof_seeder.py`` -- platform-generated
    #     seed memories that don't carry user-authored content.
    #     Tracked for replacement (audit gap #5: these are templated
    #     system prompts misclassified as memory).
    # Baseline job provisioning writes ``AgentJobAssignment`` join rows in
    # bulk. This is a documented bypass, not an ad-hoc write:
    #   * ``AgentJobAssignment`` is a pure association row (agent_id +
    #     job_install_id) with no service-owned defaults, hooks, or
    #     versioning to converge -- the reasons watched entities route
    #     through services don't apply to it.
    #   * The convergence spine itself DELEGATES here -- ``AgentService``
    #     (post-agent-create) and ``EcosystemInitializationService``
    #     (post-ecosystem-create) both call it. Routing its bulk loop back
    #     through ``JobService.assign_install_to_agent`` one row at a time
    #     would add per-row overhead for no convergence gain.
    #   * Writes are idempotent (guarded by an existence check).
    "modules/services/baseline_job_assignment_service.py": {"AgentJobAssignment"},
    "modules/services/ecosystem_importer.py": {"AgentMemory"},
    "modules/export/tenant_state_import.py": {"AgentMemory"},
    "modules/import_migration/runtime_data_importer.py": {"AgentMemory"},
    "modules/federation/environment_operations.py": {"AgentMemory"},
    "modules/seeding/launch_proof_seeder.py": {"AgentMemory"},
}


@dataclass
class Finding:
    """One direct-ORM-write site that fell outside the allow-list."""

    file: str
    lineno: int
    entity: str
    sink: str  # "db.add" or "session.add" etc.

    def to_text(self) -> str:
        return f"{self.file}:{self.lineno}  {self.sink}({self.entity}(...))"

    def to_dict(self) -> dict:
        return {
            "file": self.file,
            "lineno": self.lineno,
            "entity": self.entity,
            "sink": self.sink,
        }


@dataclass
class ScanResult:
    findings: List[Finding] = field(default_factory=list)
    files_scanned: int = 0
    files_skipped_allowlist: int = 0


def _is_path_in_allow_list(rel_path: str) -> bool:
    """Whole-file allow-list check (services + tests + scripts etc.)."""
    rel_path = rel_path.replace("\\", "/")
    return any(rel_path.startswith(prefix) or f"/{prefix}" in rel_path
               for prefix in ALLOW_LIST_PREFIXES)


def _file_entity_allowlist(rel_path: str) -> Set[str]:
    """Per-file allow-list (a small set of files have narrow bypasses)."""
    rel_path = rel_path.replace("\\", "/")
    for fragment, entities in ALLOW_LIST_FILES.items():
        if rel_path.endswith(fragment) or f"/{fragment}" in rel_path:
            return set(entities)
    return set()


class _OrmWriteVisitor(ast.NodeVisitor):
    """AST walker that records direct ORM CREATE patterns.

    Catches both inline and two-step shapes:

      - ``db.add(Agent(...))``
      - ``eco = Ecosystem(...); db.add(eco)``
    """

    def __init__(self, entity_allowlist: Set[str]) -> None:
        self.findings: List[Finding] = []
        self._entity_allowlist = entity_allowlist
        self._watched_ctor_vars: Dict[str, str] = {}

    def visit_Assign(self, node: ast.Assign) -> None:  # noqa: N802
        if (
            len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Name)
            and node.value.func.id in WATCHED_ENTITIES
            and node.value.func.id not in self._entity_allowlist
        ):
            self._watched_ctor_vars[node.targets[0].id] = node.value.func.id
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:  # noqa: N802
        if (
            isinstance(node.func, ast.Attribute)
            and node.func.attr == "add"
            and node.args
        ):
            entity: Optional[str] = None
            if (
                isinstance(node.args[0], ast.Call)
                and isinstance(node.args[0].func, ast.Name)
                and node.args[0].func.id in WATCHED_ENTITIES
                and node.args[0].func.id not in self._entity_allowlist
            ):
                entity = node.args[0].func.id
            elif isinstance(node.args[0], ast.Name):
                entity = self._watched_ctor_vars.get(node.args[0].id)
                if entity in self._entity_allowlist:
                    entity = None

            if entity:
                sink = _format_sink(node.func)
                self.findings.append(Finding(
                    file="",
                    lineno=node.lineno,
                    entity=entity,
                    sink=sink,
                ))
        self.generic_visit(node)


def _format_sink(attr_node: ast.Attribute) -> str:
    """Best-effort recovery of the receiver source -- ``db.add`` etc.

    For nested receivers (``self.db.add``) we walk back through ``.value``
    chains; for anything unparseable we fall back to ``"<?>.add"``.
    """
    parts: List[str] = [attr_node.attr]
    cursor: ast.AST = attr_node.value
    while isinstance(cursor, ast.Attribute):
        parts.append(cursor.attr)
        cursor = cursor.value
    if isinstance(cursor, ast.Name):
        parts.append(cursor.id)
    else:
        parts.append("?")
    return ".".join(reversed(parts))


def scan_file(path: Path, repo_root: Path) -> List[Finding]:
    """Scan one .py file for forbidden direct writes."""
    rel = path.relative_to(repo_root).as_posix()
    file_entity_allowlist = _file_entity_allowlist(rel)
    try:
        source = path.read_text(encoding="utf-8")
    except Exception:
        return []
    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError:
        # Don't let a syntax error in one file block the whole scan.
        return []

    visitor = _OrmWriteVisitor(file_entity_allowlist)
    visitor.visit(tree)
    for f in visitor.findings:
        f.file = rel
    return visitor.findings


def scan_repo(
    repo_root: Path,
    *,
    include_globs: Optional[Sequence[str]] = None,
) -> ScanResult:
    result = ScanResult()
    patterns = include_globs or ("modules/**/*.py",)

    seen: Set[Path] = set()
    for pattern in patterns:
        for path in repo_root.glob(pattern):
            if path in seen:
                continue
            seen.add(path)
            if not path.is_file():
                continue
            rel = path.relative_to(repo_root).as_posix()
            if _is_path_in_allow_list(rel):
                result.files_skipped_allowlist += 1
                continue
            result.files_scanned += 1
            result.findings.extend(scan_file(path, repo_root))
    return result


def _print_text(result: ScanResult) -> None:
    if not result.findings:
        print(
            f"OK: scanned {result.files_scanned} file(s), "
            f"skipped {result.files_skipped_allowlist} allow-listed file(s), "
            f"0 findings."
        )
        return
    print(
        f"FAIL: {len(result.findings)} direct ORM write(s) found for converged "
        f"entities outside the allow-list.\n"
    )
    for finding in result.findings:
        print(f"  {finding.to_text()}")
    print(
        "\nRoute these writes through the appropriate service from "
        "``modules.services.entity_management`` (AgentService, EcosystemService, "
        "JobService, WorkflowService, SkillService).\n"
        "See: docs/architecture/WRITE_SPINE_CONVERGENCE.md"
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--json", action="store_true",
        help="Emit findings as JSON (for CI / dashboards).",
    )
    ap.add_argument(
        "--root", default=None,
        help="Repo root override (defaults to autodetect from this file).",
    )
    args = ap.parse_args(argv)

    if args.root:
        repo_root = Path(args.root).resolve()
    else:
        # scripts/maintenance/check_direct_orm_writes.py -> repo root is parents[2].
        repo_root = Path(__file__).resolve().parents[2]

    result = scan_repo(repo_root)

    if args.json:
        json.dump(
            {
                "files_scanned": result.files_scanned,
                "files_skipped_allowlist": result.files_skipped_allowlist,
                "findings": [f.to_dict() for f in result.findings],
            },
            sys.stdout,
            indent=2,
        )
        sys.stdout.write("\n")
    else:
        _print_text(result)

    return 1 if result.findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
