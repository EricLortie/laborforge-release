from __future__ import annotations

from typing import Any, Dict, Iterable, List, Sequence

from modules.mcp.capability_inference import capability_matches

_TOOL_REFERENCE_ALIASES: Dict[str, List[str]] = {
    # Backward compatibility aliases for legacy job manifests.
    "add_comment": ["add_post_comment"],
    "create_file": ["create_document_file"],
    "create_document_file_draft": ["create_document_file"],
    "get_entity_context": ["get_entity"],
    "list_entities": ["search_entities"],
    "list_glossary_terms": ["search_glossary"],
    "get_scan_summary": ["mcp_get_security_scan"],
    "run_security_scan": ["mcp_get_security_scan"],
    "sync_models_from_provider": ["sync_models_from_api"],
    "get_performance_metrics": ["get_extended_metrics"],
}


def _normalized_string_list(values: Any) -> List[str]:
    if not isinstance(values, list):
        return []
    result: List[str] = []
    seen = set()
    for value in values:
        normalized = str(value).strip()
        if not normalized or normalized in seen:
            continue
        result.append(normalized)
        seen.add(normalized)
    return result


def get_tool_reference_candidates(reference: str) -> List[str]:
    """Return candidate tool names for a requested reference, including aliases."""
    normalized = str(reference or "").strip()
    if not normalized:
        return []
    aliases = [a for a in _TOOL_REFERENCE_ALIASES.get(normalized, []) if str(a or "").strip()]
    return _normalized_string_list([normalized, *aliases])


def collect_job_reference_surface(job_config: Dict[str, Any]) -> Dict[str, List[str]]:
    """Collect the job reference lists that affect runtime tool/workflow access."""
    tool_policy = job_config.get("tool_policy") or {}
    mcp_requirements = job_config.get("mcp_requirements") or {}
    workflow_policy = job_config.get("workflow_policy") or {}

    always_include = _normalized_string_list(tool_policy.get("always_include"))
    always_exclude = _normalized_string_list(tool_policy.get("always_exclude"))
    workflow_include = _normalized_string_list(workflow_policy.get("always_include"))
    workflow_exclude = _normalized_string_list(workflow_policy.get("always_exclude"))
    required_capabilities = _normalized_string_list(job_config.get("required_capabilities"))

    requirements = mcp_requirements.get("requirements") or []
    requirement_allowed: List[str] = []
    requirement_denied: List[str] = []
    if isinstance(requirements, list):
        for requirement in requirements:
            if not isinstance(requirement, dict):
                continue
            requirement_allowed.extend(_normalized_string_list(requirement.get("allowedTools")))
            requirement_denied.extend(_normalized_string_list(requirement.get("deniedTools")))

    return {
        "required_capabilities": required_capabilities,
        "tool_allowlist": _normalized_string_list(always_include + requirement_allowed),
        "tool_denylist": _normalized_string_list(always_exclude + requirement_denied),
        "workflow_allowlist": workflow_include,
        "workflow_denylist": workflow_exclude,
    }


def validate_job_manifest_alignment(manifest: Any, job_config: Dict[str, Any]) -> List[str]:
    """Validate that standalone job package manifest metadata matches job.yaml."""
    errors: List[str] = []

    comparisons = [
        ("job_slug", getattr(manifest, "job_slug", None), job_config.get("slug")),
        ("job_display_name", getattr(manifest, "job_display_name", None), job_config.get("display_name")),
        ("job_category", getattr(manifest, "job_category", None), job_config.get("category", "general")),
        ("version", getattr(manifest, "version", None), job_config.get("version")),
        ("owner_scope", getattr(manifest, "owner_scope", None), job_config.get("owner_scope", "system")),
        ("visibility", getattr(manifest, "visibility", None), job_config.get("visibility", "system")),
        ("assignability", getattr(manifest, "assignability", None), job_config.get("assignability", "any_agent")),
    ]

    for field_name, manifest_value, config_value in comparisons:
        if manifest_value != config_value:
            errors.append(
                f"Manifest field '{field_name}' does not match job config "
                f"({manifest_value!r} != {config_value!r})"
            )

    manifest_capabilities = _normalized_string_list(getattr(manifest, "required_capabilities", []))
    config_capabilities = _normalized_string_list(job_config.get("required_capabilities"))
    if manifest_capabilities != config_capabilities:
        errors.append(
            "Manifest field 'required_capabilities' does not match job config "
            f"({manifest_capabilities!r} != {config_capabilities!r})"
        )

    manifest_has_workflow_policy = bool(getattr(manifest, "has_workflow_policy", False))
    config_has_workflow_policy = bool(job_config.get("workflow_policy"))
    if manifest_has_workflow_policy != config_has_workflow_policy:
        errors.append(
            "Manifest field 'has_workflow_policy' does not match job config "
            f"({manifest_has_workflow_policy!r} != {config_has_workflow_policy!r})"
        )

    return errors


def resolve_job_tool_references(
    references: Sequence[str],
    available_tools: Iterable[Dict[str, Any]],
) -> Dict[str, List[str]]:
    """Resolve job tool references using the same semantics as runtime allowlists."""
    available = list(available_tools)
    tool_names = {
        str(tool.get("tool_name") or "").strip()
        for tool in available
        if str(tool.get("tool_name") or "").strip()
    }

    matched_refs: List[str] = []
    missing_refs: List[str] = []
    matched_tool_names: List[str] = []
    matched_capability_refs: List[str] = []
    seen_tools = set()

    for reference in _normalized_string_list(list(references)):
        reference_candidates = get_tool_reference_candidates(reference)
        matched_candidate = next((candidate for candidate in reference_candidates if candidate in tool_names), None)
        if matched_candidate:
            matched_refs.append(reference)
            if matched_candidate not in seen_tools:
                matched_tool_names.append(matched_candidate)
                seen_tools.add(matched_candidate)
            continue

        # Match capability-shaped allowlist entries the same way graph_factory does.
        if "." in reference:
            matched_any = False
            for tool in available:
                tool_name = str(tool.get("tool_name") or "").strip()
                tool_capabilities = _normalized_string_list(tool.get("capabilities"))
                if not tool_name or not tool_capabilities:
                    continue
                if any(capability_matches(reference, capability) for capability in tool_capabilities):
                    matched_any = True
                    if tool_name not in seen_tools:
                        matched_tool_names.append(tool_name)
                        seen_tools.add(tool_name)
            if matched_any:
                matched_refs.append(reference)
                matched_capability_refs.append(reference)
                continue

        missing_refs.append(reference)

    return {
        "matched_refs": matched_refs,
        "missing_refs": missing_refs,
        "matched_tool_names": matched_tool_names,
        "matched_capability_refs": matched_capability_refs,
    }


def find_uncovered_required_capabilities(
    required_capabilities: Sequence[str],
    available_tools: Iterable[Dict[str, Any]],
) -> List[str]:
    """Find required capabilities that no available discovered tool appears to satisfy."""
    available = list(available_tools)
    uncovered: List[str] = []

    for required_capability in _normalized_string_list(list(required_capabilities)):
        covered = False
        for tool in available:
            tool_capabilities = _normalized_string_list(tool.get("capabilities"))
            if any(capability_matches(required_capability, capability) for capability in tool_capabilities):
                covered = True
                break
        if not covered:
            uncovered.append(required_capability)

    return uncovered
