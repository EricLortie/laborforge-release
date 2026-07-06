from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from modules.cascading_config import CascadingConfigManager
from modules.conversations.conversation_context import build_context_for_prompt
from modules.conversations.graph_factory import GraphFactory, prepare_tools_for_provider, TODO_TOOLS
from modules.conversations.modality_prompts import ModalityPromptAugmentor, ModalityType
from modules.conversations.prompt_budget import PromptBudgetManager
from modules.conversations.prompt_templates import get_tool_categories_from_tool_list
from modules.conversations.unified_prompt_builder import UnifiedPromptBuilder
from modules.models import Agent, Conversation, Ecosystem, Message, ProviderModel

logger = logging.getLogger(__name__)


def _serialize_tool(tool: Any) -> Dict[str, Any]:
    """
    Best-effort serialization of a LangChain tool (including MCP tools).
    Keep this robust: tools vary across providers and wrappers.
    """
    name = getattr(tool, "name", None) or ""
    base_name = getattr(tool, "tool_name", None)  # MCPToolWrapper uses tool_name for the base name
    description = getattr(tool, "description", None) or ""

    schema: Optional[Dict[str, Any]] = None
    args_schema = getattr(tool, "args_schema", None)
    if args_schema:
        try:
            # Pydantic v2
            schema = args_schema.model_json_schema()  # type: ignore[attr-defined]
        except Exception:
            try:
                # Pydantic v1
                schema = args_schema.schema()  # type: ignore[attr-defined]
            except Exception:
                schema = None

    return {
        "name": name,
        "base_name": base_name,
        "description": description,
        "args_schema": schema,
    }


def _serialize_message(m: Message) -> Dict[str, Any]:
    return {
        "id": m.id,
        "role": m.role,
        "sender": m.sender,
        "content": m.content,
        "content_type": m.content_type,
        "created_at": m.message_metadata.get("created_at") if isinstance(m.message_metadata, dict) else None,
    }


def _resolve_provider_model(db: Session, agent: Agent) -> Tuple[str, str]:
    """
    Match the runtime behavior: if agent.provider/model are missing, resolve via UnifiedModelResolver.
    """
    resolved_provider = agent.provider or ""
    resolved_model = agent.model or ""

    if not resolved_provider or not resolved_model:
        try:
            from modules.providers.unified_model_resolver import get_unified_resolver

            resolver = get_unified_resolver()
            if not resolved_provider:
                resolved_provider = resolver.get_provider_for_capability(
                    ecosystem_id=agent.ecosystem_id,
                    agent_id=agent.id,
                    capability="text_generation",
                )
            if not resolved_model:
                resolved_model = resolver.get_model_for_capability(
                    ecosystem_id=agent.ecosystem_id,
                    agent_id=agent.id,
                    capability="text_generation",
                )
        except Exception as e:
            logger.warning("Prompt debugger: failed to resolve provider/model dynamically: %s", e)

    return resolved_provider, resolved_model


def _estimate_prompt_input_cost_usd(
    *,
    db: Session,
    provider: str,
    model_name: str,
    prompt_tokens: int,
) -> Dict[str, Any]:
    """
    Estimate *prompt input* cost using ProviderModel pricing when available.

    Safety rules:
    - If pricing is missing, return status='unknown' and cost_usd=None.
    - Do NOT hardcode pricing.
    """
    if not provider or not model_name or prompt_tokens <= 0:
        return {
            "status": "unknown",
            "cost_usd": None,
            "prompt_tokens": int(prompt_tokens or 0),
            "input_price_per_1m_tokens": None,
            "currency": None,
            "pricing_source": None,
            "reason": "missing_provider_model_or_tokens",
        }

    from modules.providers.model_naming import provider_model_match
    catalog = (
        db.query(ProviderModel)
        .filter(ProviderModel.provider == provider)
        .filter(provider_model_match(model_name))
        .filter(ProviderModel.is_available == True)  # noqa: E712
        .first()
    )
    if not catalog:
        return {
            "status": "unknown",
            "cost_usd": None,
            "prompt_tokens": int(prompt_tokens),
            "input_price_per_1m_tokens": None,
            "currency": None,
            "pricing_source": None,
            "reason": "no_catalog_entry",
        }

    if catalog.input_price_per_1m_tokens is None:
        return {
            "status": "unknown",
            "cost_usd": None,
            "prompt_tokens": int(prompt_tokens),
            "input_price_per_1m_tokens": None,
            "currency": getattr(catalog, "currency", None),
            "pricing_source": getattr(catalog, "data_source", None),
            "reason": "missing_input_pricing",
        }

    input_price = float(catalog.input_price_per_1m_tokens)
    cost_usd = (float(prompt_tokens) / 1_000_000.0) * input_price

    return {
        "status": "known",
        "cost_usd": float(cost_usd),
        "prompt_tokens": int(prompt_tokens),
        "input_price_per_1m_tokens": float(input_price),
        "currency": getattr(catalog, "currency", None),
        "pricing_source": getattr(catalog, "data_source", None),
        "reason": None,
    }


def _get_action_point_estimates(
    *,
    ecosystem_id: int,
    selected_tool_names: List[str],
) -> Dict[str, Any]:
    """
    Return action-point costs using ActionCostService (cascading config).
    """
    try:
        from modules.resource_management.action_costs import get_action_cost_service

        svc = get_action_cost_service()
        msg_cost = svc.get_action_cost(ecosystem_id, "message")

        # Tool cost: if a tool is selected, treat it as an MCP call (best match for MCPToolWrapper).
        tool_cost = None
        tool_name = None
        if selected_tool_names:
            tool_name = selected_tool_names[0]
            tool_cost = svc.get_action_cost(ecosystem_id, "mcp_call", tool_name=tool_name)

        return {
            "message": {
                "cost": int(msg_cost.cost),
                "source": msg_cost.source,
                "exempt": bool(msg_cost.exempt),
                "exempt_reason": msg_cost.exempt_reason,
            },
            "mcp_call": (
                {
                    "tool_name": tool_name,
                    "cost": int(tool_cost.cost),
                    "source": tool_cost.source,
                    "exempt": bool(tool_cost.exempt),
                    "exempt_reason": tool_cost.exempt_reason,
                    "is_override": bool(tool_cost.is_override),
                }
                if tool_cost
                else None
            ),
        }
    except Exception as e:
        logger.debug("Prompt debugger: failed to compute action point costs: %s", e)
        return {
            "message": None,
            "mcp_call": None,
            "error": str(e),
        }


def _build_tool_policy_explanation(
    *,
    db: Session,
    agent: Agent,
    conversation: Optional[Conversation],
) -> Dict[str, Any]:
    """
    Tool policy trace for debugging/visualization only (no execution).
    The shared effective policy is reported explicitly so diagnostics do not
    depend on a stale hand-rolled runtime copy.
    """
    effective_ecosystem_id = int(conversation.ecosystem_id) if conversation and conversation.ecosystem_id else int(agent.ecosystem_id)
    user_id = conversation.created_by_user_id if conversation else None
    conversation_id = conversation.id if conversation else None

    eco_defaults: List[str] = []
    eco_system_agent_defaults: List[str] = []
    ecosystem_dynamic: Dict[str, Any] = {}

    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == effective_ecosystem_id).first()
    if ecosystem:
        eco_defaults = list(ecosystem.default_tools or [])
        eco_system_agent_defaults = list(ecosystem.system_agent_default_tools or [])
        if isinstance(ecosystem.settings, dict):
            ecosystem_dynamic = ecosystem.settings.get("dynamic_tools", {}) or {}

    agent_explicit_tools = list(agent.tools or [])
    agent_settings_excluded: List[str] = []
    try:
        if agent.settings and isinstance(agent.settings, dict):
            prefs = agent.settings.get("tool_preferences", {}) or {}
            exc = prefs.get("excluded", []) or []
            if isinstance(exc, list):
                agent_settings_excluded = [t for t in exc if isinstance(t, str)]
    except Exception:
        agent_settings_excluded = []

    shared_policy_tools: List[str] = []
    shared_policy_fallback_to_all: Optional[bool] = None
    shared_policy_error: Optional[str] = None
    try:
        from modules.tools.effective_tool_policy import compute_effective_tool_policy

        shared_policy_tools, shared_policy_fallback_to_all = compute_effective_tool_policy(
            db,
            agent=agent,
            conversation=conversation,
        )
        shared_policy_tools = list(shared_policy_tools or [])
    except Exception as e:
        shared_policy_error = str(e)
        logger.warning("Prompt debugger: failed to evaluate shared tool policy: %s", e)

    # Base tool policy list (low -> high)
    tool_list: List[str] = []
    tool_list.extend(eco_defaults)
    if agent.is_platform_agent:
        tool_list.extend(eco_system_agent_defaults)
    tool_list.extend(agent_explicit_tools)

    always_include = ecosystem_dynamic.get("always_include") or []
    always_exclude = ecosystem_dynamic.get("always_exclude") or []
    if isinstance(always_include, list):
        tool_list.extend([t for t in always_include if isinstance(t, str)])

    # Job stack policy expansion (mirrors runtime)
    job_always_include: List[str] = []
    job_always_exclude: List[str] = []
    job_max_tools_candidates: List[int] = []
    job_fallback_to_all_overrides: List[bool] = []
    mcp_requirements_missing: List[Dict[str, Any]] = []

    try:
        from modules.models import (
            AgentJobAssignment,
            JobInstall,
            JobRelease,
            MCPServerInstance,
            MCPServerDefinition,
        )

        assignments = (
            db.query(AgentJobAssignment)
            .filter(AgentJobAssignment.agent_id == agent.id)
            .order_by(AgentJobAssignment.stack_order.asc(), AgentJobAssignment.id.asc())
            .all()
        )

        for assignment in assignments:
            install = db.query(JobInstall).filter_by(id=assignment.job_install_id).first()
            if not install:
                continue
            release = db.query(JobRelease).filter_by(id=install.release_id).first()
            if not release:
                continue

            manifest = release.manifest_json or {}
            job_tool_policy = (manifest.get("tool_policy") or {}) if isinstance(manifest, dict) else {}
            job_mcp_requirements = (manifest.get("mcp_requirements") or {}) if isinstance(manifest, dict) else {}

            install_overrides = install.install_config_overrides or {}
            assignment_overrides = assignment.assignment_overrides or {}

            if isinstance(install_overrides, dict):
                if isinstance(install_overrides.get("tool_policy"), dict):
                    job_tool_policy = {**job_tool_policy, **(install_overrides.get("tool_policy") or {})}
                if isinstance(install_overrides.get("mcp_requirements"), dict):
                    job_mcp_requirements = {**job_mcp_requirements, **(install_overrides.get("mcp_requirements") or {})}
            if isinstance(assignment_overrides, dict):
                if isinstance(assignment_overrides.get("tool_policy"), dict):
                    job_tool_policy = {**job_tool_policy, **(assignment_overrides.get("tool_policy") or {})}
                if isinstance(assignment_overrides.get("mcp_requirements"), dict):
                    job_mcp_requirements = {**job_mcp_requirements, **(assignment_overrides.get("mcp_requirements") or {})}

            if isinstance(job_tool_policy, dict):
                inc = job_tool_policy.get("always_include") or []
                exc = job_tool_policy.get("always_exclude") or []
                if isinstance(inc, list):
                    job_always_include.extend([t for t in inc if isinstance(t, str)])
                if isinstance(exc, list):
                    job_always_exclude.extend([t for t in exc if isinstance(t, str)])

                if "fallback_to_all" in job_tool_policy:
                    job_fallback_to_all_overrides.append(bool(job_tool_policy.get("fallback_to_all")))
                if job_tool_policy.get("max_tools_per_agent") is not None:
                    try:
                        v = int(job_tool_policy.get("max_tools_per_agent"))
                        if v > 0:
                            job_max_tools_candidates.append(v)
                    except Exception:
                        pass

            if isinstance(job_mcp_requirements, dict):
                reqs = job_mcp_requirements.get("requirements") or []
                if isinstance(reqs, list):
                    for req in reqs:
                        if not isinstance(req, dict):
                            continue
                        allowed_tools = req.get("allowedTools") or []
                        denied_tools = req.get("deniedTools") or []
                        if isinstance(allowed_tools, list):
                            job_always_include.extend([t for t in allowed_tools if isinstance(t, str)])
                        if isinstance(denied_tools, list):
                            job_always_exclude.extend([t for t in denied_tools if isinstance(t, str)])

                        if bool(req.get("required")):
                            selector_type = (req.get("selectorType") or "").strip()
                            definition_name = (req.get("definitionName") or "").strip()
                            scope = (req.get("scope") or "").strip()
                            if selector_type == "mcp_definition" and definition_name:
                                definition = (
                                    db.query(MCPServerDefinition)
                                    .filter(MCPServerDefinition.name == definition_name)
                                    .first()
                                )
                                q = db.query(MCPServerInstance).join(
                                    MCPServerDefinition,
                                    MCPServerInstance.definition_id == MCPServerDefinition.id,
                                ).filter(
                                    MCPServerInstance.enabled == True,
                                    MCPServerDefinition.name == definition_name,
                                )
                                definition_metadata = (
                                    definition.capability_metadata
                                    if definition is not None and isinstance(definition.capability_metadata, dict)
                                    else {}
                                )
                                definition_tenancy = (
                                    definition_metadata.get("tenancy")
                                    if isinstance(definition_metadata.get("tenancy"), dict)
                                    else {}
                                )
                                if bool(definition_tenancy.get("shared_runtime")):
                                    q = q.filter(MCPServerInstance.ecosystem_id.is_(None))
                                elif scope == "platform":
                                    q = q.filter(MCPServerInstance.ecosystem_id.is_(None))
                                elif scope == "ecosystem":
                                    q = q.filter(MCPServerInstance.ecosystem_id == agent.ecosystem_id)
                                elif scope == "any":
                                    q = q.filter(
                                        (MCPServerInstance.ecosystem_id == agent.ecosystem_id)
                                        | (MCPServerInstance.ecosystem_id.is_(None))
                                    )
                                exists = q.first()
                                if not exists:
                                    mcp_requirements_missing.append(
                                        {
                                            "selector_type": "mcp_definition",
                                            "definition_name": definition_name,
                                            "scope": scope or "ecosystem",
                                        }
                                    )
    except Exception as e:
        logger.warning("Prompt debugger: failed to evaluate job tool policy: %s", e)

    job_always_include = [t.strip() for t in job_always_include if isinstance(t, str) and t.strip()]
    job_always_exclude = [t.strip() for t in job_always_exclude if isinstance(t, str) and t.strip()]

    if job_always_include:
        tool_list.extend(job_always_include)
    if job_always_exclude:
        always_exclude = list(always_exclude) + list(job_always_exclude)

    # Normalize + dedupe, preserve order
    tool_list = [t.strip() for t in tool_list if isinstance(t, str) and t.strip()]
    tool_list = list(dict.fromkeys(tool_list))

    tool_list_before_excludes = list(tool_list)

    # A2A tools injected by runtime
    ECOSYSTEM_A2A_TOOLS = [
        "discover_agents_by_capability",
        "discover_agents_by_role",
        "list_ecosystem_agents",
        "get_agent_details",
    ]
    # `search_agents` is the historical name and was never actually registered
    # as an MCP tool. Use `search_remote_agents` (federation-aware cross-peer
    # search) for system agents that need platform-wide visibility.
    PLATFORM_A2A_TOOLS = ["search_remote_agents"]

    if agent.is_platform_agent:
        for a2a_tool in ECOSYSTEM_A2A_TOOLS + PLATFORM_A2A_TOOLS:
            if a2a_tool not in tool_list and "*" not in tool_list:
                tool_list.append(a2a_tool)
    else:
        for a2a_tool in ECOSYSTEM_A2A_TOOLS:
            if a2a_tool not in tool_list and "*" not in tool_list:
                tool_list.append(a2a_tool)

    # Apply excludes (ecosystem + jobs)
    excluded_set = set()
    if isinstance(always_exclude, list) and always_exclude:
        excluded_set.update([t.strip() for t in always_exclude if isinstance(t, str) and t.strip()])

    if excluded_set:
        tool_list = [t for t in tool_list if t not in excluded_set]

    # Agent settings excludes
    if agent_settings_excluded:
        tool_list = [t for t in tool_list if t not in set(agent_settings_excluded)]

    tool_list_after_excludes = list(tool_list)

    # Max tools per agent (ecosystem + job restrictions)
    max_tools_int = 0
    try:
        raw_max = ecosystem_dynamic.get("max_tools_per_agent")
        max_tools_int = int(raw_max) if raw_max is not None else 0
    except Exception:
        max_tools_int = 0
    if job_max_tools_candidates:
        job_max = min(job_max_tools_candidates)
        if max_tools_int and max_tools_int > 0:
            max_tools_int = min(max_tools_int, job_max)
        else:
            max_tools_int = job_max

    if max_tools_int and max_tools_int > 0 and len(tool_list) > max_tools_int and "*" not in tool_list:
        tool_list = tool_list[:max_tools_int]

    tool_list_after_max_tools = list(tool_list)

    # MCP tool discovery and matching diagnostics
    total_accessible_mcp = 0
    matched_by_namespaced = 0
    matched_by_base = 0
    missing_requested: List[str] = []
    fallback_to_all_used = False

    fallback_to_all = bool(ecosystem_dynamic.get("fallback_to_all", False))
    if shared_policy_fallback_to_all is not None:
        fallback_to_all = bool(shared_policy_fallback_to_all)
    elif job_fallback_to_all_overrides and (True in job_fallback_to_all_overrides):
        fallback_to_all = True

    try:
        from modules.mcp.tool_execution import get_mcp_tool_factory

        mcp_factory = get_mcp_tool_factory()
        all_mcp_tools = mcp_factory.create_tools_for_agent(
            agent_id=agent.id,
            ecosystem_id=(conversation.ecosystem_id if conversation else agent.ecosystem_id),
            user_id=user_id,
            conversation_id=conversation_id,
        )
        total_accessible_mcp = len(all_mcp_tools)

        if tool_list:
            tool_map_by_name = {tool.name: tool for tool in all_mcp_tools}
            tool_map_by_base: Dict[str, List[Any]] = {}
            for tool in all_mcp_tools:
                base = getattr(tool, "tool_name", None)
                if base:
                    tool_map_by_base.setdefault(base, []).append(tool)

            filtered_tools: List[Any] = []
            for requested in tool_list:
                if requested in tool_map_by_name:
                    filtered_tools.append(tool_map_by_name[requested])
                    matched_by_namespaced += 1
                    continue
                candidates = tool_map_by_base.get(requested) or []
                if candidates:
                    filtered_tools.extend(candidates)
                    matched_by_base += 1

            for requested in tool_list:
                if requested in tool_map_by_name:
                    continue
                if requested in tool_map_by_base:
                    continue
                missing_requested.append(requested)

            # If nothing matched and fallback is enabled, runtime uses all_mcp_tools
            if not filtered_tools and fallback_to_all:
                fallback_to_all_used = True
        else:
            # No allowlist: runtime uses all accessible tools if fallback enabled
            fallback_to_all_used = bool(fallback_to_all)
    except Exception as e:
        logger.warning("Prompt debugger: failed to evaluate MCP tool discovery: %s", e)

    # Native TODO tools injected after MCP tools
    native_tool_names = [getattr(t, "name", "") for t in list(TODO_TOOLS)]
    excluded_native = set()
    excluded_native.update(excluded_set)
    excluded_native.update(set(agent_settings_excluded))
    native_tools_included = [n for n in native_tool_names if n and n not in excluded_native]

    return {
        "effective_ecosystem_id": effective_ecosystem_id,
        "agent": {
            "id": agent.id,
            "name": agent.name,
            "is_platform_agent": bool(agent.is_platform_agent),
            "explicit_tools": agent_explicit_tools,
            "settings_excluded": agent_settings_excluded,
        },
        "ecosystem": {
            "id": ecosystem.id if ecosystem else None,
            "name": ecosystem.name if ecosystem else None,
            "default_tools": eco_defaults,
            "system_agent_default_tools": eco_system_agent_defaults,
            "dynamic_tools": ecosystem_dynamic,
        },
        "job_policy": {
            "always_include": job_always_include,
            "always_exclude": job_always_exclude,
            "max_tools_candidates": job_max_tools_candidates,
            "fallback_to_all_overrides": job_fallback_to_all_overrides,
            "mcp_requirements_missing": mcp_requirements_missing,
        },
        "policy_result": {
            "always_include": always_include if isinstance(always_include, list) else [],
            "always_exclude": always_exclude if isinstance(always_exclude, list) else [],
            "shared_policy_tools": shared_policy_tools,
            "shared_policy_tool_count": len(shared_policy_tools),
            "shared_policy_fallback_to_all": shared_policy_fallback_to_all,
            "shared_policy_error": shared_policy_error,
            "tool_list_before_excludes": tool_list_before_excludes,
            "tool_list_after_excludes": tool_list_after_excludes,
            "tool_list_after_max_tools": tool_list_after_max_tools,
            "max_tools_per_agent_effective": max_tools_int if max_tools_int else None,
            "fallback_to_all_effective": bool(fallback_to_all),
        },
        "mcp_discovery": {
            "total_accessible_mcp_tools": total_accessible_mcp,
            "matched_by_namespaced": matched_by_namespaced,
            "matched_by_base_name": matched_by_base,
            "missing_requested": missing_requested,
            "fallback_to_all_used": fallback_to_all_used,
        },
        "native_tools": {
            "native_tool_names": native_tool_names,
            "excluded_native_names": sorted([t for t in excluded_native if isinstance(t, str)]),
            "native_tools_included": native_tools_included,
        },
    }


def compile_prompt_for_debug(
    *,
    db: Session,
    ecosystem_id: int,
    agent_id: int,
    conversation_id: Optional[int] = None,
    modality: Optional[str] = None,
    user_message: Optional[str] = None,
    selected_tool_names: Optional[List[str]] = None,
    include_memory: bool = False,
) -> Dict[str, Any]:
    """
    Compile the prompt/messages payload in the same shape/order used by the runtime prompt function,
    but without executing the graph or calling any LLM.
    """
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise ValueError("Agent not found")

    conversation: Optional[Conversation] = None
    if conversation_id is not None:
        conversation = db.query(Conversation).filter(Conversation.id == conversation_id).first()
        if not conversation:
            raise ValueError("Conversation not found")
        if conversation.ecosystem_id and int(conversation.ecosystem_id) != int(ecosystem_id):
            raise ValueError("Conversation ecosystem mismatch")

    # Effective ecosystem context for prompt/tool loading (matches tool policy semantics).
    effective_ecosystem_id = int(conversation.ecosystem_id) if conversation and conversation.ecosystem_id else int(ecosystem_id)

    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == effective_ecosystem_id).first()
    if not ecosystem:
        raise ValueError("Ecosystem not found")

    resolved_provider, resolved_model = _resolve_provider_model(db, agent)

    # Structured output mode matches runtime decision logic
    gf = GraphFactory(db, require_checkpointer=False)
    use_structured_output = gf._should_use_structured_output(agent)

    # Load MCP tool surface using the same effective policy logic
    raw_tools = gf._get_agent_tools(agent, conversation)
    tool_policy_explanation = _build_tool_policy_explanation(db=db, agent=agent, conversation=conversation)

    # Optional filtering by tool selection (match on namespaced tool name OR base tool name)
    tools_filtered = raw_tools
    selected_tool_names_norm = [t.strip() for t in (selected_tool_names or []) if isinstance(t, str) and t.strip()]
    if selected_tool_names_norm:
        selected_set = set(selected_tool_names_norm)
        tools_filtered = []
        for t in raw_tools:
            n = getattr(t, "name", None)
            base = getattr(t, "tool_name", None)
            if (n and n in selected_set) or (base and base in selected_set):
                tools_filtered.append(t)

    # Prepare tools for provider-specific schema requirements (e.g., Gemini)
    prepared_tools = prepare_tools_for_provider(tools_filtered, resolved_provider, resolved_model)

    # Prompt budgeting (uses dynamic context window detection)
    budget_manager = PromptBudgetManager(
        provider=resolved_provider,
        model=resolved_model,
        ecosystem_id=agent.ecosystem_id,
    )

    # Determine memory window for history trimming (count-based)
    resolved_memory_window = 20
    try:
        cfg = CascadingConfigManager(db).get_all_settings_for_ecosystem(agent.ecosystem_id) or {}
        raw = cfg.get("agents", {}).get("memory_window", 20)
        resolved_memory_window = int(raw) if raw is not None else 20
        if resolved_memory_window <= 0:
            resolved_memory_window = 20
    except Exception as e:
        logger.debug("Prompt debugger: failed to resolve agents.memory_window: %s", e)
        resolved_memory_window = 20

    # Build history messages (if we have a conversation)
    history_messages: List[Dict[str, Any]] = []
    if conversation:
        msgs = (
            db.query(Message)
            .filter(Message.conversation_id == conversation.id)
            .order_by(Message.id.asc())
            .all()
        )
        history_messages = [{"role": m.role, "content": m.content, "content_type": m.content_type} for m in msgs]

    # Determine modality
    modality_type: Optional[ModalityType] = None
    if isinstance(modality, str) and modality.strip():
        try:
            modality_type = ModalityType(modality.strip())
        except Exception:
            modality_type = None

    # Agent-level instructions base
    agent_instructions = agent.instructions or agent.persona or "You are a helpful AI assistant."
    try:
        focus_status_text = agent.focus_status
        if focus_status_text:
            agent_instructions += f"\n\n## Your Current Focus\n{focus_status_text}"
    except Exception:
        pass

    # Apply modality augmentation the same way the runtime does (prepends + later extracts top section)
    base_prompt_augmented = agent_instructions
    if modality_type and modality_type != ModalityType.TEXT:
        try:
            base_prompt_augmented = ModalityPromptAugmentor.augment_system_prompt(
                base_prompt=agent_instructions,
                modality=modality_type,
                include_output_guidance=True,
            )
        except Exception as e:
            logger.warning("Prompt debugger: could not augment prompt with modality context: %s", e)

    # Extract modality context top block (mirrors runtime split on separator)
    modality_context_top = ""
    agent_instructions_base = base_prompt_augmented
    if modality_type and modality_type != ModalityType.TEXT:
        parts = base_prompt_augmented.split("\n---\n")
        if len(parts) > 1:
            modality_context_top = parts[0].strip()
            agent_instructions_base = "\n---\n".join(parts[1:]).strip()

    # Agent lexical voice contract (separate from modality/TTS settings)
    agent_voice_contract = ""
    try:
        from modules.agents.voice_profile import format_voice_profile_for_prompt
        agent_voice_contract = format_voice_profile_for_prompt(
            getattr(agent, "settings", None),
            modality=(modality_type.value if modality_type else None),
        )
    except Exception as e:
        logger.debug(f"Failed to build agent voice contract: {e}")

    # Conversation context from metadata
    conversation_context = ""
    if conversation and conversation.conversation_metadata:
        try:
            conversation_context = build_context_for_prompt(conversation.conversation_metadata, max_length=400) or ""
        except Exception as e:
            logger.warning("Prompt debugger: error building conversation context: %s", e)

    # Tool descriptions (budget manager will truncate/summarize)
    # Note: runtime uses last user message for relevance; we allow explicit user_message override.
    last_user_message = ""
    if isinstance(user_message, str) and user_message.strip():
        last_user_message = user_message.strip()
    else:
        # Best-effort: take last user-role message in history
        for hm in reversed(history_messages):
            if hm.get("role") == "user":
                last_user_message = (hm.get("content") or "").strip()
                break

    tool_descriptions = budget_manager.summarize_tools(
        prepared_tools,
        max_tokens=budget_manager.config.tool_descriptions,
        conversation_context=last_user_message,
    )

    # Get tool relevance rankings for analytics
    tool_relevance_rankings = []
    if prepared_tools and last_user_message:
        try:
            ranked = budget_manager._rank_tool_relevance(prepared_tools, last_user_message)
            # Sort by score descending
            ranked_sorted = sorted(ranked, key=lambda x: x[1], reverse=True)
            for idx, score in ranked_sorted:
                if idx < len(prepared_tools):
                    tool = prepared_tools[idx]
                    tool_name = getattr(tool, "name", str(tool))
                    tool_desc = getattr(tool, "description", "")[:100]
                    tool_relevance_rankings.append({
                        "tool_name": tool_name,
                        "relevance_score": round(score, 3),
                        "description_preview": tool_desc + ("..." if len(getattr(tool, "description", "")) > 100 else ""),
                        "position": "primacy" if score > 0.6 else ("recency" if score > 0.4 else "middle"),
                    })
        except Exception as e:
            logger.debug(f"Could not compute tool relevance rankings: {e}")

    # Mirror runtime: inject primary vector collection context when vector tools are present.
    try:
        tool_names_for_check = [getattr(tool, "name", "") for tool in (prepared_tools or [])]
        has_vector_tools = any(isinstance(n, str) and n.startswith("mcp__vector__") for n in tool_names_for_check)
        if has_vector_tools and conversation:
            from modules.models import EcosystemVectorCollection

            ecosystem_id_for_vectors = int(getattr(conversation, "ecosystem_id", None) or agent.ecosystem_id)
            conversation_id_for_vectors = int(getattr(conversation, "id", 0) or 0) or None
            agent_id_for_vectors = int(getattr(agent, "id", 0) or 0) or None

            embedding_model = None
            try:
                cfg = CascadingConfigManager()
                embedding_model = cfg.get_vector_setting(
                    ecosystem_id_for_vectors,
                    "default_embedding_model",
                    None,
                )
            except Exception:
                embedding_model = None

            def _pick(q):
                if embedding_model:
                    preferred = (
                        q.filter(EcosystemVectorCollection.created_for_model == embedding_model)
                        .order_by(EcosystemVectorCollection.updated_at.desc())
                        .first()
                    )
                    if preferred:
                        return preferred
                return q.order_by(EcosystemVectorCollection.updated_at.desc()).first()

            base_q = db.query(EcosystemVectorCollection).filter(EcosystemVectorCollection.ecosystem_id == ecosystem_id_for_vectors)

            conv_col = _pick(base_q.filter(EcosystemVectorCollection.conversation_id == conversation_id_for_vectors)) if conversation_id_for_vectors else None
            agent_col = (
                _pick(
                    base_q.filter(
                        EcosystemVectorCollection.agent_id == agent_id_for_vectors,
                        EcosystemVectorCollection.conversation_id.is_(None),
                    )
                )
                if agent_id_for_vectors
                else None
            )
            eco_col = _pick(
                base_q.filter(
                    EcosystemVectorCollection.agent_id.is_(None),
                    EcosystemVectorCollection.conversation_id.is_(None),
                )
            )

            def _fmt(label: str, col, purpose: str) -> str:
                if not col:
                    return f"- {label}: (not created yet) — {purpose}"
                desc = (col.description or "").strip() or purpose
                meta_bits = []
                if isinstance(getattr(col, "document_count", None), int):
                    meta_bits.append(f"docs={col.document_count}")
                if isinstance(getattr(col, "total_tokens", None), int):
                    meta_bits.append(f"tokens={col.total_tokens}")
                if isinstance(getattr(col, "embedding_dimension", None), int):
                    meta_bits.append(f"dim={col.embedding_dimension}")
                meta = f" ({', '.join(meta_bits)})" if meta_bits else ""
                return f"- {label}: `{col.collection_name}`{meta} — {desc}"

            vector_context = "\n".join(
                [
                    "## Available Vector Collections (primary)",
                    "Default scope preference: conversation → agent → ecosystem.",
                    _fmt("Conversation", conv_col, "Short-lived, scoped to this conversation/thread."),
                    _fmt("Agent", agent_col, "Persistent, scoped to this agent across conversations."),
                    _fmt("Ecosystem", eco_col, "Shared knowledge for this ecosystem."),
                    "If you need the full list, use the vector collection listing tool (if available).",
                ]
            )
            tool_descriptions = f"{vector_context}\n\n{tool_descriptions}" if tool_descriptions else vector_context
    except Exception as e:
        logger.debug("Prompt debugger: failed to inject vector collection context: %s", e)

    # Structured output instructions (budgeted later)
    structured_output_instructions = ""
    if use_structured_output:
        from modules.conversations.prompt_templates import CONCISE_STRUCTURED_OUTPUT_INSTRUCTIONS

        structured_output_instructions = CONCISE_STRUCTURED_OUTPUT_INSTRUCTIONS

    # Memory context (optional; off by default)
    memory_context = ""
    if include_memory and conversation and conversation.created_by_user_id:
        try:
            from modules.conversations.memory_store import get_memory_store

            store = get_memory_store(db, ecosystem_id=agent.ecosystem_id)
            namespace = (agent.ecosystem_id, "user", conversation.created_by_user_id, "general")
            query_text = last_user_message or ""
            memories = store.search(namespace, query=query_text, limit=5, cross_category=True) if query_text else []
            if memories:
                memory_context = "\n\n## What I Remember About You\n"
                for mem in memories:
                    category = mem.get("category", "general")
                    memory_context += f"- [{category}] {mem['text']}\n"
                from modules.conversations.graph_factory import get_memory_aware_prompt_instructions

                memory_context += get_memory_aware_prompt_instructions(
                    agent.name, concise=True, ecosystem_id=agent.ecosystem_id
                )
        except Exception as e:
            logger.warning("Prompt debugger: failed to load memories: %s", e)

    # Memory stable (Phase 3 memory launch — cache-eligible slice).
    # Query-independent: institutional memories + stable about-user / about-agent
    # facts (importance >= 0.6, valid_to IS NULL). Mirrors the runtime computation
    # in unified_prompt_builder._build_memory_stable so the debugger view
    # matches what the LangGraph executor actually injects.
    memory_stable = ""
    if include_memory:
        try:
            from sqlalchemy import text as _sql_text

            ecosystem_id_for_memory = agent.ecosystem_id
            user_id_for_memory = (
                conversation.created_by_user_id if conversation else None
            )
            agent_id_for_memory = agent.id
            top_n_institutional = 10
            top_n_about_entity = 5

            stable_sections = []

            inst_rows = db.execute(
                _sql_text(
                    """
                    SELECT memory_id, content, importance_score, memory_category
                    FROM agent_memories
                    WHERE ecosystem_id = :eco
                        AND is_institutional = TRUE
                        AND (valid_to IS NULL OR valid_to > NOW())
                    ORDER BY importance_score DESC, created_at DESC
                    LIMIT :n
                    """
                ),
                {"eco": ecosystem_id_for_memory, "n": top_n_institutional},
            ).fetchall()
            if inst_rows:
                lines = ["**Institutional knowledge (shared across this ecosystem):**"]
                for r in inst_rows:
                    lines.append(f"- {r.content}")
                stable_sections.append("\n".join(lines))

            if isinstance(user_id_for_memory, int) and user_id_for_memory > 0:
                u_rows = db.execute(
                    _sql_text(
                        """
                        SELECT memory_id, content, importance_score
                        FROM agent_memories
                        WHERE ecosystem_id = :eco
                            AND about_entity_type = 'user'
                            AND about_entity_id = :uid
                            AND (valid_to IS NULL OR valid_to > NOW())
                            AND importance_score >= 0.6
                        ORDER BY importance_score DESC, created_at DESC
                        LIMIT :n
                        """
                    ),
                    {
                        "eco": ecosystem_id_for_memory,
                        "uid": user_id_for_memory,
                        "n": top_n_about_entity,
                    },
                ).fetchall()
                if u_rows:
                    lines = ["**About this user (stable):**"]
                    for r in u_rows:
                        lines.append(f"- {r.content}")
                    stable_sections.append("\n".join(lines))

            if agent_id_for_memory:
                a_rows = db.execute(
                    _sql_text(
                        """
                        SELECT memory_id, content, importance_score
                        FROM agent_memories
                        WHERE ecosystem_id = :eco
                            AND about_entity_type = 'agent'
                            AND about_entity_id = :aid
                            AND (valid_to IS NULL OR valid_to > NOW())
                            AND importance_score >= 0.6
                        ORDER BY importance_score DESC, created_at DESC
                        LIMIT :n
                        """
                    ),
                    {
                        "eco": ecosystem_id_for_memory,
                        "aid": agent_id_for_memory,
                        "n": top_n_about_entity,
                    },
                ).fetchall()
                if a_rows:
                    lines = ["**About this agent (stable):**"]
                    for r in a_rows:
                        lines.append(f"- {r.content}")
                    stable_sections.append("\n".join(lines))

            if stable_sections:
                memory_stable = "## Stable Memory\n\n" + "\n\n".join(stable_sections)
        except Exception as e:
            logger.warning("Prompt debugger: failed to load stable memories: %s", e)

    # Option A sourcing: platform_prompt always from admin ecosystem;
    # ecosystem_system_delta is the current ecosystem's system_prompt (empty for admin).
    platform_prompt = ""
    try:
        # Ecosystem is already imported at module scope; a local re-import here
        # would shadow it and cause UnboundLocalError at earlier references.
        admin_eco = db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
        if admin_eco and admin_eco.system_prompt:
            platform_prompt = admin_eco.system_prompt.strip()
    except Exception as e:
        logger.debug("Prompt debugger: failed to load platform prompt: %s", e)

    # Non-admin ecosystems may have an additive delta; admin emits empty here.
    if getattr(ecosystem, "slug", None) == "admin":
        ecosystem_system_delta = ""
    else:
        ecosystem_system_delta = (ecosystem.system_prompt or "").strip()

    ecosystem_prompt = ecosystem.ecosystem_prompt or ""
    # Keep prompt-debugger behavior aligned with runtime: append ecosystem focus status if present.
    try:
        from modules.models import FocusStatus

        eco_focus = (
            db.query(FocusStatus)
            .filter(
                FocusStatus.entity_type == "ecosystem",
                FocusStatus.entity_id == ecosystem.id,
            )
            .first()
        )
        if eco_focus and eco_focus.status_text:
            ecosystem_prompt = (ecosystem_prompt or "").rstrip()
            ecosystem_prompt += f"\n\n## Ecosystem Focus\n{eco_focus.status_text}"
    except Exception:
        pass

    # Instance context (env / capabilities) — env-aware, read from instance_config.yaml
    instance_context_text = ""
    try:
        from modules.conversations.instance_context import build_instance_context
        instance_context_text = build_instance_context() or ""
    except Exception as e:
        logger.debug("Prompt debugger: failed to build instance_context: %s", e)

    # Build alert context (new unified section)
    alert_context = ""
    try:
        from modules.services.alert_context_service import AlertContextService
        alert_service = AlertContextService(db)
        alert_context = alert_service.get_alert_context_for_agent(
            ecosystem_id=effective_ecosystem_id,
            min_severity="warning",
            max_alerts=5,
        ) or ""
    except Exception as e:
        logger.debug("Prompt debugger: failed to load alert context: %s", e)

    # Build audience context (new unified section)
    audience_context = ""
    try:
        lines = ["## Audience & Safety Context"]
        access_level = "internal"
        if conversation:
            if conversation.conversation_type == "user-agent":
                access_level = "authenticated"
                if conversation.conversation_metadata:
                    if conversation.conversation_metadata.get("is_public"):
                        access_level = "public"

        if access_level == "public":
            lines.append("- Audience: Public (anonymous users may see this)")
            lines.append("- Be extra careful with sensitive information")
        elif access_level == "authenticated":
            lines.append("- Audience: Authenticated user")
            lines.append("- You may store relevant memories about this user")
        else:
            lines.append("- Audience: Internal (system/agent communication)")
        audience_context = "\n".join(lines)
    except Exception as e:
        logger.debug("Prompt debugger: failed to build audience context: %s", e)

    # Build interaction context (new unified section) - would come from state
    interaction_context = ""

    # Build behavior guidelines
    from modules.conversations.prompt_templates import get_behavior_guidelines
    behavior_guidelines = get_behavior_guidelines(
        ecosystem_id=effective_ecosystem_id,
        concise=False,
    )

    # Build agent capabilities (jobs context)
    agent_capabilities = ""
    try:
        from modules.models import JobAssignment, JobTemplate
        assignments = (
            db.query(JobAssignment)
            .filter(JobAssignment.agent_id == agent.id)
            .order_by(JobAssignment.stack_order.asc())
            .all()
        )
        if assignments:
            template_ids = [a.job_template_id for a in assignments]
            templates = db.query(JobTemplate).filter(JobTemplate.id.in_(template_ids)).all()
            template_map = {t.id: t for t in templates}
            lines = ["## Your Capabilities", "You have the following roles/capabilities assigned:", ""]
            for assignment in assignments:
                template = template_map.get(assignment.job_template_id)
                if template:
                    name = template.display_name or template.slug
                    desc = template.description or ""
                    if len(desc) > 150:
                        desc = desc[:147] + "..."
                    lines.append(f"- **{name}**: {desc}")
            lines.append("")
            lines.append("Your available tools below are determined by these capabilities.")
            agent_capabilities = "\n".join(lines)
    except Exception as e:
        logger.debug(f"Failed to build agent capabilities: {e}")

    # Build ecosystem resources (knowledge base, agents, content types)
    ecosystem_resources = ""
    try:
        from modules.models import Content, EcosystemVectorCollection

        lines = ["## Ecosystem Resources"]

        # Count indexed documents
        doc_count = (
            db.query(Content)
            .filter(Content.ecosystem_id == effective_ecosystem_id)
            .filter(Content.is_vectorized == True)
            .count()
        )

        # Get vector collections info
        collections = (
            db.query(EcosystemVectorCollection)
            .filter(EcosystemVectorCollection.ecosystem_id == effective_ecosystem_id)
            .all()
        )

        if doc_count > 0 or collections:
            lines.append("")
            lines.append("**Knowledge Base:**")
            lines.append(f"- Indexed documents: {doc_count}")
            if collections:
                lines.append(f"- Vector collections: {len(collections)}")
            lines.append("- Use search/query tools to find information before generating from scratch")

        # List other agents in ecosystem (for collaboration awareness)
        other_agents = (
            db.query(Agent)
            .filter(Agent.ecosystem_id == effective_ecosystem_id)
            .filter(Agent.id != agent.id)
            .filter(Agent.is_active == True)
            .limit(10)
            .all()
        )

        if other_agents:
            lines.append("")
            lines.append("**Other Agents in Ecosystem:**")
            for other in other_agents[:5]:
                role = other.role or "assistant"
                lines.append(f"- {other.name} ({role})")
            if len(other_agents) > 5:
                lines.append(f"- ...and {len(other_agents) - 5} more")
            lines.append("- Use agent discovery/delegation tools to collaborate")

        if len(lines) > 1:
            ecosystem_resources = "\n".join(lines)
    except Exception as e:
        logger.debug(f"Failed to build ecosystem resources: {e}")

    # Build tool strategy
    tool_strategy = ""
    try:
        from modules.conversations.prompt_templates import get_tool_strategy
        tool_strategy = get_tool_strategy(
            ecosystem_id=effective_ecosystem_id,
            concise=False,
        )
    except Exception as e:
        logger.debug(f"Failed to build tool strategy: {e}")

    # Enforce budget across all sections (22-section cache-first order, post
    # memory-launch redesign — includes the cache-stable memory_stable slice).
    budgeted = budget_manager.enforce_budget(
        modality_context=modality_context_top,
        alerts=alert_context,
        instance_context=instance_context_text,
        platform_prompt=platform_prompt,
        ecosystem_prompt=ecosystem_prompt,
        ecosystem_system_delta=ecosystem_system_delta,
        ecosystem_resources=ecosystem_resources,
        audience_context=audience_context,
        interaction_context=interaction_context,
        agent_instructions=agent_instructions_base,
        agent_voice_contract=agent_voice_contract,
        behavior_guidelines=behavior_guidelines,
        agent_capabilities=agent_capabilities,
        memory_stable=memory_stable,
        conversation_context=conversation_context,
        memory_context=memory_context,
        scratchpad="",  # Not available in debugger (requires runtime state)
        tool_strategy=tool_strategy,
        tool_descriptions=tool_descriptions,
        structured_output_instructions=structured_output_instructions,
    )

    # Use canonical assembly order from UnifiedPromptBuilder
    # This ensures debugger matches runtime exactly
    canonical_assembly_order = UnifiedPromptBuilder.ASSEMBLY_ORDER

    # Combine in canonical order
    full_prompt_parts: List[str] = []
    for section_name in canonical_assembly_order:
        content = budgeted.get(section_name, "")
        if content and content.strip():
            full_prompt_parts.append(content.strip())

    final_system_prompt = "\n\n".join(full_prompt_parts)

    # Trim history window (count-based) to match runtime behavior
    trimmed_history = history_messages
    if len(trimmed_history) > resolved_memory_window:
        trimmed_history = trimmed_history[-resolved_memory_window:]

    final_messages = [{"role": "system", "content": final_system_prompt}] + [
        {"role": m.get("role"), "content": m.get("content"), "content_type": m.get("content_type")}
        for m in trimmed_history
    ]

    # Analytics block (counts/costs) – designed for UI info-strip
    prompt_tokens = int(budgeted.get("total_tokens") or 0)
    input_cost_estimate = _estimate_prompt_input_cost_usd(
        db=db,
        provider=resolved_provider,
        model_name=resolved_model,
        prompt_tokens=prompt_tokens,
    )
    ap_estimates = _get_action_point_estimates(
        ecosystem_id=effective_ecosystem_id,
        selected_tool_names=selected_tool_names_norm,
    )

    return {
        "ecosystem_id": effective_ecosystem_id,
        "agent_id": agent.id,
        "conversation_id": conversation.id if conversation else None,
        "resolved_provider": resolved_provider,
        "resolved_model": resolved_model,
        "modality": (modality_type.value if modality_type else None),
        "use_structured_output": use_structured_output,
        "history_window": {
            "configured_memory_window": resolved_memory_window,
            "total_messages": len(history_messages),
            "sent_messages": len(trimmed_history),
        },
        "analytics": {
            "prompt_tokens": prompt_tokens,
            "budget_used_pct": budgeted.get("budget_used_pct"),
            "truncated_sections_count": len(budgeted.get("truncated_sections") or []),
            "tools_count": len(prepared_tools),
            "messages_total": len(history_messages),
            "messages_sent": len(trimmed_history),
            "llm_prompt_input_cost_usd": input_cost_estimate,
            "action_points": ap_estimates,
        },
        "tools": {
            "selected_tool_names": selected_tool_names_norm,
            "tool_names": [getattr(t, "name", "") for t in prepared_tools],
            "tool_categories": get_tool_categories_from_tool_list(prepared_tools),
            "prepared_tools": [_serialize_tool(t) for t in prepared_tools],
            "tool_policy_explanation": tool_policy_explanation,
            "relevance_rankings": tool_relevance_rankings,
            "ranking_context": last_user_message[:200] if last_user_message else None,
        },
        "sections_raw": {
            # Canonical assembly order (22 sections as defined in UnifiedPromptBuilder)
            "platform_prompt": platform_prompt,
            "instance_context": instance_context_text,
            "ecosystem_prompt": ecosystem_prompt,
            "ecosystem_system_delta": ecosystem_system_delta,
            "ecosystem_resources": ecosystem_resources,
            "agent_instructions": agent_instructions_base,
            "agent_voice_contract": agent_voice_contract,
            "behavior_guidelines": behavior_guidelines,
            "agent_capabilities": agent_capabilities,
            "audience_context": audience_context,
            "modality_context": modality_context_top,
            "interaction_context": interaction_context,
            "memory_stable": memory_stable,
            "conversation_context": conversation_context,
            "alerts": alert_context,
            "memory_context": memory_context,
            "scratchpad": "",  # Not available in debugger (requires runtime state)
            "tool_strategy": tool_strategy,
            "tool_descriptions": tool_descriptions,
            "structured_output_instructions": structured_output_instructions,
        },
        "sections_budgeted": budgeted,
        "canonical_assembly_order": canonical_assembly_order,
        "final_system_prompt": final_system_prompt,
        "final_messages": final_messages,
    }


