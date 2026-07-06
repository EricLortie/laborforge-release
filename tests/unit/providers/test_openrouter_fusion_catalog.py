"""OpenRouter Fusion — Phase 1 (router catalog entry), opt-in only.

Phase 1 registers `openrouter/fusion` as a *selectable* deliberation model and
adds a distinct `DELIBERATION` capability. The whole point is that it is INERT
by default: it exists in the catalog so an operator can point an agent at it,
but nothing resolves to it on its own, and no other provider/model/tier is
touched.

These tests pin that contract:
  * the new capability exists with a display name;
  * it is in NO tier→capability map (ambient/background can never pick a
    ~4-5x-cost deliberation model);
  * the `is_fusion_model` identity helper is tolerant of the forms the model
    string takes across the stack (incl. the LiteLLM double-prefix);
  * the curated catalog entry is opt-in-shaped with its *deliberate* omissions
    (no invented pricing, no outer tool loop, no streaming);
  * the real seeder (`seed_from_curated_yaml`) maps it into ``ProviderModel``
    with the `deliberation` tag and no static pricing.

Phase 2 (per-agent server-tool injection) is intentionally NOT covered here.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

import modules.providers.capability_data as capdata
from modules.providers.capability_system import Capability, get_capability_detector
from modules.providers.fusion import (
    FUSION_DELIBERATION_TAG,
    FUSION_PROVIDER,
    FUSION_ROUTER_MODEL,
    is_fusion_model,
)
from modules.providers.unified_model_resolver import MODEL_TIER_CAPABILITY
from modules.models import ProviderModel
from modules.seed_provider_models import seed_from_curated_yaml

CURATED_YAML = Path(capdata.__file__).parent / "top_tier_models.yaml"


@pytest.fixture
def db(db_session):
    return db_session


def _load_curated():
    with open(CURATED_YAML, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


# --------------------------------------------------------------------------- #
# Capability vocabulary
# --------------------------------------------------------------------------- #

def test_deliberation_capability_exists_with_display_name():
    assert Capability.DELIBERATION.value == "multi_model_deliberation"
    display = get_capability_detector().get_capability_display_name(Capability.DELIBERATION)
    assert display == "Multi-Model Deliberation"


def test_deliberation_excluded_from_every_tier_capability_map():
    # No tier label (background/economy/working/standard/frontier/premium) may
    # resolve to a deliberation model — fusion is ~4-5x cost and strictly opt-in.
    assert Capability.DELIBERATION.value not in set(MODEL_TIER_CAPABILITY.values())


# --------------------------------------------------------------------------- #
# Identity helper
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize(
    "provider,model,expected",
    [
        ("openrouter", "openrouter/fusion", True),
        ("openrouter", "openrouter/openrouter/fusion", True),  # LiteLLM double-prefix
        ("openrouter", "fusion", True),
        ("OpenRouter", "openrouter/fusion", True),             # case-insensitive
        ("openrouter", "openai/gpt-4o", False),                # other OR model
        ("openai", "openrouter/fusion", False),                # wrong provider
        (None, "openrouter/fusion", False),
        ("openrouter", None, False),
    ],
)
def test_is_fusion_model(provider, model, expected):
    assert is_fusion_model(provider, model) is expected


# --------------------------------------------------------------------------- #
# Curated catalog YAML shape (deliberate omissions are intentional)
# --------------------------------------------------------------------------- #

def test_fusion_entry_present_and_opt_in_shaped():
    data = _load_curated()
    entry = data["openrouter"]["models"][FUSION_ROUTER_MODEL]

    assert entry["model_id"] == FUSION_ROUTER_MODEL
    assert entry["modality"] == FUSION_DELIBERATION_TAG

    caps = entry.get("capabilities", {})
    # Router mode is a synthesized answer, not an outer tool-calling loop, and
    # is treated as non-streaming until verified end-to-end.
    assert caps.get("function_calling") is False
    assert caps.get("streaming") is False

    # No invented pricing: billed from OpenRouter provider-reported usage.
    assert "pricing" not in entry


# --------------------------------------------------------------------------- #
# The real seeder maps it into the ProviderModel catalog
# --------------------------------------------------------------------------- #

def test_seeder_registers_fusion_as_deliberation_model(db):
    result = seed_from_curated_yaml(db)
    assert result.get("success"), result

    row = (
        db.query(ProviderModel)
        .filter(
            ProviderModel.provider == FUSION_PROVIDER,
            ProviderModel.model_name == FUSION_ROUTER_MODEL,
        )
        .first()
    )
    assert row is not None, "openrouter/fusion was not seeded into ProviderModel"

    # Opt-in-shaped: no outer tools, no streaming, tagged as deliberation.
    assert row.supports_function_calling is False
    assert row.supports_streaming is False
    assert FUSION_DELIBERATION_TAG in (row.tags or [])
    assert row.data_source == "curated"

    # No static pricing -> runtime relies on OpenRouter provider-reported cost.
    assert row.input_price_per_1m_tokens is None
    assert row.output_price_per_1m_tokens is None
