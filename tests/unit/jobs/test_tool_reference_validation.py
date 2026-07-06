from modules.jobs.tool_reference_validation import (
    collect_job_reference_surface,
    find_uncovered_required_capabilities,
    resolve_job_tool_references,
    validate_job_manifest_alignment,
)


def test_collect_job_reference_surface_merges_tool_and_requirement_lists():
    surface = collect_job_reference_surface(
        {
            "required_capabilities": ["content.create", "memory.recall"],
            "tool_policy": {
                "always_include": ["create_document"],
                "always_exclude": ["delete_document"],
            },
            "mcp_requirements": {
                "requirements": [
                    {
                        "allowedTools": ["save_report"],
                        "deniedTools": ["dangerous_tool"],
                    }
                ]
            },
            "workflow_policy": {
                "always_include": ["authoring-flow"],
                "always_exclude": ["legacy-flow"],
            },
        }
    )

    assert surface["required_capabilities"] == ["content.create", "memory.recall"]
    assert surface["tool_allowlist"] == ["create_document", "save_report"]
    assert surface["tool_denylist"] == ["delete_document", "dangerous_tool"]
    assert surface["workflow_allowlist"] == ["authoring-flow"]
    assert surface["workflow_denylist"] == ["legacy-flow"]


def test_validate_job_manifest_alignment_detects_capability_and_metadata_drift():
    class Manifest:
        job_slug = "writer"
        job_display_name = "Writer"
        job_category = "creation"
        version = "1.0.0"
        owner_scope = "system"
        visibility = "system"
        assignability = "any_agent"
        required_capabilities = ["content.create"]
        has_workflow_policy = False

    issues = validate_job_manifest_alignment(
        Manifest(),
        {
            "slug": "writer",
            "display_name": "Writer 2",
            "category": "creation",
            "version": "1.1.0",
            "owner_scope": "system",
            "visibility": "system",
            "assignability": "any_agent",
            "required_capabilities": ["content.read"],
            "workflow_policy": {"always_include": ["draft-flow"]},
        },
    )

    assert any("job_display_name" in issue for issue in issues)
    assert any("version" in issue for issue in issues)
    assert any("required_capabilities" in issue for issue in issues)
    assert any("has_workflow_policy" in issue for issue in issues)


def test_resolve_job_tool_references_matches_tools_and_capabilities():
    available_tools = [
        {"tool_name": "create_document", "capabilities": ["content.create"]},
        {"tool_name": "save_memory", "capabilities": ["memory.persist", "memory.recall"]},
    ]

    resolution = resolve_job_tool_references(
        ["create_document", "memory.*", "missing_tool"],
        available_tools,
    )

    assert resolution["matched_refs"] == ["create_document", "memory.*"]
    assert resolution["matched_capability_refs"] == ["memory.*"]
    assert resolution["matched_tool_names"] == ["create_document", "save_memory"]
    assert resolution["missing_refs"] == ["missing_tool"]


def test_find_uncovered_required_capabilities_reports_gaps():
    available_tools = [
        {"tool_name": "create_document", "capabilities": ["content.create"]},
        {"tool_name": "save_memory", "capabilities": ["memory.persist"]},
    ]

    uncovered = find_uncovered_required_capabilities(
        ["content.create", "memory.recall", "workflow.trigger"],
        available_tools,
    )

    assert uncovered == ["memory.recall", "workflow.trigger"]
