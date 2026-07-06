from types import SimpleNamespace

import pytest


class _FakeDiscoveryService:
    def __init__(self, tools):
        self.tools = tools
        self.calls = 0

    def get_tools_for_agent(self, *, agent_id, ecosystem_id):
        self.calls += 1
        return list(self.tools)


class _FakeCircuitService:
    def __init__(self, _db):
        pass

    def filter_available_tools(self, tools, ecosystem_id=None):
        available = [tool for tool in tools if tool["name"] != "blocked_tool"]
        filtered = [tool for tool in tools if tool["name"] == "blocked_tool"]
        return available, filtered


class _FakeDb:
    def query(self, *_args, **_kwargs):
        return self

    def filter(self, *_args, **_kwargs):
        return self

    def first(self):
        return None


@pytest.mark.unit
@pytest.mark.asyncio
async def test_toolbox_recommendations_filter_circuits_and_return_shape(monkeypatch):
    from modules.services import toolbox_recommendation_service as service_module

    tools = [
        {
            "id": 1,
            "server_id": 10,
            "name": "create_post",
            "display_name": "mcp_10_create_post",
            "description": "Create a social post",
            "capabilities": ["social.post.create"],
        },
        {
            "id": 2,
            "server_id": 10,
            "name": "blocked_tool",
            "display_name": "mcp_10_blocked_tool",
            "description": "Should be hidden by an open circuit",
            "capabilities": ["admin.hidden"],
        },
    ]
    discovery = _FakeDiscoveryService(tools)

    async def _fake_similarity_search(self, **_kwargs):
        return [(SimpleNamespace(tool_name="create_post"), 0.91)]

    monkeypatch.setattr(service_module, "get_tool_discovery_service", lambda: discovery)
    monkeypatch.setattr(service_module, "ToolCircuitBreakerService", _FakeCircuitService)
    monkeypatch.setattr(service_module.ToolEmbeddingService, "similarity_search", _fake_similarity_search)
    monkeypatch.setattr(service_module.ToolCache, "get_toolbox_recommendations", lambda **_kwargs: None)
    monkeypatch.setattr(service_module.ToolCache, "set_toolbox_recommendations", lambda **_kwargs: None)

    service = service_module.ToolboxRecommendationService(_FakeDb())
    result = await service.recommend_tools(
        agent_id=54,
        ecosystem_id=9,
        query="I need to publish a social update",
        limit=5,
    )

    assert result["success"] is True
    assert result["cache_hit"] is False
    assert result["available_tool_count"] == 1
    assert result["recommendations"][0]["tool_name"] == "create_post"
    assert result["recommendations"][0]["availability"] == "available"
    assert "blocked_tool" not in {tool["tool_name"] for tool in result["recommendations"]}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_toolbox_recommendations_use_cache_after_toolset_hash(monkeypatch):
    from modules.services import toolbox_recommendation_service as service_module

    discovery = _FakeDiscoveryService(
        [
            {
                "id": 1,
                "server_id": 10,
                "name": "send_email",
                "description": "Send an email",
                "capabilities": ["communication.email"],
            }
        ]
    )
    cached = {"success": True, "recommendations": [{"tool_name": "send_email"}]}

    monkeypatch.setattr(service_module, "get_tool_discovery_service", lambda: discovery)
    monkeypatch.setattr(service_module, "ToolCircuitBreakerService", _FakeCircuitService)
    monkeypatch.setattr(service_module.ToolCache, "get_toolbox_recommendations", lambda **_kwargs: dict(cached))

    service = service_module.ToolboxRecommendationService(_FakeDb())
    result = await service.recommend_tools(
        agent_id=54,
        ecosystem_id=9,
        query="send a message by email",
    )

    assert result["cache_hit"] is True
    assert result["recommendations"] == [{"tool_name": "send_email"}]
    assert discovery.calls == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_toolbox_recommendations_lexical_fallback(monkeypatch):
    from modules.services import toolbox_recommendation_service as service_module

    discovery = _FakeDiscoveryService(
        [
            {
                "id": 1,
                "server_id": 10,
                "name": "send_email",
                "description": "Send an email notification to a user",
                "capabilities": ["communication.email"],
            },
            {
                "id": 2,
                "server_id": 10,
                "name": "search_entities",
                "description": "Search ontology entities",
                "capabilities": ["knowledge.entity_lookup"],
            },
        ]
    )

    async def _empty_similarity_search(self, **_kwargs):
        return []

    monkeypatch.setattr(service_module, "get_tool_discovery_service", lambda: discovery)
    monkeypatch.setattr(service_module, "ToolCircuitBreakerService", _FakeCircuitService)
    monkeypatch.setattr(service_module.ToolEmbeddingService, "similarity_search", _empty_similarity_search)
    monkeypatch.setattr(service_module.ToolCache, "get_toolbox_recommendations", lambda **_kwargs: None)
    monkeypatch.setattr(service_module.ToolCache, "set_toolbox_recommendations", lambda **_kwargs: None)

    service = service_module.ToolboxRecommendationService(_FakeDb())
    result = await service.recommend_tools(
        agent_id=54,
        ecosystem_id=9,
        query="email the human a notification",
    )

    assert result["recommendations"][0]["tool_name"] == "send_email"
    assert result["recommendations"][0]["ranking_source"] == "lexical"
