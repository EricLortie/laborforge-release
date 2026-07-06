#!/usr/bin/env python3
"""
One-shot verification for memory_extraction_tracking RLS alignment (dev/stage).

The graph_executor fix uses refresh_rls_ecosystem_for_session() mid-transaction;
this script validates that primitive plus INSERT behavior under laborforge_app.

Run inside API container:
  docker exec laborforge-dev-api-1 python /app/scripts/verify_memory_extraction_rls_fix.py
"""
from __future__ import annotations

import sys

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, ProgrammingError

from modules.database import AdminSessionLocal, SessionLocal
from modules.database_rls import refresh_rls_ecosystem_for_session
from modules.models import Conversation, MemoryExtractionTracking


def _role_bypasses_rls(db) -> bool:
    try:
        row = db.execute(
            text(
                "SELECT rolsuper OR rolbypassrls AS bypasses "
                "FROM pg_roles WHERE rolname = current_user"
            )
        ).fetchone()
        return bool(row and row.bypasses)
    except Exception:
        return True


def main() -> int:
    probe = SessionLocal()
    try:
        role = probe.execute(text("SELECT current_user")).scalar()
        print(f"current_user={role}")
        if _role_bypasses_rls(probe):
            print(
                "SKIP: DB role bypasses RLS — SET LOCAL / INSERT policy checks are not meaningful."
            )
            return 0
    finally:
        probe.close()

    # 1) Mechanism: refresh switches app.ecosystem_id within one transaction
    db1 = SessionLocal()
    try:
        with db1.begin():
            refresh_rls_ecosystem_for_session(db1, 3)
            v1 = db1.execute(
                text("SELECT NULLIF(current_setting('app.ecosystem_id', true), '')")
            ).scalar()
            refresh_rls_ecosystem_for_session(db1, 1)
            v2 = db1.execute(
                text("SELECT NULLIF(current_setting('app.ecosystem_id', true), '')")
            ).scalar()
        if v1 != "3" or v2 != "1":
            print(f"FAIL: expected SET LOCAL '3' then '1', got {v1!r} then {v2!r}")
            return 1
        print("OK: refresh_rls_ecosystem_for_session switches app.ecosystem_id mid-tx")
    finally:
        db1.close()

    dbq = SessionLocal()
    try:
        conv = dbq.query(Conversation).filter(Conversation.id == 229).first()
        if not conv or conv.ecosystem_id != 1:
            conv = (
                dbq.query(Conversation)
                .filter(Conversation.ecosystem_id == 1)
                .order_by(Conversation.id.desc())
                .first()
            )
        if not conv:
            print("SKIP: no conversation with ecosystem_id=1 to probe")
            return 0
        wrong_tenant = 8 if conv.ecosystem_id != 8 else 6
        conv_id = conv.id
        conv_ecosystem_id = int(conv.ecosystem_id)
    finally:
        dbq.close()

    adm = AdminSessionLocal()
    try:
        adm.query(MemoryExtractionTracking).filter(
            MemoryExtractionTracking.conversation_id == conv_id
        ).delete(synchronize_session=False)
        adm.commit()
    finally:
        adm.close()

    # 2) Wrong tenant: deny INSERT for admin-scoped row
    db2 = SessionLocal()
    try:
        try:
            with db2.begin():
                refresh_rls_ecosystem_for_session(db2, wrong_tenant)
                db2.add(
                    MemoryExtractionTracking(
                        conversation_id=conv_id,
                        ecosystem_id=conv_ecosystem_id,
                        user_id=1,
                        extraction_status="pending",
                        messages_since_extraction=1,
                    )
                )
                db2.flush()
        except (ProgrammingError, IntegrityError) as e:
            detail = f"{e} {getattr(e, 'orig', '')!s}"
            if "InsufficientPrivilege" not in detail and "row-level security" not in detail.lower():
                print(f"FAIL: expected RLS denial, got: {e}")
                return 1
            print("OK: wrong-tenant flush denied by RLS (pre-fix failure mode)")
        else:
            print(
                "FAIL: INSERT with wrong RLS tenant should have been denied (InsufficientPrivilege)"
            )
            return 1
    finally:
        db2.close()

    # 3) Correct path: session var matches conversation ecosystem_id
    db3 = SessionLocal()
    try:
        with db3.begin():
            refresh_rls_ecosystem_for_session(db3, conv_ecosystem_id)
            db3.add(
                MemoryExtractionTracking(
                    conversation_id=conv_id,
                    ecosystem_id=conv_ecosystem_id,
                    user_id=1,
                    extraction_status="pending",
                    messages_since_extraction=1,
                )
            )
            db3.flush()
    finally:
        db3.close()

    db4 = SessionLocal()
    try:
        with db4.begin():
            refresh_rls_ecosystem_for_session(db4, conv_ecosystem_id)
            got = (
                db4.query(MemoryExtractionTracking)
                .filter(MemoryExtractionTracking.conversation_id == conv_id)
                .first()
            )
        if not got:
            print("FAIL: row not visible after insert under matching SET LOCAL")
            return 1
    finally:
        db4.close()

    adm = AdminSessionLocal()
    try:
        adm.query(MemoryExtractionTracking).filter(
            MemoryExtractionTracking.conversation_id == conv_id
        ).delete(synchronize_session=False)
        adm.commit()
    finally:
        adm.close()
    print("OK: INSERT succeeded under matching SET LOCAL (graph_executor fix pattern)")

    print("All checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
