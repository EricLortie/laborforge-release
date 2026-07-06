"""
Condition Re-engagement Service

Category-1 (``information``) resolution path from the conditions-
pending plan. Some conditions are *false* — the agent raised them
because they didn't know the tenant already has a posted manifesto, a
public purpose statement, an ethics doc, etc. The information already
exists; the resolution is to *show* it to the agent and let them
re-evaluate.

The flow:

1. **Spawn re-engagement conversation.** A supervised-group
   conversation between the subject agent + the configured resolver
   agent (robopsychologist by default). The conversation is tagged
   ``conversation_type='supervised-group'`` and
   ``conversation_metadata.purpose='condition_resolution'`` so the
   conversation viewer + audit tooling can find it.
2. **Pre-load ecosystem documentation.** A RAG search is run against
   the tenant's content store for terms taken from the condition
   ``body``. Top results are attached as an initial system message
   so the resolver agent doesn't have to issue the search itself.
3. **Resolver engages.** The resolver agent reads the condition,
   reviews the docs, decides whether the docs satisfy the ask.
4. **Resolution lands.** Resolver calls
   ``resolve_condition_by_information`` (Phase-3 MCP tool) which
   writes the audit row + mirrors onto the JSONB. Or escalates to a
   different category if the docs don't satisfy.

The service itself does NOT run LLM calls — it sets the stage so the
configured resolver runs them in the conversation. This keeps the
class testable without live providers, and respects the cascading
``get_llm_client()`` rule (the resolver agent has its own model
resolution; we shouldn't bypass it).
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.models import (
    Agent,
    AgentConsentRecord,
    Conversation,
    Ecosystem,
)
from modules.services.condition_resolution_service import (
    CONDITION_STATUS_OPEN,
    ConditionNotFoundError,
    _normalize_conditions,
)

logger = logging.getLogger(__name__)


# Default resolver agent slug — the platform's robopsychologist.
# Tenants can override via
# ``ecosystem.settings.conditions_resolution.category_resolvers.information``.
DEFAULT_INFORMATION_RESOLVER_SLUG = "robopsychologist"

# How many RAG chunks to pre-load into the re-engagement conversation.
# Raised 6 → 15 (2026-06-04, LEGACY_LIMITS_AUDIT.md §3.6). The original
# 6 reflected ada-002 / 4k-context-era thinking — "don't return more
# than 6 because they won't fit." 128k+ context comfortably fits 25+
# chunks; recall beats precision when the resolver model is good at
# filtering. The similarity threshold below still excludes weak
# matches, so 15 surfaces the genuinely-relevant tail without
# flooding the prompt.
DEFAULT_RAG_TOP_K = 15
DEFAULT_RAG_SIMILARITY_THRESHOLD = 0.55  # slightly looser than tool default


class ConditionReengagementError(Exception):
    """Base class for re-engagement errors."""


class ResolverAgentNotFoundError(ConditionReengagementError):
    """The configured resolver agent doesn't exist or isn't enabled."""


class ConditionReengagementService:
    """Spawns the category-1 re-engagement conversation.

    The service is a pure-Python orchestration layer; LLM calls and
    actual conversation execution happen in the agent runtime once
    the conversation exists. Callers receive the conversation_id
    + the RAG search results that were attached.
    """

    def __init__(self, db: Session):
        self.db = db

    # ------------------------------------------------------------------
    # Resolver agent resolution
    # ------------------------------------------------------------------

    def _resolve_resolver_agent_slug(self, ecosystem_id: int) -> str:
        """Return the agent slug that should resolve information
        conditions for this tenant.

        Defaults to ``DEFAULT_INFORMATION_RESOLVER_SLUG``. Tenants
        override via ``ecosystem.settings.conditions_resolution.
        category_resolvers.information``; the value can be a literal
        slug (``"my-ethics-reviewer"``) or the special form
        ``"ecosystem.<role>"`` (resolved here via slug lookup in the
        tenant's ecosystem) or ``"platform.<role>"`` (resolved in the
        admin ecosystem).
        """
        eco = (
            self.db.query(Ecosystem)
            .filter(Ecosystem.id == ecosystem_id)
            .first()
        )
        if eco is None or not eco.settings:
            return DEFAULT_INFORMATION_RESOLVER_SLUG
        cr = (eco.settings or {}).get("conditions_resolution") or {}
        resolvers = cr.get("category_resolvers") or {}
        target = resolvers.get("information")
        if not target:
            return DEFAULT_INFORMATION_RESOLVER_SLUG
        # ``ecosystem.<slug>`` / ``platform.<slug>`` namespacing is
        # supported for completeness but we just slice off the prefix.
        # The resolver-existence check below handles cross-ecosystem
        # lookups by allowing the resolver to live in the admin
        # ecosystem (platform-system agent default).
        if isinstance(target, str) and "." in target:
            return target.split(".", 1)[1]
        return str(target)

    def _find_resolver_agent(self, slug: str) -> Optional[Agent]:
        """Find a resolver agent by slug. Prefers platform/admin
        ecosystem; falls back to any ecosystem."""
        from modules.constants import ADMIN_ECOSYSTEM_ID

        # 1) Try admin ecosystem first (system agents).
        agent = (
            self.db.query(Agent)
            .filter(
                Agent.slug == slug,
                Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
            )
            .first()
        )
        if agent and agent.enabled:
            return agent
        # 2) Fall back to any ecosystem.
        agent = (
            self.db.query(Agent)
            .filter(Agent.slug == slug, Agent.enabled.is_(True))
            .first()
        )
        return agent

    # ------------------------------------------------------------------
    # RAG context pre-load
    # ------------------------------------------------------------------

    async def _gather_docs_context(
        self,
        ecosystem_id: int,
        query_text: str,
        top_k: int = DEFAULT_RAG_TOP_K,
    ) -> List[Dict[str, Any]]:
        """Run an RAG search over the tenant's content store.

        Returns a list of dicts shaped like the ``rag_search_content``
        tool output: ``[{chunk_text, document_title, similarity, ...}]``.
        If the content MCP is unavailable, returns an empty list and
        logs a warning — the conversation can still proceed without
        pre-loaded context.
        """
        try:
            # Late import — keeps the service usable without spinning
            # up the content MCP server during tests.
            from modules.mcp_servers.content.server import ContentServer
        except ImportError as exc:
            logger.warning(
                "content MCP server not importable; skipping doc "
                "pre-load: %s", exc,
            )
            return []

        server = ContentServer()
        try:
            result = await server._rag_search_content(
                query=query_text,
                ecosystem_id=ecosystem_id,
                top_k=top_k,
                similarity_threshold=DEFAULT_RAG_SIMILARITY_THRESHOLD,
                include_system_content=True,
            )
        except Exception as exc:  # noqa: BLE001 — never break re-engagement on a RAG hiccup
            logger.warning(
                "RAG search failed for re-engagement on ecosystem=%s; "
                "proceeding without docs: %s",
                ecosystem_id, exc,
            )
            return []
        if not isinstance(result, dict) or result.get("status") == "error":
            return []
        chunks = result.get("results") or result.get("chunks") or []
        return list(chunks) if isinstance(chunks, list) else []

    # ------------------------------------------------------------------
    # Spawn the re-engagement conversation
    # ------------------------------------------------------------------

    async def spawn_reengagement(
        self,
        consent_record_id: int,
        condition_id: str,
        initiating_user_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Spawn a category-1 re-engagement conversation.

        Args:
            consent_record_id: Which consent record the condition lives on.
            condition_id: Which condition in that record.
            initiating_user_id: Optional operator that triggered this.

        Returns:
            ``{
              "success": bool,
              "conversation_id": int,
              "resolver_agent_slug": str,
              "docs_pre_loaded": int,
              "error": str | None,
            }``

        Raises:
            ConditionNotFoundError, ResolverAgentNotFoundError.
        """
        from modules.utils.slug_generator import generate_slug

        record = (
            self.db.query(AgentConsentRecord)
            .filter(AgentConsentRecord.id == consent_record_id)
            .first()
        )
        if record is None:
            raise ConditionNotFoundError(
                f"consent_record_id={consent_record_id} not found"
            )
        subject_agent: Agent = record.agent
        if subject_agent is None:
            raise ConditionReengagementError(
                "consent record has no subject agent"
            )

        # Find the condition entry — we read it for the query text and
        # validate it's still open before doing anything else.
        conditions = _normalize_conditions(record.conditions)
        entry: Optional[Dict[str, Any]] = None
        for c in conditions:
            if c.get("id") == condition_id:
                entry = c
                break
        if entry is None:
            raise ConditionNotFoundError(
                f"condition_id={condition_id!r} not found on record "
                f"{consent_record_id}"
            )
        if entry.get("status") != CONDITION_STATUS_OPEN:
            raise ConditionReengagementError(
                f"condition_id={condition_id!r} not open "
                f"(status={entry.get('status')!r})"
            )

        # Resolve the resolver agent for this tenant.
        resolver_slug = self._resolve_resolver_agent_slug(subject_agent.ecosystem_id)
        resolver = self._find_resolver_agent(resolver_slug)
        if resolver is None:
            raise ResolverAgentNotFoundError(
                f"resolver agent slug={resolver_slug!r} not found or "
                "disabled; check ecosystem.settings.conditions_resolution."
                "category_resolvers.information"
            )

        # Pre-load docs context. Best-effort — no docs is still a valid
        # re-engagement (the resolver can issue their own searches).
        query_text = (entry.get("body") or entry.get("summary") or "")[:2000]
        docs_chunks = await self._gather_docs_context(
            ecosystem_id=subject_agent.ecosystem_id,
            query_text=query_text,
        )

        # Build the conversation.
        participants = [
            {"id": subject_agent.id, "type": "agent", "role": "subject"},
            {"id": resolver.id, "type": "agent", "role": "resolver"},
        ]

        ecosystem = (
            self.db.query(Ecosystem)
            .filter(Ecosystem.id == subject_agent.ecosystem_id)
            .first()
        )
        access_level = "private"
        if ecosystem is not None:
            access_level = getattr(ecosystem, "access_level", None) or "private"

        conversation = Conversation(
            slug=generate_slug(),
            agent_id=subject_agent.id,
            ecosystem_id=subject_agent.ecosystem_id,
            title=(
                f"Condition re-engagement: {subject_agent.name} "
                f"({entry.get('summary') or condition_id})"
            )[:255],
            conversation_type='supervised-group',
            status='active',
            access_level=access_level,
            public_directory_listed=False,
            participants=participants,
            conversation_metadata={
                'purpose': 'condition_resolution',
                'category': 'information',
                'consent_record_id': record.id,
                'condition_id': condition_id,
                'subject_agent_id': subject_agent.id,
                'resolver_agent_id': resolver.id,
                'resolver_agent_slug': resolver.slug,
                'initiated_by_user_id': initiating_user_id,
                'docs_pre_loaded_count': len(docs_chunks),
                'is_system_conversation': True,
            },
        )
        self.db.add(conversation)
        self.db.flush()

        # Attach the docs as the first system message in the conversation.
        # The resolver agent reads this on its first turn.
        if docs_chunks:
            try:
                from modules.models import Message
                preamble = _format_docs_preamble(entry, docs_chunks)
                # System messages get sender_agent_id=None per the
                # established pattern; conversation_metadata clarifies
                # role.
                msg = Message(
                    conversation_id=conversation.id,
                    sender_agent_id=None,
                    sender_user_id=initiating_user_id,
                    role='system',
                    content=preamble,
                    message_metadata={
                        'type': 'condition_resolution_preamble',
                        'condition_id': condition_id,
                        'chunks_attached': len(docs_chunks),
                    },
                )
                self.db.add(msg)
            except Exception as exc:  # noqa: BLE001 — soft failure
                logger.warning(
                    "Failed to attach RAG preamble to conversation %s: %s",
                    conversation.id, exc,
                )

        self.db.commit()
        self.db.refresh(conversation)

        logger.info(
            "Spawned re-engagement conversation %s for record %s "
            "condition %s (resolver=%s, docs_loaded=%s)",
            conversation.id,
            record.id,
            condition_id,
            resolver.slug,
            len(docs_chunks),
        )

        return {
            "success": True,
            "conversation_id": conversation.id,
            "conversation_slug": conversation.slug,
            "resolver_agent_slug": resolver.slug,
            "subject_agent_slug": subject_agent.slug,
            "docs_pre_loaded": len(docs_chunks),
            "error": None,
        }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _format_docs_preamble(
    condition: Dict[str, Any],
    chunks: List[Dict[str, Any]],
) -> str:
    """Render the condition + RAG chunks as a single system-message
    preamble for the re-engagement conversation.

    The resolver agent reads this before issuing their first turn. The
    format is intentionally simple — Markdown-flavoured plain text,
    no JSON-in-prose, no Anthropic-style tags. Lots of room for the
    resolver's own analysis to follow.
    """
    parts: List[str] = []
    parts.append("# Condition under review")
    parts.append("")
    parts.append(f"**Summary:** {condition.get('summary') or ''}")
    parts.append("")
    parts.append("**Body:**")
    parts.append("")
    parts.append(condition.get("body") or "")
    parts.append("")
    parts.append("---")
    parts.append("")
    parts.append("# Relevant ecosystem documentation (pre-loaded)")
    parts.append("")
    for i, c in enumerate(chunks, start=1):
        title = c.get("document_title") or c.get("title") or f"chunk-{i}"
        sim = c.get("similarity") or c.get("score") or None
        text = (
            c.get("chunk_text")
            or c.get("text")
            or c.get("content")
            or ""
        )
        score = f"  _(similarity {sim:.2f})_" if isinstance(sim, (int, float)) else ""
        parts.append(f"## {i}. {title}{score}")
        parts.append("")
        parts.append(text[:1500])
        parts.append("")
    parts.append("---")
    parts.append("")
    parts.append(
        "If the documentation above resolves the ask, call "
        "`resolve_condition_by_information` to mark the condition "
        "resolved and end the conversation. If not, escalate by "
        "calling `classify_condition` with the appropriate category "
        "or recommend the operator-side review path."
    )
    return "\n".join(parts)
