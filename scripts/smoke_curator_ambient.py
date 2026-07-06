"""Smoke test for the BEFORE_LLM_CALL curator contributor.

Runs inside the API container. Seeds a synthetic curator message,
invokes the contributor directly, asserts the contribution comes back
with the expected shape and that `consumed_at` is stamped, then runs
the contributor again to confirm idempotence.

Run via:  docker exec laborforge-dev-api-1 python scripts/smoke_curator_ambient.py
"""

import asyncio
import json

from modules.database import SessionLocal
from modules.models import Message, Conversation
from modules.conversations.execution_hooks import ExecutionHookContext, HookStage
from modules.curator.ambient_context import curator_context_contributor


async def main() -> int:
    db = SessionLocal()
    try:
        conv = db.query(Conversation).order_by(Conversation.id.desc()).first()
        if conv is None:
            print("FAIL: no conversations in DB to test against")
            return 1
        print(f"[setup] using conversation id={conv.id} ecosystem={conv.ecosystem_id} agent={conv.agent_id}")

        synthetic = Message(
            conversation_id=conv.id,
            sender="agent",
            role="assistant",
            content_type="text",
            content="",
            response_type="CuratorContext:1.0",
            artifacts=[
                {
                    "artifact_id": "smoke-1",
                    "display_type": "definition",
                    "version": "1.0",
                    "title": "Ambient hook smoke test",
                    "data": {
                        "definition": "If you see this in the system prompt, the BEFORE_LLM_CALL hook fired.",
                    },
                    "metadata": {},
                    "priority": 0,
                }
            ],
            display_hints={"surface": "context_panel", "hide_in_transcript": True},
            message_metadata={"curator_context": True, "smoke_test": True},
        )
        db.add(synthetic)
        db.commit()
        db.refresh(synthetic)
        consumed_before = (synthetic.message_metadata or {}).get("consumed_at")
        print(f"[seed] curator message id={synthetic.id} consumed_at_before={consumed_before!r}")

        ctx = ExecutionHookContext(
            stage=HookStage.BEFORE_LLM_CALL,
            ecosystem_id=conv.ecosystem_id,
            conversation_id=conv.id,
            agent_id=conv.agent_id,
        )

        contribution = await curator_context_contributor(ctx)
        if contribution is None:
            print("FAIL: contributor returned None on first call; expected ContextContribution")
            return 1
        print(
            f"[call1] source={contribution.source} priority={contribution.priority} "
            f"meta={contribution.metadata}"
        )
        print(f"[call1] content:\n{contribution.content}\n")

        db.expire_all()
        refreshed = db.query(Message).filter(Message.id == synthetic.id).first()
        consumed_after = (refreshed.message_metadata or {}).get("consumed_at")
        print(f"[verify] consumed_at_after={consumed_after!r}")

        contribution2 = await curator_context_contributor(ctx)
        print(f"[call2] returned_none={contribution2 is None}")

        # Cleanup
        db.delete(refreshed)
        db.commit()
        print("[cleanup] synthetic message removed")

        # Assertions
        ok = True
        if contribution.source != "curator":
            print(f"FAIL: source != 'curator' (got {contribution.source!r})"); ok = False
        if "Ambient hook smoke test" not in contribution.content:
            print("FAIL: title missing from rendered content"); ok = False
        if "BEFORE_LLM_CALL hook fired" not in contribution.content:
            print("FAIL: body missing from rendered content"); ok = False
        if not consumed_after:
            print("FAIL: consumed_at not stamped after first call"); ok = False
        if contribution2 is not None:
            print("FAIL: second call returned a contribution; expected None after consumption"); ok = False
        # Priority is no longer asserted: it's now just a sort-stability
        # tiebreaker, not a relative-ordering claim. Operators configure
        # contributor ordering via cascading_config when needed.

        if ok:
            print("\nPASS: curator ambient context contributor end-to-end verified")
            return 0
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
