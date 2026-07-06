import inspect

from modules.mcp_servers.diagnostics.server import DiagnosticsServer
from modules.mcp_servers.entity_management.server import EntityManagementServer
from modules.mcp_servers.vector.server import VectorServer


def _critical_issue_messages(issues):
    return [issue.get("issue", "") for issue in issues if issue.get("severity") == "critical"]


def test_configure_pr_review_avoids_boolean_decision_antipattern():
    diagnostics = DiagnosticsServer({})
    tool_code = inspect.getsource(EntityManagementServer._configure_pr_review)

    issues = diagnostics._heuristic_antipattern_detection(
        tool_code,
        tool_def=None,
        tool_name="configure_pr_review",
    )

    critical_messages = _critical_issue_messages(issues)
    assert "Boolean 'enable' parameter for decision" not in critical_messages


def test_vector_delete_collection_avoids_boolean_decision_antipattern():
    diagnostics = DiagnosticsServer({})
    tool_code = inspect.getsource(VectorServer._delete_collection)

    issues = diagnostics._heuristic_antipattern_detection(
        tool_code,
        tool_def=None,
        tool_name="vector_delete_collection",
    )

    critical_messages = _critical_issue_messages(issues)
    assert "Boolean 'confirm' parameter for decision" not in critical_messages
