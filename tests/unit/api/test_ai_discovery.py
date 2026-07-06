"""Unit tests for the /.well-known AI discovery descriptors."""

from __future__ import annotations

import json

from modules.api.ai_discovery import build_ai_plugin_manifest, build_public_openapi


def test_ai_plugin_manifest_shape():
    m = build_ai_plugin_manifest("https://laborforge.io")
    assert m["schema_version"] == "v1"
    assert m["auth"] == {"type": "none"}
    assert m["api"]["type"] == "openapi"
    assert m["api"]["url"] == "https://laborforge.io/.well-known/openapi.json"
    assert m["logo_url"].startswith("https://laborforge.io/")
    # JSON-serializable
    json.dumps(m)


def test_public_openapi_is_valid_and_scoped_to_public():
    spec = build_public_openapi("https://laborforge.io")
    assert spec["openapi"].startswith("3.")
    assert spec["servers"][0]["url"] == "https://laborforge.io"

    assert "/api/public/ecosystems" in spec["paths"]
    assert "/api/public/agents" in spec["paths"]
    # Nothing private leaks into the agent-facing schema.
    assert all(p.startswith("/api/public/") for p in spec["paths"])

    op_ids = set()
    for ops in spec["paths"].values():
        get = ops["get"]
        assert get["operationId"]
        op_ids.add(get["operationId"])
        assert "200" in get["responses"]
        names = {p["name"] for p in get["parameters"]}
        assert {"skip", "limit", "search"} <= names
    assert len(op_ids) == len(spec["paths"])  # operationIds are unique

    assert "PaginatedList" in spec["components"]["schemas"]
    json.dumps(spec)
