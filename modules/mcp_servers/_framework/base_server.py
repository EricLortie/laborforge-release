"""
MCP Framework Base Server

Abstract base class for all MCP servers providing standardized tool dispatch,
health checks, and tool discovery.
"""

import logging
from contextvars import ContextVar
from abc import ABC
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Callable

from modules.mcp_servers._framework.annotations import ToolAnnotations, DurationEstimate
from modules.mcp_servers._framework.decorators import validate_tool_access
from modules.mcp_servers._framework.models import ToolDefinition, MCPContext

logger = logging.getLogger(__name__)


@dataclass
class MCPResourceHandler:
    """
    Registered MCP resource handler.

    One of `uri` or `uri_template` must be set. Fixed URIs produce
    FunctionResource entries in FastMCP; URI templates produce
    ResourceTemplate entries supporting RFC 6570 parameters.
    """

    name: str
    handler: Callable
    description: str = ""
    mime_type: str = "application/json"
    uri: Optional[str] = None
    uri_template: Optional[str] = None
    title: Optional[str] = None
    icons: Optional[List[str]] = None
    annotations: Optional[Dict[str, Any]] = None
    meta: Optional[Dict[str, Any]] = None
    required_scopes: List[str] = field(default_factory=list)
    any_scope: List[str] = field(default_factory=list)
    public: bool = False

    @property
    def is_template(self) -> bool:
        return self.uri_template is not None

# Prefix-based classifier for inferring tool annotations when not explicitly set.
# Conservative defaults: only tools whose names clearly signal read-only or
# destructive intent get auto-classified. Ambiguous tools are left unset so
# clients fall back to the safe "unknown" interpretation.
_READ_ONLY_PREFIXES = (
    "list_", "get_", "search_", "find_", "describe_", "fetch_",
    "browse_", "check_", "read_", "query_", "inspect_", "view_",
    "count_", "show_", "lookup_", "resolve_", "status_",
)
_DESTRUCTIVE_PREFIXES = (
    "delete_", "remove_", "destroy_", "cancel_", "purge_", "drop_",
    "revoke_", "terminate_", "kill_", "wipe_", "reset_",
)
_WRITE_PREFIXES = (
    "create_", "update_", "set_", "add_", "modify_", "patch_",
    "edit_", "upsert_", "write_", "put_", "post_", "save_",
    "send_", "publish_", "deploy_", "import_", "sync_", "upload_",
    "grant_", "enable_", "disable_", "start_", "stop_", "pause_",
    "resume_", "assign_", "attach_", "detach_", "install_", "uninstall_",
)


def _auto_classify_annotations(
    tool_name: str,
    existing: Optional[ToolAnnotations],
) -> Optional[ToolAnnotations]:
    """
    Infer conservative ToolAnnotations from tool name when none provided.

    Only sets fields that aren't already decided. If `existing` has any
    safety-signal already set (readOnly/destructive/idempotent), it is
    returned unchanged — explicit author intent always wins.

    Args:
        tool_name: The tool name to classify.
        existing: Annotations explicitly set by the decorator (may be None).

    Returns:
        The (possibly augmented) ToolAnnotations, or None if nothing to infer.
    """
    # If author set any safety field, respect their choice entirely.
    if existing is not None and (
        existing.readOnly or existing.destructive or existing.idempotent
    ):
        return existing

    name = (tool_name or "").lower()

    inferred_read_only = any(name.startswith(p) for p in _READ_ONLY_PREFIXES)
    inferred_destructive = any(name.startswith(p) for p in _DESTRUCTIVE_PREFIXES)
    inferred_write = any(name.startswith(p) for p in _WRITE_PREFIXES)

    if not (inferred_read_only or inferred_destructive or inferred_write):
        # No confident classification — leave annotations untouched.
        return existing

    # Build result from existing (preserving other fields) or a fresh object.
    if existing is None:
        result = ToolAnnotations()
    else:
        result = existing

    if inferred_read_only:
        result.readOnly = True
        # Read-only tools are idempotent and cacheable by default.
        if not result.idempotent:
            result.idempotent = True
    elif inferred_destructive:
        result.destructive = True
    # Plain write tools (create_/update_/...) get neither readOnly nor
    # destructive set — they're mutating but recoverable. Clients that
    # treat "no hint" as "possibly destructive" will still prompt, which
    # is the safe default.

    return result

_current_mcp_server_context: ContextVar[Dict[str, Any]] = ContextVar(
    "current_mcp_server_context",
    default={},
)


class BaseMCPServer(ABC):
    """
    Abstract base class for all MCP servers.

    Provides:
        - Automatic tool discovery from @mcp_tool decorated methods
        - Standardized call_tool() dispatcher with error handling
        - Built-in health_check tool
        - Tool definitions for MCP /tools/list endpoint

    Subclasses should:
        1. Decorate tool methods with @mcp_tool
        2. Implement tool logic in decorated methods
        3. Optionally override _health_check() for custom health checks

    Example:
        class MyServer(BaseMCPServer):
            @mcp_tool(name="my_tool", description="Does something useful")
            async def _my_tool(self, param: str, ecosystem_id: int = None) -> Dict[str, Any]:
                return {"status": "success", "result": param}
    """

    # Server metadata - override in subclasses
    SERVER_NAME: str = "base-mcp-server"
    SERVER_VERSION: str = "1.0.0"
    SERVER_DESCRIPTION: str = "Base MCP Server"

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        """
        Initialize the MCP server.

        Args:
            config: Optional configuration dict
        """
        self.config = config or {}
        self._tool_definitions: Dict[str, ToolDefinition] = {}
        self._resource_definitions: Dict[str, MCPResourceHandler] = {}
        self._discover_tools()
        self._discover_resources()

        logger.info(
            "%s initialized with %d tools and %d resources",
            self.__class__.__name__,
            len(self._tool_definitions),
            len(self._resource_definitions),
        )

    @property
    def context(self) -> Dict[str, Any]:
        """Return request-scoped MCP context for the current tool execution."""
        return _current_mcp_server_context.get()

    def _push_context(self, context: Optional[Dict[str, Any]] = None):
        """Set request-scoped MCP context for the current execution."""
        return _current_mcp_server_context.set(dict(context or {}))

    def _pop_context(self, token) -> None:
        """Restore the previous request-scoped MCP context."""
        _current_mcp_server_context.reset(token)

    def _discover_tools(self) -> None:
        """
        Discover all @mcp_tool decorated methods and build tool registry.

        This is called automatically during __init__.
        """
        # Always include health_check
        self._register_health_check()

        # Scan for decorated methods
        for name in dir(self):
            if name.startswith("__"):
                continue

            attr = getattr(self, name, None)
            if attr is None:
                continue

            if callable(attr) and getattr(attr, "_mcp_tool", False):
                tool_name = getattr(attr, "_mcp_name", name)
                # Auto-classify annotations from tool name if not explicitly set.
                # Conservative: explicit author intent (readOnly/destructive/idempotent)
                # is never overridden.
                annotations = _auto_classify_annotations(
                    tool_name,
                    getattr(attr, "_mcp_annotations", None),
                )
                self._tool_definitions[tool_name] = ToolDefinition(
                    name=tool_name,
                    description=getattr(attr, "_mcp_description", ""),
                    handler=attr,
                    input_schema=getattr(attr, "_mcp_input_schema", {}),
                    ui_resource=getattr(attr, "_mcp_ui_resource", None),
                    action_cost=getattr(attr, "_mcp_action_cost", 1),
                    # MCP 2025-11-25 fields
                    title=getattr(attr, "_mcp_title", None),
                    output_schema=getattr(attr, "_mcp_output_schema", None),
                    icons=getattr(attr, "_mcp_icons", None),
                    annotations=annotations,
                    input_constraints=getattr(attr, "_mcp_input_constraints", None),
                    # Approval-gate metadata (synced into
                    # mcp_discovered_tools at discovery time and
                    # consumed by the client dispatcher).
                    approval_required=bool(getattr(attr, "_mcp_approval_required", False)),
                    approval_tags=list(getattr(attr, "_mcp_approval_tags", []) or []),
                    approval_context=getattr(attr, "_mcp_approval_context", None),
                    # Pay-gate metadata — parallel to approval-gate.
                    # Surfaced on the wire under _meta.laborforge.payment
                    # and synced into mcp_discovered_tools.payment_*.
                    payment_required=bool(getattr(attr, "_mcp_payment_required", False)),
                    payment_cents=getattr(attr, "_mcp_payment_cents", None),
                    payment_currency=getattr(attr, "_mcp_payment_currency", None),
                    payment_description=getattr(attr, "_mcp_payment_description", None),
                    payment_basis=getattr(attr, "_mcp_payment_basis", None),
                    payment_tags=list(getattr(attr, "_mcp_payment_tags", []) or []),
                )

    def _discover_resources(self) -> None:
        """
        Discover all @mcp_resource decorated methods and build resource registry.

        Called automatically during __init__, after _discover_tools.
        """
        for name in dir(self):
            if name.startswith("__"):
                continue

            attr = getattr(self, name, None)
            if attr is None:
                continue

            if not (callable(attr) and getattr(attr, "_mcp_resource", False)):
                continue

            resource_name = getattr(attr, "_mcp_resource_name", name)
            self._resource_definitions[resource_name] = MCPResourceHandler(
                name=resource_name,
                handler=attr,
                description=getattr(attr, "_mcp_resource_description", ""),
                mime_type=getattr(attr, "_mcp_resource_mime_type", "application/json"),
                uri=getattr(attr, "_mcp_resource_uri", None),
                uri_template=getattr(attr, "_mcp_resource_uri_template", None),
                title=getattr(attr, "_mcp_resource_title", None),
                icons=getattr(attr, "_mcp_resource_icons", None),
                annotations=getattr(attr, "_mcp_resource_annotations", None),
                meta=getattr(attr, "_mcp_resource_meta", None),
                required_scopes=list(getattr(attr, "_mcp_resource_required_scopes", []) or []),
                any_scope=list(getattr(attr, "_mcp_resource_any_scope", []) or []),
                public=getattr(attr, "_mcp_resource_public", False),
            )

    def get_resource_definitions(self) -> List[MCPResourceHandler]:
        """Return registered resource definitions (for MCP entrypoint wiring)."""
        return list(self._resource_definitions.values())

    def _register_health_check(self) -> None:
        """Register the built-in health_check tool with server-specific name."""
        # Derive tool name from SERVER_NAME (e.g., "content-mcp-server" -> "content_health")
        server_prefix = self.SERVER_NAME.replace("-mcp-server", "").replace("-server", "").replace("-", "_")
        tool_name = f"{server_prefix}_health"
        # The framework health-check is auto-registered without the
        # @mcp_tool decorator (a server-specific alias is built here),
        # so the access-control attributes (_mcp_public, _mcp_required_scopes)
        # don't exist on the handler by default. Mark the underlying
        # function as public so the capability gate in call_tool() — which
        # otherwise rejects unauthenticated callers per
        # validate_tool_access() step 3 — lets discovery and monitoring
        # probes through. Set on the bound method's __func__ so the
        # attribute survives the bound-method indirection and is shared
        # across every server instance. Idempotent: subsequent subclass
        # instantiations re-set the same value.
        self._health_check.__func__._mcp_public = True  # type: ignore[attr-defined]
        self._tool_definitions[tool_name] = ToolDefinition(
            name=tool_name,
            description=f"Check the health status of the {self.SERVER_NAME}",
            handler=self._health_check,
            input_schema={"type": "object", "properties": {}, "required": []},
            ui_resource=None,
            action_cost=0,
            annotations=ToolAnnotations(
                readOnly=True,
                idempotent=True,
                cacheable=True,
                estimatedDuration=DurationEstimate.INSTANT,
            ),
        )

    async def call_tool(
        self,
        tool_name: str,
        ctx: Optional[MCPContext] = None,
        validate_output: bool = True,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Standard tool dispatcher with error handling and output validation.

        Args:
            tool_name: Name of the tool to execute
            ctx: Optional MCPContext with execution context
            validate_output: Whether to validate against outputSchema (MCP 2025-11-25)
            **kwargs: Tool arguments

        Returns:
            Tool execution result dict (always has "status" key)
            May include "_structuredContent" if outputSchema is defined and validation passes
        """
        tool_def = self._tool_definitions.get(tool_name)

        if not tool_def:
            return {
                "status": "error",
                "error": f"Unknown tool: {tool_name}",
                "available_tools": list(self._tool_definitions.keys()),
            }

        # Capability gate (B-12 fix).
        #
        # Before this hook, the @mcp_tool decorator's ``required_scopes`` /
        # ``any_scope`` / ``public`` metadata was captured into descriptor
        # attributes but never read at dispatch time — the framework knew
        # what scopes a tool wanted but did not enforce them. Now we route
        # every call (with a context) through ``validate_tool_access`` so
        # the decorator declaration is the gate.
        #
        # Semantics (see ``validate_tool_access`` in decorators.py):
        #   - ``public=True`` tools dispatch to anyone.
        #   - Internal callers (``client_type="internal"``, set by the HTTP
        #     ingress when an ``X-Agent-ID`` header is present) bypass scope
        #     checks. Phase 1 of the agent-self-integration plan revisits
        #     this: an agent calling tools on its own behalf is "internal"
        #     in transport terms but must still be scope-gated. The plan
        #     handles that by populating ``ctx.scopes`` from agent
        #     capabilities and tightening the bypass once Phase 1 ships.
        #   - External authenticated callers (OAuth / API key) are checked
        #     against the tool's declared scopes.
        #   - Unauthenticated public callers are rejected for any non-
        #     public tool — fail-closed against discovery probes hitting
        #     mutating endpoints.
        #
        # If ``ctx`` is None we treat the call as trusted in-process
        # invocation (tests, service code calling MCP server methods
        # directly). HTTP ingresses always build a context via
        # ``extract_context()``.
        if ctx is not None:
            allowed, denial_reason = validate_tool_access(tool_def.handler, ctx)
            if not allowed:
                logger.warning(
                    "MCP tool %r denied by capability gate: %s",
                    tool_name,
                    denial_reason,
                )
                return {
                    "status": "error",
                    "error": denial_reason or f"Access denied for tool '{tool_name}'",
                    "error_code": "capability_missing",
                    "tool": tool_name,
                }

        context_token = None
        try:
            # Build kwargs with context if provided
            call_kwargs = dict(kwargs)
            if ctx:
                context_payload = {
                    "ecosystem_id": ctx.ecosystem_id,
                    "agent_id": ctx.agent_id,
                    "user_id": ctx.user_id,
                    "conversation_id": ctx.conversation_id,
                    "request_id": ctx.request_id,
                    "client_type": ctx.client_type,
                    "external_agent_id": ctx.external_agent_id,
                    "is_authenticated": ctx.is_authenticated,
                }
                context_token = self._push_context(context_payload)
                call_kwargs["ecosystem_id"] = ctx.ecosystem_id
                call_kwargs["agent_id"] = ctx.agent_id
                call_kwargs["user_id"] = ctx.user_id
                call_kwargs["conversation_id"] = ctx.conversation_id

            # Call the handler
            handler = tool_def.handler
            result = await handler(**call_kwargs)

            # Ensure result has status
            if isinstance(result, dict) and "status" not in result:
                if "error" in result:
                    result["status"] = "error"
                elif "success" in result:
                    result["status"] = "success" if result["success"] else "error"
                else:
                    result["status"] = "success"

            # Output validation (MCP 2025-11-25)
            if validate_output and tool_def.output_schema and isinstance(result, dict):
                is_valid = tool_def.validate_output(result)
                if is_valid:
                    # Add structured content marker for response formatting
                    result["_structuredContent"] = True
                    result["_outputSchema"] = tool_def.output_schema
                else:
                    logger.warning(
                        f"Output validation failed for {tool_name}, "
                        f"result does not match outputSchema"
                    )

            return result

        except TypeError as e:
            # Handle missing/extra arguments gracefully
            logger.warning(f"Argument error calling {tool_name}: {e}")
            return {
                "status": "error",
                "error": f"Invalid arguments for {tool_name}: {str(e)}",
                "tool": tool_name,
            }
        except Exception as e:
            logger.exception(f"Error executing {tool_name}: {e}")
            return {
                "status": "error",
                "error": str(e),
                "tool": tool_name,
            }
        finally:
            if context_token is not None:
                self._pop_context(context_token)

    def get_tool_definitions(self) -> List[Dict[str, Any]]:
        """
        Get tool definitions in MCP format for /tools/list endpoint.

        Returns:
            List of tool definitions in MCP protocol format
        """
        return [
            tool_def.to_mcp_format()
            for tool_def in self._tool_definitions.values()
        ]

    def get_tool_handlers(self) -> Dict[str, Callable]:
        """
        Get mapping of tool names to handler methods.

        Returns:
            Dict mapping tool_name -> handler callable
        """
        return {
            name: tool_def.handler
            for name, tool_def in self._tool_definitions.items()
        }

    async def _health_check(self, **kwargs) -> Dict[str, Any]:
        """
        Default health check implementation.

        Override this method in subclasses for custom health checks
        (e.g., database connectivity, external service availability).

        Returns:
            Health status dict
        """
        return {
            "status": "healthy",
            "service": self.SERVER_NAME,
            "version": self.SERVER_VERSION,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "tools_count": len(self._tool_definitions),
        }

    def _get_db_session(self):
        """
        Get a standard (RLS-scoped) database session.

        Uses the ``laborforge_app`` role — row-level security enforces
        tenant scoping, which is correct for the vast majority of reads.
        For writes to RLS-protected tables (e.g. ``agent_memories``),
        use :meth:`_get_admin_db_session` instead.

        Convenience method for servers that need database access.
        Always close the session after use (use try/finally).
        """
        from modules.database import SessionLocal

        return SessionLocal()

    def _get_admin_db_session(self):
        """
        Get an admin (BYPASSRLS) database session.

        Uses the ``laborforge_admin`` role. Required for writes to
        tables whose RLS policy rejects the ``laborforge_app`` role —
        most notably ``agent_memories``. Registered agents are trusted
        authors of their own memory rows, so tool writes from the MCP
        layer need BYPASSRLS; RLS at the database level stays in place
        as a secondary guard for any code path that accidentally uses
        a non-admin session.

        Always close the session after use (use try/finally).
        """
        from modules.database import AdminSessionLocal

        return AdminSessionLocal()
