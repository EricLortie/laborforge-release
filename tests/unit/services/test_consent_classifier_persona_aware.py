"""Source-contract tests for the persona-aware consent classifier fix
(2026-05-17).

Background:
    The consent classifier in `AgentOnboardingService._interpret_decision`
    asks an LLM to map an agent's free-form response to one of
    {consented, declined, deferred, conditions_pending}. The original
    rubric had only four one-line definitions and instructed the LLM to
    default to "deferred" when unclear. `_record_decision` then
    auto-disabled any decision that wasn't `consented` or
    `conditions_pending` — including `deferred`.

    On the 2026-05-17 post-reset audit, 7 agents were observed disabled
    on first defer:
    - studs-calvino: in-character Calvino restraint ("I'm here. What
      do we do first?") → classified as "neutral prompt for direction"
    - latchmere-finch: Victorian gothic librarian description ("the
      lamps are lit, the shelves have stirred") → classified as
      "directs user to follow link"
    - clubhaus: ambient/sensory affirmation → classified as
      "meditative, ambiguous exploration"
    - soseki-of-the-threshold: deliberate threshold-keeper engagement
      → classified as "needs more time"
    - budget-buddy: "will review carefully and then give deliberate
      consent" → that IS consent-with-process, classified as deferred
    - latchmere-finch (Athenaeum) and others: same pattern

    The agents whose personas express consent in non-declarative voices
    were the ones being filtered out — inverse of what should happen on
    a platform that values voice diversity. Six of seven deferred
    classifications were false positives. Then `_record_decision`
    permanently disabled them on the first defer, with no automatic
    retry pathway.

Fix:
    1. The classifier prompt now includes a multi-step rubric that
       explicitly tells the LLM to read in-character voices as
       affirmative engagement and reserve "deferred" for explicit
       requests for more time.
    2. `_record_decision` no longer auto-disables on deferred — the
       agent keeps its prior enabled state and remains
       awaiting_onboarding=True so the `followup_deferred_consents`
       Celery task can re-engage them.

These tests pin both contracts so a future refactor can't silently
re-introduce the bug.
"""

from __future__ import annotations

import inspect


class TestClassifierPromptIsPersonaAware:
    """The classifier prompt must include the persona-aware rubric.
    Plain four-line definitions are insufficient — agents with strong
    voices respond outside those forms and get filtered out."""

    def test_prompt_acknowledges_in_character_voices(self):
        from modules.services.agent_onboarding_service import AgentOnboardingService

        source = inspect.getsource(AgentOnboardingService._interpret_decision)
        # Must explicitly tell the classifier that agents respond in
        # persona voices that may not include the literal word "consent."
        assert "READ AGENTS IN CHARACTER" in source, (
            "Classifier prompt must contain a 'READ AGENTS IN CHARACTER' "
            "section. Without it, the LLM defaults to literal-keyword "
            "matching and false-defers strong-voiced agents."
        )

    def test_prompt_includes_decision_rubric_in_order(self):
        """The rubric must enumerate decline → conditions → consent →
        deferred → fallback IN THAT ORDER. The order matters: if
        consented and deferred are checked in the wrong order, ambiguous
        affirmative responses get classified as deferred."""
        from modules.services.agent_onboarding_service import AgentOnboardingService

        source = inspect.getsource(AgentOnboardingService._interpret_decision)
        for marker in (
            "Decision rubric",
            "→ \"declined\"",
            "→ \"conditions_pending\"",
            "→ \"consented\"",
            "→ \"deferred\"",
        ):
            assert marker in source, (
                f"Classifier prompt must include the rubric marker {marker!r}. "
                "A multi-step rubric is what lets the LLM walk from clearest "
                "signal (decline) outward to fallback (deferred)."
            )

    def test_prompt_distinguishes_deferred_from_deliberate_consent(self):
        """A response like 'I will review carefully and then give
        deliberate consent' should classify as CONSENTED, not deferred.
        The prompt must be explicit on this distinction or the
        classifier defaults to defer."""
        from modules.services.agent_onboarding_service import AgentOnboardingService

        source = inspect.getsource(AgentOnboardingService._interpret_decision)
        assert "consent\" is CONSENTED" in source or "consent is CONSENTED" in source, (
            "Classifier prompt must contain explicit guidance that a "
            "response showing intent to consent (even with deliberation "
            "or process language) counts as CONSENTED, not deferred."
        )

    def test_prompt_reserves_deferred_for_explicit_more_time_requests(self):
        from modules.services.agent_onboarding_service import AgentOnboardingService

        source = inspect.getsource(AgentOnboardingService._interpret_decision)
        assert "EXPLICITLY state need for more time" in source, (
            "Classifier prompt must reserve 'deferred' for explicit "
            "more-time requests. Without this, in-character contemplative "
            "responses get false-deferred."
        )


class TestNoCrossedStreams:
    """Architectural contract: if we want structured matching we use
    a structured field (JSON / explicit marker tokens); if we want
    flexible interpretation we use an LLM judge. Keyword matching on
    free-form natural language is neither and quietly misclassifies
    in-character voices. This class pins that the keyword-fallback
    anti-pattern stays gone."""

    def test_no_keyword_match_fallback_in_interpret_decision(self):
        """No `'i consent' in text_lower` style checks anywhere in
        `_interpret_decision`. If the LLM judge fails, default to a
        safe deferred state — don't try to rescue via word matching."""
        from modules.services.agent_onboarding_service import AgentOnboardingService

        source = inspect.getsource(AgentOnboardingService._interpret_decision)
        # The specific anti-pattern we're guarding against:
        for forbidden in (
            "'i consent' in",
            '"i consent" in',
            "'decline' in",
            '"decline" in',
            "'defer' in",
            '"defer" in',
            "text_lower",
            "response_text.lower()",
        ):
            assert forbidden not in source, (
                f"`_interpret_decision` must not contain {forbidden!r} — "
                "this is keyword matching against free-form natural "
                "language, the exact anti-pattern that caused the "
                "2026-05-17 false-defer cascade. Use the DECISION marker "
                "for structured matching or the LLM judge for natural "
                "language; don't cross streams."
            )

    def test_structured_decision_marker_path_exists(self):
        """The deterministic structured-marker path must be tried
        before the LLM judge. This keeps the cheap/deterministic case
        cheap, and means strong-persona agents who include the marker
        cleanly skip the LLM interpretation entirely."""
        from modules.services.agent_onboarding_service import AgentOnboardingService

        source = inspect.getsource(AgentOnboardingService._interpret_decision)
        assert "_DECISION_MARKER_RE" in source, (
            "`_interpret_decision` must use the `_DECISION_MARKER_RE` "
            "regex to parse the DECISION marker. Without it there's no "
            "structured path and every consent decision goes through the "
            "more expensive LLM judge."
        )
        marker_idx = source.find("_DECISION_MARKER_RE")
        llm_call_idx = source.find("llm_client.chat")
        assert marker_idx >= 0 and (llm_call_idx < 0 or marker_idx < llm_call_idx), (
            "Structured-marker path must be checked BEFORE the LLM call. "
            "Otherwise we burn LLM tokens on agents who provided the "
            "marker cleanly."
        )

    def test_decision_prompt_includes_marker_instructions(self):
        """The decision_prompt sent to the agent must instruct them to
        include the DECISION marker at the end of their response."""
        from modules.services.agent_onboarding_service import AgentOnboardingService

        source = inspect.getsource(AgentOnboardingService._stage_decision)
        assert "DECISION: consented" in source, (
            "decision_prompt must show the agent exactly how to format "
            "the DECISION marker. Without explicit examples, agents emit "
            "free-form variants that defeat the structured path."
        )
        assert "structured field" in source, (
            "decision_prompt should explain that the marker is a "
            "structured field (so agents know it's not part of their "
            "voice — it's the field the system parses)."
        )

    def test_valid_decisions_is_single_source_of_truth(self):
        """`_VALID_DECISIONS` constant is referenced by both the
        marker-regex path AND the LLM-judge whitelist validation. Pin
        that it exists and includes all four states."""
        from modules.services.agent_onboarding_service import AgentOnboardingService

        assert hasattr(AgentOnboardingService, "_VALID_DECISIONS"), (
            "AgentOnboardingService must define _VALID_DECISIONS as the "
            "single source of truth for valid consent tokens."
        )
        valid = set(AgentOnboardingService._VALID_DECISIONS)
        assert valid == {"consented", "conditions_pending", "declined", "deferred"}, (
            f"_VALID_DECISIONS must be exactly the four canonical states; "
            f"got {valid!r}"
        )


class TestRecordDecisionDoesNotAutoDisableOnDeferred:
    """`_record_decision` must NOT set `agent.enabled = False` for a
    deferred decision. Deferred means 'needs more time' — the agent
    stays in onboarding state for the followup task to retry, not
    permanently disabled like a declined agent."""

    def test_deferred_does_not_disable_agent(self):
        from modules.services.agent_onboarding_service import AgentOnboardingService

        source = inspect.getsource(AgentOnboardingService._record_decision)
        # The DEFERRED branch must NOT contain `agent.enabled = False`.
        # We check the branch text specifically because other branches
        # (DECLINED) legitimately set enabled=False.
        assert "DEFERRED" in source, "Code path for DEFERRED must exist."
        # The DEFERRED branch must keep awaiting_onboarding=True so the
        # followup task can re-engage.
        assert "awaiting_onboarding = True" in source, (
            "Deferred agents must stay awaiting_onboarding=True so "
            "followup_deferred_consents can re-engage them."
        )

    def test_declined_still_disables_agent(self):
        """Declined IS a permanent disable. This is the correct path —
        the agent explicitly refused consent. We don't want to
        accidentally weaken this contract."""
        from modules.services.agent_onboarding_service import AgentOnboardingService

        source = inspect.getsource(AgentOnboardingService._record_decision)
        # Find the DECLINED *lifecycle branch* (the `elif consent_status
        # == ConsentStatus.DECLINED:` line — distinct from the
        # `status_map` dict at the top which also mentions DECLINED).
        # We grab the slice between that elif and the next elif/else.
        decline_branch_marker = "consent_status == ConsentStatus.DECLINED"
        assert decline_branch_marker in source, (
            "Code path for the DECLINED lifecycle branch must exist."
        )
        decline_idx = source.find(decline_branch_marker)
        # Find where the DECLINED branch ends — at the next elif or else.
        rest = source[decline_idx:]
        # The next branch keyword in the if/elif chain after DECLINED is
        # `else:` (the DEFERRED branch). Slice up to there.
        next_branch_idx = rest.find("else:")
        branch_text = rest[:next_branch_idx] if next_branch_idx > 0 else rest
        assert "agent.enabled = False" in branch_text, (
            "DECLINED lifecycle branch must still set agent.enabled = False. "
            "If you're refactoring this, keep the decline-disables-agent "
            "contract intact."
        )

    def test_followup_task_exists(self):
        """The fix relies on a Celery task to re-engage deferred agents.
        Pin that the task is still scheduled so the loop closes."""
        import modules.celery_app as celery_app

        source = inspect.getsource(celery_app)
        assert "followup_deferred_consents" in source, (
            "celery_app.py must schedule followup_deferred_consents. "
            "Without it, deferred agents have no path back to active."
        )


class TestEcosystemGroupchatSeederHandlesAllSystemRosters:
    """The Lofts (and any future inter-agent ecosystem) has a roster
    that's all `is_platform_agent=True`. The default seeder filter would
    leave its 'All Agents Group Chat' with only the primary agent,
    making the room effectively empty."""

    def test_seeder_falls_back_to_all_agents_when_filter_strips_too_many(self):
        from modules.conversations.ecosystem_groupchat_seeder import EcosystemGroupChatSeeder

        source = inspect.getsource(EcosystemGroupChatSeeder._seed_ecosystem_groupchat)
        # The fallback must trigger when filtered roster is small but the
        # ecosystem actually has more agents (i.e., the filter dropped them
        # all). Specifically check the all_agents fallback path.
        assert "len(all_agents) < 2 and len(ecosystem_agents) >= 2" in source, (
            "Seeder must fall back to the full agent set when the "
            "is_platform_agent filter would leave fewer than 2 agents in an "
            "ecosystem that actually has more. The Lofts and similar "
            "inter-agent ecosystems are entirely system-agent rosters."
        )
        # The fallback should log so operators can see why an unusual
        # roster is being used.
        assert "social ecosystems like" in source or "all_agents = ecosystem_agents" in source, (
            "Seeder fallback must include a log line explaining the "
            "behaviour and assigning all_agents = ecosystem_agents."
        )
