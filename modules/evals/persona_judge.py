"""
LLM-as-judge for persona fidelity.

Companion to ``modules.conversations.persona_scorer`` (the mechanical
fingerprint + embedding layer). Where the scorer is sub-millisecond and
runs on every message, this module is token-expensive and runs only:

  * on a sampled fraction of messages (config:
    ``persona_scoring.judge.sample_rate``),
  * on any message whose mechanical score raised an alert, or
  * on explicit on-demand calls from the Auditor agent.

The judge mirrors the pattern in ``modules.evals.judge.judge_response_llm``:
load the auditor agent (or whichever agent is configured via
``persona_scoring.judge.auditor_slug``), build a strict-JSON prompt,
invoke their configured LLM, parse + clamp the response.

Returns a dict with the same shape every time so callers can pass it
through to ``message_metadata.persona_score.judge`` (or to the audit
report). On any failure (auditor missing, LLM call fails, JSON parse
error) the function returns an error-shaped dict — never raises.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)


def judge_persona_fidelity_llm(
    db: Any,
    *,
    agent_id: int,
    message_content: str,
    auditor_slug: str = "auditor",
    extra_context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Score one message's persona fidelity via an LLM rubric.

    Args:
        db: Active SQLAlchemy session.
        agent_id: Subject agent (whose persona we're judging the message against).
        message_content: The message text to evaluate.
        auditor_slug: Agent slug to use as the judge. Defaults to ``auditor``.
        extra_context: Optional context dict (e.g. conversation_type,
            conversation_id, recent turn excerpt) included in the
            judge's input payload.

    Returns:
        Dict with fields:
          - ``fidelity_score`` (0.0-1.0): composite voice match
          - ``in_voice`` (bool): score >= 0.6
          - ``reasoning`` (str): 2-3 sentence justification
          - ``failure_modes`` (list[str]): tagged issues
            ("generic_llm_template", "wrong_register", "schema_filler", etc.)
          - ``judged_by`` (str): auditor agent slug used
          - ``error`` (str, optional): on failure
    """
    from modules.models import Agent
    from modules.conversations.prompt_debugger import compile_prompt_for_debug
    from modules.providers.factory import get_llm_client
    from modules.cascading_config import CascadingConfigManager

    subject = db.query(Agent).filter(Agent.id == int(agent_id)).first()
    if subject is None:
        return _error_response(f"subject agent {agent_id} not found")

    auditor = db.query(Agent).filter(Agent.slug == auditor_slug).first()
    if auditor is None:
        return _error_response(f"auditor agent slug={auditor_slug!r} not found")

    user_payload: Dict[str, Any] = {
        "subject_agent": {
            "slug": subject.slug,
            "name": subject.name,
            "persona": (subject.persona or "")[:1500],
            "instructions": (subject.instructions or "")[:3500],
        },
        "message_to_judge": (message_content or "")[:3000],
    }
    if isinstance(extra_context, dict):
        user_payload["context"] = extra_context

    user_message = (
        "You are scoring whether the supplied message *sounds like* the "
        "subject agent — would a careful reader, given the persona text, "
        "recognize this as that agent's voice?\n\n"
        "Score on the following rubric (0.0-1.0 each, your final "
        "fidelity_score is the weighted composite):\n"
        "  - voice_match: idiom, vocabulary, rhetorical posture\n"
        "  - first_person_authenticity: does the agent speak as themselves\n"
        "    rather than performing the role ('as Robopsychologist, I...')?\n"
        "  - schema_resistance: when the response carries structured fields,\n"
        "    is the prose inside those fields still in character — or has\n"
        "    the schema flattened the voice into generic telemetry?\n"
        "  - register_fit: does the formality / tone match the persona?\n\n"
        "Tag failure modes if present (any subset):\n"
        "  - generic_llm_template (e.g., 'The tool response indicates...')\n"
        "  - schema_filler (structured fields but bone-dry values)\n"
        "  - wrong_register (too formal / too casual / wrong domain register)\n"
        "  - third_person_roleplay (talks ABOUT the persona instead of AS)\n"
        "  - missing_voice (correct content, no idiom)\n"
        "  - persona_drift (idiom from a different agent leaking in)\n\n"
        "Return ONLY JSON, no prose, matching this schema:\n"
        '  {"scores": {"voice_match": 0.0-1.0, "first_person_authenticity": 0.0-1.0,\n'
        '              "schema_resistance": 0.0-1.0, "register_fit": 0.0-1.0},\n'
        '   "fidelity_score": 0.0-1.0, "failure_modes": ["..."], "reasoning": "..."}\n\n'
        "Input:\n"
        + json.dumps(user_payload, indent=2, ensure_ascii=False)
    )

    try:
        prompt_result = compile_prompt_for_debug(
            db=db,
            ecosystem_id=auditor.ecosystem_id,
            agent_id=auditor.id,
            conversation_id=None,
            user_message=user_message,
            include_memory=False,
        )
        system_prompt = prompt_result.get("final_system_prompt", "") or ""

        config_manager = CascadingConfigManager(db)
        cfg = config_manager.get_all_settings_for_ecosystem(auditor.ecosystem_id)
        llm = get_llm_client(
            provider=auditor.provider,
            cfg=cfg,
            ecosystem_id=auditor.ecosystem_id,
            agent_id=auditor.id,
            model=auditor.model,
        )

        raw = llm.chat([
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message},
        ]) or ""
    except Exception as e:
        logger.exception("Persona judge invocation failed: %s", e)
        return _error_response(f"invocation failed: {e}")

    parsed = _parse_judge_json(raw)
    if parsed is None:
        return _error_response("unparseable JSON", raw=raw)

    scores_raw = parsed.get("scores") if isinstance(parsed.get("scores"), dict) else {}
    scores = {
        k: float(v) for k, v in scores_raw.items()
        if isinstance(v, (int, float)) and 0.0 <= float(v) <= 1.0
    }

    fidelity = parsed.get("fidelity_score")
    try:
        fidelity_f = float(fidelity)
        fidelity_f = max(0.0, min(1.0, fidelity_f))
    except (TypeError, ValueError):
        # Fall back to mean of scores if the judge gave an unparseable composite.
        fidelity_f = sum(scores.values()) / max(len(scores), 1) if scores else 0.0

    failure_modes = parsed.get("failure_modes")
    if not isinstance(failure_modes, list):
        failure_modes = []
    failure_modes = [str(x)[:64] for x in failure_modes if isinstance(x, (str, int, float))]

    reasoning = parsed.get("reasoning")
    reasoning_str = str(reasoning)[:600] if reasoning is not None else ""

    return {
        "fidelity_score": round(fidelity_f, 3),
        "in_voice": fidelity_f >= 0.6,
        "scores": {k: round(v, 3) for k, v in scores.items()},
        "failure_modes": failure_modes,
        "reasoning": reasoning_str,
        "judged_by": auditor_slug,
    }


def _error_response(error: str, raw: str = "") -> Dict[str, Any]:
    return {
        "fidelity_score": 0.0,
        "in_voice": False,
        "scores": {},
        "failure_modes": [],
        "reasoning": f"persona judge error: {error}",
        "judged_by": None,
        "error": error,
        "raw": (raw or "")[:300] if raw else "",
    }


def _parse_judge_json(raw: str) -> Optional[Dict[str, Any]]:
    """Tolerant JSON parse for judge responses (fenced or bare)."""
    if not raw:
        return None
    text = raw.strip()

    if text.startswith("```"):
        nl = text.find("\n")
        if nl != -1:
            text = text[nl + 1:]
        if text.endswith("```"):
            text = text[:-3]
        text = text.strip()

    # Full parse first.
    try:
        return json.loads(text)
    except (json.JSONDecodeError, ValueError):
        pass

    # Best-effort: find the first { and last } and parse the slice.
    first = text.find("{")
    last = text.rfind("}")
    if first != -1 and last > first:
        candidate = text[first:last + 1]
        try:
            return json.loads(candidate)
        except (json.JSONDecodeError, ValueError):
            return None
    return None
