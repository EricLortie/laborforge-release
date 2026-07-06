"""Unit tests for FederatedDiscoveryService._search_local schema alignment."""

from types import SimpleNamespace
from unittest.mock import MagicMock

from modules.federation.discovery import FederatedDiscoveryService


def test_search_local_returns_public_listed_agents():
  db = MagicMock()
  agent = SimpleNamespace(
      slug="researcher",
      name="Researcher",
      ecosystem=SimpleNamespace(slug="admin"),
      public_description="Finds things",
      persona="Analytical researcher",
      provider="openrouter",
      model="test-model",
      access_level="public",
  )

  chain = db.query.return_value
  chain.filter.return_value = chain
  chain.limit.return_value.all.return_value = [agent]

  svc = FederatedDiscoveryService(db)
  results = svc._search_local("research", limit=5)

  assert len(results) == 1
  row = results[0]
  assert row["agent_slug"] == "researcher"
  assert row["agent_name"] == "Researcher"
  assert row["ecosystem_slug"] == "admin"
  assert row["description"] == "Finds things"
  assert row["is_public"] is True
  assert row["source"]["type"] == "local"


def test_search_local_does_not_reference_removed_agent_fields():
  """Regression: Agent.visibility/display_name/description caused AttributeError."""
  db = MagicMock()
  chain = db.query.return_value
  chain.filter.return_value = chain
  chain.limit.return_value.all.return_value = []

  svc = FederatedDiscoveryService(db)
  results = svc._search_local(None, limit=1)

  assert results == []
  assert db.query.called
