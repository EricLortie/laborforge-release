"""
Export a codebase symbol index suitable for LLM review (no source code).

This script orchestrates two parsers:
- Python AST indexer (runs in API container) - with diagnostics
- TypeScript compiler indexer (runs in frontend container)

Outputs (default):
- python.json (includes tests/ + alembic except versions/, unless --fast)
- typescript.json (v2: imports, exports, internal TSX PascalCase symbols)
- ts_analysis.json (first-party TS graph + circular groups; unless --fast)
- go.json (cli/**/*.go; unless --fast)
- analysis.json (Python cross-refs / circular imports)
- manifest.json (artifact list + sizes)
- index.md (human-scannable summary)

Run from repo root (host, requires Docker Compose api + frontend):
  python scripts/maintenance/export_symbol_index.py
  python scripts/maintenance/export_symbol_index.py --fast   # smaller / quicker Python + TS only
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _compose_file(env: str) -> Path:
    root = _repo_root()
    return root / "docker" / ("docker-compose.yml" if env == "prod" else "docker-compose.dev.yml")


def _compose_cmd(compose_path: Path) -> List[str]:
    return ["docker", "compose", "-f", str(compose_path)]


def _run(cmd: List[str], *, timeout: Optional[int] = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=timeout)


def _compose_ps(compose_path: Path, args: List[str], *, timeout: Optional[int] = None) -> subprocess.CompletedProcess:
    return _run(_compose_cmd(compose_path) + args, timeout=timeout)


def _container_id(compose_path: Path, service: str) -> Optional[str]:
    """
    Return the container ID for a docker compose service, or None if unavailable.
    """
    res = _compose_ps(compose_path, ["ps", "-q", service], timeout=20)
    cid = (res.stdout or "").strip()
    return cid or None


def _ensure_services(compose_path: Path, services: List[str]) -> None:
    subprocess.run(_compose_cmd(compose_path) + ["up", "-d"] + services, check=False)


def _read_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_md(
    path: Path,
    py: Dict[str, Any],
    ts: Dict[str, Any],
    analysis: Optional[Dict[str, Any]] = None,
    *,
    go: Optional[Dict[str, Any]] = None,
    ts_analysis: Optional[Dict[str, Any]] = None,
) -> None:
    """Generate comprehensive markdown index with diagnostics and analysis."""
    analysis = analysis or {}

    def _count(d: Dict[str, Any], key: str) -> int:
        return int(len(d.get(key) or []))

    lines: List[str] = []

    # Header
    lines.append("# Codebase Symbol Index with Diagnostics")
    lines.append("")
    lines.append(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append("")
    lines.append("This export contains **signatures only** (classes/functions/exports), not file contents.")
    lines.append("Enhanced with diagnostics: complexity analysis, coverage metrics, and issue detection.")
    lines.append("")

    # Summary section
    py_summary = py.get("summary", {})
    ts_files = ts.get("files", [])

    lines.append("## Summary")
    lines.append("")
    lines.append("| Metric | Python | TypeScript |")
    lines.append("|--------|--------|------------|")
    lines.append(f"| Files indexed | {py_summary.get('files_indexed', _count(py, 'files'))} | {len(ts_files)} |")
    lines.append(f"| Total lines | {py_summary.get('total_lines', 'N/A'):,} | - |")
    lines.append(f"| Functions | {py_summary.get('total_functions', 'N/A'):,} | - |")
    lines.append(f"| Classes | {py_summary.get('total_classes', 'N/A'):,} | - |")
    lines.append(f"| API routes | {py_summary.get('total_routes', 'N/A')} | - |")
    lines.append(f"| Parse errors | {py_summary.get('parse_errors', _count(py, 'errors'))} | {_count(ts, 'errors')} |")
    ts_summary = ts.get("summary") or {}
    if ts_summary:
        lines.append(
            f"| TS import lines | - | {ts_summary.get('import_declarations', 'n/a')} |"
        )
        lines.append(
            f"| TS export+internal symbols | - | {ts_summary.get('export_and_internal_symbols', 'n/a')} |"
        )
    go_summary = (go or {}).get("summary") or {}
    if go_summary.get("files_indexed", 0):
        lines.append(f"| Go files (cli/) | - | {go_summary.get('files_indexed', 0)} |")
    ts_ana = (ts_analysis or {}).get("summary") or {}
    if ts_ana.get("internal_dependency_edges") is not None:
        lines.append(
            f"| TS resolved import edges | - | {ts_ana.get('internal_dependency_edges', 0)} |"
        )
        lines.append(
            f"| TS circular groups (SCC) | - | {ts_ana.get('suspected_circular_groups', 0)} |"
        )
    lines.append("")

    # Diagnostics section (if available)
    diagnostics = py.get("diagnostics", {})
    issues = diagnostics.get("issues", [])
    issue_counts = py_summary.get("issue_counts", {})

    if issues or issue_counts:
        lines.append("## Diagnostics Summary")
        lines.append("")

        if issue_counts:
            total_issues = sum(issue_counts.values())
            lines.append(f"**Total issues detected:** {total_issues}")
            lines.append("")
            lines.append("| Severity | Count |")
            lines.append("|----------|-------|")
            for severity in ["critical", "high", "medium", "low", "info"]:
                count = issue_counts.get(severity, 0)
                if count > 0:
                    emoji = {"critical": "🔴", "high": "🟠", "medium": "🟡", "low": "🔵", "info": "⚪"}.get(severity, "")
                    lines.append(f"| {emoji} {severity.capitalize()} | {count} |")
            lines.append("")

        # Critical and High issues (detailed)
        critical_high = [i for i in issues if i.get("severity") in ("critical", "high")]
        if critical_high:
            lines.append("### Critical & High Priority Issues")
            lines.append("")
            for issue in critical_high[:20]:  # Limit to top 20
                severity = issue.get("severity", "").upper()
                category = issue.get("category", "")
                message = issue.get("message", "")
                file = issue.get("file", "")
                line = issue.get("line", "")
                symbol = issue.get("symbol", "")

                location = f"`{file}"
                if line:
                    location += f":{line}"
                location += "`"
                if symbol:
                    location += f" (`{symbol}`)"

                lines.append(f"- **[{severity}]** [{category}] {message}")
                lines.append(f"  - Location: {location}")
            if len(critical_high) > 20:
                lines.append(f"  - ... and {len(critical_high) - 20} more")
            lines.append("")

        # Medium issues (summarized by category)
        medium_issues = [i for i in issues if i.get("severity") == "medium"]
        if medium_issues:
            lines.append("### Medium Priority Issues (by category)")
            lines.append("")
            categories: Dict[str, int] = {}
            for issue in medium_issues:
                cat = issue.get("category", "other")
                categories[cat] = categories.get(cat, 0) + 1
            for cat, count in sorted(categories.items(), key=lambda x: -x[1]):
                lines.append(f"- **{cat}**: {count} issues")
            lines.append("")

    # Complexity hotspots
    py_files = py.get("files", [])
    large_files = [
        f for f in py_files
        if f.get("metrics", {}).get("line_count", 0) >= 500
    ]
    if large_files:
        large_files.sort(key=lambda x: -x.get("metrics", {}).get("line_count", 0))
        lines.append("### Complexity Hotspots (files > 500 lines)")
        lines.append("")
        lines.append("| File | Lines | Functions | Classes | Max Fn Length |")
        lines.append("|------|-------|-----------|---------|---------------|")
        for f in large_files[:15]:
            m = f.get("metrics", {})
            lines.append(
                f"| `{f.get('file', '')}` | {m.get('line_count', 0):,} | "
                f"{m.get('function_count', 0)} | {m.get('class_count', 0)} | "
                f"{m.get('max_function_length', 0)} |"
            )
        if len(large_files) > 15:
            lines.append(f"| ... | {len(large_files) - 15} more files | | | |")
        lines.append("")

    # API Routes summary
    all_routes: List[Dict[str, Any]] = []
    for f in py_files:
        for r in f.get("routes", []):
            r["_file"] = f.get("file", "")
            all_routes.append(r)

    if all_routes:
        lines.append("### API Routes Summary")
        lines.append("")
        lines.append(f"**Total routes:** {len(all_routes)}")
        lines.append("")

        # Group by method
        by_method: Dict[str, int] = {}
        routes_without_auth = []
        for r in all_routes:
            method = r.get("method", "UNKNOWN")
            by_method[method] = by_method.get(method, 0) + 1
            if not r.get("has_auth"):
                routes_without_auth.append(r)

        lines.append("| Method | Count |")
        lines.append("|--------|-------|")
        for method in ["GET", "POST", "PUT", "PATCH", "DELETE"]:
            if method in by_method:
                lines.append(f"| {method} | {by_method[method]} |")
        lines.append("")

        if routes_without_auth and len(routes_without_auth) < 50:
            lines.append(f"**Routes without detected auth decorator:** {len(routes_without_auth)}")
            lines.append("(Note: Auth may be handled at router level or via dependencies)")
            lines.append("")

    # SQLAlchemy models section
    lines.append("## Python (high-signal: SQLAlchemy models)")
    lines.append("")
    shown = 0
    for f in py_files:
        for c in f.get("classes") or []:
            cols = c.get("sqlalchemy_columns") or []
            rels = c.get("sqlalchemy_relationships") or []
            json_cols = c.get("sqlalchemy_json_columns") or []
            if cols or rels:
                lines.append(f"- `{f.get('file')}`: `{c.get('name')}`")
                if cols:
                    lines.append(f"  - columns: {', '.join(cols[:20])}{' …' if len(cols) > 20 else ''}")
                if rels:
                    lines.append(f"  - relationships: {', '.join(rels[:20])}{' …' if len(rels) > 20 else ''}")
                if json_cols:
                    lines.append(f"  - ⚠️ JSON columns (review): {', '.join(json_cols)}")
                shown += 1
                if shown >= 60:
                    break
        if shown >= 60:
            break
    if shown == 0:
        lines.append("- (none detected)")
    lines.append("")

    # Pydantic models
    pydantic_models = [
        (f.get("file"), c.get("name"), c.get("line_start"))
        for f in py_files
        for c in f.get("classes", [])
        if c.get("is_pydantic_model")
    ]
    if pydantic_models:
        lines.append("## Pydantic Models")
        lines.append("")
        for file, name, line in pydantic_models[:30]:
            lines.append(f"- `{file}:{line}`: `{name}`")
        if len(pydantic_models) > 30:
            lines.append(f"- ... and {len(pydantic_models) - 30} more")
        lines.append("")

    # TypeScript internal (sample)
    internal_files = [f for f in (ts.get("files") or []) if f.get("internal_symbols")]
    if internal_files:
        lines.append("## TypeScript Internal TSX Symbols (sample, PascalCase)")
        lines.append("")
        shown_i = 0
        for f in internal_files[:25]:
            lines.append(f"- `{f.get('file')}`: " + ", ".join(f"`{s.get('name')}`" for s in (f.get("internal_symbols") or [])[:8]))
            shown_i += 1
        if len(internal_files) > 25:
            lines.append(f"- … and {len(internal_files) - 25} more files with internal symbols")
        lines.append("")

    # TypeScript exports
    lines.append("## TypeScript Exports (sample)")
    lines.append("")
    shown = 0
    for f in ts.get("files") or []:
        exports = f.get("exports") or []
        if not exports:
            continue
        lines.append(f"- `{f.get('file')}`")
        for ex in exports[:10]:
            kind = ex.get("kind", "")
            name = ex.get("name", "")
            lines.append(f"  - {kind}: `{name}`")
        if len(exports) > 10:
            lines.append("  - …")
        shown += 1
        if shown >= 30:
            break

    if shown == 0:
        lines.append("- (none found)")
    lines.append("")

    if ts_analysis:
        ta_circ = ts_analysis.get("circular_dependency_groups") or []
        if ta_circ:
            lines.append("## TypeScript Circular Dependency Groups (resolved @/./ imports)")
            lines.append("")
            for g in ta_circ[:12]:
                files = g.get("files") or []
                lines.append("- " + " → ".join(f"`{x}`" for x in files))
            if len(ta_circ) > 12:
                lines.append(f"- … and {len(ta_circ) - 12} more")
            lines.append("")
        top_ex = (ts_analysis.get("top_external_modules") or [])[:15]
        if top_ex:
            lines.append("## TypeScript Top External Imports")
            lines.append("")
            for row in top_ex:
                lines.append(f"- `{row.get('module')}`: {row.get('import_count', 0)}")
            lines.append("")

    if go and (go.get("files") or []):
        lines.append("## Go (cli/) sample")
        lines.append("")
        for gf in (go.get("files") or [])[:20]:
            pkg = gf.get("package", "")
            syms = gf.get("symbols") or []
            if not syms:
                continue
            preview = ", ".join(f"{s.get('kind')}:{s.get('name')}" for s in syms[:12])
            lines.append(f"- `{gf.get('file')}` (package `{pkg}`): {preview}")
        lines.append("")

    # Analysis sections (if available)
    if analysis:
        analysis_summary = analysis.get("summary", {})

        # Architectural Patterns
        patterns = analysis.get("architectural_patterns", [])
        if patterns:
            lines.append("## Architectural Patterns Detected")
            lines.append("")
            for p in patterns:
                confidence_pct = int(p.get("confidence", 0) * 100)
                lines.append(f"### {p.get('pattern', 'Unknown')}")
                lines.append("")
                lines.append(f"**Confidence:** {confidence_pct}%")
                lines.append("")
                lines.append(p.get("description", ""))
                lines.append("")
                evidence_count = p.get("evidence_count", 0)
                if evidence_count > 0:
                    lines.append(f"*Evidence: {evidence_count} instances found*")
                    lines.append("")
            lines.append("")

        # Circular Imports
        circular = analysis.get("circular_imports", [])
        if circular:
            lines.append("## Circular Import Warnings")
            lines.append("")
            lines.append(f"**{len(circular)} potential circular import chains detected:**")
            lines.append("")
            for c in circular[:10]:
                chain = c.get("chain", [])
                severity = c.get("severity", "potential")
                chain_str = " → ".join(chain)
                lines.append(f"- [{severity.upper()}] `{chain_str}`")
            if len(circular) > 10:
                lines.append(f"- ... and {len(circular) - 10} more")
            lines.append("")

        # Hub Modules (most depended-on)
        deps = analysis.get("dependencies", {})
        hub_modules = deps.get("hub_modules", [])
        if hub_modules:
            lines.append("## Hub Modules (Most Depended-On)")
            lines.append("")
            lines.append("These modules are imported by many other modules:")
            lines.append("")
            lines.append("| Module | Incoming Dependencies |")
            lines.append("|--------|----------------------|")
            for h in hub_modules[:10]:
                lines.append(f"| `{h.get('module', '')}` | {h.get('incoming_count', 0)} |")
            lines.append("")

        # Most Referenced Symbols
        cross_refs = analysis.get("cross_references", {})
        most_ref = cross_refs.get("most_referenced", [])
        if most_ref:
            lines.append("## Most Referenced Symbols")
            lines.append("")
            lines.append("| Symbol | Reference Count |")
            lines.append("|--------|----------------|")
            for r in most_ref[:15]:
                lines.append(f"| `{r.get('symbol', '')}` | {r.get('reference_count', 0)} |")
            lines.append("")

    # Suggested next steps
    has_suggestions = (
        issues
        or (analysis and analysis.get("circular_imports"))
        or (ts_analysis and ts_analysis.get("circular_dependency_groups"))
    )
    if has_suggestions:
        lines.append("## Suggested Next Steps")
        lines.append("")

        step_num = 1

        if issue_counts.get("critical", 0) > 0:
            lines.append(f"{step_num}. **Address critical issues first** - These indicate significant code quality concerns")
            step_num += 1

        large_file_issues = [i for i in issues if "lines" in i.get("message", "") and i.get("severity") in ("critical", "high")]
        if large_file_issues:
            lines.append(f"{step_num}. **Refactor large files** - Split files over 2000 lines into smaller, focused modules")
            step_num += 1

        json_issues = [i for i in issues if i.get("category") == "sqlalchemy" and "JSON" in i.get("message", "")]
        if json_issues:
            lines.append(f"{step_num}. **Review JSON columns** - Consider if JSONB, ARRAY, or dedicated tables would be better")
            step_num += 1

        missing_idx_issues = [i for i in issues if "index" in i.get("message", "").lower()]
        if missing_idx_issues:
            lines.append(f"{step_num}. **Add missing indexes** - Run `alembic revision --autogenerate -m 'add indexes'`")
            step_num += 1

        if analysis and analysis.get("circular_imports"):
            lines.append(f"{step_num}. **Review circular imports** - Consider restructuring to break dependency cycles")
            step_num += 1

        if ts_analysis and ts_analysis.get("circular_dependency_groups"):
            lines.append(
                f"{step_num}. **Review TS circular groups** - See `ts_analysis.json` / section above for SCCs among resolved files"
            )
            step_num += 1

        lines.append("")

    # Footer
    lines.append("---")
    lines.append("")
    lines.append("*Generated by LaborForge Symbol Index Export v3.0*")
    lines.append("")

    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", choices=["dev", "prod"], default="dev")
    ap.add_argument("--out-dir", default="", help="Output directory (default: exports/symbol_index_<timestamp>/)")
    ap.add_argument(
        "--fast",
        action="store_true",
        help="Skip tests+alembic in Python index, Go index, and TS dependency analysis",
    )
    args = ap.parse_args()

    root = _repo_root()
    compose_path = _compose_file(args.env)
    if not compose_path.exists():
        print(f"[ERROR] Compose file not found: {compose_path}")
        return 2

    ts_suffix = time.strftime("%Y%m%d_%H%M%S")
    out_dir = Path(args.out_dir).resolve() if args.out_dir else (root / "exports" / f"symbol_index_{ts_suffix}")
    out_dir.mkdir(parents=True, exist_ok=True)

    py_out = out_dir / "python.json"
    ts_out = out_dir / "typescript.json"
    md_out = out_dir / "index.md"

    # Convert host output paths to container paths (repo is mounted at /app).
    # This avoids Windows path issues and keeps the output in the repo `exports/` folder.
    try:
        rel_out_dir = out_dir.relative_to(root)
    except Exception:
        print("[ERROR] Output directory must be inside the repo root.")
        return 2
    container_out_dir = f"/app/{rel_out_dir.as_posix()}"
    container_py_out = f"{container_out_dir}/python.json"
    container_ts_out = f"{container_out_dir}/typescript.json"

    _ensure_services(compose_path, ["api", "frontend"])

    # Python indexer (API container)
    py_cmd = _compose_cmd(compose_path) + [
        "exec",
        "-T",
        "api",
        "python",
        "scripts/maintenance/python_symbol_index.py",
        "--root",
        "/app",
        "--out",
        container_py_out,
    ]
    if not args.fast:
        py_cmd.extend(["--include-tests", "--include-alembic"])

    # TypeScript indexer (frontend container)
    # Note: in dev compose, the frontend container typically mounts only `./frontend` at /app.
    # That means repo-level paths like /app/scripts/... are NOT available there.
    # We therefore copy the TS indexer script into the frontend container at runtime and copy the JSON back out.
    frontend_cid = _container_id(compose_path, "frontend")
    if not frontend_cid:
        print("[ERROR] Could not resolve frontend container ID (docker compose ps -q frontend).")
        return 2

    host_ts_indexer = root / "scripts" / "maintenance" / "ts_symbol_index.mjs"
    host_ts_analysis = root / "scripts" / "maintenance" / "ts_codebase_analysis.mjs"
    if not host_ts_indexer.exists():
        print(f"[ERROR] Missing TS indexer script: {host_ts_indexer}")
        return 2

    # IMPORTANT: place the script under /app so Node's module resolution can find /app/node_modules.
    container_ts_dir = "/app/.lf_tmp"
    container_ts_script = f"{container_ts_dir}/ts_symbol_index.mjs"
    container_ts_tmp_out = f"{container_ts_dir}/typescript_symbol_index.json"
    container_ts_analysis_script = f"{container_ts_dir}/ts_codebase_analysis.mjs"
    container_ts_analysis_out = f"{container_ts_dir}/ts_analysis.json"

    # Ensure temp dir exists
    mk_ts_dir_cmd = _compose_cmd(compose_path) + ["exec", "-T", "frontend", "sh", "-lc", f"mkdir -p {container_ts_dir}"]
    copy_ts_script_cmd = ["docker", "cp", str(host_ts_indexer), f"{frontend_cid}:{container_ts_script}"]
    copy_ts_analysis_cmd = (
        ["docker", "cp", str(host_ts_analysis), f"{frontend_cid}:{container_ts_analysis_script}"]
        if host_ts_analysis.exists()
        else None
    )

    ts_cmd = _compose_cmd(compose_path) + [
        "exec",
        "-T",
        "frontend",
        "node",
        container_ts_script,
        "--root",
        "/app",
        "--out",
        container_ts_tmp_out,
    ]

    print(f"[INFO] Writing symbol index to: {out_dir}")
    print("[INFO] Running Python symbol indexer with diagnostics...")

    py_res = _run(py_cmd, timeout=600)
    if py_res.returncode != 0:
        print("[ERROR] Python symbol indexer failed")
        print((py_res.stderr or py_res.stdout or "").strip())
        return 1

    # Print Python indexer output (includes summary)
    if py_res.stdout:
        for line in py_res.stdout.strip().split("\n"):
            print(f"  {line}")

    print("[INFO] Running TypeScript symbol indexer...")

    # Ensure TS indexer script is available inside frontend container (and resolvable by Node)
    mk_res = _run(mk_ts_dir_cmd, timeout=30)
    if mk_res.returncode != 0:
        print("[ERROR] Failed to prepare TS temp directory inside frontend container")
        print((mk_res.stderr or mk_res.stdout or "").strip())
        return 1

    copy_res = _run(copy_ts_script_cmd, timeout=30)
    if copy_res.returncode != 0:
        print("[ERROR] Failed to copy TS symbol indexer into frontend container")
        print((copy_res.stderr or copy_res.stdout or "").strip())
        return 1

    ts_res = _run(ts_cmd, timeout=600)
    if ts_res.returncode != 0:
        print("[ERROR] TypeScript symbol indexer failed")
        print((ts_res.stderr or ts_res.stdout or "").strip())
        return 1

    ts_analysis_out = out_dir / "ts_analysis.json"
    if not args.fast and copy_ts_analysis_cmd and host_ts_analysis.exists():
        ca_cp = _run(copy_ts_analysis_cmd, timeout=30)
        if ca_cp.returncode != 0:
            print("[WARN] Failed to copy ts_codebase_analysis.mjs into frontend container")
        else:
            ts_ana_cmd = _compose_cmd(compose_path) + [
                "exec",
                "-T",
                "frontend",
                "node",
                container_ts_analysis_script,
                "--in",
                container_ts_tmp_out,
                "--out",
                container_ts_analysis_out,
            ]
            ts_ana_res = _run(ts_ana_cmd, timeout=300)
            if ts_ana_res.returncode != 0:
                print("[WARN] TypeScript dependency analysis failed (non-fatal)")
                if ts_ana_res.stderr:
                    print(ts_ana_res.stderr[:500])
            else:
                cp_ana = _run(
                    ["docker", "cp", f"{frontend_cid}:{container_ts_analysis_out}", str(ts_analysis_out)],
                    timeout=60,
                )
                if cp_ana.returncode != 0:
                    print("[WARN] Could not copy ts_analysis.json to host")

    # Copy TS symbol index back to host
    cp_out_res = _run(["docker", "cp", f"{frontend_cid}:{container_ts_tmp_out}", str(ts_out)], timeout=60)
    if cp_out_res.returncode != 0:
        print("[ERROR] Failed to copy TypeScript symbol index output from frontend container")
        print((cp_out_res.stderr or cp_out_res.stdout or "").strip())
        return 1

    py = _read_json(py_out)
    ts = _read_json(ts_out)

    go_out = out_dir / "go.json"
    if not args.fast:
        go_py = root / "scripts" / "maintenance" / "go_symbol_index.py"
        go_res = _run(
            [sys.executable, str(go_py), "--root", str(root), "--out", str(go_out)],
            timeout=120,
        )
        if go_res.returncode != 0:
            print("[WARN] Go symbol index failed (non-fatal)")
            if go_res.stderr:
                print(go_res.stderr[:400])
    # Run codebase analysis (cross-references, dependencies, patterns)
    analysis_out = out_dir / "analysis.json"
    print("[INFO] Running codebase analysis (dependencies, patterns)...")

    analysis_cmd = _compose_cmd(compose_path) + [
        "exec",
        "-T",
        "api",
        "python",
        "scripts/maintenance/codebase_analysis.py",
        "--root",
        "/app",
        "--symbol-index",
        container_py_out,
        "--out",
        f"{container_out_dir}/analysis.json",
    ]

    analysis_res = _run(analysis_cmd, timeout=300)
    analysis = {}
    if analysis_res.returncode == 0:
        if analysis_res.stdout:
            for line in analysis_res.stdout.strip().split("\n"):
                print(f"  {line}")
        if analysis_out.exists():
            analysis = _read_json(analysis_out)
    else:
        print("[WARN] Codebase analysis failed (non-fatal)")
        if analysis_res.stderr:
            print(f"  {analysis_res.stderr[:500]}")

    go_data: Dict[str, Any] = {}
    if go_out.exists():
        try:
            go_data = _read_json(go_out)
        except Exception:
            go_data = {}

    ts_analysis_data: Dict[str, Any] = {}
    ts_analysis_host = out_dir / "ts_analysis.json"
    if ts_analysis_host.exists():
        try:
            ts_analysis_data = _read_json(ts_analysis_host)
        except Exception:
            ts_analysis_data = {}

    _write_md(
        md_out,
        py,
        ts,
        analysis,
        go=go_data if go_out.exists() else None,
        ts_analysis=ts_analysis_data if ts_analysis_host.exists() else None,
    )

    manifest: Dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "repo_root": str(root),
        "options": {"fast": args.fast, "compose_env": args.env},
        "artifacts": {},
    }
    for label, pth in [
        ("python.json", py_out),
        ("typescript.json", ts_out),
        ("analysis.json", analysis_out),
        ("ts_analysis.json", ts_analysis_host),
        ("go.json", go_out),
        ("index.md", md_out),
    ]:
        if pth.exists():
            manifest["artifacts"][label] = {"path": str(pth.relative_to(root)), "bytes": pth.stat().st_size}
    manifest_out = out_dir / "manifest.json"
    manifest_out.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    # Print final summary
    print("")
    print("[OK] Symbol index export complete")
    print(f"[OK] Output: {out_dir}")
    print(f"     - python.json  ({py_out.stat().st_size // 1024} KB)")
    print(f"     - typescript.json ({ts_out.stat().st_size // 1024} KB)")
    if analysis_out.exists():
        print(f"     - analysis.json ({analysis_out.stat().st_size // 1024} KB)")
    if ts_analysis_host.exists():
        print(f"     - ts_analysis.json ({ts_analysis_host.stat().st_size // 1024} KB)")
    if go_out.exists():
        print(f"     - go.json ({go_out.stat().st_size // 1024} KB)")
    print(f"     - manifest.json")
    print(f"     - index.md")

    # Print issue summary if available
    py_summary = py.get("summary", {})
    issue_counts = py_summary.get("issue_counts", {})
    if any(issue_counts.values()):
        print("")
        print("[DIAGNOSTICS]")
        for severity in ["critical", "high", "medium", "low", "info"]:
            count = issue_counts.get(severity, 0)
            if count > 0:
                print(f"  {severity.capitalize()}: {count}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
