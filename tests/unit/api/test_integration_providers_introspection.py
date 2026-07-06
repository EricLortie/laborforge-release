"""
Unit tests for the integration-provider introspection endpoint
(``GET /api/integration-providers/kinds``).

These exercise the serialization helpers directly so the tests don't
need the full FastAPI app stood up — that keeps them fast and lets the
worktree path-graft conftest do its job. Live endpoint smoke happens
in the integration suite once the PR merges.
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import BaseModel

from modules.api._provider_kinds import (
    AdminPolicy,
    ExtraEndpoint,
    ProviderKindConfig,
    SensitiveFieldPolicy,
)
from modules.api.integration_providers import _serialize_extra_endpoint, _serialize_kind


class _ToyRead(BaseModel):
    id: int = 0
    provider_name: str = ""
    secret_field: str = ""


class _ToyCreate(BaseModel):
    provider_name: str


class _ToyUpdate(BaseModel):
    provider_name: str | None = None


class _ToyModel:
    """Stand-in ORM class — introspection only reads the kind config,
    not the ORM."""


def _toy_extra_handler():
    return None


def _toy_config(**overrides) -> ProviderKindConfig:
    base = dict(
        kind="toy",
        display_name="Toy Kind",
        description="Used by introspection unit tests",
        route_prefix="/toy-providers",
        tag="toy",
        model_cls=_ToyModel,
        read_schema_cls=_ToyRead,
        create_schema_cls=_ToyCreate,
        update_schema_cls=_ToyUpdate,
    )
    base.update(overrides)
    return ProviderKindConfig(**base)


# ─── _serialize_extra_endpoint ────────────────────────────────────────


def test_serialize_extra_endpoint_minimum_fields():
    out = _serialize_extra_endpoint(
        ExtraEndpoint(
            method="get",
            path="/{provider_id}/things",
            handler=_toy_extra_handler,
        )
    )
    assert out == {"method": "GET", "path": "/{provider_id}/things"}


def test_serialize_extra_endpoint_includes_all_optional_fields():
    out = _serialize_extra_endpoint(
        ExtraEndpoint(
            method="POST",
            path="/{provider_id}/things",
            handler=_toy_extra_handler,
            summary="Create a thing",
            status_code=201,
            response_model=_ToyRead,
        )
    )
    assert out["method"] == "POST"
    assert out["path"] == "/{provider_id}/things"
    assert out["summary"] == "Create a thing"
    assert out["status_code"] == 201
    # response_model is rendered as the class name, not the class itself
    assert out["response_model"] == "_ToyRead"


# ─── _serialize_kind ──────────────────────────────────────────────────


def test_serialize_kind_minimum_descriptor():
    cfg = _toy_config()
    out = _serialize_kind(cfg)
    assert out["kind"] == "toy"
    assert out["display_name"] == "Toy Kind"
    assert out["route_prefix"] == "/toy-providers"
    assert out["tag"] == "toy"
    assert out["admin_policy"] == "lax_membership"  # default
    assert out["capabilities"] == {
        "supports_oauth": False,
        "supports_watch": False,
        "supports_test_connection": False,
        "promote_successor_on_default_delete": True,
    }
    assert out["sensitive_fields"] == {
        "allowlist": [],
        "suffix_match": [],
        "substring_match": [],
    }
    assert out["extra_endpoints"] == []
    # Schemas are full Pydantic JSON-schema bodies.
    assert out["schemas"]["read"]["type"] == "object"
    assert "provider_name" in out["schemas"]["read"]["properties"]


def test_serialize_kind_serializes_strict_admin_policy_and_capabilities():
    cfg = _toy_config(
        admin_policy=AdminPolicy.STRICT_ADMIN_ROLE,
        supports_oauth=True,
        supports_watch=True,
        supports_test_connection=True,
        promote_successor_on_default_delete=False,
    )
    out = _serialize_kind(cfg)
    assert out["admin_policy"] == "strict_admin_role"
    assert out["capabilities"]["supports_oauth"] is True
    assert out["capabilities"]["supports_watch"] is True
    assert out["capabilities"]["supports_test_connection"] is True
    assert (
        out["capabilities"]["promote_successor_on_default_delete"] is False
    )


def test_serialize_kind_renders_full_sensitive_field_policy():
    cfg = _toy_config(
        sensitive_fields=SensitiveFieldPolicy(
            allowlist=frozenset({"api_key", "client_secret"}),
            suffix_match=("_password", "_token"),
            substring_match=("credential",),
        )
    )
    out = _serialize_kind(cfg)
    # Allowlist is sorted for stable output
    assert out["sensitive_fields"]["allowlist"] == ["api_key", "client_secret"]
    assert out["sensitive_fields"]["suffix_match"] == ["_password", "_token"]
    assert out["sensitive_fields"]["substring_match"] == ["credential"]


def test_serialize_kind_serializes_extra_endpoints():
    cfg = _toy_config(
        extra_endpoints=(
            ExtraEndpoint(
                method="GET",
                path="/{provider_id}/things",
                handler=_toy_extra_handler,
                summary="List things",
            ),
            ExtraEndpoint(
                method="POST",
                path="/{provider_id}/things",
                handler=_toy_extra_handler,
                status_code=201,
            ),
        )
    )
    out = _serialize_kind(cfg)
    assert len(out["extra_endpoints"]) == 2
    assert out["extra_endpoints"][0]["method"] == "GET"
    assert out["extra_endpoints"][0]["summary"] == "List things"
    assert out["extra_endpoints"][1]["status_code"] == 201


def test_serialize_kind_json_safe():
    """Descriptor must be entirely JSON-serializable — no Pydantic objects,
    no ORM classes, no callables sneaking through."""
    import json

    cfg = _toy_config(
        admin_policy=AdminPolicy.STRICT_ADMIN_ROLE,
        sensitive_fields=SensitiveFieldPolicy(
            allowlist=frozenset({"api_key"}),
            suffix_match=("_token",),
        ),
        supports_oauth=True,
        extra_endpoints=(
            ExtraEndpoint(
                method="POST",
                path="/{provider_id}/test",
                handler=_toy_extra_handler,
                response_model=_ToyRead,
            ),
        ),
    )
    descriptor = _serialize_kind(cfg)
    # If anything non-JSON sneaks in this raises.
    blob = json.dumps(descriptor)
    assert "_ToyRead" in blob, "response_model name must be in the output"
    assert "api_key" in blob, "allowlist values must be in the output"
