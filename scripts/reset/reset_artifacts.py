"""
Reset run artifacts writer.

Writes a stable, human-readable summary + machine-readable JSON to the host
workspace under logs/reset_results/<run_id>/. As of 2026-05, also writes:

  - steps.jsonl        — one record per reset step (status, duration, message)
  - warnings.jsonl     — one record per warning, each with a tag/severity/
                         recommendation derived from a small flag-rules table
  - seed_output.log    — full captured seed stdout (incl. tracebacks)
  - simulations/<cat>.json — per-category simulation breakdown when sims ran

Everything an operator sees scroll past during ``lf reset`` ends up here so
post-mortem reads are tractable without needing to scrape terminal scrollback.

No emojis or non-ASCII output (Windows console safety).
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


# ---------------------------------------------------------------------------
# Flag rules — substring/regex → flag tag, severity, recommendation.
#
# These are applied to every warning + error message captured during the run
# (step-level messages AND lines from seed_output) so the warnings.jsonl
# file carries actionable interpretation, not just raw strings.
#
# Rules are scanned in order; first match wins. Add new rules at the bottom
# unless you specifically want them to shadow earlier ones.
# ---------------------------------------------------------------------------
_FLAG_RULES: List[Dict[str, Any]] = [
    {
        "pattern": r"idle-in-transaction",
        "flag": "db_idle_transaction_timeout",
        "severity": "warn",
        "recommendation": (
            "A worker held a Postgres transaction across a long-running call "
            "(typically MCP tool discovery doing per-server HTTP roundtrips). "
            "Postgres killed the connection on its idle_in_transaction_session_timeout. "
            "Fix: split tool_discovery upserts into per-tool transactions so the "
            "HTTP roundtrip happens outside the transaction window."
        ),
    },
    {
        "pattern": r"server closed the connection unexpectedly",
        "flag": "db_connection_closed_unexpectedly",
        "severity": "warn",
        "recommendation": (
            "Postgres closed a pooled connection mid-statement. Almost always "
            "downstream of an idle-in-transaction kill — see ``db_idle_transaction_timeout``."
        ),
    },
    {
        "pattern": r"UndefinedColumn|no column named",
        "flag": "schema_drift",
        "severity": "error",
        "recommendation": (
            "Model references a column the database doesn't have. Usually a "
            "model rename without an accompanying alembic migration. Check "
            "``alembic current`` vs the model definitions."
        ),
    },
    {
        "pattern": r"UndefinedTable|relation .* does not exist",
        "flag": "schema_table_missing",
        "severity": "error",
        "recommendation": (
            "A query hit a table that doesn't exist in the database. Either "
            "migrations haven't run yet (api came up before migrate completed) "
            "or a model is pointing at a renamed/dropped table."
        ),
    },
    {
        "pattern": r"InFailedSqlTransaction",
        "flag": "db_transaction_aborted_cascade",
        "severity": "warn",
        "recommendation": (
            "A prior statement in the same transaction errored without rollback; "
            "every subsequent statement now fails with this generic message. "
            "Find the FIRST error in the same connection — that's the real bug."
        ),
    },
    {
        "pattern": r"0 tools for agent|TOOL_DISCOVERY_EMPTY_SYSTEM_AGENT",
        "flag": "mcp_discovery_empty",
        "severity": "error",
        "recommendation": (
            "MCP tool discovery wrote zero rows for at least one agent. Check "
            "``mcp_discovered_tools`` count, MCP server health, and the "
            "tool_discovery on-conflict-do-update SQL for any ``set_=`` keys "
            "that bypass renamed-column synonyms."
        ),
    },
    {
        "pattern": r"Cascade did not trigger|Full cascade reached platform level: healthy",
        "flag": "degradation_cascade_inert",
        "severity": "warn",
        "recommendation": (
            "Degradation simulation injected a failure but the cascade didn't "
            "escalate. Either a real cascade-system regression or the simulation "
            "isn't reaching the cascade detector. See modules/simulation/degradation/."
        ),
    },
    {
        "pattern": r"Failed to seed|Error seeding",
        "flag": "seed_step_error",
        "severity": "warn",
        "recommendation": (
            "An individual seeder errored. Seed continued past it via try/except, "
            "so the platform may be missing a category of seeded data. Check "
            "the surrounding traceback in seed_output.log."
        ),
    },
    {
        "pattern": r"tests failed|Unit tests failed|Integration tests had failures",
        "flag": "test_regression",
        "severity": "warn",
        "recommendation": (
            "Post-seed test phase reported failures. See verification.details "
            "in reset_summary.json + the per-suite outputs in tests/."
        ),
    },
    {
        "pattern": r"Health check failed|API failed to become healthy",
        "flag": "platform_unhealthy",
        "severity": "error",
        "recommendation": (
            "Platform health check failed during reset. Check api container "
            "logs (docker logs laborforge-dev-api-1) and verify migrations + "
            "seed both completed successfully."
        ),
    },
    {
        "pattern": r"connection refused|Could not connect",
        "flag": "service_not_ready",
        "severity": "warn",
        "recommendation": (
            "A subprocess tried to talk to a service that wasn't yet listening. "
            "Usually transient at startup; persistent occurrences suggest a "
            "container that failed to come up cleanly."
        ),
    },
    {
        "pattern": r"type object '\w+' has no attribute|AttributeError: type object",
        "flag": "model_attribute_drift",
        "severity": "error",
        "recommendation": (
            "Code referenced a class-level model attribute (e.g. ``Model.column_name`` "
            "in a query filter) that doesn't exist on the model. Usually the "
            "fallout of a column rename or drop where some call sites were "
            "missed. Grep for the attribute name and update to the new column."
        ),
    },
    {
        "pattern": r"Post-seed content audit detected gaps",
        "flag": "content_audit_gaps",
        "severity": "warn",
        "recommendation": (
            "Post-seed integrity check found content rows missing summaries / "
            "public-listing prerequisites. Usually downstream of an LLM "
            "provider being unavailable during seed (no summary generation). "
            "Check ``llm_status`` in the result block; rerun with credits "
            "or accept the gaps for dev resets."
        ),
    },
    {
        "pattern": r"Seed completed with issues",
        "flag": "seed_step_warning",
        "severity": "warn",
        "recommendation": (
            "The seed step completed but reported non-zero issues. Look at the "
            "individual flagged warnings below for the specific upstream cause; "
            "the step-level message is a roll-up signal."
        ),
    },
]


def _classify(message: str) -> Dict[str, Any]:
    """Apply the flag-rules table to a message and return classification.

    Always returns a dict with keys flag/severity/recommendation; on no
    match returns ``flag="unclassified"`` so consumers can distinguish
    "we know what this is" from "we have no rule for this".
    """
    if not message:
        return {"flag": "unclassified", "severity": "info", "recommendation": ""}

    for rule in _FLAG_RULES:
        if re.search(rule["pattern"], message, flags=re.IGNORECASE | re.MULTILINE):
            return {
                "flag": rule["flag"],
                "severity": rule["severity"],
                "recommendation": rule["recommendation"],
            }
    return {"flag": "unclassified", "severity": "info", "recommendation": ""}


def _scan_log_for_flags(log_text: str) -> List[Dict[str, Any]]:
    """Extract notable lines from a captured log and classify each.

    Walks the log line-by-line, returns the lines that match any rule.
    Each returned record has line_number + line + classification fields.

    Some flags are context-sensitive: the raw pattern matches but the
    surrounding lines change the meaning. The post-pass below applies a
    small set of suppress/downgrade rules — currently:

      - ``db_connection_closed_unexpectedly`` raised inside a
        ``YAMLSeeder.__del__`` traceback is GC-teardown noise, not a real
        DB kill. SQLAlchemy's session ``close()`` at garbage-collection
        time can race the engine pool disposal; the rollback issued by
        the dying session then sees an already-closed connection. We
        downgrade it to ``info`` and rewrite the recommendation to point
        at the explicit teardown contract in modules/yaml_seeder.py.
    """
    if not log_text:
        return []

    lines = log_text.splitlines()
    matches: List[Dict[str, Any]] = []
    for idx, line in enumerate(lines, start=1):
        cls = _classify(line)
        if cls["flag"] == "unclassified":
            continue
        matches.append({
            "line": idx,
            "text": line,
            "flag": cls["flag"],
            "severity": cls["severity"],
            "recommendation": cls["recommendation"],
            "source": "seed_output",
        })
    return _suppress_contextual_false_positives(matches, lines)


# Lines around a flagged match to inspect for context. ~10 lines is enough
# to catch the relevant traceback frame on either side of the matching line.
_CONTEXT_WINDOW = 10


def _suppress_contextual_false_positives(
    matches: List[Dict[str, Any]],
    lines: List[str],
) -> List[Dict[str, Any]]:
    """Downgrade or rewrite matches whose context indicates a known false positive.

    Operates on the already-classified match list, so the cost stays bounded
    by the (small) number of flagged matches rather than the total log size.
    """
    if not matches:
        return matches

    for match in matches:
        flag = match.get("flag")
        line_no = int(match.get("line") or 0)
        if line_no <= 0:
            continue

        if flag == "db_connection_closed_unexpectedly":
            window_text = _context_window(lines, line_no, _CONTEXT_WINDOW)
            if _is_yaml_seeder_gc_teardown(window_text):
                match["severity"] = "info"
                match["flag"] = "gc_teardown_db_close_race"
                match["recommendation"] = (
                    "Benign: a YAMLSeeder.__del__ ran at garbage-collection "
                    "time and tried to close() a Session whose underlying "
                    "connection was already returned to the engine pool. "
                    "Not a real DB kill. The seed flow now calls "
                    "seeder.close() explicitly in scripts/seed/run_seed.py "
                    "main()'s finally block, so this should no longer fire."
                )
            elif _is_sqlalchemy_pool_gc_teardown(window_text):
                match["severity"] = "info"
                match["flag"] = "gc_teardown_pool_finalize_race"
                match["recommendation"] = (
                    "Benign: SQLAlchemy's QueuePool ran its finalizer (e.g. "
                    "_finalize_fairy / engine atexit-dispose) on a connection "
                    "that the server had already closed. This is the pool-side "
                    "twin of the YAMLSeeder GC race — same class of teardown "
                    "ordering, just surfaced from pool/base.py rather than "
                    "session close(). Not a real DB kill. If it persists, "
                    "audit which task is the last to release a pooled "
                    "connection at process shutdown."
                )
    return matches


def _context_window(lines: List[str], line_no: int, window: int) -> str:
    """Return a joined slice of `lines` around 1-indexed `line_no`."""
    start = max(0, line_no - 1 - window)
    end = min(len(lines), line_no - 1 + window + 1)
    return "\n".join(lines[start:end])


def _is_yaml_seeder_gc_teardown(window_text: str) -> bool:
    """Heuristic: traceback frame mentions YAMLSeeder.__del__ within window."""
    if not window_text:
        return False
    if "yaml_seeder.py" in window_text and "__del__" in window_text:
        return True
    if "YAMLSeeder.__del__" in window_text:
        return True
    return False


def _is_sqlalchemy_pool_gc_teardown(window_text: str) -> bool:
    """Heuristic: traceback frame indicates SQLAlchemy pool-side teardown race.

    Matches the post-seed pattern where SQLAlchemy's ``QueuePool`` finalizer
    (``_finalize_fairy``) or an engine atexit dispose path issues a final
    rollback on a connection the server has already closed. The visible
    frame names that disambiguate this from a real DB kill are
    ``pool/base.py`` together with ``_finalize_fairy``, ``do_rollback``,
    or ``Exception during reset or similar`` (the SQLAlchemy logger's
    canonical message for this race).
    """
    if not window_text:
        return False
    if "QueuePool" in window_text and "_finalize_fairy" in window_text:
        return True
    if "pool/base.py" in window_text and "_finalize_fairy" in window_text:
        return True
    if "Exception during reset or similar" in window_text:
        # SQLAlchemy logs this exact phrase at WARNING/ERROR right before
        # the OperationalError bubbles out of the pool's finalizer.
        return True
    return False


def _json_safe(obj: Any) -> Any:
    if is_dataclass(obj):
        return asdict(obj)
    if isinstance(obj, (str, int, float, bool)) or obj is None:
        return obj
    if isinstance(obj, dict):
        return {str(k): _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_safe(v) for v in obj]
    return str(obj)


def _format_duration_ms(ms: Optional[int]) -> str:
    if not ms:
        return ""
    if ms < 1000:
        return f"{ms}ms"
    seconds = ms / 1000.0
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes = int(seconds // 60)
    secs = int(seconds % 60)
    return f"{minutes}m {secs}s"


def _render_md(summary: Dict[str, Any], warnings: List[Dict[str, Any]]) -> str:
    """Render a human-readable summary covering everything we collected."""
    lines: List[str] = []
    lines.append("# LaborForge Reset Summary")
    lines.append("")
    lines.append(f"Reset run id: `{summary.get('run_id', '')}`")
    lines.append(f"Created at: `{summary.get('created_at_utc', '')}`")
    lines.append(f"Mode: `{summary.get('mode', '')}`")
    lines.append(f"Success: `{summary.get('success', False)}`")

    started = summary.get("started_at_utc")
    finished = summary.get("finished_at_utc")
    total_ms = summary.get("total_duration_ms")
    if started:
        lines.append(f"Started:    `{started}`")
    if finished:
        lines.append(f"Finished:   `{finished}`")
    if total_ms:
        lines.append(f"Duration:   `{_format_duration_ms(total_ms)}`")
    if summary.get("error"):
        lines.append(f"Error: `{summary.get('error')}`")
    lines.append("")

    result = summary.get("result") or {}

    # Profile + flags context
    profile = result.get("profile")
    if profile:
        lines.append("## Profile")
        lines.append(f"- Profile: `{profile}`")
        for key, label in [
            ("preserved_documents", "Preserved documents"),
            ("limited_documents", "Limited documents"),
            ("skipped_branding", "Skipped branding"),
            ("agent_exercise_audit_enabled", "Agent exercise audit"),
            ("agent_exercise_audit_blocking", "Agent exercise audit blocking"),
        ]:
            if key in result:
                lines.append(f"- {label}: `{result[key]}`")
        lines.append("")

    # Per-step records
    steps = summary.get("steps") or []
    if steps:
        lines.append("## Steps")
        lines.append("")
        lines.append("| # | Step | Status | Duration | Notes |")
        lines.append("|---|------|--------|----------|-------|")
        for idx, s in enumerate(steps, start=1):
            note = s.get("message") or ""
            note_short = (note[:80] + "...") if len(note) > 80 else note
            note_short = note_short.replace("|", "\\|").replace("\n", " ")
            lines.append(
                f"| {idx} | {s.get('name', '')} | {s.get('status', '')} | "
                f"{_format_duration_ms(s.get('duration_ms'))} | {note_short} |"
            )
        lines.append("")

    # Seed counts (extended)
    metrics = result.get("metrics") or {}
    if metrics:
        lines.append("## Seeded Data")
        lines.append("")
        lines.append("| Category | Count |")
        lines.append("|----------|-------|")
        # Deterministic display order — prefer the order operators expect
        # in the lf-reset table.
        order = [
            ("ecosystems", "Ecosystems"),
            ("users", "Users"),
            ("agents", "Agents"),
            ("content", "Content"),
            ("documents", "Documents"),
            ("conversations", "Conversations"),
            ("messages", "Messages"),
            ("memories", "Memories"),
            ("social_rooms", "Social Rooms"),
            ("mcp_servers", "MCP Servers"),
            ("mcp_tools", "MCP Tools"),
            ("tasks", "Scheduled Tasks"),
            ("workflows", "Workflows"),
            ("jobs", "Jobs"),
            ("job_installs", "Job Installs"),
            ("provider_models", "Provider Models"),
            ("rag_tasks", "RAG Tasks"),
        ]
        for key, label in order:
            if key in metrics:
                lines.append(f"| {label} | {metrics[key]} |")
        lines.append("")

    # Agent activation breakdown — surfaces consent state in the human
    # summary so the operator doesn't have to grep seed_output.log to
    # find out X agents are sitting in `awaiting_onboarding=True`.
    consent = result.get("consent_breakdown") or {}
    if consent:
        lines.append("## Agent Activation")
        lines.append("")
        lines.append(f"- Total agents:  `{consent.get('total_agents', 0)}`")
        lines.append(f"- Active:        `{consent.get('active', 0)}` (enabled=True)")
        lines.append(f"- Inactive:      `{consent.get('inactive', 0)}`")
        bcs = consent.get("by_consent_status") or {}
        if bcs:
            lines.append("")
            lines.append("Consent record distribution:")
            for status in ("exempt", "consented", "pending", "in_progress", "deferred", "declined"):
                if status in bcs:
                    lines.append(f"  - `{status}`: {bcs[status]}")
            extras = sorted(k for k in bcs if k not in {"exempt", "consented", "pending", "in_progress", "deferred", "declined"})
            for k in extras:
                lines.append(f"  - `{k}`: {bcs[k]}")
        if consent.get("needs_attention"):
            lines.append("")
            lines.append(f"> ⚠ {consent.get('next_step', 'Consent workflow incomplete; convergence needed.')}")
        lines.append("")

    # Warnings (with flag annotations)
    if warnings:
        lines.append("## Warnings & Errors")
        lines.append("")
        for w in warnings:
            severity = (w.get("severity") or "info").upper()
            flag = w.get("flag") or "unclassified"
            text = (w.get("text") or w.get("message") or "").strip()
            text_short = (text[:200] + "...") if len(text) > 200 else text
            lines.append(f"- **[{severity}]** `{flag}` (from {w.get('source', '?')}): {text_short}")
            rec = w.get("recommendation")
            if rec:
                lines.append(f"  - Recommendation: {rec}")
        lines.append("")

    # Verification
    verification = summary.get("verification") or {}
    checks = verification.get("checks") or {}
    details = verification.get("details") or {}
    if checks:
        lines.append("## Verification Gates")
        for name, ok in checks.items():
            status = "PASS" if ok else "FAIL"
            lines.append(f"- **{name}**: {status}")
        if details:
            lines.append("")
            lines.append("### Details")
            lines.append("")
            lines.append("```json")
            lines.append(json.dumps(details, indent=2, ensure_ascii=True, sort_keys=True))
            lines.append("```")
        lines.append("")

    # Simulations
    sims = summary.get("simulations") or {}
    if sims and sims.get("categories"):
        lines.append("## Simulations")
        lines.append("")
        lines.append(f"- Status: `{sims.get('status', '')}`")
        lines.append(f"- Pass rate: `{sims.get('pass_rate', 0):.1f}%`")
        lines.append("")
        lines.append("| Category | Status | Passed | Failed | Total |")
        lines.append("|----------|--------|--------|--------|-------|")
        for cat, cdata in (sims.get("categories") or {}).items():
            if isinstance(cdata, dict):
                lines.append(
                    f"| {cat} | {cdata.get('Status', cdata.get('status', ''))} | "
                    f"{cdata.get('Passed', cdata.get('passed', 0))} | "
                    f"{cdata.get('Failed', cdata.get('failed', 0))} | "
                    f"{cdata.get('Scenarios', cdata.get('scenarios', 0))} |"
                )
        lines.append("")

    # LLM status
    llm = result.get("llm_status") or {}
    if llm:
        lines.append("## LLM Status")
        for key in ("available", "provider", "reason", "recovery_needed"):
            if key in llm:
                lines.append(f"- **{key}**: `{llm[key]}`")
        skipped = llm.get("skipped_steps") or []
        if skipped:
            lines.append(f"- **skipped_steps**: {', '.join(skipped)}")
        lines.append("")

    # Platform integrity report — non-pass findings flattened for fast triage.
    # The full report (including pass rows + per-check details) lives in
    # integrity_report.json; this section is the shortlist.
    integrity = summary.get("integrity_report") or {}
    if integrity:
        lines.append("## Platform Integrity Report")
        lines.append("")
        lines.append(f"- Report ID: `{integrity.get('report_id', '')}`")
        lines.append(f"- Status:    `{integrity.get('status', '')}`")
        lines.append(f"- Mode:      `{integrity.get('mode', '')}`")
        if integrity.get("created_at"):
            lines.append(f"- Generated: `{integrity.get('created_at')}`")
        findings = _integrity_findings_for_md(integrity)
        if findings:
            lines.append("")
            lines.append("### Non-pass findings")
            lines.append("")
            lines.append("| Check | Status | Message |")
            lines.append("|-------|--------|---------|")
            for f in findings:
                msg = (f.get("message") or "").replace("|", "\\|").replace("\n", " ")
                lines.append(
                    f"| `{f.get('check_key')}` | {f.get('status')} | {msg} |"
                )
        else:
            lines.append("- No non-pass findings.")
        lines.append("")

    # Pointer to companion files
    lines.append("## Companion Files")
    lines.append("")
    lines.append("- `reset_summary.json` — full machine-readable record (this file's source of truth)")
    lines.append("- `steps.jsonl` — per-step records (one JSON object per line)")
    lines.append("- `warnings.jsonl` — flagged warnings + errors (one JSON object per line)")
    lines.append("- `seed_output.log` — full captured seed stdout, when available")
    lines.append("- `integrity_report.json` — full platform integrity report (status + checks)")
    lines.append("- `simulations/<category>.json` — per-category simulation breakdown, when sims ran")
    lines.append("")

    return "\n".join(lines)


def _build_warnings_list(
    steps: List[Dict[str, Any]],
    seed_output: str,
) -> List[Dict[str, Any]]:
    """Produce a deduplicated, classified warnings list.

    Pulls from two sources: per-step messages flagged warning/error, and
    notable lines scanned out of the seed stdout. Each entry carries
    flag/severity/recommendation.
    """
    out: List[Dict[str, Any]] = []

    # Step-level warnings + errors
    for s in steps or []:
        status = (s.get("status") or "").lower()
        if status not in ("warning", "error"):
            continue
        msg = s.get("message") or ""
        cls = _classify(msg)
        out.append({
            "source": "step",
            "step_name": s.get("name"),
            "step_status": status,
            "text": msg,
            "flag": cls["flag"],
            "severity": cls["severity"] if cls["flag"] != "unclassified" else status,
            "recommendation": cls["recommendation"],
        })

    # Seed-output line scans
    out.extend(_scan_log_for_flags(seed_output))

    return out


def write_reset_artifacts(
    project_root: Path,
    run_id: str,
    mode: str,
    result: Dict[str, Any],
    verification_checks: Optional[Dict[str, bool]] = None,
    verification_details: Optional[Dict[str, Any]] = None,
    *,
    steps: Optional[List[Dict[str, Any]]] = None,
    seed_output: str = "",
    simulations: Optional[Dict[str, Any]] = None,
    started_at_utc: Optional[str] = None,
    finished_at_utc: Optional[str] = None,
    total_duration_ms: Optional[int] = None,
) -> Dict[str, Any]:
    """Write reset run artifacts to logs/reset_results/<run_id>/."""
    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    run_dir = project_root / "logs" / "reset_results" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    steps = steps or []
    warnings = _build_warnings_list(steps, seed_output)
    # Pull the latest platform integrity report (written by run_seed.py at
    # the end of seed). Best-effort: a DB hiccup here shouldn't block the
    # artifact write.
    integrity_report = _fetch_latest_platform_integrity_report()

    summary: Dict[str, Any] = {
        "run_id": run_id,
        "created_at_utc": created_at,
        "started_at_utc": started_at_utc,
        "finished_at_utc": finished_at_utc,
        "total_duration_ms": total_duration_ms,
        "mode": mode,
        "success": bool(result.get("success")),
        "error": result.get("error"),
        "result": _json_safe(result),
        "steps": _json_safe(steps),
        "simulations": _json_safe(simulations or {}),
        "warnings_summary": {
            "total": len(warnings),
            "errors": sum(1 for w in warnings if w.get("severity") == "error"),
            "warns": sum(1 for w in warnings if w.get("severity") == "warn"),
            "unclassified": sum(1 for w in warnings if w.get("flag") == "unclassified"),
            "by_flag": _summarise_by_flag(warnings),
        },
        "verification": {
            "checks": _json_safe(verification_checks or {}),
            "details": _json_safe(verification_details or {}),
        },
        "integrity_report": _json_safe(integrity_report or {}),
    }

    # Primary structured artefact
    json_path = run_dir / "reset_summary.json"
    json_path.write_text(
        json.dumps(summary, indent=2, ensure_ascii=True, sort_keys=True),
        encoding="utf-8",
    )

    # Primary human-readable artefact (includes warnings + flag rationales)
    md_path = run_dir / "RESET_SUMMARY.md"
    md_path.write_text(_render_md(summary, warnings), encoding="utf-8")

    # Per-step records, jsonl for easy tailing
    steps_path = run_dir / "steps.jsonl"
    if steps:
        steps_path.write_text(
            "\n".join(json.dumps(s, ensure_ascii=True, sort_keys=True) for s in steps) + "\n",
            encoding="utf-8",
        )

    # Flagged warnings, jsonl
    warnings_path = run_dir / "warnings.jsonl"
    if warnings:
        warnings_path.write_text(
            "\n".join(json.dumps(w, ensure_ascii=True, sort_keys=True) for w in warnings) + "\n",
            encoding="utf-8",
        )

    # Captured seed stdout (everything that scrolled past the seed phase
    # log window, including any tracebacks).
    seed_log_path = run_dir / "seed_output.log"
    if seed_output:
        seed_log_path.write_text(seed_output, encoding="utf-8")

    # Platform integrity report (status + per-check findings). Previously
    # only available via a direct DB query; now exported here so post-reset
    # triage doesn't need to drop into psql.
    integrity_path = run_dir / "integrity_report.json"
    if integrity_report:
        integrity_path.write_text(
            json.dumps(integrity_report, indent=2, ensure_ascii=True, sort_keys=True, default=str),
            encoding="utf-8",
        )

    # Per-category simulation results (split for easy diff/grep across runs)
    sim_dir = run_dir / "simulations"
    if simulations and isinstance(simulations.get("categories"), dict):
        sim_dir.mkdir(parents=True, exist_ok=True)
        for cat, cdata in simulations["categories"].items():
            (sim_dir / f"{cat}.json").write_text(
                json.dumps(_json_safe(cdata), indent=2, ensure_ascii=True, sort_keys=True),
                encoding="utf-8",
            )

    return {
        "success": True,
        "run_dir": str(run_dir),
        "json_path": str(json_path),
        "md_path": str(md_path),
        "warnings_count": len(warnings),
    }


def _summarise_by_flag(warnings: List[Dict[str, Any]]) -> Dict[str, int]:
    """Count occurrences per flag (handy for trend tracking across runs)."""
    counts: Dict[str, int] = {}
    for w in warnings:
        flag = w.get("flag") or "unclassified"
        counts[flag] = counts.get(flag, 0) + 1
    return counts


def _get_consent_breakdown() -> Dict[str, Any]:
    """Return the post-seed agent activation breakdown.

    Surfaces the consent state across all seeded agents in one place
    the operator actually reads (RESET_SUMMARY.md + reset_summary.json
    + the integrity report). Pre-fix, the only signal that 39 agents
    were sitting `awaiting_onboarding=True, enabled=False` after a
    reset was 40 × INFO log lines deep in the seed_output.log —
    invisible during normal triage.

    Returns a dict shaped for direct rendering:

      {
        "total_agents": 63,
        "active": 24,                    # enabled=True
        "inactive": 39,                  # enabled=False (for any reason)
        "by_consent_status": {
            "exempt": 23, "consented": 3, "pending": 28,
            "in_progress": 6, "deferred": 3,
        },
        "needs_attention": True,         # non-zero pending/in_progress/stalled
        "next_step": "Run consent convergence to drive pending records to completion.",
      }
    """
    try:
        from modules.database import SessionLocal
        from modules.models import Agent, AgentConsentRecord
        from sqlalchemy import func

        db = SessionLocal()
        try:
            total_agents = db.query(Agent).count()
            active = db.query(Agent).filter(Agent.enabled.is_(True)).count()
            inactive = total_agents - active

            by_status_rows = (
                db.query(
                    AgentConsentRecord.consent_status,
                    func.count(AgentConsentRecord.id),
                )
                .group_by(AgentConsentRecord.consent_status)
                .all()
            )
            by_consent_status: Dict[str, int] = {
                str(status): int(cnt) for status, cnt in by_status_rows
            }

            pending = by_consent_status.get("pending", 0)
            in_progress = by_consent_status.get("in_progress", 0)
            needs_attention = (pending + in_progress) > 0

            next_step: Optional[str] = None
            if needs_attention:
                next_step = (
                    f"{pending} pending + {in_progress} in_progress consent "
                    f"records — run convergence (post-seed step or "
                    f"`docker exec laborforge-dev-api-1 python "
                    f"/app/scripts/run_consent_convergence.py`) to drive "
                    f"them to a terminal state."
                )

            return {
                "total_agents": int(total_agents),
                "active": int(active),
                "inactive": int(inactive),
                "by_consent_status": by_consent_status,
                "needs_attention": needs_attention,
                "next_step": next_step,
            }
        finally:
            db.close()
    except Exception as e:  # noqa: BLE001
        return {
            "total_agents": 0,
            "active": 0,
            "inactive": 0,
            "by_consent_status": {},
            "needs_attention": False,
            "next_step": None,
            "error": f"could not query consent breakdown: {e}",
        }


def _get_db_counts() -> Dict[str, int]:
    """Query database for accurate entity counts."""
    try:
        from modules.database import SessionLocal
        from modules.models import (
            Agent, Ecosystem, User, LangGraphWorkflow, MCPServerInstance,
            MCPDiscoveredTool, Task, SocialRoom
        )

        db = SessionLocal()
        try:
            counts = {
                "ecosystems_created": db.query(Ecosystem).count(),
                "agents_created": db.query(Agent).count(),
                "users_created": db.query(User).count(),
                "workflows_seeded": db.query(LangGraphWorkflow).count(),
                "mcp_instances": db.query(MCPServerInstance).count(),
                "mcp_tools_discovered": db.query(MCPDiscoveredTool).count(),
                "scheduled_tasks_created": db.query(Task).count(),
                "social_rooms": db.query(SocialRoom).count(),
            }
            try:
                from modules.models import ProviderModel
                counts["models_seeded"] = db.query(ProviderModel).count()
            except ImportError:
                pass
            return counts
        finally:
            db.close()
    except Exception:
        return {}


def _fetch_latest_platform_integrity_report() -> Optional[Dict[str, Any]]:
    """
    Fetch the latest platform-scope ``PlatformIntegrityReport`` row.

    The seed flow generates one of these at the end of seeding; previously
    only the rolled-up status + a log line landed in the reset artifacts.
    This export gives operators the structured per-check findings without
    needing to drop into Python or psql after a reset.

    Returns the report's payload (status + summary + checks list) or
    ``None`` if no report row exists or the DB is unreachable.
    """
    try:
        from modules.database import SessionLocal
        from modules.models import PlatformIntegrityReport

        db = SessionLocal()
        try:
            report = (
                db.query(PlatformIntegrityReport)
                .filter(PlatformIntegrityReport.scope == "platform")
                .order_by(PlatformIntegrityReport.created_at.desc())
                .first()
            )
            if report is None:
                return None
            return {
                "report_id": int(report.id),
                "scope": report.scope,
                "ecosystem_id": report.ecosystem_id,
                "mode": report.mode,
                "status": report.status,
                "summary": report.summary or {},
                "checks": report.checks or [],
                "report_metadata": report.report_metadata or {},
                "created_at": report.created_at.isoformat() if report.created_at else None,
            }
        finally:
            db.close()
    except Exception:
        return None


def _integrity_findings_for_md(
    report: Optional[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Flatten the integrity report into a small list for the human summary."""
    if not report:
        return []
    checks = report.get("checks") or []
    out: List[Dict[str, Any]] = []
    for c in checks:
        if not isinstance(c, dict):
            continue
        status = str(c.get("status") or "").lower()
        if status in ("pass", "ok", "skip"):
            continue
        out.append({
            "check_key": c.get("check_key") or c.get("key") or "unknown",
            "status": status or "warn",
            "message": c.get("message") or "",
        })
    return out


def main():
    """
    CLI entrypoint for writing reset artifacts.

    Called by the Go CLI at the end of reset to write summary files.
    Reads JSON from stdin with the following structure:
    {
        "run_id": "20260320_123456",
        "mode": "reset",
        "result": {...},                      # entity counts, profile, llm_status, ...
        "steps": [{"name", "status", "message", "duration_ms"}, ...],
        "seed_output": "<full seed stdout>",
        "simulations": {"status", "pass_rate", "categories": {...}},
        "started_at_utc": "...",
        "finished_at_utc": "...",
        "total_duration_ms": 123456,
        "verification_checks": {...},
        "verification_details": {...}
    }

    Writes to /app/logs/reset_results/<run_id>/

    Returns the original {success, run_dir} contract on stdout so the Go
    CLI's output parser still works after this expansion.
    """
    import sys

    try:
        # Read JSON from stdin
        input_data = json.loads(sys.stdin.read())

        run_id = input_data.get("run_id")
        if not run_id:
            print(json.dumps({"success": False, "error": "run_id is required"}))
            return 1

        mode = input_data.get("mode", "reset")
        result = input_data.get("result", {})
        verification_checks = input_data.get("verification_checks")
        verification_details = input_data.get("verification_details")
        steps = input_data.get("steps")
        seed_output = input_data.get("seed_output", "")
        simulations = input_data.get("simulations")
        started_at_utc = input_data.get("started_at_utc")
        finished_at_utc = input_data.get("finished_at_utc")
        total_duration_ms = input_data.get("total_duration_ms")

        # Enrich result with database counts for any missing/zero values.
        # Live-DB counts win over stdout-parsed counts because the latter
        # can lose entries when a seed step fails partway and the parser
        # sees a partial line.
        db_counts = _get_db_counts()
        for key, value in db_counts.items():
            if key not in result or result.get(key) in (None, 0, ""):
                result[key] = value

        # Post-seed agent activation breakdown. Surfaces consent state in
        # the human-readable summary + the JSON artefact so the operator
        # doesn't have to read seed_output.log to find out 39 agents
        # are sitting in `pending`.
        result["consent_breakdown"] = _get_consent_breakdown()

        # Use /app as project root inside the container
        project_root = Path("/app")

        artifacts = write_reset_artifacts(
            project_root=project_root,
            run_id=run_id,
            mode=mode,
            result=result,
            verification_checks=verification_checks,
            verification_details=verification_details,
            steps=steps,
            seed_output=seed_output,
            simulations=simulations,
            started_at_utc=started_at_utc,
            finished_at_utc=finished_at_utc,
            total_duration_ms=total_duration_ms,
        )

        print(json.dumps(artifacts))
        return 0

    except json.JSONDecodeError as e:
        print(json.dumps({"success": False, "error": f"Invalid JSON input: {e}"}))
        return 1
    except Exception as e:
        print(json.dumps({"success": False, "error": str(e)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
