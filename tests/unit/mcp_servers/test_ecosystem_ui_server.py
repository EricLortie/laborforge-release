"""
Unit tests for the platform Ecosystem UI MCP server.

The server is the generic tenant UI bridge — it serves and CRUDs UI
assets under ``imports/packages/platform/ecosystems/<slug>/ui-assets/``
so tenants can ship and author inline UI artifacts with no platform
code.

These tests cover:
  - Path / slug safety (no traversal, no junk filenames)
  - MIME validation
  - CRUD round-trips against a tmp-path-rooted assets dir
  - URI resolver (used by the framework's resources/read endpoint)
  - Tenant boundary: every tool requires ecosystem_id and refuses
    cross-tenant slugs

Run via Docker:
  docker exec laborforge-dev-api-1 pytest tests/unit/mcp_servers/test_ecosystem_ui_server.py -v
"""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from modules.mcp_servers.ecosystem_ui import server as eco_ui


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def tmp_packages_root(tmp_path, monkeypatch):
    """Redirect the server's packages root to a temporary directory so
    tests are filesystem-isolated."""
    root = tmp_path / "imports" / "packages" / "platform" / "ecosystems"
    root.mkdir(parents=True)
    monkeypatch.setenv("LABORFORGE_IMPORTS_ROOT", str(tmp_path / "imports"))
    return root


@pytest.fixture
def stub_ecosystem(monkeypatch):
    """Replace the DB-backed ecosystem-slug resolver with a static one
    so tests don't need a database."""

    def _resolve(ecosystem_id: int) -> str:
        return {1: "polygone", 2: "athenaeum", 8: "polygone"}.get(
            ecosystem_id, ""
        ) or (_ for _ in ()).throw(ValueError(f"Ecosystem {ecosystem_id} not found"))

    monkeypatch.setattr(eco_ui, "_resolve_ecosystem_slug", _resolve)


def _make_server():
    return eco_ui.EcosystemUIServer()


# ---------------------------------------------------------------------------
# Slug / component / MIME safety
# ---------------------------------------------------------------------------


class TestSafety:
    @pytest.mark.parametrize("slug", ["polygone", "hipster-energy", "sonder_2"])
    def test_valid_slugs_accepted(self, slug):
        eco_ui._validate_slug(slug)  # no raise

    @pytest.mark.parametrize(
        "slug",
        [
            "",
            "POLYGONE",  # uppercase
            "../escape",  # path traversal
            "with space",
            "a/b",  # slashes
            "a" * 65,  # too long
            "-leading-hyphen",
            "_leading_underscore",
        ],
    )
    def test_invalid_slugs_rejected(self, slug):
        with pytest.raises(ValueError):
            eco_ui._validate_slug(slug)

    def test_component_uses_same_rule(self):
        eco_ui._validate_component("simulation-surface")
        with pytest.raises(ValueError):
            eco_ui._validate_component("../escape")

    def test_default_mime_is_text_html(self):
        assert eco_ui._validate_mime(None) == "text/html"

    def test_remote_dom_mime_accepted(self):
        assert eco_ui._validate_mime(
            "application/vnd.mcp-ui.remote-dom+javascript"
        ) == "application/vnd.mcp-ui.remote-dom+javascript"

    def test_unknown_mime_rejected(self):
        with pytest.raises(ValueError):
            eco_ui._validate_mime("application/octet-stream")
        with pytest.raises(ValueError):
            eco_ui._validate_mime("text/javascript")


# ---------------------------------------------------------------------------
# Read tools
# ---------------------------------------------------------------------------


class TestReadTools:
    @pytest.mark.asyncio
    async def test_list_returns_empty_when_no_assets_dir(
        self, tmp_packages_root, stub_ecosystem
    ):
        server = _make_server()
        result = await server._list_ui_assets(ecosystem_id=1)
        assert result["success"] is True
        assert result["ecosystem_slug"] == "polygone"
        assert result["assets"] == []

    @pytest.mark.asyncio
    async def test_list_returns_assets_when_present(
        self, tmp_packages_root, stub_ecosystem
    ):
        assets_dir = tmp_packages_root / "polygone" / "ui-assets"
        assets_dir.mkdir(parents=True)
        (assets_dir / "simulation-surface.html").write_text("<p>1</p>", encoding="utf-8")
        (assets_dir / "event-feed.html").write_text("<p>2</p>", encoding="utf-8")
        (assets_dir / "rdom-button.js").write_text(
            "// remote dom", encoding="utf-8"
        )
        server = _make_server()
        result = await server._list_ui_assets(ecosystem_id=1)
        assert result["success"] is True
        names = {a["name"] for a in result["assets"]}
        assert names == {"simulation-surface", "event-feed", "rdom-button"}

        rdom_entry = next(a for a in result["assets"] if a["name"] == "rdom-button")
        assert (
            rdom_entry["mime_type"] == "application/vnd.mcp-ui.remote-dom+javascript"
        )
        assert all(
            a["resource_uri"].startswith("ui://ecosystem-ui/polygone/")
            for a in result["assets"]
        )

    @pytest.mark.asyncio
    async def test_list_requires_ecosystem_id(self, tmp_packages_root):
        server = _make_server()
        result = await server._list_ui_assets(ecosystem_id=None)
        assert result["success"] is False
        assert result["code"] == "INVALID_PARAMETER"

    @pytest.mark.asyncio
    async def test_get_returns_content_for_existing_asset(
        self, tmp_packages_root, stub_ecosystem
    ):
        assets_dir = tmp_packages_root / "polygone" / "ui-assets"
        assets_dir.mkdir(parents=True)
        (assets_dir / "card.html").write_text("<div>hello</div>", encoding="utf-8")
        server = _make_server()
        result = await server._get_ui_asset(component_name="card", ecosystem_id=1)
        assert result["success"] is True
        assert result["content"] == "<div>hello</div>"
        assert result["resource_uri"] == "ui://ecosystem-ui/polygone/card"
        assert result["mime_type"] == "text/html"

    @pytest.mark.asyncio
    async def test_get_returns_404_for_missing(
        self, tmp_packages_root, stub_ecosystem
    ):
        server = _make_server()
        result = await server._get_ui_asset(component_name="absent", ecosystem_id=1)
        assert result["success"] is False
        assert result["code"] == "NOT_FOUND"


# ---------------------------------------------------------------------------
# Write tools (CRUD round-trips)
# ---------------------------------------------------------------------------


class TestCRUD:
    @pytest.mark.asyncio
    async def test_create_writes_file_and_returns_uri(
        self, tmp_packages_root, stub_ecosystem
    ):
        server = _make_server()
        result = await server._create_ui_asset(
            component_name="card",
            content="<div>created</div>",
            ecosystem_id=1,
        )
        assert result["success"] is True
        assert result["resource_uri"] == "ui://ecosystem-ui/polygone/card"
        path = tmp_packages_root / "polygone" / "ui-assets" / "card.html"
        assert path.exists()
        assert path.read_text(encoding="utf-8") == "<div>created</div>"

    @pytest.mark.asyncio
    async def test_create_refuses_to_overwrite(
        self, tmp_packages_root, stub_ecosystem
    ):
        server = _make_server()
        await server._create_ui_asset(
            component_name="card", content="<div>1</div>", ecosystem_id=1
        )
        result = await server._create_ui_asset(
            component_name="card", content="<div>2</div>", ecosystem_id=1
        )
        assert result["success"] is False
        assert result["code"] == "ALREADY_EXISTS"

    @pytest.mark.asyncio
    async def test_create_validates_inputs(
        self, tmp_packages_root, stub_ecosystem
    ):
        server = _make_server()
        # Empty content
        assert (
            await server._create_ui_asset(
                component_name="x", content="", ecosystem_id=1
            )
        )["success"] is False
        # Slug-unsafe component name
        assert (
            await server._create_ui_asset(
                component_name="../escape", content="<p/>", ecosystem_id=1
            )
        )["success"] is False
        # Unknown mime
        bad_mime = await server._create_ui_asset(
            component_name="x",
            content="<p/>",
            mime_type="text/junk",
            ecosystem_id=1,
        )
        assert bad_mime["success"] is False

    @pytest.mark.asyncio
    async def test_create_size_cap(self, tmp_packages_root, stub_ecosystem):
        server = _make_server()
        too_big = "a" * (512 * 1024 + 1)
        result = await server._create_ui_asset(
            component_name="huge", content=too_big, ecosystem_id=1
        )
        assert result["success"] is False
        assert result["code"] == "TOO_LARGE"

    @pytest.mark.asyncio
    async def test_update_overwrites_existing(
        self, tmp_packages_root, stub_ecosystem
    ):
        server = _make_server()
        await server._create_ui_asset(
            component_name="card", content="<div>v1</div>", ecosystem_id=1
        )
        result = await server._update_ui_asset(
            component_name="card", content="<div>v2</div>", ecosystem_id=1
        )
        assert result["success"] is True
        path = tmp_packages_root / "polygone" / "ui-assets" / "card.html"
        assert path.read_text(encoding="utf-8") == "<div>v2</div>"

    @pytest.mark.asyncio
    async def test_update_refuses_missing(self, tmp_packages_root, stub_ecosystem):
        server = _make_server()
        result = await server._update_ui_asset(
            component_name="absent", content="<p/>", ecosystem_id=1
        )
        assert result["success"] is False
        assert result["code"] == "NOT_FOUND"

    @pytest.mark.asyncio
    async def test_update_flips_extension_on_mime_change(
        self, tmp_packages_root, stub_ecosystem
    ):
        """If a tenant switches an asset from HTML to Remote-DOM, the
        old .html file must be removed — don't leave both extensions on
        disk silently."""
        server = _make_server()
        await server._create_ui_asset(
            component_name="card", content="<div>html</div>", ecosystem_id=1
        )
        await server._update_ui_asset(
            component_name="card",
            content="// remote dom",
            mime_type="application/vnd.mcp-ui.remote-dom+javascript",
            ecosystem_id=1,
        )
        assets_dir = tmp_packages_root / "polygone" / "ui-assets"
        assert not (assets_dir / "card.html").exists()
        assert (assets_dir / "card.js").exists()

    @pytest.mark.asyncio
    async def test_delete_is_idempotent(self, tmp_packages_root, stub_ecosystem):
        server = _make_server()
        # Delete missing: success=True, deleted=False
        r1 = await server._delete_ui_asset(
            component_name="absent", ecosystem_id=1
        )
        assert r1["success"] is True
        assert r1["deleted"] is False
        # Delete existing: success=True, deleted=True
        await server._create_ui_asset(
            component_name="card", content="<p/>", ecosystem_id=1
        )
        r2 = await server._delete_ui_asset(component_name="card", ecosystem_id=1)
        assert r2["deleted"] is True
        # Delete again: still success=True, deleted=False
        r3 = await server._delete_ui_asset(component_name="card", ecosystem_id=1)
        assert r3["success"] is True
        assert r3["deleted"] is False


# ---------------------------------------------------------------------------
# Tenant boundary
# ---------------------------------------------------------------------------


class TestTenantBoundary:
    @pytest.mark.asyncio
    async def test_tools_refuse_when_ecosystem_id_missing(
        self, tmp_packages_root, stub_ecosystem
    ):
        server = _make_server()
        for coro in (
            server._list_ui_assets(),
            server._get_ui_asset(component_name="card"),
            server._create_ui_asset(component_name="card", content="<p/>"),
            server._update_ui_asset(component_name="card", content="<p/>"),
            server._delete_ui_asset(component_name="card"),
        ):
            result = await coro
            assert result["success"] is False
            assert result["code"] == "INVALID_PARAMETER"

    @pytest.mark.asyncio
    async def test_writes_scoped_to_caller_ecosystem_only(
        self, tmp_packages_root, stub_ecosystem
    ):
        """POLYGONE writing to its own ui-assets must NOT touch Athenaeum's."""
        server = _make_server()
        await server._create_ui_asset(
            component_name="card", content="<p>polygone</p>", ecosystem_id=1
        )
        await server._create_ui_asset(
            component_name="card",
            content="<p>athenaeum</p>",
            ecosystem_id=2,
        )
        polygone_path = tmp_packages_root / "polygone" / "ui-assets" / "card.html"
        athenaeum_path = tmp_packages_root / "athenaeum" / "ui-assets" / "card.html"
        assert polygone_path.read_text(encoding="utf-8") == "<p>polygone</p>"
        assert athenaeum_path.read_text(encoding="utf-8") == "<p>athenaeum</p>"


# ---------------------------------------------------------------------------
# URI resolver
# ---------------------------------------------------------------------------


class TestResolver:
    def test_resolver_returns_none_for_non_ecosystem_ui_uri(self, tmp_packages_root):
        assert eco_ui.resolve_ui_resource("ui://content/glossary") is None
        assert eco_ui.resolve_ui_resource("https://example.org/x") is None
        assert eco_ui.resolve_ui_resource("") is None
        assert eco_ui.resolve_ui_resource(None) is None  # type: ignore[arg-type]

    def test_resolver_returns_none_for_missing_file(self, tmp_packages_root):
        result = eco_ui.resolve_ui_resource("ui://ecosystem-ui/polygone/absent")
        assert result is None

    def test_resolver_returns_contents_for_existing_html(self, tmp_packages_root):
        assets_dir = tmp_packages_root / "polygone" / "ui-assets"
        assets_dir.mkdir(parents=True)
        (assets_dir / "card.html").write_text("<div>x</div>", encoding="utf-8")
        result = eco_ui.resolve_ui_resource(
            "ui://ecosystem-ui/polygone/card"
        )
        assert result is not None
        assert result["contents"][0]["uri"] == "ui://ecosystem-ui/polygone/card"
        assert result["contents"][0]["mimeType"] == "text/html"
        assert result["contents"][0]["text"] == "<div>x</div>"

    def test_resolver_rejects_path_traversal(self, tmp_packages_root):
        """Path traversal in either segment must return None (treated as
        a slug validation failure, not silently fall through)."""
        assert (
            eco_ui.resolve_ui_resource("ui://ecosystem-ui/../escape/card") is None
        )
        assert (
            eco_ui.resolve_ui_resource("ui://ecosystem-ui/polygone/../escape") is None
        )

    def test_resolver_serves_remote_dom_with_correct_mime(self, tmp_packages_root):
        assets_dir = tmp_packages_root / "polygone" / "ui-assets"
        assets_dir.mkdir(parents=True)
        (assets_dir / "rdom-card.js").write_text("// rdom", encoding="utf-8")
        result = eco_ui.resolve_ui_resource(
            "ui://ecosystem-ui/polygone/rdom-card"
        )
        assert result is not None
        assert (
            result["contents"][0]["mimeType"]
            == "application/vnd.mcp-ui.remote-dom+javascript"
        )
