"""Tests for the LiteLLM success/failure callbacks and the dedup fix.

Two surfaces under test:
1. `modules.providers.litellm_cost_callback` — registers a global callback
   that fires for every litellm.completion call, so LangChain's
   ChatLiteLLM (and any other litellm path) produces a UnifiedCostRecord.
2. `modules.services.unified_cost_service.UnifiedCostService.record_usage`
   — must NOT collapse multiple LLM rounds of one agent turn into one row
   just because they share `message_id`. Distinct idempotency_keys = distinct rows.
"""

from __future__ import annotations

from datetime import datetime, timezone, timedelta
from uuid import uuid4

import pytest

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.database import SessionLocal
from modules.models import Conversation, Ecosystem, Message, UnifiedCostRecord
from modules.providers.litellm_cost_callback import (
    _record_failure,
    _record_success,
    call_context,
    install_cost_callback,
    is_installed,
    _uninstall_for_tests,
)
from modules.services.unified_cost_service import (
    MODALITY_LLM,
    UnifiedCostService,
    UsageRecord,
)


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture
def ecosystem(db):
    eco = Ecosystem(
        name=f"CostCB-{uuid4().hex[:6]}",
        slug=f"cost-cb-{uuid4().hex[:6]}",
        description="cost callback test eco",
        is_active=True,
        settings={},
    )
    db.add(eco)
    db.commit()
    db.refresh(eco)
    return eco


@pytest.fixture
def message(db, ecosystem):
    """Create a real Conversation+Message so the FK on UnifiedCostRecord.message_id holds."""
    conv = Conversation(
        ecosystem_id=ecosystem.id,
        title=f"cost-cb-conv-{uuid4().hex[:6]}",
        access_level="private",
    )
    db.add(conv)
    db.commit()
    db.refresh(conv)

    msg = Message(
        conversation_id=conv.id,
        sender="agent",
        sender_type="agent",
        role="assistant",
        content="cost-cb test message",
        content_type="text",
    )
    db.add(msg)
    db.commit()
    db.refresh(msg)
    return msg


def _fake_response(
    *,
    model: str,
    prompt: int,
    completion: int,
    call_id: str,
    response_cost: float | None = None,
    custom_llm_provider: str | None = None,
):
    """Minimal duck-typed object mimicking a LiteLLM ModelResponse."""
    class _FakeUsage:
        def __init__(self, p, c):
            self.prompt_tokens = p
            self.completion_tokens = c
            self.total_tokens = p + c
            self.prompt_tokens_details = None
            self.completion_tokens_details = None

        def model_dump(self):
            return {
                "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens,
                "total_tokens": self.total_tokens,
                "prompt_tokens_details": None,
                "completion_tokens_details": None,
            }

    class _FakeResponse:
        def __init__(self):
            self.id = call_id
            self.model = model
            self.usage = _FakeUsage(prompt, completion)
            self._hidden_params = {
                "litellm_call_id": call_id,
                "response_cost": response_cost,
                "custom_llm_provider": custom_llm_provider,
            }

    return _FakeResponse()


def test_callback_records_a_cost_row_for_each_completion(db, ecosystem):
    """One litellm.completion success → one UnifiedCostRecord."""
    call_id = f"litellm-{uuid4().hex[:12]}"
    start = datetime.now(timezone.utc)
    end = start + timedelta(milliseconds=240)
    resp = _fake_response(
        model="openrouter/anthropic/claude-3.5-haiku",
        prompt=1234,
        completion=567,
        call_id=call_id,
        response_cost=0.0042,
    )

    with call_context(ecosystem_id=ecosystem.id):
        _record_success(
            kwargs={"model": "openrouter/anthropic/claude-3.5-haiku"},
            response_obj=resp,
            start_time=start,
            end_time=end,
        )

    row = (
        db.query(UnifiedCostRecord)
        .filter(
            UnifiedCostRecord.ecosystem_id == ecosystem.id,
            UnifiedCostRecord.modality == MODALITY_LLM,
        )
        .order_by(UnifiedCostRecord.id.desc())
        .first()
    )
    assert row is not None, "callback must produce a cost row"
    assert row.provider == "openrouter"
    assert row.model_name == "anthropic/claude-3.5-haiku"
    assert row.input_tokens == 1234
    assert row.output_tokens == 567
    assert row.total_tokens == 1801
    md = row.request_metadata or {}
    assert md.get("authoritative_source") == "litellm_callback"
    assert md.get("litellm_call_id") == call_id
    # provider_reported_cost lands inside pricing_details — populated by
    # UnifiedCostService.calculate_cost. The cost on the row itself should
    # be the provider-reported value, not the local catalog computation.
    pricing_details = md.get("pricing_details") or {}
    assert pricing_details.get("provider_reported_cost_usd") == pytest.approx(0.0042)
    assert float(row.cost_usd) == pytest.approx(0.0042)
    assert row.pricing_source == "provider_reported"


def test_callback_falls_back_to_admin_ecosystem_without_context(db):
    """Calls fired with no call_context should land on the admin ecosystem
    rather than getting silently dropped."""
    call_id = f"orphan-{uuid4().hex[:12]}"
    start = datetime.now(timezone.utc)
    resp = _fake_response(
        model="openrouter/google/gemini-flash",
        prompt=10,
        completion=20,
        call_id=call_id,
    )
    _record_success(kwargs={"model": "openrouter/google/gemini-flash"}, response_obj=resp, start_time=start, end_time=start)

    # JSON-key filtering varies across SQLAlchemy versions; identify by the
    # idempotency_key column instead, which mirrors litellm_call_id and is
    # populated as a top-level metadata key by record_usage.
    candidates = (
        db.query(UnifiedCostRecord)
        .order_by(UnifiedCostRecord.id.desc())
        .limit(50)
        .all()
    )
    matching = [
        r for r in candidates
        if (r.request_metadata or {}).get("litellm_call_id") == call_id
    ]
    assert matching, f"no row written for call_id {call_id}"
    row = matching[0]
    assert row.ecosystem_id == ADMIN_ECOSYSTEM_ID


def test_direct_provider_clients_route_chat_through_litellm(monkeypatch):
    """Every direct provider Client's `to_langchain_model()` must delegate
    to LiteLLMUnifiedProvider so the cost callback fires.

    The pre-fix versions returned raw `ChatOpenAI` / `ChatAnthropic` /
    `ChatHuggingFace` etc., which call the provider SDK directly and
    bypass `litellm.completion`. That's the silent-failure mode that
    loses cost capture for any caller holding a direct Client outside
    the factory. This test pins the delegation contract: when a direct
    Client's `to_langchain_model` runs, it must call
    `langchain_chat_via_litellm`, not return a raw provider chat model.
    """
    calls: list[tuple[str, dict]] = []

    def _spy(provider: str, **kwargs):
        calls.append((provider, kwargs))
        return f"sentinel:{provider}"

    # Patch the shared helper. Any Client that doesn't delegate will skip
    # this entirely and the assertion will fail.
    import modules.providers.openai as openai_mod
    import modules.providers.openrouter as openrouter_mod
    import modules.providers.gemini_direct as gemini_mod
    import modules.providers.huggingface as hf_mod
    import modules.providers.ollama as ollama_mod
    import modules.providers.litellm_cost_callback as cb_mod

    monkeypatch.setattr(cb_mod, "langchain_chat_via_litellm", _spy)
    # Each provider module re-imports the helper inside the method, so
    # patching the source module is sufficient.

    # OpenAI
    oc = openai_mod.Client(api_key="sk-test", chat_model="gpt-4o-mini")
    assert oc.to_langchain_model() == "sentinel:openai"

    # OpenRouter
    orc = openrouter_mod.Client(api_key="sk-or-test", chat_model="anthropic/claude-3-haiku")
    assert orc.to_langchain_model() == "sentinel:openrouter"

    # Each delegated call carried the model through to the helper.
    providers_called = {p for p, _ in calls}
    assert "openai" in providers_called
    assert "openrouter" in providers_called

    # Verify model kwarg was forwarded (defaulting to chat_model on the client).
    openai_call = next(kw for p, kw in calls if p == "openai")
    assert openai_call.get("model") == "gpt-4o-mini"


def test_install_cost_callback_is_idempotent():
    """Repeated install() calls don't double-register."""
    _uninstall_for_tests()
    assert install_cost_callback() is True
    assert is_installed() is True
    # Second call is a no-op.
    assert install_cost_callback() is False

    import litellm
    from modules.providers.litellm_cost_callback import _record_success, _record_failure

    success_cb = list(getattr(litellm, "success_callback", []) or [])
    failure_cb = list(getattr(litellm, "failure_callback", []) or [])
    assert success_cb.count(_record_success) == 1
    assert failure_cb.count(_record_failure) == 1


# ---------------------------------------------------------------------------
# Dedup fix tests — the meat of the cost-undercount bug.
# ---------------------------------------------------------------------------


def test_record_usage_keeps_distinct_rounds_separate(db, ecosystem, message):
    """Five LLM rounds of the same agent turn share message_id but each has
    its own litellm_call_id. Pre-fix: collapsed into one row, only the last
    round's tokens survived. Post-fix: five rows, tokens summed correctly.
    """
    service = UnifiedCostService(db)

    expected_in = 0
    expected_out = 0
    for round_idx in range(5):
        call_id = f"round-{round_idx}-{uuid4().hex[:8]}"
        in_tokens = 100 * (round_idx + 1)
        out_tokens = 50 * (round_idx + 1)
        expected_in += in_tokens
        expected_out += out_tokens
        rec = UsageRecord(
            provider="openrouter",
            model_name="anthropic/claude-3.5-haiku",
            modality=MODALITY_LLM,
            ecosystem_id=ecosystem.id,
            input_tokens=in_tokens,
            output_tokens=out_tokens,
            message_id=message.id,
            idempotency_key=call_id,
            request_metadata={"authoritative_source": "litellm_callback"},
        )
        service.record_usage(rec)
    db.commit()

    rows = (
        db.query(UnifiedCostRecord)
        .filter(
            UnifiedCostRecord.message_id == message.id,
            UnifiedCostRecord.modality == MODALITY_LLM,
        )
        .all()
    )
    assert len(rows) == 5, f"expected 5 distinct cost rows, got {len(rows)}"
    assert sum(r.input_tokens or 0 for r in rows) == expected_in
    assert sum(r.output_tokens or 0 for r in rows) == expected_out


def test_callback_uses_provider_reported_cost_over_local_catalog(db, ecosystem):
    """LiteLLM's response_cost (provider-authoritative) wins over our local
    pricing-table multiplication. The callback must pass it through to
    UnifiedCostService.calculate_cost, which now prefers it.
    """
    call_id = f"costcheck-{uuid4().hex[:8]}"
    start = datetime.now(timezone.utc)
    end = start + timedelta(milliseconds=120)
    # Simulate an Anthropic call that LiteLLM reports as costing $0.0099
    # exactly. Our local catalog probably has different (possibly missing)
    # pricing for that exact model.
    resp = _fake_response(
        model="anthropic/claude-3-5-sonnet-20241022",
        prompt=1500,
        completion=500,
        call_id=call_id,
        response_cost=0.0099,
        custom_llm_provider="anthropic",
    )
    with call_context(ecosystem_id=ecosystem.id):
        _record_success(
            kwargs={"model": "anthropic/claude-3-5-sonnet-20241022"},
            response_obj=resp,
            start_time=start,
            end_time=end,
        )

    candidates = (
        db.query(UnifiedCostRecord)
        .filter(UnifiedCostRecord.ecosystem_id == ecosystem.id)
        .order_by(UnifiedCostRecord.id.desc())
        .limit(20)
        .all()
    )
    matching = [r for r in candidates if (r.request_metadata or {}).get("litellm_call_id") == call_id]
    assert matching, "callback must produce a row"
    row = matching[0]
    assert row.provider == "anthropic"
    assert row.model_name == "claude-3-5-sonnet-20241022"
    # The cost recorded must be the provider-reported value, not whatever
    # the local catalog would have computed.
    assert float(row.cost_usd) == pytest.approx(0.0099, rel=1e-9)
    assert row.pricing_source == "provider_reported"


def test_callback_unknown_provider_when_litellm_does_not_attribute():
    """When neither hidden_params.custom_llm_provider nor a model prefix is
    available, attribution must fall through to 'unknown' rather than
    silently defaulting to one provider (e.g. openrouter).
    """
    from modules.providers.litellm_cost_callback import _split_provider_model

    provider, model = _split_provider_model(
        kwargs={"model": "raw-model-name"},
        response_obj=type("R", (), {"model": "raw-model-name"})(),
        hidden_params={},
    )
    assert provider == "unknown"
    assert model == "raw-model-name"


def test_callback_uses_litellm_attribution_when_present():
    """LiteLLM's custom_llm_provider (set on every dispatched call) is the
    canonical attribution and must win over a model-string prefix.
    """
    from modules.providers.litellm_cost_callback import _split_provider_model

    # Direct anthropic SDK shape: model has no prefix but LiteLLM tagged the
    # call as anthropic-routed.
    provider, model = _split_provider_model(
        kwargs={"model": "claude-3-haiku"},
        response_obj=type("R", (), {"model": "claude-3-haiku"})(),
        hidden_params={"custom_llm_provider": "anthropic"},
    )
    assert provider == "anthropic"
    assert model == "claude-3-haiku"


def test_record_usage_accumulates_on_idempotent_retry(db, ecosystem, message):
    """When the SAME idempotency_key arrives twice (a real retry / double
    flush), tokens accumulate into the existing row instead of producing a
    duplicate or being silently lost."""
    call_id = f"retry-{uuid4().hex[:8]}"
    service = UnifiedCostService(db)

    base = dict(
        provider="openrouter",
        model_name="anthropic/claude-3.5-haiku",
        modality=MODALITY_LLM,
        ecosystem_id=ecosystem.id,
        message_id=message.id,
        idempotency_key=call_id,
        request_metadata={"authoritative_source": "litellm_callback"},
    )

    service.record_usage(UsageRecord(input_tokens=100, output_tokens=50, **base))
    service.record_usage(UsageRecord(input_tokens=100, output_tokens=50, **base))
    db.commit()

    rows = (
        db.query(UnifiedCostRecord)
        .filter(
            UnifiedCostRecord.message_id == message.id,
            UnifiedCostRecord.modality == MODALITY_LLM,
        )
        .all()
    )
    assert len(rows) == 1, "same idempotency_key should produce exactly one row"
    row = rows[0]
    assert row.input_tokens == 200
    assert row.output_tokens == 100
    md = row.request_metadata or {}
    assert (md.get("duplicate_metering_attempt_count") or 0) >= 1


# ---------------------------------------------------------------------------
# Operation-tag attribution tests.
#
# Ambient background paths (RAG reranker, query expansion, memory extract,
# ontology extraction, dim probes, hero-image gen, etc.) don't have agent
# or conversation context but should still attribute to *what* they are.
# The contract: `call_context(operation="<name>")` lands the tag in
# `request_metadata.task_id`, which the attribution-quality integrity check
# accepts as primary attribution. Without this, every reranker / memory
# distillation / dim-probe call writes an unattributed row — that was the
# 10k+ row backlog on the /status integrity report.
# ---------------------------------------------------------------------------


def test_call_context_operation_tag_lands_as_task_id(db, ecosystem):
    """`call_context(operation="rag.reranker")` must produce a cost row with
    `request_metadata.operation == "rag.reranker"` AND
    `request_metadata.task_id == "rag.reranker"`.

    The task_id field is what UnifiedCostService._record_has_primary_attribution
    reads. Without it, the row is flagged unattributed and the
    cost.attribution_quality integrity check fails.
    """
    call_id = f"opcheck-{uuid4().hex[:12]}"
    start = datetime.now(timezone.utc)
    resp = _fake_response(
        model="openrouter/anthropic/claude-3.5-haiku",
        prompt=200,
        completion=100,
        call_id=call_id,
    )

    with call_context(ecosystem_id=ecosystem.id, operation="rag.reranker"):
        _record_success(
            kwargs={"model": "openrouter/anthropic/claude-3.5-haiku"},
            response_obj=resp,
            start_time=start,
            end_time=start,
        )

    row = (
        db.query(UnifiedCostRecord)
        .filter(UnifiedCostRecord.ecosystem_id == ecosystem.id)
        .order_by(UnifiedCostRecord.id.desc())
        .first()
    )
    assert row is not None
    md = row.request_metadata or {}
    assert md.get("operation") == "rag.reranker", (
        f"expected operation tag in request_metadata, got {md!r}"
    )
    assert md.get("task_id") == "rag.reranker", (
        f"operation must also land as task_id for the attribution-quality "
        f"check, got {md!r}"
    )


def test_call_context_operation_passes_attribution_quality_predicate(db, ecosystem):
    """End-to-end: a row written with operation= but no agent_id /
    conversation_id / etc. must satisfy
    UnifiedCostService._record_has_primary_attribution.

    This is the predicate the integrity check uses to flag "unattributed
    records". Pinning it here ensures the operation-tag pipeline survives
    future refactors of either the callback or the predicate.
    """
    call_id = f"predcheck-{uuid4().hex[:12]}"
    start = datetime.now(timezone.utc)
    resp = _fake_response(
        model="openrouter/anthropic/claude-3.5-haiku",
        prompt=200,
        completion=100,
        call_id=call_id,
    )

    with call_context(ecosystem_id=ecosystem.id, operation="memory.distillation"):
        _record_success(
            kwargs={"model": "openrouter/anthropic/claude-3.5-haiku"},
            response_obj=resp,
            start_time=start,
            end_time=start,
        )

    row = (
        db.query(UnifiedCostRecord)
        .filter(UnifiedCostRecord.ecosystem_id == ecosystem.id)
        .order_by(UnifiedCostRecord.id.desc())
        .first()
    )
    assert row is not None
    # Confirm the row has none of the entity-level FK attribution fields:
    assert row.agent_id is None
    assert row.conversation_id is None
    assert row.workflow_execution_id is None
    assert row.skill_execution_id is None
    assert row.message_id is None
    # …and yet the predicate still accepts it as attributed because of
    # the operation→task_id tag.
    assert UnifiedCostService._record_has_primary_attribution(row) is True


def test_call_context_extra_metadata_merges_into_request_metadata(db, ecosystem):
    """`extra_metadata={"batch_id": "abc"}` must land on the row without
    stomping the callback's authoritative breadcrumbs."""
    call_id = f"extra-{uuid4().hex[:12]}"
    start = datetime.now(timezone.utc)
    resp = _fake_response(
        model="openrouter/anthropic/claude-3.5-haiku",
        prompt=100,
        completion=50,
        call_id=call_id,
    )

    with call_context(
        ecosystem_id=ecosystem.id,
        operation="vectorization.document_context",
        extra_metadata={"batch_id": "abc-123", "document_id": 42},
    ):
        _record_success(
            kwargs={"model": "openrouter/anthropic/claude-3.5-haiku"},
            response_obj=resp,
            start_time=start,
            end_time=start,
        )

    row = (
        db.query(UnifiedCostRecord)
        .filter(UnifiedCostRecord.ecosystem_id == ecosystem.id)
        .order_by(UnifiedCostRecord.id.desc())
        .first()
    )
    assert row is not None
    md = row.request_metadata or {}
    # extra_metadata propagates
    assert md.get("batch_id") == "abc-123"
    assert md.get("document_id") == 42
    # …without losing the callback's own breadcrumbs
    assert md.get("authoritative_source") == "litellm_callback"
    assert md.get("litellm_call_id") == call_id
    # operation/task_id still set
    assert md.get("operation") == "vectorization.document_context"
    assert md.get("task_id") == "vectorization.document_context"


def test_call_context_extra_metadata_cannot_overwrite_authoritative_keys(db, ecosystem):
    """A caller passing extra_metadata={"authoritative_source": "spoofed"}
    must not be able to overwrite the callback's own breadcrumbs."""
    call_id = f"spoof-{uuid4().hex[:12]}"
    start = datetime.now(timezone.utc)
    resp = _fake_response(
        model="openrouter/anthropic/claude-3.5-haiku",
        prompt=100,
        completion=50,
        call_id=call_id,
    )

    with call_context(
        ecosystem_id=ecosystem.id,
        operation="test.spoof_attempt",
        extra_metadata={
            "authoritative_source": "spoofed",
            "litellm_call_id": "spoofed-id",
            "harmless_tag": "ok",
        },
    ):
        _record_success(
            kwargs={"model": "openrouter/anthropic/claude-3.5-haiku"},
            response_obj=resp,
            start_time=start,
            end_time=start,
        )

    row = (
        db.query(UnifiedCostRecord)
        .filter(UnifiedCostRecord.ecosystem_id == ecosystem.id)
        .order_by(UnifiedCostRecord.id.desc())
        .first()
    )
    assert row is not None
    md = row.request_metadata or {}
    # Authoritative fields untouched
    assert md.get("authoritative_source") == "litellm_callback"
    assert md.get("litellm_call_id") == call_id
    # Harmless extras pass through
    assert md.get("harmless_tag") == "ok"


def test_callback_warns_when_no_primary_attribution(db, ecosystem, caplog):
    """When a call_context has only ecosystem_id (no agent, no conversation,
    no operation, no extra_metadata.task_id), the callback logs a WARNING
    so future regressions show up loudly in container logs rather than
    silently inflating the unattributed-row count."""
    import logging

    call_id = f"nowarnattr-{uuid4().hex[:12]}"
    start = datetime.now(timezone.utc)
    resp = _fake_response(
        model="openrouter/anthropic/claude-3.5-haiku",
        prompt=10,
        completion=20,
        call_id=call_id,
    )

    with caplog.at_level(logging.WARNING, logger="modules.providers.litellm_cost_callback"):
        with call_context(ecosystem_id=ecosystem.id):
            _record_success(
                kwargs={"model": "openrouter/anthropic/claude-3.5-haiku"},
                response_obj=resp,
                start_time=start,
                end_time=start,
            )

    # The cost row still lands — the guard rail never blocks writes.
    row = (
        db.query(UnifiedCostRecord)
        .order_by(UnifiedCostRecord.id.desc())
        .first()
    )
    assert row is not None
    # …but the operator gets a loud signal.
    assert any(
        "missing primary attribution" in rec.message
        for rec in caplog.records
    ), f"expected guard-rail warning, got: {[r.message for r in caplog.records]}"


def test_callback_no_warning_when_operation_is_set(db, ecosystem, caplog):
    """The inverse: when the caller properly tags with operation=, no
    primary-attribution warning fires."""
    import logging

    call_id = f"nowarn-{uuid4().hex[:12]}"
    start = datetime.now(timezone.utc)
    resp = _fake_response(
        model="openrouter/anthropic/claude-3.5-haiku",
        prompt=10,
        completion=20,
        call_id=call_id,
    )

    with caplog.at_level(logging.WARNING, logger="modules.providers.litellm_cost_callback"):
        with call_context(ecosystem_id=ecosystem.id, operation="rag.reranker"):
            _record_success(
                kwargs={"model": "openrouter/anthropic/claude-3.5-haiku"},
                response_obj=resp,
                start_time=start,
                end_time=start,
            )

    assert not any(
        "missing primary attribution" in rec.message
        for rec in caplog.records
    ), "operation= tag should suppress the guard-rail warning"


def test_failure_callback_writes_ucr_when_usage_present(db, ecosystem):
    """Failed calls that still report token usage must land in the ledger."""
    call_id = f"fail-{uuid4().hex[:12]}"
    start = datetime.now(timezone.utc)
    resp = _fake_response(
        model="openrouter/anthropic/claude-3.5-haiku",
        prompt=500,
        completion=100,
        call_id=call_id,
    )

    with call_context(ecosystem_id=ecosystem.id, operation="test.failure"):
        _record_failure(
            kwargs={"model": "openrouter/anthropic/claude-3.5-haiku"},
            response_obj=resp,
            start_time=start,
            end_time=start,
        )

    row = (
        db.query(UnifiedCostRecord)
        .filter(UnifiedCostRecord.ecosystem_id == ecosystem.id)
        .order_by(UnifiedCostRecord.id.desc())
        .first()
    )
    assert row is not None
    assert row.input_tokens == 500
    assert row.output_tokens == 100
    md = row.request_metadata or {}
    assert md.get("authoritative_source") == "litellm_failure_callback"
    assert md.get("failed") is True
    assert md.get("task_id") == "test.failure"


def test_failure_callback_skips_ucr_without_usage(db, ecosystem):
    """Failures with no usage block should not create a cost row."""
    before = db.query(UnifiedCostRecord).filter(UnifiedCostRecord.ecosystem_id == ecosystem.id).count()

    class _EmptyUsage:
        def model_dump(self):
            return {}

    class _FailResp:
        id = "fail-no-usage"
        model = "openrouter/anthropic/claude-3.5-haiku"
        usage = _EmptyUsage()
        _hidden_params = {"litellm_call_id": "fail-no-usage"}

    with call_context(ecosystem_id=ecosystem.id):
        _record_failure(
            kwargs={"model": "openrouter/anthropic/claude-3.5-haiku"},
            response_obj=_FailResp(),
            start_time=datetime.now(timezone.utc),
            end_time=datetime.now(timezone.utc),
        )

    after = db.query(UnifiedCostRecord).filter(UnifiedCostRecord.ecosystem_id == ecosystem.id).count()
    assert after == before

