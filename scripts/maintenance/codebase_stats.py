#!/usr/bin/env python3
"""
codebase_stats.py — generate a granular, first-party-isolated codebase-stats artifact.

This produces `codebase_stats.json` (see schemas/codebase_stats.schema.json): a
machine-readable snapshot of *how much first-party code exists, of what kind, and
how it was built*. It is the single source of truth consumed by the public /stats
surface, the get_platform_stats MCP tool, llms-full.txt, and the regenerated
CODEBASE_STATS_REPORT.md.

DESIGN (see plan: public-stats-split-and-codebase-stats):
  - Runs OFFLINE — pure source analysis. No DB, no network, no LLM. Safe to run
    locally, in CI, or on a cloud VM driven by an agent. NOT run in the prod image;
    prod only ever *reads* the committed artifact.
  - GRANULAR: first-party application code is cleanly separated from libraries,
    vendored, generated, config, and docs — and split by language, component, and
    source-vs-test. The first-party-vs-rest split is the headline.
  - Methodology is surfaced as CONTENT, not hidden: every estimate carries a
    `methodology` string explaining how it was measured and where it is imperfect.

Usage:
  python scripts/maintenance/codebase_stats.py            # write to default --out
  python scripts/maintenance/codebase_stats.py --check    # validate against schema, no write
  python scripts/maintenance/codebase_stats.py --root . --out frontend/public/codebase_stats.json

Counting basis: `scc` code lines (non-blank, non-comment) when scc is available;
falls back to a non-blank line count (no complexity) otherwise.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import shutil
import subprocess
import sys
from collections import defaultdict

SCHEMA_VERSION = 1
TOOL = "codebase_stats.py"

# --- tunable estimate parameters (documented in the emitted methodology) ---
# Complex multi-stack platform code, including all real-world overhead
# (design, review, coordination, test, ops). Deliberately wide.
LOC_PER_DEV_YEAR = (6_000, 12_000)
LOADED_COST_PER_PERSON_YEAR = (200_000, 300_000)  # USD, fully loaded (salary+benefits+overhead)

# Directories excluded from the first-party walk (vendored / generated / runtime / worktree).
EXCLUDE_DIRS = [
    ".git", ".claude", ".agents", "node_modules", ".venv", "venv", "env", "external",
    "dist", "build", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    "htmlcov", "data", "logs", "exports", "prod-forensics", "uploads", ".lf_tmp",
    "site-packages", "vendor", ".next", "coverage",
]
# Vendored trees measured *separately* (best-effort, only if present on disk) so we can
# report "first-party vs library" honestly.
VENDORED_TREES = ["frontend/node_modules", ".venv", "external"]

CODE = {
    "Python", "TypeScript", "TypeScript Typings", "JavaScript", "JSX", "TSX", "Go",
    "C#", "SQL", "Shell", "Powershell", "PowerShell", "Batch", "C", "C++", "C Header",
    "Rust", "Java", "Ruby", "Lua", "HLSL", "ShaderLab", "Makefile",
}
MARKUP = {"HTML", "CSS", "SCSS", "Sass", "Less", "SVG", "XML"}
DOCS = {"Markdown", "Plain Text", "reStructuredText", "AsciiDoc", "Org", "DOT", "Text"}
# everything else (YAML/JSON/TOML/INI/CSV/Dockerfile/...) is "config"

AI_BOT_EMAIL = re.compile(r"(cursor|anthropic|noreply@github|copilot|\bbot@)", re.I)


def category(lang: str) -> str:
    if lang in CODE:
        return "code"
    if lang in MARKUP:
        return "markup"
    if lang in DOCS:
        return "docs"
    return "config"


def is_test(rel: str) -> bool:
    r = rel.replace("\\", "/").lower()
    base = r.rsplit("/", 1)[-1]
    return (
        "/tests/" in r or "/test/" in r or r.startswith("tests/") or r.startswith("test/")
        or "/__tests__/" in r or ".test." in r or ".spec." in r
        or r.endswith("_test.go") or r.endswith("_test.py") or "/conftest" in r
        or base.startswith("test_") or ".tests." in r or "/e2e/" in r or "/playwright" in r
    )


def find_scc(arg: str | None) -> str | None:
    for cand in (arg, shutil.which("scc"), shutil.which("scc.exe")):
        if cand and os.path.exists(cand):
            return cand
    gopath = os.environ.get("GOPATH") or os.path.join(os.path.expanduser("~"), "go")
    for name in ("scc.exe", "scc"):
        p = os.path.join(gopath, "bin", name)
        if os.path.exists(p):
            return p
    return None


def run_scc_by_file(scc: str, root: str) -> list[dict] | None:
    """Return scc --by-file JSON (list of language objects), or None on failure."""
    try:
        out = subprocess.run(
            [scc, root, "--by-file", "--format", "json", "--exclude-dir", ",".join(EXCLUDE_DIRS)],
            capture_output=True, text=True, timeout=600,
        )
        if out.returncode != 0 or not out.stdout.strip():
            return None
        return json.loads(out.stdout)
    except Exception:
        return None


def run_scc_total(scc: str, path: str) -> int | None:
    """Total code lines for a tree (used to size vendored/library code). None if absent/failed."""
    if not os.path.isdir(path):
        return None
    try:
        out = subprocess.run(
            [scc, path, "--no-ignore", "--format", "json"],
            capture_output=True, text=True, timeout=600,
        )
        if out.returncode != 0 or not out.stdout.strip():
            return None
        return sum(lang.get("Code", 0) for lang in json.loads(out.stdout))
    except Exception:
        return None


def walk_fallback(root: str) -> list[dict]:
    """No-scc fallback: approximate per-file 'code' as non-blank lines. No complexity."""
    ext_lang = {
        ".py": "Python", ".ts": "TypeScript", ".tsx": "TypeScript", ".js": "JavaScript",
        ".jsx": "JavaScript", ".go": "Go", ".cs": "C#", ".sql": "SQL", ".sh": "Shell",
        ".ps1": "Powershell", ".md": "Markdown", ".yaml": "YAML", ".yml": "YAML",
        ".json": "JSON", ".html": "HTML", ".css": "CSS", ".toml": "TOML",
    }
    langs: dict[str, dict] = {}
    excl = set(EXCLUDE_DIRS)
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d not in excl]
        for fn in fns:
            lang = ext_lang.get(os.path.splitext(fn)[1].lower())
            if not lang:
                continue
            fp = os.path.join(dp, fn)
            try:
                code = sum(1 for ln in open(fp, encoding="utf-8", errors="ignore") if ln.strip())
            except Exception:
                code = 0
            L = langs.setdefault(lang, {"Name": lang, "Files": []})
            L["Files"].append({"Location": fp, "Code": code, "Complexity": 0,
                               "Generated": False, "Minified": False})
    return list(langs.values())


def git(root: str, *args: str) -> str:
    try:
        out = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, timeout=30)
        return out.stdout.strip() if out.returncode == 0 else ""
    except Exception:
        return ""


def collect_provenance(root: str) -> dict:
    first = git(root, "log", "--reverse", "--format=%cs", "--max-parents=0")
    first_date = (first.splitlines() or [""])[0]
    latest = git(root, "log", "-1", "--format=%cs")
    commits = git(root, "rev-list", "--count", "HEAD")
    emails = [e for e in git(root, "log", "--format=%ae").splitlines() if e]
    distinct = sorted(set(emails))
    human = [e for e in distinct if not AI_BOT_EMAIL.search(e)]
    ai_commits = sum(1 for e in emails if AI_BOT_EMAIL.search(e))
    age_months = None
    if first_date and latest:
        try:
            d0 = _dt.date.fromisoformat(first_date)
            d1 = _dt.date.fromisoformat(latest)
            age_months = round((d1 - d0).days / 30.44, 1)
        except Exception:
            pass
    return {
        "firstCommit": first_date or None,
        "latestCommit": latest or None,
        "ageMonths": age_months,
        "commits": int(commits) if commits.isdigit() else None,
        "distinctAuthorEmails": len(distinct),
        "humanAuthorEmails": len(human),
        "directAiCommits": ai_commits,
        "aiAuthored": True,
        "notes": (
            "First-party application code is AI-authored (Claude Code / Cursor + various models), "
            "directed by a single person. distinctAuthorEmails counts git author emails verbatim — "
            "one person may commit from multiple machines/emails, so humanAuthorEmails over-counts "
            "people; directAiCommits counts commits authored directly by an AI bot identity (most "
            "AI-assisted work is committed under the human's identity, so this is a floor, not the total)."
        ),
    }


def estimate_traditional(app_code_lines: int) -> dict:
    kloc = app_code_lines / 1000.0
    py_low = round(app_code_lines / LOC_PER_DEV_YEAR[1])   # higher productivity → fewer PY
    py_high = round(app_code_lines / LOC_PER_DEV_YEAR[0])
    cost_low = py_low * LOADED_COST_PER_PERSON_YEAR[0]
    cost_high = py_high * LOADED_COST_PER_PERSON_YEAR[1]
    return {
        "personYearsLow": py_low,
        "personYearsHigh": py_high,
        "usdLow": cost_low,
        "usdHigh": cost_high,
        "klocBasis": round(kloc, 1),
        "methodology": (
            f"Productivity-band estimate on {app_code_lines:,} lines of first-party application "
            f"code (source+tests). Assumes {LOC_PER_DEV_YEAR[0]:,}–{LOC_PER_DEV_YEAR[1]:,} lines/"
            f"developer-year for complex multi-stack platform work including design, review, "
            f"coordination, test, and ops overhead, at "
            f"${LOADED_COST_PER_PERSON_YEAR[0]:,}–${LOADED_COST_PER_PERSON_YEAR[1]:,}/person-year "
            f"fully loaded. This is deliberately the best-available *rough* figure: it counts "
            f"output volume, not whether the same value could be reached with less code; it ignores "
            f"deferred maintenance/quality debt; and classic COCOMO would estimate substantially "
            f"higher (it over-weights large codebases). Treat as an order-of-magnitude, not a quote."
        ),
    }


def build(root: str, scc: str | None) -> dict:
    by_file = run_scc_by_file(scc, root) if scc else None
    counting_basis = "scc code lines (non-blank, non-comment)"
    if by_file is None:
        by_file = walk_fallback(root)
        counting_basis = "non-blank line count (scc unavailable; no complexity)"

    root_abs = os.path.abspath(root)
    files = []
    for L in by_file:
        name = L.get("Name", "?")
        for f in L.get("Files", []):
            loc = f.get("Location", "")
            rel = os.path.relpath(loc, root_abs)
            files.append({
                "rel": rel, "lang": name, "code": f.get("Code", 0),
                "cx": f.get("Complexity", 0), "cat": category(name),
                "gen": bool(f.get("Generated", False)) or bool(f.get("Minified", False)),
            })

    real = [f for f in files if not f["gen"]]
    generated = [f for f in files if f["gen"]]

    # language rollup (first-party, excluding generated)
    by_lang: dict[str, dict] = defaultdict(lambda: {"code": 0, "files": 0, "cx": 0, "cat": ""})
    for f in real:
        a = by_lang[f["lang"]]
        a["code"] += f["code"]; a["files"] += 1; a["cx"] += f["cx"]; a["cat"] = f["cat"]

    code_files = [f for f in real if f["cat"] == "code"]
    src = [f for f in code_files if not is_test(f["rel"])]
    tst = [f for f in code_files if is_test(f["rel"])]
    src_code = sum(f["code"] for f in src)
    tst_code = sum(f["code"] for f in tst)
    app_code = src_code + tst_code

    # component rollup (top-level dir), code-category only
    comp: dict[str, int] = defaultdict(int)
    for f in code_files:
        seg = f["rel"].replace("\\", "/").split("/")
        comp[seg[0] if len(seg) > 1 else "(root)"] += f["code"]

    def cat_total(c):
        return sum(f["code"] for f in real if f["cat"] == c)

    # library / vendored (measured only if present on disk)
    lib_total = 0
    lib_measured = False
    if scc:
        for tree in VENDORED_TREES:
            n = run_scc_total(scc, os.path.join(root_abs, tree))
            if n:
                lib_total += n; lib_measured = True

    scale = {
        "firstPartyCodeLines": app_code,
        "sourceLines": src_code,
        "testLines": tst_code,
        "testToSourceRatio": round(tst_code / src_code, 3) if src_code else None,
        "files": len(code_files),
        "byLanguage": sorted(
            [{"lang": k, "code": v["code"], "files": v["files"],
              "pct": round(100 * v["code"] / app_code, 1) if app_code else 0}
             for k, v in by_lang.items() if v["cat"] == "code" and v["code"] > 0],
            key=lambda x: -x["code"],
        ),
        "byComponent": sorted(
            [{"name": k, "code": v} for k, v in comp.items() if v > 0],
            key=lambda x: -x["code"],
        )[:20],
        "byCategory": {
            "code": cat_total("code"), "config": cat_total("config"),
            "docs": cat_total("docs"), "markup": cat_total("markup"),
        },
        "complexity": {
            "total": sum(f["cx"] for f in src),
            "perKloc": round(sum(f["cx"] for f in src) / (src_code / 1000), 1) if src_code else None,
        },
        "generated": {"files": len(generated), "code": sum(f["code"] for f in generated)},
        "library": {
            "codeLinesExcluded": lib_total if lib_measured else None,
            "measured": lib_measured,
            "note": (
                "Third-party/library code (node_modules, .venv, external) is measured only when "
                "present on the analysis host; it is excluded from all first-party figures above."
                if lib_measured else
                "Library code not measured on this host (dependencies not installed); first-party "
                "figures above are unaffected — they never include libraries."
            ),
        },
    }

    return {
        "_meta": {
            "schemaVersion": SCHEMA_VERSION,
            "generatedAt": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "commit": git(root, "rev-parse", "--short", "HEAD") or None,
            "branch": git(root, "rev-parse", "--abbrev-ref", "HEAD") or None,
            "countingBasis": counting_basis,
            "tool": TOOL,
            "methodology": (
                "First-party source is classified by language and component and split source-vs-test; "
                "libraries, vendored deps, generated/minified files, and the worktree are excluded "
                "from first-party totals (and library size is reported separately when measurable). "
                "Code lines exclude blank and comment lines when scc is used. This artifact is "
                "generated offline and committed — it reflects the commit recorded above, not live runtime."
            ),
        },
        "scale": scale,
        "structure": count_structure(root_abs),
        "dependencies": count_dependencies(root_abs),
        "provenance": collect_provenance(root),
        "tradEquivalent": estimate_traditional(app_code),
    }


def count_structure(root: str) -> dict:
    import glob
    def ndirs(p):
        return len([d for d in os.listdir(p) if os.path.isdir(os.path.join(p, d))]) if os.path.isdir(p) else 0
    def nfiles(pat):
        return len(glob.glob(os.path.join(root, pat), recursive=True))
    return {
        "mcpServerPackages": ndirs(os.path.join(root, "modules", "mcp_servers")),
        "services": nfiles("modules/services/*.py"),
        "apiModules": nfiles("modules/api/**/*.py"),
        "migrations": nfiles("alembic/versions/*.py"),
        "frontendComponents": nfiles("frontend/src/**/*.tsx"),
        "agentsSeeded": ndirs(os.path.join(root, "imports", "packages", "agents")),
        "jobsSeeded": ndirs(os.path.join(root, "imports", "packages", "jobs")),
    }


def count_dependencies(root: str) -> dict:
    def rd(p):
        try:
            return open(os.path.join(root, p), encoding="utf-8", errors="ignore").read()
        except Exception:
            return ""
    deps = {"python": None, "js": None, "go": None}
    poetry = rd("poetry.lock")
    if poetry:
        deps["python"] = len(re.findall(r"^\[\[package\]\]", poetry, re.M)) or None
    pkg = rd("frontend/package.json")
    if pkg:
        try:
            j = json.loads(pkg)
            deps["js"] = len(j.get("dependencies", {})) + len(j.get("devDependencies", {}))
        except Exception:
            pass
    gomod = rd("cli/go.mod")
    if gomod:
        deps["go"] = len(re.findall(r"^\s+[\w./-]+\s+v[\d]", gomod, re.M)) or None
    return deps


def validate(payload: dict, schema_path: str) -> list[str]:
    """Return a list of validation errors (empty == valid)."""
    errors: list[str] = []
    try:
        import jsonschema  # type: ignore
        schema = json.load(open(schema_path, encoding="utf-8"))
        v = jsonschema.Draft7Validator(schema)
        errors = [f"{'/'.join(map(str, e.path))}: {e.message}" for e in v.iter_errors(payload)]
    except ImportError:
        # light structural fallback when jsonschema isn't installed
        for key in ("_meta", "scale", "structure", "dependencies", "provenance", "tradEquivalent"):
            if key not in payload:
                errors.append(f"missing top-level key: {key}")
        if payload.get("scale", {}).get("firstPartyCodeLines", 0) <= 0:
            errors.append("scale.firstPartyCodeLines must be > 0")
    return errors


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate the codebase-stats artifact.")
    ap.add_argument("--root", default=None, help="repo root (default: git toplevel of cwd)")
    ap.add_argument("--out", default="frontend/public/codebase_stats.json", help="output path")
    ap.add_argument("--scc", default=None, help="path to scc (default: auto-detect)")
    ap.add_argument("--indent", type=int, default=2)
    ap.add_argument("--check", action="store_true", help="validate against schema; do not write")
    ap.add_argument("--stdout", action="store_true", help="print artifact to stdout instead of writing")
    args = ap.parse_args()

    root = args.root or (git(".", "rev-parse", "--show-toplevel") or os.getcwd())
    scc = find_scc(args.scc)
    schema_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "schemas", "codebase_stats.schema.json")

    payload = build(root, scc)

    errors = validate(payload, schema_path)
    if errors:
        print("SCHEMA VALIDATION FAILED:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        if args.check:
            return 1

    if args.check:
        print(f"OK: artifact valid. firstPartyCodeLines={payload['scale']['firstPartyCodeLines']:,} "
              f"commit={payload['_meta']['commit']} basis={payload['_meta']['countingBasis']}")
        return 0

    text = json.dumps(payload, indent=args.indent, ensure_ascii=False) + "\n"
    if args.stdout:
        sys.stdout.write(text)
    else:
        out = args.out if os.path.isabs(args.out) else os.path.join(root, args.out)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        open(out, "w", encoding="utf-8").write(text)
        print(f"wrote {out} ({payload['scale']['firstPartyCodeLines']:,} first-party code lines, "
              f"commit {payload['_meta']['commit']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
