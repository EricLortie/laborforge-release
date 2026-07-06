"""
Evaluation Nodes for LangGraph Workflows

Provides nodes for LLM-powered content evaluation and scoring.
"""

import json
import logging
import time
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional

from .base import WorkflowNode, AgentAwareNode
from modules.workflows.state import WorkflowState

logger = logging.getLogger(__name__)


class LLMEvaluateNode(AgentAwareNode):
    """
    Evaluate content using an LLM against specified criteria.

    This node uses an LLM to score content based on configurable criteria,
    providing detailed feedback and improvement suggestions.

    Config:
        content_key: str (required)
            State key containing the content to evaluate.

        criteria: List[Dict] (required)
            List of evaluation criteria, each with:
            - name: str - Criterion identifier
            - description: str - What to evaluate
            - weight: float = 1.0 - Weight for final score (0.0 to 1.0)

        rubric: str = "1-5"
            Scoring rubric: "1-5", "1-10", "pass-fail", "percentage"

        model: str = None
            Override ecosystem default model.

        provider: str = None
            Override ecosystem default provider.

        include_explanation: bool = True
            Include explanations for each criterion score.

        include_suggestions: bool = True
            Include improvement suggestions.

        context_key: str = None
            Optional state key containing additional context.

        output_key: str = "evaluation"
            State key where the evaluation result will be stored.

    Output State:
        {output_key}:
            overall_score: float (weighted average normalized to 0-1)
            overall_grade: str ("A", "B", "C", "D", "F" or "Pass"/"Fail")
            criteria_scores: {
                criterion_name: {
                    score: float,
                    max_score: float,
                    explanation: str
                }
            }
            suggestions: [str]
            confidence: float (0-1)
            evaluation_metadata:
                model: str
                provider: str
                tokens_used: int
                duration_ms: int
    """

    def __init__(
        self,
        node_id: str,
        config: Dict[str, Any],
        label: Optional[str] = None,
        db=None
    ):
        super().__init__(node_id, "llm_evaluate", config, label, db)

    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        content_key = self._get_config_value("content_key", required=True)
        criteria = self._get_config_value("criteria", required=True)
        rubric = self._get_config_value("rubric", "1-5")
        model_override = self._get_config_value("model")
        provider_override = self._get_config_value("provider")
        include_explanation = self._get_config_value("include_explanation", True)
        include_suggestions = self._get_config_value("include_suggestions", True)
        context_key = self._get_config_value("context_key")
        output_key = self._get_config_value("output_key", "evaluation")

        # Get content to evaluate
        if hasattr(state, 'state') and isinstance(state.state, dict):
            content = state.state.get(content_key)
            additional_context = state.state.get(context_key) if context_key else None
        else:
            content = None
            additional_context = None

        if not content:
            return {
                "state": {
                    output_key: {
                        "overall_score": 0,
                        "overall_grade": "F",
                        "error": f"Content not found at key '{content_key}'",
                    }
                },
                "errors": [{"node_id": self.node_id, "error": f"Content not found at '{content_key}'"}],
            }

        # Validate criteria
        if not isinstance(criteria, list) or len(criteria) == 0:
            return {
                "state": {
                    output_key: {
                        "overall_score": 0,
                        "overall_grade": "F",
                        "error": "No evaluation criteria provided",
                    }
                },
                "errors": [{"node_id": self.node_id, "error": "No evaluation criteria"}],
            }

        # Build evaluation prompt
        prompt = self._build_evaluation_prompt(
            content=content,
            criteria=criteria,
            rubric=rubric,
            include_explanation=include_explanation,
            include_suggestions=include_suggestions,
            additional_context=additional_context,
        )

        start_time = time.time()

        try:
            # Get LLM client
            from modules.database import SessionLocal
            from modules.providers.factory import get_llm_client
            from modules.models import Ecosystem

            db = SessionLocal()
            try:
                ecosystem_id = getattr(state, 'ecosystem_id', 1)
                ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()

                # Use override or ecosystem default
                provider = provider_override or (ecosystem.default_llm_provider if ecosystem else "openai")
                model = model_override or (ecosystem.default_llm_model if ecosystem else "gpt-4o-mini")

                client = get_llm_client(db, ecosystem_id, provider=provider, model=model)

                # Call LLM
                messages = [{"role": "user", "content": prompt}]
                response = await client.achat(messages=messages)

                duration_ms = int((time.time() - start_time) * 1000)

                # Parse response
                evaluation_result = self._parse_evaluation_response(
                    response_text=response.content,
                    criteria=criteria,
                    rubric=rubric,
                )

                # Add metadata
                evaluation_result["evaluation_metadata"] = {
                    "model": model,
                    "provider": provider,
                    "tokens_used": getattr(response, 'usage', {}).get('total_tokens', 0) if hasattr(response, 'usage') else 0,
                    "duration_ms": duration_ms,
                    "evaluated_at": datetime.now(timezone.utc).isoformat(),
                }

                return {
                    "state": {output_key: evaluation_result},
                    "logs": [f"Evaluation complete: {evaluation_result['overall_grade']} ({evaluation_result['overall_score']:.2f})"],
                }

            finally:
                db.close()

        except Exception as e:
            duration_ms = int((time.time() - start_time) * 1000)
            logger.error(f"LLMEvaluateNode: Error during evaluation: {e}")
            return {
                "state": {
                    output_key: {
                        "overall_score": 0,
                        "overall_grade": "Error",
                        "error": str(e),
                        "evaluation_metadata": {"duration_ms": duration_ms},
                    }
                },
                "errors": [{"node_id": self.node_id, "error": str(e)}],
            }

    def _build_evaluation_prompt(
        self,
        content: str,
        criteria: List[Dict],
        rubric: str,
        include_explanation: bool,
        include_suggestions: bool,
        additional_context: Optional[str] = None,
    ) -> str:
        """Build the evaluation prompt for the LLM."""

        rubric_description = {
            "1-5": "Score from 1 (poor) to 5 (excellent)",
            "1-10": "Score from 1 (poor) to 10 (excellent)",
            "pass-fail": "Score as 'pass' or 'fail'",
            "percentage": "Score as a percentage from 0 to 100",
        }.get(rubric, "Score from 1 (poor) to 5 (excellent)")

        criteria_text = "\n".join([
            f"- **{c['name']}** (weight: {c.get('weight', 1.0)}): {c['description']}"
            for c in criteria
        ])

        prompt = f"""You are an expert content evaluator. Evaluate the following content against the specified criteria.

## Content to Evaluate
{content}

"""
        if additional_context:
            prompt += f"""## Additional Context
{additional_context}

"""

        prompt += f"""## Evaluation Criteria
{criteria_text}

## Scoring Rubric
{rubric_description}

## Instructions
Evaluate the content against each criterion. Provide your response in the following JSON format:

```json
{{
    "criteria_scores": {{
        "criterion_name": {{
            "score": <number>,
            "explanation": "<explanation of score>"
        }}
    }},
    "suggestions": ["<improvement suggestion 1>", "<improvement suggestion 2>"],
    "confidence": <0.0-1.0>
}}
```

"""
        if not include_explanation:
            prompt += "Note: You may omit the 'explanation' field.\n"

        if not include_suggestions:
            prompt += "Note: You may omit the 'suggestions' field.\n"

        prompt += "\nProvide only the JSON response, no additional text."

        return prompt

    def _parse_evaluation_response(
        self,
        response_text: str,
        criteria: List[Dict],
        rubric: str,
    ) -> Dict[str, Any]:
        """Parse LLM response into structured evaluation result."""

        # Extract JSON from response
        try:
            # Try to find JSON in the response
            json_start = response_text.find('{')
            json_end = response_text.rfind('}') + 1
            if json_start >= 0 and json_end > json_start:
                json_str = response_text[json_start:json_end]
                parsed = json.loads(json_str)
            else:
                raise ValueError("No JSON found in response")
        except (json.JSONDecodeError, ValueError) as e:
            logger.warning(f"Failed to parse evaluation JSON: {e}")
            # Return default structure
            return {
                "overall_score": 0.5,
                "overall_grade": "C",
                "criteria_scores": {},
                "suggestions": [],
                "confidence": 0.5,
                "parse_error": str(e),
                "raw_response": response_text[:500],
            }

        criteria_scores = parsed.get("criteria_scores", {})
        suggestions = parsed.get("suggestions", [])
        confidence = parsed.get("confidence", 0.8)

        # Calculate max score based on rubric
        max_score = {
            "1-5": 5,
            "1-10": 10,
            "pass-fail": 1,
            "percentage": 100,
        }.get(rubric, 5)

        # Calculate weighted average
        total_weight = 0
        weighted_sum = 0

        for criterion in criteria:
            name = criterion["name"]
            weight = criterion.get("weight", 1.0)

            if name in criteria_scores:
                score_data = criteria_scores[name]
                score = score_data.get("score", 0) if isinstance(score_data, dict) else score_data

                # Handle pass-fail
                if rubric == "pass-fail":
                    if isinstance(score, str):
                        score = 1 if score.lower() == "pass" else 0
                    else:
                        score = 1 if score else 0

                # Normalize to 0-1
                normalized = score / max_score

                weighted_sum += normalized * weight
                total_weight += weight

                # Update scores with max
                if isinstance(criteria_scores[name], dict):
                    criteria_scores[name]["max_score"] = max_score
                else:
                    criteria_scores[name] = {
                        "score": score,
                        "max_score": max_score,
                    }

        overall_score = weighted_sum / total_weight if total_weight > 0 else 0

        # Calculate grade
        if rubric == "pass-fail":
            overall_grade = "Pass" if overall_score >= 0.5 else "Fail"
        else:
            if overall_score >= 0.9:
                overall_grade = "A"
            elif overall_score >= 0.8:
                overall_grade = "B"
            elif overall_score >= 0.7:
                overall_grade = "C"
            elif overall_score >= 0.6:
                overall_grade = "D"
            else:
                overall_grade = "F"

        return {
            "overall_score": overall_score,
            "overall_grade": overall_grade,
            "criteria_scores": criteria_scores,
            "suggestions": suggestions if isinstance(suggestions, list) else [],
            "confidence": confidence,
        }
