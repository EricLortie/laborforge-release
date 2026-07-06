"""
Platform Chat round-trip smoke test (no LLM required).

Exercises the new admin-ecosystem platform chat surface end-to-end via
the external agent integration — the same path the local coding agent
(and any other registered external agent) uses when it calls
``/api/external/tools/execute``.

What it validates:

  1. The two rooms (``platform-public`` + ``platform-private``) exist
     and ``list_platform_chat_rooms`` reports the bridge is running.
  2. Posting via ``post_platform_chat_message`` lands a message in the
     conversation, persisted, with the calling agent recorded as sender.
  3. Reading via ``get_platform_chat_messages`` returns the just-posted
     message (round-trip check).
  4. The MonitoringEventBus → chat bridge fires for at least one event
     class. We trigger a synthetic ``LOG_ERROR`` and look for the
     resulting system message in the private room.

Run via the smoke runner:
    lf tools call smoke --param suite=platform_chat

Or directly inside the API container:
    docker exec laborforge-dev-api-1 python tests/smoke_test_platform_chat.py

Environment:
    SMOKE_VERBOSE       1 to dump raw payloads on failure.

Pre-reqs:
  - The admin ecosystem (id=1) must be seeded.
  - The local coding agent must be re-bootstrapped after any `lf` reset
    (see CLAUDE.md "Re-bootstrap the External Agent After Every Reset").
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import uuid
from typing import Any, Dict, Optional, Tuple


# ---------------------------------------------------------------------------
# MCP unwrap (matches smoke_test_tool_integration.py)
# ---------------------------------------------------------------------------

from tests._smoke_harness import parse_mcp_result


def _parse_mcp_result(result_data: Any) -> Any:
    return parse_mcp_result(result_data, text_fallback=True)


async def _call(
    client, tool: str, params: Dict[str, Any]
) -> Tuple[bool, Any, str, int]:
    t0 = time.time()
    try:
        result = await client.execute_tool(tool, params)
    except Exception as e:
        ms = int((time.time() - t0) * 1000)
        return False, None, f"exception: {type(e).__name__}: {str(e)[:120]}", ms
    ms = int((time.time() - t0) * 1000)
    if not getattr(result, "success", False):
        return False, None, f"tool_error: {str(result.error)[:120]}", ms
    payload = _parse_mcp_result(result.result)
    if isinstance(payload, dict) and payload.get("status") == "error":
        msg = payload.get("error") or str(payload)
        return False, payload, f"app_error: {str(msg)[:160]}", ms
    return True, payload, "", ms


# ---------------------------------------------------------------------------
# Reporter (compact)
# ---------------------------------------------------------------------------


class Report:
    def __init__(self, verbose: bool):
        self.verbose = verbose
        self.rows = []  # type: ignore[var-annotated]
        self.t0 = time.time()

    def record(self, name: str, ok: bool, ms: int, detail: str = "") -> None:
        marker = "OK  " if ok else "FAIL"
        print(f"  [{marker}] {name:50} {ms:>5}ms  {detail[:90]}")
        self.rows.append({"name": name, "ok": ok, "ms": ms, "detail": detail})
        if not ok and self.verbose:
            print(f"        detail: {detail}")

    def section(self, name: str) -> None:
        print(f"\n--- {name} ---")

    def summary(self) -> bool:
        elapsed = int(time.time() - self.t0)
        passed = sum(1 for r in self.rows if r["ok"])
        total = len(self.rows)
        print()
        print("=" * 70)
        print(f"  PLATFORM CHAT SMOKE — {passed}/{total} passed in {elapsed}s")
        print("=" * 70)
        if passed != total:
            print()
            for r in self.rows:
                if not r["ok"]:
                    print(f"  ✗ {r['name']}: {r['detail']}")
        return passed == total


# ---------------------------------------------------------------------------
# Sections
# ---------------------------------------------------------------------------


async def section_discovery(client, report: Report) -> Dict[str, Any]:
    """Verify the rooms exist and the routing table is loaded."""
    report.section("1. Discovery — rooms + routing table")
    ok, payload, err, ms = await _call(client, "list_platform_chat_rooms", {})
    routed = (payload or {}).get("routed_event_types") or []
    report.record(
        "list_platform_chat_rooms",
        ok,
        ms,
        f"rooms={len((payload or {}).get('rooms', []))} routed={len(routed)}"
        if ok
        else err,
    )
    if not ok:
        return {"rooms": []}

    rooms = payload.get("rooms") or []
    by_kind = {r.get("kind"): r for r in rooms}
    report.record(
        "rooms.public_present", "public" in by_kind, 0,
        by_kind.get("public", {}).get("slug", "missing"),
    )
    report.record(
        "rooms.private_present", "private" in by_kind, 0,
        by_kind.get("private", {}).get("slug", "missing"),
    )
    # The bridge runs in the API + worker processes — NOT the MCP server
    # process this tool runs in. Section 3 verifies actual bridge
    # operation by emitting an event in a worker process and observing
    # the bridge's post; here we just confirm the routing table is
    # present (proof the module loaded).
    report.record(
        "routing_table.present", len(routed) > 0, 0,
        f"routed_event_types={len(routed)}",
    )
    return payload


async def section_post_then_read(client, report: Report, room: str) -> bool:
    """Post a tagged message, then read it back. Round-trip proof."""
    report.section(f"2. Round-trip on room={room}")
    nonce = uuid.uuid4().hex[:12]
    content = f"smoke-test post nonce={nonce} room={room}"

    ok_post, post_payload, err, ms = await _call(
        client,
        "post_platform_chat_message",
        {
            "room": room,
            "content": content,
            "event_type": "smoke.platform_chat",
            "metadata": {"nonce": nonce, "smoke": True},
        },
    )
    report.record(
        f"post_platform_chat_message[{room}]",
        ok_post,
        ms,
        f"id={(post_payload or {}).get('id')}" if ok_post else err,
    )
    if not ok_post:
        return False
    posted_id = post_payload.get("id")

    # Read back: limit 25 should easily include our just-posted message.
    ok_read, read_payload, err, ms = await _call(
        client,
        "get_platform_chat_messages",
        {"room": room, "limit": 25},
    )
    report.record(
        f"get_platform_chat_messages[{room}]",
        ok_read,
        ms,
        f"n={len((read_payload or {}).get('messages', []))}" if ok_read else err,
    )
    if not ok_read:
        return False

    msgs = read_payload.get("messages") or []
    found = next((m for m in msgs if m.get("id") == posted_id), None)
    report.record(
        f"round_trip[{room}].posted_message_present",
        found is not None,
        0,
        f"posted_id={posted_id} content_match="
        f"{(found or {}).get('content') == content}",
    )
    if found is None:
        return False

    # Sender attribution: the local coding agent is an agent — sender_kind
    # should be "agent", and metadata.posted_via should be "mcp_tool".
    is_agent = found.get("sender_type") == "agent"
    has_mcp_marker = (found.get("metadata") or {}).get("posted_via") == "mcp_tool"
    report.record(
        f"round_trip[{room}].sender_attribution",
        is_agent and has_mcp_marker,
        0,
        f"sender_type={found.get('sender_type')} posted_via="
        f"{(found.get('metadata') or {}).get('posted_via')}",
    )
    nonce_match = (found.get("metadata") or {}).get("nonce") == nonce
    report.record(
        f"round_trip[{room}].metadata_preserved", nonce_match, 0,
        f"nonce_in_metadata={nonce_match}",
    )
    return True


async def section_bridge_event(client, report: Report) -> bool:
    """Trigger an event in a worker process and check the bridge posted.

    Why through Celery: the MonitoringEventBus is in-process, and the
    bridge subscribes inside the API + Celery worker processes. A one-
    shot ``python tests/...`` subprocess (where this file runs) does NOT
    have the bridge subscribed, so emitting from here would publish to
    no one. Dispatching via Celery ensures the emit happens in a worker,
    which has the bridge wired through ``worker_process_init``.
    """
    report.section("3. Bridge — event from worker reaches private room")

    # Get baseline message id so we can detect the bridge's post.
    ok, before_payload, err, ms = await _call(
        client, "get_platform_chat_messages", {"room": "private", "limit": 1},
    )
    if not ok:
        report.record("bridge.baseline_read", False, ms, err)
        return False
    before_msgs = before_payload.get("messages") or []
    baseline_id = before_msgs[0]["id"] if before_msgs else 0

    # Dispatch the emit into a worker. The worker process has the bridge
    # subscribed; the bridge's callback formats + rate-limits + posts.
    nonce = uuid.uuid4().hex[:10]
    try:
        from modules.celery_app import celery_app

        celery_app.send_task(
            "modules.tasks.platform_chat_tasks.emit_test_monitoring_event",
            kwargs={
                "event_type": "log_error",
                "ecosystem_id": 1,
                "agent_id": None,
                "data": {
                    "message": f"smoke-test synthetic LOG_ERROR nonce={nonce}",
                    "logger": "tests.smoke_test_platform_chat",
                    "category": "smoke",
                    "smoke_nonce": nonce,
                },
            },
            queue="low_priority",
        )
    except Exception as e:
        report.record(
            "bridge.dispatch_via_celery", False, 0, f"send_task failed: {e}"
        )
        return False
    report.record("bridge.dispatch_via_celery", True, 0, f"nonce={nonce}")

    # Worker pickup + emit + bridge fanout is asynchronous. Allow ~10s
    # since Celery pickup latency varies and the bridge's burst-coalesce
    # window can briefly delay individual posts.
    found: Optional[Dict[str, Any]] = None
    deadline = time.time() + 10.0
    poll_count = 0
    while time.time() < deadline and found is None:
        poll_count += 1
        await asyncio.sleep(0.5)
        ok, after_payload, err, _ms = await _call(
            client,
            "get_platform_chat_messages",
            {"room": "private", "limit": 15},
        )
        if not ok:
            continue
        for m in (after_payload.get("messages") or []):
            if m.get("id") <= baseline_id:
                continue
            md = m.get("metadata") or {}
            # Match either the smoke nonce (most precise) or a freshly-
            # routed log_error envelope (fallback when burst-coalescing
            # collapsed our event into a previous summary).
            if md.get("smoke_nonce") == nonce:
                found = m
                break
            if md.get("event_class") == "log_error" or m.get("event_type") in (
                "log_error", "log_error.coalesced",
            ):
                found = m
                break

    report.record(
        "bridge.private_room_received_log_error",
        found is not None,
        int(poll_count * 500),
        f"event_type={(found or {}).get('event_type')}"
        if found else "no new bridge message in 10s",
    )
    return found is not None


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


async def run_all() -> bool:
    from tests._smoke_harness import bootstrap_platform_client, get_claude_code_token

    verbose = os.getenv("SMOKE_VERBOSE", "0") == "1"

    print("=" * 70)
    print("  Platform Chat smoke test — round-trip via external agent")
    print(f"  Started: {time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())}")
    print("  No LLM inference. Tests admin-ecosystem platform chat rooms.")
    print("=" * 70)

    token = get_claude_code_token()
    if not token:
        print(
            "\n  FAIL — no local coding agent token found. After `lf` reset, "
            "re-bootstrap with:\n"
            "    docker exec laborforge-dev-api-1 python -c "
            "'from modules.database import SessionLocal; "
            "from modules.services.local_coding_agent_registration_service import "
            "bootstrap_local_coding_agent; "
            "db=SessionLocal(); print(bootstrap_local_coding_agent(db, force=True))'\n"
        )
        return False

    client = bootstrap_platform_client(token=token, timeout=60)
    report = Report(verbose=verbose)

    try:
        await section_discovery(client, report)
        await section_post_then_read(client, report, "public")
        await section_post_then_read(client, report, "private")
        await section_bridge_event(client, report)
    finally:
        await client.close()

    return report.summary()


if __name__ == "__main__":
    ok = asyncio.run(run_all())
    sys.exit(0 if ok else 1)
