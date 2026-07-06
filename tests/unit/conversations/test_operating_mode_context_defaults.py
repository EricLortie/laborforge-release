"""Phase 1 unit tests: context-aware default operating modes (public/private).

Pure-logic coverage for the resolver's new third layer — public/private detection,
the precedence chain (explicit > agent default > context default > none), and the
context-default pin feeding ``is_mode_pinned``. The cascade lookup + DB resolution
(``get_operating_modes_config`` / ``_lookup_mode``) are exercised by the end-to-end
stack test; here we monkeypatch them so this runs host-side with no DB / pgvector.

Run host-side: ``python tests/unit/conversations/test_operating_mode_context_defaults.py``
(loads the resolver module directly, bypassing the conversations package __init__).
"""
import importlib.util
import os

# Load operating_mode_resolver directly (no package __init__, no pgvector).
_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = _HERE
for _ in range(6):
    if os.path.exists(os.path.join(_REPO, "modules", "conversations", "operating_mode_resolver.py")):
        break
    _REPO = os.path.dirname(_REPO)
_PATH = os.path.join(_REPO, "modules", "conversations", "operating_mode_resolver.py")
_spec = importlib.util.spec_from_file_location("_omr_under_test", _PATH)
R = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(R)


class FakeAgent:
    def __init__(self, settings=None, ecosystem_id=1, id=7):
        self.settings = settings or {}
        self.ecosystem_id = ecosystem_id
        self.id = id


class FakeConv:
    def __init__(self, access_level="private", metadata=None):
        self.access_level = access_level
        self.conversation_metadata = metadata or {}


class FakeMode:
    def __init__(self, slug):
        self.slug = slug


def run():
    passed = failed = 0

    def check(name, cond):
        nonlocal passed, failed
        if cond:
            passed += 1
            print(f"  [OK]   {name}")
        else:
            failed += 1
            print(f"  [FAIL] {name}")

    # --- _is_public_context (pure) ---
    check("none conversation -> not public", R._is_public_context(None) is False)
    check("access_level public -> public", R._is_public_context(FakeConv("public")) is True)
    check("access_level PUBLIC case-insensitive", R._is_public_context(FakeConv("PUBLIC")) is True)
    check("access_level private -> not public", R._is_public_context(FakeConv("private")) is False)
    check("access_level authenticated -> private (decision 3)", R._is_public_context(FakeConv("authenticated")) is False)
    check("access_level ecosystem -> private", R._is_public_context(FakeConv("ecosystem")) is False)
    check("guest_session_id -> public", R._is_public_context(FakeConv("private", {"guest_session_id": "g1"})) is True)

    # --- precedence + backward-compat (monkeypatch the DB-touching helpers) ---
    orig_lookup, orig_ctx = R._lookup_mode, R.resolve_context_default_mode
    R._lookup_mode = lambda db, agent, slug: (FakeMode(slug) if slug in ("plan", "respond", "investigate") else None)
    try:
        # explicit slug wins
        m = R.resolve_operating_mode("db", FakeAgent(), {"operating_mode": "plan"})
        check("explicit slug wins", getattr(m, "slug", None) == "plan")
        # agent default (B-2)
        m = R.resolve_operating_mode("db", FakeAgent({"mode_policy": {"default": "respond"}}), {})
        check("agent mode_policy default (B-2)", getattr(m, "slug", None) == "respond")
        # backward-compat: no slug + no conversation -> None (original behavior unchanged)
        m = R.resolve_operating_mode("db", FakeAgent(), {})
        check("no mode + no conversation -> None (backward compat)", m is None)

        # context default fires only when conversation is supplied and nothing higher matched
        R.resolve_context_default_mode = lambda db, agent, conv: (FakeMode("investigate"), True)
        m = R.resolve_operating_mode("db", FakeAgent(), {}, FakeConv("public"))
        check("context default applies (public)", getattr(m, "slug", None) == "investigate")
        # explicit still beats context default
        m = R.resolve_operating_mode("db", FakeAgent(), {"operating_mode": "plan"}, FakeConv("public"))
        check("explicit beats context default", getattr(m, "slug", None) == "plan")
        # an explicit-but-unresolvable slug falls THROUGH to the context default (public fail-tight)
        m = R.resolve_operating_mode("db", FakeAgent(), {"operating_mode": "nonexistent"}, FakeConv("public"))
        check("unresolvable explicit -> context default", getattr(m, "slug", None) == "investigate")

        # --- is_mode_pinned: context-default pin (source 3) ---
        check(
            "is_mode_pinned via pinned context default",
            R.is_mode_pinned(FakeAgent(), {}, "investigate", conversation=FakeConv("public"), db="db") is True,
        )
        check(
            "context-default pin only for the active slug",
            R.is_mode_pinned(FakeAgent(), {}, "plan", conversation=FakeConv("public"), db="db") is False,
        )
    finally:
        R._lookup_mode, R.resolve_context_default_mode = orig_lookup, orig_ctx

    # --- is_mode_pinned: pure sources 1-2 (backward compat, no conversation) ---
    check("pin via metadata flag", R.is_mode_pinned(FakeAgent(), {"operating_mode_pinned": True}, "plan") is True)
    check("pin via mode_policy list", R.is_mode_pinned(FakeAgent({"mode_policy": {"pinned": ["plan"]}}), {}, "plan") is True)
    check("fail-safe: not pinned by default", R.is_mode_pinned(FakeAgent(), {}, "plan") is False)
    check("no slug -> not pinned", R.is_mode_pinned(FakeAgent(), {}, None) is False)

    # --- resolve_context_default_mode: inert baseline + asymmetric fail-safe ---
    # Inject a fake CascadingConfigManager so this runs host-side (no DB / pgvector).
    import sys
    import types as _types

    saved_cc = sys.modules.get("modules.cascading_config")
    fake_cc = _types.ModuleType("modules.cascading_config")

    class _FakeCCM:
        cfg = {}

        def __init__(self, db):
            pass

        def get_operating_modes_config(self, eco_id):
            return _FakeCCM.cfg

    fake_cc.CascadingConfigManager = _FakeCCM
    sys.modules["modules.cascading_config"] = fake_cc
    orig_lookup2 = R._lookup_mode
    R._lookup_mode = lambda db, agent, slug: (FakeMode(slug) if slug in ("investigate", "respond", "plan") else None)
    try:
        def ctx(cfg, conv, agent=None):
            _FakeCCM.cfg = cfg
            return R.resolve_context_default_mode("db", agent or FakeAgent(), conv)

        m, p = ctx({"default_public": {"mode": "investigate", "pinned": True}}, FakeConv("public"))
        check("ctx public investigate -> (investigate, pinned)", getattr(m, "slug", None) == "investigate" and p is True)
        m, p = ctx({"default_private": {"mode": None}}, FakeConv("private"))
        check("ctx private none -> (None, False)", m is None and p is False)
        m, p = ctx({"default_public": {"mode": None, "pinned": True}}, FakeConv("public"))
        check("ctx public INERT (mode None) -> unconstrained, no floor", m is None and p is False)
        forbidden = FakeAgent({"mode_policy": {"allowlist": ["investigate"]}})
        m, p = ctx({"default_public": {"mode": "respond"}}, FakeConv("public"), forbidden)
        check("ctx forbidden public mode -> fail-tight floor (investigate, pinned)", getattr(m, "slug", None) == "investigate" and p is True)
        m, p = ctx({"default_public": {"mode": "respond"}}, FakeConv("public"))
        check("ctx public respond resolves -> (respond, pinned)", getattr(m, "slug", None) == "respond" and p is True)
        m, p = ctx({"default_public": "investigate"}, FakeConv("public"))
        check("ctx bare-string public -> pinned by default", getattr(m, "slug", None) == "investigate" and p is True)
        m, p = ctx({}, FakeConv("private"))
        check("ctx empty cfg private -> (None, False)", m is None and p is False)
        m, p = ctx({"default_public": {"mode": "respond", "pinned": False}}, FakeConv("public"))
        check("ctx public can override pinned=False", getattr(m, "slug", None) == "respond" and p is False)
    finally:
        R._lookup_mode = orig_lookup2
        if saved_cc is not None:
            sys.modules["modules.cascading_config"] = saved_cc
        else:
            sys.modules.pop("modules.cascading_config", None)

    print(f"\n{passed} passed, {failed} failed")
    return failed == 0


def test_context_defaults():
    assert run()


if __name__ == "__main__":
    import sys

    sys.exit(0 if run() else 1)
