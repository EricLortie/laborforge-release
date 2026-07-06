"""Unit tests for the UI-Compose MCP server.

Covers tool registration + the validator round-trip. The catalog and
parser themselves are tested in
``tests/unit/services/test_component_shortcodes.py``; this file pins
the server-side wiring (tools are decorated correctly, dispatch
returns the shape external agents expect, and the tool description
carries the catalog).

Run via Docker:
  docker exec laborforge-dev-api-1 pytest tests/unit/mcp_servers/test_ui_compose_server.py -v
"""

import pytest

from modules.mcp_servers.ui_compose.server import UIComposeServer
from modules.services.component_shortcodes import SHORTCODE_TAGS


@pytest.fixture
def server() -> UIComposeServer:
    return UIComposeServer()


class TestRegistration:
    def test_server_advertises_validator_tool(self, server: UIComposeServer):
        assert "validate_component_markup" in server._tool_definitions

    def test_server_advertises_catalog_tool(self, server: UIComposeServer):
        assert "list_component_shortcodes" in server._tool_definitions

    def test_validator_description_contains_full_catalog(self, server: UIComposeServer):
        """The tool description IS the spec the agent reads.

        If the description loses tag entries the agent learns the
        wrong surface — pin every tag against the registry.
        """
        desc = server._tool_definitions["validate_component_markup"].description
        for tag in SHORTCODE_TAGS:
            assert f"[{tag}]" in desc, f"validator description missing tag [{tag}]"

    def test_validator_is_read_only_and_cacheable(self, server: UIComposeServer):
        ann = server._tool_definitions["validate_component_markup"].annotations
        # ToolAnnotations is a dataclass — fields readOnly/cacheable.
        assert ann is not None
        assert getattr(ann, "readOnly", False)
        assert getattr(ann, "cacheable", False)


class TestValidatorTool:
    @pytest.mark.asyncio
    async def test_clean_markup_returns_valid_true(self, server: UIComposeServer):
        result = await server._validate_component_markup(
            '[card title="Status"]all good[/card]'
        )
        assert result["success"] is True
        assert result["valid"] is True
        assert result["unknown_tags"] == []
        assert result["errors"] == []
        assert len(result["shortcodes_found"]) == 1
        assert result["shortcodes_found"][0]["tag"] == "card"

    @pytest.mark.asyncio
    async def test_unknown_tag_returns_valid_false(self, server: UIComposeServer):
        result = await server._validate_component_markup(
            "[mystery]oops[/mystery]"
        )
        assert result["success"] is True
        assert result["valid"] is False
        assert "mystery" in result["unknown_tags"]

    @pytest.mark.asyncio
    async def test_unclosed_open_reports_error(self, server: UIComposeServer):
        result = await server._validate_component_markup(
            '[card title="x"]unfinished'
        )
        assert result["valid"] is False
        assert any("unclosed" in e for e in result["errors"])

    @pytest.mark.asyncio
    async def test_empty_string_is_valid(self, server: UIComposeServer):
        result = await server._validate_component_markup("")
        assert result["success"] is True
        assert result["valid"] is True
        assert result["shortcodes_found"] == []

    @pytest.mark.asyncio
    async def test_every_registered_tag_with_attrs_passes(self, server: UIComposeServer):
        """Sanity: every tag the registry advertises validates cleanly
        when emitted in its minimal valid form.
        """
        from modules.services.component_shortcodes.registry import REGISTRY

        for spec in REGISTRY:
            if not spec.example:
                continue
            if spec.tag in {"tab", "section", "col"}:
                continue
            result = await server._validate_component_markup(spec.example)
            assert result["valid"], (
                f"[{spec.tag}] example failed: errors={result['errors']} "
                f"unknown={result['unknown_tags']}"
            )

    @pytest.mark.asyncio
    async def test_non_string_input_is_rejected_cleanly(self, server: UIComposeServer):
        result = await server._validate_component_markup(None)  # type: ignore[arg-type]
        assert result["success"] is False
        assert result["code"] == "INVALID_PARAMETER"


class TestCatalogTool:
    @pytest.mark.asyncio
    async def test_returns_full_catalog(self, server: UIComposeServer):
        result = await server._list_component_shortcodes()
        assert result["success"] is True
        returned_tags = {t["tag"] for t in result["tags"]}
        assert returned_tags == set(SHORTCODE_TAGS)

    @pytest.mark.asyncio
    async def test_entries_carry_attr_schemas(self, server: UIComposeServer):
        result = await server._list_component_shortcodes()
        card_entry = next(t for t in result["tags"] if t["tag"] == "card")
        # The card spec lists title, variant, size — at minimum.
        attr_names = {a["name"] for a in card_entry["attrs"]}
        assert {"title", "variant", "size"} <= attr_names
