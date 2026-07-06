"""Integration tests for the global search facade (``GET /api/search``).

Exercises the live endpoint through the full app stack against the
schema-isolated integration database, using the shared fixtures from
``tests/integration/conftest.py`` (``client`` = authenticated superuser member of
the test ecosystem; ``anonymous_client`` = unauthenticated). Assertions verify
structural invariants, the public/anonymous safety boundary, navigation
behavior, and the degraded contract rather than specific row counts.
"""

# Groups that may only appear when an authorized ecosystem context is present.
_TENANT_SCOPED_GROUPS = {"Content", "Workflows"}
_CANONICAL_ORDER = ["Navigation", "Agents", "Content", "Workflows", "Ecosystems", "Semantic"]


def _envelope(resp):
    assert resp.status_code == 200, resp.text
    body = resp.json()
    for key in ("query", "groups", "total", "degraded", "tookMs"):
        assert key in body, f"missing envelope key {key!r}"
    return body


def _nav_titles(body):
    return [i["title"] for g in body["groups"] if g["group"] == "Navigation" for i in g["items"]]


def test_empty_query_is_rejected(client):
    # q has min_length=1 — an empty query is a validation error, not a 200.
    assert client.get("/api/search", params={"q": ""}).status_code == 422


def test_navigation_results_resolve_against_context_ecosystem(client, test_ecosystem):
    # The authenticated client carries X-Ecosystem-ID, so workspace nav entries
    # resolve their slug and "settings" matches the Settings module.
    body = _envelope(client.get("/api/search", params={"q": "settings"}))
    titles = _nav_titles(body)
    assert "Settings" in titles
    settings = next(
        i for g in body["groups"] if g["group"] == "Navigation"
        for i in g["items"] if i["title"] == "Settings"
    )
    assert settings["type"] == "nav"
    assert settings["url"] == f"/ecosystem/{test_ecosystem.slug}/settings"


def test_degraded_contract_keyword_still_serves(client):
    # The semantic tier is additive and may be degraded (e.g. no vector provider
    # in the isolated test DB). Whatever its state, the request must succeed,
    # `degraded` is a bool, and keyword/navigation results still serve.
    body = _envelope(client.get("/api/search", params={"q": "settings"}))
    assert isinstance(body["degraded"], bool)
    # Navigation (keyword-independent of embeddings) is unaffected by degradation.
    assert "Settings" in _nav_titles(body)


def test_results_are_grouped_in_canonical_order(client):
    body = _envelope(client.get("/api/search", params={"q": "a"}))
    positions = [_CANONICAL_ORDER.index(g["group"]) for g in body["groups"] if g["group"] in _CANONICAL_ORDER]
    assert positions == sorted(positions), "groups not in canonical order"
    # No unexpected group labels leaked into the envelope.
    assert all(g["group"] in _CANONICAL_ORDER for g in body["groups"])


def test_anonymous_discover_never_surfaces_tenant_scoped_groups(anonymous_client):
    # Fail-closed boundary: an unauthenticated viewer must never receive a
    # tenant's content/workflows, even with an ecosystem header present.
    body = _envelope(anonymous_client.get("/api/search", params={"q": "a", "scope": "discover"}))
    surfaced = {g["group"] for g in body["groups"]}
    assert not (surfaced & _TENANT_SCOPED_GROUPS), f"leaked tenant groups: {surfaced}"
    for group in body["groups"]:
        for item in group["items"]:
            assert item["url"].startswith("/"), item["url"]


def test_anonymous_workspace_scope_hides_workflows(anonymous_client):
    # Workflows have no public-visibility column, so a non-member never sees them
    # regardless of scope.
    body = _envelope(anonymous_client.get("/api/search", params={"q": "a", "scope": "workspace"}))
    assert "Workflows" not in {g["group"] for g in body["groups"]}


def test_catalog_results_deep_link_to_discovery(client):
    # Skills/jobs/projects resolve to absolute public /discover paths (Workstream B).
    # Tolerant of empty result sets; asserts the URL/type contract when present.
    body = _envelope(client.get("/api/search", params={"q": "a"}))
    for group in body["groups"]:
        if group["group"] in ("Skills", "Jobs", "Projects"):
            for item in group["items"]:
                assert item["type"] in ("skill", "job", "project")
                assert item["url"].startswith("/discover/"), item["url"]
                assert "/ecosystem/" not in item["url"]
