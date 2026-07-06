"""
Migration Integrity Checker (static)
-----------------------------------

Goal:
- Make it cheap to spot migration integrity issues before running `alembic upgrade head`.

What it checks:
- Revision graph sanity (multiple heads, missing parents)
- Baseline bootstrap table set (seed_table_names + FK closure) and conflicts:
  - Migrations that `op.create_table()` a table that baseline already creates
  - Migrations that `op.add_column()` a column that already exists in current models
- Tables present in `modules.models` that are not created by:
  - baseline bootstrap closure OR
  - any migration's `op.create_table()`

This script is intentionally conservative: it uses AST + regex heuristics and prints
actionable warnings, not an "all-clear" guarantee.

Run (recommended inside API container):
  python scripts/migrations/migration_integrity_check.py

Optional flags:
  --json                 Print JSON output
  --fail-on-warn         Exit non-zero if warnings found
  --limit 100            Limit number of warnings printed per category
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple


BASELINE_REVISION_ID = "688daef425f2"
DEFAULT_EXCLUDED_TABLES = {
    "checkpoints",
    "checkpoint_blobs",
    "checkpoint_writes",
    "checkpoint_migrations",
    "apscheduler_jobs",
}


@dataclass(frozen=True)
class RevisionInfo:
    revision: str
    down_revision: Optional[str]
    path: str


@dataclass(frozen=True)
class Finding:
    category: str
    message: str
    path: Optional[str] = None
    revision: Optional[str] = None
    table: Optional[str] = None
    column: Optional[str] = None


def _repo_root() -> Path:
    # scripts/migrations/migration_integrity_check.py -> scripts/migrations -> scripts -> repo root
    return Path(__file__).resolve().parents[2]


def _list_migration_files(repo_root: Path) -> List[Path]:
    versions_dir = repo_root / "alembic" / "versions"
    if not versions_dir.exists():
        return []
    return sorted([p for p in versions_dir.glob("*.py") if p.is_file()])


def _extract_revision_info(py_path: Path) -> Optional[RevisionInfo]:
    try:
        txt = py_path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return None

    # Parse via AST to support merge migrations (down_revision can be a tuple/list).
    try:
        tree = ast.parse(txt)
    except Exception:
        tree = None

    def _extract_str_constant(node: ast.AST) -> Optional[str]:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        return None

    revision: Optional[str] = None
    down_revisions: List[str] = []

    if tree is not None:
        for n in tree.body:
            # revision can be Assign or AnnAssign
            if isinstance(n, ast.Assign):
                targets = [t.id for t in n.targets if isinstance(t, ast.Name)]
                if "revision" in targets:
                    revision = _extract_str_constant(n.value) or revision
                if "down_revision" in targets:
                    if isinstance(n.value, ast.Constant) and n.value.value is None:
                        down_revisions = []
                    elif isinstance(n.value, (ast.Tuple, ast.List)):
                        vals: List[str] = []
                        for elt in n.value.elts:
                            s = _extract_str_constant(elt)
                            if s:
                                vals.append(s)
                        down_revisions = vals
                    else:
                        s = _extract_str_constant(n.value)
                        down_revisions = [s] if s else down_revisions
            if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
                if n.target.id == "revision" and n.value is not None:
                    revision = _extract_str_constant(n.value) or revision
                if n.target.id == "down_revision" and n.value is not None:
                    if isinstance(n.value, ast.Constant) and n.value.value is None:
                        down_revisions = []
                    elif isinstance(n.value, (ast.Tuple, ast.List)):
                        vals2: List[str] = []
                        for elt in n.value.elts:
                            s2 = _extract_str_constant(elt)
                            if s2:
                                vals2.append(s2)
                        down_revisions = vals2
                    else:
                        s2 = _extract_str_constant(n.value)
                        down_revisions = [s2] if s2 else down_revisions

    # Fallback to regex for unusual formats.
    if not revision:
        rev_m = re.search(r"^revision\s*:\s*str\s*=\s*['\"]([^'\"]+)['\"]", txt, re.M)
        if not rev_m:
            rev_m = re.search(r"^revision\s*=\s*['\"]([^'\"]+)['\"]", txt, re.M)
        revision = rev_m.group(1).strip() if rev_m else None

    if not revision:
        return None

    # RevisionInfo supports a single down_revision; for merge migrations keep the first
    # and let the caller parse multi-parent via the separate AST call extraction logic.
    down_revision = down_revisions[0] if down_revisions else None
    return RevisionInfo(revision=revision, down_revision=down_revision, path=str(py_path))


def _parse_baseline_seed_tables(baseline_path: Path) -> Tuple[List[str], Set[str]]:
    """
    Parse `seed_table_names = [...]` and `excluded_table_names = {...}` from baseline migration.
    Falls back to DEFAULT_EXCLUDED_TABLES on parse failure.
    """
    try:
        txt = baseline_path.read_text(encoding="utf-8", errors="ignore")
        tree = ast.parse(txt)
    except Exception:
        return [], set(DEFAULT_EXCLUDED_TABLES)

    seed: List[str] = []
    excluded: Set[str] = set(DEFAULT_EXCLUDED_TABLES)

    class Visitor(ast.NodeVisitor):
        def visit_Assign(self, node: ast.Assign) -> Any:
            nonlocal seed, excluded
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id == "seed_table_names":
                    if isinstance(node.value, (ast.List, ast.Tuple)):
                        vals: List[str] = []
                        for elt in node.value.elts:
                            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                                vals.append(elt.value)
                        seed = vals
                if isinstance(t, ast.Name) and t.id == "excluded_table_names":
                    if isinstance(node.value, (ast.Set, ast.List, ast.Tuple)):
                        vals: Set[str] = set()
                        for elt in getattr(node.value, "elts", []):
                            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                                vals.add(elt.value)
                        if vals:
                            excluded = vals

    Visitor().visit(tree)
    return seed, excluded


def _extract_ops_from_ast(txt: str) -> Tuple[Set[str], Set[Tuple[str, str]], List[str]]:
    """
    Extract:
    - create_tables: op.create_table('<table>', ...)
    - add_columns: op.add_column('<table>', sa.Column('<col>', ...))
    - down_revisions: handles tuple/list down_revision for merge migrations

    Uses AST so commented-out code does not produce false positives.
    """
    create_tables: Set[str] = set()
    add_columns: Set[Tuple[str, str]] = set()
    down_revisions: List[str] = []

    try:
        tree = ast.parse(txt)
    except Exception:
        return create_tables, add_columns, down_revisions

    def _str_const(n: ast.AST) -> Optional[str]:
        return n.value if isinstance(n, ast.Constant) and isinstance(n.value, str) else None

    # Collect down_revision in a merge-safe way
    for n in tree.body:
        if isinstance(n, (ast.Assign, ast.AnnAssign)):
            target_names: List[str] = []
            value = None
            if isinstance(n, ast.Assign):
                target_names = [t.id for t in n.targets if isinstance(t, ast.Name)]
                value = n.value
            else:
                if isinstance(n.target, ast.Name):
                    target_names = [n.target.id]
                value = n.value
            if "down_revision" in target_names and value is not None:
                if isinstance(value, ast.Constant) and value.value is None:
                    down_revisions = []
                elif isinstance(value, (ast.Tuple, ast.List)):
                    vals = []
                    for elt in value.elts:
                        s = _str_const(elt)
                        if s:
                            vals.append(s)
                    down_revisions = vals
                else:
                    s = _str_const(value)
                    down_revisions = [s] if s else []

    class Visitor(ast.NodeVisitor):
        def visit_Call(self, node: ast.Call) -> Any:
            nonlocal create_tables, add_columns

            # op.create_table('<table>', ...)
            if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
                if node.func.value.id == "op" and node.func.attr == "create_table":
                    if node.args:
                        t = _str_const(node.args[0])
                        if t:
                            create_tables.add(t)

                # op.add_column('<table>', sa.Column('<col>', ...))
                if node.func.value.id == "op" and node.func.attr == "add_column":
                    if len(node.args) >= 2:
                        table = _str_const(node.args[0])
                        col = None
                        col_node = node.args[1]
                        if (
                            isinstance(col_node, ast.Call)
                            and isinstance(col_node.func, ast.Attribute)
                            and isinstance(col_node.func.value, ast.Name)
                            and col_node.func.value.id == "sa"
                            and col_node.func.attr == "Column"
                            and col_node.args
                        ):
                            col = _str_const(col_node.args[0])
                        if table and col:
                            add_columns.add((table, col))

            return self.generic_visit(node)

    Visitor().visit(tree)
    return create_tables, add_columns, down_revisions


def _load_models_metadata(repo_root: Path):
    """
    Import Base.metadata + models without connecting to DB.
    This requires project deps installed (typically inside container).
    """
    sys.path.insert(0, str(repo_root))
    from modules.database import Base  # noqa: WPS433
    from modules import models  # noqa: F401,WPS433

    return Base


def _compute_fk_closure(base, seed_tables: Iterable[str], excluded: Set[str]) -> Set[str]:
    expanded: Set[str] = set([t for t in seed_tables if t not in excluded])
    changed = True
    while changed:
        changed = False
        for table_name in list(expanded):
            t = base.metadata.tables.get(table_name)
            if t is None:
                continue
            for fk in t.foreign_keys:
                try:
                    ref_name = fk.column.table.name
                except Exception:
                    continue
                if ref_name in excluded:
                    continue
                if ref_name not in expanded:
                    expanded.add(ref_name)
                    changed = True
    return expanded


def _build_revision_graph(revs: List[RevisionInfo], multi_down: Dict[str, List[str]]) -> Tuple[Dict[str, RevisionInfo], Dict[str, List[str]]]:
    by_rev = {r.revision: r for r in revs}
    children: Dict[str, List[str]] = {}
    for r in revs:
        parents = multi_down.get(r.revision) or ([r.down_revision] if r.down_revision else [])
        for parent in parents:
            if parent:
                children.setdefault(parent, []).append(r.revision)
    return by_rev, children


def main() -> int:
    parser = argparse.ArgumentParser(description="LaborForge migration integrity checker (static)")
    parser.add_argument("--json", action="store_true", help="Print JSON output")
    parser.add_argument("--fail-on-warn", action="store_true", help="Exit non-zero if warnings found")
    parser.add_argument("--limit", type=int, default=50, help="Max findings printed per category")
    args = parser.parse_args()

    repo_root = _repo_root()
    mig_files = _list_migration_files(repo_root)
    baseline_path = repo_root / "alembic" / "versions" / f"{BASELINE_REVISION_ID}_baseline.py"

    findings: List[Finding] = []

    revs: List[RevisionInfo] = []
    create_tables_by_migration: Dict[str, Set[str]] = {}
    add_cols_by_migration: Dict[str, Set[Tuple[str, str]]] = {}
    multi_down: Dict[str, List[str]] = {}

    for p in mig_files:
        info = _extract_revision_info(p)
        if not info:
            continue
        revs.append(info)
        txt = p.read_text(encoding="utf-8", errors="ignore")
        create_tables, add_cols, down_revisions = _extract_ops_from_ast(txt)
        create_tables_by_migration[info.revision] = create_tables
        add_cols_by_migration[info.revision] = add_cols
        if down_revisions:
            multi_down[info.revision] = down_revisions

    by_rev, children = _build_revision_graph(revs, multi_down)

    # --- Graph checks
    heads = [r.revision for r in revs if r.revision not in children]
    if len(heads) != 1:
        findings.append(
            Finding(
                category="revision_graph",
                message=f"Expected 1 head; found {len(heads)} heads: {heads}",
            )
        )

    for r in revs:
        if r.down_revision and r.down_revision not in by_rev and r.down_revision is not None:
            findings.append(
                Finding(
                    category="revision_graph",
                    message=f"Missing down_revision '{r.down_revision}' for revision '{r.revision}'",
                    path=r.path,
                    revision=r.revision,
                )
            )

    # --- Baseline closure + model comparison
    seed_table_names, excluded = _parse_baseline_seed_tables(baseline_path)
    if not seed_table_names:
        findings.append(
            Finding(
                category="baseline_parse",
                message="Could not parse seed_table_names from baseline; baseline conflict checks may be incomplete",
                path=str(baseline_path),
            )
        )

    baseline_tables: Set[str] = set(seed_table_names)
    base = None
    model_tables: Set[str] = set()
    model_columns: Dict[str, Set[str]] = {}
    try:
        base = _load_models_metadata(repo_root)
        baseline_tables = _compute_fk_closure(base, seed_table_names, excluded)
        model_tables = set(base.metadata.tables.keys())
        for tname, t in base.metadata.tables.items():
            model_columns[tname] = set(t.columns.keys())
    except Exception as e:
        findings.append(
            Finding(
                category="models_import",
                message=f"Failed to import models/Base.metadata (run inside container?): {e}",
                path=str(repo_root / "modules" / "models.py"),
            )
        )

    # --- Duplicate create_table risks
    baseline_table_set = set(baseline_tables)
    for rev, tables in create_tables_by_migration.items():
        for t in sorted(tables):
            if t in baseline_table_set:
                findings.append(
                    Finding(
                        category="duplicate_create_table",
                        message=f"Migration creates table '{t}' but baseline bootstrap already creates it (DuplicateTable risk). Make migration idempotent.",
                        path=by_rev[rev].path if rev in by_rev else None,
                        revision=rev,
                        table=t,
                    )
                )

    # --- Duplicate add_column risks
    if model_columns:
        for rev, pairs in add_cols_by_migration.items():
            for table, col in sorted(pairs):
                if table in model_columns and col in model_columns[table] and table in baseline_table_set:
                    findings.append(
                        Finding(
                            category="duplicate_add_column",
                            message=f"Migration adds column '{table}.{col}' but current models (and baseline create_all) already include it. Make migration idempotent.",
                            path=by_rev[rev].path if rev in by_rev else None,
                            revision=rev,
                            table=table,
                            column=col,
                        )
                    )

    # --- Missing table coverage (models vs migrations+baseline)
    created_by_any_migration: Set[str] = set()
    for tables in create_tables_by_migration.values():
        created_by_any_migration |= set(tables)

    if model_tables:
        for t in sorted(model_tables):
            if t in excluded:
                continue
            if t in baseline_table_set:
                continue
            if t in created_by_any_migration:
                continue
            findings.append(
                Finding(
                    category="missing_table_creation",
                    message=f"Table '{t}' exists in models but is not created by baseline bootstrap or any migration. Alembic path will miss it (stamp-head masked this).",
                    table=t,
                )
            )

    # Output
    if args.json:
        payload = {
            "repo_root": str(repo_root),
            "baseline_revision": BASELINE_REVISION_ID,
            "baseline_seed_tables": seed_table_names,
            "baseline_excluded_tables": sorted(excluded),
            "baseline_closure_tables_count": len(baseline_table_set) if baseline_tables else None,
            "findings": [asdict(f) for f in findings],
        }
        print(json.dumps(payload, indent=2))
    else:
        print("Migration Integrity Checker")
        print(f"Repo: {repo_root}")
        print(f"Baseline: {BASELINE_REVISION_ID}")
        print(f"Migrations scanned: {len(revs)}")
        if baseline_tables:
            print(f"Baseline bootstrap tables (FK closure): {len(baseline_table_set)}")
        print("")

        by_cat: Dict[str, List[Finding]] = {}
        for f in findings:
            by_cat.setdefault(f.category, []).append(f)

        if not findings:
            print("No findings.")
        else:
            for cat, items in sorted(by_cat.items(), key=lambda kv: kv[0]):
                print(f"[{cat}] {len(items)} finding(s)")
                for f in items[: args.limit]:
                    loc = ""
                    if f.path:
                        loc += f.path
                    if f.revision:
                        loc += f" (rev={f.revision})"
                    if loc:
                        loc = f" - {loc}"
                    print(f"- {f.message}{loc}")
                if len(items) > args.limit:
                    print(f"  ... truncated ({len(items) - args.limit} more)")
                print("")

    warn_count = len(findings)
    if args.fail_on_warn and warn_count > 0:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


