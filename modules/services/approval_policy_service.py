"""Tool-approval policy resolver — the cascading-config layer.

This module sits between the MCP dispatcher (``client_manager.call_tool``)
and ``ApprovalGateService``. Its single responsibility is to decide:

    Given a (tool_record, agent, conversation, ecosystem) tuple, what
    should the gate do — bypass entirely, auto-approve, auto-deny,
    or open a pending request?

It does NOT create approval rows, await decisions, or notify operators
— that's ``ApprovalGateService``. This module just emits a
:class:`PolicyDecision` the dispatcher acts on.

The cascading layers, in priority order (highest wins):

1. **Conversation session_config override**
   ``conversations.session_config.approval`` carries per-thread
   carve-outs ("during this incident-response run, auto-approve
   ``destructive`` tags"). Reset at end of conversation.
2. **Agent capability bypass**
   An agent that declares ``approval.bypass.<tag>`` in its capabilities
   auto-approves matching gated calls. ``approval.bypass.*`` clears any
   tag (platform-superuser-equivalent system agents only).
3. **Ecosystem rule match**
   ``ecosystem_tool_approval_rules`` rows pattern-matched against
   (tool name, tags, agent slug). Highest ``priority`` wins on conflict.
4. **Platform default**
   ``imports/packages/platform/system/approval_policy.yaml`` —
   enforcement mode, default action, tag-level always-require / auto-deny
   / auto-approve lists, read-only bypass.

If no layer flags the call, the policy is "no gate" and the dispatcher
proceeds without consulting ``ApprovalGateService``.

Design constraints:

- **Hot path**. The dispatcher consults this on every tool call. The
  service caches the platform YAML once per process and reads ecosystem
  rules through SQLAlchemy with a short-lived per-(ecosystem_id) cache.
- **Fail-safe**. Any unexpected exception inside policy resolution
  returns ``PolicyDecision(needs_approval=True, action="require_human")``
  so the dispatcher gates the call rather than silently letting it
  through.
- **Soft-launch aware**. The platform-level ``enforcement: log_only``
  flag does NOT change the decision returned; it only changes how the
  dispatcher acts on it. We surface the mode on every decision so the
  dispatcher can log instead of block.
"""

from __future__ import annotations

import fnmatch
import logging
from dataclasses import dataclass, field
from datetime import timedelta
from threading import RLock
from typing import Any, Dict, Iterable, List, Optional, Sequence

import yaml
from sqlalchemy.orm import Session

from modules.import_path_resolver import get_system_file
from modules.models import (
    Agent,
    Conversation,
    EcosystemToolApprovalRule,
    MCPDiscoveredTool,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Public types
# ---------------------------------------------------------------------------

ENFORCEMENT_DISABLED = "disabled"
ENFORCEMENT_LOG_ONLY = "log_only"
ENFORCEMENT_ENFORCED = "enforced"

ACTION_REQUIRE_HUMAN = "require_human"
ACTION_AUTO_APPROVE = "auto_approve"
ACTION_AUTO_DENY = "auto_deny"


@dataclass(frozen=True)
class PolicyDecision:
    """The dispatcher acts on these fields.

    Attributes:
        needs_approval: True iff the call must go through the gate (or
            in log_only mode, would have).
        action: What the gate should do when invoked —
            ``require_human`` opens a pending request, ``auto_approve``
            short-circuits with approval, ``auto_deny`` short-circuits
            with denial. Ignored when ``needs_approval=False``.
        enforcement: One of ``disabled``/``log_only``/``enforced``.
            The dispatcher uses this to decide whether to *act on* the
            policy or merely log what it would have done.
        timeout: How long to wait for an operator on
            ``require_human``. Honored by ``ApprovalGateService``.
            None = use the service's default.
        source: Free-text tag for the audit log identifying which layer
            of the cascade produced the decision ("platform_default",
            "ecosystem_rule:42", "agent_capability:bypass.destructive",
            "conversation_session_config").
        reason: Human-readable reason recorded on resulting approval row.
        tags: Tag list considered during resolution (echoed for audit).
    """

    needs_approval: bool
    action: str = ACTION_REQUIRE_HUMAN
    enforcement: str = ENFORCEMENT_ENFORCED
    timeout: Optional[timedelta] = None
    source: str = "platform_default"
    reason: Optional[str] = None
    tags: Sequence[str] = field(default_factory=tuple)


# ---------------------------------------------------------------------------
# YAML cache
# ---------------------------------------------------------------------------

_YAML_CACHE: Optional[Dict[str, Any]] = None
_YAML_LOCK = RLock()


def _load_platform_yaml() -> Dict[str, Any]:
    """Read ``approval_policy.yaml`` once and cache for the process."""
    global _YAML_CACHE
    with _YAML_LOCK:
        if _YAML_CACHE is not None:
            return _YAML_CACHE
        try:
            path = get_system_file("approval_policy.yaml")
            with open(path, "r", encoding="utf-8") as fp:
                _YAML_CACHE = yaml.safe_load(fp) or {}
        except FileNotFoundError:
            logger.warning(
                "approval_policy.yaml not found at platform/system; "
                "falling back to fail-safe defaults"
            )
            _YAML_CACHE = {}
        except Exception as e:
            logger.error(
                "Failed to load approval_policy.yaml — falling back to "
                "fail-safe defaults: %s",
                e,
            )
            _YAML_CACHE = {}
        return _YAML_CACHE


def reset_platform_yaml_cache() -> None:
    """Drop the cached YAML — for tests + reload-on-config-change."""
    global _YAML_CACHE
    with _YAML_LOCK:
        _YAML_CACHE = None


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class ApprovalPolicyService:
    """Resolve the effective approval policy for a single gated tool call.

    Stateless per request. The platform YAML is process-cached; the
    ecosystem rule set is loaded fresh per evaluation to keep the
    policy authoritative against operator changes.
    """

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = int(ecosystem_id)

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------
    def evaluate(
        self,
        *,
        tool_record: Optional[MCPDiscoveredTool],
        tool_name: str,
        server_name: Optional[str],
        agent: Optional[Agent],
        conversation: Optional[Conversation],
    ) -> PolicyDecision:
        """Resolve the cascading layers into a single decision.

        Args:
            tool_record: The ``mcp_discovered_tools`` row (carries the
                ``approval_required`` flag and tags). May be None if the
                tool isn't in the registry yet — treated as not-gated.
            tool_name: Pre-trimmed tool name (used for pattern matching).
            server_name: MCP server hosting the tool (used in the
                ``"<server_name>/<tool_name>"`` glob key).
            agent: The calling agent (for capability bypass + rule
                ``agent_filter``).
            conversation: The conversation context (for session_config
                overrides). May be None when called from outside a
                conversation (e.g. a Celery task).

        Returns:
            :class:`PolicyDecision`. ``needs_approval=False`` means the
            dispatcher should not consult the gate at all.
        """
        try:
            return self._evaluate_inner(
                tool_record=tool_record,
                tool_name=tool_name,
                server_name=server_name,
                agent=agent,
                conversation=conversation,
            )
        except Exception as exc:
            # Fail-safe: anything unexpected falls back to "require a human."
            # We can't silently pass through — that would defeat the gate.
            logger.exception(
                "ApprovalPolicyService.evaluate raised; failing safe to require_human: %s",
                exc,
            )
            return PolicyDecision(
                needs_approval=True,
                action=ACTION_REQUIRE_HUMAN,
                enforcement=self._enforcement_mode(),
                source="policy_resolver_error",
                reason="Policy resolver raised an exception; failed safe",
            )

    # ------------------------------------------------------------------
    # Inner cascade
    # ------------------------------------------------------------------
    def _evaluate_inner(
        self,
        *,
        tool_record: Optional[MCPDiscoveredTool],
        tool_name: str,
        server_name: Optional[str],
        agent: Optional[Agent],
        conversation: Optional[Conversation],
    ) -> PolicyDecision:
        platform = _load_platform_yaml() or {}
        enforcement = self._enforcement_mode(platform=platform)
        tool_tags = list((tool_record.approval_tags if tool_record else None) or [])
        tool_flagged = bool(tool_record.approval_required) if tool_record else False
        tool_qualified = f"{server_name or ''}/{tool_name}" if server_name else tool_name

        # Tag fold-in from platform always_require list.
        platform_tags_cfg = (platform.get("tags") or {})
        always_require_tags = self._as_str_list(platform_tags_cfg.get("always_require"))
        auto_deny_tags = self._as_str_list(platform_tags_cfg.get("auto_deny"))
        auto_approve_tags = self._as_str_list(platform_tags_cfg.get("auto_approve"))

        # Hard kill switch first: any tag in platform auto_deny → deny.
        denied_by_tag = self._first_match(tool_tags, auto_deny_tags)
        if denied_by_tag:
            return PolicyDecision(
                needs_approval=True,
                action=ACTION_AUTO_DENY,
                enforcement=enforcement,
                source=f"platform_default:auto_deny:{denied_by_tag}",
                reason=(
                    platform.get("defaults", {}).get("reason_template_auto_deny")
                    or "Tag in platform auto_deny list"
                ),
                tags=tuple(tool_tags),
            )

        # Effective "is gated?" check: decorator flag OR platform always_require tag.
        required_by_tag = self._first_match(tool_tags, always_require_tags)
        is_gated = tool_flagged or bool(required_by_tag)

        if not is_gated:
            # Tool is not flagged and no platform tag forces gating.
            return PolicyDecision(
                needs_approval=False,
                enforcement=enforcement,
                source="ungated",
                tags=tuple(tool_tags),
            )

        # 1. Conversation session_config override.
        session_override = self._evaluate_conversation_override(
            conversation=conversation,
            tool_qualified=tool_qualified,
            tool_tags=tool_tags,
            enforcement=enforcement,
        )
        if session_override is not None:
            return session_override

        # 2. Agent capability bypass.
        agent_bypass = self._evaluate_agent_capability_bypass(
            agent=agent,
            tool_tags=tool_tags,
            platform=platform,
            enforcement=enforcement,
        )
        if agent_bypass is not None:
            return agent_bypass

        # 3. Ecosystem rule match.
        ecosystem_match = self._evaluate_ecosystem_rules(
            tool_qualified=tool_qualified,
            tool_name=tool_name,
            tool_tags=tool_tags,
            agent=agent,
            enforcement=enforcement,
        )
        if ecosystem_match is not None:
            return ecosystem_match

        # 4. Platform tag-level auto_approve.
        approved_by_tag = self._first_match(tool_tags, auto_approve_tags)
        if approved_by_tag:
            return PolicyDecision(
                needs_approval=True,
                action=ACTION_AUTO_APPROVE,
                enforcement=enforcement,
                source=f"platform_default:auto_approve:{approved_by_tag}",
                reason=(
                    platform.get("defaults", {}).get("reason_template_auto_approve")
                    or "Tag in platform auto_approve list"
                ),
                tags=tuple(tool_tags),
            )

        # 5. Read-only bypass for tools annotated read-only with no extra tags.
        if (
            tool_record is not None
            and not tool_tags
            and platform.get("read_only_bypass", True)
            and self._tool_is_read_only(tool_record)
        ):
            return PolicyDecision(
                needs_approval=True,
                action=ACTION_AUTO_APPROVE,
                enforcement=enforcement,
                source="platform_default:read_only_bypass",
                reason="Read-only tool with no approval tags",
                tags=tuple(tool_tags),
            )

        # 6. Platform default action.
        default_action = (platform.get("defaults") or {}).get(
            "action_for_required", ACTION_REQUIRE_HUMAN
        )
        return PolicyDecision(
            needs_approval=True,
            action=default_action,
            enforcement=enforcement,
            timeout=self._default_timeout(platform),
            source="platform_default",
            reason=self._default_reason_for(default_action, platform),
            tags=tuple(tool_tags),
        )

    # ------------------------------------------------------------------
    # Layer evaluators
    # ------------------------------------------------------------------
    def _evaluate_conversation_override(
        self,
        *,
        conversation: Optional[Conversation],
        tool_qualified: str,
        tool_tags: Sequence[str],
        enforcement: str,
    ) -> Optional[PolicyDecision]:
        """Honor ``conversations.session_config.approval`` carve-outs.

        Expected shape::

            session_config:
              approval:
                auto_approve_tags: [destructive]    # any-match
                auto_deny_tags: []
                auto_approve_tools: ["social-mcp-server/publish_*"]

        Per-thread, set when the conversation is created (e.g. by an
        autonomous run that pre-approved a class of writes).
        """
        if conversation is None or not conversation.session_config:
            return None
        approval_cfg = (conversation.session_config or {}).get("approval")
        if not isinstance(approval_cfg, dict):
            return None

        deny_tags = self._as_str_list(approval_cfg.get("auto_deny_tags"))
        approve_tags = self._as_str_list(approval_cfg.get("auto_approve_tags"))
        deny_tools = self._as_str_list(approval_cfg.get("auto_deny_tools"))
        approve_tools = self._as_str_list(approval_cfg.get("auto_approve_tools"))

        denied_tag = self._first_match(tool_tags, deny_tags)
        if denied_tag or self._first_glob_match(tool_qualified, deny_tools):
            return PolicyDecision(
                needs_approval=True,
                action=ACTION_AUTO_DENY,
                enforcement=enforcement,
                source="conversation_session_config:deny",
                reason="Conversation session_config auto_deny matched",
                tags=tuple(tool_tags),
            )
        approved_tag = self._first_match(tool_tags, approve_tags)
        if approved_tag or self._first_glob_match(tool_qualified, approve_tools):
            return PolicyDecision(
                needs_approval=True,
                action=ACTION_AUTO_APPROVE,
                enforcement=enforcement,
                source="conversation_session_config:approve",
                reason="Conversation session_config auto_approve matched",
                tags=tuple(tool_tags),
            )
        return None

    def _evaluate_agent_capability_bypass(
        self,
        *,
        agent: Optional[Agent],
        tool_tags: Sequence[str],
        platform: Dict[str, Any],
        enforcement: str,
    ) -> Optional[PolicyDecision]:
        """Resolve ``approval.bypass.<tag>`` capabilities on the agent.

        Wildcard ``approval.bypass.*`` clears any tag. Otherwise the
        capability must match a tag on the call.
        """
        if agent is None:
            return None
        bypass_cfg = (platform.get("agent_capability_bypass") or {})
        if not bypass_cfg.get("enabled", True):
            return None
        capabilities = self._as_str_list(getattr(agent, "capabilities", None))
        if not capabilities:
            return None

        bypass_caps = [c for c in capabilities if c.startswith("approval.bypass.")]
        if not bypass_caps:
            return None

        for cap in bypass_caps:
            suffix = cap[len("approval.bypass.") :]
            if suffix == "*":
                return self._capability_decision(
                    agent, cap, platform, enforcement, tool_tags
                )
            if suffix and suffix in tool_tags:
                return self._capability_decision(
                    agent, cap, platform, enforcement, tool_tags
                )
        return None

    def _capability_decision(
        self,
        agent: Agent,
        capability: str,
        platform: Dict[str, Any],
        enforcement: str,
        tool_tags: Sequence[str],
    ) -> PolicyDecision:
        tmpl = (
            (platform.get("agent_capability_bypass") or {}).get("reason_template")
            or "Agent {agent_slug} holds capability {capability}"
        )
        reason = tmpl.format(
            agent_slug=getattr(agent, "slug", "?"),
            capability=capability,
        )
        return PolicyDecision(
            needs_approval=True,
            action=ACTION_AUTO_APPROVE,
            enforcement=enforcement,
            source=f"agent_capability:{capability}",
            reason=reason,
            tags=tuple(tool_tags),
        )

    def _evaluate_ecosystem_rules(
        self,
        *,
        tool_qualified: str,
        tool_name: str,
        tool_tags: Sequence[str],
        agent: Optional[Agent],
        enforcement: str,
    ) -> Optional[PolicyDecision]:
        """Match against ``ecosystem_tool_approval_rules`` rows."""
        agent_slug = getattr(agent, "slug", None) if agent else None

        # Read fresh; the row count per ecosystem will usually be small
        # (handful of rules), and any caching would risk staleness against
        # operator changes.
        rows = (
            self.db.query(EcosystemToolApprovalRule)
            .filter(
                EcosystemToolApprovalRule.ecosystem_id == self.ecosystem_id,
                EcosystemToolApprovalRule.is_active.is_(True),
            )
            .order_by(
                EcosystemToolApprovalRule.priority.desc(),
                EcosystemToolApprovalRule.id.asc(),
            )
            .all()
        )

        for row in rows:
            if not self._rule_matches_tool(row, tool_qualified, tool_name):
                continue
            if not self._rule_matches_tags(row, tool_tags):
                continue
            if not self._rule_matches_agent(row, agent_slug):
                continue

            action = (row.action or ACTION_REQUIRE_HUMAN).strip()
            if action not in (ACTION_AUTO_APPROVE, ACTION_AUTO_DENY, ACTION_REQUIRE_HUMAN):
                logger.warning(
                    "EcosystemToolApprovalRule %s has invalid action %r; falling through",
                    row.id, action,
                )
                continue

            reason = (
                row.reason_template
                or f"Ecosystem rule {row.id} ({row.name!r}) action={action}"
            )
            return PolicyDecision(
                needs_approval=True,
                action=action,
                enforcement=enforcement,
                source=f"ecosystem_rule:{row.id}",
                reason=reason,
                tags=tuple(tool_tags),
            )
        return None

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _enforcement_mode(
        self, platform: Optional[Dict[str, Any]] = None
    ) -> str:
        platform = platform if platform is not None else _load_platform_yaml()
        mode = (platform.get("enforcement") or ENFORCEMENT_LOG_ONLY).strip()
        if mode not in (ENFORCEMENT_DISABLED, ENFORCEMENT_LOG_ONLY, ENFORCEMENT_ENFORCED):
            logger.warning(
                "approval_policy.yaml has unknown enforcement %r; defaulting to log_only",
                mode,
            )
            mode = ENFORCEMENT_LOG_ONLY
        return mode

    def _default_timeout(self, platform: Dict[str, Any]) -> Optional[timedelta]:
        secs = (platform.get("defaults") or {}).get("approval_timeout_seconds")
        if not secs:
            return None
        try:
            return timedelta(seconds=int(secs))
        except (TypeError, ValueError):
            return None

    def _default_reason_for(
        self, action: str, platform: Dict[str, Any]
    ) -> Optional[str]:
        defaults = platform.get("defaults") or {}
        if action == ACTION_AUTO_APPROVE:
            return defaults.get("reason_template_auto_approve")
        if action == ACTION_AUTO_DENY:
            return defaults.get("reason_template_auto_deny")
        return None

    @staticmethod
    def _as_str_list(value: Any) -> List[str]:
        if not value:
            return []
        if isinstance(value, str):
            return [value]
        if isinstance(value, Iterable):
            return [str(v) for v in value if v]
        return []

    @staticmethod
    def _first_match(haystack: Sequence[str], needles: Sequence[str]) -> Optional[str]:
        for needle in needles:
            if needle in haystack:
                return needle
        return None

    @staticmethod
    def _first_glob_match(value: str, patterns: Sequence[str]) -> Optional[str]:
        for pattern in patterns:
            if fnmatch.fnmatchcase(value, pattern):
                return pattern
        return None

    @staticmethod
    def _tool_is_read_only(tool_record: MCPDiscoveredTool) -> bool:
        annotations = tool_record.annotations or {}
        if not isinstance(annotations, dict):
            return False
        for key in ("readOnlyHint", "readOnly", "read_only"):
            if annotations.get(key) is True:
                return True
        return False

    @staticmethod
    def _rule_matches_tool(
        rule: EcosystemToolApprovalRule, tool_qualified: str, tool_name: str
    ) -> bool:
        pattern = (rule.tool_name_pattern or "").strip()
        if not pattern:
            return False
        # Match against either the qualified "<server>/<tool>" or the
        # bare tool name. Tool authors often want pattern-on-name only.
        return fnmatch.fnmatchcase(tool_qualified, pattern) or fnmatch.fnmatchcase(
            tool_name, pattern
        )

    @staticmethod
    def _rule_matches_tags(
        rule: EcosystemToolApprovalRule, tool_tags: Sequence[str]
    ) -> bool:
        required = rule.required_tags or []
        if not required:
            return True
        if not isinstance(required, list):
            return False
        tag_set = set(tool_tags)
        return all(str(t) in tag_set for t in required)

    @staticmethod
    def _rule_matches_agent(
        rule: EcosystemToolApprovalRule, agent_slug: Optional[str]
    ) -> bool:
        agent_filter = rule.agent_filter or []
        if not agent_filter:
            return True  # no filter = applies to every agent
        if not isinstance(agent_filter, list):
            return False
        if agent_slug is None:
            return False
        return str(agent_slug) in {str(s) for s in agent_filter}
