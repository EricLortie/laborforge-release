"""``integration_self`` MCP server — read-only tools (Phase 1 PR #5).

This PR ships the server skeleton plus the three read-only introspection
tools an agent uses to find out *what* integrations exist and *which*
ones it can install:

  - ``list_provider_kinds``: every kind the platform knows about with
    the high-signal fields (display name, OAuth support, whether the
    agent can install it on its own behalf).
  - ``describe_provider_kind``: full descriptor for one kind — the
    credential shapes its install ceremony expects, its OAuth config
    key (if any), the co-write rows it produces, and the ordered
    state-machine ceremony.
  - ``list_my_integrations``: the calling agent's currently-bound
    integrations + any in-flight ``IntegrationProposal`` rows.

The write tools (``propose_install``, ``store_credential``,
``initiate_oauth``, ``bind_self_to_channel``, ``accept_invite``,
``verify_install``) land in PRs #6-#11 of the Phase 1 sequence. Their
capability requirements are declared on the read tools too (as ``none``)
so this server is callable without ``integration.*`` capabilities for
discovery.

This module imports from
``modules.api._provider_kinds.kind_config`` and
``modules.api._provider_kinds.registry`` shipped in PR #2 (#627). PR #5
depends on that landing first.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


# Trust-posture values stored at ``ecosystem.settings.integration.trust_posture``.
# Default is ``proposal_only`` — proposals land in ``proposed`` state and
# wait for explicit operator approval. ``auto_apply`` jumps immediately to
# ``awaiting_creds`` for agents that appear in the
# ``integration.auto_apply_agents`` allowlist.
_TRUST_POSTURE_PROPOSAL_ONLY = "proposal_only"
_TRUST_POSTURE_AUTO_APPLY = "auto_apply"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _emit_audit(
    db,
    *,
    action: str,
    agent_id: int,
    ecosystem_id: int,
    success: bool,
    details: Dict[str, Any],
    error_code: Optional[str] = None,
    error_message: Optional[str] = None,
) -> None:
    """Best-effort audit emit to ``ExternalAgentAuditLog``.

    Failure to emit must NOT break the surrounding tool call — the
    write that drove this audit already landed (or didn't) on its own
    merits. Log at WARNING and move on.
    """
    try:
        from modules.models import ExternalAgentAuditLog

        row = ExternalAgentAuditLog(
            timestamp=_utcnow(),
            provider_type="integration_self",
            action=action,
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            success=success,
            error_code=error_code,
            error_message=error_message,
            details=details,
        )
        db.add(row)
        db.commit()
    except Exception:  # pragma: no cover — observability is best-effort
        logger.warning(
            "Failed to emit ExternalAgentAuditLog for integration_self action=%s "
            "agent=%s eco=%s",
            action,
            agent_id,
            ecosystem_id,
            exc_info=True,
        )


class IntegrationSelfServer(BaseMCPServer):
    """Surface through which an agent inspects and installs its own
    integrations.

    Read tools land in this PR. Write tools (``propose_install`` /
    ``store_credential`` / ``initiate_oauth`` / ``bind_self_to_channel``
    / ``accept_invite`` / ``verify_install``) follow in subsequent PRs
    and are capability-gated via the existing ``@mcp_tool(required_scopes=...)``
    enforcement wired in B-12 (merged in #594).
    """

    SERVER_NAME = "integration-self-mcp-server"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = (
        "Agent self-configuration for integrations — list / describe "
        "provider kinds, inspect existing bindings, propose installs."
    )

    # ──────────────────────────────────────────────────────────────────
    # Helpers
    # ──────────────────────────────────────────────────────────────────

    def _serialise_credential_shape(self, shape: Any) -> Dict[str, Any]:
        """Convert a ``CredentialShape`` dataclass to a JSON-able dict."""
        return {
            "kind": shape.kind.value
            if hasattr(shape.kind, "value")
            else str(shape.kind),
            "slot": shape.slot,
            "required": shape.required,
            "pattern": shape.pattern,
            "description": shape.description,
        }

    def _serialise_co_write(self, cw: Any) -> Dict[str, Any]:
        return {
            "name": cw.name,
            "model_cls_path": cw.model_cls_path,
            "dedup_by": list(cw.dedup_by),
            "link_field_on_primary": cw.link_field_on_primary,
        }

    def _summarise_integration_self(self, cfg: Any) -> Dict[str, Any]:
        """Build a JSON-able summary of the kind's ``integration_self``
        block, or ``None`` if the kind doesn't have one."""
        if cfg.integration_self is None:
            return None
        block = cfg.integration_self
        return {
            "agent_install_safe": block.agent_install_safe,
            "credential_shapes": [
                self._serialise_credential_shape(s)
                for s in block.credential_shapes
            ],
            "oauth_config_key": block.oauth_config_key,
            "co_writes": [
                self._serialise_co_write(cw) for cw in block.co_writes
            ],
            "install_ceremony": list(block.install_ceremony),
        }

    # ──────────────────────────────────────────────────────────────────
    # Tools
    # ──────────────────────────────────────────────────────────────────

    @mcp_tool(
        name="list_provider_kinds",
        title="List installable provider kinds",
        description=(
            "List every integration provider kind the platform knows "
            "about. Returns kind slug, display name, OAuth support flag, "
            "and whether the calling agent can install this kind on its "
            "own behalf (`agent_install_safe`). Kinds without an "
            "`integration_self` block, or with `agent_install_safe=False`, "
            "still appear in the list — they're discoverable, just not "
            "agent-installable yet."
        ),
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.INSTANT,
    )
    async def _list_provider_kinds(self, **kwargs) -> Dict[str, Any]:
        """Read-only enumeration of registered provider kinds."""
        # Lazy import so this module loads even when PR #2's parser
        # hasn't been deployed yet (the import error then surfaces at
        # tool-call time, not at server registration).
        from modules.api._provider_kinds.registry import load_all_kinds

        kinds_map = load_all_kinds()
        results: List[Dict[str, Any]] = []
        for slug, cfg in sorted(kinds_map.items()):
            integration_self = cfg.integration_self
            results.append(
                {
                    "kind": slug,
                    "display_name": cfg.display_name,
                    "description": cfg.description,
                    "supports_oauth": cfg.supports_oauth,
                    "declared_capabilities": list(
                        cfg.declared_capabilities
                    ),
                    "agent_install_safe": bool(
                        integration_self
                        and integration_self.agent_install_safe
                    ),
                    "has_binding_model": cfg.binding_model_cls is not None,
                }
            )
        return {
            "status": "success",
            "count": len(results),
            "kinds": results,
        }

    @mcp_tool(
        name="describe_provider_kind",
        title="Describe one provider kind",
        description=(
            "Return the full descriptor for one provider kind: credential "
            "shapes its install ceremony expects, OAuth config key (if "
            "any), co-write rows it produces (e.g. ConnectedAccount for "
            "Google/Microsoft OAuth kinds), and the ordered state-machine "
            "ceremony. Returns an error result if the kind isn't "
            "registered."
        ),
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.INSTANT,
    )
    async def _describe_provider_kind(
        self, kind: str, **kwargs
    ) -> Dict[str, Any]:
        """Read-only descriptor for one kind.

        Args:
            kind: Slug of the provider kind to describe (e.g.
                ``"communication"``, ``"calendar"``).
        """
        from modules.api._provider_kinds.registry import (
            load_all_kinds,
        )

        if not kind:
            return {
                "status": "error",
                "error": "`kind` parameter is required",
            }

        kinds_map = load_all_kinds()
        cfg = kinds_map.get(kind)
        if cfg is None:
            return {
                "status": "error",
                "error": (
                    f"Unknown provider kind: {kind!r}. Available: "
                    f"{sorted(kinds_map.keys())}"
                ),
                "available_kinds": sorted(kinds_map.keys()),
            }

        return {
            "status": "success",
            "kind": kind,
            "display_name": cfg.display_name,
            "description": cfg.description,
            "supports_oauth": cfg.supports_oauth,
            "supports_watch": cfg.supports_watch,
            "supports_test_connection": cfg.supports_test_connection,
            "declared_capabilities": list(cfg.declared_capabilities),
            "admin_policy": cfg.admin_policy.value,
            "binding_model": (
                f"{cfg.binding_model_cls.__module__}.{cfg.binding_model_cls.__name__}"
                if cfg.binding_model_cls
                else None
            ),
            "primary_model": (
                f"{cfg.model_cls.__module__}.{cfg.model_cls.__name__}"
                if cfg.model_cls
                else None
            ),
            "integration_self": self._summarise_integration_self(cfg),
        }

    @mcp_tool(
        name="list_my_integrations",
        title="List my installed integrations",
        description=(
            "List the calling agent's currently-bound integrations + any "
            "in-flight ``IntegrationProposal`` rows. Provider-neutral — "
            "covers every kind whose binding model the calling agent has "
            "rows in. Returns `bindings` and `proposals` sections. Pass "
            "`include_proposals=False` to skip the proposals query."
        ),
        read_only=True,
        cacheable=False,  # bindings + proposals change on writes; don't cache
        estimated_duration=DurationEstimate.FAST,
    )
    async def _list_my_integrations(
        self,
        include_proposals: bool = True,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Read-only roll-up of the calling agent's integrations.

        ``agent_id`` and ``ecosystem_id`` are injected from MCPContext
        by the framework (per the
        ``agent_self_configure_tools.py``  convention) — they are never
        accepted as LLM-settable params.
        """
        if agent_id is None or ecosystem_id is None:
            return {
                "status": "error",
                "error": (
                    "caller agent_id / ecosystem_id missing from "
                    "MCPContext — list_my_integrations is restricted to "
                    "agent-identity callers"
                ),
            }

        from modules.api._provider_kinds.registry import (
            load_all_kinds,
        )

        bindings: List[Dict[str, Any]] = []
        kinds_map = load_all_kinds()
        db = self._get_db_session()
        try:
            for slug, cfg in sorted(kinds_map.items()):
                if cfg.binding_model_cls is None:
                    continue
                fk_attr = cfg.binding_provider_fk_attr
                try:
                    rows = (
                        db.query(cfg.binding_model_cls)
                        .filter_by(agent_id=agent_id)
                        .all()
                    )
                except Exception:
                    logger.debug(
                        "binding lookup failed for kind=%s", slug,
                        exc_info=True,
                    )
                    continue
                for row in rows:
                    bindings.append(
                        {
                            "kind": slug,
                            "binding_id": getattr(row, "id", None),
                            "provider_id": getattr(row, fk_attr, None)
                            if fk_attr
                            else None,
                            "channel_id": getattr(row, "channel_id", None),
                            "channel_name": getattr(
                                row, "channel_name", None
                            ),
                        }
                    )

            proposals: List[Dict[str, Any]] = []
            if include_proposals:
                try:
                    from modules.models import IntegrationProposal

                    proposal_rows = (
                        db.query(IntegrationProposal)
                        .filter_by(agent_id=agent_id, ecosystem_id=ecosystem_id)
                        .all()
                    )
                    for row in proposal_rows:
                        proposals.append(
                            {
                                "proposal_id": row.id,
                                "kind": row.kind,
                                "state": row.state,
                                "is_open": row.is_open(),
                                "created_at": (
                                    row.created_at.isoformat()
                                    if row.created_at
                                    else None
                                ),
                                "completed_at": (
                                    row.completed_at.isoformat()
                                    if row.completed_at
                                    else None
                                ),
                            }
                        )
                except ImportError:
                    # ``IntegrationProposal`` only exists once PR #4
                    # lands. Until then, surface an empty proposals
                    # list so the tool still returns useful binding
                    # data.
                    logger.debug(
                        "IntegrationProposal not importable; "
                        "skipping proposals roll-up"
                    )
                except Exception:
                    logger.exception("proposal roll-up failed")

            return {
                "status": "success",
                "bindings_count": len(bindings),
                "bindings": bindings,
                "proposals_count": len(proposals),
                "proposals": proposals,
            }
        finally:
            try:
                db.close()
            except Exception:  # pragma: no cover
                pass

    # ──────────────────────────────────────────────────────────────────
    # propose_integration_install (Phase 1 PR #6)
    # ──────────────────────────────────────────────────────────────────

    def _resolve_trust_posture(
        self, db, ecosystem_id: int, agent_id: int
    ) -> str:
        """Look up the ecosystem's integration trust posture and
        decide whether THIS agent's proposals auto-apply or wait.

        Resolution order (per the plan doc §A-5):
          1. ``ecosystem.settings.integration.trust_posture`` — global
             posture for the tenant. ``proposal_only`` (the platform
             default) means every proposal waits for explicit operator
             approval. ``auto_apply`` opens the door to the per-agent
             allowlist.
          2. ``ecosystem.settings.integration.auto_apply_agents`` — a
             list of agent ids the tenant has marked trusted. Only
             agents in this list bypass the approval gate, and only
             when the posture is ``auto_apply`` at the ecosystem level.

        Returns ``"auto_apply"`` only when both conditions are satisfied.
        Otherwise returns ``"proposal_only"`` — the safe default.
        """
        try:
            from modules.cascading_config import CascadingConfigManager
        except ImportError:  # pragma: no cover — defensive
            return _TRUST_POSTURE_PROPOSAL_ONLY

        try:
            ccm = CascadingConfigManager(db)
            posture = ccm.get_setting(
                ecosystem_id,
                "integration.trust_posture",
                default=_TRUST_POSTURE_PROPOSAL_ONLY,
            )
            if posture != _TRUST_POSTURE_AUTO_APPLY:
                return _TRUST_POSTURE_PROPOSAL_ONLY

            allowlist = (
                ccm.get_setting(
                    ecosystem_id,
                    "integration.auto_apply_agents",
                    default=[],
                )
                or []
            )
            # Allowlist entries may be plain ints OR objects shaped
            # ``{"agent_id": ..., "reason": ..., "capped_at": ...}``
            # per the plan's §A-5 schema sketch. Accept both.
            for entry in allowlist:
                entry_id = (
                    entry.get("agent_id")
                    if isinstance(entry, dict)
                    else entry
                )
                if entry_id == agent_id:
                    return _TRUST_POSTURE_AUTO_APPLY
            return _TRUST_POSTURE_PROPOSAL_ONLY
        except Exception:  # pragma: no cover — defensive
            logger.warning(
                "Failed to resolve trust posture for eco=%s agent=%s; "
                "falling back to proposal_only",
                ecosystem_id,
                agent_id,
                exc_info=True,
            )
            return _TRUST_POSTURE_PROPOSAL_ONLY

    def _append_state_transition(
        self,
        proposal,
        *,
        to_state: str,
        by_agent_id: Optional[int],
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Append one entry to the proposal row's ``state_transitions``
        JSONB array. Must be called BEFORE the next commit so the
        change is persisted; SQLAlchemy doesn't dirty-flag in-place
        list mutations on JSONB without a copy."""
        transitions = list(proposal.state_transitions or [])
        transitions.append(
            {
                "to_state": to_state,
                "by_agent_id": by_agent_id,
                "at": _utcnow().isoformat(),
                "details": details or {},
            }
        )
        proposal.state_transitions = transitions

    @mcp_tool(
        name="propose_integration_install",
        title="Propose installing an integration",
        description=(
            "Open a new install ceremony for an integration provider "
            "kind. Writes an ``IntegrationProposal`` in ``proposed`` "
            "state. Per the ecosystem's trust posture (``proposal_only`` "
            "by default), the proposal waits for explicit operator "
            "approval; if the calling agent is on the ``auto_apply`` "
            "allowlist, the proposal transitions immediately to "
            "``awaiting_creds``. Refuses if the kind doesn't declare "
            "``agent_install_safe=True`` in its YAML manifest — that's "
            "the load-bearing safety contract from PR #2."
        ),
        read_only=False,
        cacheable=False,
        estimated_duration=DurationEstimate.FAST,
        required_scopes=["integration.propose_install"],
    )
    async def _propose_integration_install(
        self,
        kind: str,
        intended_config: Optional[Dict[str, Any]] = None,
        intended_binding: Optional[Dict[str, Any]] = None,
        justification: Optional[str] = None,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Open an install proposal on behalf of the calling agent.

        Args:
            kind: Provider-kind slug (must be in the registry).
            intended_config: Provider-name + connection knobs the
                caller wants to install (e.g. provider_name=discord,
                guild_id=12345). Validated against the kind's
                descriptor at credential-store / verify time, not
                here — this PR only writes the proposal row.
            intended_binding: Channel / mailbox / calendar id the
                agent wants to bind to after the provider is created.
            justification: Free-text rationale surfaced to the human
                approver.

        ``agent_id`` and ``ecosystem_id`` are injected from MCPContext
        per the ``agent_self_configure_tools.py`` convention. They are
        never LLM-settable.
        """
        if agent_id is None or ecosystem_id is None:
            return {
                "status": "error",
                "error": (
                    "caller agent_id / ecosystem_id missing from "
                    "MCPContext — propose_integration_install is "
                    "restricted to agent-identity callers"
                ),
            }

        if not kind:
            return {
                "status": "error",
                "error": "`kind` parameter is required",
            }

        # 1. Validate the kind is registered and opt-in.
        try:
            from modules.api._provider_kinds.registry import (
                load_all_kinds,
            )
        except ImportError:  # pragma: no cover — Phase 1 PR #2 dep
            return {
                "status": "error",
                "error": (
                    "Provider-kind registry not available; ensure PR #2 "
                    "has shipped to main"
                ),
            }
        kinds_map = load_all_kinds()
        cfg = kinds_map.get(kind)
        if cfg is None:
            return {
                "status": "error",
                "error": (
                    f"Unknown provider kind: {kind!r}. Available: "
                    f"{sorted(kinds_map.keys())}"
                ),
                "available_kinds": sorted(kinds_map.keys()),
            }
        if (
            cfg.integration_self is None
            or not cfg.integration_self.agent_install_safe
        ):
            db_for_audit = self._get_db_session()
            try:
                _emit_audit(
                    db_for_audit,
                    action="propose_install_refused",
                    agent_id=agent_id,
                    ecosystem_id=ecosystem_id,
                    success=False,
                    error_code="kind_not_agent_install_safe",
                    error_message=(
                        f"kind {kind!r} does not declare "
                        f"agent_install_safe=True"
                    ),
                    details={
                        "kind": kind,
                        "has_integration_self": cfg.integration_self
                        is not None,
                    },
                )
            finally:
                try:
                    db_for_audit.close()
                except Exception:  # pragma: no cover
                    pass
            return {
                "status": "error",
                "error_code": "kind_not_agent_install_safe",
                "error": (
                    f"Kind {kind!r} is registered but not flagged as "
                    f"agent-installable yet. Operators opt-in per-kind "
                    f"by setting agent_install_safe=True on the YAML "
                    f"manifest."
                ),
            }

        # 2. Open the proposal row + persist.
        try:
            from modules.models import IntegrationProposal
        except ImportError:  # pragma: no cover — Phase 1 PR #4 dep
            return {
                "status": "error",
                "error": (
                    "IntegrationProposal model not available; ensure "
                    "PR #4 has shipped to main"
                ),
            }

        db = self._get_db_session()
        try:
            posture = self._resolve_trust_posture(
                db, ecosystem_id, agent_id
            )

            proposal = IntegrationProposal(
                ecosystem_id=ecosystem_id,
                agent_id=agent_id,
                kind=kind,
                state="proposed",
                intended_config=intended_config or {},
                intended_binding=intended_binding or {},
                justification=justification,
                state_transitions=[],
            )
            self._append_state_transition(
                proposal,
                to_state="proposed",
                by_agent_id=agent_id,
                details={
                    "trust_posture_resolved": posture,
                    "justification_present": bool(justification),
                },
            )
            db.add(proposal)
            db.flush()  # populate proposal.id

            applied_auto = False
            if posture == _TRUST_POSTURE_AUTO_APPLY:
                # The trust posture allowed it AND this agent is on
                # the allowlist — open the credentials slot
                # immediately.
                proposal.state = "awaiting_creds"
                self._append_state_transition(
                    proposal,
                    to_state="awaiting_creds",
                    by_agent_id=agent_id,
                    details={
                        "reason": "trust_posture=auto_apply, agent on allowlist",
                    },
                )
                applied_auto = True

            db.commit()
            proposal_id = proposal.id

            _emit_audit(
                self._get_db_session(),
                action="propose_install",
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
                success=True,
                details={
                    "proposal_id": proposal_id,
                    "kind": kind,
                    "trust_posture_applied": posture,
                    "from_state": "(new)",
                    "to_state": proposal.state,
                    "auto_applied": applied_auto,
                },
            )

            return {
                "status": "success",
                "success": True,
                "proposal_id": proposal_id,
                "kind": kind,
                "state": proposal.state,
                "trust_posture_applied": posture,
                "auto_applied": applied_auto,
                "next_step": (
                    "call store_integration_credential and bind_self_to_channel "
                    "now that the proposal is in awaiting_creds"
                    if applied_auto
                    else "operator approval required before "
                    "credentials can be stored — proposal sits at "
                    "'proposed' until then"
                ),
            }
        except Exception as exc:
            db.rollback()
            logger.exception(
                "propose_integration_install failed for kind=%s "
                "agent=%s eco=%s",
                kind,
                agent_id,
                ecosystem_id,
            )
            _emit_audit(
                self._get_db_session(),
                action="propose_install",
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
                success=False,
                error_code="exception",
                error_message=str(exc),
                details={"kind": kind},
            )
            return {
                "status": "error",
                "error_code": "exception",
                "error": str(exc),
            }
        finally:
            try:
                db.close()
            except Exception:  # pragma: no cover
                pass

    # ──────────────────────────────────────────────────────────────────
    # accept_invite (Phase 1 PR #7)
    # ──────────────────────────────────────────────────────────────────

    @mcp_tool(
        name="accept_invite",
        title="Redeem an integration invite",
        description=(
            "Redeem an ``int_*`` invite token issued by an admin via "
            "``POST /api/integration-invites/issue``. Validates the "
            "token, opens an ``IntegrationProposal``, links the "
            "proposal to the invite, and marks the invite ``accepted``. "
            "When the ecosystem's trust posture is ``auto_apply`` and "
            "the calling agent is on the auto-apply allowlist, the "
            "proposal transitions immediately to ``awaiting_creds``."
        ),
        read_only=False,
        cacheable=False,
        estimated_duration=DurationEstimate.FAST,
        required_scopes=["integration.accept_invite"],
    )
    async def _accept_invite(
        self,
        invite_token: str,
        justification: Optional[str] = None,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Redeem an ``int_*`` invite token.

        Args:
            invite_token: The raw ``int_*`` token the issuer handed to
                this agent (via chat, email, or A2A). Hashed and
                looked up against ``pending_integration_invites``.
            justification: Optional rationale surfaced on the resulting
                ``IntegrationProposal`` and audit log.
        """
        if agent_id is None or ecosystem_id is None:
            return {
                "status": "error",
                "error": (
                    "caller agent_id / ecosystem_id missing from "
                    "MCPContext — accept_invite is restricted to "
                    "agent-identity callers"
                ),
            }
        if not invite_token:
            return {
                "status": "error",
                "error": "`invite_token` is required",
            }

        # Hash the raw token before any DB lookup so we never log the
        # plaintext value (and so the timing of a missing-row response
        # is identical to a wrong-hash response).
        try:
            from modules.security.token_security import hash_token
        except ImportError:  # pragma: no cover — defensive
            return {
                "status": "error",
                "error": "token_security module unavailable",
            }
        token_hash = hash_token(invite_token)

        try:
            from modules.models import (
                IntegrationProposal,
                PendingIntegrationInvite,
            )
        except ImportError:  # pragma: no cover — Phase 1 PR #4 dep
            return {
                "status": "error",
                "error": (
                    "Integration models not available; ensure PR #4 "
                    "has shipped to main"
                ),
            }

        db = self._get_db_session()
        try:
            invite = (
                db.query(PendingIntegrationInvite)
                .filter(
                    PendingIntegrationInvite.registration_token_hash
                    == token_hash
                )
                .first()
            )
            if invite is None:
                # NB: don't reveal whether the hash existed-but-was-
                # revoked vs. never-existed. Both surface the same
                # "invalid token" message.
                _emit_audit(
                    self._get_db_session(),
                    action="accept_invite",
                    agent_id=agent_id,
                    ecosystem_id=ecosystem_id,
                    success=False,
                    error_code="invalid_token",
                    error_message="invite hash not found",
                    details={},
                )
                return {
                    "status": "error",
                    "error_code": "invalid_token",
                    "error": "Invite token is invalid or has been revoked",
                }

            # Same-ecosystem check — invites issued for ecosystem A
            # cannot be redeemed against ecosystem B.
            if invite.ecosystem_id != ecosystem_id:
                _emit_audit(
                    self._get_db_session(),
                    action="accept_invite",
                    agent_id=agent_id,
                    ecosystem_id=ecosystem_id,
                    success=False,
                    error_code="wrong_ecosystem",
                    error_message="invite belongs to a different ecosystem",
                    details={
                        "invite_id": invite.id,
                        "invite_ecosystem_id": invite.ecosystem_id,
                    },
                )
                return {
                    "status": "error",
                    "error_code": "wrong_ecosystem",
                    "error": (
                        "This invite was issued for a different ecosystem "
                        "and cannot be redeemed here."
                    ),
                }

            # Lifecycle check — must be pending and unexpired.
            if invite.status != "pending":
                _emit_audit(
                    self._get_db_session(),
                    action="accept_invite",
                    agent_id=agent_id,
                    ecosystem_id=ecosystem_id,
                    success=False,
                    error_code="invite_not_pending",
                    error_message=f"invite status is {invite.status!r}",
                    details={"invite_id": invite.id},
                )
                return {
                    "status": "error",
                    "error_code": "invite_not_pending",
                    "error": (
                        f"Invite has already been {invite.status}; cannot "
                        f"redeem."
                    ),
                }
            if invite.is_expired():
                # Reflect the expiry in the row so subsequent reads
                # see the right state.
                invite.status = "expired"
                db.commit()
                _emit_audit(
                    self._get_db_session(),
                    action="accept_invite",
                    agent_id=agent_id,
                    ecosystem_id=ecosystem_id,
                    success=False,
                    error_code="invite_expired",
                    error_message="invite past expires_at",
                    details={"invite_id": invite.id},
                )
                return {
                    "status": "error",
                    "error_code": "invite_expired",
                    "error": "Invite has expired and cannot be redeemed.",
                }

            # Target-agent check — if the invite was bound to a
            # specific agent, only that agent may redeem.
            if (
                invite.target_agent_id is not None
                and invite.target_agent_id != agent_id
            ):
                _emit_audit(
                    self._get_db_session(),
                    action="accept_invite",
                    agent_id=agent_id,
                    ecosystem_id=ecosystem_id,
                    success=False,
                    error_code="not_target_agent",
                    error_message=(
                        f"invite targets agent {invite.target_agent_id}"
                    ),
                    details={"invite_id": invite.id},
                )
                return {
                    "status": "error",
                    "error_code": "not_target_agent",
                    "error": (
                        "This invite is reserved for a different agent."
                    ),
                }

            # Validations passed — open the proposal. Reuses PR #6's
            # helpers (``_resolve_trust_posture`` /
            # ``_append_state_transition``) which now live on the
            # server class.
            posture = self._resolve_trust_posture(
                db, ecosystem_id, agent_id
            )

            proposal = IntegrationProposal(
                ecosystem_id=ecosystem_id,
                agent_id=agent_id,
                kind=invite.kind,
                state="proposed",
                intended_config=dict(invite.payload or {}),
                intended_binding={},
                justification=justification,
                pending_invite_id=invite.id,
                state_transitions=[],
            )
            self._append_state_transition(
                proposal,
                to_state="proposed",
                by_agent_id=agent_id,
                details={
                    "via": "accept_invite",
                    "invite_id": invite.id,
                    "trust_posture_resolved": posture,
                    "justification_present": bool(justification),
                },
            )
            db.add(proposal)
            db.flush()  # populate proposal.id

            applied_auto = False
            if posture == _TRUST_POSTURE_AUTO_APPLY:
                proposal.state = "awaiting_creds"
                self._append_state_transition(
                    proposal,
                    to_state="awaiting_creds",
                    by_agent_id=agent_id,
                    details={
                        "reason": (
                            "trust_posture=auto_apply, "
                            "agent on allowlist"
                        ),
                    },
                )
                applied_auto = True

            # Mark the invite as consumed. Single-use is enforced by
            # the status transition; replay attempts hit the
            # invite_not_pending branch above.
            invite.status = "accepted"
            invite.accepted_at = _utcnow()
            invite.accepted_proposal_id = proposal.id

            db.commit()

            _emit_audit(
                self._get_db_session(),
                action="accept_invite",
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
                success=True,
                details={
                    "invite_id": invite.id,
                    "proposal_id": proposal.id,
                    "kind": invite.kind,
                    "trust_posture_applied": posture,
                    "to_state": proposal.state,
                    "auto_applied": applied_auto,
                },
            )

            return {
                "status": "success",
                "success": True,
                "proposal_id": proposal.id,
                "invite_id": invite.id,
                "kind": invite.kind,
                "state": proposal.state,
                "trust_posture_applied": posture,
                "auto_applied": applied_auto,
                "next_step": (
                    "call store_integration_credential and "
                    "bind_self_to_channel — the proposal is in "
                    "awaiting_creds"
                    if applied_auto
                    else "operator approval required before credentials "
                    "can be stored — proposal sits at 'proposed' until then"
                ),
            }
        except Exception as exc:
            db.rollback()
            logger.exception(
                "accept_invite failed for agent=%s eco=%s",
                agent_id,
                ecosystem_id,
            )
            _emit_audit(
                self._get_db_session(),
                action="accept_invite",
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
                success=False,
                error_code="exception",
                error_message=str(exc),
                details={},
            )
            return {
                "status": "error",
                "error_code": "exception",
                "error": str(exc),
            }
        finally:
            try:
                db.close()
            except Exception:  # pragma: no cover
                pass

    # ──────────────────────────────────────────────────────────────────
    # store_integration_credential (Phase 1 PR #8)
    # ──────────────────────────────────────────────────────────────────

    #: Map from ``CredentialShapeKind`` enum values to the
    #: ``credential_shapes.SHAPES`` ``shape_type`` strings consumed by
    #: ``UnifiedCredentialService.store_credential``.
    #:
    #: For PR #8 every kind that holds a single opaque secret (bot
    #: token, signing secret, client secret, opaque) lands in the
    #: ``api_key`` shape — that shape is a single-string holder and is
    #: not Discord/Slack/-specific. The bot/secret distinction is
    #: tracked separately on the proposal row (``_stored_slots``) so
    #: the downstream provider-row writer in PR #10 can put each value
    #: in the correct ``provider_config`` slot.
    #:
    #: Multi-field shapes (full OAuth, session cookies,
    #: username+password) are NOT handled here — those land in PRs
    #: #9 (OAuth dance) and later. Calling ``store_integration_credential``
    #: with a slot whose declared kind is one of those returns a
    #: structured error pointing the caller at the right tool.
    _CREDENTIAL_KIND_SINGLE_SECRET_SHAPE = "api_key"
    _CREDENTIAL_KIND_TO_SHAPE_TYPE = {
        "api_key": _CREDENTIAL_KIND_SINGLE_SECRET_SHAPE,
        "bot_token": _CREDENTIAL_KIND_SINGLE_SECRET_SHAPE,
        "signing_secret": _CREDENTIAL_KIND_SINGLE_SECRET_SHAPE,
        "public_key": _CREDENTIAL_KIND_SINGLE_SECRET_SHAPE,
        "client_secret": _CREDENTIAL_KIND_SINGLE_SECRET_SHAPE,
        "opaque": _CREDENTIAL_KIND_SINGLE_SECRET_SHAPE,
    }
    _CREDENTIAL_KIND_MULTI_FIELD = {
        "oauth_token": (
            "Use ``initiate_oauth`` / ``complete_oauth`` for OAuth "
            "tokens — they handle the full token shape (access + "
            "refresh + expires_at + scope)."
        ),
        "oauth_refresh_token": (
            "Use ``initiate_oauth`` / ``complete_oauth`` for OAuth "
            "tokens — the refresh token is stored alongside the access "
            "token in one structured shape."
        ),
        "basic_auth_password": (
            "Basic-auth credentials require both a username and a "
            "password; pass them together via a future "
            "``store_basic_auth_credential`` tool. Not yet implemented."
        ),
        "session_cookie": (
            "Session-cookie credentials have a structured shape "
            "(domain + cookie jar + storage); pass them via a future "
            "``store_session_cookie`` tool. Not yet implemented."
        ),
    }

    @staticmethod
    def _credential_namespace_for_proposal(
        proposal_id: int,
    ) -> tuple[str, str]:
        """Return the ``(namespace, identifier)`` pair the credential
        service uses for slots filled on this proposal.

        The credential is keyed by proposal id (not by the eventual
        ``*Provider`` row id, which doesn't exist yet) so the agent
        can fill slots before the install ceremony commits a primary
        row. PR #10's ``bind_self_to_channel`` re-keys the credentials
        onto the provider row at commit time.
        """
        return ("integration_self", f"proposal_{proposal_id}")

    def _proposal_required_slots(self, descriptor) -> List[str]:
        """Return slot names the kind's descriptor flags as required."""
        return [s.slot for s in descriptor.credential_shapes if s.required]

    def _credential_shape_for_slot(self, descriptor, slot: str):
        """Return the ``CredentialShape`` entry for ``slot``, or None."""
        for s in descriptor.credential_shapes:
            if s.slot == slot:
                return s
        return None

    @mcp_tool(
        name="store_integration_credential",
        title="Store one credential slot on an in-flight proposal",
        description=(
            "Persist one credential value into the slot declared by the "
            "kind's manifest. The proposal must be in ``awaiting_creds``. "
            "Slot must be one of the kind's ``credential_shapes`` entries. "
            "Single-secret shapes (api_key, bot_token, signing_secret, "
            "public_key, client_secret, opaque) are stored as the "
            "``api_key`` credential shape; multi-field shapes (full "
            "OAuth, session cookies, basic auth) route through their "
            "dedicated tools — calling here with one returns a structured "
            "error. Once every required slot is filled the proposal "
            "transitions to ``credentials_stored``."
        ),
        read_only=False,
        cacheable=False,
        estimated_duration=DurationEstimate.FAST,
        required_scopes=["integration.store_credential"],
    )
    async def _store_integration_credential(
        self,
        proposal_id: int,
        slot: str,
        value: str,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Fill one credential slot on a proposal.

        Args:
            proposal_id: The ``IntegrationProposal.id`` to fill against.
                Caller must own the proposal (same agent + ecosystem).
            slot: The slot name to fill — must match a
                ``credential_shapes`` entry on the kind's manifest.
            value: The credential value. Never logged.
        """
        if agent_id is None or ecosystem_id is None:
            return {
                "status": "error",
                "error": (
                    "caller agent_id / ecosystem_id missing from "
                    "MCPContext — store_integration_credential is "
                    "restricted to agent-identity callers"
                ),
            }
        if proposal_id is None:
            return {"status": "error", "error": "`proposal_id` is required"}
        if not slot or not slot.strip():
            return {"status": "error", "error": "`slot` is required"}
        if not value:
            return {"status": "error", "error": "`value` is required"}

        try:
            from modules.models import IntegrationProposal
        except ImportError:  # pragma: no cover — PR #4 dep
            return {
                "status": "error",
                "error": (
                    "IntegrationProposal model not available; ensure "
                    "PR #4 has shipped to main"
                ),
            }

        db = self._get_db_session()
        try:
            proposal = (
                db.query(IntegrationProposal)
                .filter(IntegrationProposal.id == proposal_id)
                .first()
            )

            # Don't reveal whether the id existed-but-was-for-someone-
            # else vs. never-existed — both surface the same error.
            if (
                proposal is None
                or proposal.ecosystem_id != ecosystem_id
                or proposal.agent_id != agent_id
            ):
                _emit_audit(
                    self._get_db_session(),
                    action="store_credential",
                    agent_id=agent_id,
                    ecosystem_id=ecosystem_id,
                    success=False,
                    error_code="proposal_not_found",
                    error_message=(
                        f"proposal {proposal_id} not found or not "
                        f"owned by caller"
                    ),
                    details={"proposal_id": proposal_id, "slot": slot},
                )
                return {
                    "status": "error",
                    "error_code": "proposal_not_found",
                    "error": (
                        f"Proposal {proposal_id} not found or not "
                        f"available to the calling agent."
                    ),
                }

            if proposal.state != "awaiting_creds":
                _emit_audit(
                    self._get_db_session(),
                    action="store_credential",
                    agent_id=agent_id,
                    ecosystem_id=ecosystem_id,
                    success=False,
                    error_code="wrong_state",
                    error_message=f"proposal state is {proposal.state!r}",
                    details={"proposal_id": proposal.id, "slot": slot},
                )
                return {
                    "status": "error",
                    "error_code": "wrong_state",
                    "error": (
                        f"Proposal is in {proposal.state!r}; "
                        f"credentials can only be stored while in "
                        f"'awaiting_creds'."
                    ),
                    "state": proposal.state,
                }

            try:
                from modules.api._provider_kinds.registry import (
                    load_all_kinds,
                )
            except ImportError:  # pragma: no cover — PR #2 dep
                return {
                    "status": "error",
                    "error": (
                        "Provider-kind registry not available; ensure "
                        "PR #2 has shipped to main"
                    ),
                }
            kinds_map = load_all_kinds()
            cfg = kinds_map.get(proposal.kind)
            if cfg is None or cfg.integration_self is None:
                return {
                    "status": "error",
                    "error_code": "kind_descriptor_missing",
                    "error": (
                        f"Kind {proposal.kind!r} is no longer "
                        f"registered or has no integration_self "
                        f"descriptor."
                    ),
                }

            descriptor = cfg.integration_self
            slot_shape = self._credential_shape_for_slot(descriptor, slot)
            if slot_shape is None:
                declared = sorted(
                    s.slot for s in descriptor.credential_shapes
                )
                return {
                    "status": "error",
                    "error_code": "slot_not_declared",
                    "error": (
                        f"Slot {slot!r} is not declared by kind "
                        f"{proposal.kind!r}. Declared slots: {declared}"
                    ),
                    "declared_slots": declared,
                }

            shape_kind_value = (
                slot_shape.kind.value
                if hasattr(slot_shape.kind, "value")
                else str(slot_shape.kind)
            )

            if shape_kind_value in self._CREDENTIAL_KIND_MULTI_FIELD:
                hint = self._CREDENTIAL_KIND_MULTI_FIELD[shape_kind_value]
                return {
                    "status": "error",
                    "error_code": "wrong_tool_for_shape",
                    "error": (
                        f"Slot {slot!r} on kind {proposal.kind!r} "
                        f"holds a {shape_kind_value!r} credential. {hint}"
                    ),
                    "shape_kind": shape_kind_value,
                }

            stored_shape_type = self._CREDENTIAL_KIND_TO_SHAPE_TYPE.get(
                shape_kind_value
            )
            if stored_shape_type is None:
                return {
                    "status": "error",
                    "error_code": "unsupported_shape",
                    "error": (
                        f"Slot {slot!r} declared shape kind "
                        f"{shape_kind_value!r} which has no routing "
                        f"in store_integration_credential — extend "
                        f"_CREDENTIAL_KIND_TO_SHAPE_TYPE."
                    ),
                }

            try:
                from modules.services.credential_service import (
                    UnifiedCredentialService,
                )
            except ImportError:  # pragma: no cover — defensive
                return {
                    "status": "error",
                    "error": "UnifiedCredentialService unavailable",
                }

            cred_service = UnifiedCredentialService(
                db, ecosystem_id=ecosystem_id
            )
            namespace, identifier_base = (
                self._credential_namespace_for_proposal(proposal.id)
            )
            identifier = f"{identifier_base}__slot_{slot}"
            try:
                cred_service.store_credential(
                    namespace=namespace,
                    identifier=identifier,
                    shape_type=stored_shape_type,
                    values={"api_key": value},
                )
            except Exception as exc:
                logger.exception(
                    "store_credential failed for proposal=%s slot=%s",
                    proposal.id,
                    slot,
                )
                _emit_audit(
                    self._get_db_session(),
                    action="store_credential",
                    agent_id=agent_id,
                    ecosystem_id=ecosystem_id,
                    success=False,
                    error_code="credential_write_failed",
                    error_message=str(exc),
                    details={
                        "proposal_id": proposal.id,
                        "slot": slot,
                        "shape_kind": shape_kind_value,
                    },
                )
                return {
                    "status": "error",
                    "error_code": "credential_write_failed",
                    "error": (
                        "Credential write failed; see audit log."
                    ),
                }

            # Track stored slots on intended_config["_stored_slots"].
            # JSONB requires re-assignment (not in-place mutation) so
            # SQLAlchemy dirty-flags the column.
            intended = dict(proposal.intended_config or {})
            stored_slots = list(intended.get("_stored_slots") or [])
            if slot not in stored_slots:
                stored_slots.append(slot)
            intended["_stored_slots"] = stored_slots
            proposal.intended_config = intended

            self._append_state_transition(
                proposal,
                to_state=proposal.state,
                by_agent_id=agent_id,
                details={
                    "event": "credential_stored",
                    "slot": slot,
                    "shape_kind": shape_kind_value,
                    "stored_slots_so_far": stored_slots,
                },
            )

            required = set(self._proposal_required_slots(descriptor))
            missing_required = required - set(stored_slots)
            advanced = False
            if not missing_required:
                proposal.state = "credentials_stored"
                self._append_state_transition(
                    proposal,
                    to_state="credentials_stored",
                    by_agent_id=agent_id,
                    details={
                        "reason": "all required credential slots filled",
                        "stored_slots": stored_slots,
                    },
                )
                advanced = True

            db.commit()

            _emit_audit(
                self._get_db_session(),
                action="store_credential",
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
                success=True,
                details={
                    "proposal_id": proposal.id,
                    "slot": slot,
                    "shape_kind": shape_kind_value,
                    "stored_shape_type": stored_shape_type,
                    "stored_slots": stored_slots,
                    "advanced_to": "credentials_stored"
                    if advanced
                    else None,
                },
            )

            return {
                "status": "success",
                "success": True,
                "proposal_id": proposal.id,
                "slot": slot,
                "shape_kind": shape_kind_value,
                "state": proposal.state,
                "stored_slots": stored_slots,
                "missing_required_slots": sorted(missing_required),
                "advanced_to_credentials_stored": advanced,
                "next_step": (
                    "all required slots filled — proceed to "
                    "bind_self_to_channel / verify_install"
                    if advanced
                    else (
                        f"still missing required slots: "
                        f"{sorted(missing_required)}"
                    )
                ),
            }
        except Exception as exc:
            db.rollback()
            logger.exception(
                "store_integration_credential failed for proposal=%s "
                "agent=%s eco=%s",
                proposal_id,
                agent_id,
                ecosystem_id,
            )
            _emit_audit(
                self._get_db_session(),
                action="store_credential",
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
                success=False,
                error_code="exception",
                error_message=str(exc),
                details={"proposal_id": proposal_id, "slot": slot},
            )
            return {
                "status": "error",
                "error_code": "exception",
                "error": str(exc),
            }
        finally:
            try:
                db.close()
            except Exception:  # pragma: no cover
                pass

    # ──────────────────────────────────────────────────────────────────
    # initiate_oauth / complete_oauth (Phase 1 PR #9)
    # ──────────────────────────────────────────────────────────────────

    #: Provider names where the OAuth ``authorization_endpoint`` is the
    #: full flow (no separate ``token_endpoint`` code exchange).
    #:
    #: Discord's bot install is the canonical example: the operator
    #: clicks the authorize URL, picks a guild, grants permissions, and
    #: Discord redirects back with ``?guild_id=...&permissions=...`` —
    #: no ``code`` parameter, no token exchange. The bot_token itself
    #: is stored separately via ``store_integration_credential``.
    _OAUTH_NO_CODE_EXCHANGE = frozenset({"discord_bot"})

    def _resolve_oauth_provider_name(
        self, proposal, descriptor
    ) -> Optional[str]:
        """Pick the OAuth ``provider_name`` for a proposal."""
        cfg = proposal.intended_config or {}
        for key in ("oauth_provider_name", "provider_name"):
            value = cfg.get(key)
            if value:
                return str(value)
        oauth_key = descriptor.oauth_config_key
        if oauth_key:
            return str(oauth_key)
        return None

    def _default_redirect_uri(self) -> str:
        """Best-effort default redirect URI for agent-driven OAuth."""
        import os

        base = os.getenv("API_PUBLIC_URL") or os.getenv(
            "LABORFORGE_API_URL"
        ) or "https://laborforge.io"
        return f"{base}/api/integration-oauth/manual-callback"

    @staticmethod
    def _parse_callback(callback_url: str) -> Dict[str, str]:
        """Parse a callback URL or query string into a dict of params."""
        from urllib.parse import parse_qs, urlparse

        if "?" in callback_url:
            parsed = urlparse(callback_url)
            query = parsed.query
        elif "://" in callback_url:
            parsed = urlparse(callback_url)
            query = parsed.query
        else:
            query = callback_url

        flat: Dict[str, str] = {}
        for key, values in parse_qs(query).items():
            if values:
                flat[key] = values[0]
        return flat

    @mcp_tool(
        name="initiate_oauth",
        title="Start the OAuth flow for a proposal",
        description=(
            "Build the OAuth authorize URL for an in-flight proposal in "
            "``awaiting_creds``. Returns the URL the operator clicks. "
            "The proposal transitions to ``oauth_url_emitted`` so the "
            "complete_oauth tool can pick it up after the operator "
            "pastes the callback URL back. Refuses if the kind's "
            "descriptor doesn't declare an OAuth config key OR if the "
            "proposal's provider_name doesn't have an entry in "
            "INTEGRATION_OAUTH_CONFIGS."
        ),
        read_only=False,
        cacheable=False,
        estimated_duration=DurationEstimate.FAST,
        required_scopes=["integration.complete_oauth"],
    )
    async def _initiate_oauth(
        self,
        proposal_id: int,
        additional_scopes: Optional[List[str]] = None,
        redirect_uri: Optional[str] = None,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Open the OAuth flow for a proposal."""
        if agent_id is None or ecosystem_id is None:
            return {
                "status": "error",
                "error": (
                    "caller agent_id / ecosystem_id missing from "
                    "MCPContext — initiate_oauth is restricted to "
                    "agent-identity callers"
                ),
            }
        if proposal_id is None:
            return {"status": "error", "error": "`proposal_id` is required"}

        try:
            from modules.models import IntegrationProposal
        except ImportError:  # pragma: no cover
            return {
                "status": "error",
                "error": "IntegrationProposal model unavailable",
            }

        db = self._get_db_session()
        try:
            proposal = (
                db.query(IntegrationProposal)
                .filter(IntegrationProposal.id == proposal_id)
                .first()
            )
            if (
                proposal is None
                or proposal.ecosystem_id != ecosystem_id
                or proposal.agent_id != agent_id
            ):
                _emit_audit(
                    self._get_db_session(),
                    action="initiate_oauth",
                    agent_id=agent_id,
                    ecosystem_id=ecosystem_id,
                    success=False,
                    error_code="proposal_not_found",
                    error_message="proposal not owned by caller",
                    details={"proposal_id": proposal_id},
                )
                return {
                    "status": "error",
                    "error_code": "proposal_not_found",
                    "error": "Proposal not found or not owned by caller.",
                }
            if proposal.state != "awaiting_creds":
                return {
                    "status": "error",
                    "error_code": "wrong_state",
                    "error": (
                        f"Proposal is in {proposal.state!r}; OAuth can "
                        f"only be initiated from 'awaiting_creds'."
                    ),
                    "state": proposal.state,
                }

            from modules.api._provider_kinds.registry import (
                load_all_kinds,
            )

            kinds_map = load_all_kinds()
            cfg = kinds_map.get(proposal.kind)
            if cfg is None or cfg.integration_self is None:
                return {
                    "status": "error",
                    "error_code": "kind_descriptor_missing",
                    "error": (
                        f"Kind {proposal.kind!r} has no integration_self "
                        f"descriptor."
                    ),
                }

            provider_name = self._resolve_oauth_provider_name(
                proposal, cfg.integration_self
            )
            if not provider_name:
                return {
                    "status": "error",
                    "error_code": "no_oauth_config",
                    "error": (
                        "Couldn't pick an OAuth config for this "
                        "proposal. Set 'provider_name' on the "
                        "intended_config (e.g., 'discord_bot', "
                        "'google_calendar', 'linear')."
                    ),
                }

            from modules.services.integration_oauth_service import (
                IntegrationOAuthService,
                get_oauth_config,
            )

            oauth_config = get_oauth_config(provider_name)
            if oauth_config is None:
                return {
                    "status": "error",
                    "error_code": "unknown_oauth_provider",
                    "error": (
                        f"OAuth config not registered for provider_name="
                        f"{provider_name!r}. Add it to "
                        f"INTEGRATION_OAUTH_CONFIGS."
                    ),
                }

            chosen_redirect = (
                redirect_uri or self._default_redirect_uri()
            )

            try:
                service = IntegrationOAuthService(
                    db, ecosystem_id=ecosystem_id, agent_id=agent_id
                )
                auth_url, state = await service.get_authorization_url(
                    provider_name=provider_name,
                    redirect_uri=chosen_redirect,
                    provider_id=proposal.id,
                    additional_scopes=additional_scopes,
                )
            except Exception as exc:
                logger.exception(
                    "OAuth URL build failed for proposal=%s provider=%s",
                    proposal.id,
                    provider_name,
                )
                _emit_audit(
                    self._get_db_session(),
                    action="initiate_oauth",
                    agent_id=agent_id,
                    ecosystem_id=ecosystem_id,
                    success=False,
                    error_code="oauth_url_failed",
                    error_message=str(exc),
                    details={
                        "proposal_id": proposal.id,
                        "provider_name": provider_name,
                    },
                )
                return {
                    "status": "error",
                    "error_code": "oauth_url_failed",
                    "error": (
                        f"Failed to build OAuth authorization URL: {exc}"
                    ),
                }

            intended = dict(proposal.intended_config or {})
            intended["_oauth_flow"] = {
                "provider_name": provider_name,
                "redirect_uri": chosen_redirect,
                "state": state,
                "initiated_at": _utcnow().isoformat(),
            }
            proposal.intended_config = intended
            proposal.state = "oauth_url_emitted"

            self._append_state_transition(
                proposal,
                to_state="oauth_url_emitted",
                by_agent_id=agent_id,
                details={
                    "provider_name": provider_name,
                    "redirect_uri": chosen_redirect,
                },
            )
            db.commit()

            _emit_audit(
                self._get_db_session(),
                action="initiate_oauth",
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
                success=True,
                details={
                    "proposal_id": proposal.id,
                    "provider_name": provider_name,
                },
            )

            return {
                "status": "success",
                "success": True,
                "proposal_id": proposal.id,
                "provider_name": provider_name,
                "authorize_url": auth_url,
                "redirect_uri": chosen_redirect,
                "state": "oauth_url_emitted",
                "next_step": (
                    "operator visits authorize_url, completes the "
                    "provider's consent flow, copies the redirected "
                    "URL from their browser bar, and pastes it back "
                    "via complete_oauth(proposal_id, callback_url)"
                ),
            }
        except Exception as exc:
            db.rollback()
            logger.exception(
                "initiate_oauth failed for proposal=%s",
                proposal_id,
            )
            return {
                "status": "error",
                "error_code": "exception",
                "error": str(exc),
            }
        finally:
            try:
                db.close()
            except Exception:  # pragma: no cover
                pass

    @mcp_tool(
        name="complete_oauth",
        title="Finalise the OAuth flow with the callback URL",
        description=(
            "Consume a callback URL the operator pasted back from their "
            "browser. For standard OAuth providers (Linear, Google, "
            "Outlook, etc.) this exchanges the ``code`` parameter for "
            "access + refresh tokens, persists them via "
            "``UnifiedCredentialService.store_oauth_tokens``, marks the "
            "oauth_token slot filled. For Discord bot installs there's "
            "no token exchange — the tool just confirms the redirect "
            "carried ``guild_id`` and marks the slot filled. When all "
            "required credential slots are filled, the proposal "
            "transitions to ``credentials_stored``."
        ),
        read_only=False,
        cacheable=False,
        estimated_duration=DurationEstimate.MODERATE,
        required_scopes=["integration.complete_oauth"],
    )
    async def _complete_oauth(
        self,
        proposal_id: int,
        callback_url: str,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Finalise an OAuth flow opened by ``initiate_oauth``."""
        if agent_id is None or ecosystem_id is None:
            return {
                "status": "error",
                "error": (
                    "caller agent_id / ecosystem_id missing from "
                    "MCPContext — complete_oauth is restricted to "
                    "agent-identity callers"
                ),
            }
        if proposal_id is None:
            return {"status": "error", "error": "`proposal_id` is required"}
        if not callback_url:
            return {"status": "error", "error": "`callback_url` is required"}

        try:
            from modules.models import IntegrationProposal
        except ImportError:  # pragma: no cover
            return {
                "status": "error",
                "error": "IntegrationProposal model unavailable",
            }

        db = self._get_db_session()
        try:
            proposal = (
                db.query(IntegrationProposal)
                .filter(IntegrationProposal.id == proposal_id)
                .first()
            )
            if (
                proposal is None
                or proposal.ecosystem_id != ecosystem_id
                or proposal.agent_id != agent_id
            ):
                _emit_audit(
                    self._get_db_session(),
                    action="complete_oauth",
                    agent_id=agent_id,
                    ecosystem_id=ecosystem_id,
                    success=False,
                    error_code="proposal_not_found",
                    error_message="proposal not owned by caller",
                    details={"proposal_id": proposal_id},
                )
                return {
                    "status": "error",
                    "error_code": "proposal_not_found",
                    "error": "Proposal not found or not owned by caller.",
                }
            if proposal.state != "oauth_url_emitted":
                return {
                    "status": "error",
                    "error_code": "wrong_state",
                    "error": (
                        f"Proposal is in {proposal.state!r}; OAuth can "
                        f"only be completed from 'oauth_url_emitted'."
                    ),
                    "state": proposal.state,
                }

            flow = (proposal.intended_config or {}).get("_oauth_flow") or {}
            provider_name = flow.get("provider_name")
            expected_state = flow.get("state")
            redirect_uri = flow.get("redirect_uri")
            if not provider_name or not redirect_uri:
                return {
                    "status": "error",
                    "error_code": "flow_state_lost",
                    "error": (
                        "Proposal is in 'oauth_url_emitted' but the "
                        "flow context is missing — re-run initiate_oauth."
                    ),
                }

            params = self._parse_callback(callback_url)
            returned_state = params.get("state")
            if (
                expected_state
                and returned_state
                and returned_state != expected_state
            ):
                _emit_audit(
                    self._get_db_session(),
                    action="complete_oauth",
                    agent_id=agent_id,
                    ecosystem_id=ecosystem_id,
                    success=False,
                    error_code="state_mismatch",
                    error_message="callback state does not match",
                    details={"proposal_id": proposal.id},
                )
                return {
                    "status": "error",
                    "error_code": "state_mismatch",
                    "error": (
                        "OAuth callback state does not match the value "
                        "issued by initiate_oauth. The flow may have "
                        "been intercepted; re-run initiate_oauth and "
                        "complete again from a fresh authorize URL."
                    ),
                }

            from modules.api._provider_kinds.registry import (
                load_all_kinds,
            )

            kinds_map = load_all_kinds()
            cfg = kinds_map.get(proposal.kind)
            descriptor = cfg.integration_self if cfg else None

            stored_slots = list(
                (proposal.intended_config or {}).get("_stored_slots") or []
            )

            if provider_name in self._OAUTH_NO_CODE_EXCHANGE:
                if not params.get("guild_id"):
                    return {
                        "status": "error",
                        "error_code": "missing_guild_id",
                        "error": (
                            "Discord bot-install callback didn't carry "
                            "a guild_id — the operator likely cancelled "
                            "the install flow."
                        ),
                    }
                intended = dict(proposal.intended_config or {})
                intended["guild_id"] = params.get("guild_id")
                if params.get("permissions"):
                    intended["permissions"] = params.get("permissions")
                proposal.intended_config = intended
                advance_details = {
                    "provider_name": provider_name,
                    "kind": "no_code_exchange",
                    "guild_id": params.get("guild_id"),
                }
            else:
                code = params.get("code")
                if not code:
                    return {
                        "status": "error",
                        "error_code": "missing_code",
                        "error": (
                            "OAuth callback did not include a ``code`` "
                            "parameter. The user may have denied consent "
                            "or the provider's response shape is unusual."
                        ),
                    }
                try:
                    from modules.services.integration_oauth_service import (
                        IntegrationOAuthService,
                    )

                    service = IntegrationOAuthService(
                        db, ecosystem_id=ecosystem_id, agent_id=agent_id
                    )
                    await service.exchange_code(
                        provider_name=provider_name,
                        code=code,
                        redirect_uri=redirect_uri,
                        provider_id=proposal.id,
                        user_id=None,
                        state=returned_state,
                    )
                except Exception as exc:
                    logger.exception(
                        "OAuth code exchange failed for proposal=%s "
                        "provider=%s",
                        proposal.id,
                        provider_name,
                    )
                    _emit_audit(
                        self._get_db_session(),
                        action="complete_oauth",
                        agent_id=agent_id,
                        ecosystem_id=ecosystem_id,
                        success=False,
                        error_code="code_exchange_failed",
                        error_message=str(exc),
                        details={
                            "proposal_id": proposal.id,
                            "provider_name": provider_name,
                        },
                    )
                    return {
                        "status": "error",
                        "error_code": "code_exchange_failed",
                        "error": (
                            f"OAuth code exchange failed: {exc}"
                        ),
                    }

                if descriptor:
                    for s in descriptor.credential_shapes:
                        shape_kind = (
                            s.kind.value
                            if hasattr(s.kind, "value")
                            else str(s.kind)
                        )
                        if shape_kind in {
                            "oauth_token",
                            "oauth_refresh_token",
                        }:
                            if s.slot not in stored_slots:
                                stored_slots.append(s.slot)
                advance_details = {
                    "provider_name": provider_name,
                    "exchange_status": "success",
                    "kind": "code_exchange",
                }

            intended = dict(proposal.intended_config or {})
            intended["_stored_slots"] = stored_slots
            proposal.intended_config = intended

            advanced = False
            if descriptor:
                required = {
                    s.slot
                    for s in descriptor.credential_shapes
                    if s.required
                }
                missing_required = required - set(stored_slots)
                if not missing_required and provider_name in (
                    self._OAUTH_NO_CODE_EXCHANGE
                ):
                    proposal.state = "credentials_stored"
                    advanced = True
                elif not missing_required:
                    proposal.state = "credentials_stored"
                    advanced = True

            if not advanced and provider_name not in (
                self._OAUTH_NO_CODE_EXCHANGE
            ):
                proposal.state = "credentials_stored"
                advanced = True

            self._append_state_transition(
                proposal,
                to_state=proposal.state,
                by_agent_id=agent_id,
                details={
                    "event": "oauth_completed",
                    **advance_details,
                },
            )

            db.commit()

            _emit_audit(
                self._get_db_session(),
                action="complete_oauth",
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
                success=True,
                details={
                    "proposal_id": proposal.id,
                    "provider_name": provider_name,
                    "advanced_to": proposal.state,
                    **advance_details,
                },
            )

            return {
                "status": "success",
                "success": True,
                "proposal_id": proposal.id,
                "provider_name": provider_name,
                "state": proposal.state,
                "stored_slots": stored_slots,
                "advanced_to_credentials_stored": advanced
                and proposal.state == "credentials_stored",
                "next_step": (
                    "OAuth complete; proceed to bind_self_to_channel"
                    if proposal.state == "credentials_stored"
                    else (
                        "OAuth landed but proposal still awaiting "
                        "remaining credential slots"
                    )
                ),
            }
        except Exception as exc:
            db.rollback()
            logger.exception(
                "complete_oauth failed for proposal=%s",
                proposal_id,
            )
            return {
                "status": "error",
                "error_code": "exception",
                "error": str(exc),
            }
        finally:
            try:
                db.close()
            except Exception:  # pragma: no cover
                pass
    # ──────────────────────────────────────────────────────────────────
    # bind_self_to_channel (Phase 1 PR #10)
    # ──────────────────────────────────────────────────────────────────

    #: Internal keys on ``IntegrationProposal.intended_config`` that
    #: ``bind_self_to_channel`` must NOT copy into the provider's
    #: ``provider_config`` blob. These are install-time bookkeeping
    #: only and don't belong on the live row.
    _INTERNAL_INTENDED_CONFIG_KEYS = frozenset({
        "_stored_slots",
        "_oauth_flow",
    })

    def _resolve_credential_value(
        self, ecosystem_id: int, proposal_id: int, slot: str
    ) -> Optional[str]:
        """Look up one stored credential value by proposal + slot.

        Returns the single-string credential, or ``None`` if it isn't
        found / isn't a single-string shape. Used by
        ``bind_self_to_channel`` to populate the provider row's
        ``provider_config`` JSONB from the values
        ``store_integration_credential`` (PR #8) wrote under the
        proposal namespace.
        """
        try:
            from modules.services.credential_service import (
                UnifiedCredentialService,
            )
        except ImportError:  # pragma: no cover
            return None
        try:
            db = self._get_db_session()
            try:
                svc = UnifiedCredentialService(
                    db, ecosystem_id=ecosystem_id
                )
                # PR #8 stored slots at:
                #   namespace="integration_self",
                #   identifier=f"proposal_{proposal_id}__slot_{slot}",
                #   shape_type="api_key"
                # ``get_credential`` returns a dict like
                # ``{"api_key": "<value>", "__shape__": ...}``.
                row = svc.get_credential(
                    namespace="integration_self",
                    identifier=f"proposal_{proposal_id}__slot_{slot}",
                )
                if not row:
                    return None
                return row.get("api_key") or row.get(slot)
            finally:
                try:
                    db.close()
                except Exception:  # pragma: no cover
                    pass
        except Exception:  # pragma: no cover — defensive
            logger.warning(
                "Credential lookup failed for proposal=%s slot=%s",
                proposal_id,
                slot,
                exc_info=True,
            )
            return None

    def _build_provider_config(
        self,
        proposal,
        descriptor,
    ) -> Dict[str, Any]:
        """Build the ``provider_config`` JSONB for the new ``*Provider``
        row from the proposal's intended_config + stored credentials.

        Rules:
          - Underscore-prefixed internal keys on intended_config
            (``_stored_slots``, ``_oauth_flow``) are NOT copied.
          - For every credential slot the agent stored via
            ``store_integration_credential``, the value is fetched from
            ``UnifiedCredentialService`` and inserted under the slot's
            name. (OAuth tokens stored via ``complete_oauth`` are
            already in their dedicated cred slot and are NOT duplicated
            here — they're referenced via the provider's
            ``credential_key_prefix`` at runtime.)
        """
        result: Dict[str, Any] = {}
        # 1. Copy the agent-supplied intended_config (minus internals).
        for key, value in (proposal.intended_config or {}).items():
            if key in self._INTERNAL_INTENDED_CONFIG_KEYS:
                continue
            if isinstance(key, str) and key.startswith("_"):
                # Defensive: any other underscore-prefixed key is
                # treated as internal too.
                continue
            result[key] = value

        # 2. Resolve each stored slot to its persisted value.
        stored_slots = (
            (proposal.intended_config or {}).get("_stored_slots") or []
        )
        for slot in stored_slots:
            # Find the slot's descriptor entry so we can skip OAuth
            # shapes (those go through credential_key_prefix, not
            # provider_config).
            shape_entry = None
            for s in descriptor.credential_shapes:
                if s.slot == slot:
                    shape_entry = s
                    break
            if shape_entry is None:
                continue
            shape_kind = (
                shape_entry.kind.value
                if hasattr(shape_entry.kind, "value")
                else str(shape_entry.kind)
            )
            if shape_kind in {"oauth_token", "oauth_refresh_token"}:
                # OAuth tokens are referenced via credential_key_prefix
                # at runtime; not duplicated into provider_config.
                continue
            value = self._resolve_credential_value(
                proposal.ecosystem_id, proposal.id, slot
            )
            if value is not None:
                result[slot] = value
        return result

    def _co_write_status(self, descriptor) -> Dict[str, Any]:
        """Surface declared co-writes that PR #10 doesn't fully
        execute yet.

        Co-writes typically need a ``dedup_by`` value pair that's only
        available post-OAuth-userinfo (e.g. ``external_account_id``
        comes from the OAuth userinfo response). The runner that
        actually creates ``ConnectedAccount`` co-write rows lands in a
        follow-up PR; this method just records what *would* be co-
        written so the audit / response surfaces the pending work.
        """
        return [
            {
                "name": cw.name,
                "model_cls_path": cw.model_cls_path,
                "dedup_by": list(cw.dedup_by),
                "status": "pending_followup",
            }
            for cw in (descriptor.co_writes or ())
        ]

    @mcp_tool(
        name="bind_self_to_channel",
        title="Materialize provider row + bind the agent to a channel",
        description=(
            "Atomic install step. Reads the proposal's stored credential "
            "slots, materializes the kind's primary ``*Provider`` row, "
            "creates the matching ``Agent*Binding`` linking the calling "
            "agent to the supplied ``channel_id``, and transitions the "
            "proposal to ``binding_created``. Refuses unless the "
            "proposal is in ``credentials_stored``. Co-writes declared "
            "by the kind's descriptor (e.g. ConnectedAccount for "
            "Google/Microsoft OAuth kinds) are recorded as "
            "pending_followup — the runner that creates them ships in a "
            "follow-up PR."
        ),
        read_only=False,
        cacheable=False,
        estimated_duration=DurationEstimate.MODERATE,
        required_scopes=["integration.bind_self"],
    )
    async def _bind_self_to_channel(
        self,
        proposal_id: int,
        channel_id: str,
        channel_type: Optional[str] = None,
        display_name: Optional[str] = None,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Materialise the provider row + bind the agent.

        Args:
            proposal_id: Target proposal in ``credentials_stored``.
            channel_id: The provider-side identifier of the channel /
                mailbox / calendar / phone-number the agent wants to
                bind to.
            channel_type: Optional kind-specific channel type tag
                (e.g. ``"channel"`` vs ``"dm"`` for Discord).
            display_name: Optional human-friendly label for the
                provider row.
        """
        if agent_id is None or ecosystem_id is None:
            return {
                "status": "error",
                "error": (
                    "caller agent_id / ecosystem_id missing from "
                    "MCPContext — bind_self_to_channel is restricted "
                    "to agent-identity callers"
                ),
            }
        if proposal_id is None:
            return {
                "status": "error",
                "error": "`proposal_id` is required",
            }
        if not channel_id:
            return {
                "status": "error",
                "error": "`channel_id` is required",
            }

        try:
            from modules.models import IntegrationProposal
        except ImportError:  # pragma: no cover
            return {
                "status": "error",
                "error": "IntegrationProposal model unavailable",
            }

        db = self._get_db_session()
        try:
            proposal = (
                db.query(IntegrationProposal)
                .filter(IntegrationProposal.id == proposal_id)
                .first()
            )
            if (
                proposal is None
                or proposal.ecosystem_id != ecosystem_id
                or proposal.agent_id != agent_id
            ):
                _emit_audit(
                    self._get_db_session(),
                    action="bind_self_to_channel",
                    agent_id=agent_id,
                    ecosystem_id=ecosystem_id,
                    success=False,
                    error_code="proposal_not_found",
                    error_message="proposal not owned by caller",
                    details={"proposal_id": proposal_id},
                )
                return {
                    "status": "error",
                    "error_code": "proposal_not_found",
                    "error": "Proposal not found or not owned by caller.",
                }

            if proposal.state != "credentials_stored":
                return {
                    "status": "error",
                    "error_code": "wrong_state",
                    "error": (
                        f"Proposal is in {proposal.state!r}; binding "
                        f"requires 'credentials_stored'."
                    ),
                    "state": proposal.state,
                }

            from modules.api._provider_kinds.registry import (
                load_all_kinds,
            )

            kinds_map = load_all_kinds()
            cfg = kinds_map.get(proposal.kind)
            if cfg is None or cfg.integration_self is None:
                return {
                    "status": "error",
                    "error_code": "kind_descriptor_missing",
                    "error": (
                        f"Kind {proposal.kind!r} no longer has an "
                        f"integration_self descriptor."
                    ),
                }
            descriptor = cfg.integration_self

            provider_cls = cfg.model_cls
            if provider_cls is None:
                return {
                    "status": "error",
                    "error_code": "primary_model_missing",
                    "error": (
                        f"Kind {proposal.kind!r} has no primary ORM "
                        f"model_cls registered."
                    ),
                }
            binding_cls = cfg.binding_model_cls
            binding_fk_attr = cfg.binding_provider_fk_attr

            provider_config = self._build_provider_config(
                proposal, descriptor
            )
            provider_name = provider_config.get("provider_name")
            if not provider_name:
                return {
                    "status": "error",
                    "error_code": "provider_name_missing",
                    "error": (
                        "Proposal's intended_config has no "
                        "'provider_name'. The agent must set this "
                        "before bind_self_to_channel can pick the right "
                        "underlying provider type."
                    ),
                }

            try:
                # 1. Primary Provider row.
                row_kwargs: Dict[str, Any] = {
                    "ecosystem_id": ecosystem_id,
                    "provider_name": provider_name,
                    "provider_config": provider_config,
                }
                # Only set ``display_name`` when the model has that
                # column. ``CommunicationProvider`` and
                # ``ProjectProvider`` don't — passing the kwarg would
                # raise ``TypeError`` mid-write and roll the install
                # back. ``CalendarProvider`` + ``EmailProvider`` do,
                # so the human-readable label still lands there.
                provider_cols = {c.name for c in provider_cls.__table__.columns}
                if "display_name" in provider_cols:
                    if display_name:
                        row_kwargs["display_name"] = display_name
                    else:
                        row_kwargs["display_name"] = (
                            f"{provider_name} (proposal #{proposal.id})"
                        )

                # OAuth status: if the proposal completed OAuth, mark
                # the row authenticated; otherwise let the kind's
                # oauth_status_resolver (or default) decide.
                if (proposal.intended_config or {}).get("_oauth_flow"):
                    row_kwargs["oauth_status"] = "connected"

                provider_row = provider_cls(**row_kwargs)
                db.add(provider_row)
                db.flush()  # populate provider_row.id

                # 2. Binding row (if the kind has a binding model).
                binding_row = None
                if binding_cls is not None and binding_fk_attr is not None:
                    binding_kwargs: Dict[str, Any] = {
                        "agent_id": agent_id,
                        "channel_id": channel_id,
                        binding_fk_attr: provider_row.id,
                    }
                    if channel_type and hasattr(
                        binding_cls, "channel_type"
                    ):
                        binding_kwargs["channel_type"] = channel_type
                    binding_row = binding_cls(**binding_kwargs)
                    db.add(binding_row)
                    db.flush()  # populate binding_row.id

                proposal.state = "binding_created"
                proposal.completed_provider_id = provider_row.id
                co_writes_status = self._co_write_status(descriptor)

                self._append_state_transition(
                    proposal,
                    to_state="binding_created",
                    by_agent_id=agent_id,
                    details={
                        "provider_id": provider_row.id,
                        "binding_id": (
                            binding_row.id if binding_row else None
                        ),
                        "channel_id": channel_id,
                        "co_writes_pending": [
                            cw["name"] for cw in co_writes_status
                        ],
                    },
                )

                db.commit()
            except Exception as exc:
                db.rollback()
                logger.exception(
                    "bind_self_to_channel failed mid-write for "
                    "proposal=%s",
                    proposal.id,
                )
                _emit_audit(
                    self._get_db_session(),
                    action="bind_self_to_channel",
                    agent_id=agent_id,
                    ecosystem_id=ecosystem_id,
                    success=False,
                    error_code="row_write_failed",
                    error_message=str(exc),
                    details={
                        "proposal_id": proposal.id,
                        "channel_id": channel_id,
                    },
                )
                return {
                    "status": "error",
                    "error_code": "row_write_failed",
                    "error": (
                        f"Multi-row install failed mid-transaction: "
                        f"{exc}"
                    ),
                }

            _emit_audit(
                self._get_db_session(),
                action="bind_self_to_channel",
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
                success=True,
                details={
                    "proposal_id": proposal.id,
                    "provider_id": provider_row.id,
                    "binding_id": (
                        binding_row.id if binding_row else None
                    ),
                    "channel_id": channel_id,
                    "co_writes_pending": [
                        cw["name"] for cw in co_writes_status
                    ],
                },
            )

            return {
                "status": "success",
                "success": True,
                "proposal_id": proposal.id,
                "state": proposal.state,
                "provider_id": provider_row.id,
                "binding_id": (
                    binding_row.id if binding_row else None
                ),
                "channel_id": channel_id,
                "co_writes_pending": co_writes_status,
                "next_step": (
                    "call verify_install(proposal_id) to run the "
                    "kind's health check + smoke and advance to "
                    "'active'"
                ),
            }
        except Exception as exc:
            db.rollback()
            logger.exception(
                "bind_self_to_channel failed for proposal=%s",
                proposal_id,
            )
            return {
                "status": "error",
                "error_code": "exception",
                "error": str(exc),
            }
        finally:
            try:
                db.close()
            except Exception:  # pragma: no cover
                pass
    # ──────────────────────────────────────────────────────────────────
    # verify_install (Phase 1 PR #11)
    # ──────────────────────────────────────────────────────────────────

    #: Provider names whose post-binding verification includes a
    #: kind-specific smoke step (e.g. Discord slash-command sync).
    _VERIFY_STEPS_BY_PROVIDER = {
        "discord": ("provider_health", "slash_command_sync"),
        "discord_bot": ("provider_health", "slash_command_sync"),
    }

    def _verify_provider_health(
        self, provider_row
    ) -> Dict[str, Any]:
        """Run the kind's standard health check.

        Looks for a ``health_check`` method on the provider row, or
        falls back to a simple is_active + oauth_status sanity check.
        Returns ``{"ok": bool, "details": ...}``.
        """
        if hasattr(provider_row, "health_check"):
            try:
                hc = provider_row.health_check()
                if isinstance(hc, dict):
                    ok = bool(hc.get("ok") or hc.get("healthy"))
                    return {"ok": ok, "details": hc}
                return {
                    "ok": bool(hc),
                    "details": "health_check returned " + (
                        "truthy" if hc else "falsy"
                    ),
                }
            except Exception as exc:  # pragma: no cover — defensive
                logger.warning(
                    "provider.health_check raised: %s", exc
                )
                return {
                    "ok": False,
                    "details": "health_check raised: " + str(exc),
                }

        is_active = getattr(provider_row, "is_active", True)
        oauth_status = getattr(provider_row, "oauth_status", None)
        ok = bool(is_active) and oauth_status not in {
            "needs_auth",
            "expired",
            "revoked",
            "error",
        }
        return {
            "ok": ok,
            "details": (
                "is_active=" + str(is_active) +
                ", oauth_status=" + str(oauth_status)
            ),
        }

    def _discord_slash_command_sync(
        self, provider_row
    ) -> Dict[str, Any]:
        """Register/refresh the bot slash commands on Discord.

        PUTs to ``/applications/{app_id}/commands`` with a minimal
        ``/ping`` slash command (tenants override via
        ``provider_config.slash_commands``). Returns ``ok``,
        ``commands_registered``, ``details``.
        """
        cfg = provider_row.provider_config or {}
        application_id = cfg.get("application_id") or cfg.get("app_id")
        bot_token = cfg.get("bot_token")
        if not application_id or not bot_token:
            return {
                "ok": False,
                "details": (
                    "Discord provider_config missing application_id or "
                    "bot_token; slash-command sync skipped."
                ),
                "commands_registered": 0,
            }

        commands = cfg.get("slash_commands") or [
            {
                "name": "ping",
                "description": "Smoke test the bot is reachable.",
                "type": 1,
            }
        ]

        try:
            import requests

            url = (
                "https://discord.com/api/v10/applications/"
                + str(application_id) + "/commands"
            )
            resp = requests.put(
                url,
                headers={
                    "Authorization": "Bot " + bot_token,
                    "Content-Type": "application/json",
                    "User-Agent": (
                        "LaborForge-DiscordBot "
                        "(https://laborforge.io, 1.0)"
                    ),
                },
                json=commands,
                timeout=15,
            )
            if resp.status_code >= 400:
                return {
                    "ok": False,
                    "details": (
                        "Discord returned HTTP " + str(resp.status_code)
                        + ": " + resp.text[:200]
                    ),
                    "commands_registered": 0,
                }
            registered = resp.json() if resp.content else []
            return {
                "ok": True,
                "details": "slash commands synced",
                "commands_registered": (
                    len(registered) if isinstance(registered, list) else 0
                ),
            }
        except Exception as exc:
            return {
                "ok": False,
                "details": "Discord API call raised: " + str(exc),
                "commands_registered": 0,
            }

    @mcp_tool(
        name="verify_install",
        title="Run the kind's health check + smoke + advance to active",
        description=(
            "Run the kind's post-binding verification: a generic health "
            "check against the provider row plus any kind-specific smoke "
            "(Discord slash-command sync via "
            "``PUT /applications/{id}/commands``). On success the "
            "proposal transitions through ``inbound_routing_configured`` "
            "to ``verified`` to ``active``. On failure the proposal "
            "stays at ``binding_created`` and the result includes "
            "which step failed."
        ),
        read_only=False,
        cacheable=False,
        estimated_duration=DurationEstimate.MODERATE,
        required_scopes=[],
    )
    async def _verify_install(
        self,
        proposal_id: int,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Run verification + advance the proposal to ``active``."""
        if agent_id is None or ecosystem_id is None:
            return {
                "status": "error",
                "error": (
                    "caller agent_id / ecosystem_id missing from "
                    "MCPContext — verify_install is restricted to "
                    "agent-identity callers"
                ),
            }
        if proposal_id is None:
            return {
                "status": "error",
                "error": "`proposal_id` is required",
            }

        try:
            from modules.models import IntegrationProposal
        except ImportError:  # pragma: no cover
            return {
                "status": "error",
                "error": "IntegrationProposal model unavailable",
            }

        db = self._get_db_session()
        try:
            proposal = (
                db.query(IntegrationProposal)
                .filter(IntegrationProposal.id == proposal_id)
                .first()
            )
            if (
                proposal is None
                or proposal.ecosystem_id != ecosystem_id
                or proposal.agent_id != agent_id
            ):
                _emit_audit(
                    self._get_db_session(),
                    action="verify_install",
                    agent_id=agent_id,
                    ecosystem_id=ecosystem_id,
                    success=False,
                    error_code="proposal_not_found",
                    error_message="proposal not owned by caller",
                    details={"proposal_id": proposal_id},
                )
                return {
                    "status": "error",
                    "error_code": "proposal_not_found",
                    "error": "Proposal not found or not owned by caller.",
                }

            if proposal.state != "binding_created":
                return {
                    "status": "error",
                    "error_code": "wrong_state",
                    "error": (
                        "Proposal is in " + repr(proposal.state)
                        + "; verify requires 'binding_created'."
                    ),
                    "state": proposal.state,
                }

            if proposal.completed_provider_id is None:
                return {
                    "status": "error",
                    "error_code": "no_provider_row",
                    "error": (
                        "Proposal has no completed_provider_id — "
                        "bind_self_to_channel must run first."
                    ),
                }

            from modules.api._provider_kinds.registry import (
                load_all_kinds,
            )

            kinds_map = load_all_kinds()
            cfg = kinds_map.get(proposal.kind)
            if cfg is None:
                return {
                    "status": "error",
                    "error_code": "kind_descriptor_missing",
                    "error": (
                        "Kind " + repr(proposal.kind)
                        + " no longer registered."
                    ),
                }

            provider_row = (
                db.query(cfg.model_cls)
                .filter(cfg.model_cls.id == proposal.completed_provider_id)
                .first()
            )
            if provider_row is None:
                return {
                    "status": "error",
                    "error_code": "provider_row_missing",
                    "error": (
                        "Linked provider row was deleted between bind "
                        "and verify."
                    ),
                }

            steps_run: List[Dict[str, Any]] = []

            health = self._verify_provider_health(provider_row)
            steps_run.append({"name": "provider_health", **health})
            if not health.get("ok"):
                _emit_audit(
                    self._get_db_session(),
                    action="verify_install",
                    agent_id=agent_id,
                    ecosystem_id=ecosystem_id,
                    success=False,
                    error_code="health_check_failed",
                    error_message=str(health.get("details")),
                    details={
                        "proposal_id": proposal.id,
                        "steps_run": steps_run,
                    },
                )
                return {
                    "status": "error",
                    "error_code": "health_check_failed",
                    "error": (
                        "Provider health check failed: "
                        + str(health.get("details"))
                    ),
                    "steps_run": steps_run,
                }

            provider_name = (provider_row.provider_config or {}).get(
                "provider_name"
            ) or getattr(provider_row, "provider_name", None)
            extra_steps = self._VERIFY_STEPS_BY_PROVIDER.get(
                provider_name, ()
            )
            if "slash_command_sync" in extra_steps:
                smoke = self._discord_slash_command_sync(provider_row)
                steps_run.append(
                    {"name": "slash_command_sync", **smoke}
                )
                if not smoke.get("ok"):
                    _emit_audit(
                        self._get_db_session(),
                        action="verify_install",
                        agent_id=agent_id,
                        ecosystem_id=ecosystem_id,
                        success=False,
                        error_code="slash_command_sync_failed",
                        error_message=str(smoke.get("details")),
                        details={
                            "proposal_id": proposal.id,
                            "steps_run": steps_run,
                        },
                    )
                    return {
                        "status": "error",
                        "error_code": "slash_command_sync_failed",
                        "error": (
                            "Slash-command sync failed: "
                            + str(smoke.get("details"))
                        ),
                        "steps_run": steps_run,
                    }

                self._append_state_transition(
                    proposal,
                    to_state="inbound_routing_configured",
                    by_agent_id=agent_id,
                    details={
                        "step": "slash_command_sync",
                        "commands_registered": smoke.get(
                            "commands_registered"
                        ),
                    },
                )

            self._append_state_transition(
                proposal,
                to_state="verified",
                by_agent_id=agent_id,
                details={
                    "steps_run": [s.get("name") for s in steps_run],
                },
            )
            proposal.state = "active"
            proposal.completed_at = _utcnow()
            self._append_state_transition(
                proposal,
                to_state="active",
                by_agent_id=agent_id,
                details={"reason": "verify_install passed all checks"},
            )

            db.commit()

            _emit_audit(
                self._get_db_session(),
                action="verify_install",
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
                success=True,
                details={
                    "proposal_id": proposal.id,
                    "provider_id": proposal.completed_provider_id,
                    "steps_run": steps_run,
                },
            )

            return {
                "status": "success",
                "success": True,
                "proposal_id": proposal.id,
                "provider_id": proposal.completed_provider_id,
                "state": proposal.state,
                "steps_run": steps_run,
                "next_step": (
                    "install is active — the agent can now use the "
                    "provider's capabilities"
                ),
            }
        except Exception as exc:
            db.rollback()
            logger.exception(
                "verify_install failed for proposal=%s",
                proposal_id,
            )
            _emit_audit(
                self._get_db_session(),
                action="verify_install",
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
                success=False,
                error_code="exception",
                error_message=str(exc),
                details={"proposal_id": proposal_id},
            )
            return {
                "status": "error",
                "error_code": "exception",
                "error": str(exc),
            }
        finally:
            try:
                db.close()
            except Exception:  # pragma: no cover
                pass
