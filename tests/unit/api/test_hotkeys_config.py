"""
Unit tests for hotkey bindings config: normalization, by-action merge, and the
four-layer cascade resolver (layers 1-3 resolve server-side).

These are pure/unit tests — the cascade resolver is exercised with a lightweight
fake session so no live DB is required.
"""

import pytest

from modules.api.hotkeys import (
    normalize_keys,
    _merge_bindings,
    _parse_user_overrides,
    get_hotkeys_config,
    HotkeyBinding,
    HotkeyBindingsConfig,
    DEFAULT_HOTKEY_BINDINGS_CONFIG,
)
from modules.constants import ADMIN_ECOSYSTEM_ID


# ---------------------------------------------------------------------------
# normalize_keys
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("raw,expected", [
    ("Shift+Mod+K", "mod+shift+k"),
    ("Ctrl + S", "ctrl+s"),
    ("mod+k", "mod+k"),
    ("META+ALT+SHIFT+P", "alt+shift+meta+p"),
    ("", ""),
])
def test_normalize_keys(raw, expected):
    assert normalize_keys(raw) == expected


def test_binding_validator_normalizes_keys():
    b = HotkeyBinding(action="x", keys="SHIFT+mod+p")
    assert b.keys == "mod+shift+p"


# ---------------------------------------------------------------------------
# device-agnostic trigger model (gamepad / press-hold)
# ---------------------------------------------------------------------------

def test_binding_accepts_gamepad_only():
    b = HotkeyBinding(action="push-to-talk", gamepad="Button:LB", trigger="hold")
    assert b.keys is None
    assert b.gamepad == "button:lb"
    assert b.trigger == "hold"


def test_binding_requires_a_trigger():
    import pytest as _pytest
    with _pytest.raises(Exception):
        HotkeyBinding(action="nope")  # neither keys nor gamepad


def test_binding_trigger_defaults_and_sanitizes():
    assert HotkeyBinding(action="x", keys="mod+k").trigger == "press"
    # an unknown trigger value falls back to 'press'
    assert HotkeyBinding(action="x", keys="mod+k", trigger="weird").trigger == "press"


def test_binding_multi_device():
    b = HotkeyBinding(action="push-to-talk", keys="mod+shift+t", gamepad="button:lb", trigger="hold")
    assert b.keys == "mod+shift+t"
    assert b.gamepad == "button:lb"


# ---------------------------------------------------------------------------
# _merge_bindings (by action id)
# ---------------------------------------------------------------------------

def test_merge_bindings_overrides_by_action_and_inherits_rest():
    base = [
        HotkeyBinding(action="a", keys="mod+a"),
        HotkeyBinding(action="b", keys="mod+b"),
    ]
    override = [HotkeyBinding(action="b", keys="mod+x")]
    merged = {x.action: x.keys for x in _merge_bindings(base, override)}
    assert merged == {"a": "mod+a", "b": "mod+x"}


# ---------------------------------------------------------------------------
# get_hotkeys_config cascade — fake session
# ---------------------------------------------------------------------------

class _FakeEco:
    def __init__(self, eco_id, settings):
        self.id = eco_id
        self.settings = settings


class _FakeSession:
    """Minimal stand-in for db.query(Ecosystem).filter(Ecosystem.id == X).first()."""
    def __init__(self, ecosystems):
        self._ecos = {e.id: e for e in ecosystems}
        self._pending_id = None

    def query(self, _model):
        return self

    def filter(self, criterion):
        # criterion is `Ecosystem.id == X`; pull the literal off the comparator.
        self._pending_id = criterion.right.value
        return self

    def first(self):
        return self._ecos.get(self._pending_id)


def test_cascade_returns_tenant_when_present():
    tenant = _FakeEco(5, {"hotkeys": {"enabled": True, "bindings": [
        {"action": "open-search", "keys": "mod+j"},
    ]}})
    admin = _FakeEco(ADMIN_ECOSYSTEM_ID, {"hotkeys": {"bindings": [
        {"action": "open-search", "keys": "mod+k"},
    ]}})
    cfg, source, inherited = get_hotkeys_config(5, _FakeSession([tenant, admin]))
    assert source == "ecosystem"
    assert inherited is False
    keys = {b.action: b.keys for b in cfg.bindings}
    assert keys["open-search"] == "mod+j"


def test_cascade_falls_back_to_admin():
    admin = _FakeEco(ADMIN_ECOSYSTEM_ID, {"hotkeys": {"bindings": [
        {"action": "toggle-sidebar", "keys": "mod+b"},
    ]}})
    tenant = _FakeEco(5, {})  # no hotkeys override
    cfg, source, inherited = get_hotkeys_config(5, _FakeSession([tenant, admin]))
    assert source == "admin"
    assert inherited is True
    actions = {b.action for b in cfg.bindings}
    # inherits the admin binding AND the platform-default floor (open-search)
    assert "toggle-sidebar" in actions
    assert "open-search" in actions


def test_cascade_falls_back_to_defaults():
    tenant = _FakeEco(5, {})
    admin = _FakeEco(ADMIN_ECOSYSTEM_ID, {})
    cfg, source, inherited = get_hotkeys_config(5, _FakeSession([tenant, admin]))
    assert source == "defaults"
    assert inherited is True
    assert cfg == DEFAULT_HOTKEY_BINDINGS_CONFIG


def test_invalid_config_falls_through_cascade():
    # tenant has a malformed hotkeys blob -> should fall through to admin
    tenant = _FakeEco(5, {"hotkeys": {"bindings": [{"keys": "mod+k"}]}})  # missing 'action'
    admin = _FakeEco(ADMIN_ECOSYSTEM_ID, {"hotkeys": {"bindings": [
        {"action": "open-search", "keys": "mod+k"},
    ]}})
    cfg, source, inherited = get_hotkeys_config(5, _FakeSession([tenant, admin]))
    assert source == "admin"


# ---------------------------------------------------------------------------
# _parse_user_overrides (layer 4)
# ---------------------------------------------------------------------------

def test_parse_user_overrides_from_envelope():
    raw = {"bindings": [{"action": "open-search", "keys": "MOD+J"}]}
    out = _parse_user_overrides(raw)
    assert [(b.action, b.keys) for b in out] == [("open-search", "mod+j")]


def test_parse_user_overrides_from_bare_list_and_skips_invalid():
    raw = [{"action": "a", "keys": "mod+a"}, {"keys": "mod+b"}]  # second missing action
    out = _parse_user_overrides(raw)
    assert [b.action for b in out] == ["a"]


def test_parse_user_overrides_empty():
    assert _parse_user_overrides(None) == []
    assert _parse_user_overrides({}) == []
