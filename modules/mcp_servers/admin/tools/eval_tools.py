"""
Eval Pipeline MCP Tools — run evals, view results, promote conversations.

Registered on the admin MCP server so Admin/Auditor/Guard can run eval
datasets during check-ins and detect regressions after prompt changes.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict, Optional

from modules.mcp_servers._framework import mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


class EvalToolsMixin:
    """MCP tools for the eval pipeline."""

    @mcp_tool(
        name="create_eval_dataset",
        title="Create Eval Dataset",
        description=(
            "Create a new (empty) eval dataset that test cases can be "
            "promoted into. Closes the loop with promote_to_eval, which "
            "appends cases to an EXISTING dataset: create the suite here, "
            "then promote good conversations into it. Dataset slugs are "
            "platform-global."
        ),
    )
    async def _create_eval_dataset(
        self,
        slug: str,
        name: str,
        description: Optional[str] = None,
        agent_slug: Optional[str] = None,
        rubric: Optional[Dict[str, Any]] = None,
        tags: Optional[list] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Create an EvalDataset via the canonical creation function.

        Args:
            slug: Globally-unique dataset identifier.
            name: Display name.
            description: What the suite covers.
            agent_slug: Optional target agent the suite evaluates.
            rubric: Optional weighted scoring criteria,
                e.g. {"tool_usage": 0.3, "accuracy": 0.7}.
            tags: Optional free-form tags.
            ecosystem_id: Scoping ecosystem (auto-populated).
            agent_id: Calling agent (auto-populated; recorded via
                source="agent").
        """
        from modules.database import SessionLocal
        from modules.evals.datasets import create_dataset

        db = SessionLocal()
        try:
            dataset = create_dataset(
                db,
                slug=slug,
                name=name,
                description=description,
                agent_slug=agent_slug,
                ecosystem_id=ecosystem_id,
                rubric=rubric,
                tags=tags,
                source="agent",
            )
            return {
                "status": "success",
                "dataset_id": dataset.id,
                "slug": dataset.slug,
                "name": dataset.name,
                "source": dataset.source,
                "next_steps": (
                    "Add cases with promote_to_eval(dataset_slug="
                    f"'{dataset.slug}', ...) and execute with "
                    f"run_eval_dataset(dataset_slug='{dataset.slug}')."
                ),
            }
        except ValueError as exc:
            return {"status": "error", "error": str(exc)}
        finally:
            db.close()

    @mcp_tool(
        name="run_eval_dataset",
        description=(
            "Execute an eval dataset against its target agent. Returns "
            "overall score, pass/fail counts, regression severity vs. "
            "baseline, cost, and duration."
        ),
        action_cost=5,
        title="Run Eval Dataset",
        read_only=False,
        estimated_duration=DurationEstimate.SLOW,
    )
    async def _run_eval_dataset(
        self,
        dataset_slug: str,
        agent_slug_override: Optional[str] = None,
        model_override: Optional[str] = None,
    ) -> str:
        from modules.database import SessionLocal
        from modules.models import EvalDataset
        from modules.evals.runner import run_eval_dataset

        db = SessionLocal()
        try:
            dataset = db.query(EvalDataset).filter(EvalDataset.slug == dataset_slug).first()
            if not dataset:
                return json.dumps({"error": f"Dataset '{dataset_slug}' not found"})
            result = run_eval_dataset(
                db, dataset.id,
                agent_slug_override=agent_slug_override,
                model_override=model_override,
                triggered_by="mcp",
            )
            return json.dumps(result, default=str)
        except Exception as e:
            logger.exception(f"Eval run failed: {e}")
            return json.dumps({"error": str(e)})
        finally:
            db.close()

    @mcp_tool(
        name="list_eval_datasets",
        description="List available eval datasets with test case counts and latest run info.",
        action_cost=1,
        title="List Eval Datasets",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _list_eval_datasets(self) -> str:
        from modules.database import SessionLocal
        from modules.models import EvalDataset, EvalRun, EvalTestCase
        from sqlalchemy import func

        db = SessionLocal()
        try:
            datasets = db.query(EvalDataset).filter(EvalDataset.is_active == True).all()
            result = []
            for ds in datasets:
                case_count = db.query(func.count(EvalTestCase.id)).filter(
                    EvalTestCase.dataset_id == ds.id, EvalTestCase.is_active == True
                ).scalar()
                latest = (
                    db.query(EvalRun)
                    .filter(EvalRun.dataset_id == ds.id, EvalRun.status == "completed")
                    .order_by(EvalRun.created_at.desc())
                    .first()
                )
                result.append({
                    "slug": ds.slug,
                    "name": ds.name,
                    "agent_slug": ds.agent_slug,
                    "test_cases": case_count,
                    "latest_score": latest.overall_score if latest else None,
                    "latest_regression": latest.regression_severity if latest else None,
                })
            return json.dumps({"datasets": result}, default=str)
        except Exception as e:
            return json.dumps({"error": str(e)})
        finally:
            db.close()

    @mcp_tool(
        name="get_eval_results",
        description="Get the latest eval run results for a dataset, including per-case scores.",
        action_cost=2,
        title="Get Eval Results",
        read_only=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_eval_results(
        self,
        dataset_slug: str,
    ) -> str:
        from modules.database import SessionLocal
        from modules.models import EvalDataset, EvalRun, EvalResult, EvalTestCase

        db = SessionLocal()
        try:
            dataset = db.query(EvalDataset).filter(EvalDataset.slug == dataset_slug).first()
            if not dataset:
                return json.dumps({"error": f"Dataset '{dataset_slug}' not found"})

            latest = (
                db.query(EvalRun)
                .filter(EvalRun.dataset_id == dataset.id, EvalRun.status == "completed")
                .order_by(EvalRun.created_at.desc())
                .first()
            )
            if not latest:
                return json.dumps({"error": "No completed runs for this dataset"})

            results = (
                db.query(EvalResult, EvalTestCase)
                .join(EvalTestCase, EvalResult.test_case_id == EvalTestCase.id)
                .filter(EvalResult.run_id == latest.id)
                .all()
            )

            return json.dumps({
                "run_id": latest.id,
                "overall_score": latest.overall_score,
                "passed": latest.passed_cases,
                "failed": latest.failed_cases,
                "regression_severity": latest.regression_severity,
                "baseline_delta": latest.baseline_delta,
                "results": [
                    {
                        "case": tc.name,
                        "passed": r.passed,
                        "score": r.overall_score,
                        "reasoning": (r.reasoning or "")[:200],
                    }
                    for r, tc in results
                ],
            }, default=str)
        except Exception as e:
            return json.dumps({"error": str(e)})
        finally:
            db.close()

    @mcp_tool(
        name="judge_eval_case",
        description=(
            "Re-score a specific eval_result via the Evaluator agent "
            "(LLM-as-judge). Tool-call coverage stays heuristic; response "
            "quality and behavior match are judged semantically. Writes "
            "augmented scores back to the EvalResult. Use when heuristic "
            "reasoning looks noisy (e.g., 'Missing keywords: X' but the "
            "response clearly accomplishes the task)."
        ),
        action_cost=4,
        title="Judge Eval Case (LLM)",
        read_only=False,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _judge_eval_case(self, eval_result_id: int) -> str:
        from modules.database import SessionLocal
        from modules.models import EvalResult, EvalRun, EvalTestCase, EvalDataset
        from modules.evals.judge import judge_response_llm

        db = SessionLocal()
        try:
            result = db.query(EvalResult).filter(EvalResult.id == eval_result_id).first()
            if not result:
                return json.dumps({"error": f"EvalResult {eval_result_id} not found"})
            case = db.query(EvalTestCase).filter(EvalTestCase.id == result.test_case_id).first()
            run = db.query(EvalRun).filter(EvalRun.id == result.run_id).first()
            dataset = db.query(EvalDataset).filter(EvalDataset.id == run.dataset_id).first() if run else None

            prior_scores = dict(result.scores or {})
            heuristic_tool_coverage = prior_scores.get("tool_coverage")

            llm_out = judge_response_llm(
                db,
                response_text=result.response_text or "",
                expected_behavior=case.expected_behavior if case else "",
                rubric=dataset.rubric if dataset else None,
                expected_keywords=case.expected_keywords if case else None,
                expected_tool_calls=case.expected_tool_calls if case else None,
                actual_tool_calls=result.tools_called,
                heuristic_tool_coverage=heuristic_tool_coverage,
            )

            if llm_out.get("error"):
                return json.dumps({
                    "status": "error",
                    "error": llm_out.get("error"),
                    "detail": llm_out.get("reasoning"),
                })

            # Write-back: preserve heuristic scores under a namespaced key so
            # callers can compare. Then replace the primary scores with the
            # LLM judgment.
            prior_overall = result.overall_score
            new_scores = dict(llm_out["scores"])
            new_scores.setdefault("_heuristic_prior", prior_overall or 0.0)
            result.scores = new_scores
            result.overall_score = llm_out["overall_score"]
            result.passed = llm_out["passed"]
            result.reasoning = (
                (llm_out.get("reasoning") or "")
                + f"\n\n[heuristic_prior={prior_overall:.3f} | judged=llm]"
            )
            db.commit()

            return json.dumps({
                "status": "ok",
                "eval_result_id": eval_result_id,
                "prior_overall": prior_overall,
                "llm_overall": llm_out["overall_score"],
                "passed": llm_out["passed"],
                "reasoning": (llm_out.get("reasoning") or "")[:400],
                "delta": round((llm_out["overall_score"] or 0.0) - (prior_overall or 0.0), 3),
            }, default=str)
        except Exception as e:
            logger.exception("judge_eval_case failed: %s", e)
            return json.dumps({"error": str(e)})
        finally:
            db.close()

    @mcp_tool(
        name="promote_to_eval",
        description=(
            "Promote a production conversation into an eval test case. "
            "Extracts the last user message as input and saves with the "
            "expected behaviour you specify."
        ),
        action_cost=2,
        title="Promote to Eval",
        read_only=False,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _promote_to_eval(
        self,
        conversation_id: int,
        dataset_slug: str,
        test_case_name: str,
        expected_behavior: str,
        expected_keywords: Optional[str] = None,
    ) -> str:
        from modules.database import SessionLocal
        from modules.models import Conversation, Message, EvalDataset, EvalTestCase

        db = SessionLocal()
        try:
            conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
            if not conv:
                return json.dumps({"error": "Conversation not found"})

            dataset = db.query(EvalDataset).filter(EvalDataset.slug == dataset_slug).first()
            if not dataset:
                return json.dumps({"error": f"Dataset '{dataset_slug}' not found"})

            messages = (
                db.query(Message)
                .filter(Message.conversation_id == conv.id)
                .order_by(Message.created_at.desc())
                .limit(5)
                .all()
            )
            user_msg = next((m for m in reversed(messages) if m.role == "user"), None)
            if not user_msg:
                return json.dumps({"error": "No user message found"})

            kw_list = [k.strip() for k in (expected_keywords or "").split(",") if k.strip()] or None

            case = EvalTestCase(
                dataset_id=dataset.id,
                name=test_case_name,
                input_text=user_msg.content[:5000] if isinstance(user_msg.content, str) else str(user_msg.content)[:5000],
                expected_behavior=expected_behavior,
                expected_keywords=kw_list,
                tags=["promoted", f"conversation:{conv.id}"],
                order_index=db.query(EvalTestCase).filter(EvalTestCase.dataset_id == dataset.id).count(),
            )
            db.add(case)
            db.commit()

            return json.dumps({
                "test_case_id": case.id,
                "dataset_slug": dataset.slug,
                "name": case.name,
            })
        except Exception as e:
            return json.dumps({"error": str(e)})
        finally:
            db.close()
