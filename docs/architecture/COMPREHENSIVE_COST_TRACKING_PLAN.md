# Comprehensive Cost Tracking Architecture

## Executive Summary

LaborForge has partial cost tracking for LLM chat operations but lacks tracking for embeddings, voice, images, and other modalities. The `ProviderModel` table already has pricing fields for all modalities - the gaps are in **usage capture** and **cost computation**.

This document outlines a unified cost tracking architecture that:
1. Uses existing provider patterns
2. Captures usage at the provider layer (not endpoint layer)
3. Supports multiple providers per modality
4. Enables automated reconciliation via scheduled tasks

---

## Current State

### What's Tracked (Working)

| Source | Usage Capture | Cost Calculation | Persistence |
|--------|---------------|------------------|-------------|
| LLM Chat | `response.usage` in LiteLLM | `PricingManager.calculate_cost()` | `Message` + `LLMCostRecord` |
| Search | Explicit in API call | `SearchCost.cost` field | `SearchCost` table |
| Video Gen | Explicit in API call | `VideoGenerationCost.cost` field | `VideoGenerationCost` table |
| Workflows | Aggregated from LLM | `llm_cost_service.aggregate_workflow_execution_costs()` | `WorkflowExecution.total_cost_usd` |

### What's NOT Tracked (Gaps)

| Source | Usage Available? | Pricing Available? | Gap |
|--------|------------------|-------------------|-----|
| **Embeddings** | Yes (tokens in some providers) | Yes (`ProviderModel`) | No capture code |
| **TTS/Voice** | Yes (character count, duration) | Yes (`audio_output_price_per_minute`) | No capture code |
| **STT/Transcription** | Yes (audio duration) | Yes (`audio_input_price_per_minute`) | No capture code |
| **Image Generation** | Yes (request count) | Yes (`image_output_price`) | No capture code |
| **Image Analysis** | Yes (via vision models) | Yes (`image_input_price`) | Tracked as LLM tokens |
| **Avatar Generation** | Yes (`AvatarGenerationCost` exists) | Partial | Not in cost report |

---

## Architecture Principles

### 1. Provider-Layer Capture
Cost tracking happens **inside providers**, not at API endpoints. This ensures:
- All usage is captured regardless of call path
- Consistent metrics across direct calls, workflows, and scheduled tasks
- No duplicate tracking when the same provider is called from multiple places

### 2. Unified Cost Record Pattern
All modality costs flow to a unified structure:

```python
@dataclass
class UsageRecord:
    """Universal usage record for any modality."""
    provider: str
    model_name: str
    modality: str  # "llm", "embedding", "tts", "stt", "image_gen", "image_analysis"
    ecosystem_id: int

    # Usage metrics (modality-specific)
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    characters: Optional[int] = None
    duration_seconds: Optional[float] = None
    image_count: Optional[int] = None

    # Cost (computed)
    cost_usd: Optional[float] = None
    pricing_status: str = "unknown"  # "known", "unknown", "estimated"

    # Attribution
    agent_id: Optional[int] = None
    conversation_id: Optional[int] = None
    workflow_execution_id: Optional[int] = None

    # Timestamps
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
```

### 3. Deferred Cost Calculation
When pricing is unavailable:
1. Record usage with `pricing_status="unknown"`
2. Scheduled task reconciles costs when pricing becomes available
3. Dashboard shows "unknown" entries for investigation

### 4. Provider Callback Pattern
Each provider implements a usage callback:

```python
class BaseProvider(ABC):
    def __init__(self, usage_callback: Optional[Callable[[UsageRecord], None]] = None):
        self._usage_callback = usage_callback

    def _record_usage(self, record: UsageRecord):
        """Called after each provider operation."""
        if self._usage_callback:
            self._usage_callback(record)
```

---

## Implementation Plan

### Phase 1: Unified Cost Service (Foundation)

**File**: `modules/services/unified_cost_service.py`

```python
class UnifiedCostService:
    """
    Unified cost tracking for all modalities.

    Responsibilities:
    - Record usage from any modality
    - Calculate costs using ProviderModel pricing
    - Persist to appropriate tables
    - Support deferred reconciliation
    """

    def record_usage(self, record: UsageRecord) -> Optional[int]:
        """Record usage and compute cost if pricing available."""

    def reconcile_unknown_costs(self, since: datetime) -> Dict[str, int]:
        """Backfill costs for records where pricing is now available."""

    def get_cost_for_modality(
        self,
        modality: str,
        provider: str,
        model: str,
        **usage_kwargs
    ) -> ComputedCost:
        """Calculate cost for a specific usage pattern."""
```

**Database**: Extend `ProviderModel` lookup to include modality-specific pricing:

```python
def get_modality_pricing(
    self,
    provider: str,
    model: str,
    modality: str
) -> Optional[Dict[str, float]]:
    """
    Get pricing for a specific modality.

    Returns:
        For LLM/embedding: {"input_per_1m": X, "output_per_1m": Y}
        For audio: {"per_minute": X}
        For image: {"per_image": X}
    """
```

---

### Phase 2: Embedding Cost Tracking

**Changes to**: `modules/providers/litellm_unified.py`

The `embeddings()` method needs to:
1. Extract token count from response (provider-specific)
2. Call `UnifiedCostService.record_usage()`

```python
def embeddings(self, texts: List[str], **kwargs) -> List[List[float]]:
    response = embedding(model=self.model, input=texts, **params)

    # Extract usage (varies by provider)
    tokens_used = self._extract_embedding_tokens(response)

    # Record usage
    self._record_usage(UsageRecord(
        provider=self.provider,
        model_name=self.native_model,
        modality="embedding",
        ecosystem_id=self.ecosystem_id,
        input_tokens=tokens_used,
        output_tokens=0,
    ))

    return embeddings
```

**Token Extraction by Provider**:

| Provider | Token Reporting | Extraction Method |
|----------|-----------------|-------------------|
| OpenAI | `response.usage.total_tokens` | Direct access |
| Anthropic | Not available | Estimate: `len(text) / 4` |
| Ollama | Not available | Estimate: `len(text) / 4` |
| Cohere | `response.meta.billed_units.input_tokens` | Direct access |
| Google | `response.usage_metadata.total_token_count` | Direct access |

**Pricing Data**:

Add embedding models to `ProviderModel` via seeding:

```yaml
# imports/system/provider_models_embeddings.yaml
- provider: openai
  model_name: text-embedding-3-small
  model_id: text-embedding-3-small
  input_price_per_1m_tokens: 0.02
  output_price_per_1m_tokens: 0.0  # Embeddings have no output cost

- provider: openai
  model_name: text-embedding-3-large
  model_id: text-embedding-3-large
  input_price_per_1m_tokens: 0.13
  output_price_per_1m_tokens: 0.0
```

---

### Phase 3: Voice/TTS Cost Tracking

**Changes to**: `modules/providers/elevenlabs.py`, `modules/providers/realtime/openai.py`

**Usage Metrics**:
- Character count (ElevenLabs bills per character)
- Audio duration in seconds (OpenAI TTS bills per character, Whisper per minute)

**ElevenLabs Integration**:

```python
class ElevenLabsProvider:
    def text_to_speech(self, text: str, voice_id: str, **kwargs) -> bytes:
        audio = self._client.generate(text=text, voice=voice_id, **kwargs)

        # Record usage
        self._record_usage(UsageRecord(
            provider="elevenlabs",
            model_name=voice_id,
            modality="tts",
            ecosystem_id=self.ecosystem_id,
            characters=len(text),
        ))

        return audio
```

**OpenAI Realtime Voice**:

```python
class OpenAIRealtimeProvider:
    async def on_session_end(self, session: RealtimeSession):
        duration_seconds = (session.ended_at - session.started_at).total_seconds()

        # Record TTS usage
        self._record_usage(UsageRecord(
            provider="openai",
            model_name="gpt-4o-realtime-preview",
            modality="tts",
            ecosystem_id=self.ecosystem_id,
            duration_seconds=duration_seconds,
        ))

        # Record STT usage (same session)
        self._record_usage(UsageRecord(
            provider="openai",
            model_name="whisper-1",
            modality="stt",
            ecosystem_id=self.ecosystem_id,
            duration_seconds=duration_seconds,
        ))
```

**Pricing Data**:

```yaml
# imports/system/provider_models_voice.yaml
- provider: elevenlabs
  model_name: eleven_multilingual_v2
  model_id: eleven_multilingual_v2
  audio_output_price_per_minute: 0.30  # ~$0.30/min at standard tier

- provider: openai
  model_name: tts-1
  model_id: tts-1
  audio_output_price_per_minute: 0.015  # $15/1M chars ≈ $0.015/min

- provider: openai
  model_name: whisper-1
  model_id: whisper-1
  audio_input_price_per_minute: 0.006  # $0.006/minute
```

---

### Phase 4: Image Generation Cost Tracking

**Changes to**: `modules/services/entity_image_service.py`, any DALL-E/image provider

**Usage Metrics**:
- Image count
- Resolution (affects pricing for some providers)

```python
class ImageGenerationProvider:
    def generate_image(self, prompt: str, size: str = "1024x1024") -> str:
        response = self._client.images.generate(prompt=prompt, size=size)

        # Record usage
        self._record_usage(UsageRecord(
            provider="openai",
            model_name="dall-e-3",
            modality="image_gen",
            ecosystem_id=self.ecosystem_id,
            image_count=1,
            # Store size in metadata for resolution-based pricing
        ))

        return response.data[0].url
```

**Pricing Data**:

```yaml
# imports/system/provider_models_image.yaml
- provider: openai
  model_name: dall-e-3
  model_id: dall-e-3
  image_output_price: 0.04  # $0.04 per 1024x1024 image

- provider: openai
  model_name: dall-e-3-hd
  model_id: dall-e-3
  image_output_price: 0.08  # $0.08 per 1024x1024 HD image
```

---

### Phase 5: Database Schema Updates

**New Table**: `unified_cost_records`

```sql
CREATE TABLE unified_cost_records (
    id SERIAL PRIMARY KEY,

    -- Provider identification
    provider VARCHAR(100) NOT NULL,
    model_name VARCHAR(255) NOT NULL,
    modality VARCHAR(50) NOT NULL,  -- 'llm', 'embedding', 'tts', 'stt', 'image_gen'

    -- Ecosystem scoping
    ecosystem_id INTEGER REFERENCES ecosystems(id),

    -- Usage metrics (all nullable, use what applies)
    input_tokens INTEGER,
    output_tokens INTEGER,
    characters INTEGER,
    duration_seconds NUMERIC(10, 3),
    image_count INTEGER,

    -- Cost calculation
    cost_usd NUMERIC(12, 8),
    pricing_status VARCHAR(20) NOT NULL DEFAULT 'unknown',  -- 'known', 'unknown', 'estimated'
    pricing_source VARCHAR(100),

    -- Attribution (for drill-down)
    agent_id INTEGER REFERENCES agents(id),
    conversation_id INTEGER REFERENCES conversations(id),
    workflow_execution_id INTEGER REFERENCES workflow_executions(id),
    message_id INTEGER REFERENCES messages(id),

    -- Metadata
    request_metadata JSONB,

    -- Timestamps
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    reconciled_at TIMESTAMPTZ,

    -- Indexes
    INDEX ix_ucr_ecosystem_created (ecosystem_id, created_at),
    INDEX ix_ucr_modality (modality),
    INDEX ix_ucr_pricing_status (pricing_status)
);
```

---

### Phase 6: Scheduled Reconciliation

**Celery Task**: `modules/tasks/cost_reconciliation_tasks.py`

```python
@celery_app.task(name="reconcile_unknown_costs")
def reconcile_unknown_costs():
    """
    Periodic task to backfill costs where pricing became available.

    Runs every 6 hours via Celery Beat.
    """
    service = UnifiedCostService(db)

    # Find records with unknown pricing from last 7 days
    unknown_records = db.query(UnifiedCostRecord).filter(
        UnifiedCostRecord.pricing_status == "unknown",
        UnifiedCostRecord.created_at >= datetime.now(timezone.utc) - timedelta(days=7),
    ).all()

    reconciled = 0
    for record in unknown_records:
        pricing = service.get_modality_pricing(
            record.provider,
            record.model_name,
            record.modality
        )
        if pricing:
            cost = service.calculate_cost(record, pricing)
            if cost:
                record.cost_usd = cost
                record.pricing_status = "known"
                record.reconciled_at = datetime.now(timezone.utc)
                reconciled += 1

    db.commit()
    return {"reconciled": reconciled, "total_unknown": len(unknown_records)}
```

**Celery Beat Schedule**:

```python
beat_schedule = {
    "reconcile-unknown-costs": {
        "task": "reconcile_unknown_costs",
        "schedule": crontab(minute=0, hour="*/6"),  # Every 6 hours
    },
}
```

---

### Phase 7: Dashboard Integration

**Update**: `modules/api/cost_analytics.py`

Add endpoint for unified cost breakdown:

```python
@router.get("/by-modality")
def get_cost_by_modality(
    scope: str = Query("ecosystem"),
    range: str = Query("30d"),
    # ...
):
    """
    Get cost breakdown by modality.

    Returns:
    {
        "modalities": [
            {"modality": "llm", "cost_usd": 45.23, "percentage": 72.5},
            {"modality": "embedding", "cost_usd": 12.10, "percentage": 19.4},
            {"modality": "tts", "cost_usd": 3.50, "percentage": 5.6},
            {"modality": "image_gen", "cost_usd": 1.50, "percentage": 2.4},
        ],
        "total_cost_usd": 62.33
    }
    """
```

---

## Implementation Order

| Phase | Effort | Impact | Dependencies |
|-------|--------|--------|--------------|
| 1. Unified Cost Service | Medium | Foundation | None |
| 2. Embedding Tracking | Medium | High (most embeddings untracked) | Phase 1 |
| 3. Voice/TTS Tracking | Medium | Medium | Phase 1 |
| 4. Image Generation | Small | Low (less frequent) | Phase 1 |
| 5. Database Schema | Small | Required for all | Phase 1 |
| 6. Reconciliation Task | Small | Enables deferred pricing | Phase 1, 5 |
| 7. Dashboard Integration | Small | Visibility | Phase 1-6 |

---

## Provider Support Matrix

| Provider | LLM | Embedding | TTS | STT | Image Gen | Notes |
|----------|-----|-----------|-----|-----|-----------|-------|
| OpenAI | ✓ | ✓ | ✓ | ✓ | ✓ | Full support |
| Anthropic | ✓ | ✗ | ✗ | ✗ | ✗ | LLM only |
| Google | ✓ | ✓ | ✓ | ✓ | ✓ | Full support |
| ElevenLabs | ✗ | ✗ | ✓ | ✗ | ✗ | Voice only |
| Deepgram | ✗ | ✗ | ✗ | ✓ | ✗ | STT only |
| Ollama | ✓ | ✓ | ✗ | ✗ | ✗ | Local, free |
| OpenRouter | ✓ | ✗ | ✗ | ✗ | ✗ | LLM routing |
| Replicate | ✗ | ✗ | ✗ | ✗ | ✓ | Image gen |

---

## Migration Path

### For Existing Data

1. **LLM costs**: Already tracked in `LLMCostRecord` - no migration needed
2. **Embedding costs**: Backfill from `EcosystemDocumentChunk.tokens_used`
3. **Voice costs**: Estimate from `VoiceSession` durations
4. **Image costs**: Count from `entity_image_generations` or workflow logs

### For New Data

1. Deploy `UnifiedCostService`
2. Update providers to call `_record_usage()`
3. Add Celery reconciliation task
4. Update dashboard to query `unified_cost_records`

---

## Success Metrics

1. **Coverage**: >95% of billable operations tracked
2. **Accuracy**: <5% variance from provider invoices
3. **Latency**: <1ms overhead per operation
4. **Reconciliation**: <1% "unknown" pricing after 24 hours

---

## Files to Create/Modify

### New Files
```
modules/services/unified_cost_service.py    # Core service
modules/tasks/cost_reconciliation_tasks.py  # Celery tasks
imports/system/provider_models_embeddings.yaml
imports/system/provider_models_voice.yaml
imports/system/provider_models_image.yaml
alembic/versions/xxx_add_unified_cost_records.py
```

### Modified Files
```
modules/providers/litellm_unified.py        # Add embedding usage capture
modules/providers/elevenlabs.py             # Add TTS usage capture
modules/providers/deepgram.py               # Add STT usage capture
modules/services/entity_image_service.py    # Add image gen usage capture
modules/api/cost_analytics.py               # Add by-modality endpoint
modules/celery_app.py                       # Add reconciliation schedule
```

---

## Conclusion

The architecture is designed to:
1. **Capture usage at the provider layer** - ensuring all operations are tracked
2. **Use existing pricing infrastructure** - `ProviderModel` already has the fields
3. **Support deferred reconciliation** - handle missing pricing gracefully
4. **Scale with new providers** - just implement `_record_usage()` callback

This approach aligns with modern observability patterns and enables accurate cost attribution across all LaborForge operations.
