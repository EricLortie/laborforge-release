"""Verify the four tier-A provider-kind YAML manifests carry an
``integration_self`` block (PR #3 of the Phase 1 sequence in
``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md``).

PR #3 ships data only — no code changes. The descriptor dataclasses
and YAML parser live in PR #2 (#627). These tests are deliberately
parser-independent: they read the raw YAML and assert the shape of
the new block directly, so they pass against current main (where the
parser hasn't merged yet) AND against any branch that has PR #2's
parser landed.

The load-bearing safety contract: every block here ships with
``agent_install_safe: false``. Opt-in to actual agent-driven
installation happens per kind once its install ceremony is verified
end-to-end (Phase 1 PRs #12-#15).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

import pytest
import yaml


# Resolution mirrors ``modules/api/_provider_kinds/registry.py`` so the
# tests work in the container's ``/app`` path AND in a local checkout.
_KIND_YAML_SEARCH_DIRS = [
    Path("/app/imports/packages/platform/system/provider_kinds"),
    Path("imports/packages/platform/system/provider_kinds"),
]

_TIER_A_KINDS = ["communication", "email", "calendar", "project"]


def _load_yaml(slug: str) -> Dict[str, Any]:
    for d in _KIND_YAML_SEARCH_DIRS:
        candidate = d / f"{slug}.yaml"
        if candidate.is_file():
            return yaml.safe_load(candidate.read_text(encoding="utf-8"))
    pytest.skip(
        f"Kind YAML for {slug!r} not present in this environment "
        f"(searched {[str(p) for p in _KIND_YAML_SEARCH_DIRS]})"
    )


# Known credential slot → kind mapping for cross-checking the
# descriptor against the existing ``sensitive_fields.allowlist`` on
# each kind's YAML — every credential slot we list MUST also be in
# the allowlist so the existing mask doesn't accidentally leak it.
_KNOWN_KIND_BY_SLOT = {
    "bot_token": "bot_token",
    "public_key": "public_key",
    "signing_secret": "signing_secret",
    "access_token": "oauth_token",
    "refresh_token": "oauth_refresh_token",
    "api_key": "api_key",
    "smtp_password": "basic_auth_password",
    "caldav_password": "basic_auth_password",
    "client_secret": "client_secret",
}


@pytest.mark.parametrize("slug", _TIER_A_KINDS)
def test_kind_has_integration_self_block(slug):
    raw = _load_yaml(slug)
    assert "integration_self" in raw, (
        f"{slug}.yaml is missing the integration_self block "
        f"(see docs/plans/AGENT_SELF_INTEGRATION_PLAN.md Phase 1 PR #3)"
    )
    assert isinstance(raw["integration_self"], dict)


@pytest.mark.parametrize("slug", _TIER_A_KINDS)
def test_kind_agent_install_safe_defaults_false(slug):
    """The safety contract — no kind opts in to agent-driven installs
    until its ceremony is verified end-to-end."""
    raw = _load_yaml(slug)
    block = raw["integration_self"]
    assert block.get("agent_install_safe") is False, (
        f"{slug}.yaml has agent_install_safe={block.get('agent_install_safe')!r}; "
        f"must be False until per-kind verification ships"
    )


@pytest.mark.parametrize("slug", _TIER_A_KINDS)
def test_kind_declares_install_ceremony(slug):
    raw = _load_yaml(slug)
    block = raw["integration_self"]
    ceremony = block.get("install_ceremony") or []
    assert isinstance(ceremony, list)
    assert ceremony, f"{slug}.yaml has empty install_ceremony"
    # Every ceremony starts in proposed and ends in active.
    assert ceremony[0] == "proposed"
    assert ceremony[-1] == "active"
    # And contains the core mandatory transitions.
    for required_state in (
        "awaiting_creds",
        "credentials_stored",
        "provider_created",
        "verified",
    ):
        assert required_state in ceremony, (
            f"{slug}.yaml install_ceremony missing required state "
            f"{required_state!r}; got {ceremony!r}"
        )


@pytest.mark.parametrize("slug", _TIER_A_KINDS)
def test_kind_credential_shapes_are_well_formed(slug):
    """Every credential_shapes entry must declare both ``kind`` and
    ``slot``; the kind must be a known shape so the parser in PR #2 can
    map it to ``CredentialShapeKind``."""
    raw = _load_yaml(slug)
    block = raw["integration_self"]
    shapes = block.get("credential_shapes") or []
    assert isinstance(shapes, list)
    for i, shape in enumerate(shapes):
        assert isinstance(shape, dict), (
            f"{slug}.yaml credential_shapes[{i}] must be a mapping"
        )
        assert "kind" in shape, (
            f"{slug}.yaml credential_shapes[{i}] missing kind"
        )
        assert "slot" in shape, (
            f"{slug}.yaml credential_shapes[{i}] missing slot"
        )


# Credential kinds that hold genuinely-secret material and so MUST be
# masked in any GET response. ``public_key`` (Discord's Ed25519
# application public key) is identification material, not a secret —
# explicitly excluded.
_SECRET_CREDENTIAL_KINDS = {
    "api_key",
    "oauth_token",
    "oauth_refresh_token",
    "bot_token",
    "signing_secret",
    "basic_auth_password",
    "client_secret",
    "session_cookie",
    "opaque",
}


@pytest.mark.parametrize("slug", _TIER_A_KINDS)
def test_secret_credential_slots_appear_in_sensitive_fields_allowlist(slug):
    """Every SECRET credential slot the install ceremony writes to
    MUST also be covered by the kind's ``sensitive_fields`` masking
    — otherwise the existing GET-response masking would leak the
    stored credential through the admin API.

    Non-secret shapes (e.g. Discord's ``public_key`` — Ed25519
    application public key, not a secret) are exempt.
    """
    raw = _load_yaml(slug)
    block = raw["integration_self"]
    shapes = block.get("credential_shapes") or []
    sensitive_allowlist = set(
        (raw.get("sensitive_fields") or {}).get("allowlist") or []
    )
    masked_via_suffix = tuple(
        (raw.get("sensitive_fields") or {}).get("suffix_match") or ()
    )
    masked_via_substring = tuple(
        (raw.get("sensitive_fields") or {}).get("substring_match") or ()
    )

    def is_masked(slot: str) -> bool:
        if slot in sensitive_allowlist:
            return True
        lowered = slot.lower()
        if any(lowered.endswith(s) for s in masked_via_suffix):
            return True
        if any(s in lowered for s in masked_via_substring):
            return True
        return False

    leaked: list[str] = []
    for shape in shapes:
        if shape.get("kind") not in _SECRET_CREDENTIAL_KINDS:
            continue
        slot = shape.get("slot")
        if slot and not is_masked(slot):
            leaked.append(slot)
    assert not leaked, (
        f"{slug}.yaml credential_shapes slots {leaked} are not covered by "
        f"sensitive_fields masking (allowlist / suffix_match / substring_match) — "
        f"GET responses would leak stored credentials"
    )


@pytest.mark.parametrize("slug", _TIER_A_KINDS)
def test_co_writes_well_formed(slug):
    """If a kind declares ``co_writes``, each entry must have a name
    and a model_cls_path. Optional dedup_by/link_field validated for
    type only."""
    raw = _load_yaml(slug)
    block = raw["integration_self"]
    co_writes = block.get("co_writes") or []
    assert isinstance(co_writes, list)
    for i, cw in enumerate(co_writes):
        assert isinstance(cw, dict)
        assert cw.get("name"), (
            f"{slug}.yaml co_writes[{i}].name is required"
        )
        assert cw.get("model_cls_path"), (
            f"{slug}.yaml co_writes[{i}].model_cls_path is required"
        )
        if "dedup_by" in cw:
            assert isinstance(cw["dedup_by"], list)
        if "link_field_on_primary" in cw:
            assert isinstance(cw["link_field_on_primary"], (str, type(None)))


def test_calendar_co_writes_connected_account():
    """Calendar is the canonical multi-row install case: every OAuth
    calendar install writes ConnectedAccount alongside CalendarProvider
    so a parallel Gmail/Outlook install can reuse the same account
    row."""
    raw = _load_yaml("calendar")
    co_writes = raw["integration_self"].get("co_writes") or []
    names = [cw.get("name") for cw in co_writes]
    assert "connected_account" in names


def test_email_co_writes_connected_account():
    """Email's OAuth lineage (Gmail / Outlook) shares the
    ConnectedAccount row family with Calendar so a tenant installing
    Gmail then Google Calendar lands both bound to the same Google
    account."""
    raw = _load_yaml("email")
    co_writes = raw["integration_self"].get("co_writes") or []
    names = [cw.get("name") for cw in co_writes]
    assert "connected_account" in names


def test_communication_includes_inbound_routing_in_ceremony():
    """Discord / Slack installs need a post-provider step where
    slash commands sync to the developer portal or event subscriptions
    are registered. Captured as the ``inbound_routing_configured``
    state in the ceremony."""
    raw = _load_yaml("communication")
    ceremony = raw["integration_self"]["install_ceremony"]
    assert "inbound_routing_configured" in ceremony


def test_project_co_writes_empty():
    """Linear / Jira / GitHub Issues use platform-level OAuth apps;
    they do NOT create a per-user ConnectedAccount row. Confirm the
    descriptor reflects that — a stray ConnectedAccount co-write here
    would silently link Project installs to user-identity records that
    don't belong to them."""
    raw = _load_yaml("project")
    co_writes = raw["integration_self"].get("co_writes") or []
    assert co_writes == [], (
        f"project.yaml co_writes must be empty for tier-A install; got {co_writes!r}"
    )
