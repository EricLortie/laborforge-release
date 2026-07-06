"""
Tests for UnifiedCostService

Tests the unified cost tracking service that handles all modalities
(LLM, embedding, TTS, STT, image, video).
"""

import pytest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch

from modules.services.unified_cost_service import (
    UnifiedCostService,
    UsageRecord,
    ComputedCost,
    ProviderAttemptRecord,
    MODALITY_LLM,
    MODALITY_EMBEDDING,
    MODALITY_TTS,
    MODALITY_STT,
    MODALITY_IMAGE_GEN,
    MODALITY_IMAGE_ANALYSIS,
    MODALITY_VIDEO_GEN,
    ALL_MODALITIES,
    cost_status_for_record,
    get_usage_callback,
)
from modules.models import UnifiedCostRecord, ProviderModel, ProviderCallAttempt


class TestUsageRecord:
    """Tests for UsageRecord dataclass."""

    def test_usage_record_llm_creation(self):
        """Test creating an LLM usage record."""
        record = UsageRecord(
            provider="openai",
            model_name="gpt-4o",
            modality=MODALITY_LLM,
            ecosystem_id=1,
            input_tokens=1000,
            output_tokens=500,
        )

        assert record.provider == "openai"
        assert record.model_name == "gpt-4o"
        assert record.modality == MODALITY_LLM
        assert record.ecosystem_id == 1
        assert record.input_tokens == 1000
        assert record.output_tokens == 500
        assert record.total_tokens is None  # Not set explicitly
        assert record.request_count == 1

    def test_usage_record_embedding_creation(self):
        """Test creating an embedding usage record."""
        record = UsageRecord(
            provider="openai",
            model_name="text-embedding-3-small",
            modality=MODALITY_EMBEDDING,
            ecosystem_id=1,
            input_tokens=500,
        )

        assert record.modality == MODALITY_EMBEDDING
        assert record.input_tokens == 500
        assert record.output_tokens is None

    def test_usage_record_tts_creation(self):
        """Test creating a TTS usage record."""
        record = UsageRecord(
            provider="elevenlabs",
            model_name="eleven_multilingual_v2",
            modality=MODALITY_TTS,
            ecosystem_id=1,
            characters=5000,
            duration_seconds=30.5,
        )

        assert record.modality == MODALITY_TTS
        assert record.characters == 5000
        assert record.duration_seconds == 30.5

    def test_usage_record_image_creation(self):
        """Test creating an image generation usage record."""
        record = UsageRecord(
            provider="openai",
            model_name="dall-e-3",
            modality=MODALITY_IMAGE_GEN,
            ecosystem_id=1,
            image_count=2,
        )

        assert record.modality == MODALITY_IMAGE_GEN
        assert record.image_count == 2

    def test_usage_record_with_attribution(self):
        """Test creating a record with full attribution."""
        record = UsageRecord(
            provider="anthropic",
            model_name="claude-3-5-sonnet",
            modality=MODALITY_LLM,
            ecosystem_id=1,
            input_tokens=1000,
            output_tokens=500,
            agent_id=5,
            conversation_id=100,
            workflow_execution_id=50,
            message_id=1000,
        )

        assert record.agent_id == 5
        assert record.conversation_id == 100
        assert record.workflow_execution_id == 50
        assert record.message_id == 1000


class TestComputedCost:
    """Tests for ComputedCost dataclass."""

    def test_computed_cost_known(self):
        """Test a computed cost with known pricing."""
        cost = ComputedCost(
            cost_usd=0.0025,
            pricing_status="known",
            pricing_source="provider_model",
        )

        assert cost.cost_usd == 0.0025
        assert cost.pricing_status == "known"
        assert cost.pricing_source == "provider_model"

    def test_computed_cost_unknown(self):
        """Test a computed cost with unknown pricing."""
        cost = ComputedCost(
            cost_usd=None,
            pricing_status="unknown",
            pricing_source=None,
        )

        assert cost.cost_usd is None
        assert cost.pricing_status == "unknown"


class TestUnifiedCostService:
    """Tests for UnifiedCostService."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        return db

    @pytest.fixture
    def service(self, mock_db):
        """Create a UnifiedCostService instance with mock DB."""
        return UnifiedCostService(mock_db)

    def test_service_initialization(self, mock_db):
        """Test service initialization."""
        service = UnifiedCostService(mock_db)
        assert service.db == mock_db

    def test_calculate_cost_llm_with_pricing(self, service, mock_db):
        """Test cost calculation for LLM with known pricing."""
        # Mock ProviderModel with pricing
        mock_model = MagicMock()
        mock_model.input_price_per_1m_tokens = Decimal("3.00")
        mock_model.output_price_per_1m_tokens = Decimal("15.00")
        mock_db.query.return_value.filter.return_value.first.return_value = mock_model

        record = UsageRecord(
            provider="anthropic",
            model_name="claude-3-5-sonnet",
            modality=MODALITY_LLM,
            ecosystem_id=1,
            input_tokens=1000,
            output_tokens=500,
        )

        result = service.calculate_cost(record)

        assert result.pricing_status == "known"
        assert result.cost_usd is not None
        # Cost = (1000/1M * 3.00) + (500/1M * 15.00) = 0.003 + 0.0075 = 0.0105
        assert abs(result.cost_usd - 0.0105) < 0.0001

    def test_calculate_cost_embedding_with_pricing(self, service, mock_db):
        """Test cost calculation for embeddings with known pricing."""
        mock_model = MagicMock()
        mock_model.input_price_per_1m_tokens = Decimal("0.02")
        mock_model.output_price_per_1m_tokens = Decimal("0.00")
        mock_db.query.return_value.filter.return_value.first.return_value = mock_model

        record = UsageRecord(
            provider="openai",
            model_name="text-embedding-3-small",
            modality=MODALITY_EMBEDDING,
            ecosystem_id=1,
            input_tokens=10000,
        )

        result = service.calculate_cost(record)

        assert result.pricing_status == "known"
        # Cost = 10000/1M * 0.02 = 0.0002
        assert abs(result.cost_usd - 0.0002) < 0.00001

    def test_image_generation_without_catalog_price_is_unknown(self, service, mock_db):
        """Image calls without catalog image pricing must stay visible as unknown risk."""
        mock_model = MagicMock()
        mock_model.image_output_price = None
        # The image-pricing resolver now ALSO accepts token-priced image
        # models (OpenRouter routes some image generators through the
        # standard text token pricing). MagicMock returns a truthy
        # MagicMock for every attribute by default, so we must explicitly
        # clear the token-pricing fall-throughs to test the
        # "no pricing at all → unknown" branch.
        mock_model.input_price_per_1m_tokens = None
        mock_model.output_price_per_1m_tokens = None
        mock_db.query.return_value.filter.return_value.first.return_value = mock_model

        record = UsageRecord(
            provider="image-provider",
            model_name="image-model",
            modality=MODALITY_IMAGE_GEN,
            ecosystem_id=1,
            image_count=2,
        )

        result = service.calculate_cost(record)

        assert result.pricing_status == "unknown"
        assert result.cost_usd is None
        assert result.pricing_source is None

    def test_image_generation_configured_estimate_is_explicit(self, service, mock_db, monkeypatch):
        """Configured estimates are allowed, but never hidden defaults."""
        mock_model = MagicMock()
        mock_model.image_output_price = None
        # See the comment on the sibling test — clear the token-pricing
        # fall-through so we hit the env-var configured-estimate branch.
        mock_model.input_price_per_1m_tokens = None
        mock_model.output_price_per_1m_tokens = None
        mock_db.query.return_value.filter.return_value.first.return_value = mock_model
        monkeypatch.setenv("LABORFORGE_IMAGE_COST_ESTIMATE_USD", "0.25")

        record = UsageRecord(
            provider="image-provider",
            model_name="image-model",
            modality=MODALITY_IMAGE_GEN,
            ecosystem_id=1,
            image_count=2,
        )

        result = service.calculate_cost(record)

        assert result.pricing_status == "estimated"
        assert result.cost_usd == pytest.approx(0.50)
        assert result.pricing_source == "configured_estimate"

    def test_canonical_summary_separates_known_estimated_unknown_and_gaps(self, service):
        """The canonical ledger summary exposes spend states and attribution gaps."""
        now = datetime.now(timezone.utc)

        def make_record(**kwargs):
            record = MagicMock(spec=UnifiedCostRecord)
            defaults = {
                "id": 1,
                "provider": "openrouter",
                "model_name": "test-model",
                "modality": MODALITY_LLM,
                "created_at": now,
                "cost_usd": Decimal("0"),
                "pricing_status": "known",
                "input_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "request_count": 1,
                "image_count": None,
                "characters": None,
                "duration_seconds": None,
                "reasoning_tokens": None,
                "cache_read_tokens": None,
                "cache_creation_tokens": None,
                "audio_tokens": None,
                "retry_tokens": None,
                "context_tokens": None,
                "message_id": None,
                "conversation_id": None,
                "workflow_execution_id": None,
                "skill_execution_id": None,
                "agent_id": None,
                "request_metadata": {},
            }
            defaults.update(kwargs)
            for key, value in defaults.items():
                setattr(record, key, value)
            return record

        records = [
            make_record(id=1, cost_usd=Decimal("0.10"), pricing_status="known", agent_id=1, input_tokens=10),
            make_record(id=2, cost_usd=Decimal("0.04"), pricing_status="estimated", workflow_execution_id=20),
            make_record(id=3, cost_usd=None, pricing_status="unknown", modality=MODALITY_IMAGE_GEN, image_count=2),
        ]

        class FakeQuery:
            def all(self):
                return records

        service._cost_query = lambda **_: FakeQuery()

        summary = service.summarize_canonical_costs(since=now - timedelta(hours=1))

        assert summary["known_cost_usd"] == pytest.approx(0.10)
        assert summary["estimated_cost_usd"] == pytest.approx(0.04)
        assert summary["tracked_cost_usd"] == pytest.approx(0.14)
        assert summary["unknown_cost_count"] == 1
        assert summary["unknown_units_by_type"]["image_gen.image_count"] == 2
        assert summary["attribution_gaps"]["unattributed_records"] == 1

    def test_cost_status_for_unknown_zero_record(self):
        """Unknown-priced records with zero/null cost are not treated as free."""
        record = MagicMock(spec=UnifiedCostRecord)
        record.pricing_status = "unknown"
        record.cost_usd = Decimal("0")

        assert cost_status_for_record(record) == "unknown"

    def test_provider_attempt_start_records_duplicate_count(self, service, mock_db):
        """Pre-call attempt rows expose duplicate idempotency before provider spend happens."""
        mock_db.query.return_value.filter.return_value.scalar.return_value = 2
        added = []
        mock_db.add.side_effect = lambda row: added.append(row)
        mock_db.flush.side_effect = lambda: setattr(added[0], "id", 123)

        attempt_id = service.record_provider_attempt_start(ProviderAttemptRecord(
            provider="openrouter",
            model_name="google/gemini",
            modality=MODALITY_LLM,
            ecosystem_id=1,
            operation="sync_chat",
            idempotency_key="same-logical-call",
            context_chars=4000,
            context_estimated_tokens=1000,
        ))

        assert attempt_id is not None
        assert added
        row = added[0]
        assert isinstance(row, ProviderCallAttempt)
        assert row.duplicate_seen_count == 2
        assert row.context_estimated_tokens == 1000
        assert row.status == "started"

    def test_duplicate_idempotency_does_not_inflate_tokens_or_cost(self, service, mock_db):
        """Repeated metering writes for the same logical LLM call must NOT
        sum tokens or cost into the existing row.

        Regression for the May 2026 metering-inflation incident: the dedup
        path treated every collision on the idempotency_key as "another real
        LLM call", which on a coarse key (``llm|provider|model|eco|op``)
        meant unrelated calls were summed into one row. Records were observed
        with ``duplicate_metering_attempt_count=178`` and input_tokens
        inflated 73x–190x over the actual provider-billed tokens, producing
        a ~50% over-report on aggregate spend.

        Correct behaviour: a duplicate detection bumps ``request_count`` +
        ``duplicate_metering_attempt_count`` only. Token / cost columns
        remain at the first writer's value.
        """
        existing = MagicMock(spec=UnifiedCostRecord)
        existing.id = 10
        existing.request_metadata = {"idempotency_key": "dup-key"}
        existing.input_tokens = 100
        existing.output_tokens = 10
        existing.total_tokens = 110
        existing.request_count = 1
        existing.cost_usd = Decimal("0.10")
        existing.reasoning_tokens = None
        existing.cache_read_tokens = None
        existing.cache_creation_tokens = None
        existing.audio_tokens = None
        existing.retry_tokens = None
        existing.context_tokens = None
        existing.characters = None
        existing.duration_seconds = None
        existing.image_count = None

        service._find_existing_record = lambda record: existing
        service.calculate_cost = lambda record: ComputedCost(
            cost_usd=0.05,
            pricing_status="known",
            pricing_source="provider_model",
            metadata={},
        )

        record_id = service.record_usage(UsageRecord(
            provider="openrouter",
            model_name="google/gemini",
            modality=MODALITY_LLM,
            ecosystem_id=1,
            input_tokens=50,
            output_tokens=5,
            idempotency_key="dup-key",
        ))

        assert record_id == 10
        # Counter bumped — bookkeeping signal that a duplicate landed.
        assert existing.request_count == 2
        assert existing.request_metadata["duplicate_metering_attempt_count"] == 1
        assert existing.request_metadata["duplicate_metering_accumulated"] is True
        # Token columns UNCHANGED — first writer's authoritative values.
        assert existing.input_tokens == 100, "duplicate write must not sum input tokens"
        assert existing.output_tokens == 10, "duplicate write must not sum output tokens"
        assert existing.total_tokens == 110, "duplicate write must not sum total tokens"
        # Cost UNCHANGED — first writer's authoritative value.
        assert existing.cost_usd == Decimal("0.10"), "duplicate write must not sum cost"

    def test_duplicate_metering_fills_missing_fields_only(self, service, mock_db):
        """If the first writer left a token column as None, a later duplicate
        write may fill it in — but only if the existing value is None. This
        is the defensive fallback for the litellm-callback-then-runtime-metered
        sequence where the callback wrote first with partial fields."""
        existing = MagicMock(spec=UnifiedCostRecord)
        existing.id = 11
        existing.request_metadata = {"idempotency_key": "dup-key"}
        # First writer left input_tokens populated but reasoning_tokens None.
        existing.input_tokens = 100
        existing.output_tokens = 10
        existing.total_tokens = 110
        existing.request_count = 1
        existing.cost_usd = Decimal("0.10")
        existing.reasoning_tokens = None  # ← only column the second writer can fill
        existing.cache_read_tokens = None
        existing.cache_creation_tokens = None
        existing.audio_tokens = None
        existing.retry_tokens = None
        existing.context_tokens = None
        existing.characters = None
        existing.duration_seconds = None
        existing.image_count = None

        service._find_existing_record = lambda record: existing
        service.calculate_cost = lambda record: ComputedCost(
            cost_usd=0.05,
            pricing_status="known",
            pricing_source="provider_model",
            metadata={},
        )

        service.record_usage(UsageRecord(
            provider="openrouter",
            model_name="google/gemini",
            modality=MODALITY_LLM,
            ecosystem_id=1,
            input_tokens=50,
            output_tokens=5,
            reasoning_tokens=42,
            idempotency_key="dup-key",
        ))

        # Existing populated fields remain at first-writer values.
        assert existing.input_tokens == 100
        assert existing.cost_usd == Decimal("0.10")
        # Previously-None field gets filled in.
        assert existing.reasoning_tokens == 42

    def test_calculate_cost_tts_with_pricing(self, service, mock_db):
        """Test cost calculation for TTS with known pricing."""
        mock_model = MagicMock()
        mock_model.audio_output_price_per_minute = Decimal("0.30")
        mock_db.query.return_value.filter.return_value.first.return_value = mock_model

        record = UsageRecord(
            provider="elevenlabs",
            model_name="eleven_multilingual_v2",
            modality=MODALITY_TTS,
            ecosystem_id=1,
            duration_seconds=120.0,  # 2 minutes
        )

        result = service.calculate_cost(record)

        assert result.pricing_status == "known"
        # Cost = 2 minutes * 0.30 = 0.60
        assert abs(result.cost_usd - 0.60) < 0.001

    def test_calculate_cost_image_gen_with_pricing(self, service, mock_db):
        """Test cost calculation for image generation with known pricing."""
        mock_model = MagicMock()
        mock_model.image_output_price = Decimal("0.04")
        mock_db.query.return_value.filter.return_value.first.return_value = mock_model

        record = UsageRecord(
            provider="openai",
            model_name="dall-e-3",
            modality=MODALITY_IMAGE_GEN,
            ecosystem_id=1,
            image_count=3,
        )

        result = service.calculate_cost(record)

        assert result.pricing_status == "known"
        # Cost = 3 * 0.04 = 0.12
        assert abs(result.cost_usd - 0.12) < 0.001

    def test_calculate_cost_image_gen_token_priced_is_nonzero(self, service, mock_db):
        """Token-priced image models must price off response token counts, not $0.

        Regression for the image_gen=$0.00 under-report: OpenRouter routes
        gemini-image / flux through the per-token usage block, so
        get_modality_pricing returns a token dict
        (input_per_1m/output_per_1m, pricing_unit='token') with NO per_image
        key. The old image branch only read pricing['per_image'] and computed
        count * 0 = $0.00 stamped 'known'. Image generation is never free.
        """
        mock_model = MagicMock()
        # No per-image price → resolver falls through to token pricing.
        mock_model.image_output_price = None
        mock_model.input_price_per_1m_tokens = Decimal("0.50")   # gemini-image input
        mock_model.output_price_per_1m_tokens = Decimal("3.00")  # gemini-image output
        mock_db.query.return_value.filter.return_value.first.return_value = mock_model

        record = UsageRecord(
            provider="openrouter",
            model_name="google/gemini-3.1-flash-image-preview",
            modality=MODALITY_IMAGE_GEN,
            ecosystem_id=1,
            image_count=1,
            input_tokens=1000,
            output_tokens=2000,
        )

        result = service.calculate_cost(record)

        # (1000/1M * 0.50) + (2000/1M * 3.00) = 0.0005 + 0.006 = 0.0065
        assert result.cost_usd is not None
        assert result.cost_usd > 0
        assert result.cost_usd == pytest.approx(0.0065, rel=1e-3)
        assert result.pricing_status == "known"
        assert result.pricing_source == "provider_model"
        assert result.metadata["pricing_mode"] == "token"

    def test_calculate_cost_image_gen_provider_reported_is_nonzero(self, service, mock_db):
        """When the OpenRouter image response carries a cost, it's authoritative."""
        # No catalog row needed — provider-reported cost wins.
        mock_db.query.return_value.filter.return_value.first.return_value = None

        record = UsageRecord(
            provider="openrouter",
            model_name="google/gemini-3.1-flash-image-preview",
            modality=MODALITY_IMAGE_GEN,
            ecosystem_id=1,
            image_count=1,
            provider_reported_cost_usd=0.0039,
        )

        result = service.calculate_cost(record)

        assert result.cost_usd == pytest.approx(0.0039)
        assert result.cost_usd > 0
        assert result.pricing_status == "known"
        assert result.pricing_source == "provider_reported"

    def test_calculate_cost_embedding_per_1m_is_nonzero(self, service, mock_db):
        """Embeddings priced per-1M input tokens produce a non-zero cost.

        Mirrors the platform's default vector model (qwen3-embedding-8b). The
        rate itself is sourced from the live OpenRouter sync / catalog, not
        hardcoded here — this only asserts the modality math is non-zero.
        """
        mock_model = MagicMock()
        mock_model.input_price_per_1m_tokens = Decimal("0.05")
        mock_model.output_price_per_1m_tokens = Decimal("0.00")
        # Clear cache fall-throughs (MagicMock attrs default truthy).
        mock_model.cache_read_input_price_per_1m_tokens = None
        mock_model.cache_write_input_price_per_1m_tokens = None
        mock_db.query.return_value.filter.return_value.first.return_value = mock_model

        record = UsageRecord(
            provider="openrouter",
            model_name="qwen/qwen3-embedding-8b",
            modality=MODALITY_EMBEDDING,
            ecosystem_id=1,
            input_tokens=100_000,
        )

        result = service.calculate_cost(record)

        # 100000/1M * 0.05 = 0.005
        assert result.cost_usd is not None
        assert result.cost_usd > 0
        assert result.cost_usd == pytest.approx(0.005, rel=1e-6)
        assert result.pricing_status == "known"

    def test_calculate_cost_no_pricing(self, service, mock_db):
        """Test cost calculation when pricing is not available."""
        mock_db.query.return_value.filter.return_value.first.return_value = None

        record = UsageRecord(
            provider="unknown_provider",
            model_name="unknown_model",
            modality=MODALITY_LLM,
            ecosystem_id=1,
            input_tokens=1000,
            output_tokens=500,
        )

        result = service.calculate_cost(record)

        assert result.pricing_status == "unknown"
        assert result.cost_usd is None

    def test_record_usage_success(self, service, mock_db):
        """Test successful usage recording."""
        # Mock no pricing
        mock_db.query.return_value.filter.return_value.first.return_value = None

        record = UsageRecord(
            provider="openai",
            model_name="text-embedding-3-small",
            modality=MODALITY_EMBEDDING,
            ecosystem_id=1,
            input_tokens=500,
        )

        # Mock the add and flush
        mock_db.add = MagicMock()
        mock_db.flush = MagicMock()

        # Mock the created record with an ID
        def set_id(obj):
            obj.id = 123

        mock_db.add.side_effect = set_id

        result = service.record_usage(record)

        # Verify add was called
        mock_db.add.assert_called_once()
        mock_db.flush.assert_called_once()

    def test_record_usage_with_metadata(self, service, mock_db):
        """Test recording usage with request metadata."""
        mock_db.query.return_value.filter.return_value.first.return_value = None
        mock_db.add = MagicMock()
        mock_db.flush = MagicMock()

        record = UsageRecord(
            provider="openai",
            model_name="gpt-4o",
            modality=MODALITY_LLM,
            ecosystem_id=1,
            input_tokens=1000,
            output_tokens=500,
            request_metadata={"source": "chat", "session_id": "abc123"},
        )

        service.record_usage(record)

        # Verify the record was added with metadata
        call_args = mock_db.add.call_args
        db_record = call_args[0][0]
        assert db_record.request_metadata["source"] == "chat"
        assert db_record.request_metadata["session_id"] == "abc123"
        assert db_record.request_metadata["authoritative_source"] == "runtime_metered"

    def test_calculate_cost_marks_hidden_tokens_estimated(self, service, mock_db):
        """Hidden token classes should be preserved and priced explicitly.

        This test exercises the *fallback* path where the catalog has no
        cache-tier pricing — cache_read_tokens land in the estimated
        bucket alongside reasoning/retry. The cache-aware path is
        covered by ``test_calculate_cost_routes_cache_tokens_to_cache_rate``.
        """
        mock_model = MagicMock()
        mock_model.input_price_per_1m_tokens = Decimal("2.00")
        mock_model.output_price_per_1m_tokens = Decimal("8.00")
        # Explicitly None so getattr() in get_modality_pricing returns
        # None and the fallback path engages. MagicMock attributes default
        # to MagicMock instances, which would otherwise look truthy.
        mock_model.cache_read_input_price_per_1m_tokens = None
        mock_model.cache_write_input_price_per_1m_tokens = None
        mock_db.query.return_value.filter.return_value.first.return_value = mock_model

        record = UsageRecord(
            provider="openrouter",
            model_name="google/gemini-2.5-flash",
            modality=MODALITY_LLM,
            ecosystem_id=1,
            input_tokens=1000,
            output_tokens=500,
            reasoning_tokens=250,
            cache_read_tokens=100,
            retry_tokens=50,
        )

        result = service.calculate_cost(record)

        assert result.pricing_status == "estimated"
        assert result.cost_usd is not None
        assert result.metadata["billable_input_tokens"] == 1400
        assert result.metadata["estimated_components"]["reasoning_tokens"]["tokens"] == 250
        assert result.metadata["estimated_components"]["cache_read_tokens"]["tokens"] == 100
        assert result.metadata["estimated_components"]["retry_tokens"]["tokens"] == 50
        # Cache-tier bucket is empty in the fallback path
        assert result.metadata["cache_tier_components"] == {}
        assert result.metadata["cache_billed_cost"] == 0.0

    def test_calculate_cost_routes_cache_tokens_to_cache_rate(self, service, mock_db):
        """Cache-tier billing: cache_read_tokens go to the cache-read rate.

        DeepSeek V4-Pro is the motivating case: cache-hit input is
        $0.0145/1M (list) — 120x cheaper than the $1.74/1M cache-miss
        rate. Without this routing, a prompt-cached agent's reported
        cost is 120x too high on its cache_read_tokens.
        """
        mock_model = MagicMock()
        mock_model.input_price_per_1m_tokens = Decimal("1.74")  # V4-Pro list cache-miss
        mock_model.output_price_per_1m_tokens = Decimal("3.48")  # V4-Pro list output
        mock_model.cache_read_input_price_per_1m_tokens = Decimal("0.0145")  # V4-Pro cache-hit
        mock_model.cache_write_input_price_per_1m_tokens = None  # DeepSeek has no write surcharge
        mock_db.query.return_value.filter.return_value.first.return_value = mock_model

        record = UsageRecord(
            provider="deepseek",
            model_name="deepseek-v4-pro",
            modality=MODALITY_LLM,
            ecosystem_id=1,
            input_tokens=1000,     # cache-miss
            output_tokens=500,
            cache_read_tokens=10000,  # cache-hit
        )

        result = service.calculate_cost(record)

        # Cost breakdown:
        #   cache-miss input: 1000 / 1_000_000 * 1.74      = 0.00174
        #   output:            500 / 1_000_000 * 3.48      = 0.00174
        #   cache-hit input:  10000 / 1_000_000 * 0.0145   = 0.000145
        #   total ≈ 0.003625
        # Compare to the OLD fallback behavior which would have billed:
        #   (1000+10000) / 1_000_000 * 1.74 + 0.00174 = 0.02088
        #   → 5.7x over-billing on this turn.
        assert result.pricing_status == "known"  # not "estimated" — cache rate is known
        assert result.cost_usd == pytest.approx(0.003625, rel=1e-3)
        # Cache tokens are NOT in estimated_components
        assert "cache_read_tokens" not in result.metadata["estimated_components"]
        # They ARE in cache_tier_components with the cache rate
        assert "cache_read_tokens" in result.metadata["cache_tier_components"]
        assert result.metadata["cache_tier_components"]["cache_read_tokens"]["tokens"] == 10000
        assert result.metadata["cache_tier_components"]["cache_read_tokens"]["pricing_mode"] == "cache_read_rate"
        assert result.metadata["cache_billed_cost"] == pytest.approx(0.000145, rel=1e-3)

    def test_calculate_cost_routes_cache_write_to_write_rate(self, service, mock_db):
        """Anthropic-style: cache_creation_tokens billed at the write rate."""
        mock_model = MagicMock()
        mock_model.input_price_per_1m_tokens = Decimal("3.00")    # base input
        mock_model.output_price_per_1m_tokens = Decimal("15.00")  # base output
        mock_model.cache_read_input_price_per_1m_tokens = Decimal("0.30")   # 10% read discount
        mock_model.cache_write_input_price_per_1m_tokens = Decimal("3.75")  # 125% write surcharge
        mock_db.query.return_value.filter.return_value.first.return_value = mock_model

        record = UsageRecord(
            provider="anthropic",
            model_name="claude-opus-5",
            modality=MODALITY_LLM,
            ecosystem_id=1,
            input_tokens=500,
            output_tokens=200,
            cache_read_tokens=2000,
            cache_creation_tokens=1000,
        )

        result = service.calculate_cost(record)

        # Cost breakdown:
        #   base input:    500 / 1M * 3.00 = 0.0015
        #   output:        200 / 1M * 15.0 = 0.003
        #   cache read:   2000 / 1M * 0.30 = 0.0006
        #   cache write:  1000 / 1M * 3.75 = 0.00375
        #   total = 0.00885
        assert result.cost_usd == pytest.approx(0.00885, rel=1e-3)
        assert result.pricing_status == "known"
        assert result.metadata["cache_tier_components"]["cache_read_tokens"]["pricing_mode"] == "cache_read_rate"
        assert result.metadata["cache_tier_components"]["cache_creation_tokens"]["pricing_mode"] == "cache_write_rate"

    def test_calculate_cost_falls_back_when_only_read_rate_known(self, service, mock_db):
        """Mixed-knowledge case: cache-read rate is set, cache-write isn't.

        Realistic for providers where we've ingested the read rate (it's
        the more common one publicized) but not the write rate. The read
        tokens should route to the read rate; the creation tokens should
        fall back to the input rate with pricing_status='estimated'.
        """
        mock_model = MagicMock()
        mock_model.input_price_per_1m_tokens = Decimal("3.00")
        mock_model.output_price_per_1m_tokens = Decimal("15.00")
        mock_model.cache_read_input_price_per_1m_tokens = Decimal("0.30")
        mock_model.cache_write_input_price_per_1m_tokens = None  # unknown
        mock_db.query.return_value.filter.return_value.first.return_value = mock_model

        record = UsageRecord(
            provider="anthropic",
            model_name="claude-opus-5",
            modality=MODALITY_LLM,
            ecosystem_id=1,
            input_tokens=500,
            output_tokens=200,
            cache_read_tokens=2000,
            cache_creation_tokens=1000,
        )

        result = service.calculate_cost(record)

        # cache_creation_tokens falls into estimated_components, so status is estimated
        assert result.pricing_status == "estimated"
        assert "cache_creation_tokens" in result.metadata["estimated_components"]
        assert "cache_read_tokens" not in result.metadata["estimated_components"]
        assert "cache_read_tokens" in result.metadata["cache_tier_components"]

    def test_record_usage_updates_existing_message_record(self, service, mock_db):
        """A message-linked runtime write should upsert instead of duplicating.

        Two queries fan out from this code path: ``_find_existing_record``
        looks up the existing UnifiedCostRecord for the message_id, and
        ``calculate_cost`` looks up the ProviderModel for pricing. Using
        ``mock_db.query().filter().first()`` to wire BOTH lookups to the
        same return value made the pricing query return a
        UnifiedCostRecord mock that didn't have ``input_price_per_1m_tokens``,
        so calculate_cost crashed and the whole upsert returned None.

        Patch ``_find_existing_record`` directly to bypass that
        conflation and exercise the actual update path.
        """
        existing = MagicMock(spec=UnifiedCostRecord)
        existing.id = 77
        existing.request_metadata = {"authoritative_source": "runtime_metered"}
        # The duplicate-accumulate path reads the token columns to
        # add the incoming row's tokens on top, then asserts the result.
        # Pre-populate as None so the helper's `(current or 0) + (incoming or 0)`
        # falls through to the incoming-only branch.
        existing.input_tokens = None
        existing.output_tokens = None
        existing.total_tokens = None
        existing.characters = None
        existing.duration_seconds = None
        existing.image_count = None
        existing.request_count = 1
        existing.reasoning_tokens = None
        existing.cache_read_tokens = None
        existing.cache_creation_tokens = None
        existing.audio_tokens = None
        existing.retry_tokens = None
        existing.context_tokens = None
        existing.cost_usd = None

        # Patch the lookup directly so we don't conflate it with the
        # ProviderModel pricing query (which goes through the same
        # mock_db.query().filter().first() chain).
        service._find_existing_record = lambda record: existing
        # No catalog row → pricing comes back unknown but the upsert
        # still runs. This is the realistic shape for "ad-hoc test
        # model with no ProviderModel entry."
        mock_db.query.return_value.filter.return_value.first.return_value = None
        mock_db.flush = MagicMock()

        record = UsageRecord(
            provider="openrouter",
            model_name="google/gemini-2.5-flash",
            modality=MODALITY_LLM,
            ecosystem_id=1,
            input_tokens=120,
            output_tokens=40,
            message_id=999,
        )

        result = service.record_usage(record)

        assert result == 77
        mock_db.add.assert_not_called()
        mock_db.flush.assert_called_once()
        assert existing.input_tokens == 120
        assert existing.output_tokens == 40
        assert existing.message_id == 999

    def test_record_usage_updates_existing_idempotency_key(self, service, mock_db):
        """Non-message runtime writes should dedupe on idempotency key."""
        existing = MagicMock(spec=UnifiedCostRecord)
        existing.id = 88
        existing.request_metadata = {"idempotency_key": "same-key"}
        filtered_query = MagicMock()
        filtered_query.order_by.return_value.limit.return_value.all.return_value = [existing]
        mock_db.query.return_value.filter.return_value = filtered_query
        mock_db.flush = MagicMock()

        record = UsageRecord(
            provider="openrouter",
            model_name="google/gemini-2.5-flash",
            modality=MODALITY_LLM,
            ecosystem_id=1,
            input_tokens=60,
            output_tokens=20,
            idempotency_key="same-key",
        )

        result = service.record_usage(record)

        assert result == 88
        mock_db.add.assert_not_called()
        mock_db.flush.assert_called_once()
        assert existing.request_metadata["idempotency_key"] == "same-key"

    def test_record_usage_persists_platform_agent_attribution(self, service, mock_db):
        """Platform-agent attribution should survive persistence."""
        mock_db.query.return_value.filter.return_value.first.return_value = None
        mock_db.add = MagicMock()
        mock_db.flush = MagicMock()

        record = UsageRecord(
            provider="openrouter",
            model_name="google/gemini-2.5-flash",
            modality=MODALITY_LLM,
            ecosystem_id=1,
            input_tokens=80,
            output_tokens=20,
            agent_id=42,
            initiating_ecosystem_id=7,
            is_platform_agent_call=True,
        )

        service.record_usage(record)

        db_record = mock_db.add.call_args[0][0]
        assert db_record.agent_id == 42
        assert db_record.initiating_ecosystem_id == 7
        assert db_record.is_platform_agent_call is True

    # ------------------------------------------------------------------
    # Attribution bridge: `operation` → `task_id` / `task_execution_id`
    #
    # Mirrors the litellm_cost_callback bridge so runtime-metered writes
    # (embeddings, image gen, anything that routes through
    # `_record_metered_usage` → `record_usage`) produce a row that the
    # integrity check's `_record_has_primary_attribution()` will accept.
    # Before this bridge, 143 memory_save embedding rows in a 24h window
    # tripped cost.attribution_quality even though every call set
    # `operation="memory_save"` on request_metadata.
    # ------------------------------------------------------------------
    def test_record_usage_bridges_operation_to_task_id(self, service, mock_db):
        """An `operation` tag should land as `task_id` for attribution."""
        mock_db.query.return_value.filter.return_value.first.return_value = None
        mock_db.add = MagicMock()
        mock_db.flush = MagicMock()

        record = UsageRecord(
            provider="openrouter",
            model_name="qwen/qwen3-embedding-8b",
            modality=MODALITY_EMBEDDING,
            ecosystem_id=1,
            input_tokens=87,
            request_metadata={"operation": "memory_save"},
        )

        service.record_usage(record)

        db_record = mock_db.add.call_args[0][0]
        assert db_record.request_metadata["operation"] == "memory_save"
        # The bridge sets top-level task_id from operation when missing.
        assert db_record.request_metadata["task_id"] == "memory_save"
        # And populates the primary_attribution block so the integrity
        # check's `metadata.task_execution_id` predicate accepts the row.
        assert db_record.request_metadata["primary_attribution_present"] is True
        assert (
            db_record.request_metadata["primary_attribution"]["task_execution_id"]
            == "memory_save"
        )

    def test_record_usage_operation_only_passes_attribution_check(self, service, mock_db):
        """An operation-tagged row with no agent/conversation must still attribute."""
        mock_db.query.return_value.filter.return_value.first.return_value = None
        mock_db.add = MagicMock()
        mock_db.flush = MagicMock()

        record = UsageRecord(
            provider="openrouter",
            model_name="qwen/qwen3-embedding-8b",
            modality=MODALITY_EMBEDDING,
            ecosystem_id=1,
            input_tokens=12,
            # No agent_id / conversation_id / workflow / skill / message.
            request_metadata={"operation": "ontology.extraction"},
        )

        service.record_usage(record)

        db_record = mock_db.add.call_args[0][0]
        # Reproduces the integrity-check predicate
        # (UnifiedCostService._record_has_primary_attribution) locally.
        meta = db_record.request_metadata
        attributed = bool(
            meta.get("primary_attribution_present")
            or meta.get("task_execution_id")
            or meta.get("task_id")
            or meta.get("celery_task_id")
        )
        assert attributed, (
            "operation-tagged embedding row should pass the attribution-quality check"
        )

    def test_record_usage_does_not_overwrite_explicit_task_id(self, service, mock_db):
        """If the caller already set `task_id`, the operation bridge must not stomp it."""
        mock_db.query.return_value.filter.return_value.first.return_value = None
        mock_db.add = MagicMock()
        mock_db.flush = MagicMock()

        record = UsageRecord(
            provider="openrouter",
            model_name="qwen/qwen3-embedding-8b",
            modality=MODALITY_EMBEDDING,
            ecosystem_id=1,
            input_tokens=42,
            request_metadata={
                "operation": "memory_save",
                # Caller already populated task_id with a more specific value
                "task_id": "celery:bg-backfill-2026-05-21",
            },
        )

        service.record_usage(record)

        db_record = mock_db.add.call_args[0][0]
        assert db_record.request_metadata["task_id"] == "celery:bg-backfill-2026-05-21"
        # operation is still preserved for per-surface cost analytics
        assert db_record.request_metadata["operation"] == "memory_save"

    def test_update_existing_record_preserves_agent_id_against_none(self, service, mock_db):
        """A later write with `agent_id=None` must NOT wipe an existing attribution.

        This protects the 'litellm callback wrote first with full attribution,
        runtime metered second with no columns' race that was zeroing out
        agent_id mid-call during the May 2026 audit.
        """
        existing = MagicMock(spec=UnifiedCostRecord)
        existing.id = 501
        existing.request_metadata = {
            "authoritative_source": "litellm_callback",
            "operation": "memory_save",
        }
        existing.agent_id = 99
        existing.conversation_id = 12
        existing.workflow_execution_id = 7
        existing.message_id = 33
        existing.skill_execution_id = None
        existing.initiating_ecosystem_id = 1
        existing.is_platform_agent_call = False
        # Token columns required by the update path
        existing.input_tokens = 100
        existing.output_tokens = 0
        existing.total_tokens = 100
        existing.request_count = 1
        existing.reasoning_tokens = None
        existing.cache_read_tokens = None
        existing.cache_creation_tokens = None
        existing.audio_tokens = None
        existing.retry_tokens = None
        existing.context_tokens = None
        existing.characters = None
        existing.duration_seconds = None
        existing.image_count = None
        existing.cost_usd = Decimal("0.0001")

        service._find_existing_record = lambda record: existing
        service.calculate_cost = lambda record: ComputedCost(
            cost_usd=0.0,
            pricing_status="known",
            pricing_source="provider_model",
            metadata={},
        )

        record_id = service.record_usage(UsageRecord(
            provider="openrouter",
            model_name="qwen/qwen3-embedding-8b",
            modality=MODALITY_EMBEDDING,
            ecosystem_id=1,
            input_tokens=20,
            # All attribution columns explicitly None — simulates the
            # runtime-metered write that follows a fully-attributed
            # litellm-callback write.
            agent_id=None,
            conversation_id=None,
            workflow_execution_id=None,
            message_id=None,
            skill_execution_id=None,
            idempotency_key="dup-key",
        ))

        assert record_id == 501
        # Attribution from the FIRST (existing) write must survive.
        assert existing.agent_id == 99
        assert existing.conversation_id == 12
        assert existing.workflow_execution_id == 7
        assert existing.message_id == 33

    def test_update_existing_record_overlays_non_none_attribution(self, service, mock_db):
        """When the later write DOES have attribution, it should win."""
        existing = MagicMock(spec=UnifiedCostRecord)
        existing.id = 502
        existing.request_metadata = {"authoritative_source": "litellm_callback"}
        existing.agent_id = None
        existing.conversation_id = None
        existing.workflow_execution_id = None
        existing.message_id = None
        existing.skill_execution_id = None
        existing.initiating_ecosystem_id = None
        existing.is_platform_agent_call = False
        existing.input_tokens = 50
        existing.output_tokens = 0
        existing.total_tokens = 50
        existing.request_count = 1
        existing.reasoning_tokens = None
        existing.cache_read_tokens = None
        existing.cache_creation_tokens = None
        existing.audio_tokens = None
        existing.retry_tokens = None
        existing.context_tokens = None
        existing.characters = None
        existing.duration_seconds = None
        existing.image_count = None
        existing.cost_usd = None

        service._find_existing_record = lambda record: existing
        service.calculate_cost = lambda record: ComputedCost(
            cost_usd=0.0,
            pricing_status="known",
            pricing_source="provider_model",
            metadata={},
        )

        service.record_usage(UsageRecord(
            provider="openrouter",
            model_name="qwen/qwen3-embedding-8b",
            modality=MODALITY_EMBEDDING,
            ecosystem_id=1,
            input_tokens=20,
            agent_id=77,
            conversation_id=44,
            idempotency_key="dup-key",
        ))

        # When existing is None and incoming has a value, the incoming wins.
        assert existing.agent_id == 77
        assert existing.conversation_id == 44

    def test_update_existing_record_bridges_operation_to_task_id(self, service, mock_db):
        """The duplicate-metering path should ALSO bridge operation → task_id."""
        existing = MagicMock(spec=UnifiedCostRecord)
        existing.id = 503
        existing.request_metadata = {"authoritative_source": "litellm_callback"}
        existing.agent_id = None
        existing.conversation_id = None
        existing.workflow_execution_id = None
        existing.message_id = None
        existing.skill_execution_id = None
        existing.initiating_ecosystem_id = None
        existing.is_platform_agent_call = False
        existing.input_tokens = 10
        existing.output_tokens = 0
        existing.total_tokens = 10
        existing.request_count = 1
        existing.reasoning_tokens = None
        existing.cache_read_tokens = None
        existing.cache_creation_tokens = None
        existing.audio_tokens = None
        existing.retry_tokens = None
        existing.context_tokens = None
        existing.characters = None
        existing.duration_seconds = None
        existing.image_count = None
        existing.cost_usd = None

        service._find_existing_record = lambda record: existing
        service.calculate_cost = lambda record: ComputedCost(
            cost_usd=0.0,
            pricing_status="known",
            pricing_source="provider_model",
            metadata={},
        )

        service.record_usage(UsageRecord(
            provider="openrouter",
            model_name="qwen/qwen3-embedding-8b",
            modality=MODALITY_EMBEDDING,
            ecosystem_id=1,
            input_tokens=5,
            request_metadata={"operation": "memory_save"},
            idempotency_key="dup-key",
        ))

        assert existing.request_metadata["task_id"] == "memory_save"
        assert existing.request_metadata["operation"] == "memory_save"

    def test_get_modality_pricing_llm(self, service, mock_db):
        """Test getting pricing for LLM modality."""
        mock_model = MagicMock()
        mock_model.input_price_per_1m_tokens = Decimal("3.00")
        mock_model.output_price_per_1m_tokens = Decimal("15.00")
        mock_db.query.return_value.filter.return_value.first.return_value = mock_model

        result = service.get_modality_pricing("anthropic", "claude-3-5-sonnet", MODALITY_LLM)

        assert result is not None
        assert result["input_per_1m"] == 3.00
        assert result["output_per_1m"] == 15.00

    def test_get_modality_pricing_tts(self, service, mock_db):
        """Test getting pricing for TTS modality."""
        mock_model = MagicMock()
        mock_model.audio_output_price_per_minute = Decimal("0.30")
        mock_db.query.return_value.filter.return_value.first.return_value = mock_model

        result = service.get_modality_pricing("elevenlabs", "eleven_multilingual_v2", MODALITY_TTS)

        assert result is not None
        assert result["per_minute"] == 0.30

    def test_get_modality_pricing_not_found(self, service, mock_db):
        """Test getting pricing when model not found."""
        mock_db.query.return_value.filter.return_value.first.return_value = None

        result = service.get_modality_pricing("unknown", "unknown", MODALITY_LLM)

        assert result is None


class TestGetUsageCallback:
    """Tests for the get_usage_callback factory function."""

    def test_callback_creation(self):
        """Test creating a usage callback."""
        mock_db = MagicMock()
        callback = get_usage_callback(
            db=mock_db,
            ecosystem_id=1,
            agent_id=5,
            conversation_id=100,
        )

        assert callable(callback)

    def test_callback_injects_attribution(self):
        """Test that callback injects attribution when not set."""
        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = None
        mock_db.add = MagicMock()
        mock_db.flush = MagicMock()

        callback = get_usage_callback(
            db=mock_db,
            ecosystem_id=1,
            agent_id=5,
            conversation_id=100,
        )

        record = UsageRecord(
            provider="openai",
            model_name="text-embedding-3-small",
            modality=MODALITY_EMBEDDING,
            ecosystem_id=1,
            input_tokens=500,
        )

        callback(record)

        # The callback should have injected agent_id and conversation_id
        assert record.agent_id == 5
        assert record.conversation_id == 100


class TestAllModalities:
    """Tests for modality constants."""

    def test_all_modalities_list(self):
        """Test that ALL_MODALITIES contains expected values."""
        assert MODALITY_LLM in ALL_MODALITIES
        assert MODALITY_EMBEDDING in ALL_MODALITIES
        assert MODALITY_TTS in ALL_MODALITIES
        assert MODALITY_STT in ALL_MODALITIES
        assert MODALITY_IMAGE_GEN in ALL_MODALITIES
        assert MODALITY_IMAGE_ANALYSIS in ALL_MODALITIES
        assert MODALITY_VIDEO_GEN in ALL_MODALITIES
        assert len(ALL_MODALITIES) == 7

    def test_modality_values(self):
        """Test modality string values."""
        assert MODALITY_LLM == "llm"
        assert MODALITY_EMBEDDING == "embedding"
        assert MODALITY_TTS == "tts"
        assert MODALITY_STT == "stt"
        assert MODALITY_IMAGE_GEN == "image_gen"
        assert MODALITY_IMAGE_ANALYSIS == "image_analysis"
        assert MODALITY_VIDEO_GEN == "video_gen"


class TestProviderReportedClobberGuard:
    """Once a row carries provider-reported cost (from the generation-API
    reconcile or in-band usage.cost), a later duplicate metering of the same
    call must not downgrade it back to a local-catalog estimate."""

    def _existing_provider_reported(self):
        return UnifiedCostRecord(
            provider="openrouter",
            model_name="deepseek/deepseek-v4-flash",
            modality=MODALITY_LLM,
            ecosystem_id=1,
            input_tokens=5,
            output_tokens=1,
            cost_usd=Decimal("0.0042"),
            pricing_status="known",
            pricing_source="provider_reported",
            request_metadata={
                "generation_id": "gen-abc123",
                "idempotency_key": "call-1",
                "provider_reported": {"source": "openrouter_generation_api", "total_cost": 0.0042},
            },
        )

    def _estimate_duplicate(self):
        return UsageRecord(
            provider="openrouter", model_name="deepseek/deepseek-v4-flash",
            modality=MODALITY_LLM, ecosystem_id=1, input_tokens=5, output_tokens=1,
            idempotency_key="call-1", request_metadata={},  # no generation_id
        )

    def test_duplicate_metering_does_not_downgrade_provider_reported(self):
        svc = UnifiedCostService(MagicMock())
        existing = self._existing_provider_reported()
        estimate = ComputedCost(cost_usd=0.00001, pricing_status="estimated", pricing_source="provider_model")
        with patch.object(svc, "calculate_cost", return_value=estimate):
            svc._update_existing_record(existing, self._estimate_duplicate(), accumulate_duplicate=True)
        assert existing.pricing_source == "provider_reported"
        assert existing.pricing_status == "known"
        assert float(existing.cost_usd) == 0.0042
        # generation id survives the merge so the reconcile breadcrumb is intact
        assert existing.request_metadata["generation_id"] == "gen-abc123"

    def test_non_accumulate_update_does_not_null_provider_reported_cost(self):
        # The else branch overwrites cost_usd unconditionally; the guard must
        # keep an authoritative cost from being replaced by an estimate (or None).
        svc = UnifiedCostService(MagicMock())
        existing = self._existing_provider_reported()
        unknown = ComputedCost(cost_usd=None, pricing_status="unknown", pricing_source=None)
        with patch.object(svc, "calculate_cost", return_value=unknown):
            svc._update_existing_record(existing, self._estimate_duplicate(), accumulate_duplicate=False)
        assert existing.pricing_source == "provider_reported"
        assert float(existing.cost_usd) == 0.0042

    def test_incoming_provider_reported_label_still_applies(self):
        # A fresh provider-reported computation is allowed to (re)assert the
        # authoritative label — the guard only blocks downgrades.
        svc = UnifiedCostService(MagicMock())
        existing = self._existing_provider_reported()
        existing.pricing_source = "provider_model"  # start as an estimate
        existing.pricing_status = "estimated"
        authoritative = ComputedCost(cost_usd=0.009, pricing_status="known", pricing_source="provider_reported")
        with patch.object(svc, "calculate_cost", return_value=authoritative):
            svc._update_existing_record(existing, self._estimate_duplicate(), accumulate_duplicate=False)
        assert existing.pricing_source == "provider_reported"
        assert float(existing.cost_usd) == 0.009
