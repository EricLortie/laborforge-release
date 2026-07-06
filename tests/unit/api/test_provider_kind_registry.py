"""
Unit tests for the kind YAML loader at
``modules.api._provider_kinds.registry``.

Covers dotted-path resolution, optional-field handling, sensitive-field
policy parsing, extra-endpoint parsing, and the search-dir prepend
hook used by tests and the worktree path graft.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest
from pydantic import BaseModel

from modules.api._provider_kinds import AdminPolicy
from modules.api._provider_kinds.registry import (
    load_kind,
    prepend_search_dir,
    reset_cache,
    _resolve_dotted,
)


# ─── Toy classes for dotted-path resolution targets ──────────────────


class _ToyRead(BaseModel):
    id: int = 0


class _ToyCreate(BaseModel):
    provider_name: str = ""


class _ToyUpdate(BaseModel):
    provider_name: str | None = None


class _ToyModel:
    """Stand-in ORM class — registry only resolves it; doesn't query."""


def _toy_handler(*args, **kwargs):
    return None


# ─── Helpers ──────────────────────────────────────────────────────────


@pytest.fixture
def yaml_dir(tmp_path: Path) -> Path:
    """A throwaway directory the registry can search."""
    prepend_search_dir(tmp_path)
    yield tmp_path
    # The fixture doesn't unregister tmp_path because the LRU cache
    # would still hold stale entries; rely on reset_cache between tests.
    reset_cache()


def _write_kind_yaml(d: Path, slug: str, body: str) -> None:
    (d / f"{slug}.yaml").write_text(textwrap.dedent(body).lstrip(), encoding="utf-8")


# ─── Tests: _resolve_dotted ──────────────────────────────────────────


def test_resolve_dotted_returns_class():
    cls = _resolve_dotted(__name__ + "._ToyRead")
    assert cls is _ToyRead


def test_resolve_dotted_returns_function():
    fn = _resolve_dotted(__name__ + "._toy_handler")
    assert fn is _toy_handler


def test_resolve_dotted_rejects_missing_dots():
    with pytest.raises(ImportError, match="Not a valid dotted path"):
        _resolve_dotted("just_a_name")


def test_resolve_dotted_raises_on_missing_attr():
    with pytest.raises(ImportError, match="has no attribute"):
        _resolve_dotted(__name__ + ".DoesNotExist")


# ─── Tests: load_kind happy path ─────────────────────────────────────


def test_load_kind_minimal_valid_yaml(yaml_dir):
    _write_kind_yaml(
        yaml_dir,
        "minimal",
        f"""
        kind: minimal
        display_name: Minimal Test Kind
        description: Just enough fields to construct a config
        route_prefix: /minimal-providers
        tag: minimal
        model_cls: {__name__}._ToyModel
        read_schema_cls: {__name__}._ToyRead
        create_schema_cls: {__name__}._ToyCreate
        update_schema_cls: {__name__}._ToyUpdate
        """,
    )
    cfg = load_kind("minimal")
    assert cfg.kind == "minimal"
    assert cfg.display_name == "Minimal Test Kind"
    assert cfg.route_prefix == "/minimal-providers"
    assert cfg.model_cls is _ToyModel
    assert cfg.read_schema_cls is _ToyRead
    # Defaults from the dataclass:
    assert cfg.admin_policy == AdminPolicy.LAX_MEMBERSHIP
    assert cfg.supports_oauth is False
    assert cfg.extra_endpoints == ()


def test_load_kind_resolves_admin_policy_from_string(yaml_dir):
    _write_kind_yaml(
        yaml_dir,
        "strict-test",
        f"""
        kind: strict-test
        display_name: Strict Test
        description: ""
        route_prefix: /strict-test-providers
        tag: strict_test
        model_cls: {__name__}._ToyModel
        read_schema_cls: {__name__}._ToyRead
        create_schema_cls: {__name__}._ToyCreate
        update_schema_cls: {__name__}._ToyUpdate
        admin_policy: strict_admin_role
        """,
    )
    cfg = load_kind("strict-test")
    assert cfg.admin_policy == AdminPolicy.STRICT_ADMIN_ROLE


def test_load_kind_parses_sensitive_field_policy(yaml_dir):
    _write_kind_yaml(
        yaml_dir,
        "masky",
        f"""
        kind: masky
        display_name: Masky
        description: ""
        route_prefix: /masky-providers
        tag: masky
        model_cls: {__name__}._ToyModel
        read_schema_cls: {__name__}._ToyRead
        create_schema_cls: {__name__}._ToyCreate
        update_schema_cls: {__name__}._ToyUpdate
        sensitive_fields:
          allowlist: [api_key, client_secret]
          suffix_match: [_password, _token]
          substring_match: [credential]
        """,
    )
    cfg = load_kind("masky")
    assert cfg.sensitive_fields.allowlist == frozenset({"api_key", "client_secret"})
    assert cfg.sensitive_fields.suffix_match == ("_password", "_token")
    assert cfg.sensitive_fields.substring_match == ("credential",)


def test_load_kind_resolves_lifecycle_hooks(yaml_dir):
    _write_kind_yaml(
        yaml_dir,
        "hooky",
        f"""
        kind: hooky
        display_name: Hooky
        description: ""
        route_prefix: /hooky-providers
        tag: hooky
        model_cls: {__name__}._ToyModel
        read_schema_cls: {__name__}._ToyRead
        create_schema_cls: {__name__}._ToyCreate
        update_schema_cls: {__name__}._ToyUpdate
        on_list: {__name__}._toy_handler
        pre_create: {__name__}._toy_handler
        on_create: {__name__}._toy_handler
        on_oauth_disconnect: {__name__}._toy_handler
        """,
    )
    cfg = load_kind("hooky")
    assert cfg.on_list is _toy_handler
    assert cfg.pre_create is _toy_handler
    assert cfg.on_create is _toy_handler
    assert cfg.on_oauth_disconnect is _toy_handler
    # Unset hooks default to None:
    assert cfg.on_delete is None
    assert cfg.pre_update is None


def test_load_kind_parses_extra_endpoints(yaml_dir):
    _write_kind_yaml(
        yaml_dir,
        "extry",
        f"""
        kind: extry
        display_name: Extry
        description: ""
        route_prefix: /extry-providers
        tag: extry
        model_cls: {__name__}._ToyModel
        read_schema_cls: {__name__}._ToyRead
        create_schema_cls: {__name__}._ToyCreate
        update_schema_cls: {__name__}._ToyUpdate
        extra_endpoints:
          - method: GET
            path: /{{provider_id}}/things
            handler: {__name__}._toy_handler
            summary: List the things
          - method: POST
            path: /{{provider_id}}/things
            handler: {__name__}._toy_handler
            status_code: 201
        """,
    )
    cfg = load_kind("extry")
    assert len(cfg.extra_endpoints) == 2
    assert cfg.extra_endpoints[0].method == "GET"
    assert cfg.extra_endpoints[0].path == "/{provider_id}/things"
    assert cfg.extra_endpoints[0].handler is _toy_handler
    assert cfg.extra_endpoints[1].status_code == 201


# ─── Tests: error modes ──────────────────────────────────────────────


def test_load_kind_missing_yaml_raises_filenotfound(yaml_dir):
    with pytest.raises(FileNotFoundError, match="No kind YAML found"):
        load_kind("does-not-exist-anywhere")


def test_load_kind_missing_required_field_raises_keyerror(yaml_dir):
    _write_kind_yaml(
        yaml_dir,
        "broken",
        f"""
        kind: broken
        # Missing display_name, route_prefix, etc.
        model_cls: {__name__}._ToyModel
        """,
    )
    with pytest.raises(KeyError):
        load_kind("broken")


def test_load_kind_unresolvable_class_raises_importerror(yaml_dir):
    _write_kind_yaml(
        yaml_dir,
        "stale",
        f"""
        kind: stale
        display_name: Stale
        description: ""
        route_prefix: /stale-providers
        tag: stale
        model_cls: modules.does_not_exist.SomeClass
        read_schema_cls: {__name__}._ToyRead
        create_schema_cls: {__name__}._ToyCreate
        update_schema_cls: {__name__}._ToyUpdate
        """,
    )
    with pytest.raises((ImportError, ModuleNotFoundError)):
        load_kind("stale")
