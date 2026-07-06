"""Unit tests for per-ecosystem CTA button extraction + visibility resolution."""

from modules.services.ecosystem_cta import (
    extract_cta_buttons,
    resolve_cta_buttons_for_viewer,
)


def _settings(buttons):
    return {"cta_buttons": buttons}


class TestExtract:
    def test_non_dict_or_missing_yields_empty(self):
        assert extract_cta_buttons(None) == []
        assert extract_cta_buttons("nope") == []
        assert extract_cta_buttons({}) == []
        assert extract_cta_buttons({"cta_buttons": "not-a-list"}) == []

    def test_valid_chat_button_normalized(self):
        out = extract_cta_buttons(_settings([
            {"label": "Chat", "action": {"type": "chat"}},
        ]))
        assert len(out) == 1
        b = out[0]
        assert b["label"] == "Chat"
        assert b["action"] == {"type": "chat"}
        assert b["variant"] == "secondary"   # default
        assert b["visibility"] == "public"    # missing → public
        assert b["placement"] == "header"     # default
        assert b["id"] == "cta-0"             # default

    def test_chat_with_agent_and_mode(self):
        out = extract_cta_buttons(_settings([
            {"label": "Voice", "action": {"type": "chat", "agent_slug": "the-host", "mode": "voice"}},
        ]))
        assert out[0]["action"] == {"type": "chat", "agent_slug": "the-host", "mode": "voice"}

    def test_url_must_be_http_s(self):
        out = extract_cta_buttons(_settings([
            {"label": "Site", "action": {"type": "url", "url": "https://example.org"}},
            {"label": "XSS", "action": {"type": "url", "url": "javascript:alert(1)"}},
            {"label": "Data", "action": {"type": "url", "url": "data:text/html,x"}},
            {"label": "Empty", "action": {"type": "url", "url": ""}},
        ]))
        labels = [b["label"] for b in out]
        assert labels == ["Site"]
        assert out[0]["action"]["url"] == "https://example.org"
        assert out[0]["action"]["target"] == "_blank"

    def test_route_requires_leading_slash(self):
        out = extract_cta_buttons(_settings([
            {"label": "Gallery", "action": {"type": "route", "path": "/discover/content"}},
            {"label": "Bad", "action": {"type": "route", "path": "discover/content"}},
        ]))
        assert [b["label"] for b in out] == ["Gallery"]

    def test_malformed_entries_dropped(self):
        out = extract_cta_buttons(_settings([
            "string",                                   # not a dict
            {"action": {"type": "chat"}},               # no label
            {"label": "No action"},                     # no action
            {"label": "Bad type", "action": {"type": "nope"}},
            {"label": "OK", "action": {"type": "tab", "tab": "stream"}},
        ]))
        assert [b["label"] for b in out] == ["OK"]


class TestResolveForViewer:
    BUTTONS = [
        {"id": "pub", "label": "Public", "action": {"type": "chat"}, "visibility": "public", "order": 2},
        {"id": "auth", "label": "Members area", "action": {"type": "route", "path": "/x"}, "visibility": "authenticated", "order": 1},
        {"id": "int", "label": "Ops", "action": {"type": "url", "url": "https://ops"}, "visibility": "internal", "order": 0},
        {"id": "typo", "label": "Typo", "action": {"type": "chat"}, "visibility": "publik", "order": 3},
    ]

    def test_anonymous_sees_only_public(self):
        out = resolve_cta_buttons_for_viewer(_settings(self.BUTTONS), is_authenticated=False, is_member=False)
        assert [b["id"] for b in out] == ["pub"]  # 'typo' fails closed to internal

    def test_authenticated_sees_public_and_authenticated(self):
        out = resolve_cta_buttons_for_viewer(_settings(self.BUTTONS), is_authenticated=True, is_member=False)
        # sorted by order: auth(1) then pub(2)
        assert [b["id"] for b in out] == ["auth", "pub"]

    def test_member_sees_all_including_failed_closed(self):
        out = resolve_cta_buttons_for_viewer(_settings(self.BUTTONS), is_authenticated=True, is_member=True)
        # order: int(0), auth(1), pub(2), typo(3, internal)
        assert [b["id"] for b in out] == ["int", "auth", "pub", "typo"]

    def test_placement_filter(self):
        buttons = [
            {"id": "h", "label": "H", "action": {"type": "chat"}, "placement": "header"},
            {"id": "s", "label": "S", "action": {"type": "chat"}, "placement": "stream"},
        ]
        out = resolve_cta_buttons_for_viewer(_settings(buttons), is_authenticated=False, is_member=False, placement="header")
        assert [b["id"] for b in out] == ["h"]

    def test_output_shape(self):
        out = resolve_cta_buttons_for_viewer(
            _settings([{"label": "X", "action": {"type": "chat"}, "icon": "message", "variant": "primary"}]),
            is_authenticated=False, is_member=False,
        )
        assert set(out[0].keys()) == {"id", "label", "action", "icon", "variant", "placement"}
