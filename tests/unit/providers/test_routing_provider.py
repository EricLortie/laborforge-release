"""Unit tests for routing provider resolution (OpenRouter vs vendor slop)."""

from unittest.mock import MagicMock, patch

import pytest

from modules.providers.routing_provider import (
    collect_health_check_providers,
    remap_vendor_provider_to_routing,
)


class TestRemapVendorProviderToRouting:
  def test_deepseek_slop_remapped_to_openrouter(self):
      db = MagicMock()
      with patch(
          "modules.providers.routing_provider._ecosystem_text_generation_routing_provider",
          return_value="openrouter",
      ), patch(
          "modules.providers.routing_provider._provider_has_live_credentials",
          side_effect=lambda _db, _eco, provider: provider == "openrouter",
      ):
          provider, model = remap_vendor_provider_to_routing(
              db, 1, "deepseek", "deepseek-v4-pro"
          )
      assert provider == "openrouter"
      assert model == "deepseek/deepseek-v4-pro"

  def test_explicit_openrouter_unchanged(self):
      db = MagicMock()
      provider, model = remap_vendor_provider_to_routing(
          db, 1, "openrouter", "deepseek/deepseek-v4-pro"
      )
      assert provider == "openrouter"
      assert model == "deepseek/deepseek-v4-pro"

  def test_direct_vendor_key_honored(self):
      db = MagicMock()
      with patch(
          "modules.providers.routing_provider._ecosystem_text_generation_routing_provider",
          return_value="openrouter",
      ), patch(
          "modules.providers.routing_provider._provider_has_live_credentials",
          return_value=True,
      ):
          provider, model = remap_vendor_provider_to_routing(
              db, 1, "deepseek", "deepseek-v4-pro"
          )
      assert provider == "deepseek"
      assert model == "deepseek-v4-pro"


class TestCollectHealthCheckProviders:
  def test_vendor_slop_maps_to_configured_openrouter(self):
      db = MagicMock()
      with patch(
          "modules.providers.routing_provider.remap_vendor_provider_to_routing",
          side_effect=lambda _db, _eco, provider, _model: (
              ("openrouter", "deepseek/deepseek-v4-pro")
              if provider == "deepseek"
              else (provider, _model)
          ),
      ), patch(
          "modules.providers.routing_provider._provider_has_live_credentials",
          return_value=True,
      ):
          names = collect_health_check_providers(db, 1, ["deepseek"])
      assert names == ["openrouter"]
