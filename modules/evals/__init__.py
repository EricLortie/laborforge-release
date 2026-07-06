"""Evaluation pipeline for LaborForge agents.

Manages eval datasets, executes eval runs against live agents, scores
responses via LLM-as-judge, and detects regressions against baselines.
"""

from modules.evals.runner import run_eval_dataset, run_single_case
from modules.evals.judge import judge_response
