"""
Eval Pipeline API — manage datasets, run evals, view results, compare to baselines.

Endpoints:
    GET    /api/evals/datasets                    — list datasets
    POST   /api/evals/datasets                    — create dataset
    GET    /api/evals/datasets/{slug}             — get dataset with test cases
    POST   /api/evals/datasets/{slug}/run         — execute eval run
    GET    /api/evals/datasets/{slug}/runs        — list runs for a dataset
    GET    /api/evals/runs/{run_id}               — get run with results
    POST   /api/evals/promote                     — promote a conversation to eval test case
    PATCH  /api/evals/datasets/{slug}/baseline     — set baseline run
"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.database import get_db_session
from modules.api.auth import current_active_user
from modules.models import User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/evals", tags=["evals"])


# ── Request/Response schemas ────────────────────────────────────────


class TestCaseCreate(BaseModel):
    name: str
    input_text: str
    expected_behavior: str
    expected_keywords: Optional[list] = None
    expected_tool_calls: Optional[list] = None
    setup: Optional[dict] = None
    difficulty: Optional[str] = None
    tags: Optional[list] = None


class DatasetCreate(BaseModel):
    slug: str
    name: str
    description: Optional[str] = None
    agent_slug: Optional[str] = None
    ecosystem_id: Optional[int] = None
    rubric: Optional[dict] = None
    tags: Optional[list] = None
    test_cases: list[TestCaseCreate] = Field(default_factory=list)


class RunRequest(BaseModel):
    agent_slug_override: Optional[str] = None
    model_override: Optional[str] = None


class PromoteRequest(BaseModel):
    conversation_id: int
    dataset_slug: str
    test_case_name: str
    expected_behavior: str
    expected_keywords: Optional[list] = None


class SetBaselineRequest(BaseModel):
    run_id: int


# ── Endpoints ───────────────────────────────────────────────────────


@router.get("/datasets")
async def list_datasets(
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
):
    """List all eval datasets with test case counts and latest run info."""
    from modules.models import EvalDataset, EvalRun, EvalTestCase
    from sqlalchemy import func

    datasets = db.query(EvalDataset).filter(EvalDataset.is_active == True).all()
    result = []
    for ds in datasets:
        case_count = db.query(func.count(EvalTestCase.id)).filter(
            EvalTestCase.dataset_id == ds.id, EvalTestCase.is_active == True
        ).scalar()
        latest_run = (
            db.query(EvalRun)
            .filter(EvalRun.dataset_id == ds.id, EvalRun.status == "completed")
            .order_by(EvalRun.created_at.desc())
            .first()
        )
        result.append({
            "id": ds.id,
            "slug": ds.slug,
            "name": ds.name,
            "description": ds.description,
            "agent_slug": ds.agent_slug,
            "test_case_count": case_count,
            "has_baseline": ds.baseline_run_id is not None,
            "latest_run": {
                "id": latest_run.id,
                "overall_score": latest_run.overall_score,
                "passed": latest_run.passed_cases,
                "failed": latest_run.failed_cases,
                "regression_severity": latest_run.regression_severity,
                "created_at": latest_run.created_at.isoformat() if latest_run.created_at else None,
            } if latest_run else None,
            "tags": ds.tags,
            "created_at": ds.created_at.isoformat() if ds.created_at else None,
        })
    return {"datasets": result}


@router.post("/datasets")
async def create_dataset(
    payload: DatasetCreate,
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
):
    """Create a new eval dataset with test cases."""
    from modules.models import EvalDataset, EvalTestCase

    existing = db.query(EvalDataset).filter(EvalDataset.slug == payload.slug).first()
    if existing:
        raise HTTPException(status_code=409, detail=f"Dataset '{payload.slug}' already exists")

    dataset = EvalDataset(
        slug=payload.slug,
        name=payload.name,
        description=payload.description,
        agent_slug=payload.agent_slug,
        ecosystem_id=payload.ecosystem_id,
        rubric=payload.rubric,
        tags=payload.tags,
        source="manual",
        created_by_user_id=user.id,
    )
    db.add(dataset)
    db.flush()

    for i, tc in enumerate(payload.test_cases):
        db.add(EvalTestCase(
            dataset_id=dataset.id,
            name=tc.name,
            input_text=tc.input_text,
            expected_behavior=tc.expected_behavior,
            expected_keywords=tc.expected_keywords,
            expected_tool_calls=tc.expected_tool_calls,
            setup=tc.setup,
            difficulty=tc.difficulty,
            tags=tc.tags,
            order_index=i,
        ))

    db.commit()
    db.refresh(dataset)
    return {"id": dataset.id, "slug": dataset.slug, "test_cases_created": len(payload.test_cases)}


@router.get("/datasets/{slug}")
async def get_dataset(
    slug: str,
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
):
    """Get a dataset with all its test cases."""
    from modules.models import EvalDataset, EvalTestCase

    dataset = db.query(EvalDataset).filter(EvalDataset.slug == slug).first()
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")

    cases = (
        db.query(EvalTestCase)
        .filter(EvalTestCase.dataset_id == dataset.id)
        .order_by(EvalTestCase.order_index)
        .all()
    )

    return {
        "id": dataset.id,
        "slug": dataset.slug,
        "name": dataset.name,
        "description": dataset.description,
        "agent_slug": dataset.agent_slug,
        "rubric": dataset.rubric,
        "baseline_run_id": dataset.baseline_run_id,
        "tags": dataset.tags,
        "test_cases": [
            {
                "id": c.id,
                "name": c.name,
                "input_text": c.input_text,
                "expected_behavior": c.expected_behavior,
                "expected_keywords": c.expected_keywords,
                "expected_tool_calls": c.expected_tool_calls,
                "difficulty": c.difficulty,
                "tags": c.tags,
                "is_active": c.is_active,
            }
            for c in cases
        ],
    }


@router.post("/datasets/{slug}/run")
async def run_dataset(
    slug: str,
    payload: RunRequest = RunRequest(),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
):
    """Execute an eval run for a dataset."""
    from modules.models import EvalDataset
    from modules.evals.runner import run_eval_dataset

    dataset = db.query(EvalDataset).filter(EvalDataset.slug == slug).first()
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")

    result = run_eval_dataset(
        db,
        dataset.id,
        agent_slug_override=payload.agent_slug_override,
        model_override=payload.model_override,
        triggered_by="api",
    )

    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])

    return result


@router.get("/datasets/{slug}/runs")
async def list_runs(
    slug: str,
    limit: int = Query(20, le=100),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
):
    """List eval runs for a dataset, newest first."""
    from modules.models import EvalDataset, EvalRun

    dataset = db.query(EvalDataset).filter(EvalDataset.slug == slug).first()
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")

    runs = (
        db.query(EvalRun)
        .filter(EvalRun.dataset_id == dataset.id)
        .order_by(EvalRun.created_at.desc())
        .limit(limit)
        .all()
    )

    return {
        "dataset_slug": slug,
        "baseline_run_id": dataset.baseline_run_id,
        "runs": [
            {
                "id": r.id,
                "status": r.status,
                "agent_slug": r.agent_slug,
                "model": r.model,
                "overall_score": r.overall_score,
                "passed_cases": r.passed_cases,
                "failed_cases": r.failed_cases,
                "skipped_cases": r.skipped_cases,
                "total_tokens": r.total_tokens,
                "total_cost_usd": r.total_cost_usd,
                "duration_ms": r.duration_ms,
                "baseline_delta": r.baseline_delta,
                "regression_severity": r.regression_severity,
                "triggered_by": r.triggered_by,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "is_baseline": r.id == dataset.baseline_run_id,
            }
            for r in runs
        ],
    }


@router.get("/runs/{run_id}")
async def get_run(
    run_id: int,
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
):
    """Get a run with all per-case results."""
    from modules.models import EvalRun, EvalResult, EvalTestCase

    run = db.query(EvalRun).filter(EvalRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")

    results = (
        db.query(EvalResult, EvalTestCase)
        .join(EvalTestCase, EvalResult.test_case_id == EvalTestCase.id)
        .filter(EvalResult.run_id == run_id)
        .all()
    )

    return {
        "id": run.id,
        "dataset_id": run.dataset_id,
        "agent_slug": run.agent_slug,
        "model": run.model,
        "status": run.status,
        "overall_score": run.overall_score,
        "passed_cases": run.passed_cases,
        "failed_cases": run.failed_cases,
        "total_tokens": run.total_tokens,
        "total_cost_usd": run.total_cost_usd,
        "duration_ms": run.duration_ms,
        "baseline_delta": run.baseline_delta,
        "regression_severity": run.regression_severity,
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "results": [
            {
                "test_case_name": tc.name,
                "input_text": tc.input_text[:200],
                "expected_behavior": tc.expected_behavior[:200],
                "response_text": r.response_text[:500] if r.response_text else None,
                "scores": r.scores,
                "overall_score": r.overall_score,
                "passed": r.passed,
                "reasoning": r.reasoning,
                "keyword_hits": r.keyword_hits,
                "tool_call_hits": r.tool_call_hits,
                "tokens_used": r.tokens_used,
                "latency_ms": r.latency_ms,
                "error": r.error,
            }
            for r, tc in results
        ],
    }


@router.post("/promote")
async def promote_conversation(
    payload: PromoteRequest,
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
):
    """Promote a production conversation turn into an eval test case."""
    from modules.models import Conversation, Message, EvalDataset, EvalTestCase

    # Find the conversation
    conv = db.query(Conversation).filter(Conversation.id == payload.conversation_id).first()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    # Find or create dataset
    dataset = db.query(EvalDataset).filter(EvalDataset.slug == payload.dataset_slug).first()
    if not dataset:
        raise HTTPException(status_code=404, detail=f"Dataset '{payload.dataset_slug}' not found. Create it first.")

    # Get the last user message as input
    messages = (
        db.query(Message)
        .filter(Message.conversation_id == conv.id)
        .order_by(Message.created_at.desc())
        .limit(5)
        .all()
    )
    user_msg = next((m for m in reversed(messages) if m.role == "user"), None)
    if not user_msg:
        raise HTTPException(status_code=400, detail="No user message found in conversation")

    # Create test case
    case = EvalTestCase(
        dataset_id=dataset.id,
        name=payload.test_case_name,
        input_text=user_msg.content[:5000] if isinstance(user_msg.content, str) else str(user_msg.content)[:5000],
        expected_behavior=payload.expected_behavior,
        expected_keywords=payload.expected_keywords,
        tags=["promoted", f"conversation:{conv.id}"],
        order_index=db.query(EvalTestCase).filter(EvalTestCase.dataset_id == dataset.id).count(),
    )
    db.add(case)
    db.commit()

    return {
        "test_case_id": case.id,
        "dataset_slug": dataset.slug,
        "name": case.name,
        "source_conversation_id": conv.id,
    }


@router.patch("/datasets/{slug}/baseline")
async def set_baseline(
    slug: str,
    payload: SetBaselineRequest,
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
):
    """Set the baseline run for a dataset (used for regression comparison)."""
    from modules.models import EvalDataset, EvalRun

    dataset = db.query(EvalDataset).filter(EvalDataset.slug == slug).first()
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")

    run = db.query(EvalRun).filter(EvalRun.id == payload.run_id, EvalRun.dataset_id == dataset.id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found in this dataset")

    dataset.baseline_run_id = run.id
    db.commit()

    return {"dataset_slug": slug, "baseline_run_id": run.id, "baseline_score": run.overall_score}
