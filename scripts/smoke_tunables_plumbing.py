"""Smoke test: verify the new cascading_config groups are wired end-to-end.

Overrides three of the new settings on the admin ecosystem, confirms the
resolution picks up the overrides, verifies sibling keys remain at their
documented defaults (deep-merge behavior), and reverts. Runs idempotently;
on success the admin ecosystem ends in the same state it started.

Run via:
    docker cp scripts/smoke_tunables_plumbing.py laborforge-dev-api-1:/tmp/
    docker exec laborforge-dev-api-1 python /tmp/smoke_tunables_plumbing.py
"""

from modules.cascading_config import CascadingConfigManager
from modules.database import SessionLocal
from modules.models import Ecosystem
from sqlalchemy.orm.attributes import flag_modified


def main() -> int:
    db = SessionLocal()
    try:
        admin = db.query(Ecosystem).filter(Ecosystem.id == 1).first()
        if admin is None:
            print("FAIL: no admin ecosystem (id=1)")
            return 1

        mgr = CascadingConfigManager(db)
        print("Before override:")
        print("  circuit_breakers.llm_provider:", mgr.get_circuit_breaker_config(1)["llm_provider"])
        print("  curator_runtime.debounce_seconds:", mgr.get_curator_runtime_config(1)["debounce_seconds"])
        print(
            "  prompt_runtime.fallback_context_window_tokens:",
            mgr.get_prompt_runtime_config(1)["fallback_context_window_tokens"],
        )

        original = dict(admin.settings or {})
        settings = dict(original)
        settings["circuit_breakers"] = {"llm_provider": {"consecutive_error_threshold": 7}}
        settings["curator_runtime"] = {"debounce_seconds": 25}
        settings["prompt_runtime"] = {"fallback_context_window_tokens": 200000}
        admin.settings = settings
        flag_modified(admin, "settings")
        db.commit()

        mgr2 = CascadingConfigManager(db)
        db.refresh(admin)
        print("\nAfter override:")
        cb = mgr2.get_circuit_breaker_config(1)
        print("  circuit_breakers.llm_provider.consecutive_error_threshold:", cb["llm_provider"]["consecutive_error_threshold"])
        print("  curator_runtime.debounce_seconds:", mgr2.get_curator_runtime_config(1)["debounce_seconds"])
        print("  prompt_runtime.fallback_context_window_tokens:", mgr2.get_prompt_runtime_config(1)["fallback_context_window_tokens"])

        print("\nDeep-merge sanity (sibling keys must remain at defaults):")
        print("  circuit_breakers.llm_provider.cooldown_base_seconds:", cb["llm_provider"]["cooldown_base_seconds"])
        print("  circuit_breakers.mcp_tool intact:", cb["mcp_tool"])

        admin.settings = original
        flag_modified(admin, "settings")
        db.commit()

        mgr3 = CascadingConfigManager(db)
        print("\nAfter revert:")
        cb_after = mgr3.get_circuit_breaker_config(1)
        print("  circuit_breakers.llm_provider:", cb_after["llm_provider"])
        print("  curator_runtime.debounce_seconds:", mgr3.get_curator_runtime_config(1)["debounce_seconds"])

        ok = (
            cb["llm_provider"]["consecutive_error_threshold"] == 7
            and cb["llm_provider"]["cooldown_base_seconds"] == 30
            and cb["mcp_tool"]["failure_threshold"] == 5
            and mgr3.get_circuit_breaker_config(1)["llm_provider"]["consecutive_error_threshold"] == 3
        )
        print("\n" + ("PASS" if ok else "FAIL"))
        return 0 if ok else 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
