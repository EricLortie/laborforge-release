"""
Shared status transition for MCP instances that fail a reachability signal.

Catalog visibility is coupled to ``MCPServerInstance.status``:
``get_tools_for_agent()`` — and everything built on it, including
``/api/external/tools/available`` — only surfaces tools from servers whose
status is in ``HEALTHY_STATUSES`` ({"healthy", "active"}). A server demoted
to ``error`` has its ENTIRE discovered catalog hidden from agents, and the
hidden tools appear in neither the available list nor the
``categorized_exclusions`` list (there is no "server_unhealthy" exclusion
reason), so external consumers such as the agential smoke suite classify
them as registry drift.

The tool-discovery sync learned this first (the "avoid sticky error" /
"don't poison status" comments in ``tool_discovery.py``): a transient
connection failure against a server that HAS a discovered catalog must not
hide that catalog. During the post-seed convergence window MCP containers
are still warming up, so single failed probes are routine — and before this
helper existed, the health monitor and the client manager's
connection-error path both demoted to ``error`` unconditionally, flapping
whole catalogs in and out of visibility between discovery sweeps.

Sustained outages remain the circuit breaker's job: it DISABLEs the
instance (and writes ``DegradationState``) after consecutive failures,
which is the authoritative hard-down signal and removes the catalog from
visibility deliberately.

Contract:

  * catalog rows exist  -> ``active``  (reachability blip; catalog intact)
  * no catalog rows     -> ``error``   (nothing to hide; surface loudly)
"""

import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from modules.models import MCPDiscoveredTool, MCPServerInstance
from modules.mcp.constants import MCPServerStatus

logger = logging.getLogger(__name__)


def demote_unreachable_instance(
    session: Session,
    instance: MCPServerInstance,
    error_msg: str,
    *,
    reason: str = "unreachable",
) -> str:
    """Set an instance's status after a failed reachability signal.

    Mutates ``status``, ``last_error``, and ``last_health_check`` on the
    instance; the caller owns the commit. Returns the new status value.
    """
    has_catalog = (
        session.query(MCPDiscoveredTool.id)
        .filter(MCPDiscoveredTool.server_instance_id == instance.id)
        .first()
        is not None
    )

    previous_status = instance.status
    new_status = (
        MCPServerStatus.ACTIVE.value if has_catalog else MCPServerStatus.ERROR.value
    )
    instance.status = new_status
    instance.last_error = error_msg
    instance.last_health_check = datetime.now(timezone.utc)

    if previous_status != new_status:
        server_name = (
            instance.definition.name if instance.definition else f"id:{instance.id}"
        )
        log_fn = (
            logger.warning
            if new_status == MCPServerStatus.ERROR.value
            else logger.info
        )
        log_fn(
            "[MCP_STATUS] Server %d (%s): %s -> %s (%s: %s)",
            instance.id,
            server_name,
            previous_status,
            new_status,
            reason,
            error_msg,
        )

    return new_status
