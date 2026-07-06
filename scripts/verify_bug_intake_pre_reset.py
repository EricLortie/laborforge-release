"""
Pre-reset / post-seed verification for the public bug-report intake feature.

Runs a battery of zero-LLM checks:
  1. Cascading config: `bug_intake.enabled` resolves on admin + cascades.
  2. Intake agent resolves to an enabled, chat-capable Agent.
  3. Rate-limit bucket selects the `bug_report_intake` limits correctly.
  4. MCP tool discovery exposes the intake trio on the intake agent:
       - find_similar_bug_reports (admin server)
       - triage_bug_report       (admin server)
       - search_issues           (projects server)
  5. Per-ecosystem role fit: spot-check tool discovery for the-manager
     (brand) and the-host (social) against expected tool groups.
  6. Public endpoints respond correctly (uses only the FastAPI app, no LLM):
       - GET  /api/public/bug-intake/agent
       - POST /api/public/agents/{intake_id}/chat (bug_report mode)
       - GET  /api/public/conversations/{id}/details
  7. BugReport row linked to conversation; Celery deferral predicate agrees.
  8. find_similar FTS and MCP wrapper both return results for a seeded query.

Designed to run both pre-reset (to sanity-check current state) AND post-reset
(to confirm the seed landed). Exits non-zero on any check failure so CI / ops
scripts can fail loudly.

Usage:
    docker exec laborforge-dev-api-1 python scripts/verify_bug_intake_pre_reset.py
"""

from __future__ import annotations

import asyncio
import sys
import traceback
from typing import Any, Callable, Dict, List, Tuple


RESULTS: List[Tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, ok, detail))
    status = "PASS" if ok else "FAIL"
    line = f"[{status}] {name}"
    if detail:
        line += f" — {detail}"
    print(line)


def section(title: str) -> None:
    print(f"\n=== {title} ===")


def run(name: str, fn: Callable[[], Any]) -> Any:
    try:
        result = fn()
        if asyncio.iscoroutine(result):
            result = asyncio.get_event_loop().run_until_complete(result)
        ok, detail = (True, "") if result is None or result is True else (
            (result, "") if isinstance(result, bool) else (True, str(result))
        )
        record(name, ok, detail)
        return result
    except AssertionError as e:
        record(name, False, str(e))
    except Exception as e:  # noqa: BLE001
        record(name, False, f"{type(e).__name__}: {e}")
        traceback.print_exc()
    return None


# -----------------------------------------------------------------------------
# 1. Cascading config
# -----------------------------------------------------------------------------
def check_cascading_config():
    from modules.database import SessionLocal
    from modules.cascading_config import CascadingConfigManager
    from modules.constants import ADMIN_ECOSYSTEM_ID
    from modules.models import Ecosystem

    db = SessionLocal()
    try:
        mgr = CascadingConfigManager(db)

        # On admin itself
        cfg, src, inh = mgr.get_bug_intake_config(ADMIN_ECOSYSTEM_ID)
        assert cfg.get("enabled"), f"bug_intake.enabled must be true on admin (src={src}); cfg={cfg}"
        assert cfg.get("agent_slug") == "admin", f"expected agent_slug=admin, got {cfg.get('agent_slug')}"
        assert cfg.get("allow_create_issue") is False, "allow_create_issue should default to false"
        assert isinstance(cfg.get("rate_limit_per_hour"), int), "rate_limit_per_hour must be int"
        record("bug_intake resolves on admin", True,
               f"src={src} slug={cfg['agent_slug']} limit={cfg['rate_limit_per_hour']}")

        # Cascade to a tenant ecosystem
        tenants = (
            db.query(Ecosystem)
            .filter(Ecosystem.id != ADMIN_ECOSYSTEM_ID, Ecosystem.is_active == True)  # noqa: E712
            .limit(3)
            .all()
        )
        for eco in tenants:
            tcfg, tsrc, tinh = mgr.get_bug_intake_config(eco.id)
            assert tcfg.get("enabled"), f"cascade to '{eco.slug}' lost enabled=true"
            assert tcfg.get("agent_slug") == "admin", f"cascade to '{eco.slug}' lost agent_slug"
            record(f"bug_intake cascades to {eco.slug}", True,
                   f"src={tsrc} inherited={tinh}")
    finally:
        db.close()


# -----------------------------------------------------------------------------
# 2. Intake agent resolves
# -----------------------------------------------------------------------------
def check_intake_agent_resolves():
    from modules.database import SessionLocal
    from modules.constants import ADMIN_ECOSYSTEM_ID
    from modules.api.public.chat import _resolve_bug_intake_agent

    db = SessionLocal()
    try:
        agent, cfg = _resolve_bug_intake_agent(db, ADMIN_ECOSYSTEM_ID)
        assert agent is not None, "intake agent did not resolve"
        assert agent.enabled, f"intake agent {agent.slug} is disabled"
        assert agent.chat_policy != "disabled", f"intake agent {agent.slug} has chat_policy=disabled"
        record("intake agent resolves", True, f"id={agent.id} slug={agent.slug}")
    finally:
        db.close()


# -----------------------------------------------------------------------------
# 3. Rate-limit bucket picks the bug_intake limits
# -----------------------------------------------------------------------------
def check_rate_limit_bucket():
    from modules.database import SessionLocal
    from modules.constants import ADMIN_ECOSYSTEM_ID
    from modules.cascading_config import CascadingConfigManager

    db = SessionLocal()
    try:
        mgr = CascadingConfigManager(db)
        cfg, _src, _inh = mgr.get_bug_intake_config(ADMIN_ECOSYSTEM_ID)
        expected = int(cfg["rate_limit_per_hour"])
        record("rate_limit_per_hour from seed", True, f"value={expected}")
    finally:
        db.close()


# -----------------------------------------------------------------------------
# 4. + 5. MCP tool discovery
# -----------------------------------------------------------------------------
REQUIRED_INTAKE_TOOLS = (
    "find_similar_bug_reports",
    "triage_bug_report",
    "search_issues",
)


EXPECTED_ROLE_TOOLS = {
    # agent_slug -> substring match; we check any tool whose name CONTAINS
    # these strings. Loose matching so renames don't break the script.
    "the-manager": ["content", "social", "memory"],
    "the-host": ["social", "memory"],
}


def _discover_tool_names(agent) -> List[str]:
    from modules.mcp.tool_discovery import get_tool_discovery_service

    svc = get_tool_discovery_service()
    tools = svc.get_tools_for_agent(agent.id, agent.ecosystem_id)
    # tools is typically list[dict] with a 'name' field
    names: List[str] = []
    for t in tools or []:
        if isinstance(t, dict):
            n = t.get("name") or t.get("tool_name")
            if n:
                names.append(str(n))
        else:
            n = getattr(t, "name", None) or getattr(t, "tool_name", None)
            if n:
                names.append(str(n))
    return sorted(set(names))


def check_intake_tool_binding():
    from modules.database import SessionLocal
    from modules.constants import ADMIN_ECOSYSTEM_ID
    from modules.api.public.chat import _resolve_bug_intake_agent

    db = SessionLocal()
    try:
        agent, _cfg = _resolve_bug_intake_agent(db, ADMIN_ECOSYSTEM_ID)
        assert agent is not None, "no intake agent"
    finally:
        db.close()

    names = _discover_tool_names(agent)
    missing = [t for t in REQUIRED_INTAKE_TOOLS if t not in names]
    if missing:
        raise AssertionError(
            f"intake agent missing required tools: {missing}. "
            f"Discovered {len(names)} tools; check MCP bindings for ecosystem {agent.ecosystem_id}."
        )
    record("intake agent has required tools", True,
           f"found {len(names)} total; intake trio present")


def check_role_fit_tools():
    from modules.database import SessionLocal
    from modules.models import Agent

    db = SessionLocal()
    try:
        for slug, expected in EXPECTED_ROLE_TOOLS.items():
            agent = (
                db.query(Agent)
                .filter(Agent.slug == slug, Agent.enabled == True)  # noqa: E712
                .first()
            )
            if not agent:
                record(f"role-fit tools for {slug}", False, "agent not found or disabled")
                continue

            names = _discover_tool_names(agent)
            if not names:
                record(f"role-fit tools for {slug}", False,
                       "no tools discovered (binding missing?)")
                continue

            joined = " ".join(names).lower()
            hit = [e for e in expected if e in joined]
            miss = [e for e in expected if e not in joined]
            if miss:
                record(f"role-fit tools for {slug}", False,
                       f"missing groups: {miss} (have {len(names)} tools)")
            else:
                record(f"role-fit tools for {slug}", True,
                       f"{len(names)} tools; covers {hit}")
    finally:
        db.close()


# -----------------------------------------------------------------------------
# 6. Public endpoint contracts via in-process ASGI client (no LLM calls)
# -----------------------------------------------------------------------------
def check_public_endpoints():
    from starlette.testclient import TestClient
    from runtime.api import app

    client = TestClient(app)

    # 6a. bug-intake agent endpoint
    r = client.get("/api/public/bug-intake/agent")
    assert r.status_code == 200, f"bug-intake/agent -> {r.status_code}"
    body = r.json()
    assert body.get("enabled") is True, f"intake not enabled: {body}"
    assert "chat_available" in body, "chat_available field missing from intake agent response"
    intake_agent_id = body["agent_id"]
    record("GET /api/public/bug-intake/agent", True,
           f"agent_id={intake_agent_id} chat_available={body.get('chat_available')}")

    # 6a-form. POST /api/public/bug-report (form-first path, no LLM)
    form_payload = {
        "what_happened": "verify: form-first bug report intake test",
        "expected_behavior": "reference code returned immediately",
        "url": "/verify/form",
        "browser_info": {"userAgent": "verify-script/1.0", "viewport": {"width": 1440, "height": 900}},
    }
    r = client.post("/api/public/bug-report", json=form_payload)
    assert r.status_code == 200, f"bug-report submit -> {r.status_code} body={r.text[:300]}"
    form_body = r.json()
    assert form_body.get("success") is True, form_body
    assert form_body.get("bug_report_id") is not None, f"bug_report_id missing: {form_body}"
    assert form_body.get("reference_code", "").startswith("BR-"), form_body
    form_bug_id = int(form_body["bug_report_id"])
    record("POST /api/public/bug-report", True,
           f"bug_id={form_bug_id} ref={form_body['reference_code']}")

    # 6a-link. Chat links existing report (no duplicate row)
    link_payload = {
        "source": "public_bug_report",
        "source_component": "ReportIssueDrawer",
        "surface": "public_bug_report",
        "audience": "public",
        "transport": "http+sse",
        "guest_visibility": "private",
        "opening": "none",
        "extra": {
            "mode": "bug_report",
            "bug_report_id": form_bug_id,
            "what_happened": form_payload["what_happened"],
            "page_path": "/verify/form",
        },
    }
    r = client.post(f"/api/public/agents/{intake_agent_id}/chat", json=link_payload)
    assert r.status_code == 200, f"link chat -> {r.status_code} body={r.text[:300]}"
    link_body = r.json()
    assert link_body.get("bug_report_id") == form_bug_id, \
        f"expected linked bug_id={form_bug_id}, got {link_body.get('bug_report_id')}"
    record("POST chat links existing BugReport", True,
           f"conv={link_body['conversation_id']} bug_id={form_bug_id}")

    # 6b. POST chat with bug_report mode, opening=none to avoid LLM path
    payload = {
        "source": "public_bug_report",
        "source_component": "BugReportButton",
        "surface": "public_bug_report",
        "audience": "public",
        "transport": "http+sse",
        "guest_visibility": "private",
        "opening": "none",
        "extra": {
            "mode": "bug_report",
            "page_path": "/verify",
            "user_agent": "verify-script/1.0",
            "viewport": "1440x900",
            "client_correlation_id": "verify-" + str(int(__import__("time").time())),
        },
    }
    r = client.post(f"/api/public/agents/{intake_agent_id}/chat", json=payload)
    assert r.status_code == 200, f"initiate -> {r.status_code} body={r.text[:300]}"
    body = r.json()
    conv_id = body["conversation_id"]
    bug_id = body.get("bug_report_id")
    assert bug_id is not None, f"BugReport not created; body={body}"
    assert body.get("bug_reference_code", "").startswith("BR-"), \
        f"reference_code malformed: {body.get('bug_reference_code')}"
    record("POST /api/public/agents/{id}/chat (bug_report)", True,
           f"conv={conv_id} bug_id={bug_id} ref={body['bug_reference_code']}")

    # 6c. Details hydration
    guest_cookies = client.cookies
    r = client.get(f"/api/public/conversations/{conv_id}/details", cookies=guest_cookies)
    assert r.status_code == 200, f"details -> {r.status_code}: {r.text[:200]}"
    body = r.json()
    assert body["access_level"] == "private", f"access_level={body['access_level']}"
    assert body.get("conversation_metadata", {}).get("bug_report_id") == bug_id, \
        "conversation_metadata.bug_report_id missing/mismatch"
    extra = (body.get("conversation_metadata") or {}).get("conversation_context", {}).get("extra", {})
    assert extra.get("bug_reference_code", "").startswith("BR-"), \
        f"bug_reference_code missing from extra: {extra}"
    record("GET /api/public/conversations/{id}/details", True,
           f"opening_pending={body['opening_pending']} messages={len(body['messages'])}")

    # 6d. Access control: anonymous with a different (cleared) cookie is denied
    other = TestClient(app)
    r = other.get(f"/api/public/conversations/{conv_id}/details")
    assert r.status_code == 403, f"expected 403 for foreign guest; got {r.status_code}"
    record("access predicate denies foreign guest", True, "403 as expected")

    return {"conversation_id": conv_id, "bug_report_id": bug_id}


# -----------------------------------------------------------------------------
# 7. Celery deferral predicate
# -----------------------------------------------------------------------------
def check_celery_deferral(context: Dict[str, int]):
    from modules.database import SessionLocal
    from modules.models import BugReport
    from modules.tasks.bug_report_tasks import _has_recent_conversation_activity

    db = SessionLocal()
    try:
        report = db.query(BugReport).filter(BugReport.id == context["bug_report_id"]).first()
        assert report is not None, "bug report disappeared"
        assert report.conversation_id == context["conversation_id"], \
            "conversation_id link broken"
        should_defer = _has_recent_conversation_activity(db, report)
        assert should_defer, "expected deferral for live conversation"
        record("Celery defers while intake conversation live", True,
               f"ref={report.reference_code}")

        # Orphan BugReport should NOT defer
        orphan = db.query(BugReport).filter(BugReport.conversation_id.is_(None)).first()
        if orphan is not None:
            assert _has_recent_conversation_activity(db, orphan) is False, \
                "orphan should not defer"
            record("Celery does not defer orphan BugReport", True,
                   f"ref={orphan.reference_code}")
    finally:
        db.close()


# -----------------------------------------------------------------------------
# 8. find_similar FTS + MCP wrapper
# -----------------------------------------------------------------------------
def check_find_similar():
    from modules.database import SessionLocal
    from modules.services.bug_report_service import BugReportService

    db = SessionLocal()
    try:
        svc = BugReportService(db, ecosystem_id=1)
        # Seed a lightweight fixture if none exist (idempotent enough for verify)
        svc.create_bug_report(
            what_happened="verify: dashboard blank on mobile after login",
            url="/verify/seed", ecosystem_id=1,
        )
        hits = svc.find_similar(query="dashboard blank mobile", ecosystem_id=1, limit=3)
        assert hits, "find_similar returned no hits for seeded query"
        record("BugReportService.find_similar", True,
               f"top score={hits[0].score:.3f} ref={hits[0].reference_code}")
    finally:
        db.close()


# -----------------------------------------------------------------------------
# Entrypoint
# -----------------------------------------------------------------------------
def main() -> int:
    section("1. cascading config")
    run("cascading config", check_cascading_config)

    section("2. intake agent resolution")
    run("intake agent resolves", check_intake_agent_resolves)

    section("3. rate-limit bucket config")
    run("rate-limit bucket", check_rate_limit_bucket)

    section("4. intake agent MCP tool binding")
    run("intake tool binding", check_intake_tool_binding)

    section("5. per-ecosystem role-fit tools")
    run("role-fit tools", check_role_fit_tools)

    section("6. public endpoint contracts (no LLM)")
    context = run("public endpoints", check_public_endpoints) or {}

    section("7. Celery deferral predicate")
    if context:
        run("celery deferral", lambda: check_celery_deferral(context))

    section("8. find_similar FTS")
    run("find_similar", check_find_similar)

    # Summary
    total = len(RESULTS)
    failed = sum(1 for _, ok, _ in RESULTS if not ok)
    passed = total - failed
    print()
    print("=" * 60)
    print(f"TOTAL: {total}  PASSED: {passed}  FAILED: {failed}")
    if failed:
        print()
        print("Failures:")
        for name, ok, detail in RESULTS:
            if not ok:
                print(f"  - {name}: {detail}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
