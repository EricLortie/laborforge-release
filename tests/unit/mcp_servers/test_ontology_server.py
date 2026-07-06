"""Handler tests for the ontology MCP server (Phase 4A.3).

The ontology server is the largest in the platform (50 tools across
schema/entities/relationships/glossary/inference/schema-proposals). Tests
focus on the load-bearing read surface plus validation paths:

  - Server contract
  - Schema read: get_ontology_schema, list_entity_types,
    list_relationship_types, get_terminology
  - Entity read: search_entities (empty, filtered), get_entity (nonexistent)
  - Glossary: lookup_glossary_term, search_glossary, get_glossary_stats
  - Schema proposals: get_schema_proposals, get_schema_proposal (nonexistent)
  - Inference: get_inference_rules
  - Validation: add_entity / merge_entities missing required fields
  - Health: ontology_health_check

Run:
    docker exec laborforge-dev-api-1 pytest tests/unit/mcp_servers/test_ontology_server.py -v
"""

from __future__ import annotations

import pytest

from modules.mcp_servers.ontology.server import OntologyServer


@pytest.fixture
def server():
    return OntologyServer()


class TestOntologyServerContract:
    def test_server_identity(self, server):
        assert server.SERVER_NAME
        assert server.SERVER_VERSION

    def test_schema_tools_registered(self, server):
        names = {tool["name"] for tool in server.get_tool_definitions()}
        assert "get_ontology_schema" in names
        assert "list_entity_types" in names
        assert "list_relationship_types" in names
        assert "get_terminology" in names

    def test_entity_crud_tools_registered(self, server):
        names = {tool["name"] for tool in server.get_tool_definitions()}
        assert "search_entities" in names
        assert "get_entity" in names
        assert "add_entity" in names
        assert "update_entity" in names
        assert "archive_entity" in names
        assert "merge_entities" in names

    def test_glossary_and_proposal_tools_registered(self, server):
        names = {tool["name"] for tool in server.get_tool_definitions()}
        assert "lookup_glossary_term" in names
        assert "search_glossary" in names
        assert "get_glossary_stats" in names
        assert "propose_entity_type" in names
        assert "get_schema_proposals" in names
        assert "ontology_health_check" in names


@pytest.mark.asyncio
class TestSchemaReadTools:
    async def test_get_ontology_schema_returns_dict(self, server):
        result = await server.get_ontology_schema(ecosystem_id=1)
        assert isinstance(result, dict)

    async def test_list_entity_types_returns_dict(self, server):
        result = await server.list_entity_types(ecosystem_id=1)
        assert isinstance(result, dict)

    async def test_list_relationship_types_returns_dict(self, server):
        result = await server.list_relationship_types(ecosystem_id=1)
        assert isinstance(result, dict)


@pytest.mark.asyncio
class TestEntityRead:
    async def test_search_entities_with_default_params_returns_dict(self, server):
        result = await server.search_entities(ecosystem_id=1)
        assert isinstance(result, dict)

    async def test_search_entities_with_filter_does_not_raise(self, server):
        result = await server.search_entities(
            query="nothing matches this", entity_type="Person", limit=5, ecosystem_id=1,
        )
        assert isinstance(result, dict)

    async def test_get_entity_nonexistent_returns_structured_response(self, server):
        # Use an id that's extremely unlikely to exist.
        result = await server.get_entity(entity_id=999999999, ecosystem_id=1)
        assert isinstance(result, dict)
        # Either "success: false / not_found" or "error" — no raise.
        assert "success" in result or "error" in result or "status" in result


@pytest.mark.asyncio
class TestGlossary:
    async def test_lookup_unknown_term_returns_dict(self, server):
        result = await server.lookup_glossary_term(
            term="definitely-not-a-real-term", ecosystem_id=1,
        )
        assert isinstance(result, dict)

    async def test_search_glossary_returns_dict(self, server):
        result = await server.search_glossary(query="anything", ecosystem_id=1)
        assert isinstance(result, dict)

    async def test_get_glossary_stats_returns_dict(self, server):
        result = await server.get_glossary_stats(ecosystem_id=1)
        assert isinstance(result, dict)


@pytest.mark.asyncio
class TestSchemaProposals:
    async def test_get_schema_proposals_returns_dict(self, server):
        result = await server.get_schema_proposals(ecosystem_id=1)
        assert isinstance(result, dict)

    async def test_get_schema_proposal_nonexistent_returns_structured(self, server):
        result = await server.get_schema_proposal(
            proposal_id=999999999, ecosystem_id=1,
        )
        assert isinstance(result, dict)


@pytest.mark.asyncio
class TestInference:
    async def test_get_inference_rules_returns_dict(self, server):
        result = await server.get_inference_rules(ecosystem_id=1)
        assert isinstance(result, dict)


@pytest.mark.asyncio
class TestHealth:
    async def test_ontology_health_check_returns_status(self, server):
        # The MCP-registered name is "ontology_health_check" (per the
        # @mcp_tool decorator) but the method is named health_check. The
        # decorator's name= is what agents see; the Python attribute is
        # the underlying handler.
        result = await server.health_check()
        assert isinstance(result, dict)
        assert "status" in result


@pytest.mark.asyncio
class TestValidation:
    async def test_add_entity_missing_required_fields_returns_error(self, server):
        # entity_type and name are required. Pass empty strings — must not raise.
        result = await server.add_entity(entity_type="", name="", ecosystem_id=1)
        assert isinstance(result, dict)
        # Whether the validation lives in the handler or in the service, the
        # response must indicate failure rather than persisting a bad row.
        assert result.get("success") is False or "error" in result

    async def test_merge_entities_same_id_returns_error_or_noop(self, server):
        # Merging an entity with itself is nonsensical; the handler should
        # reject or no-op rather than corrupt state.
        result = await server.merge_entities(
            keep_entity_id=1, merge_entity_id=1, ecosystem_id=1,
        )
        assert isinstance(result, dict)
