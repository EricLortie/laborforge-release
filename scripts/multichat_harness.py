"""Multi-session chat test harness.

Proves the Discord-style multi-party substrate: N distinct authenticated
*sessions of the same account* in one conversation, each posting from its own
client, with every session seeing every other session's messages.

It mints N session tokens server-side via the app's own JWT strategy
(no password needed), then drives the REAL HTTP API: one session opens a room,
all post session-tagged messages through ``/conversations/{slug}/messages/save``
(the ``/save`` variant persists without triggering an agent turn, so it needs no
LLM credits), then each reads the room back and we assert full cross-visibility.

Parameterised by env so it scales straight up, and the same scaffold extends to
presence / typing / multi-agent and the live WS push layer
(``/ws/conversations/{id}``, which broadcasts to every connection on a
conversation) next.

Run it inside the api container (dev has CSRF off; on prod add the
double-submit ``X-CSRF-Token`` header — see modules/security/csrf_protection.py):

    docker exec laborforge-dev-api-1 \
        env MULTICHAT_SESSIONS=5 MULTICHAT_MSGS=3 \
        python scripts/multichat_harness.py

Exit code is non-zero on failure, so it slots into CI / a smoke suite.
"""
import asyncio
import os
import sys
import uuid

import httpx

from modules.database import SessionLocal
from modules.models import Agent, User

BASE = os.getenv("MULTICHAT_BASE", "http://localhost:8000")
N_SESSIONS = int(os.getenv("MULTICHAT_SESSIONS", "3"))
MSGS_PER_SESSION = int(os.getenv("MULTICHAT_MSGS", "2"))


async def setup():
    """Pick a superuser + active agent and mint N session tokens — all while the
    ORM session is open (write_token lazy-loads ``user.memberships``)."""
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.is_superuser.is_(True)).order_by(User.id).first()
        agent = db.query(Agent).filter(Agent.is_active.is_(True)).order_by(Agent.id).first()
        assert user and agent, f"need a superuser + active agent (user={user}, agent={agent})"
        from modules.api.auth import get_jwt_strategy
        strat = get_jwt_strategy()
        tokens = [await strat.write_token(user) for _ in range(N_SESSIONS)]
        return user.email, tokens, agent.id, agent.ecosystem_id
    finally:
        db.close()


def _slug(payload):
    if isinstance(payload, dict):
        return payload.get("slug") or (payload.get("conversation") or {}).get("slug")
    return None


def _messages(payload):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        return payload.get("messages") or payload.get("items") or []
    return []


async def main() -> int:
    actor, tokens, agent_id, eco = await setup()
    print(f"actor={actor} agent_id={agent_id} ecosystem={eco} "
          f"sessions={len(tokens)} msgs_each={MSGS_PER_SESSION}")

    sessions = [
        httpx.AsyncClient(base_url=BASE, cookies={"auth": t},
                          headers={"X-Ecosystem-ID": str(eco)}, timeout=30)
        for t in tokens
    ]
    try:
        r = await sessions[0].post("/api/conversations",
                                   json={"agent_id": agent_id, "title": "multi-session harness room"})
        print("create room:", r.status_code)
        if r.status_code >= 300:
            print("  body:", r.text[:600]); return 1
        slug = _slug(r.json())
        print("room slug:", slug)
        if not slug:
            print("  no slug in:", str(r.json())[:400]); return 1

        sent = []
        for i, s in enumerate(sessions):
            for k in range(MSGS_PER_SESSION):
                content = f"[session-{i}] msg-{k} {uuid.uuid4().hex[:6]}"
                rr = await s.post(f"/api/conversations/{slug}/messages/save",
                                  json={"content": content})
                if rr.status_code < 300:
                    sent.append(content)
                else:
                    print(f"  post fail session-{i}: {rr.status_code} {rr.text[:200]}")
        print(f"posted {len(sent)}/{N_SESSIONS * MSGS_PER_SESSION} messages from {N_SESSIONS} sessions")

        print("=== cross-visibility (every session must see every message) ===")
        all_pass = len(sent) == N_SESSIONS * MSGS_PER_SESSION
        for i, s in enumerate(sessions):
            rr = await s.get(f"/api/conversations/{slug}/messages")
            seen = {(m.get("content") or "") for m in _messages(rr.json() if rr.status_code < 300 else [])}
            visible = sum(1 for c in sent if c in seen)
            ok = visible == len(sent)
            all_pass = all_pass and ok
            print(f"  session-{i}: sees {visible}/{len(sent)} messages  {'OK' if ok else 'MISSING'}")

        print("RESULT:", "PASS — all sessions see all sources' messages"
              if all_pass else "FAIL — see above")
        print(f"(note) throwaway test room slug={slug}")
        return 0 if all_pass else 1
    finally:
        for s in sessions:
            await s.aclose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
